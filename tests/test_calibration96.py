from hashlib import sha256
import json
import sqlite3

import pytest

from experiments import calibration96 as cal


def test_source_guard(tmp_path):
    path = tmp_path/"skill.md"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError):
        cal.verified(path, cal.SKILL)


def test_report_guard(tmp_path):
    path = tmp_path/"scores.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        cal.load_report(path)
    assert not path.exists()
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE reports(id TEXT, body TEXT)")
        db.execute("INSERT INTO reports VALUES (?,?)",(cal.REPORT,"{}"))
    with pytest.raises(ValueError):
        cal.load_report(path)


def test_answer_cannot_inject_script():
    text = "</script><script>unexpected()</script>"
    html = cal.render({"test":text})
    assert text not in html
    assert json.loads(html.split('id="data">')[1].split('</script>')[0])["test"]==text


@pytest.mark.skipif(not cal.ARCHIVE.exists(),reason="local M9.5 evidence")
def test_calibration_is_read_only():
    path = cal.ROOT/"archive/experiment-results"/cal.PLAN/"scores.sqlite"
    before = sha256(path.read_bytes()).digest()
    data = cal.packet()
    a,b = data["cards"]
    assert a["labels"][0]==b["labels"][0]==0
    assert a["labels"][1:]!=b["labels"][1:]
    assert a["old"]=={"X1":"未采信","F1":"对"}
    assert b["old"]=={"X1":"采信","F1":"部分"}
    assert all(c["quote"] in c["answer"] for c in data["cards"])
    assert "T+30" in data["sources"][1][1]
    assert "__DATA__" not in cal.render(data)
    assert sha256(path.read_bytes()).digest()==before
