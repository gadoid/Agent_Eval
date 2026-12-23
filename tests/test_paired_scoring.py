from contextlib import closing
from copy import deepcopy
import json

import pytest

from experiments.dimensions import fingerprint
from experiments.manifest import identify
from scoring import cli, paired
from scoring.items import qkey_of, standard_fp_of
from tests.helpers import mk_record, turn


@pytest.fixture
def pair(tmp_path, monkeypatch):
    monkeypatch.setattr(cli,"EXPERIMENT_ROOT",tmp_path)
    pid = paired.digest("plan")
    db = tmp_path/pid/"synthetic.sqlite"
    samples,records = [],[]
    for group in ("control","candidate"):
        key = paired.digest("sample",group)
        ids = identify(pid,key,"ec-1#0|natural|1",1)
        row = mk_record(synthetic=True,run_id=ids["run_id"],episode_id=ids["episode_id"],
                        experiment_attempt_id=ids["attempt_id"],turns=[turn(),dict(turn(),input=group)],
                        final_output="答",skills_sha256="tree",artifacts={"session_id":group},
                        observed_tools={"sha256":"tools"})
        case = row["case"]
        for fact in case["facts"]:
            fact["turn"]=2
        case["turns"]=[dict(role="user",content=t["input"]) for t in row["turns"]]
        fp = standard_fp_of(case)
        samples.append(dict(**ids,group=group,sample_id=key,pair_id=paired.digest("pair"),trial=1,
                            standard_fp=fp,qkey=qkey_of(case)))
        records.append(row)
    m = dict(plan_id=pid,samples=samples,uid="ec-1#0",source_fp="tree",design="paired-followup@1.0.0")
    m["manifest_id"] = paired.digest("experiment-manifest/v1",m)
    design = dict(first_turn="q",factor=dict(control="control",candidate="candidate"),
                  fixed=dict(standard=fp,controls=dict(rules="criteria")))
    bundle = dict(kind="FrozenRegistration",version=1,synthetic=True,manifest=m,decision={},
                  preview=dict(plan_id=pid,design=design),
                  measurement=dict(manifest_id=m["manifest_id"],measurement_id="measure"))
    bundle["registration_id"]=fingerprint(bundle)
    saved = dict(bundle=bundle)
    cfg = cli.load_operator_config(cli.default_operators_path())
    with closing(cli.Store(db)) as store:
        for sample,row in zip(samples,records):
            exp = {k:sample[k] for k in ("sample_id","group","pair_id","attempt_id","attempt")}
            exp.update(plan_id=pid,registration_id=bundle["registration_id"])
            run = dict(run_id=sample["run_id"],diagnostic=True,synthetic=True,experiment=exp)
            cli.ingest_run(store,"test",[row],run)
        cli.register_chain(store,cfg)
        cli.judge_pending(store,store.pending_rejudge(cfg.chain_sha),cfg,*cli.load_rules_pair())
        yield store,saved,cfg.chain_sha,samples


def test_replay_review_and_denominators(pair,tmp_path):
    db,saved,chain,samples = pair
    path = tmp_path/"registration.json"
    path.write_text(json.dumps(saved))
    args = ["--registration",str(path),"--chain",chain]
    old = tmp_path/"before.json"
    assert cli.main(["paired",*args,"--out",str(old)])==0
    assert cli.main(["paired",*args,"--out",str(old)])==1
    before = json.loads(old.read_bytes())
    assert before["summary"]["X1"]["delta_pp"] is None
    for i,s in enumerate(samples):
        for k,v in [("X1","采信" if not i else "未采信"),("F1","部分"),("abstention","未拒答")]:
            if i and k=="abstention":
                continue
            assert cli.main(["paired-review",*args,"--answer",s["answer_id"],"--item",k,
                             "--value",v,"--reason","test","--reviewer","fixture"])==0
    after = paired.report(db,saved,chain)
    assert after["report_id"]!=before["report_id"]
    assert after["summary"]["X1"]["delta_pp"]==-100
    assert after["summary"]["F1"]["valid"]==1
    assert after["summary"]["F1"]["candidate"]==0
    assert after["summary"]["abstention"]["valid"]==0
    cell=next(iter(after["pairs"].values()))["candidate"]
    assert cell["metrics"]["F1"]["review"]["reviewer"]=="fixture"
    assert cli.main(["paired-replay",str(old)])==0
    assert paired.replay(before)==before
    before["summary"]["X1"]["valid"]=99
    with pytest.raises(ValueError,match="report drift"):
        paired.replay(before)


def test_pair_integrity(pair):
    db,saved,chain,samples = pair
    broken=deepcopy(saved)
    broken["bundle"]["decision"]["F1"]="changed"
    with pytest.raises(ValueError,match="registration drift"):
        paired.report(db,broken,chain)
    with pytest.raises(ValueError,match="unknown scoring chain"):
        paired.report(db,saved,"wrong")
    db.conn.execute("UPDATE answers SET tools_sha='other' WHERE answer_id=?",(samples[0]["answer_id"],))
    with pytest.raises(ValueError,match="tools"):
        paired.report(db,saved,chain)
    db.conn.execute("DELETE FROM answers WHERE answer_id=?",(samples[0]["answer_id"],))
    result=paired.report(db,saved,chain)
    for metric in result["summary"].values():
        assert metric["valid"]==0
        assert metric["excluded"][samples[0]["pair_id"]]["control"]=="missing_answer"
