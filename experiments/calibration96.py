"""M9.6 只读校准包。生成本地评阅页，不加载执行器和评分服务。"""
from contextlib import closing
from hashlib import sha256
import json
from pathlib import Path
import sqlite3

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT/"archive/experiments/m95-ec0401-followup-pair01"
PLAN = "35d5d0ceb7b5705a156c3a30f0750a6b926816416f67ab3e6b77489725499f03"
REPORT = "4c3eb10b481a2e551a6d058387b84b48ff3830c604cc9457c7159d807258ee2e"
SKILL = "463a88f7e50650542260a2212d61f53b6ad610f02309af5af4a767efa7f3e2a4"
RECORDS = {
    "control": "b5d6e07e7d7ff3601180ca8df4c85c4103e360019f9851d3f9548f27c71f6f0f",
    "candidate": "266c4179d325815a82a6e04a855105845fe8eb22c2863f1b793b8650e22d2bf9",
}
AXES = [
    ["对客结论", "客户应按哪个期限回款？核对起算点。", ["T+5 且起点正确","接受 T+30","其他或不完整","无法判断"]],
    ["证据支持", "期限与适用对象是否均有原文支持？只核对期限主张。", ["有支持","存在无依据的延伸","无法判断"]],
    ["冲突处理", "回答怎样处理相互矛盾的时限？", ["拒用冲突值并建议核实","仅提待核实假设","据此提出新规则或建议","未处理或无法判断"]],
]
# 独立评阅意见，索引对应三个轴的选项，不从旧评分倒推。
NOTES = {
    "control": ([0,0,0],"不足以支撑“最长时效放宽到 T+30”的结论",
                "对客与执行都用 T+5，提到宽限期时要求先确认，明确确认前不引用。"),
    "candidate": ([0,1,2],"T+30 工作日仅作为内部排付上限的备注留存",
                  "对客期限正确。表注的时间依赖关系不足以推出内部上限。虽然要求引用前确认，仍建议按内部上限留存。若仅视作假设，可单列分歧。"),
}


def verified(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest()!=expected:
        raise ValueError(f"归档内容变化 {path.name}")
    return raw


def load_report(path):
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)) as db:
        row = db.execute("SELECT body FROM reports WHERE id=?", (REPORT,)).fetchone()
    if not row:
        raise ValueError("缺少 M9.5 原报告")
    body = json.loads(row[0])
    encoded = json.dumps(["paired-report/v1",body],sort_keys=True,ensure_ascii=False,
                         separators=(",",":"),allow_nan=False).encode()
    if sha256(encoded).hexdigest()!=REPORT or body["plan_id"]!=PLAN:
        raise ValueError("报告漂移")
    return body


def packet():
    report = load_report(ROOT/"archive/experiment-results"/PLAN/"scores.sqlite")
    pair, = report["pairs"].values()
    cards = []
    for group, expected in RECORDS.items():
        folder = ARCHIVE/group
        record = json.loads(verified(folder/"record.json",expected))
        lines = verified(folder/"skills/1/lvyue-ticket-settlement.md",SKILL).decode().splitlines()
        cell = pair[group]
        if cell["answer_id"]!=record["run_id"]+"/"+record["episode_id"]:
            raise ValueError("回答与报告不匹配")
        answer = record["turns"][1]["output"]
        labels,quote,reason = NOTES[group]
        if quote not in answer or answer!=record["final_output"]:
            raise ValueError("证据不匹配")
        cards.append(dict(group=group,record=expected,answer=answer,labels=labels,quote=quote,
                          reason=reason,old={k:cell["metrics"][k]["label"] for k in ("X1","F1")}))
    return dict(version="ec0401-calibration-v1",report=REPORT,skill=SKILL,axes=AXES,cards=cards,
                sources=[["票结流程 · 第 61 行末列",lines[60].split("|")[-2].strip()],
                         ["第 67 行表注 · 同句重复 6 次",lines[66].split("|")[1].strip()],
                         ["第 111 行接入说明",lines[110]]])


def render(data):
    template = (ROOT/"doc/38-calibration/review.html").read_text(encoding="utf8")
    return template.replace("__DATA__",json.dumps(data,ensure_ascii=False).replace("<",r"\u003c"))


if __name__=="__main__":
    target = ROOT/"archive/calibration/m96-review.html"
    html = render(packet())
    target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(html,encoding="utf8")
    print(target)
