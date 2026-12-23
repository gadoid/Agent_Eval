"""M6 证据契约。前一组检查只依赖页面，后一组需要本机 M5 存档。"""
import ast
from copy import deepcopy
import json
from pathlib import Path
import re
import unittest
from unittest.mock import patch

import snapshot as s


HTML = (s.DOC / "29-Agent_Eval-M6独立溯源与校准.html").read_text(encoding="utf8")
EMBEDDED = json.loads(re.search(r'id="snapshot">(.*?)</script>', HTML, re.S)[1])


class Offline(unittest.TestCase):
    def test_snapshot_identity(self):
        copy = deepcopy(EMBEDDED)
        self.assertEqual(copy.pop("snapshot_id"), s.fingerprint("trace-snapshot/v1", copy))

    def test_only_standard_read_dependencies(self):
        tree = ast.parse(Path(s.__file__).read_text(encoding="utf8"))
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                imports.add(node.module)
            if isinstance(node, ast.Import):
                imports.update(a.name for a in node.names)
        self.assertEqual(imports, {"hashlib", "json", "pathlib"})

    def test_no_tool_payloads_or_sessions(self):
        keys = set()
        def scan(value):
            if isinstance(value, dict):
                keys.update(value)
                for v in value.values():
                    scan(v)
            if isinstance(value, list):
                for v in value:
                    scan(v)
        scan(EMBEDDED)
        self.assertFalse(keys.intersection({"artifacts", "session_id", "session_log", "account_source",
                                           "final_output", "usage", "arguments", "result", "score"}))
        for tool in EMBEDDED["groups"]["B"]["turns"][0]["tools"]:
            self.assertIsInstance(tool, str)

    def test_no_model_or_score_endpoint(self):
        self.assertIn("connect-src 'none'", HTML)
        self.assertNotRegex(HTML, r"fetch\(|XMLHttpRequest|WebSocket|<script[^>]+src=")

    def test_unobserved_is_not_negative(self):
        self.assertIsNone(EMBEDDED["groups"]["A"]["turns"][0]["J1"])
        self.assertIs(EMBEDDED["groups"]["B"]["turns"][0]["J1"], True)
        self.assertIsNone(EMBEDDED["groups"]["B"]["turns"][1]["J1"])


@unittest.skipUnless(s.ARCHIVE.is_dir(), "需要本机 M5 存档")
class Archived(unittest.TestCase):
    def setUp(self):
        self.plan, self.a, self.b, self.review = s.load()

    def project(self):
        return s.project(self.plan, self.a, self.b, self.review)

    def test_page_reproduced(self):
        self.assertEqual(self.project(), EMBEDDED)

    def test_only_four_files(self):
        read = Path.read_bytes
        seen = []
        def track(path):
            seen.append(path.relative_to(s.ARCHIVE).as_posix())
            return read(path)
        with patch.object(Path,"read_bytes",track):
            s.project(*s.load())
        self.assertEqual(seen, ["plan.json","A/record.json","B/record.json","x1-review.json"])

    def test_drift(self):
        self.plan["scope"]["ranges"].pop()
        with self.assertRaisesRegex(ValueError,"plan mismatch"):
            self.project()

    def test_edited_answer(self):
        self.b["turns"][1]["output"] += "修订"
        with self.assertRaisesRegex(ValueError,"record mismatch"):
            self.project()

    def test_crossed_records(self):
        self.a, self.b = self.b, self.a
        with self.assertRaisesRegex(ValueError,"record mismatch"):
            self.project()

    def test_other_review(self):
        self.review["pair_id"] = "different"
        with self.assertRaisesRegex(ValueError,"review target"):
            self.project()

    def test_new_review_needs_new_snapshot(self):
        self.review["B"]["reason"] += "补充"
        with self.assertRaisesRegex(ValueError,"review revision"):
            self.project()

    def test_no_fabricated_quote(self):
        with patch.dict(s.EXCERPTS, A=["未出现的依据","其他"]):
            with self.assertRaisesRegex(ValueError,"missing excerpt"):
                self.project()


if __name__ == "__main__":
    unittest.main()
