"""M4 离线回归。验证结果来源、缺失语义、比较方向及版本隔离。"""
from copy import deepcopy
import unittest
from unittest.mock import patch

import analyze as a


def block(uid, trial, **cells):
    return dict(uid=uid, trial=trial, pair_id=f"{uid}/{trial}",
                cells={k: dict(value=v, reason="missing" if v is None else None)
                       for k, v in cells.items()})


class Estimator(unittest.TestCase):
    def test_task_weighting(self):
        rows = [block("u", 1, A=0, B=1)] + [block("v", i, A=1, B=0) for i in (1, 2, 3)]
        c = a.summarize(rows, "B", "A")
        self.assertEqual((c["delta_pp"], c["valid_tasks"], c["valid"]), (0, 2, 4))

    def test_ineligible_c(self):
        c = a.summarize([block("u", 1, B=0), block("v", 1, B=1, C=0)], "C", "B")
        self.assertEqual((c["eligible"], c["ineligible"], c["delta_pp"]), (1, 1, -100))

    def test_all_missing_task(self):
        rows = [block("u", 1, A=None, B=None), block("v", 1, A=0, B=1)]
        c = a.summarize(rows, "B", "A")
        self.assertEqual((c["valid_tasks"], c["eligible_tasks"]), (1, 2))
        self.assertEqual((c["delta_pp"], c["bounds_pp"]), (100, [0, 100]))

    def test_missing_baseline(self):
        c = a.summarize([block("u", 1, B=0, A=None), block("u", 2, B=1, A=1)], "B", "A")
        self.assertEqual(c["bounds_pp"], [-50, 0])

    def test_no_eligible_pair(self):
        c = a.summarize([block("u", 1, A=0, B=0)], "C", "B")
        self.assertEqual((c["eligible"], c["delta_pp"], c["bounds_pp"]), (0, None, None))


class Analysis(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = a.m3.run_demo()
        cls.bundle = a.inputs(cls.raw)
        cls.answers, cls.review = a.fixture(cls.bundle, a.read_yaml(a.HERE / "example.yaml"))

    def test_no_answers(self):
        r = a.analyze(self.bundle)
        self.assertFalse(r["business_result"])
        for c in r["contrasts"].values():
            self.assertEqual((c["valid"], c["delta_pp"]), (0, None))

    def test_example(self):
        r = a.analyze(self.bundle, self.answers)
        ba, cb = r["contrasts"].values()
        self.assertEqual((ba["valid"], ba["delta_pp"]), (2, 50))
        self.assertEqual(ba["bounds_pp"], [33.333333, 66.666667])
        self.assertEqual((cb["valid"], cb["delta_pp"]), (1, 0))
        self.assertEqual(cb["pairs"][1]["missing"], {"C": "no_answer"})
        self.assertEqual(ba["pairs"][2]["missing"], {"B": "undecided"})

    def test_review_reuses_answers(self):
        with patch.object(a.m3, "run_demo", side_effect=AssertionError):
            old = a.analyze(self.bundle, self.answers)
            new = a.analyze(self.bundle, self.answers, self.review)
            self.assertEqual(old, a.analyze(self.bundle, self.answers))
        self.assertNotEqual(old["analysis_id"], new["analysis_id"])
        self.assertEqual(old["plan_id"], new["plan_id"])
        self.assertEqual(new["contrasts"]["B-A"]["delta_pp"], 33.333333)
        self.assertEqual(new["contrasts"]["C-B"]["delta_pp"], 50)
        cell = new["blocks"][2]["cells"]["B"]
        self.assertEqual((cell["verdict"], cell["effective"]), ("undecided", "未采信"))

    def test_attempt_count(self):
        r = a.analyze(self.bundle, self.answers)
        b = r["counts"]["B"]
        self.assertEqual((b["attempts"], b["planned"], b["timeouts"], b["undecided"]), (4, 3, 1, 1))

    def test_timeout_cannot_supply_answer(self):
        x = deepcopy(self.answers)
        failed = next(r for r in self.raw["attempts"] if r["status"] == "simulated_timeout")
        x[failed["sample_id"]]["attempt_id"] = failed["attempt_id"]
        with self.assertRaisesRegex(ValueError, "answer attempt"):
            a.analyze(self.bundle, x)

    def test_duplicate_attempt(self):
        raw = deepcopy(self.raw)
        raw["attempts"].append(raw["attempts"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            a.inputs(raw)

    def test_mixed_pair(self):
        raw = deepcopy(self.raw)
        raw["attempts"][0]["pair_id"] = "wrong"
        with self.assertRaisesRegex(ValueError, "pair mismatch"):
            a.inputs(raw)

    def test_unplanned(self):
        with self.assertRaisesRegex(ValueError, "unplanned answer"):
            a.analyze(self.bundle, {**self.answers, "extra": {}})

    def test_stale_receipt(self):
        raw = deepcopy(self.raw)
        raw["attempts"][0]["files"][0]["after_fp"] = "wrong"
        with self.assertRaisesRegex(ValueError, "evidence mismatch"):
            a.inputs(raw)

    def test_absent_attempt(self):
        raw = deepcopy(self.raw)
        last = raw["attempts"].pop()
        report = a.analyze(a.inputs(raw))
        self.assertEqual(report["counts"][last["group"]]["no_attempt"], 1)

    def test_exhausted_timeout(self):
        raw = deepcopy(self.raw)
        raw["attempts"] = raw["attempts"][:raw["interrupted_after"]]
        result = a.analyze(a.inputs(raw))
        self.assertEqual(result["counts"]["B"]["timeout"], 1)
        self.assertIsNone(result["contrasts"]["B-A"]["delta_pp"])
        self.assertEqual(list(a.reports(raw)), ["copies"])

    def test_changed_timeout(self):
        raw = deepcopy(self.raw)
        failed = next(r for r in raw["attempts"] if r["status"] == "simulated_timeout")
        failed["status"] = "copy_verified"
        with self.assertRaisesRegex(ValueError, "inconsistent demo receipt"):
            a.inputs(raw)

    def test_policy_drift(self):
        x = deepcopy(self.bundle)
        x["policy"]["evaluator"]["judge"] = "other"
        with self.assertRaisesRegex(ValueError, "policy drift"):
            a.analyze(x, self.answers)

    def test_mixed_verdict(self):
        x = deepcopy(self.answers)
        next(iter(x.values()))["policy_fp"] = "other"
        with self.assertRaisesRegex(ValueError, "incompatible verdict"):
            a.analyze(self.bundle, x)

    def test_stale_review(self):
        x = deepcopy(self.answers)
        x[self.review["sample_id"]]["text"] = "已变更"
        with self.assertRaisesRegex(ValueError, "invalid review"):
            a.analyze(self.bundle, x, self.review)

    def test_unknown_criteria(self):
        x = deepcopy(self.answers)
        del x[self.review["sample_id"]]["criteria"]["C2"]
        self.assertEqual(a.analyze(self.bundle, x)["contrasts"]["B-A"]["valid"], 2)

    def test_duplicate_synthetic_answer(self):
        example = a.read_yaml(a.HERE / "example.yaml")
        example["answers"].append(example["answers"][0])
        with self.assertRaisesRegex(ValueError, "duplicate"):
            a.fixture(self.bundle, example)


if __name__ == "__main__":
    unittest.main()
