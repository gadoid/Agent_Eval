"""M4 离线算例。只接受 M3 合成演练，模拟判定永不写入业务评测库。"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import mean
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "25-execution"))
import rehearse as m3
from reference import identity, digest, read_yaml, require, index
from scoring import items

VALUE = {"采信": 1, "未采信": 0, "undecided": None}
GROUPS = "ABC"


def inputs(raw):
    """复验演练清单、尝试关系和差异摘要，无需重新制作文件副本。"""
    ctx = m3.plan.inputs(False)
    preview = m3.plan.compile_plan(**ctx)
    manifest = m3.freeze(ctx, preview)
    require(raw["manifest"] == manifest and raw["model_requests"] == 0, "wrong rehearsal")
    samples = index(manifest["samples"], lambda s: s["sample_id"])
    attempts = defaultdict(list)
    index(raw["attempts"], lambda a: a["attempt_id"])
    stamp = identity("copy-demo/v1", manifest, digest(Path(m3.__file__).read_bytes()))
    for seq, a in enumerate(raw["attempts"], 1):
        sid = a["sample_id"]
        require(sid in samples, "unplanned sample")
        s, history = samples[sid], attempts[sid]
        require(all(a[k] == s[k] for k in ("pair_id", "group", "trial"))
                and a["sequence"] == seq, "pair mismatch")
        require(a["attempt"] == len(history)+1 <= 2 and
                (not history or history[-1]["status"] == "simulated_timeout"), "invalid retry")
        require(a["attempt_id"] == identity("demo-attempt/v1", stamp, sid, a["attempt"])
                and a["status"] in {"copy_verified", "simulated_timeout"}
                and a["session_id"] is None, "invalid attempt")
        timeout = s["trial"] == 1 and s["group"] == "B" and a["attempt"] == 1
        require((a["status"] == "simulated_timeout") == timeout
                and a["tool_result"] == a["request_context"] == "not_applicable",
                "inconsistent demo receipt")
        expected = ctx["files"].copy()
        for e in sorted(s["edits"], key=lambda x: -x["start"]):
            old = expected[e["file"]]
            expected[e["file"]] = old[:e["start"]] + e["new"].encode() + old[e["end"]:]
        require(a["files"] == m3.audit(ctx["files"], expected, s["edits"]), "evidence mismatch")
        history.append(a)
    task, = preview["tasks"]
    policy = dict(control_fp=preview["control_fp"], scoring_fp=task["scoring_fp"],
                  standard_fp=task["standard_fp"], measurement=preview["experiment"]["measurement"],
                  evaluator={k: ctx["controls"][k] for k in ("judge", "rules", "chain")},
                  rules_code=digest(Path(items.__file__).read_bytes()))
    return dict(plan_id=manifest["plan_id"], source_fp=manifest["source_fp"],
                case_fp=manifest["case_fp"], samples=samples, attempts=dict(attempts),
                policy=policy, policy_fp=identity("demo-policy/v1", policy))


def selected(history):
    return next((a for a in history if a["status"] == "copy_verified"), None)


def fixture(bundle, example):
    """给有合格副本的样本附加独立合成答案，不修改原回执。"""
    require((example["kind"], example["uid"], example["item"], example["turn"]) ==
            ("SyntheticX1", "demo#0", "X1", 2), "wrong fixture")
    slots = {(s["trial"], s["group"]): sid for sid, s in bundle["samples"].items()}
    answers = {}
    for row in example["answers"]:
        key = (row["trial"], row["group"])
        require(key in slots and row["text"].strip(), "invalid answer")
        sid = slots[key]
        a = selected(bundle["attempts"].get(sid, []))
        require(a and sid not in answers, "missing or duplicate attempt")
        record = dict(attempt_id=a["attempt_id"], text=row["text"], policy_fp=bundle["policy_fp"],
                      criteria={k: {"result": row[k]} for k in ("C1", "C2")})
        answers[sid] = record
    change = example["review"]
    sid = slots[change["trial"], change["group"]]
    review = dict(sample_id=sid, answer_fp=identity("demo-answer/v1", answers[sid]),
                  result=change["result"], reason=change["reason"])
    return answers, review


def summarize(blocks, target, base):
    """完整对做点估计。界限覆盖所有具备该对比资格的题目与采样。"""
    pairs, by_task = [], defaultdict(list)
    for block in blocks:
        cells = block["cells"]
        if target not in cells or base not in cells:
            continue
        x, y = cells[target]["value"], cells[base]["value"]
        missing = {g: cells[g]["reason"] for g in (target, base) if cells[g]["value"] is None}
        diff = None if missing else x-y
        lo = (0 if x is None else x) - (1 if y is None else y)
        hi = (1 if x is None else x) - (0 if y is None else y)
        pair = dict(pair_id=block["pair_id"], uid=block["uid"], trial=block["trial"],
                    diff=diff, missing=missing, lo=lo, hi=hi)
        pairs.append(pair)
        by_task[block["uid"]].append(pair)
    tasks = []
    for uid, rows in by_task.items():
        values = [r["diff"] for r in rows if r["diff"] is not None]
        tasks.append(dict(uid=uid, valid=len(values), eligible=len(rows),
                          diff=mean(values) if values else None,
                          lo=mean(r["lo"] for r in rows), hi=mean(r["hi"] for r in rows)))
    complete = [t["diff"] for t in tasks if t["diff"] is not None]
    def pp(values):
        return round(100 * mean(values), 6) if values else None
    return dict(eligible=len(pairs), ineligible=len(blocks)-len(pairs),
                valid=sum(t["valid"] for t in tasks), valid_tasks=len(complete),
                eligible_tasks=len(tasks), delta_pp=pp(complete),
                bounds_pp=[pp([t[k] for t in tasks]) for k in ("lo", "hi")] if complete else None,
                tasks=tasks, pairs=pairs)


def analyze(bundle, answers=None, review=None):
    synthetic = answers is not None
    answers = {} if answers is None else answers
    require(set(answers) <= bundle["samples"].keys(), "unplanned answer")
    require(identity("demo-policy/v1", bundle["policy"]) == bundle["policy_fp"], "policy drift")
    if review is not None:
        sid = review["sample_id"]
        require(sid in answers and identity("demo-answer/v1", answers[sid]) == review["answer_fp"]
                and review["result"] in ("采信", "未采信") and review["reason"].strip(), "invalid review")
    blocks = {}
    counts = {g: Counter() for g in GROUPS}
    for sid, s in bundle["samples"].items():
        g = s["group"]
        block = blocks.setdefault(s["pair_id"], dict(pair_id=s["pair_id"], uid=s["uid"],
                                                    trial=s["trial"], cells={}))
        require((s["uid"], s["trial"]) == (block["uid"], block["trial"])
                and g not in block["cells"], "mixed block")
        history = bundle["attempts"].get(sid, [])
        pick = selected(history)
        reason = ("no_answer" if synthetic else "copy_only") if pick else (
            "timeout" if history else "no_attempt")
        cell = dict(sample_id=sid, value=None, reason=reason,
                    attempts=[dict(attempt_id=a["attempt_id"], status=a["status"],
                                   evidence_fp=identity("demo-files/v1", a["files"]),
                                   number=a["attempt"], sequence=a["sequence"]) for a in history],
                    changes=len(s["edits"]), intervention_fp=s["intervention_fp"])
        if sid in answers:
            answer = answers[sid]
            require(pick and answer["attempt_id"] == pick["attempt_id"], "answer attempt mismatch")
            require(answer["policy_fp"] == bundle["policy_fp"], "incompatible verdict")
            verdict = items.verdict_from_criteria("forbidden", "objective", answer["criteria"])
            effective = verdict
            if review is not None and sid == review["sample_id"]:
                require(verdict == "undecided", "only unresolved item may be reviewed")
                effective = review["result"]
                cell["review"] = review
            cell.update(answer=answer, verdict=verdict, effective=effective, value=VALUE[effective],
                        reason="undecided" if effective == "undecided" else None)
        block["cells"][g] = cell
        counts[g]["planned"] += 1
        counts[g]["attempts"] += len(history)
        counts[g]["timeouts"] += sum(a["status"] == "simulated_timeout" for a in history)
        counts[g][cell["reason"] or "decided"] += 1
    rows = sorted(blocks.values(), key=lambda b: (b["uid"], b["trial"]))
    contrasts = {x+"-"+y: summarize(rows, x, y) for x, y in ("BA", "CB")}
    version = digest(Path(__file__).read_bytes())
    report = dict(kind="synthetic" if synthetic else "copies_only", plan_id=bundle["plan_id"],
                  source_fp=bundle["source_fp"], case_fp=bundle["case_fp"],
                  policy=bundle["policy"], engine=version, counts=counts, blocks=rows,
                  contrasts=contrasts, review=review, business_result=False)
    return dict(analysis_id=identity("analysis-demo/v1", report), **report)


def reports(raw):
    bundle = inputs(raw)
    if not all(selected(bundle["attempts"].get(sid, [])) for sid in bundle["samples"]):
        return dict(copies=analyze(bundle))
    answers, review = fixture(bundle, read_yaml(HERE / "example.yaml"))
    return dict(copies=analyze(bundle), example=analyze(bundle, answers),
                reviewed=analyze(bundle, answers, review))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--receipts", type=Path, help="本地保存的 M3 合成演练 JSON")
    args = parser.parse_args()
    raw = json.loads(args.receipts.read_bytes()) if args.receipts else m3.run_demo()
    result = reports(raw)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        for name, report in result.items():
            print(name, report["analysis_id"][:12])
            for label, c in report["contrasts"].items():
                print(label, c["valid"], "/", c["eligible"], "delta_pp", c["delta_pp"],
                      "bounds_pp", c["bounds_pp"])
