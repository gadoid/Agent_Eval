"""M5 本地核验。不会调用模型或更改评测库。"""
from copy import deepcopy
import unittest

import pilot as p
import report as r


class Business(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = r.summarize()
        cls.glm = cls.report["previous_attempts"] or cls.report["attempts"]
        cls.scope = p.read_yaml(p.SCOPE)
        cls.files = p.sources(p.read_yaml(p.PROFILE))
        cls.row = p.m3.plan.inputs(True)["cases"][cls.scope["uid"]]

    def test_scope(self):
        p.scope_check(self.scope,self.row,self.files[self.scope["origin"]])
        self.assertEqual(len(self.scope["ranges"]),6)

    def test_changed_source(self):
        with self.assertRaisesRegex(ValueError,"source drift"):
            p.scope_check(self.scope,self.row,b" "+self.files[self.scope["origin"]])

    def test_changed_prompt(self):
        row = deepcopy(self.row)
        row["turns"][1]["content"] = "请再查一下"
        with self.assertRaisesRegex(ValueError,"case drift"):
            p.scope_check(self.scope,row,self.files[self.scope["origin"]])

    def test_unreviewed(self):
        with self.assertRaisesRegex(ValueError,"missing approval"):
            p.scope_check({**self.scope,"review":"candidate"},self.row,self.files[self.scope["origin"]])

    def test_coverage(self):
        rows = self.report["coverage"]
        self.assertEqual((len(rows),sum(t["hits"] for t in rows)),(10,25))
        self.assertEqual(sum(t["status"]=="confirmed_scope" for t in rows),1)

    def test_copy(self):
        a,b = (self.report["checks"][g] for g in "AB")
        self.assertEqual((a["files"],b["files"],a["changes"],b["changes"]),(39,39,0,6))
        self.assertEqual((a["provider"]["before"],b["provider"]["after"]),(6,6))
        self.assertNotEqual(a["tree_fp"],b["tree_fp"])

    def test_failed_starts(self):
        first,second = self.glm[:2]
        self.assertEqual(first["groups"]["B"]["error"],"unknown prompt variable")
        self.assertEqual(second["groups"]["B"]["error"],"ACCOUNT_SIGN_IN_REQUIRED")
        for run in [first,second]:
            self.assertEqual(run["groups"]["A"]["status"],"not_started")
            self.assertIsNone(r.compare("id",run["groups"])["delta_pp"])

    def test_account_attempts(self):
        evaluation, desktop = self.glm[2:4]
        self.assertEqual(evaluation["groups"]["B"]["error"],"account-sign-in-required")
        self.assertEqual(desktop["groups"]["B"]["replayed_error"],"account-quota")
        for attempt in (evaluation,desktop):
            b = attempt["groups"]["B"]
            self.assertEqual((b["status"],b["completed_turns"],b["tokens"],b["answer"]),("error",0,0,False))
            self.assertEqual(attempt["groups"]["A"]["status"],"not_started")
            self.assertIsNone(r.compare("id",attempt["groups"])["delta_pp"])

    def test_account_scope_drift(self):
        with self.assertRaisesRegex(ValueError,"account scope drift"):
            p.check_transition(p.read(p.ARCHIVE/"plan.json"),p.read(p.RECOVERY/"plan.json"))

    def test_receipt_drift(self):
        old = p.read(p.ARCHIVE/"plan.json")
        old["live"] = False
        with self.assertRaisesRegex(ValueError,"previous receipt drift"):
            p.check_transition(old,p.read(p.EVAL_AUTH/"plan.json"))

    def test_historical(self):
        rows = self.report["historical_B_only"]
        self.assertEqual(len(rows),len({(x["run_id"],x["episode_id"]) for x in rows}))
        self.assertTrue(all(x["loaded"] for x in rows))

    def test_flash_evidence(self):
        flash, = self.report["attempts"]
        self.assertNotEqual(flash["pair_id"], self.glm[-1]["pair_id"])
        self.assertEqual(flash["model"],"deepseek-v4-flash")
        self.assertEqual(self.report["order"],["B","A"])
        self.assertEqual(self.report["verdicts"],{"A":"未采信","B":"采信"})
        self.assertEqual((self.report["judged_pairs"],self.report["delta_pp"]),(1,100))
        self.assertTrue(all(g["target_loaded_turn1"] for g in flash["groups"].values()))
        self.assertTrue(flash["groups"]["B"]["J1_observed_turn1"])
        self.assertIsNone(flash["groups"]["A"]["J1_observed_turn1"])

    def test_flash_no_replay(self):
        with self.assertRaisesRegex(ValueError,"already attempted"):
            p.check_flash_start()

    def test_flash_model_drift(self):
        plan = p.read(p.FLASH/"plan.json")
        plan["controls"]["model"] = "glm-5.3-flash"
        with self.assertRaisesRegex(ValueError,"Flash controls drift"):
            p.check_flash(plan,self.files)

    def test_no_replay(self):
        with self.assertRaisesRegex(ValueError,"already attempted"):
            p.check_recovery()


class Review(unittest.TestCase):
    def setUp(self):
        self.groups = {g:dict(status="ok",tools="same",session_id=g,record_fp=g) for g in "AB"}
        self.review = dict(pair_id="p",turn=2,item="X1",
                           A=dict(record_fp="A",reason="纠正",C1="满足",C2="不满足"),
                           B=dict(record_fp="B",reason="采信",C1="满足",C2="满足"))

    def test_pending(self):
        self.assertIsNone(r.compare("p",self.groups)["delta_pp"])

    def test_positive(self):
        self.assertEqual(r.compare("p",self.groups,self.review)["delta_pp"],100)

    def test_uncertain(self):
        self.review["B"]["C2"] = "无法判断"
        self.assertIsNone(r.compare("p",self.groups,self.review)["delta_pp"])

    def test_crossed(self):
        self.review["B"]["record_fp"] = "A"
        with self.assertRaisesRegex(ValueError,"evidence mismatch"):
            r.compare("p",self.groups,self.review)

    def test_session_reuse(self):
        self.groups["B"]["session_id"] = "A"
        with self.assertRaisesRegex(ValueError,"session or tool"):
            r.compare("p",self.groups,self.review)

    def test_tool_drift(self):
        self.groups["B"]["tools"] = "changed"
        with self.assertRaisesRegex(ValueError,"session or tool"):
            r.compare("p",self.groups,self.review)


if __name__ == "__main__":
    unittest.main()
