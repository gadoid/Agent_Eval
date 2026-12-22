"""M3 离线验收，所有写入均在测试专属临时目录。"""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import rehearse as m


class CopyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = m.plan.inputs(False)
        cls.preview = m.plan.compile_plan(**cls.ctx)
        cls.manifest = m.freeze(cls.ctx, cls.preview)
        cls.data = cls.ctx["files"]
        cls.edits = next(s["edits"] for s in cls.manifest["samples"] if s["group"] == "B")

    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)

    def test_preview_refused(self):
        with self.assertRaisesRegex(ValueError, "invalid rehearsal"):
            m.rehearse(self.root, self.preview)
        self.assertFalse(list(self.root.iterdir()))

    def test_non_demo_refused(self):
        with self.assertRaisesRegex(ValueError, "synthetic inputs only"):
            m.freeze({**self.ctx, "controls": {}}, self.preview)

    def test_tampered_plan(self):
        other = deepcopy(self.manifest)
        other["samples"][0]["edits"] = []
        other["case_fp"] = "other"
        with self.assertRaisesRegex(ValueError, "invalid rehearsal"):
            m.rehearse(self.root, other)

    def test_invalid_offset(self):
        e = {**self.edits[0], "start": -1}
        with self.assertRaisesRegex(ValueError, "invalid range"):
            m.validate_edits(self.data, [e])

    def test_overlap(self):
        with self.assertRaisesRegex(ValueError, "overlap"):
            m.validate_edits(self.data, self.edits * 2)

    def test_wrong_original(self):
        with self.assertRaisesRegex(ValueError, "invalid original"):
            m.validate_edits(self.data, [{**self.edits[0], "old": "missing"}])

    def test_extra_file(self):
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            m.audit(self.data, {**self.data, "other": b""}, [])

    def test_missing_file(self):
        with self.assertRaisesRegex(ValueError, "inventory mismatch"):
            m.audit(self.data, {}, [])

    def test_unrelated_change(self):
        with self.assertRaisesRegex(ValueError, "outside target"):
            m.audit(self.data, {**self.data, "fixture/tool.json": b"changed"}, [])

    def test_wrong_replacement(self):
        with self.assertRaisesRegex(ValueError, "wrong replacement"):
            m.audit(self.data, self.data, self.edits)

    def test_gap_and_tail(self):
        base = {"f": b"old,old."}
        ops = [dict(file="f", position=str(i), start=i, end=i+3, old="old", new="x")
               for i in (0, 4)]
        self.assertEqual(m.audit(base, {"f": b"x,x."}, ops)[0]["ranges"][1]["after"], [2, 3])
        for changed in (b"x;x.", b"x,x!", b"x,x. "):
            with self.assertRaisesRegex(ValueError, "outside target"):
                m.audit(base, {"f": changed}, ops)

    def test_copy_error(self):
        with patch.object(m.shutil, "copytree", side_effect=OSError("io")):
            with self.assertRaises(OSError):
                m.rehearse(self.root, self.manifest)
        with self.assertRaisesRegex(ValueError, "blocked attempt"):
            m.rehearse(self.root, self.manifest)

    def test_incomplete_copy(self):
        def partial(src, dst):
            dst.mkdir()
        with patch.object(m.shutil, "copytree", side_effect=partial):
            with self.assertRaisesRegex(ValueError, "copy mismatch"):
                m.rehearse(self.root, self.manifest)

    def test_recovery_and_file_ranges(self):
        partial = m.rehearse(self.root, self.manifest, interrupt=True)
        records = m.rehearse(self.root, self.manifest)
        self.assertEqual(records[:len(partial)], partial)
        self.assertEqual(records, m.rehearse(self.root, self.manifest))
        self.assertEqual(len({r["attempt_id"] for r in records}), 10)
        self.assertEqual(m.inventory(self.root / "source"), self.data)
        selected = [r for r in records if r["status"] == "copy_verified"]
        self.assertEqual([r["sample_id"] for r in selected],
                         [s["sample_id"] for s in self.manifest["samples"]])
        for record in records:
            self.assertEqual(len(record["files"]), 5)
            changes = [e for f in record["files"] for e in f["ranges"]]
            self.assertEqual(len(changes), {"A": 0, "B": 2, "C": 3}[record["group"]])
            if changes:
                self.assertEqual(changes[1]["after"][0], changes[1]["before"][0]+1)
        self.assertEqual(partial[-1]["sample_id"], records[len(partial)]["sample_id"])

    def test_stale_source(self):
        m.rehearse(self.root, self.manifest, interrupt=True)
        (self.root / "source/fixture/tool.json").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "source drift"):
            m.rehearse(self.root, self.manifest)

    def test_unknown_completion(self):
        r = m.rehearse(self.root, self.manifest, interrupt=True)[0]
        (self.root / r["attempt_id"] / "receipt.json").unlink()
        with self.assertRaisesRegex(ValueError, "attempt unresolved"):
            m.rehearse(self.root, self.manifest)

    def test_tampered_receipt(self):
        r = m.rehearse(self.root, self.manifest, interrupt=True)[0]
        receipt = self.root / r["attempt_id"] / "receipt.json"
        receipt.write_text(json.dumps({**r, "attempt": 99}), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "receipt mismatch"):
            m.rehearse(self.root, self.manifest)

    def test_tampered_copy(self):
        r = m.rehearse(self.root, self.manifest, interrupt=True)[0]
        (self.root / r["attempt_id"] / "copy/fixture/logistics.md").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "outside target"):
            m.rehearse(self.root, self.manifest)


class ProbeTests(unittest.TestCase):
    def test_return_is_not_context(self):
        events = [dict(channel="tool_result", position="p", evidence_ref="log#1")]
        self.assertEqual(m.observe("tool_result", events, True, "p"), "hit")
        self.assertEqual(m.observe("request_context", events, False, "p"), "unknown")

    def test_miss_requires_coverage(self):
        self.assertEqual(m.observe("tool_result", [], False, "p"), "unknown")
        self.assertEqual(m.observe("tool_result", [], True, "p"), "miss")
        self.assertEqual(m.observe("tool_result", None, True, "p"), "unknown")

    def test_unattributed(self):
        events = [dict(channel="tool_result", position="p")]
        self.assertEqual(m.observe("tool_result", events, False, "p"), "unknown")
        self.assertEqual(m.observe("tool_result", events, True, "p"), "unknown")


if __name__ == "__main__":
    unittest.main()
