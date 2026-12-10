import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from _drug_matching import (  # noqa: E402
    build_brand_name_index,
    load_ingredient_vocab,
    load_rxnorm_release_index,
    load_product_to_ingredients,
    load_product_vocab,
    resolve_drug_list_to_ingredients,
    resolve_name_to_ingredients,
    resolve_drug_row_ingredient_ids,
)
from extract_drug_reac_json import build_target_match_aliases, row_may_match_target_alias  # noqa: E402


class DrugMatchingRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        ingredient_vocab = REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_ingredient.csv"
        ingredient_to_product = REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_ingredient_to_product.csv"
        product_vocab = REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_product.csv"

        cls.ingredient_name, cls.ingredient_name_index = load_ingredient_vocab(str(ingredient_vocab))
        cls.product_to_ingredients = load_product_to_ingredients(str(ingredient_to_product))
        cls.product_name, cls.product_term_type = load_product_vocab(str(product_vocab))
        cls.brand_name_index, _ = build_brand_name_index(
            cls.product_to_ingredients,
            cls.product_name,
            cls.product_term_type,
        )
        cls.allowed_ingredient_ids = set(cls.ingredient_name)

    def resolve_ids(self, drug_label):
        return resolve_drug_row_ingredient_ids(
            drug_label,
            "",
            [],
            self.allowed_ingredient_ids,
            self.ingredient_name,
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )

    def resolve_glp1_ids(self, drug_label):
        return resolve_drug_row_ingredient_ids(
            drug_label,
            "",
            [],
            {"1551291", "60548", "475968", "1991302"},
            self.ingredient_name,
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )

    def test_resolves_strength_and_schedule_noise(self):
        self.assertEqual(self.resolve_ids("insulin glargine 7 units QAM"), ["274783"])

    def test_resolves_extended_release_formulation_noise(self):
        self.assertEqual(self.resolve_ids("metformin ER 500 mg tablet"), ["6809"])

    def test_resolves_common_salt_suffix(self):
        self.assertEqual(self.resolve_ids("METFORMIN HYDROCHLORIDE"), ["6809"])

    def test_resolves_propanediol_salt_variant(self):
        self.assertEqual(self.resolve_ids("DAPAGLIFLOZIN PROPANEDIOL"), ["1488564"])

    def test_resolves_biologic_suffix_variant(self):
        self.assertEqual(self.resolve_ids("INSULIN GLARGINE-AGLR"), ["274783"])

    def test_resolves_space_delimited_multi_ingredient_phrase(self):
        resolved, method = resolve_name_to_ingredients(
            "Metformin Dapagliflozin",
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved, {"6809", "1488564"})
        self.assertEqual(method, "drug_name_multi_phrase_exact")

    def test_partial_component_split_keeps_metformin_when_partner_is_unmapped(self):
        self.assertEqual(self.resolve_ids("GEMIGLIPTIN\\METFORMIN"), ["6809"])

    def test_partial_component_split_keeps_metformin_for_teneligliptin_combo(self):
        self.assertEqual(self.resolve_ids("METFORMIN\\TENELIGLIPTIN"), ["6809"])

    def test_resolves_empagliflozin_metformin_with_hydrochloride_typo(self):
        resolved = resolve_name_to_ingredients(
            "EMPAGLIFLOZIN METFORMIN HYDROCHOLRIDE",
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved[0], {"6809", "1545653"})

    def test_resolves_pioglitazone_metformin_with_truncated_hydrochloride(self):
        resolved = resolve_name_to_ingredients(
            "Pioglitazone Hydrochloride, Metformin Hydrochlorid",
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved[0], {"33738", "6809"})

    def test_resolves_metformin_daily_hcl_er_strength_variant(self):
        self.assertEqual(self.resolve_ids("daily Metformin HCL ER 500mg tablet"), ["6809"])

    def test_resolves_metformin_hc_tab_strength_variant(self):
        self.assertEqual(self.resolve_ids("METFORMIN HC TAB 500MG"), ["6809"])

    def test_resolves_semaglutide_with_b12_adjunct(self):
        self.assertEqual(self.resolve_ids("CYANOCOBALAMIN\\SEMAGLUTIDE"), ["1991302"])

    def test_resolves_tirzepatide_with_b12_adjunct(self):
        self.assertEqual(self.resolve_ids("CYANOCOBALAMIN\\TIRZEPATIDE"), ["2601723"])

    def test_resolves_semaglutide_with_b12_text(self):
        self.assertEqual(self.resolve_ids("Semaglutide with B12"), ["1991302"])

    def test_keeps_target_drug_when_non_b12_adjunct_also_present(self):
        self.assertEqual(self.resolve_ids("METHYLCOBALAMIN\\NADIDE\\TIRZEPATIDE"), ["2601723"])

    def test_resolves_bracketed_metformin_brand_like_label(self):
        self.assertEqual(self.resolve_ids("GLYCOMET [METFORMIN HYDROCHLORIDE]"), ["6809"])

    def test_resolves_metformin_with_ignorable_suffix(self):
        self.assertEqual(self.resolve_ids("METFORMIN GA"), ["6809"])

    def test_resolves_synthroid_metformin_to_metformin(self):
        self.assertEqual(self.resolve_ids("SYNTHROID METFORMIN"), ["6809"])

    def test_resolves_metformin_brand_and_manufacturer_wrappers(self):
        for label in [
            "METFORMIN ACCORD",
            "Metformin accedo",
            "Novo-metformin",
            "Pro metformin",
            "METFORMIN ARROW LAB 500 mg, film-coated tablet",
            "METFORMIN CINFA 850 mg FILM-COATED TABLETS GENERIC, 50 tablets",
            "METFORMIN GASTRIC",
            "METFORMIN OSMOTIC",
            "Meem metformin hydrochloride",
            "Samjin metformin",
            "Glucophage/metformin",
        ]:
            self.assertEqual(self.resolve_ids(label), ["6809"], msg=label)

    def test_resolves_humalog_with_truncated_recombinant_bracket_text(self):
        self.assertEqual(
            self.resolve_ids("HUMALOG [INSULIN LISPRO, INSULIN LISPRO RECOMBINANT ((BACTERIA/ESCHERI"),
            ["86009"],
        )

    def test_resolves_insulin_combo_with_recombinant_noise_to_multi_in(self):
        resolved = resolve_name_to_ingredients(
            "INSULIN DEGLUDEC(GENETICAL RECOMBINATION)/INSULIN ASPART(GENETICAL REC",
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved[0], {"1670007", "51428"})

    def test_resolves_insulin_glargine_milliopen_noise(self):
        self.assertEqual(
            self.resolve_ids("Insulin Glargine BS Injection milliopen 300 IU per Kit"),
            ["274783"],
        )

    def test_resolves_flasp_insulin_typo_to_fiasp(self):
        self.assertEqual(self.resolve_ids("FLASP (INSULIN)"), ["51428"])

    def test_resolves_fiasp_and_degludec_combo(self):
        resolved = resolve_name_to_ingredients(
            "Insulin (fiasp and degludec, long acting and short acting)",
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved[0], {"1670007", "51428"})

    def test_generic_insulin_device_labels_can_expand(self):
        for label in ["Insulin Kwikpen", "insulin IV", "insulin solostar"]:
            resolved = self.resolve_ids(label)
            self.assertGreater(len(resolved), 1, msg=label)
            self.assertIn("274783", resolved, msg=label)

    def test_resolves_mixed_protamine_lispro_noise(self):
        self.assertEqual(
            self.resolve_ids("Mixed protamine zinc recombinant human insulin lispro injection (50R)"),
            ["86009"],
        )

    def test_resolves_correction_ssip_insulin_lispro(self):
        self.assertEqual(self.resolve_ids("correction/SSIP insulin lispro"), ["86009"])

    def test_resolves_single_character_typo(self):
        self.assertEqual(self.resolve_ids("ldulaglutide 4.5 mg Qweek"), ["1551291"])

    def test_resolves_mounjaro_formulation_wrappers(self):
        for label in ["MOUNJARO INJ 7.5/0.5", "MOUNJARO SOA 2.5MG/0.5ML", "Mounjano"]:
            self.assertEqual(self.resolve_ids(label), ["2601723"], msg=label)

    def test_resolves_ozempic_formulation_wrappers(self):
        for label in ["OZEMPIC DUALDOSE", "OZEMPIC INJ 2/1.5ML", "OZEMPIC INJ 2MG/3ML"]:
            self.assertEqual(self.resolve_ids(label), ["1991302"], msg=label)

    def test_resolves_trulicity_and_wegovy_wrappers(self):
        self.assertEqual(self.resolve_ids("Trulicity sop 1.5 mg/0.5 ml"), ["1551291"])
        self.assertEqual(self.resolve_ids("Wegovy fixdose"), ["1991302"])

    def test_resolves_embedded_glp1_target_aliases_from_faers_free_text(self):
        examples = {
            "INSULIN DEGLUDEC W/LIRAGLUTIDE": "475968",
            "Semaglutid": "1991302",
            "TRULICIY": "1551291",
            "OZ EMPIC": "1991302",
            "SAXEN DA": "475968",
            "Victozza": "475968",
            "Other therapeutic products ^Ozempic^": "1991302",
            "semaglutide compounded": "1991302",
        }
        for label, expected in examples.items():
            self.assertEqual(self.resolve_glp1_ids(label), [expected], msg=label)

    def test_glp1_prefilter_keeps_plain_text_variants(self):
        resolution = resolve_drug_list_to_ingredients(
            str(REPO_ROOT / "data" / "reference" / "glp1_faers_target_drugs.csv"),
            ingredient_vocab_path=str(REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_ingredient.csv"),
            ingredient_to_product_path=str(REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_ingredient_to_product.csv"),
            product_vocab_path=str(REPO_ROOT / "nSIDES for REAL-KG" / "vocab_rxnorm_product.csv"),
        )
        aliases = build_target_match_aliases(
            resolution["selected_ingredient_ids"],
            resolution["ingredient_name"],
            ingredient_brand_names=resolution["ingredient_brand_names"],
        )
        for label in [
            "INSULIN DEGLUDEC/LIRAGLUTIDE",
            "Semaglutid",
            "TRULICIY",
            "OZ EMPIC",
            "SAXEN DA",
        ]:
            self.assertTrue(row_may_match_target_alias(label, "", aliases), msg=label)

    def test_resolves_zepbound_variants_to_tirzepatide(self):
        for label in [
            "Zepbound 10mg 1x/week",
            "Zepbound 2.5 mg (helps asthma)",
            "Zepbound injection 0.5 mL under the skin once weekly for weight loss",
            "Zepbound Subcutaneous Solution",
            "Tirzep",
        ]:
            self.assertEqual(self.resolve_ids(label), ["2601723"], msg=label)

    def test_glp1_family_alias_does_not_resolve(self):
        resolved = self.resolve_ids("UNSPECIFIED GLP-1")
        self.assertGreater(len(resolved), 1)
        self.assertIn("1991302", resolved)

    def test_glp1_analogues_label_can_expand(self):
        resolved = self.resolve_ids("Glucagon-like peptide-1 (GLP-1) analogues")
        self.assertGreater(len(resolved), 1)
        self.assertIn("1991302", resolved)

    def test_compact_glp1_labels_can_expand(self):
        for label in ["GLP1", "GLP1-RA", "GLPID"]:
            resolved = self.resolve_ids(label)
            self.assertGreater(len(resolved), 1, msg=label)
            self.assertIn("1991302", resolved, msg=label)

    def test_ozemprazole_does_not_false_match_glp1(self):
        self.assertEqual(self.resolve_ids("ozemprazole"), [])

    def test_insulin_nos_can_still_expand(self):
        resolved = self.resolve_ids("INSULIN (NOS)")
        self.assertGreater(len(resolved), 1)
        self.assertIn("274783", resolved)

    def test_resolves_current_dailymed_semaglutide_titles(self):
        for label in [
            "WEGOVY (SEMAGLUTIDE) INJECTION, SOLUTION WEGOVY (SEMAGLUTIDE) TABLET",
            "OZEMPIC (ORAL SEMAGLUTIDE) TABLET RYBELSUS (ORAL SEMAGLUTIDE) TABLET",
        ]:
            self.assertEqual(self.resolve_ids(label), ["1991302"], msg=label)

    def test_resolves_current_dailymed_tirzepatide_titles(self):
        for label in [
            "MOUNJARO (TIRZEPATIDE) INJECTION, SOLUTION MOUNJARO KWIKPEN (TIRZEPATIDE) INJECTION, SOLUTION",
            "ZEPBOUND (TIRZEPATIDE) INJECTION, SOLUTION ZEPBOUND (TIRZEPATIDE) INJECTION, SOLUTION ZEPBOUND KWIKPEN (TIRZEPATIDE) INJECTION, SOLUTION",
        ]:
            self.assertEqual(self.resolve_ids(label), ["2601723"], msg=label)

    def test_resolves_current_dailymed_combo_titles(self):
        resolved = self.resolve_ids(
            "SOLIQUA 100/33 (INSULIN GLARGINE AND LIXISENATIDE) INJECTION, SOLUTION"
        )
        self.assertEqual(resolved, ["1440051", "274783"])
        resolved = self.resolve_ids(
            "XULTOPHY 100/3.6 (INSULIN DEGLUDEC AND LIRAGLUTIDE) INJECTION, SOLUTION"
        )
        self.assertEqual(resolved, ["1670007", "475968"])

    def test_combo_product_preserves_multiple_ingredients(self):
        resolved = resolve_drug_row_ingredient_ids(
            "JANUMET",
            "METFORMIN HYDROCHLORIDE\\SITAGLIPTIN PHOSPHATE",
            [],
            self.allowed_ingredient_ids,
            self.ingredient_name,
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved, ["593411", "6809"])

    def test_insulin_glp1_combo_preserves_multiple_ingredients(self):
        resolved = resolve_drug_row_ingredient_ids(
            "SOLIQUA 100/33",
            "INSULIN GLARGINE\\LIXISENATIDE",
            [],
            self.allowed_ingredient_ids,
            self.ingredient_name,
            self.ingredient_name_index,
            brand_name_index=self.brand_name_index,
        )
        self.assertEqual(resolved, ["1440051", "274783"])

    def test_release_index_builds_direct_ingredient_to_product_lookup(self):
        with TemporaryDirectory() as tmpdir:
            release_dir = Path(tmpdir) / "rrf"
            release_dir.mkdir()
            conso_path = release_dir / "RXNCONSO.RRF"
            rel_path = release_dir / "RXNREL.RRF"
            conso_path.write_text(
                "\n".join(
                    [
                        "|".join(["100", "", "", "", "", "", "Y", "", "", "", "", "RXNORM", "IN", "", "alpha"]),
                        "|".join(["200", "", "", "", "", "", "Y", "", "", "", "", "RXNORM", "SCDG", "", "alpha group"]),
                        "|".join(["201", "", "", "", "", "", "Y", "", "", "", "", "RXNORM", "SCD", "", "alpha 1 MG tablet"]),
                        "|".join(["202", "", "", "", "", "", "Y", "", "", "", "", "RXNORM", "SBD", "", "alpha 1 MG tablet [Brand]"]),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            rel_path.write_text(
                "\n".join(
                    [
                        "|".join(["100", "", "", "", "200", "", "", "has_ingredient", "", "", "RXNORM"]),
                        "|".join(["200", "", "", "", "201", "", "", "isa", "", "", "RXNORM"]),
                        "|".join(["201", "", "", "", "202", "", "", "tradename_of", "", "", "RXNORM"]),
                    ]
                )
                + "\n",
                encoding="utf-8",
            )

            release_index = load_rxnorm_release_index(str(release_dir))

            self.assertEqual(release_index["product_term_type"]["201"], "SCD")
            self.assertEqual(release_index["product_term_type"]["202"], "SBD")
            self.assertEqual(
                set(release_index["product_ids_by_ingredient"]["100"]),
                {"201", "202"},
            )


if __name__ == "__main__":
    unittest.main()
