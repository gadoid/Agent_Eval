"""单因素实验预登记。冻结计划仅供本地模拟与离线 Runner 使用。"""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re

from .dimensions import check, compose, fingerprint, read_json, text
from .journal import isolated, journal
from .measurement import compile_measurement
from .preview import (ROOT, PAIRED, SKILL_DESIGN, PROMPT_DESIGN, CASE_DESIGNS, CASE_MODEL, LEGACY_UID, EVALSET,
                      paired_definition, case_experiment, CASE_SKILL, CASE_TOOL, CASE_PLUGIN, CASE_HARNESS, SKILL_DESIGNS,
                      followup_example, normalize, effective_cases, _base_case, skill_example)
from .rehearse import simulate, verify_artifacts

DRAFT = ROOT/"doc/41-preregistration/followup.json"
CATALOG = ROOT/"doc/39-dimensions/catalog.json"
REGISTRY = ROOT/"archive/preregistrations"
HISTORY = ROOT/"archive"
KEYS = {"turn2.answer","skill.body","skill.note","turn2.skills"}


def _intervention(draft):
    """旧入口只在这里转换。两种写法共用相同的操作白名单和冻结模板。"""
    keys = {"kind","version","pairs","measurement","decision"}
    check(isinstance(draft,dict) and keys <= draft.keys() and type(draft["version"]) is int
          and isinstance(draft["measurement"],dict) and type(draft["pairs"]) is int
          and 1<=draft["pairs"]<=100, "invalid experiment draft")
    rules = draft["decision"]
    check(isinstance(rules,dict) and {"abstention","missing","contrast"} <= rules.keys()
          and all(text(v) for v in rules.values()),"incomplete decision rules")
    if draft["version"] == 1:
        if draft["kind"] == "SkillRegistration" and set(draft) == keys:
            return dict(PAIRED[SKILL_DESIGN]["intervention"])
        check(draft["kind"] == "FollowupRegistration" and set(draft) == keys | {"append"},
              "invalid experiment draft")
        return dict(PAIRED[PROMPT_DESIGN]["intervention"], value=draft["append"])
    check(draft["version"] == 2 and draft["kind"] == "ExperimentRegistration"
          and set(draft)-{"analysis"} == keys | {"uid","evalset","intervention"}
          and ("analysis" not in draft or (draft["uid"]!=LEGACY_UID and isinstance(draft["analysis"],dict)))
          and isinstance(draft["intervention"],dict), "invalid experiment draft")
    check(not {"variable","constant"}.intersection(draft["measurement"]),
          "measurement bindings are derived from intervention")
    return draft["intervention"]


def preview_of(draft):
    op = _intervention(draft)
    if draft["version"] == 2 and draft["uid"] != LEGACY_UID:
        check(draft["evalset"] == EVALSET or "analysis" in draft, "unsupported evalset")
        preview = case_experiment(draft["uid"],op,draft["pairs"],analysis=draft.get("analysis"),version=draft["evalset"])
        items = preview["design"]["measurement"]
        check(set(draft["decision"]) == {*items["required"],*items.get("forbidden",{}),"abstention","missing","contrast"},
              "decision must match frozen facts")
        return preview
    check(set(draft["decision"])=={"X1","F1","abstention","missing","contrast"},
          "incomplete decision rules")
    if op == PAIRED[SKILL_DESIGN]["intervention"]:
        preview = skill_example(draft["pairs"])
    else:
        check(text(op.get("value")) and op == dict(PAIRED[PROMPT_DESIGN]["intervention"],value=op["value"]),
              "unsupported intervention or invalid value")
        control = followup_example(trials=1)["design"]["factor"]["control"]
        preview = followup_example(candidate=control+"\n"+op["value"],trials=draft["pairs"])
    design = preview["design"]
    if draft["version"] == 2:
        check((draft["uid"],draft["evalset"]) == (design["uid"],design["evalset"]),
              "unsupported case or evalset")
    return preview


def upgrade(draft, catalog):
    """转换作者输入，不改变任何已冻结的计划、样本或判定声明。"""
    check(isinstance(draft,dict) and draft.get("version") == 1, "expected v1 draft")
    original = compile_draft(draft,catalog)
    design = original["preview"]["design"]
    fresh = deepcopy(draft)
    fresh.update(kind="ExperimentRegistration",version=2,uid=design["uid"],evalset=design["evalset"],
                 intervention=_intervention(draft))
    fresh.pop("append",None)
    for key in ("variable","constant"):
        del fresh["measurement"][key]
    check(compile_draft(fresh,catalog) == original, "registration changed during upgrade")
    return fresh


def prepare(draft, catalog):
    """显式派生新草案，不更新原文件和已登记计划。"""
    fresh = deepcopy(draft)
    if fresh.get("version")==2 and fresh.get("uid")!=LEGACY_UID:
        from scoring.chain import default_operators_path, load_operator_config
        fresh["analysis"] = dict(chain_sha=load_operator_config(default_operators_path()).chain_sha,
                                 review="all-targets",aggregation="paired-counts-v1")
    preview = preview_of(fresh)
    spec = fresh["measurement"]
    spec["plan_id"] = preview["plan_id"]
    if fresh["version"] == 1:
        spec["constant"]["source_fp"] = preview["design"]["fixed"]["source"]
    spec["profile_fp"] = compose(catalog,spec["profile"])["revision"]
    compile_draft(fresh,catalog)
    return fresh


def compile_draft(draft, catalog):
    preview = preview_of(draft)
    manifest = normalize(preview)
    design = preview["design"]
    spec = draft["measurement"]
    check(isinstance(spec,dict) and spec.get("timing")=="planned","planned measurement required")
    check(sha256((ROOT/"scoring/items.py").read_bytes()).hexdigest()==design["fixed"]["controls"]["rules"],
          "scoring criteria drift")
    definition = paired_definition(design)
    if design["design"] in CASE_DESIGNS:
        check(spec.get("profile")=="behavior@1","case experiment requires behavior@1")
        count = len(design["fixed"]["turns"])
        answer = f'turn{design["factor"].get("turn",count)}.answer'
        keys = {f"turn{i}.{field}" for i in range(1,count+1)
                for field in ("answer","skills")}
        if design["design"]==CASE_TOOL:
            keys.update(f"turn{i}.tools" for i in range(1,count+1))
        if design["design"]==CASE_PLUGIN:
            keys.update(f"turn{i}.plugin_context" for i in range(1,count+1))
        if design["design"]==CASE_HARNESS:
            keys.update(f"turn{i}.session" for i in range(1,count+1))
    else:
        check(design["measurement"]["item"]=="X1"
              and design["measurement"]["turn"]==2,"unsupported design")
        answer,keys = "turn2.answer",KEYS
    op = definition["intervention"]
    variable = dict(component=op["component"], factor=definition["factor"])
    if "information" in op:
        variable["information"] = op["information"]
    constant = dict(definition["constant"],source_fp=manifest["source_fp"])
    if draft["version"] == 2:
        spec = dict(spec,variable=variable,constant=constant)
    measurement = compile_measurement(spec,manifest,catalog,
        factors=[variable],constants=[constant],evidence_keys=keys)
    check(all(answer in h["evidence"] for h in spec["hypotheses"]),"answer evidence required")
    body = dict(kind="FrozenRegistration",version=1,synthetic=True,executable=False,
                preview=preview,manifest=manifest,measurement=measurement,decision=draft["decision"])
    return dict(body,registration_id=fingerprint(body))


def prior_work(plan_id):
    if any((HISTORY/folder/plan_id).exists() for folder in ("rehearsals","experiment-results")):
        return True
    for path in (HISTORY/"experiments").glob("*/plan.json"):
        plan = read_json(path)
        if plan_id in (plan.get("plan_id"),plan.get("manifest",{}).get("plan_id"),
                       plan.get("preview",{}).get("plan_id")):
            return True
    return False


def freeze(bundle, root=REGISTRY):
    plan_id = bundle["manifest"]["plan_id"]
    check(re.fullmatch("[0-9a-f]{64}",plan_id) and
          fingerprint({k:v for k,v in bundle.items() if k!="registration_id"})==bundle["registration_id"],
          "invalid bundle")
    if bundle["manifest"]["design"] in CASE_DESIGNS:
        check("analysis" in bundle["preview"]["design"]["fixed"],
              "新实验需先用 prepare 生成声明评分版本的草案")
    check(not prior_work(plan_id),"prior evidence exists, cannot preregister")
    folder = isolated(root.absolute()/plan_id)
    # Exclusive claim. An interrupted freeze remains blocked rather than silently replaced.
    folder.mkdir(parents=True,exist_ok=False)
    saved = dict(frozen_at=datetime.now(timezone.utc).isoformat(),bundle=bundle)
    with (folder/"registration.json").open("x",encoding="utf8") as f:
        json.dump(saved,f,ensure_ascii=False,indent=2)
    with journal(root,dict(bundle["manifest"],registration=saved)) as log:
        check(not log.history()[0],"existing attempts")
    return folder/"registration.json"


def run(bundle, plan_id, *, root=REGISTRY, limit=None, status=False):
    check(re.fullmatch("[0-9a-f]{64}",plan_id) and plan_id==bundle["manifest"]["plan_id"],
          "wrong frozen plan")
    check(limit is None or not status and type(limit) is int and limit>0,"invalid dispatch limit")
    saved = read_json(isolated(root.absolute()/plan_id/"registration.json"))
    check(fingerprint(saved["bundle"])==fingerprint(bundle),"registration drift")
    rid = bundle["registration_id"]
    manifest = bundle["manifest"]
    # The journal must already contain this exact registration before a first start.
    with journal(root,dict(manifest,registration=saved),existing=True) as log:
        check(status or not (log.path/"runner-output.json").exists(), "registration reserved by Runner")
        def history():
            rows,_ = log.history()
            for i,r in enumerate(rows):
                check(r["attempt_id"]==manifest["samples"][i]["attempt_id"],"unexpected attempt")
                if r["status"]=="ok":
                    check(r["outcome"].get("registration_id")==rid,"receipt drift")
                    verify_artifacts(log.path,r)
            return rows
        rows = history()
        pending = manifest["samples"][len(rows):]
        if not status:
            check(all(r["status"]=="ok" for r in rows),"interrupted or failed, no automatic retry")
            for sample in pending[:limit]:
                row,folder = log.start(sample,1)
                outcome = simulate(row,folder,False)
                log.finish(row,dict(outcome,registration_id=rid))
        final = history()
        return dict(plan_id=plan_id,registration_id=rid,frozen_at=saved["frozen_at"],
                    synthetic=True,planned=len(manifest["samples"]),dispatched=len(final)-len(rows),
                    ok=sum(r["status"]=="ok" for r in final),
                    interrupted=sum(r["status"]=="interrupted" for r in final),
                    pending=len(manifest["samples"])-len(final))


def runner_input(bundle, output=None, *, root=REGISTRY):
    """Reuse the existing journal lock. Never let the demo and Runner spend the same attempt."""
    manifest = bundle["manifest"]
    pid = manifest["plan_id"]
    saved = read_json(isolated(root.absolute()/pid/"registration.json"))
    check(fingerprint(saved["bundle"])==fingerprint(bundle) and bundle["synthetic"] is True,
          "registration drift")
    design = bundle["preview"]["design"]
    base = _base_case(design["uid"],design["evalset"])
    cases = effective_cases(design,base)
    with journal(root,dict(manifest,registration=saved),existing=True) as log:
        check(not log.history()[0],"registration already used by rehearsal")
        if output is not None:
            marker = isolated(log.path/"runner-output.json")
            target = dict(directory=str(Path(output).resolve()),registration_id=bundle["registration_id"])
            if marker.exists():
                check(read_json(marker)==target,"registration already bound to another output")
            else:
                with marker.open("x",encoding="utf8") as f:
                    json.dump(target,f)
    sources = {g:design["factor"][g] if design["design"] in SKILL_DESIGNS else manifest["source_fp"]
               for g in cases}
    batch = dict(manifest=manifest,registration_id=bundle["registration_id"],base=base,cases=cases,sources=sources,
                 runtime=design["runtime"],controls=design["fixed"]["controls"],synthetic=True)
    if "analysis" in design["fixed"]:
        batch["system_prompt_sha"] = design["fixed"]["system_prompt_sha"]
    if design["design"]==CASE_SKILL:
        batch["skill_target"] = design["factor"]["target"]
    for field in ("tools","plugins"):
        if field in design["fixed"]:
            batch[field] = {g:design["fixed"][field] for g in cases}
    for key,field in ((CASE_MODEL,"models"),(CASE_TOOL,"tools"),(CASE_PLUGIN,"plugins"),(CASE_HARNESS,"harnesses")):
        if design["design"]==key:
            batch[field] = {g:design["factor"][g] for g in cases}
    return batch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["upgrade","prepare","preview","freeze","simulate","status","runner-input"])
    parser.add_argument("--out",type=Path)
    parser.add_argument("--draft",type=Path,default=DRAFT)
    parser.add_argument("--catalog",type=Path,default=CATALOG)
    parser.add_argument("--plan")
    parser.add_argument("--limit",type=int)
    args = parser.parse_args()
    if (args.action in ("simulate","status"))!=bool(args.plan) or (args.limit is not None and args.action!="simulate"):
        parser.error("simulate/status require --plan, only simulate accepts --limit")
    writers = {"prepare":prepare, "upgrade":upgrade}
    if (args.action in writers and not args.out) or (args.out and args.action not in (*writers,"runner-input")):
        parser.error("prepare/upgrade require --out, runner-input optionally reserves --out")
    draft,catalog = read_json(args.draft),read_json(args.catalog)
    if args.action in writers:
        fresh = writers[args.action](draft,catalog)
        with args.out.open("x",encoding="utf8") as f:
            json.dump(fresh,f,ensure_ascii=False,indent=2)
        print(fresh["measurement"]["plan_id"])
        return
    bundle = compile_draft(draft,catalog)
    if args.action=="runner-input":
        print(json.dumps(runner_input(bundle,args.out)))
    elif args.action=="preview":
        print(json.dumps(bundle,ensure_ascii=False,indent=2))
    elif args.action=="freeze":
        if bundle["manifest"]["design"] in CASE_DESIGNS and "analysis" not in draft:
            parser.error("新实验需先用 prepare 生成声明评分版本的草案")
        print(freeze(bundle))
    else:
        print(json.dumps(run(bundle,args.plan,limit=args.limit,status=args.action=="status"),indent=2))


if __name__=="__main__":
    main()
