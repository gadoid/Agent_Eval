"""只访问合成样例。使用 python -B doc/22-source/verify.py -v 运行。"""
import unittest
from copy import deepcopy

from jsonschema import ValidationError

from reference import VALIDATOR, capabilities, compile_source, discover, examples, lookup, select


class SourceContract(unittest.TestCase):
    def setUp(self):
        self.data, self.files = examples()
        self.lock = self.compile()

    def compile(self):
        return compile_source(self.data, self.files)

    def test_schema(self):
        VALIDATOR.check_schema(VALIDATOR.schema)
        self.data["sample_id"] = "not-source"
        with self.assertRaises(ValidationError):
            self.compile()

    def test_lookup_both_directions_and_utf8(self):
        locations = lookup(self.lock, information="deposit.deadline")
        self.assertEqual(len(locations), 2)
        self.assertEqual(locations, lookup(self.lock, component="skill.settlement"))
        self.assertEqual(len({r["id"] for r in locations}), 2)
        for row in locations:
            text = self.files["fixture/settlement.md"][row["start"]:row["end"]]
            self.assertEqual(text.decode(), "最长回款期限 T+5")
        self.assertEqual(locations, select(self.lock, self.data, self.files, ["deadline.tables"]))

    def test_already_present_is_not_the_target(self):
        air, = select(self.lock, self.data, self.files, ["divisor.air"])
        express, = lookup(self.lock, information="express.divisor")
        self.assertEqual(air["component"], express["component"])
        blob = self.files["fixture/logistics.md"]
        replacement = "体积除以 5000".encode()
        self.assertIn(replacement, blob)
        self.assertNotEqual(replacement, blob[air["start"]:air["end"]])
        self.assertEqual(replacement, blob[express["start"]:express["end"]])

    def test_count_mismatch(self):
        self.data["bindings"][0]["locator"]["expected_count"] = 7
        with self.assertRaisesRegex(ValueError, "count mismatch"):
            self.compile()

    def test_drift_even_if_match_count_unchanged(self):
        self.files["fixture/settlement.md"] += b"\n"
        with self.assertRaisesRegex(ValueError, "stale snapshot"):
            select(self.lock, self.data, self.files, ["deadline.tables"])

    def test_no_implicit_approval(self):
        for state in ("candidate", "rejected", "stale"):
            self.data["bindings"][2]["review"] = state
            with self.assertRaisesRegex(ValueError, "unreviewed binding"):
                select(self.compile(), self.data, self.files, ["divisor.express"])

    def test_duplicate_registration(self):
        self.data["definitions"].append(deepcopy(self.data["definitions"][0]))
        with self.assertRaisesRegex(ValueError, "duplicate id"):
            self.compile()

    def test_catalog_extensions(self):
        for name in ("memory", "tool"):
            d = next(d for d in self.data["definitions"] if d["id"] == name)
            self.assertEqual(capabilities(d, set()), {"source.index"})
            self.data["bindings"][0]["component"] = next(
                c["id"] for c in self.data["components"] if c["definition"].startswith(name + "@"))
            with self.assertRaisesRegex(ValueError, "missing capability"):
                self.compile()

    def test_new_type_uses_existing_handler(self):
        d = dict(self.data["definitions"][1], id="future", provides=["source.index", "source.locate"])
        self.data["definitions"].append(d)
        self.data["components"][-1]["definition"] = "future@1.0.0"
        self.assertNotEqual(self.compile()["source_fp"], self.lock["source_fp"])
        self.assertEqual(capabilities(d, set()), {"source.index"})
        d["implementation_ref"] = "not-installed"
        self.assertEqual(capabilities(d, set()), set())

    def test_missing_prerequisite(self):
        self.assertEqual(capabilities(self.data["definitions"][0], set()), set())

    def test_dangling_relation(self):
        self.data["relations"][0]["to"] = "missing"
        with self.assertRaisesRegex(ValueError, "dangling relation"):
            self.compile()

    def test_overlapping_locations(self):
        self.data["bindings"].append(dict(self.data["bindings"][0], id="copy"))
        with self.assertRaisesRegex(ValueError, "overlap"):
            select(self.compile(), self.data, self.files, ["deadline.tables", "copy"])

    def test_order_independent(self):
        for key in ("definitions", "bindings", "components", "information"):
            self.data[key].reverse()
        self.assertEqual(self.lock, self.compile())

    def test_tampered_span(self):
        self.lock["occurrences"][0]["end"] += 3
        with self.assertRaisesRegex(ValueError, "stale snapshot"):
            select(self.lock, self.data, self.files, ["deadline.tables"])

    def test_inventory_delta(self):
        self.data["components"][-1]["id"] = "memory.new"
        self.files["fixture/tool.json"] = b'{"name":"quote","input":"order_id"}'
        self.assertEqual(discover(self.lock, self.compile()),
                         dict(added=["memory.new"], removed=["memory.session"], changed=["tool.quote"]))

    def test_review_change_is_not_component_change(self):
        self.data["bindings"][-1]["review"] = "confirmed"
        updated = self.compile()
        self.assertEqual(next(b for b in self.lock["bindings"] if b["id"] == "divisor.express")["review"],
                         "candidate")
        self.assertNotEqual(self.lock["source_fp"], updated["source_fp"])
        self.assertEqual(discover(self.lock, updated), dict(added=[], removed=[], changed=[]))


if __name__ == "__main__":
    unittest.main()
