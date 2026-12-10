#!/usr/bin/env python3
import argparse
import os
import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

from _glp1_reference import DEFAULT_GLP1_REFERENCE_PATH
from _paths import repo_path
from _source_requirements import require_sources


def parse_args():
    parser = argparse.ArgumentParser(
        description="Build the GLP-1 OnSIDES report from a fresh US DailyMed-based OnSIDES rerun path."
    )
    parser.add_argument(
        "--onsides-dir",
        type=Path,
        default=repo_path("onsides"),
        help="Path to the local OnSIDES workspace.",
    )
    parser.add_argument(
        "--fresh-bundle-dir",
        type=Path,
        default=repo_path("outputs", "fresh_onsides_us_bundle"),
        help="Staging directory for the fresh US OnSIDES CSV bundle used by the report build.",
    )
    parser.add_argument(
        "--offsides-cached-dir",
        type=Path,
        default=repo_path("nSIDES for REAL-KG"),
        help="Directory containing the cached OFFSIDES.csv used for combined evidence rows.",
    )
    parser.add_argument(
        "--glp1-reference",
        type=Path,
        default=DEFAULT_GLP1_REFERENCE_PATH,
        help="CSV reference file used to define the GLP-1 ingredient set.",
    )
    parser.add_argument(
        "--glp1-base-out",
        type=Path,
        default=repo_path("outputs", "tables", "glp1_target_nsides.csv"),
        help="Output base CSV path for the fresh GLP-1 nSIDES table.",
    )
    parser.add_argument(
        "--glp1-mapped-out",
        type=Path,
        default=repo_path("outputs", "tables", "glp1_target_nsides_snomed.csv"),
        help="Output mapped CSV path for the fresh GLP-1 nSIDES table.",
    )
    parser.add_argument(
        "--run-us-refresh",
        action="store_true",
        help="Refresh US DailyMed downloads and reparse labels before the US-only OnSIDES rerun.",
    )
    parser.add_argument(
        "--network-path",
        type=Path,
        default=None,
        help="Override the model directory passed to the US-only OnSIDES rerun Snakefile.",
    )
    parser.add_argument(
        "--weights-path",
        type=Path,
        default=None,
        help="Override the model weights file passed to the US-only OnSIDES rerun Snakefile.",
    )
    parser.add_argument(
        "--mrconso-path",
        type=Path,
        default=repo_path("nSIDES for REAL-KG", "MRCONSO.RRF"),
        help="Path to the UMLS MRCONSO.RRF file used for MedDRA vocabulary expansion.",
    )
    parser.add_argument(
        "--ohdsi-concept-path",
        type=Path,
        default=repo_path("data", "reference", "ohdsi", "CONCEPT.csv"),
        help="Path to OHDSI CONCEPT.csv.",
    )
    parser.add_argument(
        "--ohdsi-concept-relationship-path",
        type=Path,
        default=repo_path("data", "reference", "ohdsi", "CONCEPT_RELATIONSHIP.csv"),
        help="Path to OHDSI CONCEPT_RELATIONSHIP.csv.",
    )
    return parser.parse_args()


def run_command(command, workdir: Path, env=None):
    subprocess.run(command, check=True, cwd=workdir, env=env)


def _resolve_snakemake_python(command):
    if len(command) >= 3 and command[1:3] == ["-m", "snakemake"]:
        return Path(command[0])
    executable = Path(command[0])
    try:
        first_line = executable.read_text(encoding="utf-8").splitlines()[0]
    except Exception:
        return None
    if not first_line.startswith("#!"):
        return None
    python_path = first_line[2:].strip().split()
    if not python_path:
        return None
    return Path(python_path[0])


def validate_onsides_runtime(command, onsides_dir: Path):
    python_path = _resolve_snakemake_python(command)
    if python_path is None or not python_path.exists():
        return
    env = os.environ.copy()
    onsides_src = str(onsides_dir / "src")
    existing_pythonpath = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = onsides_src if not existing_pythonpath else f"{onsides_src}{os.pathsep}{existing_pythonpath}"
    probe = subprocess.run(
        [
            str(python_path),
            "-c",
            (
                "import importlib.util; "
                "mods=['onsides','ahocorasick','polars','torch','sqlmodel','bs4']; "
                "missing=[m for m in mods if importlib.util.find_spec(m) is None]; "
                "print('\\n'.join(missing))"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
        env=env,
    )
    missing = [line.strip() for line in probe.stdout.splitlines() if line.strip()]
    if missing:
        missing_text = ", ".join(missing)
        raise RuntimeError(
            "The selected OnSIDES runtime is missing required Python packages "
            f"({missing_text}). Fresh OnSIDES reruns need the OnSIDES environment from "
            f"{onsides_dir / 'pyproject.toml'} (Python >= 3.12). "
            f"Selected runtime: {python_path}. "
            "Set up an environment for the onsides workspace, for example by creating "
            "`onsides/.venv` and installing the project there, then rerun this script."
        )


def resolve_snakemake(onsides_dir: Path):
    candidate_paths = [
        shutil.which("snakemake"),
        str(Path(sys.executable).with_name("snakemake")),
        str(onsides_dir / ".venv" / "bin" / "snakemake"),
        str(repo_path("tools", "miniforge3", "bin", "snakemake")),
    ]
    for candidate in candidate_paths:
        if candidate and Path(candidate).exists():
            command = [candidate]
            validate_onsides_runtime(command, onsides_dir)
            return command
    if importlib.util.find_spec("snakemake") is not None:
        command = [sys.executable, "-m", "snakemake"]
        validate_onsides_runtime(command, onsides_dir)
        return command
    raise FileNotFoundError(
        "Could not find a runnable 'snakemake'. Checked PATH, the current Python environment, "
        f"{onsides_dir / '.venv' / 'bin' / 'snakemake'}, and "
        f"{repo_path('tools', 'miniforge3', 'bin', 'snakemake')}."
    )


def symlink_or_copy(src: Path, dst: Path):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        if dst.is_dir() and not dst.is_symlink():
            shutil.rmtree(dst)
        else:
            dst.unlink()
    try:
        dst.symlink_to(src)
    except OSError:
        shutil.copy2(src, dst)


def build_onsides_env(onsides_dir: Path):
    env = os.environ.copy()
    runtime_root = Path(repo_path("outputs", ".runtime", "fresh_onsides"))
    home_dir = runtime_root / "home"
    tmp_dir = runtime_root / "tmp"
    cache_dir = runtime_root / "cache"
    state_dir = runtime_root / "state"
    hf_home = cache_dir / "huggingface"
    for directory in (home_dir, tmp_dir, cache_dir, state_dir, hf_home):
        directory.mkdir(parents=True, exist_ok=True)

    existing_pythonpath = env.get("PYTHONPATH", "")
    onsides_src = str(onsides_dir / "src")
    env["PYTHONPATH"] = (
        onsides_src
        if not existing_pythonpath
        else f"{onsides_src}{os.pathsep}{existing_pythonpath}"
    )
    env["HOME"] = str(home_dir)
    env["TMPDIR"] = str(tmp_dir)
    env["XDG_CACHE_HOME"] = str(cache_dir)
    env["XDG_STATE_HOME"] = str(state_dir)
    env["HF_HOME"] = str(hf_home)
    env["TRANSFORMERS_CACHE"] = str(hf_home / "transformers")
    return env


def with_snakemake_defaults(command):
    return [*command, "--cores", "1"]


def resolve_onsides_asset_path(path: Optional[Path], onsides_dir: Path, relative_default: str) -> Path:
    candidate = Path(relative_default) if path is None else path
    if not candidate.is_absolute():
        candidate = onsides_dir / candidate
    return candidate.resolve()


def validate_onsides_model_assets(args, onsides_dir: Path):
    network_path = resolve_onsides_asset_path(
        args.network_path,
        onsides_dir,
        "models/microsoft/BiomedNLP-PubMedBERT-base-uncased-abstract",
    )
    weights_path = resolve_onsides_asset_path(
        args.weights_path,
        onsides_dir,
        "models/bestepoch-bydrug-PMB_14-ALL-125-all_222_24_25_1e-06_256_32.pth",
    )
    missing = []
    if not network_path.exists():
        missing.append(f"transformer model directory: {network_path}")
    if not weights_path.exists():
        missing.append(f"trained weights file: {weights_path}")
    if missing:
        raise RuntimeError(
            "Fresh OnSIDES reruns require local model assets that are not present in this checkout. "
            + "Missing "
            + "; ".join(missing)
            + ". Place the assets under the onsides workspace or rerun with "
            "`--network-path /abs/path/to/model_dir --weights-path /abs/path/to/weights.pth`."
        )
    return network_path, weights_path


def ensure_runtime_duckdb_cli(env, python_path: Path):
    runtime_root = Path(env["HOME"]).parent
    bin_dir = runtime_root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    duckdb_cli = bin_dir / "duckdb"
    duckdb_cli.write_text(
        "\n".join(
            [
                f"#!{python_path}",
                "import sys",
                "import duckdb",
                "",
                "def main():",
                "    args = sys.argv[1:]",
                '    database = ":memory:"',
                "    if args and not args[0].startswith('-'):",
                "        database = args.pop(0)",
                "    if args:",
                "        raise SystemExit(f'Unsupported duckdb args: {args}')",
                "    sql = sys.stdin.read()",
                "    con = duckdb.connect(database)",
                "    try:",
                "        if sql.strip():",
                "            con.execute(sql)",
                "    finally:",
                "        con.close()",
                "",
                "if __name__ == '__main__':",
                "    main()",
                "",
            ]
        ),
        encoding="utf-8",
    )
    duckdb_cli.chmod(0o755)
    existing_path = env.get("PATH", "")
    env["PATH"] = str(bin_dir) if not existing_path else f"{bin_dir}{os.pathsep}{existing_path}"


def stage_onsides_reference_inputs(args, onsides_dir: Path):
    data_dir = onsides_dir / "data"
    omop_dir = data_dir / "omop_vocab"
    data_dir.mkdir(parents=True, exist_ok=True)
    omop_dir.mkdir(parents=True, exist_ok=True)
    symlink_or_copy(args.mrconso_path.resolve(), data_dir / "mrconso.rrf")
    symlink_or_copy(args.ohdsi_concept_path.resolve(), omop_dir / "CONCEPT.csv")
    symlink_or_copy(
        args.ohdsi_concept_relationship_path.resolve(),
        omop_dir / "CONCEPT_RELATIONSHIP.csv",
    )


def build_fresh_bundle(args):
    onsides_dir = args.onsides_dir.resolve()
    raw_snakemake_cmd = resolve_snakemake(onsides_dir)
    snakemake_cmd = with_snakemake_defaults(raw_snakemake_cmd)
    onsides_env = build_onsides_env(onsides_dir)
    snakemake_python = _resolve_snakemake_python(raw_snakemake_cmd)
    if snakemake_python is not None:
        ensure_runtime_duckdb_cli(onsides_env, snakemake_python)
    stage_onsides_reference_inputs(args, onsides_dir)
    if args.run_us_refresh:
        run_command(
            [*snakemake_cmd, "-s", "snakemake/us/download/Snakefile", "--resources", "jobs=1"],
            onsides_dir,
            env=onsides_env,
        )
    run_command([*snakemake_cmd, "-s", "snakemake/us/parse/Snakefile"], onsides_dir, env=onsides_env)
    network_path, weights_path = validate_onsides_model_assets(args, onsides_dir)

    rerun_cmd = [*snakemake_cmd, "-s", "snakemake/onsides/us_fresh_export/Snakefile"]
    config_args = []
    config_args.append(f"network_path={network_path}")
    config_args.append(f"weights_path={weights_path}")
    if config_args:
        rerun_cmd.extend(["--config", *config_args])
    run_command(rerun_cmd, onsides_dir, env=onsides_env)

    data_dir = args.fresh_bundle_dir.resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    fresh_csv_dir = onsides_dir / "database" / "csv"
    for filename in (
        "product_adverse_effect.csv",
        "product_to_rxnorm.csv",
        "vocab_rxnorm_ingredient.csv",
        "vocab_rxnorm_ingredient_to_product.csv",
    ):
        if not (fresh_csv_dir / filename).exists():
            raise FileNotFoundError(f"Expected fresh OnSIDES export file was not created: {fresh_csv_dir / filename}")
        symlink_or_copy(fresh_csv_dir / filename, data_dir / filename)
    symlink_or_copy(args.offsides_cached_dir / "OFFSIDES.csv", data_dir / "OFFSIDES.csv")


def build_glp1_tables_and_reports(args):
    glp1_base = args.glp1_base_out.resolve()
    glp1_mapped = args.glp1_mapped_out.resolve()
    glp1_base.parent.mkdir(parents=True, exist_ok=True)
    glp1_mapped.parent.mkdir(parents=True, exist_ok=True)

    run_command(
        [
            sys.executable,
            str(repo_path("scripts", "build_drugs_label_offsides_report.py")),
            "--data-dir",
            str(args.fresh_bundle_dir.resolve()),
            "--drug-list",
            str(args.glp1_reference.resolve()),
            "--drug-rxcui-column",
            "RxCUI",
            "--drug-name-column",
            "Drug",
            "--output",
            str(glp1_base),
            "--no-evidence-output",
            str(repo_path("outputs", "tables", "glp1_target_no_label_or_offsides_evidence.csv")),
        ],
        repo_path(),
    )
    run_command(
        [
            sys.executable,
            str(repo_path("scripts", "map_drug_effect_pairs_snomed.py")),
            "--in",
            str(glp1_base),
            "--out",
            str(glp1_mapped),
        ],
        repo_path(),
    )
    run_command(
        [
            sys.executable,
            str(repo_path("scripts", "build_nsides_source_reports.py")),
            "--base-in",
            str(glp1_base),
            "--mapped-in",
            str(glp1_mapped),
            "--preset",
            "glp1",
            "--glp1-reference",
            str(args.glp1_reference.resolve()),
        ],
        repo_path(),
    )


def main():
    args = parse_args()
    require_sources(
        "scripts/build_fresh_onsides_glp1_report.py",
        [
            {
                "path": args.offsides_cached_dir / "OFFSIDES.csv",
                "label": "Cached OFFSIDES.csv",
                "source_key": "derived_faers_pairs",
                "flag": "--offsides-cached-dir",
            },
            {
                "path": args.glp1_reference,
                "label": "GLP-1 reference CSV",
                "source_key": "derived_faers_pairs",
                "flag": "--glp1-reference",
            },
            {
                "path": args.mrconso_path,
                "label": "UMLS MRCONSO.RRF",
                "source_key": "umls_mrconso",
                "flag": "--mrconso-path",
            },
            {
                "path": args.ohdsi_concept_path,
                "label": "OHDSI CONCEPT.csv",
                "source_key": "ohdsi_vocab",
                "flag": "--ohdsi-concept-path",
            },
            {
                "path": args.ohdsi_concept_relationship_path,
                "label": "OHDSI CONCEPT_RELATIONSHIP.csv",
                "source_key": "ohdsi_vocab",
                "flag": "--ohdsi-concept-relationship-path",
            },
        ],
    )
    build_fresh_bundle(args)
    build_glp1_tables_and_reports(args)


if __name__ == "__main__":
    main()
