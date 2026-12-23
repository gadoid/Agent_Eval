from copy import deepcopy
import json
import sqlite3

import pytest

from experiments import preregister as pr


@pytest.fixture(scope="module")
def bundle():
    if not (pr.ROOT/"evalset/dist/evalset-v20261031-4.jsonl").exists():
        pytest.skip("requires frozen evalset")
    return pr.compile_draft(pr.read_json(pr.DRAFT),pr.read_json(pr.CATALOG))


def test_registration_lifecycle(tmp_path,bundle):
    pid = bundle["manifest"]["plan_id"]
    with pytest.raises(FileNotFoundError):
        pr.run(bundle,pid,root=tmp_path)
    path = pr.freeze(bundle,tmp_path)
    with pytest.raises(FileExistsError):
        pr.freeze(bundle,tmp_path)
    assert pr.run(bundle,pid,root=tmp_path,status=True)["pending"]==4
    assert pr.run(bundle,pid,root=tmp_path,limit=1)["ok"]==1
    result = pr.run(bundle,pid,root=tmp_path)
    assert result["ok"]==4 and result["dispatched"]==3
    assert pr.run(bundle,pid,root=tmp_path)["dispatched"]==0
    saved = pr.read_json(path)
    saved["frozen_at"]="changed"
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError,match="frozen manifest drift"):
        pr.run(bundle,pid,root=tmp_path,status=True)


@pytest.mark.parametrize("field",["decision","evidence","prompt","profile"])
def test_drift_before_dispatch(tmp_path,bundle,field):
    path = pr.freeze(bundle,tmp_path)
    changed = deepcopy(bundle)
    if field=="decision":
        changed["decision"]["X1"]="changed"
    elif field=="evidence":
        changed["measurement"]["spec"]["hypotheses"][0]["evidence"].pop()
    elif field=="prompt":
        changed["preview"]["design"]["factor"]["candidate"]+="!"
    else:
        changed["measurement"]["rubric"]["dimensions"][0]["question"]="changed"
    changed["registration_id"]=pr.fingerprint({k:v for k,v in changed.items() if k!="registration_id"})
    pid = bundle["manifest"]["plan_id"]
    with pytest.raises(ValueError,match="registration drift"):
        pr.run(changed,pid,root=tmp_path)
    assert not list(path.parent.glob("exp-*"))


def test_no_backdating_or_automatic_retry(tmp_path,bundle,monkeypatch):
    pid = bundle["manifest"]["plan_id"]
    monkeypatch.setattr(pr,"HISTORY",tmp_path/"history")
    (pr.HISTORY/"rehearsals"/pid).mkdir(parents=True)
    with pytest.raises(ValueError,match="prior evidence"):
        pr.freeze(bundle,tmp_path)
    monkeypatch.setattr(pr,"HISTORY",tmp_path/"clean")
    pr.freeze(bundle,tmp_path)
    def interrupt(*args):
        raise RuntimeError("interrupted")
    monkeypatch.setattr(pr,"simulate",interrupt)
    with pytest.raises(RuntimeError):
        pr.run(bundle,pid,root=tmp_path)
    assert pr.run(bundle,pid,root=tmp_path,status=True)["interrupted"]==1
    with pytest.raises(ValueError,match="no automatic retry"):
        pr.run(bundle,pid,root=tmp_path)


def test_journal_cannot_be_recreated(tmp_path,bundle):
    path = pr.freeze(bundle,tmp_path)
    with sqlite3.connect(path.parent/"attempts.sqlite") as db:
        db.execute("DELETE FROM frozen")
    with pytest.raises(ValueError,match="frozen manifest drift"):
        pr.run(bundle,bundle["manifest"]["plan_id"],root=tmp_path)


def test_draft_rules(bundle):
    draft = pr.read_json(pr.DRAFT)
    catalog = pr.read_json(pr.CATALOG)
    draft["decision"]["X1"]+="!"
    assert pr.compile_draft(draft,catalog)["registration_id"]!=bundle["registration_id"]
    draft["measurement"]["timing"]="retrospective"
    with pytest.raises(ValueError,match="planned"):
        pr.compile_draft(draft,catalog)
    draft["measurement"]["timing"]="planned"
    draft["append"]+="!"
    with pytest.raises(ValueError,match="manifest mismatch"):
        pr.compile_draft(draft,catalog)
    updated = pr.prepare(draft,catalog)
    assert updated["measurement"]["plan_id"]!=draft["measurement"]["plan_id"]
    assert draft["measurement"]["plan_id"]==bundle["manifest"]["plan_id"]

def test_runner_reservation_is_exclusive(tmp_path,bundle):
    pid = bundle["manifest"]["plan_id"]
    folder = pr.freeze(bundle,tmp_path).parent
    preview = pr.runner_input(bundle,root=tmp_path)
    assert not (folder/"runner-output.json").exists()
    assert preview["cases"]["candidate"]["turns"][1]["content"].endswith(pr.read_json(pr.DRAFT)["append"])
    assert pr.runner_input(bundle,tmp_path/"first",root=tmp_path)==preview
    assert pr.runner_input(bundle,tmp_path/"first",root=tmp_path)==preview
    with pytest.raises(ValueError,match="another output"):
        pr.runner_input(bundle,tmp_path/"other",root=tmp_path)
    with pytest.raises(ValueError,match="reserved by Runner"):
        pr.run(bundle,pid,root=tmp_path)


def test_runner_rejects_previous_simulation(tmp_path,bundle):
    pr.freeze(bundle,tmp_path)
    pr.run(bundle,bundle["manifest"]["plan_id"],root=tmp_path,limit=1)
    with pytest.raises(ValueError,match="already used"):
        pr.runner_input(bundle,root=tmp_path)
