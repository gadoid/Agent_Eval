"""M9.9 本地预登记。仅允许 M9.2 模拟器，冻结不等于实跑授权。"""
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
from .preview import ROOT, followup_example, normalize, effective_cases, _base_case
from .rehearse import simulate, verify_artifacts

DRAFT = ROOT/"doc/41-preregistration/followup.json"
CATALOG = ROOT/"doc/39-dimensions/catalog.json"
REGISTRY = ROOT/"archive/preregistrations"
HISTORY = ROOT/"archive"
KEYS = {"turn2.answer","skill.body","skill.note","turn2.skills"}


def preview_of(draft):
    check(isinstance(draft,dict) and set(draft)=={"kind","version","append","pairs","measurement","decision"}
          and draft["kind"]=="FollowupRegistration" and type(draft["version"]) is int
          and draft["version"]==1 and text(draft["append"]) and type(draft["pairs"]) is int
          and 1<=draft["pairs"]<=100, "invalid follow-up draft")
    rules = draft["decision"]
    check(isinstance(rules,dict) and set(rules)=={"X1","F1","abstention","missing","contrast"}
          and all(text(v) for v in rules.values()),"incomplete decision rules")
    control = followup_example(trials=1)["design"]["factor"]["control"]
    return followup_example(candidate=control+"\n"+draft["append"],trials=draft["pairs"])


def prepare(draft, catalog):
    """显式派生新草案，不更新原文件和已登记计划。"""
    fresh = deepcopy(draft)
    spec = fresh["measurement"]
    spec["plan_id"] = preview_of(fresh)["plan_id"]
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
    check(design["factor"]["id"]=="user.turn2.append" and design["measurement"]["item"]=="X1"
          and design["measurement"]["turn"]==2,"unsupported design")
    measurement = compile_measurement(spec,manifest,catalog,
        factors=[dict(component="prompt",information="instruction",factor="user.turn2.append")],
        constants=[dict(component="skill",information="fact",binding="j1.ec-0401",
                        source_fp=manifest["source_fp"])],evidence_keys=KEYS)
    check(all("turn2.answer" in h["evidence"] for h in spec["hypotheses"]),"answer evidence required")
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
    base = _base_case()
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
    return dict(manifest=manifest,registration_id=bundle["registration_id"],base=base,cases=cases,
                runtime=design["runtime"],controls=design["fixed"]["controls"],synthetic=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=["prepare","preview","freeze","simulate","status","runner-input"])
    parser.add_argument("--out",type=Path)
    parser.add_argument("--draft",type=Path,default=DRAFT)
    parser.add_argument("--catalog",type=Path,default=CATALOG)
    parser.add_argument("--plan")
    parser.add_argument("--limit",type=int)
    args = parser.parse_args()
    if (args.action in ("simulate","status"))!=bool(args.plan) or (args.limit is not None and args.action!="simulate"):
        parser.error("simulate/status require --plan, only simulate accepts --limit")
    if (args.action=="prepare" and not args.out) or (args.out and args.action not in ("prepare","runner-input")):
        parser.error("prepare requires --out, runner-input optionally reserves --out")
    draft,catalog = read_json(args.draft),read_json(args.catalog)
    if args.action=="prepare":
        fresh = prepare(draft,catalog)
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
        print(freeze(bundle))
    else:
        print(json.dumps(run(bundle,args.plan,limit=args.limit,status=args.action=="status"),indent=2))


if __name__=="__main__":
    main()
