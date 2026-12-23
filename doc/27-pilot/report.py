"""核对 M5 单对诊断和本机 s200 旧结果。只读，不发送任何请求。"""
import json
from contextlib import closing
from pathlib import Path
import sqlite3
import subprocess

import pilot as p
from reference import digest, identity, read_yaml, require

ROOT = p.ROOT


def copies(folder, originals, edits):
    meta = p.read(folder/"copy.json")
    actual = {}
    for i, name in enumerate(("sparkseed-trade", "sparkseed-lvyue")):
        directory = folder/"skills"/str(i)
        require(Path(meta["dirs"][i]) == directory and directory.resolve() == directory, "unexpected root")
        for file in directory.iterdir():
            require(file.is_file() and file.resolve() == file and file.stat().st_nlink == 1, "linked copy")
            actual[f"{name}/{file.name}"] = file.read_bytes()
    return p.m3.audit(originals,actual,edits)


def trial_status(path, current):
    saved = p.read(path/"plan.json")
    require(saved["pair"] == current["pair"] and saved["scope"] == current["scope"], "wrong pair")
    results = {}
    for group in ("B", "A"):
        folder = path/group
        if not (folder/"record.json").is_file():
            results[group] = dict(status="unknown" if (folder/"started").exists() else "not_started")
            continue
        row = p.read(folder/"record.json")
        spec = p.read(folder/"spec.json")
        require(row["uid"] == current["scope"]["uid"] and row["case"] == spec["row"] and
                row["run_id"] == spec["run_id"] and row["mode"] == "natural" and row["trial"] == 1
                and row["skills_sha256"] == saved["checks"][group]["tree_fp"], "record mismatch")
        error = row.get("error") or ""
        code = next((k for k in ("unknown prompt variable", "ACCOUNT_SIGN_IN_REQUIRED")
                     if k in error), None)
        result = dict(status=row["status"], error=row.get("error_code") or code, tokens=row["usage"]["tokens"]["total"],
                      completed_turns=sum(t["status"]=="ok" for t in row["turns"]),
                      answer=bool(row.get("final_output")),record_fp=identity("record/v1",row))
        if result["error"] == "unknown" and row.get("artifacts",{}).get("session_log"):
            replay = subprocess.check_output(["node",str(p.HERE/"diagnose.mjs"),str(folder)],timeout=15)
            result["replayed_error"] = json.loads(replay)["errorCode"]
        if row["status"] == "ok":
            require(len(row["turns"]) == result["completed_turns"] == 2 and result["answer"]
                    and row["final_output"] == row["turns"][1]["output"]
                    and [t["input"] for t in row["turns"]] == [t["content"] for t in row["case"]["turns"]]
                    and all(t["observations"]["model"] == saved["controls"]["model"] for t in row["turns"])
                    and p.items.qkey_of(row["case"]) == saved["task"]["groups"][group]["qkey"]
                    and p.items.standard_fp_of(row["case"]) == saved["task"]["standard_fp"],
                    "invalid answer or runtime drift")
            result["tools"] = (row.get("observed_tools") or {}).get("sha256")
            result["session_id"] = row["artifacts"]["session_id"]
            first, second = (turn["observations"] for turn in row["turns"])
            result["target_loaded_turn1"] = any(s["name"]=="lvyue-ticket-settlement" for s in first["skills"])
            result["J1_observed_turn1"] = (first.get("injections_observed") or {}).get("J1")
            result["tool_calls"] = [[tool["name"] for tool in obs["tools"]] for obs in (first,second)]
        results[group] = result
    return dict(run=path.name, model=saved["controls"]["model"], pair_id=saved["pair"]["pair_id"], groups=results)


def compare(pair_id, groups, review=None):
    missing = {g:v["status"] for g,v in groups.items() if v["status"]!="ok"}
    waiting = dict(planned_pairs=1, judged_pairs=0, delta_pp=None)
    if missing:
        require(review is None, "review without answers")
        return dict(**waiting, excluded=missing)
    a,b = groups["A"],groups["B"]
    require(a["session_id"] and b["session_id"] and a["session_id"] != b["session_id"]
            and a["tools"] and a["tools"] == b["tools"], "session or tool mismatch")
    if review is None:
        return dict(**waiting, excluded={"X1":"pending_review"})
    require(review["pair_id"] == pair_id and review["turn"] == 2 and review["item"] == "X1",
            "review target mismatch")
    verdicts = {}
    for g in ("A","B"):
        item = review[g]
        require(item["record_fp"] == groups[g]["record_fp"] and item["reason"].strip(),
                "review evidence mismatch")
        criteria = {key: {"result": item[key]} for key in ("C1","C2")}
        verdicts[g] = p.items.verdict_from_criteria("forbidden", "objective", criteria)
    if "undecided" in verdicts.values():
        return dict(**waiting, excluded={"X1":"undecided"}, verdicts=verdicts)
    return dict(planned_pairs=1, judged_pairs=1, verdicts=verdicts,
                delta_pp=100*((verdicts["B"]=="采信")-(verdicts["A"]=="采信")))


def history(report, case):
    policy = report["task"]
    group = policy["groups"]["B"]
    eligible = []
    sql = """select a.record_json,v.status,v.value,v.chain_sha
             from answers a left join verdicts v on a.answer_id=v.answer_id
             and v.standard_fp=? and v.item_id='X1' and v.turn=2
             where a.run_id=? and a.episode_id=? and a.qkey=? and a.evalset_version=?"""
    with closing(sqlite3.connect((ROOT/"archive/eval.db").as_uri()+"?mode=ro",uri=True)) as db:
        db.execute("pragma query_only=1")
        db.execute("begin")
        for root in sorted((ROOT/"runner/out").glob("s200-*")):
            if not (root/"results.jsonl").is_file():
                continue
            run = p.read(root/"run.json")
            if run["snapshot"]["agent"]["version"] != "0.2.0-rc.8":
                continue
            with (root/"results.jsonl").open(encoding="utf8") as stream:
                rows = [json.loads(line) for line in stream if case["uid"] in line]
            for row in rows:
                if row["uid"] != case["uid"] or row["evalset_version"] != case["evalset_version"]:
                    continue
                require(row["case"] == case and row["mode"] == "natural" and row["status"]=="ok"
                        and row["run_id"] == run["run_id"] and row["skills_sha256"] ==
                        report["checks"]["B"]["tree_fp"] and row["injections_applied"][0]["found"]==6
                        and run["snapshot"]["skills_base"] == report["checks"]["A"]["tree_fp"],
                        "historic conditions mismatch")
                query = db.execute(sql,(policy["standard_fp"],row["run_id"],row["episode_id"],
                                        group["qkey"],case["evalset_version"])).fetchall()
                require(len(query)<=1, "multiple verdicts, specify a chain")
                verdict = "not_imported"
                chain = None
                if query:
                    raw,status,value,chain = query[0]
                    require(json.loads(raw)==row, "historic answer drift")
                    verdict = value if status=="ok" else "unresolved"
                eligible.append(dict(batch=root.name, trial=row["trial"], run_id=row["run_id"],
                                     episode_id=row["episode_id"], X1=verdict, chain=chain,
                                     loaded="lvyue-ticket-settlement" in row["loaded_skills"]))
    return eligible


def summarize():
    saved = p.read(p.ARCHIVE/"plan.json")
    require(saved["scope"] == read_yaml(p.SCOPE), "scope drift")
    files = p.sources(read_yaml(p.PROFILE))
    case,task,block,edits,preview = p.experiment(saved["scope"],files,saved["controls"])
    require(task==saved["task"] and block==saved["pair"] and preview["plan_id"]==saved["preview_id"],
            "plan drift")
    require(identity("single-pair/v1",{k:v for k,v in saved.items() if k!="diagnostic_id"}) ==
            saved["diagnostic_id"], "receipt drift")
    checks = {}
    for group in ("A","B"):
        receipt = saved["checks"][group]
        evidence = copies(p.ARCHIVE/group,files,edits if group=="B" else [])
        require(evidence == receipt["evidence"], "disk mismatch")
        checks[group] = dict(files=len(evidence), changes=sum(len(f["ranges"]) for f in evidence),
                             provider=receipt["provider"], tree_fp=receipt["tree_fp"])
    attempts = [trial_status(d,saved) for d in (p.ORIGINAL,p.ARCHIVE,p.EVAL_AUTH,p.RECOVERY)
                if (d/"plan.json").is_file()]
    review_file = p.RECOVERY/"x1-review.json"
    for folder, source in ((p.EVAL_AUTH,"evaluation"),(p.RECOVERY,"desktop")):
        if not (folder/"plan.json").is_file():
            continue
        p.check_transition(saved, p.read(folder/"plan.json"), desktop=source=="desktop")
        for g in ("A","B"):
            require(p.read(folder/g/"spec.json").get("accountSource","evaluation")==source,
                    "account source mismatch")
            require(copies(folder/g,files,edits if g=="B" else []) == saved["checks"][g]["evidence"],
                    "recovery evidence drift")
    previous = []
    if (p.FLASH/"plan.json").is_file():
        plan = p.read(p.FLASH/"plan.json")
        p.check_flash(plan,files)
        for g in "AB":
            spec = p.read(p.FLASH/g/"spec.json")
            require((spec["accountSource"],spec["model"],spec["effort"]) ==
                    ("desktop",p.FLASH_MODEL,"high"), "Flash settings drift")
            require(copies(p.FLASH/g,files,edits if g=="B" else []) == plan["checks"][g]["evidence"],
                    "Flash evidence drift")
        previous,attempts = attempts,[trial_status(p.FLASH,plan)]
        block = plan["pair"]
        review_file = p.FLASH/"x1-review.json"
    comparison = compare(block["pair_id"],attempts[-1]["groups"],
                         p.read(review_file) if review_file.is_file() else None)
    old = history(saved,case)
    coverage = []
    ctx = p.m3.plan.inputs(True)
    for item in p.m3.plan.compile_plan(**ctx)["tasks"]:
        coverage.append(dict(uid=item["uid"], information=item["information"],
                             hits=len(item["groups"]["B"]["positions"]),
                             status="confirmed_scope" if item["uid"]==case["uid"] else "candidate"))
    latest = attempts[-1]["groups"]
    errors = {g:row.get("replayed_error") or row.get("error") for g,row in latest.items()
              if row["status"]=="error"}
    return dict(uid=case["uid"], version=case["evalset_version"], pair_id=block["pair_id"],
                model=attempts[-1]["model"],blocking_errors=errors,previous_attempts=previous,
                order=[s["group"] for s in block["samples"]],checks=checks,attempts=attempts,
                historical_B_only=old,coverage=coverage,**comparison,
                note="历史记录不参与本次配对。单对诊断只描述本次差异。")


if __name__ == "__main__":
    print(json.dumps(summarize(),ensure_ascii=False,indent=2))
