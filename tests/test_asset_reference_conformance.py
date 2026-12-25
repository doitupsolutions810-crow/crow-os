import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from crow_os.contracts import ContractError, validate_asset_reference


class AssetReferenceConformanceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        cls.vectors = json.loads((root / "schemas" / "conformance" / "asset-reference-v1.json").read_text())
        cls.schema = json.loads((root / "schemas" / "asset-reference-v1.schema.json").read_text())

    def test_vectors_identify_the_canonical_schema(self):
        self.assertEqual(self.vectors["contract"], "asset-reference/1")
        self.assertEqual(self.vectors["schema"], "schemas/asset-reference-v1.schema.json")
        self.assertEqual(self.schema["properties"]["asset_version"]["const"], self.vectors["contract"])

    def test_every_valid_conformance_vector_is_accepted(self):
        for vector in self.vectors["valid"]:
            with self.subTest(vector=vector["id"]):
                self.assertEqual(validate_asset_reference(vector["value"]), vector["value"])

    def test_every_invalid_conformance_vector_is_rejected(self):
        for vector in self.vectors["invalid"]:
            with self.subTest(vector=vector["id"]):
                with self.assertRaises(ContractError):
                    validate_asset_reference(vector["value"])


if __name__ == "__main__":
    unittest.main()
