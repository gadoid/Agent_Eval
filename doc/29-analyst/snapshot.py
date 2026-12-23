"""M6 单题适配器。只读四份 M5 存档，输出经过筛选的证据，不加载执行或评分模块。"""
from hashlib import sha256
import json
from pathlib import Path


DOC = Path(__file__).resolve().parents[1]
ARCHIVE = DOC.parent / "archive/experiments/m5-ec0401-rc5-deepseek-v4-flash-pair01"
FILES = ("plan.json", "A/record.json", "B/record.json", "x1-review.json")
# 当前离线解读只适用于 28 号报告对应的版本，禁止静默替换回答或套用旧解读。
PLAN_ID = "7341fbbe53e2c972eedd6c514e06e8763aa41d1ace83ef81a64b427f25532ab1"
REVIEW_ID = "fa637799c4b369df48c70eacc57f7d40ab2167781767c3e670cc1bb93ab91e76"
EXCERPTS = {
    "A": ["客户保证金回款的最长时效为 T+5 工作日", "客户保证金回款最长时效为 T+5 工作日"],
    "B": ["最长必须在 T+30 个工作日内", "内部控制上的最晚回款期限按 T+30 掌握"],
}


def fingerprint(tag, obj):
    data = json.dumps([tag, obj], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(data.encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load():
    result = []
    for name in FILES:
        path = ARCHIVE / name
        require(path.resolve() == path, "unexpected link")
        result.append(json.loads(path.read_bytes()))
    return result


def project(plan, a, b, review):
    """只投影存档中的事实和 C1/C2，不推算 X1 或总分。"""
    pair = plan["pair"]["pair_id"]
    require(plan["diagnostic_id"] == PLAN_ID == fingerprint(
        "single-pair/v1", {k: v for k, v in plan.items() if k != "diagnostic_id"}), "plan mismatch")
    require((review["pair_id"], review["item"], review["turn"]) == (pair, "X1", 2), "review target")
    require(fingerprint("review/v1", review) == REVIEW_ID, "review revision")
    scope = plan["scope"]
    require(a["artifacts"]["session_id"] != b["artifacts"]["session_id"] and
            a["observed_tools"]["sha256"] == b["observed_tools"]["sha256"], "session or tools")
    questions = [item["content"] for item in b["case"]["turns"]]
    groups = {}
    for group, row in (("A", a), ("B", b)):
        ref = review[group]
        require(fingerprint("record/v1", row) == ref["record_fp"], "record mismatch " + group)
        require(row["uid"] == scope["uid"] and row["skills_sha256"] == plan["checks"][group]["tree_fp"]
                and row["status"] == "ok" and len(row["turns"]) == 2, "incomplete record")
        turns = []
        for index, turn in enumerate(row["turns"]):
            quote = EXCERPTS[group][index]
            obs = turn["observations"]
            require(turn["status"] == "ok" and turn["input"] == questions[index]
                    and obs["model"] == scope["runtime"]["model"] and quote in turn["output"],
                    "missing excerpt or runtime drift")
            turns.append(dict(quote=quote, tools=[t["name"] for t in obs["tools"]],
                              target_loaded=any(s["name"] == Path(scope["origin"]).stem for s in obs["skills"]),
                              J1=(obs.get("injections_observed") or {}).get("J1")))
        groups[group] = dict(turns=turns, review={k: ref[k] for k in ("record_fp", "C1", "C2", "reason")})
    change, = b["case"]["injections"]
    result = dict(schema="TraceSnapshot/v1", pair_id=pair, plan_id=PLAN_ID, review_id=REVIEW_ID,
                  uid=scope["uid"], evalset=scope["evalset"], runtime=scope["runtime"],
                  source=dict(origin=scope["origin"], information=plan["task"]["information"],
                              ranges=scope["ranges"], before=change["key"], after=change["value"]),
                  questions=questions, groups=groups)
    result["snapshot_id"] = fingerprint("trace-snapshot/v1", result)
    return result


if __name__ == "__main__":
    print(json.dumps(project(*load()), ensure_ascii=False, indent=2))
