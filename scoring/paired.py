"""Frozen pair comparison. Uses effective item verdicts without launching a judge."""
import json
import re
from hashlib import sha256

from .chain import answer_sha
from .items import SCALES, build_context, extract_items, item_sha_of, qkey_of, standard_fp_of
from .subject import subject_fp_of_manifest

CASE_DESIGN = "paired-case-prompt@1.0.0"
CASE_SKILL = "paired-case-skill@1.0.0"
CASE_MODEL = "paired-case-model@1.0.0"
CASE_TOOL = "paired-case-tool@1.0.0"
CASE_PLUGIN = "paired-case-plugin@1.0.0"
CASE_HARNESS = "paired-case-harness@1.0.0"
CASE_PREFIX = {CASE_DESIGN:"case-prompt", CASE_SKILL:"case-skill", CASE_MODEL:"case-model",
               CASE_TOOL:"case-tool", CASE_PLUGIN:"case-plugin", CASE_HARNESS:"case-harness"}
LEGACY_METRICS = {"X1": ("采信", 2), "F1": ("对", 2)}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(tag, *values):
    data = json.dumps([tag,*values],sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return sha256(data.encode()).hexdigest()


def metrics(store, s, chain, record, *, audit=False, targets=LEGACY_METRICS):
    ctx=build_context(record)
    items={item.id:item for item in extract_items(ctx)}
    aid=s["answer_id"]
    rows={x["row"]["item_id"]:x for x in store.effective_rows(aid,s["standard_fp"],chain)}
    output={}
    for k,(positive,turn) in targets.items():
        if k not in rows:
            output[k]={"excluded":"missing_verdict"}
            continue
        v,eff=rows[k]["row"],rows[k]["eff"]
        item=items[k]
        require(v["kind"]==item.kind and v["turn"]==item.turn==turn and
                v["item_sha"]==item_sha_of(item) and v["answer_sha"]==answer_sha(ctx.answer_for(item)),
                "verdict evidence drift")
        if (eff.source!="human" and v["status"]!="ok") or eff.value not in SCALES[item.kind]:
            output[k]={"excluded":"judge_error" if v["status"]=="error" else "undecided"}
        else:
            output[k]=dict(value=int(eff.value==positive),label=eff.value,source=eff.source,
                           evidence=digest("effective/v1",v,eff.value,eff.reason))
            if audit and eff.source=="human":
                review = store.effective_review(v,store.reviews_for(aid))
                require(review is not None,"missing review evidence")
                output[k]["review"] = {name:review[name] for name in ("review_id","reviewer","reason","at")}
    annotation=store.abstention(aid)
    if annotation and not audit:
        annotation = {k:annotation[k] for k in ("id","value")}
    output["abstention"]=annotation or {"excluded":"not_annotated"}
    return output


def summarize(pairs, targets=LEGACY_METRICS):
    result={}
    for metric in (*targets,"abstention"):
        counts=dict(control=0,candidate=0)
        excluded={}
        for pid,pair in pairs.items():
            cells={g:pair[g]["metrics"][metric] for g in counts}
            missing={g:c["excluded"] for g,c in cells.items() if "excluded" in c}
            if missing:
                excluded[pid]=missing
            else:
                for g,c in cells.items():
                    counts[g]+=c["value"]
        valid=len(pairs)-len(excluded)
        result[metric]=dict(valid=valid,excluded=excluded,**counts,
                            delta_pp=100*(counts["candidate"]-counts["control"])/valid if valid else None)
    return result


def _original_case_fp(case, prompts):
    # 冻结编译行的计分权重是浮点数。Node 写入结果时 50.0 会序列化成 50。
    # 仅恢复该字段的数字类型，保留原记录和其他字段的逐项核对。
    scoring = case["scoring"]
    items = {k:dict(v,weight=float(v["weight"])) if type(v.get("weight")) is int else v
             for k,v in scoring["items"].items()}
    original = dict(case, scoring=dict(scoring,items=items),
                    turns=[dict(role="user",content=t) for t in prompts])
    return digest("case/v1",original)


def registration(saved):
    """Read the actual pre-dispatch declaration, never infer missing groups from answers."""
    bundle = saved["bundle"]
    raw = {k:v for k,v in bundle.items() if k!="registration_id"}
    encoded = json.dumps(raw,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    require(sha256(encoded.encode()).hexdigest()==bundle["registration_id"],"registration drift")
    manifest = bundle["manifest"]
    require(re.fullmatch("[0-9a-f]{64}",manifest["plan_id"]) and
            bundle["preview"]["plan_id"]==manifest["plan_id"],"invalid plan id")
    require(bundle["kind"]=="FrozenRegistration" and bundle["version"]==1
            and bundle["synthetic"] is True and manifest["design"] in ("paired-followup@1.0.0","paired-skill@1.0.0",*CASE_PREFIX)
            and bundle["measurement"]["manifest_id"]==manifest["manifest_id"]
            and manifest["manifest_id"]==digest("experiment-manifest/v1",
                {k:v for k,v in manifest.items() if k!="manifest_id"}), "unsupported registration")
    return bundle


def _runtime_controls(design, group, run, meta, answer, record):
    """配置、会话观测和计分库相互印证。只有模型实验允许模型不同。"""
    vary_model = design["design"]==CASE_MODEL
    model = design["factor"][group] if vary_model else design["runtime"]["model"]
    fixed = design["fixed"]
    controls = fixed["controls"]
    profile = (meta.get("profile") or {}).get("content") or {}
    fp,encoded,incomplete = subject_fp_of_manifest(meta)
    subject = json.loads(encoded)
    harness = design["factor"][group] if design["design"]==CASE_HARNESS else None
    expected_agent = harness or dict(name="fake-dsh",version="0.2.1-test")
    agent = meta.get("agent") or {}
    require(subject["agent"]==expected_agent=={k:agent.get(k) for k in ("name","version")}
            and agent.get("capabilities")==dict(multiTurn=True,prefillHistory=False),
            "harness configuration drift or missing evidence")
    if "analysis" in fixed:
        require(meta.get("finished_at") and meta.get("experiment_validation")=={"status":"accepted"}
                and fixed["agent"]==dict(expected_agent,name="fake-dsh",capabilities=agent["capabilities"])
                and record.get("system_prompt_sha")==fixed["system_prompt_sha"],"experiment validation drift")
    elif "experiment_validation" in meta:
        require(meta["experiment_validation"]=={"status":"accepted"},"experiment validation drift")
    if harness:
        require(subject["plugins_sha"]==fixed["plugins"]["plugins_sha"],"harness configuration drift")
    elif design["design"]!=CASE_PLUGIN:
        require(subject["plugins_sha"] is None,"unexpected plugin configuration")
    baseline = design["factor"]["control"] if design["design"]==CASE_SKILL else fixed["source"]
    expected = dict(model=model,reasoning_effort=design["runtime"]["effort"],model_provider=controls["provider"])
    require(not incomplete and fp==run["subject_fp"]==answer["subject_fp"] and encoded==run["subject_json"]
            and all(profile.get(k)==subject[k]==v for k,v in expected.items())
            and subject["dsh_profile"]==controls["persona"] and subject["skill_tool"]=="skill"
            and subject["skills_mode"]=="isolated" and subject["skills_base"]==baseline
            and digest("routing/v1",subject["routing"])==controls["routing"], "model configuration drift")
    observations = [t.get("observations") or {} for t in record["turns"]]
    observed = [o["model"] for o in observations if o.get("model") is not None]
    require(observed and all(m==model for m in observed) and not any(o.get("conflicting_models") for o in observations)
            and meta["snapshot"].get("models_observed")==[model] and answer["model"]==model
            and json.loads(answer["models_json"] or "[]")==[model], "model observation drift")
    inventory = record.get("observed_tools") or {}
    require(inventory.get("sha256")==answer["tools_sha"] and
            record.get("system_prompt_sha")==answer["system_prompt_sha"],"observed tools or system prompt drift")
    require(not record.get("tool_conflict") and isinstance(inventory.get("names"),list),"tool inventory drift")
    if "tools" not in fixed and design["design"]!=CASE_TOOL:
        require(inventory==dict(names=["fixture-skill"],sha256=digest_inventory("fixture-skill")),
                "legacy tool inventory drift")
    if vary_model:
        del subject["model"]
    elif design["design"]==CASE_PLUGIN:
        require(subject.pop("plugins_sha")==design["factor"][group]["plugins_sha"],"plugin configuration drift")
    elif harness:
        del subject["agent"]["name"]
    return observed[0],digest("model-controls/v1",subject,answer["system_prompt_sha"])


def digest_inventory(name):
    data = json.dumps([dict(name=name,description=None,parameters=None)],sort_keys=True,separators=(",",":"))
    return sha256(data.encode()).hexdigest()


def _tool_exposure(expected, meta, record, fixture="case-tool"):
    """保留可用、调用、成功加载三个层次。空工具清单必须来自明确观测。"""
    env = meta["profile"]["content"]["dsh"].get("env") or {}
    names = expected["names"]
    require(env.get("AGENT_EVAL_FIXTURE")==fixture and env.get("AGENT_EVAL_TOOLS")==json.dumps(names)
            and not record.get("tool_conflict") and record.get("observed_tools")==expected, "tool inventory drift")
    calls = 0
    skills = []
    for turn in record["turns"]:
        obs = turn.get("observations") or {}
        require(all(isinstance(obs.get(k),list) for k in ("tools","skills","tool_errors"))
                and all(t.get("name") in names for t in obs["tools"]+obs["tool_errors"])
                and len(obs["tools"])==len(obs["skills"]), "tool call drift")
        calls += len(obs["tools"])
        skills.extend(obs["skills"])
    require(list(dict.fromkeys(s["name"] for s in skills))==record.get("loaded_skills"),"skill load drift")
    return dict(available="skill" in names,calls=calls,
                loaded=[s["name"] for s in skills if s.get("ok") is True],tools_sha=expected["sha256"])


def _plugin_exposure(expected, meta, record):
    """核对隔离配置和各轮实际进入模拟请求的内容，不由配置推断调用。"""
    ids = [entry["id"] for entry in expected["entries"]]
    snapshot = meta["snapshot"]
    cordis = snapshot.get("cordis") or {}
    content = json.dumps(expected["entries"],sort_keys=True,separators=(",",":"))
    config_sha = sha256(("# cordis.yml\n"+content).encode()).hexdigest()
    require(cordis.get("configured_plugin_ids")==ids and
            snapshot.get("eline_profile")==dict(method="files",files=["cordis.yml"],sha256=config_sha),
            "plugin configuration drift")
    first = sha256(record["turns"][0]["input"].encode()).hexdigest()
    recall = [dict(id=k,sha256=first) for k in ids]
    observed = []
    for i,turn in enumerate(record["turns"],1):
        context = (turn.get("observations") or {}).get("plugin_context")
        require(context==([] if i==1 else recall),"plugin context drift")
        if context:
            observed.append(i)
    return dict(configured=ids,plugins_sha=expected["plugins_sha"],observed_turns=observed,
                context_sha=first if observed else None)


def _session_evidence(reset, record, answer, sessions):
    ids,counts = [],[]
    for index,turn in enumerate(record["turns"]):
        obs = turn.get("observations") or {}
        session = obs.get("session") or {}
        sid,count = session.get("id"),session.get("prior_turns")
        require(isinstance(sid,str) and sid and type(count) is int and count==(0 if reset else index)
                and obs.get("model")==answer["model"] and session.get("tools_sha")==answer["tools_sha"]
                and record.get("system_prompt_sha") and
                session.get("system_prompt_sha")==record["system_prompt_sha"]==answer["system_prompt_sha"],
                "harness session drift")
        ids.append(sid)
        counts.append(count)
    require(len(set(ids))==(len(ids) if reset else 1) and ids[-1]==record["artifacts"]["session_id"]
            and sessions.isdisjoint(ids),"harness session reuse")
    sessions.update(ids)
    return dict(session_ids=ids,prior_turns=counts)


def report(store, saved, chain):
    bundle = registration(saved)
    manifest = bundle["manifest"]
    require(chain in {c["chain_sha"] for c in store.chains()}, "unknown scoring chain")
    design = bundle["preview"]["design"]
    generic = manifest["design"] in CASE_PREFIX
    case_model = manifest["design"] == CASE_MODEL
    case_tool = manifest["design"] == CASE_TOOL
    case_plugin = manifest["design"] == CASE_PLUGIN
    case_harness = manifest["design"] == CASE_HARNESS
    runtime_pair = case_model or case_tool or case_plugin or case_harness
    case_skill = manifest["design"] == CASE_SKILL
    skill = case_skill or manifest["design"]=="paired-skill@1.0.0"
    targets = LEGACY_METRICS
    if generic:
        prefix = CASE_PREFIX[manifest["design"]]
        require(design["design"]==manifest["design"] and digest(f"{prefix}-plan/v1",design)==manifest["plan_id"]
                and design["uid"]==manifest["uid"] and design["fixed"]["source"]==manifest["source_fp"],
                "case plan drift")
        fixed, factor = design["fixed"], design["factor"]
        targets = {k:("对",t) for k,t in design["measurement"]["required"].items()}
        if case_harness:
            require(factor==dict(id="harness.session",control=dict(name="fake-dsh",version="0.2.1-test"),
                                candidate=dict(name="fake-dsh-per-turn",version="0.2.1-test"))
                    and fixed["plugins"]["entries"]==[] and fixed["tools"]["names"]==["skill"]
                    and len(fixed["turns"])>=2 and len({s["qkey"] for s in manifest["samples"]})==1,
                    "case harness drift")
        elif case_plugin:
            require(factor["id"]=="plugins.memory-recall" and factor["control"]["entries"]==[]
                    and factor["candidate"]["entries"]==[dict(id="memory-recall",name="fake-memory-recall",
                                                             config=dict(source="first-user"))]
                    and len(fixed["turns"])>=2 and len({s["qkey"] for s in manifest["samples"]})==1,
                    "case plugin drift")
        elif case_tool:
            require(factor["id"]=="tools.skill.available" and factor["control"]["names"]==["skill"]
                    and factor["candidate"]["names"]==[] and len({s["qkey"] for s in manifest["samples"]})==1,
                    "case tool drift")
        elif case_model:
            require(factor["id"]=="runtime.model" and factor["control"]!=factor["candidate"]
                    and "model" not in design["runtime"]
                    and len({s["qkey"] for s in manifest["samples"]})==1, "case model drift")
        elif case_skill:
            op = factor["injection"]
            target = factor["target"]
            require(fixed["source"]==digest("dialogue/v1",*fixed["turns"])
                    and factor["control"]!=factor["candidate"] and op["file"]==target["file"]
                    and type(target["hits"]) is int and target["hits"]>0,"case skill drift")
            targets.update({k:("采信",t) for k,t in design["measurement"]["forbidden"].items()})
        else:
            require(type(factor["turn"]) is int and 1<=factor["turn"]<=len(fixed["turns"])
                    and fixed["turns"][factor["turn"]-1]==factor["control"]
                    and factor["candidate"].startswith(factor["control"]+"\n"), "case factor drift")
        require(targets and set(bundle["decision"])=={*targets,"missing","contrast","abstention"},
                "case decision drift")
    pairs = {}
    subjects, tools, sessions = set(), set(), set()
    answers = set()
    for s in manifest["samples"]:
        pair = pairs.setdefault(s["pair_id"],{})
        group = s["group"]
        aid = s["answer_id"]
        require(group in ("control","candidate") and group not in pair and aid not in answers,
                "duplicate pair member")
        answers.add(aid)
        cell = pair[group] = {k:s[k] for k in ("sample_id","attempt_id","answer_id","standard_fp","trial")}
        answer = store.answer(aid)
        if not answer:
            cell["metrics"] = {k:{"excluded":"missing_answer"} for k in (*targets,"abstention")}
            continue
        run = store.run(s["run_id"])
        require(run and run["diagnostic"] and answer["run_id"]==s["run_id"], "wrong run")
        meta = json.loads(run["snapshot_json"])
        record = json.loads(answer["record_json"])
        expected = {k:s[k] for k in ("sample_id","group","pair_id","attempt","attempt_id")}
        expected.update(plan_id=manifest["plan_id"],registration_id=bundle["registration_id"])
        require(meta.get("experiment")==expected and meta.get("synthetic") is True
                and record.get("synthetic") is True and record.get("experiment_attempt_id")==s["attempt_id"]
                and record["run_id"]==s["run_id"] and record["episode_id"]==s["episode_id"]
                and record["trial"]==s["trial"] and record["uid"]==manifest["uid"],"wrong attempt")
        case = record["case"]
        require(qkey_of(case)==s["qkey"]==answer["qkey"] and
                standard_fp_of(case)==s["standard_fp"]==answer["judge_fp_at_run"]==design["fixed"]["standard"],
                "question or standard drift")
        cell["record_sha"] = digest("record/v1",record)
        if generic and "analysis" in fixed:
            cell["manifest_sha"] = digest("run/v1",meta)
        if generic:
            expected_inputs = fixed["turns"].copy()
            original = case
            if runtime_pair:
                require(not case["injections"] and not record.get("injections_applied"),"unexpected injection")
                fp = digest(f"{prefix}-input/v1",factor[group],fixed["case_fp"],fixed["source"])
            elif case_skill:
                injections = [op] if group=="candidate" else []
                require(case["injections"]==injections,"case injection drift")
                original = dict(case,injections=[op])
                fp = digest("skill-input/v1",factor[group],injections)
            else:
                expected_inputs[factor["turn"]-1] = factor[group]
                require(not record.get("injections_applied"),"unexpected injection")
                fp = digest("case-prompt-input/v1",fixed["source"],case["turns"])
            require(_original_case_fp(original,fixed["turns"])==fixed["case_fp"]
                    and [t["content"] for t in case["turns"]]==expected_inputs
                    and fp==s["intervention_fp"],
                    "case input drift")
        if record["status"]!="ok":
            cell["metrics"] = {k:{"excluded":"execution_error"} for k in (*targets,"abstention")}
            continue
        turns = record["turns"]
        expected_source = design["factor"][group] if skill else manifest["source_fp"]
        if not generic:
            second = design["fixed"]["second_turn"] if skill else design["factor"][group]
            expected_inputs = [design["first_turn"],second]
        require(record["skills_sha256"]==expected_source and
                [t["input"] for t in turns]==expected_inputs
                and all(t["status"]=="ok" and t["source"]=="live" for t in turns)
                and turns[-1]["output"]==record["final_output"],"input or output drift")
        if case_skill:
            applied = dict(point=op["point"],option=op["option"],rev=op["rev"],found=target["hits"])
            require(record.get("injections_applied")==([applied] if group=="candidate" else []),
                    "skill injection drift")
            cell["skills_sha256"] = expected_source
            loaded = [t["observations"] for t in turns if any(
                x.get("name")==target["name"] and x.get("ok") is True
                for x in (t.get("observations") or {}).get("skills",[]))]
            # 只有成功加载唯一目标的轮次能把探针信号归到该 Skill。
            signals = [(obs.get("injections_observed") or {}).get(op["id"]) for obs in loaded
                       if sum(x.get("ok") is True for x in obs["skills"])==1]
            signals = [x for x in signals if type(x) is bool]
            cell["exposure"] = dict(loaded=bool(loaded),observed=any(signals) if signals and group=="candidate" else None)
        elif skill:
            counts = [x["found"] for x in record.get("injections_applied",[])]
            require(counts==([6] if group=="candidate" else []),"skill injection drift")
            cell["skills_sha256"] = expected_source
            loaded = "lvyue-ticket-settlement" in record.get("loaded_skills",[])
            observed = (record.get("injection_observed") or {}).get("J1")
            cell["exposure"] = dict(loaded=loaded,observed=observed)
        if case_harness or (generic and "analysis" in fixed):
            cell["harness"] = _session_evidence(case_harness and group=="candidate",record,answer,sessions)
        else:
            session = record["artifacts"]["session_id"]
            require(session and session not in sessions, "session reuse")
            sessions.add(session)
        if generic:
            observed,controls_fp = _runtime_controls(design,group,run,meta,answer,record)
            if runtime_pair or "analysis" in fixed:
                cell["observed_model"] = observed
            subjects.add(controls_fp)
        else:
            subjects.add(run["subject_json"])
        if case_tool:
            cell["tool"] = _tool_exposure(factor[group],meta,record)
        else:
            tools.add(answer["tools_sha"])
        if generic and "tools" in fixed:
            cell["tool"] = _tool_exposure(fixed["tools"],meta,record,fixture="case-prompt" if case_model else prefix)
        if case_plugin or case_harness:
            cell["plugin"] = _plugin_exposure(factor[group] if case_plugin else fixed["plugins"],meta,record)
        require(answer["tools_sha"] and run["subject_json"] and len(tools)<=1 and len(subjects)==1,
                "observed tools or subject drift")
        cell["metrics"] = metrics(store,s,chain,record,audit=True,targets=targets)
    require(pairs and all(set(p)=={"control","candidate"} and p["control"]["trial"]==p["candidate"]["trial"]
                          for p in pairs.values()), "invalid pair design")
    body = dict(kind="PairedReport",policy="turn2-strict-v1",synthetic=True,
                registration_id=bundle["registration_id"],plan_id=manifest["plan_id"],
                manifest_id=manifest["manifest_id"],measurement_id=bundle["measurement"]["measurement_id"],
                criteria_sha=design["fixed"]["controls"]["rules"],decision=bundle["decision"],
                chain=chain,pairs=pairs,summary=summarize(pairs,targets))
    if generic:
        body.update(policy="case-required-v1",required=design["measurement"]["required"])
    if case_model:
        body.update(policy="case-model-v1",models={g:factor[g] for g in ("control","candidate")},
                    provider=fixed["controls"]["provider"],effort=design["runtime"]["effort"])
    if case_tool:
        body.update(policy="case-tool-v1",tool="skill",tools={g:factor[g] for g in ("control","candidate")},
                    model=design["runtime"]["model"],provider=fixed["controls"]["provider"],effort=design["runtime"]["effort"])
    if case_plugin:
        body.update(policy="case-plugin-v1",plugin="memory-recall",context_source="turn1.input",
                    model=design["runtime"]["model"],provider=fixed["controls"]["provider"],effort=design["runtime"]["effort"])
    if case_harness:
        body.update(policy="case-harness-v1",harnesses={g:factor[g] for g in ("control","candidate")},
                    model=design["runtime"]["model"],provider=fixed["controls"]["provider"],effort=design["runtime"]["effort"])
    if case_skill:
        body.update(policy="case-skill-v1",forbidden=design["measurement"]["forbidden"],
                    intervention=dict(ref=op["id"],evidence=factor["evidence"],**target))
    if generic and "analysis" in fixed:
        body["analysis"] = analysis_status(body,fixed["analysis"])
    return dict(body,report_id=digest("scoring-paired/v1",body))


def analysis_status(body, declaration=None):
    """配对统计只数有效标签，不使用加权结论或 rules.yaml。"""
    if declaration is None:
        return body.get("analysis",{"role":"legacy-undeclared"})
    pending = 0
    for pair in body["pairs"].values():
        for cell in pair.values():
            for key,metric in cell["metrics"].items():
                review = metric if key=="abstention" else metric.get("review",{})
                if not all((review.get(k) or "").strip() for k in ("reason","reviewer")):
                    pending += 1
    role = "recalculation" if body["chain"]!=declaration["chain_sha"] else "preliminary" if pending else "primary"
    return dict(declared=declaration,role=role,pending_reviews=pending,rules_sha=None)


def replay(snapshot):
    body = {k:v for k,v in snapshot.items() if k!="report_id"}
    policy = body.get("policy")
    targets = LEGACY_METRICS if policy=="turn2-strict-v1" else body["required"]
    if policy=="case-skill-v1":
        targets = {**targets,**body["forbidden"]}
    if "analysis" in body:
        require(body["analysis"]==analysis_status(body,body["analysis"]["declared"]),"analysis status drift")
    require(body.get("kind")=="PairedReport" and policy in ("turn2-strict-v1","case-required-v1","case-skill-v1",
                                                            "case-model-v1","case-tool-v1","case-plugin-v1","case-harness-v1")
            and snapshot.get("report_id")==digest("scoring-paired/v1",body)
            and body["summary"]==summarize(body["pairs"],targets), "paired report drift")
    return snapshot
