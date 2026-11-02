#!/usr/bin/env bash
# 8 配置两两对比：每个模型看 low→high，每个努力程度看模型之间。只读 archive/eval.db。
# 用法：bash runner/s200-compare.sh [输出文件，默认 logs/s200-compare.log]
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
OUT=${1:-$ROOT/logs/s200-compare.log}
OPS=$ROOT/scoring/operators-judge.sparkseed.yaml
VERSION=v20261031-4
MODELS="deepseek-v4-flash deepseek-v4-pro glm-5.3 glm-5.3-flash"

cd "$ROOT" || exit 1
SKILLS_BASE=$(PYTHONIOENCODING=utf-8 python - "$VERSION" <<'PY'
import sqlite3, sys
con = sqlite3.connect("file:archive/eval.db?mode=ro", uri=True)
row = con.execute(
    "select a.skills_base from answers a where a.evalset_version=? group by 1 order by count(*) desc limit 1",
    (sys.argv[1],),
).fetchone()
print(row[0] if row else "")
PY
)
[ -n "$SKILLS_BASE" ] || { echo "找不到评测集 $VERSION 的 skills_base"; exit 1; }

# 只比较已入库且两侧都有答案的配置；未采集的配置跳过而不是抛栈
AVAILABLE=$(PYTHONIOENCODING=utf-8 python - "$VERSION" <<'PY'
import sqlite3, sys
con = sqlite3.connect("file:archive/eval.db?mode=ro", uri=True)
rows = con.execute(
    "select distinct a.model, a.reasoning_effort from answers a "
    "where a.evalset_version=? and a.run_status='ok'",
    (sys.argv[1],),
).fetchall()
print(" ".join(f"{m}@{e}" for m, e in rows))
PY
)
has() { case " $AVAILABLE " in *" $1@$2 "*) return 0;; *) return 1;; esac; }

FIX="--fix evalset_version=$VERSION --fix skills_mode=isolated --fix agent=dsh-cli@0.2.0-rc.8 --fix skills_base=$SKILLS_BASE"

{
  echo "== 生成时间 $(date '+%F %T')，评测集 $VERSION，skills_base ${SKILLS_BASE:0:12}"
  echo "== 已入库配置：$AVAILABLE"
  for m in $MODELS; do
    echo
    echo "===== $m：low → high"
    if has "$m" low && has "$m" high; then
      PYTHONIOENCODING=utf-8 python -m scoring compare --axis effort --operators "$OPS" $FIX \
        --fix model="$m" --base low --target high 2>&1 | head -8
    else
      echo "（该模型两侧未齐备，跳过）"
    fi
  done
  for e in low high; do
    for b in $MODELS; do
      for t in $MODELS; do
        [ "$b" = "$t" ] && continue
        has "$b" "$e" && has "$t" "$e" || continue
        echo
        echo "===== effort=$e：$b → $t"
        PYTHONIOENCODING=utf-8 python -m scoring compare --axis model --operators "$OPS" $FIX \
          --fix effort="$e" --base "$b" --target "$t" 2>&1 | head -8
      done
    done
  done
} | tee "$OUT"
