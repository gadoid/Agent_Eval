"""M9.8 只读回溯 M9.5，不触发执行、评分、Analyst。"""
import argparse
import json
from html import escape
from pathlib import Path

from . import calibration96 as source, calibration97 as review
from .dimensions import check, fingerprint, read_json
from .measurement import compile_measurement, trace

DOC = source.ROOT/"doc/40-measurement"
SPEC = DOC/"ec0401.json"
ARCHIVE_SHA = "935064ba8346288496795aa7e7fde6f299af860a47afb2ca4904e9dfbad01a2c"
KEYS = {"turn2.answer","skill.body","skill.note","turn2.skills"}


def compile_archive(spec):
    archive = json.loads(source.verified(source.ARCHIVE/"plan.json",ARCHIVE_SHA))
    preview,manifest = archive["preview"],archive["manifest"]
    design = preview["design"]
    factor = design["factor"]
    check(spec["timing"]=="retrospective" and preview["plan_id"]==manifest["plan_id"]==source.PLAN
          and factor["id"]=="user.turn2.append" and factor["candidate"].startswith(factor["control"]+"\n")
          and archive["checks"]["tree_fp"]==design["fixed"]["source"]==manifest["source_fp"],"unexpected experiment")
    changed, = [e for e in archive["checks"]["evidence"] if e["ranges"]]
    check(changed["after_fp"]==source.SKILL and len(changed["ranges"])==6 and changed["outside_equal"],
          "unexpected skill intervention")
    plan = compile_measurement(spec,manifest,read_json(review.CATALOG),
        factors=[dict(component="prompt",information="instruction",factor=factor["id"])],
        constants=[dict(component="skill",information="fact",binding="j1.ec-0401",
                        source_fp=manifest["source_fp"])],evidence_keys=KEYS)
    return plan,manifest,design


def build(spec):
    plan,manifest,design = compile_archive(spec)
    packet = review.packet(spec["profile"])
    report = source.load_report(source.ROOT/"archive/experiment-results"/source.PLAN/"scores.sqlite")
    check(report["manifest_id"]==manifest["manifest_id"] and not report["synthetic"],"wrong report")
    cards = {c["group"]:c for c in packet["cards"]}
    evidence,answers = {},{}
    for s in manifest["samples"]:
        g = s["group"]
        c = cards[g]
        cell = report["pairs"][s["pair_id"]][g]
        record = json.loads(source.verified(source.ARCHIVE/g/"record.json",c["record"]))
        first,second = record["turns"]
        check(all(s[k]==cell[k] for k in ("answer_id","attempt_id","sample_id"))
              and record["skills_sha256"]==manifest["source_fp"]
              and first["input"]==design["first_turn"] and first["observations"]["injections_observed"]["J1"]
              and second["input"]==design["factor"][g] and second["output"]==c["answer"],
              "wrong group or intervention")
        evidence[c["record"]] = {"answer_id":s["answer_id"],"turn2.answer":second["output"],"skill.body":packet["sources"][::2],
            "skill.note":packet["sources"][1],"turn2.skills":[x["name"] for x in
            second["observations"].get("skills",[]) if x["ok"]]}
        answers[g] = dict(record=c["record"],answer_id=s["answer_id"],pair_id=s["pair_id"],
                          metrics=cell["metrics"],quote=c["quote"],reason=c["reason"])
    rows = trace(plan,packet,evidence)
    result = dict(kind="MeasurementTrace",executable=False,measurement=plan,question=design["question"],
              appended=design["factor"]["candidate"][len(design["factor"]["control"])+1:],
              primary=design["measurement"],report_id=packet["report"],packet_id=packet["packet_id"],
              answers=answers,rows=rows)
    result["trace_id"] = fingerprint(result)
    return result


def render(data):
    lines = []
    for row in data["rows"]:
        cells = []
        for group in ("control","candidate"):
            target = data["answers"][group]
            cell = row["cells"][target["record"]]
            title = cell["observed"]["label"] if cell["observed"] else "暂无参考判定"
            details = []
            for key,value in cell["evidence"].items():
                if key=="turn2.answer":
                    body = value
                elif key=="turn2.skills":
                    body = "、".join(value) or "未新增加载"
                elif key=="skill.note":
                    body = "　".join(value)
                else:
                    body = "\n".join("　".join(x) for x in value)
                label = {"turn2.answer":"第二轮回答","turn2.skills":"第二轮新增 Skill",
                         "skill.note":"冲突表注","skill.body":"流程正文"}[key]
                details.append(f"<details><summary>{label}</summary><pre>{escape(body)}</pre></details>")
            cells.append(f'<div><small>{ "对照组" if group=="control" else "候选组" }</small>'
                         f'<h3>{escape(title)}</h3>{"".join(details)}</div>')
        lines.append(f'<article><h2>{escape(row["title"])}</h2><p>{escape(row["behavior"])}</p>'
                     f'<p>期望行为　{escape(row["expected"]["label"])}</p><section>{"".join(cells)}</section></article>')
    template = (DOC/"trace.html").read_text(encoding="utf8")
    values = dict(question=data["question"],appended=data["appended"],trace=data["trace_id"],
                  profile=data["measurement"]["spec"]["profile"])
    for g,a in data["answers"].items():
        values[g] = "　".join(k+" "+a["metrics"][k]["label"] for k in ("X1","F1"))
    return template.format(rows="".join(lines),**{k:escape(v) for k,v in values.items()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec",type=Path,default=SPEC)
    parser.add_argument("--verify",type=Path)
    args = parser.parse_args()
    spec = read_json(args.spec)
    data = build(spec)
    if args.verify:
        check(fingerprint(read_json(args.verify))==fingerprint(data),"trace mismatch")
        print("verified",data["trace_id"])
        return
    root = review.OUTPUT
    root.mkdir(parents=True,exist_ok=True)
    page = render(data)
    name = "m98-"+data["trace_id"][:16]
    (root/(name+".json")).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
    target = root/(name+".html")
    target.write_text(page,encoding="utf8")
    print(target)


if __name__=="__main__":
    main()
