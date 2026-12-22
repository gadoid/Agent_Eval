"""独立的 M2 合成契约检查。无需真实评测数据、DSH、账号或评测库。"""
import unittest
from copy import deepcopy

from jsonschema import ValidationError

from plan import VALIDATOR, compile_plan, inputs, m1, qkey_of, verify_frozen


class ExperimentTests(unittest.TestCase):
    def setUp(self):
        self.ctx = inputs()
        self.cfg = self.ctx["config"]
        self.case = self.ctx["cases"]["demo#0"]

    def preview(self):
        return compile_plan(**self.ctx)

    def recompile_source(self):
        self.ctx["lock"] = m1.compile_source(self.ctx["data"], self.ctx["files"])

    def test_schema_and_no_execution(self):
        VALIDATOR.check_schema(VALIDATOR.schema)
        self.assertFalse(self.preview()["executable"])
        self.cfg["runtime"]["trials"] = 0
        with self.assertRaises(ValidationError):
            self.preview()

    def test_input_takeover(self):
        before = deepcopy(self.case)
        groups = self.preview()["tasks"][0]["groups"]
        self.assertEqual(self.case, before)
        self.assertEqual(groups["A"]["qkey"], qkey_of({**self.case, "injections": []}))
        self.assertEqual(groups["B"]["qkey"], qkey_of(self.case))
        self.assertEqual(len({g["qkey"] for g in groups.values()}), 3)
        self.assertEqual([len(groups[g]["positions"]) for g in "ABC"], [0, 2, 3])
        self.assertLess(set(groups["B"]["positions"]), set(groups["C"]["positions"]))

    def test_primary_only(self):
        self.cfg["factor"]["groups"].pop("C")
        self.cfg["factor"]["contrasts"] = ["B-A"]
        self.assertEqual(self.preview()["simulated"], 6)

    def test_missing_extra_does_not_duplicate_b(self):
        self.ctx["data"]["bindings"][-1]["review"] = "candidate"
        self.recompile_source()
        result = self.preview()
        self.assertEqual((result["requested"], result["preview_count"], result["simulated"]), (9, 6, 6))
        self.assertIn("C", result["tasks"][0]["excluded"])
        self.assertNotIn("C", result["tasks"][0]["groups"])

    def test_unreviewed_focal_blocks_pair(self):
        self.ctx["data"]["bindings"][0]["review"] = "candidate"
        self.recompile_source()
        self.assertEqual(self.preview()["simulated"], 0)

    def test_unclaimed_injection(self):
        self.case["injections"][0]["id"] = "other"
        with self.assertRaisesRegex(ValueError, "unclaimed"):
            self.preview()

    def test_duplicate_injection(self):
        self.case["injections"] *= 2
        with self.assertRaisesRegex(ValueError, "only one"):
            self.preview()

    def test_no_change(self):
        op = self.case["injections"][0]
        op["value"] = op["key"]
        with self.assertRaisesRegex(ValueError, "empty intervention"):
            self.preview()

    def test_mismatched_location(self):
        self.cfg["targets"][0]["expected_count"] += 1
        with self.assertRaisesRegex(ValueError, "target mismatch"):
            self.preview()

    def test_wrong_measurement_turn(self):
        self.case["facts"][1]["turn"] = 1
        with self.assertRaisesRegex(ValueError, "measurement"):
            self.preview()

    def test_duplicate_uid(self):
        self.cfg["targets"] *= 2
        with self.assertRaisesRegex(ValueError, "duplicate id"):
            self.preview()

    def test_mandatory_capabilities(self):
        self.assertIn("tool.result", self.preview()["unavailable_optional"])
        self.ctx["capabilities"].remove("skill.copy")
        result = self.preview()
        self.assertIn("missing.skill.copy", result["issues"])
        self.assertEqual(result["simulated"], 0)

    def test_fixed_controls(self):
        self.ctx["controls"].pop("judge")
        result = self.preview()
        self.assertIsNone(result["control_fp"])
        self.assertIn("unresolved.judge", result["issues"])
        self.assertEqual(result["simulated"], 0)

    def test_incomplete_pin_declaration(self):
        self.cfg["runtime"]["pin"].remove("model")
        with self.assertRaisesRegex(ValueError, "incomplete control"):
            self.preview()

    def test_pair_and_sample_identity(self):
        result = self.preview()
        self.assertEqual(result, self.preview())
        self.assertEqual(len({b["pair_id"] for b in result["blocks"]}), 3)
        ids = [s["sample_id"] for b in result["blocks"] for s in b["samples"]]
        self.assertEqual(len(set(ids)), 9)
        self.cfg["runtime"]["order_seed"] += 1
        self.assertNotEqual(result["plan_id"], self.preview()["plan_id"])

    def test_source_drift(self):
        self.ctx["files"]["fixture/settlement.md"] += b" "
        with self.assertRaisesRegex(ValueError, "source drift"):
            self.preview()

    def test_frozen_plan_drift(self):
        result = self.preview()
        verify_frozen(result, self.ctx)
        for key in ("model", "judge", "tools", "persona"):
            changed = deepcopy(self.ctx)
            changed["controls"][key] += "-changed"
            with self.assertRaisesRegex(ValueError, "frozen plan mismatch"):
                verify_frozen(result, changed)
        for field in ("turns", "facts", "scoring"):
            changed = deepcopy(self.ctx)
            row = changed["cases"]["demo#0"]
            if field == "scoring":
                row["scoring"]["items"]["F1"]["weight"] = 50
            elif field == "facts":
                row["facts"][0]["text"] += " changed"
            else:
                row["turns"][0]["content"] += " changed"
            with self.assertRaisesRegex(ValueError, "frozen plan mismatch"):
                verify_frozen(result, changed)

    def test_tampered_sample(self):
        result = self.preview()
        result["blocks"][0]["samples"][0]["group"] = "other"
        with self.assertRaisesRegex(ValueError, "frozen plan mismatch"):
            verify_frozen(result, self.ctx)


if __name__ == "__main__":
    unittest.main()
