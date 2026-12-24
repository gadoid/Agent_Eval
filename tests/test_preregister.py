from copy import deepcopy
import json
import sqlite3

import pytest

from experiments import preregister as pr


@pytest.fixture(autouse=True)
def isolated_history(tmp_path, monkeypatch):
    # A local acceptance run may already exist for either committed example.
    monkeypatch.setattr(pr, "HISTORY", tmp_path/"history")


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


def test_fixed_dialogue_skill_registration(bundle,tmp_path):
    catalog=pr.read_json(pr.CATALOG)
    draft=pr.read_json(pr.ROOT/"doc/41-preregistration/skill.json")
    frozen=pr.compile_draft(draft,catalog)
    pr.freeze(frozen,tmp_path)
    batch=pr.runner_input(frozen,root=tmp_path)
    control,candidate=(batch["cases"][g] for g in ("control","candidate"))
    assert candidate==batch["base"]
    assert dict(candidate,injections=[])==control
    assert batch["sources"]["control"]!=batch["sources"]["candidate"]
    assert batch["manifest"]["design"]==pr.SKILL_DESIGN
    assert len({s["qkey"] for s in batch["manifest"]["samples"]})==2
    assert len({s["standard_fp"] for s in batch["manifest"]["samples"]})==1
    draft["append"]="unexpected"
    with pytest.raises(ValueError):
        pr.compile_draft(draft,catalog)
    del draft["append"]
    draft["measurement"]["variable"]=bundle["measurement"]["spec"]["variable"]
    with pytest.raises(ValueError,match="intervention mismatch"):
        pr.compile_draft(draft,catalog)


@pytest.mark.parametrize("name,ref,operation", [
    ("skill.json","J1","apply"), ("followup.json","turn:2","append"),
])
def test_unified_registration_preserves_frozen_inputs(bundle,tmp_path,name,ref,operation):
    catalog = pr.read_json(pr.CATALOG)
    legacy = pr.read_json(pr.DRAFT.with_name(name))
    before = deepcopy(legacy)
    original = pr.compile_draft(legacy,catalog)
    draft = pr.upgrade(legacy,catalog)
    assert legacy == before
    assert draft["kind"] == "ExperimentRegistration" and draft["version"] == 2
    assert draft["intervention"]["ref"] == ref and draft["intervention"]["operation"] == operation
    assert not {"variable","constant"}.intersection(draft["measurement"])
    frozen = pr.compile_draft(draft,catalog)
    assert frozen == original
    pr.freeze(original,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    assert batch == pr.runner_input(original,root=tmp_path)
    a,b = (batch["cases"][g] for g in ("control","candidate"))
    assert [k for k in a if a[k] != b[k]] == (["injections"] if ref=="J1" else ["turns"])
    if ref == "J1":
        assert not a["injections"] and [j["id"] for j in b["injections"]] == ["J1"]
        assert batch["sources"]["control"] != batch["sources"]["candidate"]
    else:
        assert a["turns"][0] == b["turns"][0]
        assert b["turns"][1]["content"] == a["turns"][1]["content"]+"\n"+legacy["append"]
        assert batch["sources"]["control"] == batch["sources"]["candidate"]
        draft["intervention"]["value"] += "！"
        with pytest.raises(ValueError,match="manifest mismatch"):
            pr.compile_draft(draft,catalog)
        updated = pr.prepare(draft,catalog)
        assert updated["measurement"]["plan_id"] != draft["measurement"]["plan_id"]


def test_unified_registration_rejects_undeclared_changes(bundle):
    catalog = pr.read_json(pr.CATALOG)
    draft = pr.upgrade(pr.read_json(pr.DRAFT.with_name("skill.json")),catalog)
    op = draft["intervention"]
    for bad in (dict(op,ref="J2"),dict(op,value="override"),dict(op,operation="append"),
                dict(op,information="context"),[op,op],None,
                *(dict(op,component=c) for c in ("tool","harness","model","plugin","unknown"))):
        with pytest.raises(ValueError):
            pr.preview_of(dict(draft,intervention=bad))
    for change in ({"uid":"kr-0201#0"},{"evalset":"v2"},{"pairs":True},{"append":"extra"},
                   {"measurement":dict(draft["measurement"],variable=op)}):
        with pytest.raises(ValueError):
            pr.preview_of(dict(draft,**change))
    prompt = pr.PAIRED[pr.PROMPT_DESIGN]["intervention"]
    for bad in (prompt,dict(prompt,value=" "),dict(prompt,ref="turn:1",value="extra")):
        with pytest.raises(ValueError):
            pr.preview_of(dict(draft,intervention=bad))
    design = deepcopy(bundle["preview"]["design"])
    design["design"] = "unknown"
    with pytest.raises(ValueError,match="unsupported paired factor"):
        pr.effective_cases(design,pr._base_case())


def test_case_prompt_uses_frozen_turns_and_facts(bundle,tmp_path):
    catalog = pr.read_json(pr.CATALOG)
    draft = pr.read_json(pr.DRAFT.with_name("case-prompt.json"))
    with pytest.raises(ValueError,match="prepare"):
        pr.freeze(pr.compile_draft(draft,catalog),tmp_path)
    frozen = pr.compile_draft(pr.prepare(draft,catalog),catalog)
    assert frozen["preview"]["design"]["fixed"]["analysis"]["review"]=="all-targets"
    pr.freeze(frozen,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    base = batch["base"]
    assert base == batch["cases"]["control"] and base["uid"] == "kr-0403#0"
    candidate = deepcopy(batch["cases"]["candidate"])
    assert candidate["turns"][0]["content"] == base["turns"][0]["content"]+"\n"+draft["intervention"]["value"]
    candidate["turns"] = base["turns"]
    assert candidate == base
    assert len(set(batch["sources"].values())) == 1
    assert frozen["preview"]["design"]["measurement"]["required"] == {"F1":None,"F2":None}
    for field,value in (("ref","turn:2"),("ref","turn:0"),("value"," "),("component","skill")):
        with pytest.raises(ValueError):
            pr.prepare(dict(draft,intervention=dict(draft["intervention"],**{field:value})),catalog)
    with pytest.raises(ValueError,match="decision"):
        pr.prepare(dict(draft,decision=dict(draft["decision"],X1="额外")),catalog)
    with pytest.raises(ValueError,match="evidence"):
        wrong = deepcopy(draft)
        wrong["measurement"]["hypotheses"][0]["evidence"]=["turn2.answer"]
        pr.prepare(wrong,catalog)
    # 另取三轮用例，只改中间一轮；校验轮次来自目标用例。
    multi = dict(draft,uid="kr-0410#0",decision=dict(draft["decision"],F3="按第三项事实核对"),
                 intervention=dict(draft["intervention"],ref="turn:2"))
    for h in multi["measurement"]["hypotheses"]:
        h["evidence"]=["turn2.answer"]
    new = pr.compile_draft(pr.prepare(multi,catalog),catalog)
    cases = pr.effective_cases(new["preview"]["design"],pr._base_case(multi["uid"]))
    assert [a!=b for a,b in zip(cases["control"]["turns"],cases["candidate"]["turns"])] == [False,True,False]
    assert new["preview"]["design"]["measurement"]["required"] == {"F1":1,"F2":2,"F3":3}


def test_prepared_case_reads_versioned_source_bindings(tmp_path,monkeypatch):
    from evalset import md2case
    from experiments import preview
    catalog = pr.read_json(pr.CATALOG)
    draft = pr.read_json(pr.DRAFT.with_name("case-prompt.json"))
    source = pr.ROOT/"evalset/cases/order_intake/kr-0201.md"
    case = md2case.md_to_case(source.read_text(encoding="utf-8"))
    points = md2case.load_knowledge([md2case.KNOWLEDGE_DIR])
    rows = md2case.compile_case(case,points,"v20261222-1")
    monkeypatch.setattr(preview,"ROOT",tmp_path)
    dist = tmp_path/"evalset/dist/evalset-v20261222-1.jsonl"
    dist.parent.mkdir(parents=True)
    dist.write_text("".join(json.dumps(row)+"\n" for row in rows))
    draft.update(uid=rows[0]["uid"],evalset=rows[0]["evalset_version"])
    draft["decision"].update(F1="提单",F2="账单",F3="其他业务")
    draft["intervention"]["value"]="请列出单据名称。"
    frozen = pr.compile_draft(pr.prepare(draft,catalog),catalog)
    root = tmp_path/"registry"
    pr.freeze(frozen,root)
    batch = pr.runner_input(frozen,root=root)
    for row in batch["cases"].values():
        assert row["source_bindings"]==case["source_bindings"]
    rows[0]["source_bindings"].pop()
    dist.write_text("".join(json.dumps(row)+"\n" for row in rows))
    with pytest.raises(ValueError,match="source case drift"):
        pr.runner_input(frozen,root=root)


def test_case_model_keeps_question_and_changes_only_model(bundle,tmp_path):
    catalog = pr.read_json(pr.CATALOG)
    draft = pr.read_json(pr.DRAFT.with_name("case-model.json"))
    op = draft["intervention"]
    frozen = pr.compile_draft(pr.prepare(draft,catalog),catalog)
    pr.freeze(frozen,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    assert batch["cases"]["candidate"]==batch["cases"]["control"]==batch["base"]
    assert len(set(batch["sources"].values()))==1
    assert batch["models"]=={g:op[g] for g in ("control","candidate")}
    assert "model" not in batch["runtime"]
    assert frozen["measurement"]["spec"]["variable"]==dict(component="model",factor="runtime.model")
    a,b = batch["manifest"]["samples"]
    for k in ("qkey","standard_fp","pair_id"):
        assert a[k]==b[k]
    for k in ("intervention_fp","run_id","answer_id","attempt_id"):
        assert a[k]!=b[k]
    for change in ({"candidate":op["control"]},{"control":""},{"candidate":"a\nb"},{"candidate":1},
                   {"provider":"different"},{"information":"fact"},{"operation":"append"},{"ref":"turn:1"}):
        with pytest.raises(ValueError,match="model selection"):
            pr.preview_of(dict(draft,intervention=dict(op,**change)))
    with pytest.raises(ValueError,match="model selection"):
        pr.preview_of(dict(draft,uid="ec-0402#0"))
    changed = dict(draft,intervention=dict(op,candidate="another-model"))
    with pytest.raises(ValueError,match="manifest mismatch"):
        pr.compile_draft(changed,catalog)
    other = pr.prepare(dict(changed,pairs=2),catalog)
    samples = pr.compile_draft(other,catalog)["manifest"]["samples"]
    assert [s["group"] for s in samples]==["control","candidate","candidate","control"]
    assert len({s["answer_id"] for s in samples})==4


def test_tool_pair_freezes_original_skill_and_distinct_inventories(bundle,tmp_path):
    draft = pr.read_json(pr.DRAFT.with_name("case-tool.json"))
    catalog = pr.read_json(pr.CATALOG)
    frozen = pr.compile_draft(pr.prepare(draft,catalog),catalog)
    pr.freeze(frozen,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    assert batch["cases"]["control"]==batch["cases"]["candidate"]==batch["base"]
    assert len(set(batch["sources"].values()))==1 and "models" not in batch
    assert batch["runtime"]["model"]=="deepseek-v4-flash"
    assert batch["tools"]["control"]==dict(names=["skill"],sha256=pr.fingerprint([
        dict(name="skill",description=None,parameters=None)]))
    assert batch["tools"]["candidate"]==dict(names=[],sha256=pr.fingerprint([]))
    a,b = batch["manifest"]["samples"]
    assert a["qkey"]==b["qkey"] and a["intervention_fp"]!=b["intervention_fp"]
    for change in (dict(ref="web_search"),dict(operation="enable"),dict(information="instruction"),
                   dict(candidate=[]),dict(model="other")):
        with pytest.raises(ValueError,match="tool intervention"):
            pr.preview_of(dict(draft,intervention=dict(draft["intervention"],**change)))
    with pytest.raises(ValueError,match="tool intervention"):
        pr.preview_of(dict(draft,uid="ec-0402#0"))
    draft["measurement"]["hypotheses"][0]["evidence"].append("turn2.tools")
    with pytest.raises(ValueError,match="evidence"):
        pr.compile_draft(draft,catalog)


def test_recall_plugin_pair_freezes_tools_and_requires_history(bundle,tmp_path):
    draft = pr.read_json(pr.DRAFT.with_name("case-plugin.json"))
    catalog = pr.read_json(pr.CATALOG)
    frozen = pr.compile_draft(pr.prepare(draft,catalog),catalog)
    pr.freeze(frozen,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    assert batch["cases"]["control"]==batch["cases"]["candidate"]==batch["base"]
    assert len(set(batch["sources"].values()))==1 and "models" not in batch
    assert batch["tools"]["control"]==batch["tools"]["candidate"]
    assert batch["tools"]["control"]["names"]==["skill"]
    a,b = (batch["plugins"][g] for g in ("control","candidate"))
    assert a["entries"]==[] and a["plugins_sha"]!=b["plugins_sha"]
    assert b["entries"]==[dict(id="memory-recall",name="fake-memory-recall",config=dict(source="first-user"))]
    assert frozen["measurement"]["spec"]["variable"]==dict(component="plugin",information="context",
                                                            factor="plugins.memory-recall")
    for uid in ("kr-0705#0","ec-0402#0"):
        with pytest.raises(ValueError,match="plugin intervention"):
            pr.preview_of(dict(draft,uid=uid))
    for change in (dict(ref="persona"),dict(ref="tool-skill"),dict(operation="disable"),
                   dict(information="fact"),dict(config=dict(source="external")),dict(tools=[])):
        with pytest.raises(ValueError,match="plugin intervention"):
            pr.preview_of(dict(draft,intervention=dict(draft["intervention"],**change)))
    draft["measurement"]["hypotheses"][0]["evidence"].append("turn4.plugin_context")
    with pytest.raises(ValueError,match="evidence"):
        pr.compile_draft(draft,catalog)


def test_harness_freezes_adapter_and_controls(bundle,tmp_path):
    draft = pr.read_json(pr.DRAFT.with_name("case-harness.json"))
    catalog = pr.read_json(pr.CATALOG)
    frozen = pr.compile_draft(pr.prepare(draft,catalog),catalog)
    pr.freeze(frozen,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    for key in ("cases","sources","tools","plugins"):
        assert batch[key]["control"]==batch[key]["candidate"]
    assert batch["plugins"]["control"]["entries"]==[]
    assert batch["cases"]["control"]==batch["base"]
    assert [batch["harnesses"][g]["name"] for g in ("control","candidate")]==["fake-dsh","fake-dsh-per-turn"]
    for uid in ("kr-0705#0","ec-0402#0"):
        with pytest.raises(ValueError,match="harness intervention"):
            pr.preview_of(dict(draft,uid=uid))
    for change in (dict(ref="adapter"),dict(operation="prefill"),dict(information="fact"),
                   dict(candidate="dsh-cli"),dict(plugins=[])):
        with pytest.raises(ValueError,match="harness intervention"):
            pr.preview_of(dict(draft,intervention=dict(draft["intervention"],**change)))
    draft["measurement"]["hypotheses"][0]["evidence"].append("turn4.session")
    with pytest.raises(ValueError,match="evidence"):
        pr.compile_draft(draft,catalog)


def test_case_skill_scope(bundle,monkeypatch,tmp_path):
    from experiments import preview
    catalog = pr.read_json(pr.CATALOG)
    draft = pr.read_json(pr.DRAFT.with_name("case-skill.json"))
    op = draft["intervention"]
    copies = dict(control=dict(sha256=preview.ORIGINAL_TREE,hits=[]),candidate=dict(sha256="a"*64,hits=[1]))
    monkeypatch.setattr(preview,"_compile",lambda args: copies)
    for change in ({"ref":"J2"},{"expected_hits":True},{"expected_hits":0},{"expected_hits":6},{"value":"随意替换"}):
        with pytest.raises(ValueError):
            pr.preview_of(dict(draft,intervention=dict(op,**change)))
    with pytest.raises(ValueError,match="frozen injection"):
        pr.preview_of(dict(draft,uid="kr-0403#0"))
    with pytest.raises(ValueError,match="decision"):
        pr.preview_of(dict(draft,decision={k:v for k,v in draft["decision"].items() if k!="X1"}))
    other = dict(draft,uid="ec-0403#0")
    frozen = pr.compile_draft(pr.prepare(other,catalog),catalog)
    pr.freeze(frozen,tmp_path)
    batch = pr.runner_input(frozen,root=tmp_path)
    assert batch["skill_target"] == dict(name="lvyue-rules-finance",file="lvyue-rules-finance.md",hits=1)
    assert batch["cases"]["control"] == dict(batch["base"],injections=[])
    assert batch["cases"]["candidate"] == batch["base"]
    copies["candidate"]["sha256"] = preview.ORIGINAL_TREE
    with pytest.raises(ValueError,match="baseline drift"):
        pr.preview_of(other)
