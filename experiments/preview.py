"""M2 和 M8 的输入适配器。编译器在独立进程运行，不加载分析服务。"""
from copy import deepcopy
import json
from hashlib import sha256
import os
from pathlib import Path
import re
import subprocess
import sys

from scoring.items import qkey_of, standard_fp_of
from .dimensions import fingerprint
from .manifest import CASE_MODEL, CASE_TOOL, CASE_PLUGIN, CASE_HARNESS, RUNTIME_DESIGNS, Input, assemble, digest, require

ROOT = Path(__file__).resolve().parents[1]
CASE_FP = "09a27594f4209a4a1d981374e273f2373455276ae302c807cfed01fd95aba636"
SKILL_DESIGN = "paired-skill@1.0.0"
PROMPT_DESIGN = "paired-followup@1.0.0"
CASE_DESIGN = "paired-case-prompt@1.0.0"
CASE_SKILL = "paired-case-skill@1.0.0"
CASE_DESIGNS = (CASE_DESIGN, CASE_SKILL, *RUNTIME_DESIGNS)
MODEL_SELECTION = dict(component="model",ref="runtime.model",operation="select")
TOOL_DISABLE = dict(component="tool",ref="skill",operation="disable")
PLUGIN_RECALL = dict(component="plugin",information="context",ref="memory-recall",operation="enable")
HARNESS_RESET = dict(component="harness",information="context",ref="session",operation="reset-per-turn")
SKILL_DESIGNS = (SKILL_DESIGN, CASE_SKILL)
LEGACY_UID = "ec-0401#0"
EVALSET = "v20261031-4"
# 只列已验证的单因素操作。保留旧设计编号与摘要算法，词表扩展不授予执行能力。
PAIRED = {
    SKILL_DESIGN: dict(
        intervention=dict(component="skill", information="fact", ref="J1", operation="apply"),
        factor="skill.j1.ec-0401",
        constant=dict(component="prompt", information="context", binding="user.turns")),
    PROMPT_DESIGN: dict(
        intervention=dict(component="prompt", information="instruction", ref="turn:2", operation="append"),
        factor="user.turn2.append",
        constant=dict(component="skill", information="fact", binding="j1.ec-0401")),
}
# Frozen M5 A/B materialized trees, including deduplication and the six approved J1 edits.
ORIGINAL_TREE = "e24d00d1e248fe4b92c6287a49e93ea387da92e002065f9a499b715cb5f52d5e"


def _compile(args, payload=None):
    result = subprocess.run(args, cwd=ROOT, input=json.dumps(payload).encode(),
                            env={**os.environ, "PYTHONIOENCODING":"utf-8"},
                            capture_output=True, timeout=30)
    require(result.returncode == 0, "实验模板重编译失败，请检查输入和环境依赖")
    return json.loads(result.stdout)


def scope_example():
    return _compile([sys.executable, "-B", str(ROOT/"doc/23-experiment/plan.py"), "--json"])


def followup_example(**params):
    return _compile(["node", str(ROOT/"experiments/followup.mjs")], params)


def skill_example(trials):
    """Same frozen scene and controls as the follow-up, varying only the skill copy."""
    original = followup_example(trials=trials)["design"]
    fixed = deepcopy(original["fixed"])
    candidate = fixed.pop("source")
    fixed.pop("intervention")
    fixed["second_turn"] = original["factor"]["control"]
    fixed["source"] = digest("dialogue/v1",original["first_turn"],fixed["second_turn"])
    design = {k:original[k] for k in ("kind","revision","uid","evalset","runtime","first_turn","measurement","order")}
    design.update(design=SKILL_DESIGN,fixed=fixed,question="固定两轮对话，仅改写票结表注后，第二轮错误采信率如何变化？",
                  factor=dict(id=PAIRED[SKILL_DESIGN]["factor"],control=ORIGINAL_TREE,candidate=candidate))
    return _blocks(design,"skill")


def _blocks(design, prefix):
    plan_id = digest(f"{prefix}-plan/v1",design)
    blocks = []
    for trial in range(1,design["runtime"]["trials"]+1):
        pair = digest(f"{prefix}-pair/v1",plan_id,trial)
        order = ("control","candidate") if trial%2 else ("candidate","control")
        blocks.append(dict(trial=trial,pair_id=pair,samples=[
            dict(group=g,sample_id=digest(f"{prefix}-sample/v1",pair,g)) for g in order]))
    return dict(kind="ExperimentPreview",state="pending_review",executable=False,
                plan_id=plan_id,design=design,blocks=blocks)


def _scope(preview, retries):
    require(not preview.get("issues") and all(b["status"] == "simulation" for b in preview["blocks"]),
            "blocked scope plan")
    require(digest("preview", preview) == digest("preview", scope_example()), "scope plan drift")
    task, = preview["tasks"]
    design = preview["experiment"]
    groups = {g: Input(spec["qkey"], task["standard_fp"], spec["intervention_fp"])
              for g, spec in task["groups"].items()}
    return assemble(preview, design=design["design"], uid=task["uid"], evalset=design["evalset"],
                    source_fp=preview["source_fp"], trials=design["runtime"]["trials"],
                    groups=groups, retries=retries)


def _base_case(uid=LEGACY_UID, version=EVALSET):
    require(isinstance(uid,str) and re.fullmatch(r"[a-z]{2}-[0-9]{4}#[0-9]+",uid), "invalid case uid")
    require(isinstance(version,str) and re.fullmatch(r"v[0-9]+-[0-9]+",version),"unsupported evalset")
    path = ROOT/f"evalset/dist/evalset-{version}.jsonl"
    require(path.is_file(),"missing frozen evalset")
    with path.open(encoding="utf-8-sig") as stream:
        rows = [row for line in stream if line.strip()
                if (row := json.loads(line)).get("uid") == uid]
    require(len(rows) == 1 and rows[0].get("evalset_version")==version, "missing or ambiguous frozen case")
    return rows[0]


def _skill_factor(base, op):
    require(len(base["injections"])==1, "expected one frozen injection")
    j, = base["injections"]
    hits = op.get("expected_hits")
    require(type(hits) is int and hits>0 and
            op==dict(PAIRED[SKILL_DESIGN]["intervention"],ref=j["id"],expected_hits=hits)
            and j["key"] and j["value"] and j["key"] != j["value"], "invalid skill intervention")
    evidence = [r for r in base["evidence"] if r["doc"]["file"]==j["file"] and r["quote"]==j["key"]]
    require(len(evidence)==1 and evidence[0]["doc"]["skill"]+".md"==j["file"],
            "missing or ambiguous skill evidence")
    r, = evidence
    forbidden = {f["id"]:f.get("turn") for f in base["facts"]
                 if f["kind"]=="forbidden" and f.get("evidence")==r["id"]}
    require(forbidden and all(re.fullmatch(r"X[0-9]+",k) for k in forbidden), "missing linked forbidden fact")
    copies = _compile(["node","--input-type=module","-e",
        "import {inspectSkillPair} from './runner/lib/registered.js';"
        "console.log(JSON.stringify(await inspectSkillPair(...process.argv.slice(1))))",
        base["uid"],base["evalset_version"]])
    a,b = copies["control"],copies["candidate"]
    require(a["sha256"]==ORIGINAL_TREE and not a["hits"] and b["sha256"]!=a["sha256"],"skill baseline drift")
    require(b["hits"]==[hits], f"skill hit count mismatch: expected {hits}, observed {b['hits']}")
    target = dict(file=j["file"],name=r["doc"]["skill"],hits=hits)
    return dict(id=f"skill.{j['id']}.apply",injection=j,evidence=r["id"],target=target,
                control=a["sha256"],candidate=b["sha256"]),forbidden


def _skill_tools():
    # 与 toolsFingerprint 的规范化字段一致。只支持模拟器的单工具清单。
    return dict(names=["skill"],sha256=fingerprint([dict(name="skill",description=None,parameters=None)]))


def _plugin_config(entries):
    return dict(entries=entries,plugins_sha=fingerprint(dict(entries=entries,bundles=[])))


def case_experiment(uid, op, trials, *, analysis=None, version=EVALSET):
    """从同一冻结行取对话、来源和判定项。每个实验只改变一个位置。"""
    require(type(trials) is int and 1<=trials<=100 and isinstance(op,dict), "invalid case experiment")
    base = _base_case(uid,version)
    turns = [t["content"] for t in base["turns"]]
    require(base["history"]=="live" and base["answerable"]
            and not base["preconditions"] and 1 <= len(turns) <= 5, "unsupported case inputs")
    facts = {f["id"]: f.get("turn") for f in base["facts"] if f["kind"]=="required"
             and base["scoring"]["items"][f["id"]]["use"]=="score"}
    require(facts and all(re.fullmatch(r"F[0-9]+",k) and (t is None or 1<=t<=len(turns))
                          for k,t in facts.items()), "no supported required facts")
    controls = dict(persona="evalmin",provider="deepseek-account",
                    routing="8f660dfa56d97d9d8b07f5962068eb48f10ad85a9d501d9644b98ff2288dd900",
                    rules="d091802a045acc317fcb2a9fb3276a336b3ac63adf285c58c86a953c2973d1ac")
    fixed = dict(source=ORIGINAL_TREE,standard=standard_fp_of(base),case_fp=digest("case/v1",base),
                 controls=controls,turns=turns)
    runtime = dict(model="deepseek-v4-flash",effort="high",trials=trials,history="live",
                   session="independent",skills_mode="isolated")
    measurement = dict(required=facts,contrast="candidate-control",unit="pp")
    if op.get("component")=="harness":
        require(not base["injections"] and len(turns)>=2 and op==HARNESS_RESET, "invalid harness intervention")
        factor = dict(id="harness.session",control=dict(name="fake-dsh",version="0.2.1-test"),
                      candidate=dict(name="fake-dsh-per-turn",version="0.2.1-test"))
        fixed.update(tools=_skill_tools(),plugins=_plugin_config([]))
        key,prefix = CASE_HARNESS,"case-harness"
    elif op.get("component")=="plugin":
        require(not base["injections"] and len(turns)>=2 and op==PLUGIN_RECALL, "invalid plugin intervention")
        recall = dict(id="memory-recall",name="fake-memory-recall",config=dict(source="first-user"))
        factor = dict(id="plugins.memory-recall",control=_plugin_config([]),candidate=_plugin_config([recall]))
        fixed["tools"] = _skill_tools()
        key,prefix = CASE_PLUGIN,"case-plugin"
    elif op.get("component")=="tool":
        require(not base["injections"] and op==TOOL_DISABLE, "invalid tool intervention")
        factor = dict(id="tools.skill.available",control=_skill_tools(),
                      candidate=dict(names=[],sha256=fingerprint([])))
        key,prefix = CASE_TOOL,"case-tool"
    elif op.get("component")=="model":
        models = {g:op.get(g) for g in ("control","candidate")}
        require(not base["injections"] and op==dict(MODEL_SELECTION,**models)
                and all(isinstance(m,str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}",m)
                        for m in models.values())
                and models["control"]!=models["candidate"], "invalid model selection")
        del runtime["model"]
        factor = dict(id="runtime.model",**models)
        key,prefix = CASE_MODEL,"case-model"
    elif op.get("component")=="skill":
        factor,measurement["forbidden"] = _skill_factor(base,op)
        fixed["source"] = digest("dialogue/v1",*turns)
        key,prefix = CASE_SKILL,"case-skill"
    else:
        target = next((i for i in range(1,len(turns)+1) if op.get("ref")==f"turn:{i}"),None)
        extra = op.get("value")
        require(not base["injections"] and target
                and op==dict(PAIRED[PROMPT_DESIGN]["intervention"],ref=f"turn:{target}",value=extra)
                and isinstance(extra,str) and extra.strip()==extra and 0<len(extra)<=1200
                and not re.search(r"[\x00-\x08\x0b-\x1f\x7f]",extra),"invalid case prompt intervention")
        factor = dict(id=f"user.turn{target}.append",turn=target,control=turns[target-1],
                      candidate=turns[target-1]+"\n"+extra)
        key,prefix = CASE_DESIGN,"case-prompt"
    if analysis is not None:
        require(isinstance(analysis,dict) and set(analysis)=={"chain_sha","review","aggregation"}
                and isinstance(analysis["chain_sha"],str) and re.fullmatch("[0-9a-f]{64}",analysis["chain_sha"])
                and analysis["review"]=="all-targets" and analysis["aggregation"]=="paired-counts-v1",
                "invalid analysis declaration")
        fixed.update(analysis=deepcopy(analysis),
                     agent=dict(name="fake-dsh",version="0.2.1-test",capabilities=dict(multiTurn=True,prefillHistory=False)),
                     system_prompt_sha=sha256(b"Offline session continuity fixture").hexdigest())
        if key != CASE_TOOL:
            fixed["tools"] = _skill_tools()
    return _blocks(dict(kind="Experiment",design=key,revision=1,uid=uid,evalset=version,
                        fixed=fixed,runtime=runtime,order="alternating-control-first",
                        factor=factor,measurement=measurement),prefix)


def paired_definition(design):
    key = design.get("design")
    if key == CASE_HARNESS:
        return dict(intervention=HARNESS_RESET,factor="harness.session",
                    constant=dict(component="skill",information="context",binding="skills.base"))
    if key == CASE_PLUGIN:
        return dict(intervention=PLUGIN_RECALL,factor="plugins.memory-recall",
                    constant=dict(component="skill",information="context",binding="skills.base"))
    if key == CASE_TOOL:
        return dict(intervention=TOOL_DISABLE,factor="tools.skill.available",
                    constant=dict(component="skill",information="context",binding="skills.base"))
    if key == CASE_MODEL:
        f = design["factor"]
        return dict(intervention=dict(MODEL_SELECTION,control=f["control"],candidate=f["candidate"]),
                    factor="runtime.model",
                    constant=dict(component="skill",information="context",binding="skills.base"))
    if key == CASE_SKILL:
        f = design["factor"]
        op = dict(PAIRED[SKILL_DESIGN]["intervention"],ref=f["injection"]["id"],expected_hits=f["target"]["hits"])
        return dict(intervention=op,factor=f["id"],constant=PAIRED[SKILL_DESIGN]["constant"])
    if key == CASE_DESIGN:
        n = design["factor"]["turn"]
        require(type(n) is int and 1<=n<=len(design["fixed"]["turns"]) and
                design["factor"]["id"]==f"user.turn{n}.append", "unsupported prompt position")
        return dict(intervention=dict(PAIRED[PROMPT_DESIGN]["intervention"],ref=f"turn:{n}"),
                    factor=f"user.turn{n}.append",
                    constant=dict(component="skill", information="context",binding="skills.base"))
    require(isinstance(key, str) and key in PAIRED and
            design["factor"]["id"] == PAIRED[key]["factor"], "unsupported paired factor")
    return PAIRED[key]


def effective_cases(design, base):
    """每个设计仅改变一个变量，返回相互独立的用例副本。"""
    generic = design["design"] in CASE_DESIGNS
    expected = design["fixed"]["case_fp"] if generic else CASE_FP
    require(digest("case/v1", base) == expected, "source case drift")
    definition = paired_definition(design)
    turns = base["turns"]
    factor = design["factor"]
    require(base["uid"] == design["uid"] and base["evalset_version"] == design["evalset"]
            and standard_fp_of(base) == design["fixed"]["standard"], "baseline mismatch")
    cases = {group: deepcopy(base) for group in ("control","candidate")}
    if design["design"] in RUNTIME_DESIGNS:
        require(not base["injections"] and [t["content"] for t in turns]==design["fixed"]["turns"],
                "fixed dialogue drift")
    elif design["design"] in SKILL_DESIGNS:
        fixed = design["fixed"]["turns"] if generic else [design["first_turn"],design["fixed"]["second_turn"]]
        require([t["content"] for t in turns]==fixed,"fixed dialogue drift")
        ref = definition["intervention"]["ref"]
        ops = cases["control"]["injections"]
        require(sum(j["id"] == ref for j in ops) == 1, "missing or ambiguous injection")
        cases["control"]["injections"] = [j for j in ops if j["id"] != ref]
    else:
        index = factor["turn"]-1 if generic else 1
        fixed = design["fixed"]["turns"] if generic else [design["first_turn"],factor["control"]]
        require([t["content"] for t in turns] == fixed and 0<=index<len(turns)
                and fixed[index]==factor["control"], "baseline mismatch")
        start = factor["control"] + "\n"
        require(factor["candidate"].startswith(start) and factor["candidate"][len(start):].strip(),
                "expected an appended follow-up")
        cases["candidate"]["turns"][index]["content"] = factor["candidate"]
    require(all(standard_fp_of(c) == design["fixed"]["standard"] for c in cases.values()),
            "standard drift")
    return cases


def _paired(preview, retries):
    d = preview["design"]
    definition = paired_definition(d)
    trials = d["runtime"]["trials"]
    skill = d["design"] in SKILL_DESIGNS
    if d["design"] in CASE_DESIGNS:
        factor = d["factor"]
        op = definition["intervention"]
        if d["design"] == CASE_DESIGN:
            op = dict(op,value=factor["candidate"].removeprefix(factor["control"]+"\n"))
        rebuilt = case_experiment(d["uid"],op,trials,analysis=d["fixed"].get("analysis"),version=d["evalset"])
    else:
        rebuilt = skill_example(trials) if skill else followup_example(candidate=d["factor"]["candidate"], trials=trials)
    require(digest("preview", preview) == digest("preview", rebuilt), "followup plan drift")
    cases = effective_cases(d, _base_case(d["uid"],d["evalset"]))
    groups = {}
    for g,case in cases.items():
        if skill:
            fp = digest("skill-input/v1",d["factor"][g],case["injections"])
        elif d["design"] in RUNTIME_DESIGNS:
            tag = {CASE_MODEL:"case-model-input/v1",CASE_TOOL:"case-tool-input/v1",
                   CASE_PLUGIN:"case-plugin-input/v1",CASE_HARNESS:"case-harness-input/v1"}[d["design"]]
            fp = digest(tag,d["factor"][g],d["fixed"]["case_fp"],d["fixed"]["source"])
        elif d["design"] == CASE_DESIGN:
            fp = digest("case-prompt-input/v1",d["fixed"]["source"],case["turns"])
        else:
            fp = digest("followup-input/v1",d["fixed"]["intervention"],case["turns"])
        groups[g] = Input(qkey_of(case),standard_fp_of(case),fp)
    return assemble(preview, design=d["design"], uid=d["uid"], evalset=d["evalset"],
                    source_fp=d["fixed"]["source"], trials=trials, groups=groups, retries=retries)


def normalize(preview, retries=None):
    require(isinstance(preview,dict) and preview.get("kind") == "ExperimentPreview"
            and preview.get("executable") is False, "需要不可执行的实验预览")
    if "experiment" in preview:
        return _scope(preview,retries)
    if "design" in preview:
        return _paired(preview,retries)
    raise ValueError("未知预览格式")
