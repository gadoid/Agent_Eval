import os
import pathlib
import subprocess

root = pathlib.Path("C:/Users/jiaoshouxiang/.sparkseed-eval/judge-sessions")
root.mkdir(parents=True, exist_ok=True)
ov = root / "probe-overlay.yml"
ov.write_text(
    "- id: session-persistence-jsonl\n"
    "  name: '@deepseek-ai/dsh-session-persistence-jsonl'\n"
    "  config:\n"
    '    root: "' + str(root).replace("\\", "/") + '"\n',
    encoding="utf-8",
)
env = {**os.environ, "DSH_HOME": "C:/Users/jiaoshouxiang/.sparkseed-eval", "ELECTRON_RUN_AS_NODE": "1"}
p = subprocess.run(
    [
        "D:/sparkseed/sparkseed.exe",
        "--expose-internals",
        "D:/sparkseed/resources/app.asar/dsh/node_modules/@deepseek-ai/dsh-desktop-host/lib/cli.js",
        "--profile", "judgee",
        "--patch", str(ov),
        "只回复 OK",
    ],
    capture_output=True, encoding="utf-8", errors="replace", timeout=180,
    env=env, cwd=str(root),
)
print("rc", p.returncode)
print("out", (p.stdout or "")[:200])
print("err", (p.stderr or "")[-300:])
