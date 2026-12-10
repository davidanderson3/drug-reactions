import sys
import unittest
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "scripts"))

from build_dailymed_full_label_cache import extract_xml_sections  # noqa: E402


class DailyMedFullLabelCacheTests(unittest.TestCase):
    def test_extract_xml_sections_traverses_structured_body_wrappers(self):
        xml_bytes = b"""<?xml version="1.0" encoding="UTF-8"?>
<document xmlns="urn:hl7-org:v3">
  <component>
    <structuredBody>
      <component>
        <section>
          <title>5 WARNINGS AND PRECAUTIONS</title>
          <text>Warnings summary.</text>
          <component>
            <section>
              <title>5.1 Acute Pancreatitis</title>
              <text>Pancreatitis details.</text>
            </section>
          </component>
        </section>
      </component>
    </structuredBody>
  </component>
</document>
"""

        rows = extract_xml_sections(xml_bytes)

        self.assertEqual(
            rows,
            [
                {
                    "section_number": "5",
                    "section_title": "WARNINGS AND PRECAUTIONS",
                    "subsection_number": "5",
                    "subsection_title": "WARNINGS AND PRECAUTIONS",
                    "section_text": "Warnings summary.",
                    "source_mode": "xml",
                },
                {
                    "section_number": "5",
                    "section_title": "WARNINGS AND PRECAUTIONS",
                    "subsection_number": "5.1",
                    "subsection_title": "Acute Pancreatitis",
                    "section_text": "Pancreatitis details.",
                    "source_mode": "xml",
                },
            ],
        )


if __name__ == "__main__":
    unittest.main()
