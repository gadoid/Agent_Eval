from contextlib import closing
from copy import deepcopy

import pytest

from experiments.manifest import digest, identify
from scoring import cli
from scoring.store import Store, StoreError
from tests.helpers import mk_record


def attempt(group="control", number=1):
    plan = digest("plan")
    sample = digest("sample", group)
    episode = "ec-1#0|natural|1"
    ids = identify(plan, sample, episode, number)
    exp = dict(plan_id=plan, registration_id=digest("registration"), pair_id=digest("pair"),
               group=group, sample_id=sample, attempt=number, attempt_id=ids["attempt_id"])
    run = dict(run_id=ids["run_id"], diagnostic=True, experiment=exp)
    row = mk_record(run_id=ids["run_id"], episode_id=episode, experiment_attempt_id=ids["attempt_id"])
    return run, row


@pytest.fixture
def target(tmp_path, monkeypatch):
    root = tmp_path/"experiment-results"
    monkeypatch.setattr(cli, "EXPERIMENT_ROOT", root)
    return root/digest("plan")/"scores.sqlite"


@pytest.mark.parametrize("state", ["pending", "rejected", "accepted"])
def test_experiment_validation_before_ingest(target,state):
    run,row = attempt()
    run.update(finished_at=None,experiment_validation=dict(status=state))
    with pytest.raises(StoreError,match="运行校验"):
        cli.check_run_target([row],run,target)
    run["finished_at"]="done"
    if state=="accepted":
        cli.check_run_target([row],run,target)
    else:
        with pytest.raises(StoreError,match="运行校验"):
            cli.check_run_target([row],run,target)


def test_experiment_attempts_are_distinct_and_immutable(target):
    with closing(Store(target)) as store:
        for group,n in [("control",1),("candidate",1),("candidate",2)]:
            run, row = attempt(group,n)
            assert run["experiment"]["attempt_id"] == digest("experiment-attempt/v1",digest("plan"),
                                                             digest("sample",group),n)
            for _ in range(2):
                cli.ingest_run(store,"test",[row],run)
        assert len(store.answers())==len(store.runs())==3
        assert not cli.views.formal_rows(store.answer_view_rows("unused","unused"))
        changed = deepcopy(row)
        changed["turns"][0]["output"]="changed"
        with pytest.raises(StoreError,match="禁止覆盖"):
            cli.ingest_run(store,"test",[changed],run)
        cli.ingest_run(store,"test",[row],run)
        other, record = attempt("control",2)
        other["experiment"]["registration_id"]=digest("new")
        with pytest.raises(StoreError,match="登记版本"):
            cli.ingest_run(store,"test",[record],other)
        other, record = attempt("control",2)
        other["experiment"]["group"]="candidate"
        with pytest.raises(StoreError,match="分组冲突"):
            cli.ingest_run(store,"test",[record],other)


@pytest.mark.parametrize("bad",["scope","missing","diagnostic","identity","attempt","episode","multiple"])
def test_rejected_before_registration(target,bad):
    run,row = attempt()
    path = target
    if bad=="scope":
        path=target.parent/"eval.db"
    elif bad=="missing":
        run=None
    elif bad=="diagnostic":
        run["diagnostic"]=False
    elif bad=="identity":
        row["experiment_attempt_id"]=digest("foreign")
    elif bad=="attempt":
        run["experiment"]["attempt"]=2
    elif bad=="episode":
        row["trial"]=2
    with closing(Store(path)) as store:
        with pytest.raises(StoreError):
            cli.ingest_run(store,"test",[row,row] if bad=="multiple" else [row],run)
        assert not store.runs() and not store.answers()


def test_default_db_not_opened(target,monkeypatch):
    run,row=attempt()
    monkeypatch.setattr(cli,"load_run",lambda _:([row],run))
    monkeypatch.setattr(cli,"open_store",lambda _:pytest.fail("unexpected database open"))
    with pytest.raises(StoreError,match="独立评测库"):
        cli.main(["ingest","example"])
    with pytest.raises(StoreError,match="普通评测"):
        cli.check_run_target([mk_record()],None,target)


@pytest.mark.parametrize("name",["fake-dsh","fake-dsh-per-turn"])
def test_synthetic_results_require_separate_target(target,name):
    run, row = attempt()
    run.update(agent={"name":name})
    with pytest.raises(StoreError,match="模拟标记"):
        cli.check_run_target([row],run,target)
    run.update(synthetic=True)
    with pytest.raises(StoreError,match="模拟标记"):
        cli.check_run_target([row],run,target)
    row["synthetic"] = True
    with pytest.raises(StoreError,match="synthetic.sqlite"):
        cli.check_run_target([row],run,target)
    cli.check_run_target([row],run,target.with_name("synthetic.sqlite"))
