from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import audit as a


class Audit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.preview = a.probe()
        cls.records = a.snapshot.load()

    def test_preview(self):
        result = a.inspect(self.preview,self.records)
        self.assertEqual((result["samples"],result["legacy_keys_in_one_run"]),(8,4))
        self.assertTrue(result["same_run_conflict"])
        self.assertEqual((result["answer_ids_shared_run"],result["answer_ids_separate_runs"]),(4,8))
        self.assertFalse(result["refusal_item"])
        self.assertNotEqual(result["control"],result["candidate"])
        self.assertFalse(result["executable"])

    def test_changed_source(self):
        p = deepcopy(self.preview)
        p["design"]["fixed"]["source"]="modified"
        with self.assertRaisesRegex(ValueError,"controls drift"):
            a.inspect(p,self.records)

    def test_wrong_parent(self):
        p = deepcopy(self.preview)
        p["design"]["parent"]["base_group"]="A"
        with self.assertRaisesRegex(ValueError,"parent drift"):
            a.inspect(p,self.records)

    def test_wrong_input(self):
        p = deepcopy(self.preview)
        p["design"]["factor"]["candidate"]=p["design"]["factor"]["control"]
        with self.assertRaisesRegex(ValueError,"input mismatch"):
            a.inspect(p,self.records)

    def test_recompile(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"plan.json"
            script="const c=require('./doc/31-calibration/experiment.js');c.compile(c.example()).then(p=>console.log(JSON.stringify(p)))"
            path.write_bytes(a.subprocess.check_output(["node","-e",script],cwd=a.ROOT))
            self.assertEqual(self.preview,a.probe(path))
            plan=json.loads(path.read_bytes())
            plan["blocks"][0]["samples"].reverse()
            path.write_text(json.dumps(plan),encoding="utf8")
            with self.assertRaisesRegex(ValueError,"重编译失败"):
                a.probe(path)


if __name__=="__main__":
    unittest.main()
