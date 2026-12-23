"""M9.2 离线恢复演练，所有测试使用独立临时目录。"""
from copy import deepcopy
import json
import sqlite3
import subprocess
import sys

import pytest

from experiments import rehearse as demo
from experiments.journal import journal
from experiments.preview import ROOT, followup_example, normalize, scope_example


@pytest.fixture(scope="module")
def plan():
    return scope_example()


@pytest.fixture
def run(plan,tmp_path):
    def execute(**kwargs):
        return demo.rehearse(plan,root=tmp_path,**kwargs)
    return execute


def test_resume_one_side(plan,run,tmp_path):
    first=run(limit=1)
    assert (first["ok"],first["pending"])==(1,8)
    assert run(status=True)["dispatched"]==0
    second=run()
    assert second["dispatched"]==8 and second["complete"]
    assert second["attempts"][0]==first["attempts"][0]
    assert len({r["outcome"]["session"] for r in second["attempts"]})==9
    assert run()["dispatched"]==0
    for r in second["attempts"]:
        folder=tmp_path/plan["plan_id"]/r["run_id"]
        assert (folder/"session/id").read_text()==r["outcome"]["session"]
        assert json.loads((folder/"work/input.json").read_bytes())["qkey"]==r["qkey"]


def test_failed_is_not_pending(run):
    a=run(fail_at=2)
    assert (a["dispatched"],a["failed"],a["pending"])==(2,1,7)
    b=run()
    assert b["dispatched"]==7 and not b["complete"]
    assert b["failed"]==1 and b["pending"]==0
    old=a["retryable"][0]
    c=run(retry=old,fail_at=2)
    assert c["dispatched"]==1 and c["retryable"]!=[old]
    with pytest.raises(ValueError,match="latest"):
        run(retry=old)
    d=run(retry=c["retryable"][0])
    assert d["complete"] and d["dispatched"]==1
    assert d["attempts"][:2]==a["attempts"]
    retries=[r for r in d["attempts"] if r["sequence"]==2]
    assert [r["attempt"] for r in retries]==[1,2,3]
    assert len({r["answer_id"] for r in retries})==3
    with pytest.raises(ValueError,match="latest"):
        run(retry=d["attempts"][-1]["attempt_id"])


def test_process_death_before_result(plan,tmp_path,run):
    # 实际退出子进程，不执行 finally。收据和会话已写，但尚未提交结果。
    script = """
from experiments import rehearse as demo
from experiments.preview import scope_example
from pathlib import Path
import os, sys
original=demo.simulate
def crash(row,folder,fail):
    answer=original(row,folder,fail)
    if row["sequence"]==2:
        os._exit(37)
    return answer
demo.simulate=crash
demo.rehearse(scope_example(),root=Path(sys.argv[1]))
"""
    result=subprocess.run([sys.executable,"-B","-c",script,str(tmp_path)],cwd=ROOT,timeout=30)
    assert result.returncode==37
    a=run(status=True)
    assert (a["ok"],a["interrupted"],a["pending"])==(1,1,7)
    b=run()
    assert b["dispatched"]==7 and b["interrupted"]==1
    c=run(retry=a["retryable"][0])
    assert c["complete"] and c["dispatched"]==1
    assert c["attempts"][:2]==a["attempts"]
    assert c["attempts"][1]["outcome"]=={"status":"interrupted"}


def test_reject_concurrent_writer(tmp_path,plan):
    m=normalize(plan)
    with journal(tmp_path,m):
        with pytest.raises(ValueError,match="busy"):
            with journal(tmp_path,m):
                pytest.fail("second writer")


def test_reject_tampering(tmp_path,plan,run):
    run(limit=1)
    db=tmp_path/plan["plan_id"]/"attempts.sqlite"
    conn=sqlite3.connect(db)
    try:
        with conn:
            conn.execute("UPDATE outcomes SET body='{}'")
    finally:
        conn.close()
    with pytest.raises(ValueError,match="invalid outcome"):
        run()


def test_frozen_manifest(tmp_path,plan,run):
    run(limit=1)
    m=normalize(plan)
    m["source_fp"]="modified"
    with pytest.raises(ValueError,match="drift"):
        with journal(tmp_path,m):
            pytest.fail("accepted changed manifest")


def test_changed_evidence(tmp_path,plan,run):
    first=run(limit=1)["attempts"][0]
    folder=tmp_path/plan["plan_id"]/first["run_id"]
    (folder/"session/id").write_text("different",encoding="utf8")
    with pytest.raises(ValueError,match="evidence drift"):
        run()
    assert len(list(folder.parent.glob("exp-*")))==1


def test_fail_closed(tmp_path,plan,run):
    with pytest.raises(ValueError):
        run(status=True)
    altered=deepcopy(plan)
    altered["executable"]=True
    with pytest.raises(ValueError):
        demo.rehearse(altered,root=tmp_path)
    assert not list(tmp_path.iterdir())


def test_unexpected_error(monkeypatch,run):
    def fail(*args):
        raise RuntimeError("private-test-marker")
    monkeypatch.setattr(demo,"simulate",fail)
    with pytest.raises(RuntimeError):
        run()
    result=run(status=True)
    assert result["failed"]==1
    assert "private-test-marker" not in json.dumps(result)


def test_m8_pair(tmp_path):
    if not (ROOT/"evalset/dist/evalset-v20261031-4.jsonl").is_file():
        pytest.skip("需要本机冻结评测集")
    plan=followup_example(trials=1)
    a=demo.rehearse(plan,root=tmp_path,limit=1)
    b=demo.rehearse(plan,root=tmp_path)
    assert b["complete"] and b["dispatched"]==1
    assert b["attempts"][0]==a["attempts"][0]
    left,right=b["attempts"]
    assert left["episode_id"]==right["episode_id"]
    assert left["answer_id"]!=right["answer_id"]
    assert left["pair_id"]==right["pair_id"]
