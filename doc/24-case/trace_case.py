"""用例溯源只读样例。只在内存中编译，不发布用例，不写入实验结果。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "23-experiment"))
import plan
from evalset import md2case
from reference import identity, read_yaml, require

CASES = plan.ROOT / "evalset" / "cases"


def index_cases(rows):
    """只匹配已发布用例。重新编译必须得到相同的整行，禁止仅根据文件名关联。"""
    files = {}
    ids = {r["case_id"] for r in rows.values()}
    for path in CASES.rglob("*.md"):
        if path.stem in ids:
            require(path.stem not in files, "ambiguous case file " + path.stem)
            files[path.stem] = path
    points = md2case.load_knowledge([CASES.parent / "knowledge"])
    evidence = {}
    for uid, row in rows.items():
        cid = row["case_id"]
        require(cid in files, "missing case " + cid)
        path = files[cid]
        text = path.read_text(encoding="utf-8")
        case = md2case.md_to_case(text, str(path))
        compiled = md2case.compile_case(case, points, row["evalset_version"])
        require(any(item == row and item["uid"] == uid for item in compiled),
                "snapshot mismatch " + uid)
        label = row.get("source") or ""
        evidence[uid] = dict(case_id=cid, uid=uid, version=row["evalset_version"],
                             path=path.relative_to(plan.ROOT).as_posix(), label=label,
                             kind="authored" if label.startswith("人工构造") else "unverified",
                             case_fp=identity("case/v1", row))
    return evidence


def trace(ctx, preview):
    plan.verify_frozen(preview, ctx)
    cases = index_cases(ctx["cases"])
    tasks = {t["uid"]: t for t in preview["tasks"]}
    traces = {}
    for block in preview["blocks"]:
        uid = block["uid"]
        task, case = tasks[uid], cases[uid]
        require(case["uid"] == uid and case["case_fp"] == task["case_fp"], "wrong case")
        for sample in block["samples"]:
            group = sample["group"]
            sid = sample["sample_id"]
            require(sid not in traces, "duplicate sample")
            traces[sid] = dict(sample_id=sid, pair_id=block["pair_id"], trial=block["trial"],
                               plan_id=preview["plan_id"], group=group, case=case,
                               information=task["information"], binding=task["binding"],
                               positions=len(task["groups"][group]["positions"]),
                               status=block["status"])
    return cases, traces


def demo(scene):
    """在独立演示版本中添加口语变体，保留父题和改写原因。"""
    require(scene["kind"] == "authored" and scene["scene"].strip()
            and scene["question"].strip(), "missing scenario")
    v = scene["variant"]
    require(scene["case_id"] == "ec-0401" and v["id"] == "V1" and v["turn"] == 1
            and v["rewrite"] == "口语" and v["reason"].strip(), "invalid variant")
    raw = (CASES / "lvyue/ec-0401.md").read_text(encoding="utf-8")
    base = md2case.md_to_case(raw)
    require(not base.get("variants") and not base.get("note") and v["text"].strip(), "unexpected variant")
    note = " ".join(["演示场景。", scene["scene"].strip(), scene["question"].strip(), v["reason"]])
    require(len(note.splitlines()) == len(v["text"].splitlines()) == 1, "single line expected")
    document = (raw.rstrip() + "\n\n## 变体\n"
                + f"- {v['id']}：{v['text']} 【轮次：{v['turn']}】【改写：{v['rewrite']}】\n\n"
                + "## 备注\n" + note + "\n")
    points = md2case.load_knowledge([CASES.parent / "knowledge"])
    seed, child = md2case.compile_case(md2case.md_to_case(document), points, "demo-only")
    original, = md2case.compile_case(base, points, "demo-only")
    require(seed == {**original, "note": note} and child["note"] == note, "scenario lost")
    require(seed["turns"][0] != child["turns"][0] and seed["turns"][1:] == child["turns"][1:],
            "unexpected dialogue change")
    for field in ("facts", "path", "scoring", "conditions", "injections", "evidence"):
        require(seed[field] == child[field], "unexpected change " + field)
    return dict(version="demo-only", parent=seed["uid"], child=child["uid"],
                before=seed["turns"][0]["content"], after=child["turns"][0]["content"],
                why=v["reason"], origin=scene["kind"], scene=scene["scene"], question=scene["question"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample", help="按完整 sample_id 查找试点样本")
    parser.add_argument("--demo", action="store_true", help="仅编译演示变体，无需试点数据")
    args = parser.parse_args()
    if args.demo:
        print(json.dumps(demo(read_yaml(HERE / "scene.yaml")), ensure_ascii=False, indent=2))
    else:
        ctx = plan.inputs(True)
        preview = plan.compile_plan(**ctx)
        cases, samples = trace(ctx, preview)
        if args.sample:
            if args.sample not in samples:
                parser.error("样本不属于本次预览")
            print(json.dumps(samples[args.sample], ensure_ascii=False, indent=2))
        else:
            print("snapshot", ctx["config"]["evalset"], "matched", len(cases),
                  dict(Counter(c["kind"] for c in cases.values())))
            print("tasks", len(preview["tasks"]), "blocks", len(preview["blocks"]),
                  "samples", len(samples), "executable", preview["executable"])
            print("example --sample", next(iter(samples)))
