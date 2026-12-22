"""用例来源、变体与预览关联的离线检查。"""
from copy import deepcopy
import unittest

from trace_case import HERE, demo, index_cases, plan, read_yaml, trace


class SceneTests(unittest.TestCase):
    def setUp(self):
        self.scene = read_yaml(HERE / "scene.yaml")

    def test_variant(self):
        result = demo(self.scene)
        self.assertEqual((result["version"], result["parent"], result["child"]),
                         ("demo-only", "ec-0401#0", "ec-0401#1"))
        self.assertNotEqual(result["before"], result["after"])

    def test_no_scene(self):
        with self.assertRaisesRegex(ValueError, "missing scenario"):
            demo({**self.scene, "scene": ""})

    def test_cannot_relabel(self):
        with self.assertRaisesRegex(ValueError, "missing scenario"):
            demo({**self.scene, "kind": "observed"})

    def test_reason_required(self):
        self.scene["variant"]["reason"] = " "
        with self.assertRaisesRegex(ValueError, "invalid variant"):
            demo(self.scene)

    def test_no_change(self):
        self.scene["variant"]["text"] = demo(self.scene)["before"]
        with self.assertRaisesRegex(ValueError, "unexpected dialogue"):
            demo(self.scene)


class PilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = plan.inputs(True)
        cls.preview = plan.compile_plan(**cls.ctx)
        cls.cases, cls.samples = trace(cls.ctx, cls.preview)

    def test_snapshot(self):
        self.assertEqual(len(self.cases), 200)
        self.assertEqual({c["kind"] for c in self.cases.values()}, {"authored"})

    def test_pairs(self):
        self.assertEqual(len(self.samples), 60)
        self.assertEqual(len({s["case"]["uid"] for s in self.samples.values()}), 10)
        self.assertEqual(len(self.preview["blocks"]), 30)
        for block in self.preview["blocks"]:
            a, b = sorted((self.samples[x["sample_id"]] for x in block["samples"]),
                          key=lambda row: row["group"])
            self.assertEqual((a["group"], b["group"]), ("A", "B"))
            self.assertEqual(a["pair_id"], b["pair_id"])
            self.assertEqual(a["case"], b["case"])
            self.assertEqual(a["positions"], 0)
            self.assertGreater(b["positions"], 0)
            self.assertEqual(a["status"], "blocked")

    def test_source_change(self):
        uid = "ec-0401#0"
        with self.assertRaisesRegex(ValueError, "snapshot mismatch"):
            index_cases({uid: {**self.ctx["cases"][uid], "source": "现场记录"}})

    def test_wrong_task(self):
        altered = deepcopy(self.preview)
        altered["blocks"][0]["uid"] = "ec-0402#0"
        with self.assertRaisesRegex(ValueError, "frozen plan mismatch"):
            trace(self.ctx, altered)


if __name__ == "__main__":
    unittest.main()
