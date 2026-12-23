"""只读实验身份与两个旧编译器的兼容检查。"""
from copy import deepcopy
import json
import subprocess
import sys

import pytest

from experiments import preview as p
from experiments.manifest import identify
from scoring.store import answer_id_of


@pytest.fixture(scope="module")
def scope():
    return p.scope_example()


@pytest.fixture(scope="module")
def followup():
    return p.followup_example()


@pytest.fixture
def dist():
    if not (p.ROOT/"evalset/dist/evalset-v20261031-4.jsonl").is_file():
        pytest.skip("未安装本机冻结评测集")


def check_ids(manifest, count):
    rows = manifest["samples"]
    assert manifest["executable"] is False
    assert len(rows) == count
    for k in ("sample_id","attempt_id","run_id","answer_id"):
        assert len({r[k] for r in rows}) == count
    assert len({r["standard_fp"] for r in rows}) == 1
    for r in rows:
        assert r["answer_id"] == answer_id_of(r["run_id"],r["episode_id"])


def test_scope(scope):
    m = p.normalize(scope)
    check_ids(m,9)
    assert {r["group"] for r in m["samples"]} == {"A","B","C"}
    assert len({r["qkey"] for r in m["samples"]})==3
    assert [r["sample_id"] for r in m["samples"]] == [
        s["sample_id"] for b in scope["blocks"] for s in b["samples"]]


def test_scope_changed(scope):
    altered = deepcopy(scope)
    altered["blocks"][0]["samples"].reverse()
    with pytest.raises(ValueError,match="drift"):
        p.normalize(altered)


def test_followup(followup,dist):
    m = p.normalize(followup)
    check_ids(m,8)
    assert m == p.normalize(followup)
    assert len({r["episode_id"] for r in m["samples"]}) == 4
    assert len({r["qkey"] for r in m["samples"]}) == 2
    assert m["plan_id"] == followup["plan_id"]
    assert m["source_fp"] == followup["design"]["fixed"]["source"]


def test_case_isolation(followup,dist):
    base = p._base_case()
    saved = deepcopy(base)
    cases = p.effective_cases(followup["design"], base)
    assert cases["control"] == saved
    cases["candidate"]["turns"][1]["content"] = saved["turns"][1]["content"]
    assert cases["candidate"] == saved
    cases["candidate"]["injections"].clear()
    assert cases["control"] == base == saved
    base["turns"][0]["content"] += "?"
    with pytest.raises(ValueError,match="source case drift"):
        p.effective_cases(followup["design"], base)


def test_retry_changes_one_sample(scope):
    first = p.normalize(scope)
    key = first["samples"][0]["sample_id"]
    retry = p.normalize(scope,{key:2})
    assert first["manifest_id"] != retry["manifest_id"]
    assert first["plan_id"] == retry["plan_id"]
    assert first["samples"][1:] == retry["samples"][1:]
    a,b = first["samples"][0],retry["samples"][0]
    assert {k for k in a if a[k]!=b[k]} == {"attempt","attempt_id","answer_id","run_id"}
    assert not {r["answer_id"] for r in first["samples"]}.intersection([b["answer_id"]])
    with pytest.raises(ValueError,match="unknown retry"):
        p.normalize(scope,{"other":2})


@pytest.mark.parametrize("value",[0,-1,True,1.2,"2"])
def test_invalid_attempt(value):
    with pytest.raises(ValueError):
        identify("plan","sample","episode",value)


@pytest.mark.parametrize("field",["executable","plan_id","sample","standard","order"])
def test_tamper(followup,field):
    m=deepcopy(followup)
    if field=="sample":
        m["blocks"][0]["samples"][0]["sample_id"]="other"
    elif field=="standard":
        m["design"]["fixed"]["standard"]="other"
    elif field=="order":
        m["blocks"].reverse()
    else:
        m[field]=True
    with pytest.raises(ValueError):
        p.normalize(m)


def test_cli_runner_compatibility(tmp_path,followup,dist):
    file = tmp_path/"m8.json"
    file.write_text(json.dumps(followup),encoding="utf8")
    args = [sys.executable,"-B","-m","experiments","--plan",str(file)]
    m = json.loads(subprocess.check_output(args,cwd=p.ROOT))
    assert m == p.normalize(followup)
    if not (p.ROOT/"runner/lib/episode-runner.js").exists():
        pytest.skip("Runner 尚未构建")
    script = """const {episodeId}=require('./runner/lib/episode-runner.js')
const m=JSON.parse(require('node:fs').readFileSync(0,'utf8'))
console.log(JSON.stringify(m.samples.map(r=>episodeId(m.uid,m.mode,r.trial))))"""
    real = json.loads(subprocess.check_output(["node","-e",script],cwd=p.ROOT,
                                              input=json.dumps(m).encode()))
    assert real == [r["episode_id"] for r in m["samples"]]
