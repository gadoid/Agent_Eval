import os
import pathlib
import subprocess
import sys

root = pathlib.Path("C:/Users/jiaoshouxiang/.sparkseed-eval/judge-sessions")
ov = root / "probe-overlay.yml"
env = {**os.environ, "DSH_HOME": "C:/Users/jiaoshouxiang/.sparkseed-eval", "ELECTRON_RUN_AS_NODE": "1"}
n = int(sys.argv[1])
prompt = "请只回复 OK。以下为待判定内容：" + "这是一段用于测试提示词长度的中文内容。" * (n // 20)
try:
    p = subprocess.run(
        [
            "D:/sparkseed/sparkseed.exe",
            "--expose-internals",
            "D:/sparkseed/resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js",
            "--profile", "judgee",
            "--patch", str(ov),
            prompt,
        ],
        capture_output=True, encoding="utf-8", errors="replace", timeout=180,
        env=env, cwd=str(root),
    )
    print(f"len={len(prompt)} rc={p.returncode} out={(p.stdout or '').strip()[:40]!r}")
except Exception as e:
    print(f"len={len(prompt)} EXC {type(e).__name__}: {str(e)[:120]}")
