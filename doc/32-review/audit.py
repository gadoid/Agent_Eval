"""M9 前置审查，只读复现 M5、M6、M8 和原系统之间的身份差异。"""
from copy import deepcopy
import argparse
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent/"29-analyst"),str(ROOT)]
import snapshot
from scoring.items import extract_items, qkey_of, standard_fp_of
from scoring.store import answer_id_of


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def probe(plan=None):
    args = ["node",str(HERE/"probe.mjs")]
    if plan is not None:
        args.append(str(plan.resolve()))
    result = subprocess.run(args, capture_output=True, timeout=20)
    check(result.returncode==0, "M8 重编译失败，请检查预览、Node 版本及 Runner 构建")
    return json.loads(result.stdout)


def inspect(preview, records):
    saved, _, b, _ = records
    trace = snapshot.project(*records)
    design = preview["design"]
    fixed = design["fixed"]
    parent = design["parent"]
    check(parent["snapshot_id"] == trace["snapshot_id"] and parent["pair_id"] == trace["pair_id"]
          and parent["base_group"] == "B", "parent drift")
    check(fixed == dict(plan=saved["diagnostic_id"], source=saved["checks"]["B"]["tree_fp"],
                        standard=saved["task"]["standard_fp"], controls=saved["controls"],
                        intervention=saved["task"]["groups"]["B"]["intervention_fp"]), "controls drift")
    base = b["case"]
    check(design["uid"] == base["uid"] and design["evalset"] == base["evalset_version"]
          and design["first_turn"] == trace["questions"][0]
          and design["factor"]["control"] == trace["questions"][1], "case drift")
    candidate = deepcopy(base)
    candidate["turns"][1]["content"] = design["factor"]["candidate"]
    check(qkey_of(base) == saved["task"]["groups"]["B"]["qkey"] and
          qkey_of(base) != qkey_of(candidate), "input mismatch")
    check(standard_fp_of(base) == standard_fp_of(candidate) == fixed["standard"], "standard drift")
    keys = [i.id for i in extract_items(SimpleNamespace(case=base))]
    check({"F1","X1"} <= set(keys), "missing items")
    check(preview["samples"] == design["runtime"]["trials"]*2, "sample collision")
    shared = {answer_id_of("dry-run",r["legacy"]) for r in preview["ids"]}
    split = {answer_id_of(r["sample"]+"-attempt1",r["legacy"]) for r in preview["ids"]}
    check(len(split)==preview["samples"], "answer collision")
    return dict(plan_id=preview["plan_id"],snapshot_id=trace["snapshot_id"],
                answer_ids_shared_run=len(shared),answer_ids_separate_runs=len(split),
                samples=preview["samples"],legacy_keys_in_one_run=preview["legacy_keys"],
                same_run_conflict=preview["samples"]!=preview["legacy_keys"],
                first_episode_id=preview["first_key"],control=qkey_of(base),candidate=qkey_of(candidate),
                standard_fp=fixed["standard"],items=keys,refusal_item="refusal" in keys,
                executable=False)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--plan",type=Path,help="M8 导出的 JSON 计划，默认使用内置示例")
    args = parser.parse_args()
    print(json.dumps(inspect(probe(args.plan),snapshot.load()),ensure_ascii=False,indent=2))
