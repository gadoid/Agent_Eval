import json
import sys

from scoring.chain import load_operator_config
from scoring.ext.judges import DshTransport
from scoring.items import build_context, extract_items

cfg = load_operator_config("scoring/operators-judge.sparkseed.yaml")
records = [json.loads(l) for l in open("runner/out/s200-glm-5.3-flash-low/results.jsonl", encoding="utf-8")]
uid = sys.argv[1] if len(sys.argv) > 1 else "kr-0748#0"
rec = next(r for r in records if r.get("uid") == uid)
ctx = build_context(rec)
from scoring.ext.judges import dialog_text

jobs = []
for item in extract_items(ctx):
    chain = cfg.chains.get(item.kind) or []
    op = next((o for o in chain if o.source == "judge"), None)
    if op is not None:
        jobs.append((item, op))
print(f"uid={uid} items={len(jobs)}")
op = jobs[0][1]
batch = op._wrap([op.item_block(item, ctx) for item, op in jobs], dialog_text(ctx))
print(f"batch_prompt_len={len(batch)}")
transport = op.transport()
try:
    out = transport.ask(batch)
    print("OK:", out[:200].replace("\n", " "))
except Exception as e:
    print("FAIL:", type(e).__name__, str(e)[:300])
