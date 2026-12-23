"""M9.4 Offline runner integration with one disposable pair."""
import json
import os
import subprocess
import sys

from .demo_results import CHAIN, fixture_rows
from .manifest import require
from .preview import ROOT, followup_example
from .results import results


def execute(db):
    require(db.fixture and len(db.samples) == 2, "expected one synthetic pair")
    payload = dict(samples=list(db.samples.values()), cases=db.cases,
                   source_fp=db.manifest["source_fp"], runtime=db.runtime)
    env = {k:v for k,v in os.environ.items()
           if k.upper() in {"PATH","SYSTEMROOT","TEMP","TMP","WINDIR","PATHEXT"}}
    proc = subprocess.run(["node", "experiments/offline.mjs"], cwd=ROOT, env=env,
                          input=json.dumps(payload).encode(), stdout=subprocess.PIPE,
                          check=True, timeout=90)
    return json.loads(proc.stdout)


def check_pair(db, batch):
    require(db.fixture and len(batch)==2 and {x["sample"] for x in batch}==set(db.samples),
            "expected both synthetic samples")
    for entry in batch:
        key, record, run = entry["sample"], entry["record"], entry["run"]
        require(run["snapshot"]["agent"] == run["subject"]["fields"]["agent"] ==
                {"name":"fake-dsh","version":"0.2.1-test"}, "wrong offline adapter")
        require([t["output"] for t in record["turns"]] ==
                [f"模拟第 {i} 轮：最长 T+5 工作日" for i in (1,2)], "fixture session drift")
        db.ingest(key, record, run)
    pending = db.report(CHAIN)
    require(all(x["valid"]==0 for x in pending["summary"].values()), "premature score")
    for entry in batch:
        key = entry["sample"]
        rows = fixture_rows(entry["record"],db.samples[key],wrong=False)
        db.bind_verdicts(key,CHAIN,rows)
        db.annotate(key,False,"fixture","模拟回答明确给出时效")
    report = db.report(CHAIN)
    require(db.replay(pending["report_id"])==pending and db.replay(report["report_id"])==report,
            "report replay failed")
    return report


def main():
    require(len(sys.argv)==1, "offline only, no arguments accepted")
    with results(followup_example(trials=1),fixture=True) as db:
        batch = execute(db)
        report = check_pair(db,batch)
        print(json.dumps(dict(synthetic=True, adapter="fake-dsh", sessions=len(batch),
                              turns=sum(len(x["record"]["turns"]) for x in batch),
                              source=db.manifest["source_fp"], summary=report["summary"],
                              replay=True),indent=2))


if __name__=="__main__":
    main()
