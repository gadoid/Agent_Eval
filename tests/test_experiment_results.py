from copy import deepcopy
import pytest

from experiments import results as module
from experiments.demo_results import CHAIN, fixture, populate, review
from experiments.preview import ROOT, followup_example


@pytest.fixture(scope="module")
def plan():
    if not (ROOT/"evalset/dist/evalset-v20261031-4.jsonl").exists():
        pytest.skip("需要 M5 使用的冻结评测集")
    return followup_example()


@pytest.fixture
def db(plan):
    with module.results(plan,fixture=True) as db:
        yield db


def test_pairing_and_review(db):
    populate(db)
    assert len(db.store.answers())==8
    first=db.report(CHAIN)
    m=first["summary"]
    assert [m[k]["valid"] for k in ("X1","F1","abstention")]==[3,4,3]
    assert m["X1"]["delta_pp"]==pytest.approx(-200/3)
    assert m["F1"]["delta_pp"]==50
    assert m["abstention"]["delta_pp"]==0
    review(db)
    new=db.report(CHAIN)
    assert new["report_id"]!=first["report_id"]
    assert new["summary"]["X1"]["valid"]==4
    assert new["summary"]["X1"]["delta_pp"]==-50
    assert new["summary"]["F1"]==m["F1"]
    assert db.replay(first["report_id"])==first
    assert db.report(CHAIN)==new
    assert len(db.store.answers())==8


def test_empty_and_other_chain(db):
    for m in db.report(CHAIN)["summary"].values():
        assert m["delta_pp"] is None and len(m["excluded"])==4
    populate(db)
    other=db.report("other")["summary"]
    assert other["X1"]["valid"]==other["F1"]["valid"]==0
    assert other["abstention"]["valid"]==3


def test_duplicates(db):
    key,s=next(iter(db.samples.items()))
    rec,run,rows=fixture(db,s)
    assert db.ingest(key,rec,run)
    assert not db.ingest(key,rec,run)
    assert db.bind_verdicts(key,CHAIN,rows)
    assert not db.bind_verdicts(key,CHAIN,rows)
    altered=deepcopy(rec)
    altered["turns"][0]["output"]="changed"
    with pytest.raises(ValueError,match="conflicting"):
        db.ingest(key,altered,run)
    rows[0]["machine"]["reason"]="changed"
    with pytest.raises(ValueError,match="conflicting"):
        db.bind_verdicts(key,CHAIN,rows)
    assert len(db.store.answers())==1


def test_wrong_session_and_group(db):
    a,b,*_=db.samples
    rec,run,rows=fixture(db,db.samples[a])
    with pytest.raises(ValueError,match="attempt"):
        db.ingest(b,rec,run)
    db.ingest(a,rec,run)
    other,run2,_=fixture(db,db.samples[b])
    other["artifacts"]=rec["artifacts"]
    with pytest.raises(ValueError,match="session"):
        db.ingest(b,other,run2)
    rows[0]["answer_sha"]="wrong"
    with pytest.raises(ValueError,match="wrong verdict"):
        db.bind_verdicts(a,CHAIN,rows)


def test_no_stale_review(db):
    populate(db)
    sample=next(iter(db.samples.values()))
    db.store.add_review(sample["answer_id"],"F1","对","stale","fixture","wrong","wrong")
    assert db.report(CHAIN)["summary"]["F1"]["delta_pp"]==50


def test_drift(db):
    key,s=next(iter(db.samples.items()))
    record,run,_=fixture(db,s)
    for k,value in (("skills_sha256","other"),("status","error"),("synthetic",False)):
        with pytest.raises(ValueError):
            db.ingest(key,{**record,k:value},run)
    record["turns"][1]["input"]="different"
    with pytest.raises(ValueError):
        db.ingest(key,record,run)
    assert not db.store.answers()


def test_replay_tampering(db):
    key=db.report(CHAIN)["report_id"]
    with db.store.conn as conn:
        conn.execute("UPDATE reports SET body='{}'")
    with pytest.raises(ValueError,match="drift"):
        db.replay(key)


def test_runtime_and_tool_drift(db):
    a,b,*_=db.samples
    rec,run,_=fixture(db,db.samples[a])
    run["subject"]["fields"]["reasoning_effort"]="low"
    with pytest.raises(ValueError,match="runtime drift"):
        db.ingest(a,rec,run)
    run["subject"]["fields"]["reasoning_effort"]="high"
    db.ingest(a,rec,run)
    other,run2,_=fixture(db,db.samples[b])
    other["observed_tools"]["sha256"]="other"
    db.ingest(b,other,run2)
    with pytest.raises(ValueError,match="tools drift"):
        db.report(CHAIN)


def test_persistence_isolated_and_rollback(plan,tmp_path,monkeypatch):
    monkeypatch.setattr(module,"ROOT",tmp_path)
    with module.results(plan) as db:
        key,s=next(iter(db.samples.items()))
        record,run,_=fixture(db,s)
        with pytest.raises(ValueError,match="mixed"):
            db.ingest(key,record,run)
        empty=db.report(CHAIN)
    with pytest.raises(RuntimeError):
        with module.results(plan) as db:
            assert db.replay(empty["report_id"])==empty
            db.report("rollback")
            raise RuntimeError("interrupt")
    with module.results(plan) as db:
        assert db.store.conn.execute("SELECT count(*) FROM reports").fetchone()[0]==1
    assert not (tmp_path/"archive/eval.db").exists()


def test_retry_requires_selection(plan):
    with module.results(plan,fixture=True) as original:
        key,row=next(iter(original.samples.items()))
        rec,run,_=fixture(original,row)
    with module.results(plan,fixture=True,retries={key:2}) as retry:
        with pytest.raises(ValueError,match="attempt"):
            retry.ingest(key,rec,run)
        new,run2,_=fixture(retry,retry.samples[key])
        assert retry.ingest(key,new,run2)
