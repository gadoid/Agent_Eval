"""M3 离线演练。仅使用仓库合成材料，所有目录均由临时工作区创建。"""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "23-experiment"))
import plan
from reference import digest, identity, index, require

# 固定演示清单，拒绝将配置中的外部路径传给文件系统。
FILES = {"fixture/" + f for f in (
    "settlement.md", "supplement.md", "logistics.md", "tool.json", "memory.json")}


def freeze(ctx, preview):
    """取 M1 原字节、M2 演示注入载荷和身份，独立构建不可派发的演练清单。"""
    require(ctx == plan.inputs(False), "synthetic inputs only")
    plan.verify_frozen(preview, ctx)
    require(not preview["executable"] and not preview["issues"] and
            preview["simulated"] == preview["requested"] == 9, "incomplete simulation")
    require(set(ctx["files"]) == FILES, "unexpected source files")
    lock = ctx["lock"]
    components = index(lock["components"])
    occurrences = index(lock["occurrences"])
    task, = preview["tasks"]
    row = ctx["cases"][task["uid"]]
    op, = row["injections"]
    samples = []
    for block in preview["blocks"]:
        require(block["status"] == "simulation", "blocked sample")
        for sample in block["samples"]:
            group = task["groups"][sample["group"]]
            edits = []
            for oid in group["positions"]:
                o = occurrences[oid]
                require(o["information"] == task["information"] and
                        o["text_fp"] == digest(op["key"].encode()), "wrong target")
                edits.append(dict(position=oid, file=components[o["component"]]["origin"],
                                  start=o["start"], end=o["end"], old=op["key"], new=op["value"]))
            require(len(edits) == {"A": 0, "B": 2, "C": 3}[sample["group"]], "count mismatch")
            samples.append(dict(**sample, uid=task["uid"], trial=block["trial"],
                                pair_id=block["pair_id"], intervention_fp=group["intervention_fp"],
                                sequence=len(samples)+1, edits=edits))
    return dict(kind="CopyRehearsal", executable=False, plan_id=preview["plan_id"],
                source_fp=preview["source_fp"], case_fp=task["case_fp"],
                standard_fp=task["standard_fp"], samples=samples)


def inventory(root):
    require(root.is_dir() and not root.is_symlink(), "invalid root")
    files = {}
    for path in root.rglob("*"):
        name = path.relative_to(root).as_posix()
        require(not path.is_symlink() and path.resolve() == root.resolve() / name, "linked path")
        if path.is_dir():
            require(name == "fixture", "extra directory")
        else:
            require(path.is_file() and path.stat().st_nlink == 1, "linked file")
            files[name] = path.read_bytes()
    return files


def validate_edits(original, edits):
    ordered = defaultdict(list)
    for e in sorted(edits, key=lambda x: (x["file"], x["start"])):
        name, start, end = e["file"], e["start"], e["end"]
        require(name in original and 0 <= start < end <= len(original[name]), "invalid range")
        require(not ordered[name] or ordered[name][-1]["end"] <= start, "overlap")
        require(original[name][start:end] == e["old"].encode() and e["old"] != e["new"],
                "invalid original")
        ordered[name].append(e)
    return ordered


def audit(original, actual, edits):
    """沿原文正向检查间隔、替换段与尾部，保留新旧坐标。"""
    require(original.keys() == actual.keys(), "inventory mismatch")
    ordered = validate_edits(original, edits)
    evidence = []
    for name, before in sorted(original.items()):
        after = actual[name]
        i = j = 0
        ranges = []
        for e in ordered[name]:
            gap = before[i:e["start"]]
            require(after[j:j+len(gap)] == gap, "outside target")
            j += len(gap)
            replacement = e["new"].encode()
            stop = j + len(replacement)
            require(after[j:stop] == replacement, "wrong replacement")
            ranges.append(dict(position=e["position"], before=[e["start"], e["end"]],
                               after=[j, stop], old_fp=digest(before[e["start"]:e["end"]]),
                               new_fp=digest(after[j:stop])))
            i, j = e["end"], stop
        require(before[i:] == after[j:], "outside target")
        evidence.append(dict(file=name, before_fp=digest(before), after_fp=digest(after),
                             outside_equal=True, ranges=ranges))
    return evidence


def materialize(base, dst, original, edits):
    require(inventory(base) == original, "source drift")
    ordered = validate_edits(original, edits)
    shutil.copytree(base, dst)
    require(inventory(dst) == original, "copy mismatch")
    for name, ranges in ordered.items():
        data = (dst / name).read_bytes()
        for e in reversed(ranges):
            data = data[:e["start"]] + e["new"].encode() + data[e["end"]:]
        (dst / name).write_bytes(data)
    evidence = audit(original, inventory(dst), edits)
    require(inventory(base) == original, "original changed")
    return evidence


def observe(channel, events, complete, position):
    """仅用于检验探针的缺失语义，事件必须在同一尝试中按轮次预先分流。"""
    require(channel in {"tool_result", "request_context"}, "unknown channel")
    if events is None:
        return "unknown"
    relevant = [e for e in events if e["channel"] == channel]
    if any(e.get("position") == position and e.get("evidence_ref") for e in relevant):
        return "hit"
    if any(not e.get("position") or not e.get("evidence_ref") for e in relevant):
        return "unknown"
    return "miss" if complete else "unknown"


def checkpoint(path, record):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def rehearse(root, manifest, interrupt=False):
    """单进程演练。故意让首个 B 在校验后模拟超时，只补一次。"""
    ctx = plan.inputs(False)
    require(manifest == freeze(ctx, plan.compile_plan(**ctx)), "stale or invalid rehearsal")
    original = ctx["files"]
    base = root / "source"
    stamp = identity("copy-demo/v1", manifest, digest(Path(__file__).read_bytes()))
    if not (root / "lock.json").exists():
        require(not any(root.iterdir()), "uncertain workspace")
        (base / "fixture").mkdir(parents=True)
        for name, data in original.items():
            (base / name).write_bytes(data)
        checkpoint(root / "lock.json", stamp)
    require(json.loads((root / "lock.json").read_text(encoding="utf-8")) == stamp, "lock mismatch")
    require(inventory(base) == original, "source drift")
    records = []
    for sample in manifest["samples"]:
        for number in (1, 2):
            aid = identity("demo-attempt/v1", stamp, sample["sample_id"], number)
            directory = root / aid
            receipt = directory / "receipt.json"
            dst = directory / "copy"
            timeout = sample["trial"] == 1 and sample["group"] == "B" and number == 1
            common = dict(attempt_id=aid, attempt=number, sample_id=sample["sample_id"],
                          pair_id=sample["pair_id"], sequence=len(records)+1,
                          group=sample["group"], trial=sample["trial"], session_id=None,
                          status="simulated_timeout" if timeout else "copy_verified",
                          tool_result="not_applicable", request_context="not_applicable")
            if directory.exists():
                require(receipt.exists(), "attempt unresolved")
                record = json.loads(receipt.read_text(encoding="utf-8"))
                require(record["status"] != "blocked", "blocked attempt")
                evidence = audit(original, inventory(dst), sample["edits"])
                require(record == dict(common, files=evidence), "receipt mismatch")
            else:
                directory.mkdir()
                try:
                    evidence = materialize(base, dst, original, sample["edits"])
                except (OSError, ValueError) as error:
                    checkpoint(receipt, {**common, "status": "blocked", "reason": str(error)})
                    raise
                record = dict(common, files=evidence)
                checkpoint(receipt, record)
            records.append(record)
            if not timeout:
                break
            if interrupt:
                return records
    return records


def run_demo():
    ctx = plan.inputs(False)
    manifest = freeze(ctx, plan.compile_plan(**ctx))
    with TemporaryDirectory(prefix="ae-m3-") as work:
        root = Path(work)
        partial = rehearse(root, manifest, interrupt=True)
        complete = rehearse(root, manifest)
        require(partial == complete[:len(partial)], "lost evidence")
        selected = [r for r in complete if r["status"] == "copy_verified"]
        require(len(selected) == len({r["sample_id"] for r in selected}) == 9, "duplicate sample")
        return dict(manifest=manifest, attempts=complete, interrupted_after=len(partial),
                    verified=len(selected), model_requests=0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    report = run_demo()
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        for a in report["attempts"]:
            print(a["sequence"], a["group"], "trial", a["trial"], "attempt", a["attempt"],
                  a["status"], "ranges", sum(len(f["ranges"]) for f in a["files"]))
        print("verified samples", report["verified"], "model requests", report["model_requests"])
