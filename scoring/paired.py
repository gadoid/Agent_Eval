"""Frozen pair comparison. Uses effective item verdicts without launching a judge."""
import json
import re
from hashlib import sha256

from .chain import answer_sha
from .items import SCALES, build_context, extract_items, item_sha_of, qkey_of, standard_fp_of


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(tag, *values):
    data = json.dumps([tag,*values],sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)
    return sha256(data.encode()).hexdigest()


def metrics(store, s, chain, record, *, audit=False):
    ctx=build_context(record)
    items={item.id:item for item in extract_items(ctx)}
    aid=s["answer_id"]
    rows={x["row"]["item_id"]:x for x in store.effective_rows(aid,s["standard_fp"],chain)}
    output={}
    for k,positive in (("X1","采信"),("F1","对")):
        if k not in rows:
            output[k]={"excluded":"missing_verdict"}
            continue
        v,eff=rows[k]["row"],rows[k]["eff"]
        item=items[k]
        require(v["kind"]==item.kind and v["turn"]==item.turn==2 and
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


def summarize(pairs):
    result={}
    for metric in ("X1","F1","abstention"):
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
            and bundle["synthetic"] is True and manifest["design"]=="paired-followup@1.0.0"
            and bundle["measurement"]["manifest_id"]==manifest["manifest_id"]
            and manifest["manifest_id"]==digest("experiment-manifest/v1",
                {k:v for k,v in manifest.items() if k!="manifest_id"}), "unsupported registration")
    return bundle


def report(store, saved, chain):
    bundle = registration(saved)
    manifest = bundle["manifest"]
    require(chain in {c["chain_sha"] for c in store.chains()}, "unknown scoring chain")
    design = bundle["preview"]["design"]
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
            cell["metrics"] = {k:{"excluded":"missing_answer"} for k in ("X1","F1","abstention")}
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
        if record["status"]!="ok":
            cell["metrics"] = {k:{"excluded":"execution_error"} for k in ("X1","F1","abstention")}
            continue
        turns = record["turns"]
        require(record["skills_sha256"]==manifest["source_fp"] and
                [t["input"] for t in turns]==[design["first_turn"],design["factor"][group]]
                and all(t["status"]=="ok" and t["source"]=="live" for t in turns)
                and turns[-1]["output"]==record["final_output"],"input or output drift")
        session = record["artifacts"]["session_id"]
        require(session and session not in sessions, "session reuse")
        sessions.add(session)
        tools.add(answer["tools_sha"])
        subjects.add(run["subject_json"])
        require(answer["tools_sha"] and run["subject_json"] and len(tools)==len(subjects)==1,
                "observed tools or subject drift")
        cell["metrics"] = metrics(store,s,chain,record,audit=True)
    require(pairs and all(set(p)=={"control","candidate"} and p["control"]["trial"]==p["candidate"]["trial"]
                          for p in pairs.values()), "invalid pair design")
    body = dict(kind="PairedReport",policy="turn2-strict-v1",synthetic=True,
                registration_id=bundle["registration_id"],plan_id=manifest["plan_id"],
                manifest_id=manifest["manifest_id"],measurement_id=bundle["measurement"]["measurement_id"],
                criteria_sha=design["fixed"]["controls"]["rules"],decision=bundle["decision"],
                chain=chain,pairs=pairs,summary=summarize(pairs))
    return dict(body,report_id=digest("scoring-paired/v1",body))


def replay(snapshot):
    body = {k:v for k,v in snapshot.items() if k!="report_id"}
    require(body.get("kind")=="PairedReport" and body.get("policy")=="turn2-strict-v1"
            and snapshot.get("report_id")==digest("scoring-paired/v1",body)
            and body["summary"]==summarize(body["pairs"]), "paired report drift")
    return snapshot
