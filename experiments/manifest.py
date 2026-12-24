"""将已复验的分组按计划顺序展开，每次尝试拥有独立运行编号。"""
from hashlib import sha256
import json
from typing import NamedTuple

from scoring.store import answer_id_of, experiment_attempt_id_of

CASE_MODEL = "paired-case-model@1.0.0"
CASE_TOOL = "paired-case-tool@1.0.0"
CASE_PLUGIN = "paired-case-plugin@1.0.0"
CASE_HARNESS = "paired-case-harness@1.0.0"
RUNTIME_DESIGNS = (CASE_MODEL, CASE_TOOL, CASE_PLUGIN, CASE_HARNESS)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(tag, *values):
    encoded = json.dumps([tag, *values], sort_keys=True, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode()
    return sha256(encoded).hexdigest()


class Input(NamedTuple):
    qkey: str
    standard_fp: str
    intervention_fp: str


def identify(plan_id, sample_id, episode_id, attempt):
    """同一尝试可重建。仅显式递增 attempt 才表示新的尝试。"""
    attempt_id = experiment_attempt_id_of(plan_id, sample_id, attempt)
    run_id = "exp-" + attempt_id[:32]
    return dict(attempt=attempt, attempt_id=attempt_id, run_id=run_id,
                episode_id=episode_id, answer_id=answer_id_of(run_id, episode_id))


def assemble(preview, *, design, uid, evalset, source_fp, trials, groups, retries=None):
    """一个冻结的单题计划。retries 按 sample_id 显式指定尝试号。"""
    require(preview["kind"] == "ExperimentPreview" and preview["executable"] is False,
            "expected non-executable preview")
    require(type(trials) is int and trials > 0 and len(preview["blocks"]) == trials, "trial count")
    require(len(groups) >= 2 and len({x.standard_fp for x in groups.values()}) == 1,
            "standard mismatch")
    questions = {x.qkey for x in groups.values()}
    if design in RUNTIME_DESIGNS:
        require(set(groups)=={"control","candidate"} and len(questions)==1
                and len({x.intervention_fp for x in groups.values()})==2, "invalid runtime pair")
    else:
        require(len(questions) == len(groups), "duplicate input")
    plan_id = preview["plan_id"]
    retries = {} if retries is None else retries
    pairs, samples, runs, rows = set(), set(), set(), []
    for trial, block in enumerate(preview["blocks"], 1):
        pair = block["pair_id"]
        require(block.get("uid", uid) == uid and block["trial"] == trial
                and pair not in pairs, "pair mismatch")
        pairs.add(pair)
        require(sorted(s["group"] for s in block["samples"]) == sorted(groups), "group mismatch")
        for sample in block["samples"]:
            key, group = sample["sample_id"], sample["group"]
            require(key not in samples, "duplicate sample")
            samples.add(key)
            # 与 runner/src/episode-runner.ts 的 episodeId 保持一致。只支持 natural。
            ids = identify(plan_id, key, f"{uid}|natural|{trial}", retries.get(key, 1))
            require(ids["run_id"] not in runs, "duplicate run")
            runs.add(ids["run_id"])
            rows.append(dict(sequence=len(rows)+1, pair_id=pair, trial=trial, group=group,
                             sample_id=key, **groups[group]._asdict(), **ids))
    require(set(retries) <= samples, "unknown retry sample")
    result = dict(kind="ExperimentManifest", schema_version=1, executable=False,
                  state="preview", plan_id=plan_id, design=design, uid=uid, evalset=evalset,
                  source_fp=source_fp, mode="natural", samples=rows)
    result["manifest_id"] = digest("experiment-manifest/v1", result)
    return result
