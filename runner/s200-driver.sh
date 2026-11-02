#!/usr/bin/env bash
# 8 配置 × 200 用例 × trials 2 全量执行 + 模型判定入库。
# 逐配置串行；每个 run 校验 400 段全部 ok，判定连续失败 3 次即中止；
# 完成的配置写 .done，重跑跳过；未完成的 run 用 --resume 续跑。
set -uo pipefail
ROOT=D:/Agent_Eval
RUNNER=$ROOT/runner
EVALSET=$ROOT/evalset/dist/evalset-v20261031-4.jsonl
OPS=$ROOT/scoring/operators-judge.sparkseed.yaml
LOGS=$ROOT/logs
MASTER=$LOGS/s200-master.log
FAIL=$LOGS/s200-FAILED

mkdir -p "$LOGS"
rm -f "$FAIL"

log() { echo "[$(date '+%F %T')] $*" | tee -a "$MASTER"; }
abort() {
  log "ABORT: $*"
  echo "$(date '+%F %T') $*" > "$FAIL"
  exit 3
}

cd "$RUNNER" || abort "无法进入 runner 目录"

# 可用参数限定本次只跑哪些配置（如 `bash runner/s200-driver.sh glm-5.3-flash:low glm-5.3-flash:high`）
# 账号当前只放开 glm-5.3-flash：不传参会从 deepseek 配置起跑，401 会把整份凭据清掉。
CONFIGS=("$@")
if [ ${#CONFIGS[@]} -eq 0 ]; then
  CONFIGS=(deepseek-v4-flash:low deepseek-v4-flash:high \
           deepseek-v4-pro:low deepseek-v4-pro:high \
           glm-5.3:low glm-5.3:high \
           glm-5.3-flash:low glm-5.3-flash:high)
fi

for cfg in "${CONFIGS[@]}"; do
  m=${cfg%%:*}
  e=${cfg##*:}
  out=out/s200-${m}-${e}
  runlog=$LOGS/s200-${m}-${e}-run.log
  judgelog=$LOGS/s200-${m}-${e}-judge.log
  scorelog=$LOGS/s200-${m}-${e}-score.log
  donefile=$LOGS/s200-${m}-${e}.done

  if [ -f "$donefile" ]; then
    log "skip ${m}/${e}（已完成）"
    continue
  fi

  log "===== run ${m}/${e} → ${out}"
  run_ok=0
  for attempt in 1 2 3; do
    cd "$RUNNER" || abort "无法进入 runner 目录"
    node lib/cli.js run --evalset "$EVALSET" --profile profile.sparkseed.yaml \
      --out "$out" --resume --trials 2 --model "$m" --reasoning-effort "$e" \
      --anchors off --concurrency "${S200_CONCURRENCY:-3}" --max-error-rate 0.1 \
      > "$runlog" 2>&1
    rc=$?
    tail -6 "$runlog" | tee -a "$MASTER"
    # 2 = 跑完但 error 占比超阈值：属可重试的零星失败，走下面的清洗+重跑；1/其他才致命
    if [ $rc -ne 0 ] && [ $rc -ne 2 ]; then abort "run ${m}/${e} 退出码 $rc（见 $runlog）"; fi

    cd "$ROOT" || abort "无法进入仓库根目录"
    PYTHONIOENCODING=utf-8 python - "$RUNNER/$out" <<'PY' 2>&1 | tee -a "$MASTER"
import collections, json, pathlib, sys
run = pathlib.Path(sys.argv[1])
rows = [json.loads(l) for l in (run / "results.jsonl").read_text(encoding="utf-8").splitlines() if l.strip()]
st = collections.Counter(r.get("status") for r in rows)
trials = collections.defaultdict(set)
for r in rows:
    trials[r["uid"]].add(r.get("trial"))
missing = sorted(u for u, s in trials.items() if s != {1, 2})
print(f"校验：segments={len(rows)} status={dict(st)} uids={len(trials)} missing_trials={len(missing)}")
if missing:
    print("missing:", missing[:10])
if len(rows) != 400 or st.get("ok", 0) != 400 or missing:
    sys.exit(1)
PY
    [ $? -eq 0 ] && { run_ok=1; break; }

    # 非 ok 段（超时/中断/报错）从 results.jsonl 摘出留档，好让 --resume 重跑这些段
    [ $attempt -lt 3 ] || break
    cd "$ROOT" || abort "无法进入仓库根目录"
    PYTHONIOENCODING=utf-8 python - "$RUNNER/$out" <<'PY' 2>&1 | tee -a "$MASTER"
import json, pathlib, sys, time
run = pathlib.Path(sys.argv[1])
src = run / "results.jsonl"
rows = [json.loads(l) for l in src.read_text(encoding="utf-8").splitlines() if l.strip()]
bad = [r for r in rows if r.get("status") != "ok"]
keep = [r for r in rows if r.get("status") == "ok"]
if bad:
    bak = run / f"results-nonok-{time.strftime('%Y%m%dT%H%M%S')}.jsonl"
    bak.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in bad) + "\n", encoding="utf-8")
    src.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in keep) + ("\n" if keep else ""),
                   encoding="utf-8")
    print(f"摘出非 ok 段 {len(bad)} 条 → {bak.name}，保留 {len(keep)} 条后重跑")
PY
    sleep 30
  done
  [ $run_ok -eq 1 ] || abort "run ${m}/${e} 结果校验失败（3 次重跑仍有非 ok 段）"

  ok=0
  for i in 1 2 3 4 5; do
    log "judge ${m}/${e} 第 ${i} 轮"
    # 4 并发下 dsh 会以 0x80000003 崩溃（判定会话全挂），默认降到 2
    if PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1 SCORING_JUDGE_WORKERS=${SCORING_JUDGE_WORKERS:-2} \
        python -m scoring judge "$RUNNER/$out" --operators "$OPS" >> "$judgelog" 2>&1; then
      ok=1
      break
    fi
    sleep 60
  done
  [ $ok -eq 1 ] || abort "judge ${m}/${e} 连续 5 轮失败（见 $judgelog）"
  tail -4 "$judgelog" | tee -a "$MASTER"

  log "score ${m}/${e}"
  PYTHONIOENCODING=utf-8 python -m scoring score "$RUNNER/$out" --operators "$OPS" > "$scorelog" 2>&1 \
    || abort "score ${m}/${e} 失败（见 $scorelog）"
  tail -8 "$scorelog" | tee -a "$MASTER"

  echo "$(date '+%F %T') ${m} ${e}" > "$donefile"
  log "done ${m}/${e}"
  cd "$RUNNER" || abort "无法回到 runner 目录"
done

log "===== ALL DONE：8 配置全部执行并判定入库"
rm -f "$FAIL"
