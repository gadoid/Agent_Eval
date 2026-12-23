"""M9.2 本地演练。固定使用模拟适配器，不能连接模型或正式评分库。"""
import argparse
from collections import Counter
import json
from pathlib import Path
import sqlite3
import subprocess

from .journal import isolated, journal
from .manifest import require
from .preview import ROOT, followup_example, normalize, scope_example


def receipt(row):
    return {k:row[k] for k in ("qkey","standard_fp","intervention_fp")}


def simulate(row, folder, fail):
    """每次尝试有独立输入收据与会话标记。只演练生命周期，无业务回答。"""
    with (folder/"work/input.json").open("x", encoding="utf8") as stream:
        json.dump(receipt(row), stream)
    session = "demo-" + row["attempt_id"]
    with (folder/"session/id").open("x", encoding="utf8") as stream:
        stream.write(session)
    if fail:
        return {"status":"failed","error":"simulated_failure","session":session}
    return {"status":"ok","session":session,"output":"synthetic:"+row["answer_id"]}


def verify_artifacts(path, row):
    if row["status"] == "interrupted" or row["outcome"].get("error") == "adapter_error":
        return  # 可能尚未写完，保留现场，不推断成功。
    folder = path / row["run_id"]
    saved = json.loads(isolated(folder/"work/input.json").read_bytes())
    session = isolated(folder/"session/id").read_text(encoding="utf8")
    require(saved == receipt(row) and session == row["outcome"]["session"]
            and session == "demo-"+row["attempt_id"], "rehearsal evidence drift")


def rehearse(preview, *, root=None, limit=None, fail_at=None, retry=None, status=False):
    manifest = normalize(preview)
    samples = manifest["samples"]
    require(limit is None or type(limit) is int and limit > 0, "limit must be positive")
    require(fail_at is None or type(fail_at) is int and 1<=fail_at<=len(samples), "unknown sequence")
    require(not status or (retry is None and limit is None and fail_at is None), "status only")
    require(retry is None or limit is None, "retry selects one attempt")
    if root is None:
        root = ROOT/"archive/rehearsals"
    with journal(root, manifest, existing=status or retry is not None) as log:
        before, latest = log.history()
        for previous in before:
            verify_artifacts(log.path, previous)
        pending = [(s,1) for s in samples if s["sample_id"] not in latest]
        if retry is not None:
            target = next((r for r in latest.values() if r["attempt_id"]==retry), None)
            require(target and target["status"] in ("failed","interrupted"),
                    "retry requires latest failed or interrupted attempt_id")
            pending = [(log.samples[target["sample_id"]], target["attempt"]+1)]
        if status:
            pending = []
        if fail_at is not None:
            require(any(s["sequence"]==fail_at for s,n in pending[:limit]),"failure target not pending")
        for sample,n in pending[:limit]:
            row,folder = log.start(sample,n)
            try:
                outcome = simulate(row,folder,row["sequence"]==fail_at)
            except Exception:
                # 不将适配器异常详情或环境变量写入日志。
                log.finish(row,{"status":"failed","error":"adapter_error"})
                raise
            log.finish(row,outcome)
            verify_artifacts(log.path, dict(row,status=outcome["status"],outcome=outcome))
            if outcome["status"]!="ok":
                break
        attempts, latest = log.history()
        counts = Counter(row["status"] for row in latest.values())
        total = len(samples)
        return dict(kind="RehearsalReport",synthetic=True,executable=False,
                    plan_id=manifest["plan_id"],manifest_id=manifest["manifest_id"],
                    planned=total,dispatched=len(attempts)-len(before),
                    pending=total-len(latest),ok=counts["ok"],failed=counts["failed"],
                    interrupted=counts["interrupted"],complete=counts["ok"]==total,
                    retryable=[r["attempt_id"] for r in latest.values() if r["status"]!="ok"],
                    attempts=attempts)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group(required=True)
    group.add_argument("--example",choices=("scope","followup"))
    group.add_argument("--plan",type=Path,help="M2 或 M8 原始预览文件")
    cli.add_argument("--limit",type=int,help="本次最多新增的模拟尝试数")
    cli.add_argument("--fail-at",type=int,help="在指定清单序号模拟失败并暂停")
    cli.add_argument("--retry",help="只重试指定的失败或中断 attempt_id")
    cli.add_argument("--status",action="store_true",help="仅查看已有记录")
    args = cli.parse_args()
    try:
        if args.plan:
            preview = json.loads(args.plan.read_text(encoding="utf-8-sig"))
        else:
            preview = scope_example() if args.example=="scope" else followup_example()
        result = rehearse(preview,limit=args.limit,fail_at=args.fail_at,
                          retry=args.retry,status=args.status)
    except (KeyError,OSError,ValueError,TypeError,sqlite3.Error,subprocess.TimeoutExpired) as exc:
        cli.error(str(exc))
    print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
