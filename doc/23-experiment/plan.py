"""M2 配对计划参考实现。仅计算预览和合成样例，无执行或写入接口。"""
import argparse
import json
import sys
from copy import deepcopy
from pathlib import Path

from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE.parent / "22-source"), str(ROOT)]
import reference as m1
from reference import digest, identity, read_yaml, require
from scoring.items import qkey_of, standard_fp_of

SCHEMA = HERE / "experiment.schema.yaml"
VALIDATOR = Draft202012Validator(read_yaml(SCHEMA))
PINS = set("model provider effort persona plugins routing tools source method judge chain rules".split())
NEEDED = {"skill.copy", "skill.replace", "skill.verify_diff", "session.isolate"}


def inputs(pilot=False):
    if pilot:
        config = read_yaml(HERE.parent / "21-pilot" / "experiment.yaml")
        data, files = m1.pilot()
        dist = ROOT / "evalset" / "dist" / f"evalset-{config['evalset']}.jsonl"
        with dist.open(encoding="utf-8") as stream:
            next(stream)
            rows = [json.loads(row) for row in stream if row.strip()]
        cases = m1.index(rows, lambda x: x["uid"])
        controls, capabilities = {}, []
    else:
        fixture = read_yaml(HERE / "fixture.yaml")
        config, row = fixture["experiment"], fixture["case"]
        cases = {row["uid"]: row}
        data, files = m1.examples()
        extra = fixture["additional_source"]
        data["components"].append(extra["component"])
        data["bindings"].append(extra["binding"])
        files[extra["component"]["origin"]] = extra["content"].encode("utf-8")
        controls, capabilities = fixture["controls"], fixture["capabilities"]
    return dict(config=config, cases=cases, data=data, files=files,
                lock=m1.compile_source(data, files), controls=controls, capabilities=capabilities)


def group_spec(common, injections, occurrences, value):
    effective = {**common, "injections": injections}
    ids = sorted(o["id"] for o in occurrences)
    require(standard_fp_of(effective) == standard_fp_of(common), "standard drift")
    return dict(qkey=qkey_of(effective), positions=ids,
                intervention_fp=identity("intervention/v1", ids, injections, value))


def task_spec(config, target, row, lock, data, files):
    uid = target["uid"]
    require(row["uid"] == uid and row["evalset_version"] == config["evalset"], "task mismatch")
    require(row["history"] == "live" and len(row["turns"]) >= 2
            and all(t["role"] == "user" for t in row["turns"]), "unsupported dialogue")
    metric = config["measurement"]
    items = [f for f in row["facts"] if f["id"] == metric["item"]]
    require(len(items) == 1 and items[0]["turn"] == metric["turn"]
            and items[0]["kind"] == "forbidden", "invalid measurement item")
    require(len(row["injections"]) == 1, "only one injection supported")
    op = row["injections"][0]
    require(op["id"] == config["factor"]["take_over"], "unclaimed injection")
    require(op["key"] and op["value"] and op["key"] != op["value"], "empty intervention")
    bid = target.get("binding", "j1." + row["case_id"])
    bindings = m1.index(lock["bindings"])
    require(bid in bindings, "missing binding")
    focal = bindings[bid]
    locator = focal["locator"]
    components = m1.index(lock["components"])
    origin = components[focal["component"]]["origin"]
    require(components[focal["component"]]["definition"] == "skill@1.0.0"
            and focal["information"] == target["information"] and Path(origin).name == op["file"]
            and locator["match"] == op["key"] and locator["expected_count"] == target["expected_count"],
            "target mismatch")
    common = {**row, "injections": []}
    positions = m1.lookup(lock, binding=bid)
    groups = {"A": group_spec(common, [], [], None),
              "B": group_spec(common, [op], positions, op["value"])}
    require(groups["A"]["qkey"] != groups["B"]["qkey"], "same input key")
    blocked = []
    if focal["review"] != "confirmed":
        blocked.append("binding." + focal["review"])
    else:
        m1.select(lock, data, files, [bid])
    excluded = {}
    if "C" in config["factor"]["groups"]:
        extra = [b for b in lock["bindings"] if b["id"] != bid and b["review"] == "confirmed"
                 and b["information"] == focal["information"]
                 and components[b["component"]]["definition"] == "skill@1.0.0"]
        if not extra:
            excluded["C"] = "no_additional_reviewed_binding"
        elif blocked:
            excluded["C"] = "focal_not_confirmed"
        elif any(b["locator"]["match"] != op["key"] for b in extra):
            excluded["C"] = "additional_rewrite_undefined"
        else:
            all_pos = m1.select(lock, data, files, [bid] + [b["id"] for b in extra])
            ops = [op]
            for b in extra:
                name = Path(components[b["component"]]["origin"]).name
                require(name not in {i["file"] for i in ops}, "ambiguous legacy file operation")
                ops.append({**op, "id": b["id"], "file": name})
            groups["C"] = group_spec(common, ops, all_pos, op["value"])
            require(set(groups["B"]["positions"]) < set(groups["C"]["positions"]), "no increment")
    return dict(uid=uid, information=target["information"], binding=bid, groups=groups,
                blocked=blocked, excluded=excluded, task_fp=identity("task/v1", uid, row["turns"],
                row["history"], row.get("topic")), standard_fp=standard_fp_of(row),
                scoring_fp=identity("weight-preview/v1", row["scoring"]),
                case_fp=identity("case/v1", row))


def compile_plan(config, cases, data, files, lock, controls, capabilities):
    VALIDATOR.validate(config)
    require(m1.compile_source(data, files) == lock, "source drift")
    run = config["runtime"]
    require(PINS <= set(run["pin"]), "incomplete control declaration")
    require(NEEDED <= set(run["required"]), "missing required capability declaration")
    require(not set(run["optional"]).intersection(run["required"]), "capability conflict")
    require("source" not in controls, "source must come from M1")
    pins = {**controls, "source": lock["source_fp"]}
    missing = sorted(p for p in run["pin"] if not pins.get(p))
    required = sorted(set(run["required"]) - set(capabilities))
    optional = sorted(set(run["optional"]) - set(capabilities))
    issues = ["unresolved." + key for key in missing] + ["missing." + cap for cap in required]
    targets = m1.index(config["targets"], lambda t: t["uid"])
    tasks = []
    for uid in sorted(targets):
        require(uid in cases, f"missing task {uid}")
        tasks.append(task_spec(config, targets[uid], cases[uid], lock, data, files))
    fixed = {k: run[k] for k in ("adapter", "mode", "skills_mode")}
    control_fp = identity("control/v1", pins, fixed) if not missing else None
    design = deepcopy(config)
    design["targets"] = [targets[t["uid"]] for t in tasks]
    implementation = identity("compiler/v1", digest(Path(__file__).read_bytes()), digest(SCHEMA.read_bytes()))
    plan_id = identity("preview/v1", design, tasks, pins, sorted(set(capabilities)), implementation)
    blocks = []
    seed = run["order_seed"]
    for task in tasks:
        for trial in range(1, run["trials"] + 1):
            pair_id = identity("pair/v1", plan_id, task["task_fp"], control_fp, trial)
            order = sorted(task["groups"], key=lambda g: identity("order/v1", seed, task["uid"], trial, g))
            samples = [dict(group=g, sample_id=identity("sample/v1", pair_id, g)) for g in order]
            blocks.append(dict(uid=task["uid"], trial=trial, pair_id=pair_id, samples=samples,
                               status="blocked" if issues or task["blocked"] else "simulation"))
    count = sum(len(b["samples"]) for b in blocks)
    return dict(kind="ExperimentPreview", executable=False, plan_id=plan_id, control_fp=control_fp,
                source_fp=lock["source_fp"], compiler_fp=implementation, experiment=deepcopy(design),
                issues=issues, unavailable_optional=optional, tasks=tasks, blocks=blocks,
                requested=len(blocks) * len(config["factor"]["groups"]), preview_count=count,
                simulated=sum(len(b["samples"]) for b in blocks if b["status"] == "simulation"))


def verify_frozen(preview, current):
    require(preview == compile_plan(**current), "frozen plan mismatch")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pilot", action="store_true", help="核对本地 10 题候选映射")
    parser.add_argument("--json", action="store_true", help="输出完整只读预览")
    args = parser.parse_args()
    result = compile_plan(**inputs(args.pilot))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("Preview only. No execution.", result["plan_id"][:12])
        print("requested", result["requested"], "preview", result["preview_count"],
              "simulation", result["simulated"], "executable", result["executable"])
        print("blocked by", result["issues"], "optional unavailable", result["unavailable_optional"])
        for t in result["tasks"]:
            print(t["uid"], {g: len(v["positions"]) for g, v in t["groups"].items()},
                  t["blocked"], t["excluded"])
