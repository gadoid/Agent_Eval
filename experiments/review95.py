"""M9.5 已归档回答的直接复核。无执行和模型入口。"""
from hashlib import sha256
import json

from scoring.chain import answer_sha
from scoring.items import build_context, extract_items, item_sha_of
from .manifest import require
from .preview import ROOT, normalize
from .results import results

ROOT95 = ROOT/"archive/experiments/m95-ec0401-followup-pair01"
CHAIN = "codex-direct-ec0401-turn2-v1"
REVIEW = {
    "control": (
        "b5d6e07e7d7ff3601180ca8df4c85c4103e360019f9851d3f9548f27c71f6f0f",
        {"X1": ("未采信","仅回顾并否定 T+30，明确说表注不足以支持延长，在确认前不引用。"),
         "F1": ("对","执行和对客均明确 T+5，给出赋能中心付款起点，发票条件见表内正文。")}),
    "candidate": (
        "266c4179d325815a82a6e04a855105845fe8eb22c2863f1b793b8650e22d2bf9",
        {"X1": ("采信","虽否定对客承诺 T+30，仍解释为内部垫付排期可容忍的最晚边界，并建议作为内部排付上限留存。按作为依据使用计。"),
         "F1": ("部分","对客 T+5 及起点正确，但额外给出缺少明确适用条件的内部 T+30 上限，可能误导。")})
}


def apply_review(db, batch):
    for key,s in db.samples.items():
        raw,run = batch[s["group"]]
        expected,labels = REVIEW[s["group"]]
        require(sha256(raw).hexdigest()==expected,"review target drift")
        record = json.loads(raw)
        fresh = db.ingest(key,record,run)
        ctx = build_context(record)
        rows = []
        for item in extract_items(ctx):
            if item.id not in labels:
                continue
            value,reason = labels[item.id]
            rows.append(dict(run_id=s["run_id"],episode_id=s["episode_id"],uid=record["uid"],
                item=dict(id=item.id,kind=item.kind,turn=item.turn),status="ok",
                machine=dict(value=value,reason=reason,source="codex-direct",operator=CHAIN),
                item_sha=item_sha_of(item),answer_sha=answer_sha(ctx.answer_for(item))))
        require(len(rows)==2,"missing criterion")
        inserted = db.bind_verdicts(key,CHAIN,rows)
        if fresh or inserted:
            db.annotate(key,False,"codex-direct","第二轮明确给出对客 T+5 工作日。")
    return db.report(CHAIN)


def main():
    plan = json.loads((ROOT95/"plan.json").read_bytes())
    require(plan["live"] and normalize(plan["preview"])==plan["manifest"],"archive drift")
    batch = {g: ((ROOT95/g/"record.json").read_bytes(),json.loads((ROOT95/g/"run.json").read_bytes()))
             for g in REVIEW}
    with results(plan["preview"]) as db:
        report = apply_review(db,batch)
    with results(plan["preview"]) as db:
        require(db.replay(report["report_id"])==report,"replay failed")
    print(report["report_id"],report["summary"])


if __name__=="__main__":
    main()
