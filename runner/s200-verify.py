#!/usr/bin/env python
"""核验 s200 全量批次：段数、双采样、入库与判定覆盖。全部 8 配置齐备才退出 0。"""
import collections
import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIGS = [
    ("deepseek-v4-flash", "low"), ("deepseek-v4-flash", "high"),
    ("deepseek-v4-pro", "low"), ("deepseek-v4-pro", "high"),
    ("glm-5.3", "low"), ("glm-5.3", "high"),
    ("glm-5.3-flash", "low"), ("glm-5.3-flash", "high"),
]
VERSION = "v20261031-4"
con = sqlite3.connect(f"file:{ROOT / 'archive/eval.db'}?mode=ro", uri=True)

bad = 0
print(f"{'config':28} {'seg':>4} {'ok':>4} {'trial':>5} {'done':>4} {'run':>4} {'ans':>4} {'concl':>5} {'undec':>5}")
for model, effort in CONFIGS:
    tag = f"{model}/{effort}"
    run_dir = ROOT / "runner" / "out" / f"s200-{model}-{effort}"
    results = run_dir / "results.jsonl"
    seg = ok = trial_ok = 0
    if results.exists():
        rows = [json.loads(l) for l in results.read_text(encoding="utf-8").splitlines() if l.strip()]
        seg = len(rows)
        ok = sum(r.get("status") == "ok" for r in rows)
        per_uid = collections.defaultdict(set)
        for r in rows:
            per_uid[r["uid"]].add(r.get("trial"))
        trial_ok = sum(1 for s in per_uid.values() if s == {1, 2})
    done = (ROOT / "logs" / f"s200-{model}-{effort}.done").exists()
    run = con.execute(
        "select run_id, diagnostic from runs where run_dir like ? and evalset_version=? "
        "order by imported_at desc limit 1",
        (f"%s200-{model}-{effort}", VERSION),
    ).fetchone()
    ans = concl = undec = 0
    if run:
        rid = run[0]
        ans = con.execute("select count(distinct episode_id) from answers where run_id=?", (rid,)).fetchone()[0]
        concl = con.execute("select count(*) from conclusions c join answers a using(answer_id) where a.run_id=?", (rid,)).fetchone()[0]
        undec = con.execute(
            "select count(*) from conclusions c join answers a using(answer_id) where a.run_id=? and c.status='undecided'",
            (rid,),
        ).fetchone()[0]
    good = (done and seg == 400 and ok == 400 and trial_ok == 200 and run
            and run[1] == 0 and ans == 400 and concl == 400)
    if not good:
        bad += 1
    print(f"{tag:28} {seg:4} {ok:4} {trial_ok:5} {str(done):>4} {str(bool(run)):>4} {ans:4} {concl:5} {undec:5}")

print("PASS" if bad == 0 else f"INCOMPLETE: {bad} 个配置未齐备")
sys.exit(0 if bad == 0 else 1)
