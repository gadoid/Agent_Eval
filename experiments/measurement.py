"""Read-only links between a frozen experiment, diagnostic dimensions and evidence."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
from contextlib import closing

from .dimensions import bind, check, compose, fingerprint, read_json, text


def compile_measurement(spec, manifest, catalog, *, factors, constants, evidence_keys):
    """Use the adapter's supported factor and source bindings. Never modify the manifest."""
    check(isinstance(spec,dict) and set(spec)=={"kind","revision","timing","plan_id","profile",
          "profile_fp","variable","constant","hypotheses"} and spec["kind"]=="ExperimentMeasurement"
          and type(spec["revision"]) is int and spec["revision"]>0
          and spec["timing"] in ("retrospective","planned"),"invalid measurement")
    check(manifest["kind"]=="ExperimentManifest" and manifest["executable"] is False
          and spec["plan_id"]==manifest["plan_id"] and
          fingerprint(["experiment-manifest/v1",{k:v for k,v in manifest.items() if k!="manifest_id"}])
          ==manifest["manifest_id"],"manifest mismatch")
    check(spec["variable"] in factors and spec["constant"] in constants and
          spec["constant"]["source_fp"]==manifest["source_fp"],"intervention mismatch")
    rubric = compose(catalog,spec["profile"])
    check(rubric["revision"]==spec["profile_fp"],"profile drift")
    axes = {d["key"]:d for d in rubric["dimensions"]}
    seen = set()
    check(isinstance(spec["hypotheses"],list),"invalid hypotheses")
    for h in spec["hypotheses"]:
        check(isinstance(h,dict) and set(h)=={"dimension","expect","behavior","evidence"}
              and text(h["behavior"]) and text(h["dimension"]) and h["dimension"] in axes
              and h["dimension"] not in seen,"invalid dimension link")
        seen.add(h["dimension"])
        check(h["expect"] in [c["code"] for c in axes[h["dimension"]]["choices"]],"unknown outcome")
        refs = h["evidence"]
        check(isinstance(refs,list) and refs and all(text(x) and x in evidence_keys for x in refs)
              and len(refs)==len(set(refs)),"invalid evidence links")
    check(seen==set(axes),"incomplete profile")
    targets = {s["answer_id"]:s["group"] for s in manifest["samples"]}
    check(targets and len(targets)==len(manifest["samples"]), "duplicate answer target")
    result = dict(kind="MeasurementPlan",executable=False,manifest_id=manifest["manifest_id"],targets=targets,
                  spec=deepcopy(spec),rubric=rubric)
    result["measurement_id"] = fingerprint(result)
    return result


def trace(plan, packet, evidence):
    """Return separate descriptive observations. Missing references are never failures."""
    check(fingerprint({k:v for k,v in plan.items() if k!="measurement_id"})==plan["measurement_id"]
          and fingerprint({k:v for k,v in packet.items() if k!="packet_id"})==packet["packet_id"]
          and plan["rubric"]==packet["rubric"],"plan or packet drift")
    cards = packet["cards"]
    check(len(cards)==len(evidence)==len(plan["targets"])
          and {c["record"] for c in cards}==set(evidence)
          and {evidence[c["record"]].get("answer_id"):c["group"] for c in cards}==plan["targets"],
          "answer mismatch")
    links = {h["dimension"]:h for h in plan["spec"]["hypotheses"]}
    answer_keys = {k for h in links.values() for k in h["evidence"] if k.endswith(".answer")}
    for card in cards:
        refs = evidence[card["record"]]
        if "evidence_sha" in card:
            check(card["evidence_sha"]==fingerprint(refs) and card["answer_key"] in answer_keys
                  and card["answer"]==(refs.get(card["answer_key"]) or "证据缺失"),"answer evidence drift")
        else:
            # 兼容单回答校准卡。多轮卡不能退回到任一单轮回答。
            check(len(answer_keys)==1 and refs.get(next(iter(answer_keys)))==card["answer"],
                  "answer evidence drift")
    rows = []
    for i,d in enumerate(plan["rubric"]["dimensions"]):
        link = links[d["key"]]
        cells = {}
        for c in cards:
            record = c["record"]
            refs = evidence[record]
            missing = [k for k in link["evidence"] if refs.get(k) is None]
            check(not missing or "evidence_sha" in c,"missing evidence")
            index = c["labels"][i]
            choice = None if missing or index is None else d["choices"][index]
            cells[record] = dict(observed=choice,
                matches=None if choice is None else choice["code"]==link["expect"],
                evidence={k:deepcopy(refs.get(k)) for k in link["evidence"]})
            if missing:
                cells[record]["missing"] = missing
        rows.append(dict(dimension=d["key"],title=d["title"],behavior=link["behavior"],
                         expected=next(x for x in d["choices"] if x["code"]==link["expect"]),
                         cells=cells))
    return rows


def _turn_evidence(record, key):
    turn, field = key.split(".")
    index = int(turn[4:])
    turns = record.get("turns") or []
    if not 1<=index<=len(turns):
        return None
    row = turns[index-1]
    check(row.get("index")==index,"turn index drift")
    if row.get("status")!="ok" or row.get("source")!="live":
        return None
    if field=="answer":
        answer = row.get("output")
        return answer if isinstance(answer,str) and answer.strip() else None
    value = (row.get("observations") or {}).get(field)
    if field=="tools" and value is not None:
        return [t["name"] for t in value]  # 不导出工具参数
    return value


def trace_report(saved, report, db, labels=None):
    """用冻结配对报告定位原始记录。诊断标签仅按记录摘要绑定，永不写回判定库。"""
    from scoring import paired, views
    bundle = paired.registration(saved)
    paired.replay(report)
    manifest, plan = bundle["manifest"],bundle["measurement"]
    design = bundle["preview"]["design"]
    check(manifest["design"] in paired.CASE_PREFIX and report["registration_id"]==bundle["registration_id"]
          and report["plan_id"]==manifest["plan_id"] and report["manifest_id"]==manifest["manifest_id"]
          and report["measurement_id"]==plan["measurement_id"],"wrong report")
    keys = sorted({k for h in plan["spec"]["hypotheses"] for k in h["evidence"]})
    target = design["factor"].get("turn",len(design["fixed"]["turns"]))
    answer_key = f"turn{target}.answer"
    cards, evidence, answers = [],{},{}
    with closing(sqlite3.connect(Path(db).resolve().as_uri()+"?mode=ro",uri=True)) as conn:
        conn.execute("BEGIN")
        for s in manifest["samples"]:
            aid,group = s["answer_id"],s["group"]
            cell = report["pairs"][s["pair_id"]][group]
            check(all(cell[k]==s[k] for k in ("answer_id","sample_id","attempt_id","trial","standard_fp")),
                  "answer mismatch")
            record,meta = {},{}
            rid = cell.get("record_sha")
            if rid:
                row = conn.execute("SELECT a.record_json,r.snapshot_json FROM answers a JOIN runs r USING(run_id) "
                                   "WHERE a.answer_id=? AND a.run_id=?",(aid,s["run_id"])).fetchone()
                check(row is not None,"missing frozen record")
                record,meta = map(json.loads,row)
                check(paired.digest("record/v1",record)==rid and record["experiment_attempt_id"]==s["attempt_id"]
                      and record["run_id"]==s["run_id"] and record["episode_id"]==s["episode_id"]
                      and meta["experiment"]["group"]==group and meta["experiment"]["registration_id"]==bundle["registration_id"],
                      "record evidence drift")
                if "manifest_sha" in cell:
                    check(paired.digest("run/v1",meta)==cell["manifest_sha"],"run evidence drift")
                else:
                    meta = {}  # 旧报告没有运行清单摘要，不能用配置补齐证据
            else:
                check(all(m.get("excluded")=="missing_answer" for m in cell["metrics"].values()),"missing record digest")
            key = rid or "missing-"+aid
            refs = {k:_turn_evidence(record,k) for k in keys}
            refs["answer_id"] = aid
            evidence[key] = refs
            cards.append(dict(group=group,record=key,answer_key=answer_key,
                              answer=refs[answer_key] or "证据缺失",evidence_sha=fingerprint(refs)))
            answers[key] = dict(answer_id=aid,record_sha=rid,group=group,pair_id=s["pair_id"],
                                sources=views.source_observations(record,meta))
    packet = bind(plan["rubric"],dict(cards=cards),labels or {})
    result = dict(kind="MeasurementTrace",executable=False,synthetic=bundle["synthetic"],report_id=report["report_id"],
                  measurement_id=plan["measurement_id"],variable=plan["spec"]["variable"],
                  answers=answers,rows=trace(plan,packet,evidence))
    return dict(result,trace_id=fingerprint(result))


if __name__=="__main__":
    import argparse
    parser = argparse.ArgumentParser(description="从冻结报告逐轮核对诊断证据，只读实验库")
    for arg in ("registration","report","out","labels"):
        parser.add_argument("--"+arg,type=Path,required=arg!="labels")
    args = parser.parse_args()
    saved = read_json(args.registration)
    pid = saved["bundle"]["manifest"]["plan_id"]
    path = Path(__file__).resolve().parents[1]/"archive"/"experiment-results"/pid/"synthetic.sqlite"
    result = trace_report(saved,read_json(args.report),path,read_json(args.labels) if args.labels else {})
    with args.out.open("x",encoding="utf8") as f:
        json.dump(result,f,ensure_ascii=False,indent=2)
    print(result["trace_id"])
