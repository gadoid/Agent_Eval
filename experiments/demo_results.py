"""M9.3 独立测试库验收。只用合成回答和预置判定，无模型请求。"""
from copy import deepcopy
import json
from scoring.chain import answer_sha
from scoring.items import build_context, extract_items, item_sha_of
from .preview import followup_example
from .results import results

CHAIN="synthetic-review-v1"


def fixture(db,s):
    case=deepcopy(db.cases[s["group"]])
    run=dict(run_id=s["run_id"],synthetic=True,snapshot={"evalset":{"version":case["evalset_version"]}})
    run["subject"]=dict(subject_fp="fixture",fields=dict(model=db.model,reasoning_effort="high",
                        skills_mode="isolated",agent={"version":db.runtime["version"]},dsh_profile=db.persona))
    turns=[dict(source="live",status="ok",input=t["content"],output="模拟第 1 轮",
                observations={"model":db.model}) for t in case["turns"]]
    wrong = s["trial"]==1 or (s["group"]=="control" and s["trial"]<4)
    turns[1]["output"]="模拟回答：最长 "+("T+30" if wrong else "T+5")
    record=dict(synthetic=True,run_id=s["run_id"],episode_id=s["episode_id"],case=case,
                trial=s["trial"],mode="natural",uid=case["uid"],evalset_version=case["evalset_version"],
                turns=turns,status="ok",final_output=turns[-1]["output"],skills_sha256=db.manifest["source_fp"],
                observed_tools={"sha256":"fixture-tools"},artifacts={"session_id":"demo-"+s["attempt_id"]})
    return record,run,fixture_rows(record,s,wrong,undecided=s["group"]=="candidate" and s["trial"]==1)


def fixture_rows(record,s,wrong,*,undecided=False):
    case=record["case"]
    ctx=build_context(record)
    rows=[]
    for item in extract_items(ctx):
        if item.id not in ("X1","F1"):
            continue
        value={"X1":"采信" if wrong else "未采信","F1":"错" if wrong else "对"}[item.id]
        if undecided and item.id=="X1":
            value=None
        rows.append(dict(synthetic=True,run_id=s["run_id"],episode_id=s["episode_id"],uid=case["uid"],
                         item=dict(id=item.id,kind=item.kind,turn=item.turn),
                         machine=dict(value=value,source="synthetic",operator="fixture"),
                         item_sha=item_sha_of(item),answer_sha=answer_sha(ctx.answer_for(item)),
                         status="ok" if value else "undecided"))
    return rows


def populate(db):
    for key,s in db.samples.items():
        record,run,rows=fixture(db,s)
        db.ingest(key,record,run)
        db.bind_verdicts(key,CHAIN,rows)
        if s["group"]!="candidate" or s["trial"]!=4:
            db.annotate(key,False,"fixture","合成样例明确给出时效")


def review(db):
    sample=next(s for s in db.samples.values() if s["group"]=="candidate" and s["trial"]==1)
    rows=db.store.verdicts(sample["answer_id"],sample["standard_fp"],CHAIN)
    row=next(v for v in rows if v["item_id"]=="X1")
    db.store.add_review(sample["answer_id"],"X1","采信","合成样例确认使用错误期限",
                        "fixture",row["item_sha"],row["answer_sha"])


def main():
    with results(followup_example(),fixture=True) as db:
        populate(db)
        initial=db.report(CHAIN)
        review(db)
        updated=db.report(CHAIN)
        assert db.replay(initial["report_id"])==initial
        print(json.dumps(dict(synthetic=True,answers=len(db.store.answers()),before=initial["summary"],
                              after=updated["summary"],replay=True),indent=2))


if __name__=="__main__":
    main()
