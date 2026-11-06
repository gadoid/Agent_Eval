#!/usr/bin/env bash
# 登录恢复后一键续跑：同步凭据 → 单发自检 → 后台启动 s200 批次。
# 用法：bash runner/s200-resume.sh
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
RUNNER=$ROOT/runner
EVALSET=../evalset/dist/evalset-v20261031-4.jsonl
PY=python

fail() { echo "✗ $*"; exit 1; }

echo "== 1/3 同步桌面端凭据到评测 home"
PYTHONIOENCODING=utf-8 $PY - <<'PY' || fail "凭据同步失败"
import datetime, pathlib, shutil, sys, yaml
home = pathlib.Path.home()
src, dst = home / ".sparkseed/.credentials.yaml", home / ".sparkseed-eval/.credentials.yaml"
grant = "deepseek-account-platform/default"
s = yaml.safe_load(src.read_text(encoding="utf-8")) or {}
d = yaml.safe_load(dst.read_text(encoding="utf-8")) or {}
rec = (s.get("records") or {}).get(grant)
if not rec:
    sys.exit("桌面端没有 deepseek-account-platform/default：请先在客户端完成登录")
# 必须连 client-connection/browser-session 一起搬：CLI 靠它刷新 grant，只搬 grant 会在 401 后被清掉
d.setdefault("records", {}).update(s.get("records") or {})
d.setdefault("refs", {}).update(s.get("refs") or {})
ts = datetime.datetime.now().strftime("%Y%m%dT%H%M%S")
shutil.copy2(dst, dst.with_name(f".credentials.yaml.bak-{ts}"))
dst.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
print(f"已合并 {grant}（桌面端文件 mtime {datetime.datetime.fromtimestamp(src.stat().st_mtime):%F %T}）")
PY

echo "== 2/3 单发自检（1 段会话）"
cd "$RUNNER" || fail "无法进入 runner 目录"
rm -rf out/smoke-resume
ELECTRON_RUN_AS_NODE=1 node lib/cli.js run --evalset "$EVALSET" --profile profile.sparkseed.yaml \
  --out out/smoke-resume --only kr-0401 --trials 1 --model glm-5.3-flash \
  --reasoning-effort low --anchors off --concurrency 1 > /tmp/smoke-resume.log 2>&1
if grep -q "ok 0 /" /tmp/smoke-resume.log; then
  # 失败段的 error 字段里有真实原因（dsh 退出码/登录态），从 artifacts 里取，别只看汇总行
  PYTHONIOENCODING=utf-8 $PY - <<'PY'
import json, pathlib
for line in pathlib.Path("out/smoke-resume/results.jsonl").read_text(encoding="utf-8").splitlines():
    d = json.loads(line)
    if d.get("status") != "ok":
        print("   ", d["episode_id"], "→", (d.get("error") or "")[:300])
PY
  fail "自检未通过：通道仍不可用"
fi
echo "自检通过"

echo "== 3/3 后台启动 8 配置批次（配置1重判 → 配置3续跑 → 4-8）"
cd "$ROOT" || fail "无法进入仓库根目录"
rm -f logs/s200-FAILED
nohup bash runner/s200-driver.sh "$@" >> logs/s200-nohup.log 2>&1 &
echo "已启动 PID $!，日志 logs/s200-nohup.log（配置：${*:-全部 8 个}）"
