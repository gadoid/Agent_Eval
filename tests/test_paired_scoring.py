from contextlib import closing
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from experiments.dimensions import fingerprint
from experiments.manifest import identify
from scoring import cli, paired
from scoring.items import qkey_of, standard_fp_of
from tests.helpers import mk_record, turn


@pytest.fixture
def pair(tmp_path, monkeypatch, request):
    skill = getattr(request, "param", "prompt") == "skill"
    monkeypatch.setattr(cli,"EXPERIMENT_ROOT",tmp_path)
    pid = paired.digest("plan")
    db = tmp_path/pid/"synthetic.sqlite"
    samples,records = [],[]
    for group in ("control","candidate"):
        key = paired.digest("sample",group)
        ids = identify(pid,key,"ec-1#0|natural|1",1)
        second = "fixed" if skill else group
        row = mk_record(synthetic=True,run_id=ids["run_id"],episode_id=ids["episode_id"],
                        experiment_attempt_id=ids["attempt_id"],turns=[turn(),dict(turn(),input=second)],
                        final_output="答",skills_sha256="tree",artifacts={"session_id":group},
                        observed_tools={"sha256":"tools"})
        case = row["case"]
        for fact in case["facts"]:
            fact["turn"]=2
        if skill:
            row["skills_sha256"]=group+"-tree"
            row["injections_applied"]=[{"found":6}] if group=="candidate" else []
            if group=="candidate":
                case["injections"]=[dict(point="deadline",key="T+5",value="T+30")]
        case["turns"]=[dict(role="user",content=t["input"]) for t in row["turns"]]
        fp = standard_fp_of(case)
        samples.append(dict(**ids,group=group,sample_id=key,pair_id=paired.digest("pair"),trial=1,
                            standard_fp=fp,qkey=qkey_of(case)))
        records.append(row)
    m = dict(plan_id=pid,samples=samples,uid="ec-1#0",source_fp="tree",design="paired-followup@1.0.0")
    if skill:
        m["design"]="paired-skill@1.0.0"
    m["manifest_id"] = paired.digest("experiment-manifest/v1",m)
    design = dict(first_turn="q",factor=dict(control="control",candidate="candidate"),
                  fixed=dict(standard=fp,controls=dict(rules="criteria")))
    if skill:
        design["factor"] = dict(control="control-tree",candidate="candidate-tree")
        design["fixed"]["second_turn"] = "fixed"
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


@pytest.mark.parametrize("component",["prompt","skill","model","tool","plugin","harness","new-prompt","new-harness"])
def test_case_report_roundtrip(tmp_path,monkeypatch,component):
    from experiments import preregister as pr
    prepared = component.startswith("new-")
    component = component.removeprefix("new-")
    if not (pr.ROOT/"evalset/dist/evalset-v20261031-4.jsonl").exists():
        pytest.skip("requires frozen evalset")
    monkeypatch.setattr(cli,"EXPERIMENT_ROOT",tmp_path)
    draft = pr.read_json(pr.DRAFT.with_name(f"case-{component}.json"))
    if prepared:
        fresh = pr.prepare(draft,pr.read_json(pr.CATALOG))
        assert fresh["measurement"]["plan_id"]!=draft["measurement"]["plan_id"]
        draft = fresh
    skill = component=="skill"
    if skill:
        from experiments import preview
        copies = dict(control=dict(sha256=preview.ORIGINAL_TREE,hits=[]),
                      candidate=dict(sha256="055ee0581aa98c9813156b967bd7a05efe44d67e51ae4be29083919f84ec3edd",hits=[1]))
        monkeypatch.setattr(preview,"_compile",lambda args: copies)
    bundle = pr.compile_draft(draft,pr.read_json(pr.CATALOG))
    design = bundle["preview"]["design"]
    cases = pr.effective_cases(design,pr._base_case(draft["uid"]))
    saved = dict(bundle=bundle)
    cfg = cli.load_operator_config(cli.default_operators_path())
    with closing(cli.Store(tmp_path/bundle["manifest"]["plan_id"]/"synthetic.sqlite")) as store:
        for s in bundle["manifest"]["samples"]:
            case = cases[s["group"]]
            for item in case["scoring"]["items"].values():
                if "weight" in item:
                    item["weight"] = int(item["weight"])  # JSON.stringify(50.0)
            row = mk_record(uid=case["uid"],case=case,synthetic=True,run_id=s["run_id"],
                            episode_id=s["episode_id"],experiment_attempt_id=s["attempt_id"],
                            turns=[dict(turn(),input=t["content"]) for t in case["turns"]],final_output="答",
                            skills_sha256=design["fixed"]["source"],artifacts={"session_id":s["group"]},
                            observed_tools={"sha256":"tools"})
            if skill:
                row["skills_sha256"] = design["factor"][s["group"]]
                row["injections_applied"] = [dict(point=j["point"],option=j["option"],rev=j["rev"],found=1)
                                             for j in case["injections"]]
                obs = row["turns"][0]["observations"]
                obs["skills"] = [dict(name=design["factor"]["target"]["name"],ok=True)]
                obs["injections_observed"] = {"J1":True}
            exp = {k:s[k] for k in ("sample_id","group","pair_id","attempt_id","attempt")}
            exp.update(plan_id=bundle["manifest"]["plan_id"],registration_id=bundle["registration_id"])
            meta = dict(run_id=s["run_id"],diagnostic=True,synthetic=True,experiment=exp)
            model = design["factor"][s["group"]] if component=="model" else design["runtime"]["model"]
            row["turns"][0]["observations"]["model"] = model
            profile = dict(model=model,reasoning_effort="high",model_provider="deepseek-account",
                           dsh=dict(profile="evalmin"),routing={"履约知识":["lvyue-overview"],"外贸知识":["trade-process"]})
            agent = dict(name="fake-dsh",version="0.2.1-test")
            baseline = design["factor"]["control"] if skill else row["skills_sha256"]
            meta.update(profile=dict(content=profile),snapshot=dict(agent=agent,
                        skills_mode="isolated",skills_base=baseline,models_observed=[model]),
                        agent=dict(agent,capabilities=dict(multiTurn=True,prefillHistory=False)))
            row["observed_tools"] = dict(names=["fixture-skill"],sha256=paired.digest_inventory("fixture-skill"))
            if prepared or component in ("tool","plugin","harness"):
                inventory = design["factor"][s["group"]] if component=="tool" else design["fixed"]["tools"]
                profile["dsh"]["env"] = dict(AGENT_EVAL_FIXTURE=f"case-{component}",AGENT_EVAL_TOOLS=json.dumps(inventory["names"]))
                row.update(observed_tools=inventory,loaded_skills=[])
            if component in ("plugin","harness"):
                plugin = design["factor"][s["group"]] if component=="plugin" else design["fixed"]["plugins"]
                ids = [e["id"] for e in plugin["entries"]]
                content = json.dumps(plugin["entries"],sort_keys=True,separators=(",",":"))
                meta["snapshot"].update(cordis=dict(plugins_sha=plugin["plugins_sha"],configured_plugin_ids=ids),
                    eline_profile=dict(method="files",files=["cordis.yml"],
                                       sha256=sha256(("# cordis.yml\n"+content).encode()).hexdigest()))
                first = sha256(row["turns"][0]["input"].encode()).hexdigest()
                for i,t in enumerate(row["turns"]):
                    t["observations"]["plugin_context"] = [dict(id=k,sha256=first) for k in ids if i]
            if prepared:
                meta.update(finished_at="done",experiment_validation=dict(status="accepted"))
                for i,t in enumerate(row["turns"],1):
                    t["output"]=f"第{i}轮"
                row["final_output"]=row["turns"][-1]["output"]
            if component=="harness" or prepared:
                if component=="harness":
                    agent = design["factor"][s["group"]]
                meta["agent"] = dict(agent,capabilities=dict(multiTurn=True,prefillHistory=False))
                meta["snapshot"]["agent"] = agent
                row["system_prompt_sha"] = design["fixed"].get("system_prompt_sha","sys")
                for i,t in enumerate(row["turns"]):
                    sid,count = ("control",i) if s["group"]=="control" else (f"candidate-{i}",0)
                    t["observations"].update(model=model,session=dict(id=sid,prior_turns=count,
                            tools_sha=inventory["sha256"],system_prompt_sha=row["system_prompt_sha"]))
                row["artifacts"]["session_id"] = sid
            cli.ingest_run(store,"test",[row],meta)
        cli.register_chain(store,cfg)
        cli.judge_pending(store,store.pending_rejudge(cfg.chain_sha),cfg,*cli.load_rules_pair())
        report = paired.report(store,saved,cfg.chain_sha)
        key = "X1" if skill else "F2"
        assert set(report["summary"]) == {"F1",key,"abstention"} | ({"F3"} if component=="tool" else set())
        assert report["summary"][key]["delta_pp"] is None
        assert paired.replay(report) == report
        if prepared:
            check_prepared_pair(store,saved,report,row)
            return
        assert paired.analysis_status(report)["role"]=="legacy-undeclared"
        for change in ("model","tool_conflict","capabilities","system_prompt","validation"):
            bad, run = deepcopy(row),deepcopy(meta)
            if change=="model":
                bad["turns"][0]["observations"]["model"]="wrong"
                run["snapshot"]["models_observed"]=["wrong"]
            elif change=="tool_conflict":
                bad["tool_conflict"]=True
            elif change=="capabilities":
                run["agent"]["capabilities"]["multiTurn"]=False
            elif change=="system_prompt":
                bad["system_prompt_sha"]="other"
            else:
                run["experiment_validation"]={"status":"rejected"}
            store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(run),s["run_id"]))
            store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(bad),s["answer_id"]))
            with pytest.raises(ValueError,match="drift"):
                paired.report(store,saved,cfg.chain_sha)
        store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(meta),s["run_id"]))
        store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(row),s["answer_id"]))
        if component=="harness":
            cells = next(iter(report["pairs"].values()))
            assert report["policy"]=="case-harness-v1"
            assert cells["control"]["harness"]["prior_turns"]==[0,1,2]
            assert cells["candidate"]["harness"]["prior_turns"]==[0,0,0]
            assert cells["control"]["plugin"]==cells["candidate"]["plugin"]
            for change in (dict(id="control"),dict(id="candidate-0"),dict(id=""),dict(prior_turns=1),
                           dict(prior_turns=False),dict(tools_sha="other"),dict(system_prompt_sha="other")):
                bad = deepcopy(row)
                bad["turns"][1]["observations"]["session"].update(change)
                store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(bad),s["answer_id"]))
                with pytest.raises(ValueError,match="harness session"):
                    paired.report(store,saved,cfg.chain_sha)
            store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(row),s["answer_id"]))
            for change in (dict(name="fake-dsh"),dict(version="other"),dict(capabilities={})):
                bad = dict(meta,agent=dict(meta["agent"],**change))
                store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(bad),s["run_id"]))
                with pytest.raises(ValueError,match="harness configuration"):
                    paired.report(store,saved,cfg.chain_sha)
            store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(meta),s["run_id"]))
        if component=="plugin":
            cells = next(iter(report["pairs"].values()))
            assert report["policy"]=="case-plugin-v1"
            assert cells["control"]["tool"]==cells["candidate"]["tool"]
            assert cells["control"]["plugin"]["observed_turns"]==[]
            assert cells["candidate"]["plugin"]["observed_turns"]==[2,3]
            assert cells["candidate"]["plugin"]["context_sha"]==first
            for i,value in [(0,row["turns"][1]["observations"]["plugin_context"]),(1,[]),
                            (1,[dict(id="memory-recall",sha256="other")]),(2,None)]:
                bad = deepcopy(row)
                bad["turns"][i]["observations"]["plugin_context"] = value
                store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(bad),s["answer_id"]))
                with pytest.raises(ValueError,match="plugin context"):
                    paired.report(store,saved,cfg.chain_sha)
            store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(row),s["answer_id"]))
            for field,change in (("cordis",dict(configured_plugin_ids=["extra"])),
                                 ("eline_profile",dict(sha256="other"))):
                bad = deepcopy(meta)
                bad["snapshot"][field].update(change)
                store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(bad),s["run_id"]))
                with pytest.raises(ValueError,match="plugin configuration"):
                    paired.report(store,saved,cfg.chain_sha)
            store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(meta),s["run_id"]))
            store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",
                               (json.dumps(dict(row,tool_conflict=True)),s["answer_id"]))
            with pytest.raises(ValueError,match="tool inventory"):
                paired.report(store,saved,cfg.chain_sha)
        if component=="tool":
            cells = next(iter(report["pairs"].values()))
            assert report["policy"]=="case-tool-v1"
            assert cells["control"]["tool"]["available"] and cells["control"]["tool"]["calls"]==0
            assert not cells["candidate"]["tool"]["available"]
            for change in (dict(observed_tools=None),dict(tool_conflict=True),
                           dict(observed_tools=dict(inventory,names=["skill"])),dict(loaded_skills=["extra"])):
                store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",
                                   (json.dumps(dict(row,**change)),s["answer_id"]))
                with pytest.raises(ValueError,match="tools|inventory|skill load"):
                    paired.report(store,saved,cfg.chain_sha)
            for change in (dict(tools=[dict(name="skill")]),dict(skills=[dict(name="extra",ok=True)]),
                           dict(tool_errors=[dict(name="skill")]),dict(tools=None),dict(model="other")):
                bad = deepcopy(row)
                bad["turns"][0]["observations"].update(change)
                store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(bad),s["answer_id"]))
                with pytest.raises(ValueError,match="tool call|model observation"):
                    paired.report(store,saved,cfg.chain_sha)
        if component=="model":
            cells = next(iter(report["pairs"].values()))
            assert report["policy"]=="case-model-v1"
            assert report["models"]=={g:c["observed_model"] for g,c in cells.items()}
            assert len(set(report["models"].values()))==2
            for change in (dict(model=None),dict(model=design["factor"]["control"]),
                           dict(conflicting_models=["a","b"])):
                bad = deepcopy(row)
                bad["turns"][0]["observations"].update(change)
                store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(bad),s["answer_id"]))
                with pytest.raises(ValueError,match="model observation"):
                    paired.report(store,saved,cfg.chain_sha)
            store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(row),s["answer_id"]))
            for change in (dict(model="other"),dict(reasoning_effort="low"),dict(model_provider="other")):
                bad = deepcopy(meta)
                bad["profile"]["content"].update(change)
                store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(bad),s["run_id"]))
                with pytest.raises(ValueError,match="model configuration"):
                    paired.report(store,saved,cfg.chain_sha)
            store.conn.execute("UPDATE runs SET snapshot_json=? WHERE run_id=?",(json.dumps(meta),s["run_id"]))
            for column in ("tools_sha","system_prompt_sha"):
                original = store.answer(s["answer_id"])[column]
                sql = f"UPDATE answers SET {column}=? WHERE answer_id=?"
                store.conn.execute(sql,("other",s["answer_id"]))
                with pytest.raises(ValueError,match="observed tools"):
                    paired.report(store,saved,cfg.chain_sha)
                store.conn.execute(sql,(original,s["answer_id"]))
        if skill:
            cells = next(iter(report["pairs"].values()))
            assert cells["control"]["exposure"] == dict(loaded=True,observed=None)
            assert cells["candidate"]["exposure"] == dict(loaded=True,observed=True)
            obs["skills"].append(dict(name="other",ok=True))
            store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(row),s["answer_id"]))
            ambiguous = paired.report(store,saved,cfg.chain_sha)
            assert next(iter(ambiguous["pairs"].values()))["candidate"]["exposure"]["observed"] is None
            for change in ({"found":6},{"rev":2},{"point":"其他知识点"}):
                bad = dict(row,injections_applied=[dict(row["injections_applied"][0],**change)])
                store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(bad),s["answer_id"]))
                with pytest.raises(ValueError,match="skill injection drift"):
                    paired.report(store,saved,cfg.chain_sha)
        case["scoring"]["items"]["F1"]["weight"] = 49
        store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",
                           (json.dumps(row),s["answer_id"]))
        with pytest.raises(ValueError,match="case input drift"):
            paired.report(store,saved,cfg.chain_sha)


def check_prepared_pair(store,saved,report,row):
    from experiments.measurement import trace_report
    from scoring.chain import config_from_dict
    chain = report["chain"]
    assert report["analysis"]["role"]=="preliminary"
    alt = config_from_dict(dict(schema=1,operators={},chains={"required":[]}))
    cli.register_chain(store,alt)
    cli.judge_pending(store,store.pending_rejudge(alt.chain_sha),alt,*cli.load_rules_pair())
    assert paired.report(store,saved,alt.chain_sha)["analysis"]["role"]=="recalculation"
    for pair in report["pairs"].values():
        for cell in pair.values():
            aid = cell["answer_id"]
            store.annotate_abstention(aid,False,"fixture","测试")
            for key in report["required"]:
                store.submit_review(aid,key,"未提及","测试","fixture",cell["standard_fp"],chain,*cli.load_rules_pair())
    reviewed = paired.report(store,saved,chain)
    assert reviewed["analysis"]["role"]=="primary" and paired.replay(reviewed)==reviewed
    assert paired.report(store,saved,alt.chain_sha)["analysis"]["role"]=="recalculation"
    trace = trace_report(saved,reviewed,store.path)
    rid = paired.digest("record/v1",row)
    last = len(row["turns"])
    evidence = trace["rows"][0]["cells"][rid]["evidence"]
    assert evidence[f"turn{last}.answer"]==f"第{last}轮"
    assert trace["rows"][0]["cells"][rid]["matches"] is None
    if last==3:
        assert evidence["turn2.answer"]=="第2轮"
    h = saved["bundle"]["measurement"]["spec"]["hypotheses"][0]
    labels = {rid:{h["dimension"]:h["expect"]}}
    assert trace_report(saved,reviewed,store.path,labels)["rows"][0]["cells"][rid]["matches"]
    assert paired.report(store,saved,chain)==reviewed
    swapped = deepcopy(reviewed)
    pair = next(iter(swapped["pairs"].values()))
    pair["control"],pair["candidate"] = pair["candidate"],pair["control"]
    swapped.pop("report_id")
    swapped["report_id"]=paired.digest("scoring-paired/v1",swapped)
    with pytest.raises(ValueError,match="answer mismatch"):
        trace_report(saved,swapped,store.path)
    aid = trace["answers"][rid]["answer_id"]
    row["turns"][-1]["output"]="替换末轮"
    with store.conn:
        store.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",(json.dumps(row),aid))
    with pytest.raises(ValueError,match="record evidence drift"):
        trace_report(saved,reviewed,store.path)
    with store.conn:
        store.conn.execute("DELETE FROM answers WHERE answer_id=?",(aid,))
    missing = paired.report(store,saved,chain)
    assert missing["analysis"]["role"]=="preliminary"
    unknown = trace_report(saved,missing,store.path)["rows"][0]["cells"]["missing-"+aid]
    assert unknown["matches"] is None and f"turn{last}.answer" in unknown["missing"]


@pytest.mark.parametrize("pair", ["skill"], indirect=True)
def test_skill_pair_checks_materialized_tree_and_edit_count(pair):
    db,saved,chain,samples = pair
    report = paired.report(db,saved,chain)
    cells = next(iter(report["pairs"].values()))
    assert cells["control"]["skills_sha256"] != cells["candidate"]["skills_sha256"]
    assert not cells["candidate"]["exposure"]["loaded"]
    aid = samples[1]["answer_id"]
    row = json.loads(db.answer(aid)["record_json"])
    for change,reason in [({"skills_sha256":"control-tree"},"input or output drift"),
                          ({"injections_applied":[{"found":5}]},"skill injection drift")]:
        db.conn.execute("UPDATE answers SET record_json=? WHERE answer_id=?",
                        (json.dumps(dict(row,**change)),aid))
        with pytest.raises(ValueError,match=reason):
            paired.report(db,saved,chain)
