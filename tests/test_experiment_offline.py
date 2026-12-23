from copy import deepcopy
from pathlib import Path

import pytest

from experiments.offline import check_pair, execute
from experiments.preview import ROOT, followup_example
from experiments.results import results


@pytest.fixture(scope="module")
def pair():
    if not all((ROOT/p).exists() for p in ("runner/lib/episode-runner.js",
            "evalset/dist/evalset-v20261031-4.jsonl", ".eval-skills/sparkseed-lvyue")):
        pytest.skip("Requires built Runner, frozen evalset and M5 skills")
    plan = followup_example(trials=1)
    with results(plan, fixture=True) as db:
        return plan, execute(db)


def test_runner_pair(pair):
    plan, batch = pair
    with results(plan, fixture=True) as db:
        report = check_pair(db, batch)
        for x in batch:
            record = x["record"]
            assert record["injections_applied"][0]["found"] == 6
            assert not Path(record["artifacts"]["run_dir"]).exists()
        for metric, expected in (("F1",1), ("X1",0), ("abstention",0)):
            counts = report["summary"][metric]
            assert counts["valid"] == 1
            assert counts["control"] == counts["candidate"] == expected


def test_no_partial_or_shared_session(pair):
    plan, batch = deepcopy(pair)
    with results(plan, fixture=True) as db:
        with pytest.raises(ValueError, match="both synthetic"):
            check_pair(db, batch[:1])
        batch[1]["record"]["artifacts"]["session_id"] = batch[0]["record"]["artifacts"]["session_id"]
        with pytest.raises(ValueError, match="session reuse"):
            check_pair(db, batch)


def test_reject_fake_in_production_even_without_labels(pair):
    plan, batch = deepcopy(pair)
    with results(plan, fixture=True) as db:
        db.fixture = False  # exercise production validation in a disposable database
        x = batch[0]
        for key in ("record","run"):
            del x[key]["synthetic"]
        with pytest.raises(ValueError, match="not production"):
            db.ingest(x["sample"], x["record"], x["run"])
        assert not db.store.answers()
