"""M2 和 M8 的输入适配器。编译器在独立进程运行，不加载分析服务。"""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys

from scoring.items import qkey_of, standard_fp_of
from .manifest import Input, assemble, digest, require

ROOT = Path(__file__).resolve().parents[1]
CASE_FP = "09a27594f4209a4a1d981374e273f2373455276ae302c807cfed01fd95aba636"


def _compile(args, payload=None):
    result = subprocess.run(args, cwd=ROOT, input=json.dumps(payload).encode(),
                            env={**os.environ, "PYTHONIOENCODING":"utf-8"},
                            capture_output=True, timeout=30)
    require(result.returncode == 0, "实验模板重编译失败，请检查输入和环境依赖")
    return json.loads(result.stdout)


def scope_example():
    return _compile([sys.executable, "-B", str(ROOT/"doc/23-experiment/plan.py"), "--json"])


def followup_example(**params):
    return _compile(["node", str(ROOT/"experiments/followup.mjs")], params)


def _scope(preview, retries):
    require(not preview.get("issues") and all(b["status"] == "simulation" for b in preview["blocks"]),
            "blocked scope plan")
    require(digest("preview", preview) == digest("preview", scope_example()), "scope plan drift")
    task, = preview["tasks"]
    design = preview["experiment"]
    groups = {g: Input(spec["qkey"], task["standard_fp"], spec["intervention_fp"])
              for g, spec in task["groups"].items()}
    return assemble(preview, design=design["design"], uid=task["uid"], evalset=design["evalset"],
                    source_fp=preview["source_fp"], trials=design["runtime"]["trials"],
                    groups=groups, retries=retries)


def _base_case():
    path = ROOT/"evalset/dist/evalset-v20261031-4.jsonl"
    with path.open(encoding="utf-8-sig") as stream:
        rows = [row for line in stream if line.strip()
                if (row := json.loads(line)).get("uid") == "ec-0401#0"]
    require(len(rows) == 1, "expected one ec-0401#0")
    return rows[0]


def effective_cases(design, base):
    """仅替换第二轮用户输入，返回相互独立的用例副本。"""
    require(digest("case/v1", base) == CASE_FP, "source case drift")
    turns = base["turns"]
    factor = design["factor"]
    require(base["uid"] == design["uid"] and base["evalset_version"] == design["evalset"]
            and [t["content"] for t in turns] == [design["first_turn"],factor["control"]],
            "baseline mismatch")
    start = factor["control"] + "\n"
    require(factor["candidate"].startswith(start) and factor["candidate"][len(start):].strip(),
            "expected an appended follow-up")
    cases = {group: deepcopy(base) for group in ("control","candidate")}
    cases["candidate"]["turns"][1]["content"] = factor["candidate"]
    require(all(standard_fp_of(c) == design["fixed"]["standard"] for c in cases.values()),
            "standard drift")
    return cases


def _followup(preview, retries):
    d = preview["design"]
    trials = d["runtime"]["trials"]
    rebuilt = followup_example(candidate=d["factor"]["candidate"], trials=trials)
    require(digest("preview", preview) == digest("preview", rebuilt), "followup plan drift")
    cases = effective_cases(d, _base_case())
    groups = {g: Input(qkey_of(case), standard_fp_of(case),
                       digest("followup-input/v1", d["fixed"]["intervention"],case["turns"]))
              for g, case in cases.items()}
    return assemble(preview, design=d["design"], uid=d["uid"], evalset=d["evalset"],
                    source_fp=d["fixed"]["source"], trials=trials, groups=groups, retries=retries)


def normalize(preview, retries=None):
    require(isinstance(preview,dict) and preview.get("kind") == "ExperimentPreview"
            and preview.get("executable") is False, "需要不可执行的实验预览")
    if "experiment" in preview:
        return _scope(preview,retries)
    if "design" in preview:
        return _followup(preview,retries)
    raise ValueError("未知预览格式")
