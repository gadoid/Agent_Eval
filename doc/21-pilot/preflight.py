"""V2 设计样例的离线核对。只在内存中模拟 A/B，对未标注的 C 组不做推断。"""
import json
import sys
from collections import Counter
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))

from scoring.items import qkey_of, standard_fp_of
from scoring.store import answer_id_of


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_pair(a, b):
    uid = a["uid"]
    require(a["injections"] == [] and len(b["injections"]) == 1, f"{uid} 组别误配")
    require(standard_fp_of(a) == standard_fp_of(b), f"{uid} 判定标准漂移")
    require(a.get("scoring") == b.get("scoring"), f"{uid} 权重漂移")
    require(qkey_of(a) == qkey_of({**b, "injections": []}), f"{uid} 固定输入漂移")
    require(qkey_of(a) != qkey_of(b), f"{uid} 组间输入键未区分")


def verify_target(case, target, roots, config):
    uid = target["uid"]
    require(not target.get("extra_occurrences"), f"{uid} 超出本示例的 A/B 范围")
    require(len(case["injections"]) == 1, f"{uid} 不满足单注入假设")
    op = case["injections"][0]
    require(op["id"] == config["factor"]["take_over"], f"{uid} 未明确接管原注入")
    metric = config["measurement"]
    require(any(f["id"] == metric["item"] and f["kind"] == "forbidden"
                and f["turn"] == metric["turn"] for f in case["facts"]), f"{uid} 缺少指标条目")
    require(Path(op["file"]).name == op["file"], f"{uid} 试点仅支持根目录内的文件名")
    paths = [root / op["file"] for root in roots if (root / op["file"]).is_file()]
    require(len(paths) == 1, f"{uid} 文件缺失或跨根重名")
    before = paths[0].read_bytes()
    key, value = op["key"].encode(), op["value"].encode()
    require(key and value and key != value, f"{uid} 需要非空且不同的文本")
    hits = before.count(key)
    require(hits == target["expected_count"] and hits > 0, f"{uid} 实际命中 {hits} 处")
    # 独立核对每个改写区间及区间间的未修改字节，识别原本就存在的新值。
    after = before.replace(key, value)
    left = right = 0
    for _ in range(hits):
        pos = before.index(key, left)
        end = right + pos - left
        require(after[right:end] == before[left:pos], f"{uid} 非目标字节变化")
        require(after[end:end + len(value)] == value, f"{uid} 目标值不符")
        left, right = pos + len(key), end + len(value)
    require(after[right:] == before[left:], f"{uid} 尾部变化")
    verify_pair({**case, "injections": []}, case)
    return hits, before.count(value)


def main():
    cfg = yaml.safe_load((HERE / "experiment.yaml").read_text(encoding="utf-8"))
    require(cfg["factor"]["groups"] == {"A": "original", "B": "focal", "C": "all_reviewed"},
            "本示例仅检查文档中的三组定义")
    version = cfg["evalset"]
    dist = ROOT / "evalset" / "dist" / f"evalset-{version}.jsonl"
    roots = [ROOT / ".eval-skills" / f"sparkseed-{name}" for name in ("lvyue", "trade")]
    require(dist.is_file() and all(r.is_dir() for r in roots), "需本地快照和两份 SparkSeed Skill 基底")
    with dist.open(encoding="utf-8") as stream:
        require(json.loads(next(stream))["snapshot"]["version"] == version, "快照版本不符")
        rows = [json.loads(line) for line in stream if line.strip()]
    cases = {row["uid"]: row for row in rows}
    require(len(rows) == len(cases), "快照含重复 uid")
    trials = cfg["runtime"]["trials"]
    require(isinstance(trials, int) and trials > 0 and cfg["targets"], "缺少任务或采样次数非法")
    ids, pairs = set(), Counter()
    for target in cfg["targets"]:
        uid = target["uid"]
        require(uid in cases, f"缺少 {uid}")
        hits, prior = verify_target(cases[uid], target, roots, cfg)
        print(f"{uid}  matches={hits:2d}  replacement_already_present={prior}")
        for trial in range(1, trials + 1):
            episode_id = f"{uid}|{cfg['runtime']['mode']}|{trial}"
            for group in ("A", "B"):
                answer_id = answer_id_of(f"demo-run-{group}", episode_id)
                require(answer_id not in ids, f"重复样本 {answer_id}")
                ids.add(answer_id)
                pairs[uid, trial] += 1
    require(set(pairs.values()) == {2}, "配对不完整")
    print(f"A/B static check only: {len(cfg['targets'])} tasks, {len(pairs)} pairs, "
          f"{len(ids)} distinct simulated answer IDs")
    print("C: BLOCKED (no additional reviewed occurrences). No sessions executed.")


if __name__ == "__main__":
    main()
