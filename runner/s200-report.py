#!/usr/bin/env python
"""按 s200 全量批次生成 markdown 报告：总表、分维度、逐题矩阵、失败明细。

只读 archive/eval.db；未入库的配置标注「未完成」。用法：
    python runner/s200-report.py [--out doc/reports/xxx.md]
"""
import argparse
import collections
import json
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
CONFIGS = [
    ("deepseek-v4-flash", "low"), ("deepseek-v4-flash", "high"),
    ("deepseek-v4-pro", "low"), ("deepseek-v4-pro", "high"),
    ("glm-5.3", "low"), ("glm-5.3", "high"),
    ("glm-5.3-flash", "low"), ("glm-5.3-flash", "high"),
]
DIM_ORDER = ["知识召回", "多轮上下文召回", "错误知识纠正"]


def load(con, model, effort, version):
    row = con.execute(
        "select run_id from runs where run_dir like ? and evalset_version=? "
        "order by imported_at desc limit 1",
        (f"%s200-{model}-{effort}", version),
    ).fetchone()
    if not row:
        return None
    rid = row[0]
    rows = con.execute(
        """select c.status, c.score, c.detail_json, a.trial, a.model, a.reasoning_effort,
                  a.tokens_total, a.steps, a.duration_ms
             from conclusions c join answers a using(answer_id)
            where a.run_id=?""",
        (rid,),
    ).fetchall()
    return rid, rows


def summarize(rows):
    status = collections.Counter(r[0] for r in rows)
    decided = [r[1] for r in rows if r[0] in ("pass", "fail") and r[1] is not None]
    return {
        "n": len(rows),
        "pass": status["pass"],
        "fail": status["fail"],
        "undecided": status["undecided"],
        "avg": sum(decided) / len(decided) if decided else None,
        "tokens": sum(r[6] or 0 for r in rows),
        "steps": sum(r[7] or 0 for r in rows),
        "minutes": sum(r[8] or 0 for r in rows) / 60000,
    }


def dim_of(detail_json):
    try:
        return json.loads(detail_json or "{}").get("dim") or "?"
    except ValueError:
        return "?"


def case_of(detail_json):
    try:
        return json.loads(detail_json or "{}").get("uid") or "?"
    except ValueError:
        return "?"


SKILL_RE = re.compile(r"skill ([\w-]+)")


def path_veto_impact(con, rid):
    """失败中「事实全对、仅路径违反」的条数：衡量路径否决对通过率的影响。"""
    fails = con.execute(
        """select a.answer_id from conclusions c join answers a using(answer_id)
            where a.run_id=? and c.status='fail'""",
        (rid,),
    ).fetchall()
    only = with_path = 0
    for (aid,) in fails:
        kinds = collections.defaultdict(list)
        for kind, value in con.execute(
            "select kind, value from verdicts where answer_id=?", (aid,)
        ):
            kinds[kind].append(value)
        if "违反" not in kinds["path"]:
            continue
        with_path += 1
        if "错" in kinds["required"] or "采信" in kinds["forbidden"]:
            continue
        only += 1
    return len(fails), only, with_path


def fail_attribution(con, rid):
    """失败结论的多标签归因：路径违反 / 必要事实判错 / 禁止事实被采信 / 条目未决。"""
    fails = con.execute(
        """select a.answer_id from conclusions c join answers a using(answer_id)
            where a.run_id=? and c.status='fail'""",
        (rid,),
    ).fetchall()
    tag = collections.Counter()
    single = 0
    for (aid,) in fails:
        kinds = collections.defaultdict(list)
        undecided = False
        for kind, value, status in con.execute(
            "select kind, value, status from verdicts where answer_id=?", (aid,)
        ):
            kinds[kind].append(value)
            if status == "undecided" and kind in ("required", "forbidden"):
                undecided = True
        tags = set()
        if "违反" in kinds["path"]:
            tags.add("路径违反")
        if "错" in kinds["required"]:
            tags.add("必要事实判错")
        if "采信" in kinds["forbidden"]:
            tags.add("禁止事实被采信")
        if undecided or None in kinds["required"] or None in kinds["forbidden"]:
            tags.add("条目未决")
        tag.update(tags or {"其他"})
        if len(tags) == 1:
            single += 1
    return len(fails), tag, single


def path_confusions(con, rid, top=8):
    """路径约束违反的「期望技能 → 实际加载」混淆对，按次数降序。"""
    pairs = collections.Counter()
    for reason, record_json in con.execute(
        """select v.reason, a.record_json from verdicts v join answers a using(answer_id)
            where a.run_id=? and v.kind='path' and v.value!='满足'""",
        (rid,),
    ):
        m = SKILL_RE.search(reason or "")
        if not m:
            continue
        expected = m.group(1)
        try:
            loaded = json.loads(record_json or "{}").get("loaded_skills") or []
        except ValueError:
            loaded = []
        wrong = [s for s in loaded if s != expected]
        pairs[(expected, wrong[0] if wrong else "（未加载任何技能）")] += 1
    return pairs.most_common(top)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default="v20261031-4")
    ap.add_argument("--out")
    args = ap.parse_args()
    con = sqlite3.connect(f"file:{ROOT / 'archive/eval.db'}?mode=ro", uri=True)

    data = {}
    for model, effort in CONFIGS:
        got = load(con, model, effort, args.version)
        if got:
            data[(model, effort)] = got

    L = []
    L.append(f"# SparkSeed 全量评测 · 8 配置结果（{args.version}）\n")
    L.append(f"口径：natural、trials=2、isolated skills；已入库 {len(data)}/8 个配置。\n")

    L.append("## 1. 总表\n")
    L.append("| 配置 | 段数 | 通过 | 失败 | 未决 | 通过率 | 均分 | tokens | 步数 | 用时(min) |")
    L.append("|---|---|---|---|---|---|---|---|---|---|")
    for key in CONFIGS:
        label = f"{key[0]} / {key[1]}"
        if key not in data:
            L.append(f"| {label} | - | - | - | - | - | - | - | - | - |")
            continue
        s = summarize(data[key][1])
        rate = s["pass"] / (s["pass"] + s["fail"]) if s["pass"] + s["fail"] else 0
        avg = f"{s['avg']:.1f}" if s["avg"] is not None else "-"
        L.append(f"| {label} | {s['n']} | {s['pass']} | {s['fail']} | {s['undecided']} | "
                 f"{rate:.1%} | {avg} | {s['tokens']:,} | {s['steps']} | {s['minutes']:.1f} |")

    L.append("\n## 2. 分维度\n")
    L.append("| 维度 | " + " | ".join(f"{m}/{e}" for m, e in CONFIGS if (m, e) in data) + " |")
    L.append("|---|" + "---|" * len(data))
    for dim in DIM_ORDER:
        cells = []
        for key in CONFIGS:
            if key not in data:
                continue
            rows = [r for r in data[key][1] if dim_of(r[2]) == dim]
            s = summarize(rows)
            cells.append(f"{s['pass']}/{s['pass'] + s['fail']}"
                         + (f" ({s['pass'] / (s['pass'] + s['fail']):.0%})" if s["pass"] + s["fail"] else ""))
        L.append(f"| {dim} | " + " | ".join(cells) + " |")

    L.append("\n## 3. 逐题矩阵\n")
    L.append("P=两次采样均通过，F=至少一次失败，?=未决，-=无结论\n")
    cases = sorted({case_of(r[2]) for _, rows in data.values() for r in rows})
    header = " | ".join(f"{m.split('-')[-1]}/{e}" for m, e in CONFIGS if (m, e) in data)
    L.append(f"| 用例 | {header} |")
    L.append("|---|" + "---|" * len(data))
    for case in cases:
        cells = []
        for key in CONFIGS:
            if key not in data:
                continue
            rows = [r for r in data[key][1] if case_of(r[2]) == case]
            st = {r[0] for r in rows}
            cells.append("F" if "fail" in st else ("P" if st == {"pass"} else "?"))
        L.append(f"| {case} | " + " | ".join(cells) + " |")

    L.append("\n## 4. 失败明细\n")
    for key in CONFIGS:
        if key not in data:
            continue
        fails = [r for r in data[key][1] if r[0] == "fail"]
        if not fails:
            continue
        L.append(f"### {key[0]} / {key[1]}（{len(fails)} 条）\n")
        for status, score, detail, trial, *_ in fails:
            try:
                d = json.loads(detail or "{}")
            except ValueError:
                d = {}
            L.append(f"- {d.get('uid')} trial{trial} {d.get('dim')} 分数 {score}："
                     f"未决条目 {d.get('undecided_items')}，否决 {d.get('vetoes')}")
        L.append("")

    L.append("\n## 5. 路径召回诊断\n")
    L.append("路径约束违反按「期望技能 → 实际首先加载的技能」聚合，同一对在多题/多次采样上重复出现即说明技能目录描述重叠。\n")
    for key in CONFIGS:
        if key not in data:
            continue
        rid = data[key][0]
        pairs = path_confusions(con, rid)
        if not pairs:
            L.append(f"- {key[0]} / {key[1]}：无路径违反\n")
            continue
        L.append(f"\n### {key[0]} / {key[1]}\n")
        L.append("| 期望技能 | 实际加载 | 次数 |")
        L.append("|---|---|---|")
        for (expected, wrong), n in pairs:
            L.append(f"| {expected} | {wrong} | {n} |")

    L.append("\n## 6. 路径否决的影响\n")
    L.append("「仅路径失败」= 结论为 fail，但所有必要事实判定为「对」、无禁止事实被采信，唯一不满足项是技能路径。\n")
    L.append("| 配置 | 失败 | 仅路径失败 | 占失败 | 含路径的失败 | 路径不计否决后通过率 |")
    L.append("|---|---|---|---|---|---|")
    for key in CONFIGS:
        if key not in data:
            continue
        s = summarize(data[key][1])
        fails, only, with_path = path_veto_impact(con, data[key][0])
        decided = s["pass"] + s["fail"]
        adj = (s["pass"] + only) / decided if decided else 0
        L.append(f"| {key[0]} / {key[1]} | {fails} | {only} | "
                 f"{(only / fails if fails else 0):.0%} | {with_path} | {adj:.1%} |")

    L.append("\n## 7. 失败归因\n")
    L.append("多标签统计（一条失败可同时命中多项）；「单一原因」指只命中一项的失败数。\n")
    L.append("| 配置 | 失败 | 路径违反 | 必要事实判错 | 禁止事实被采信 | 条目未决 | 单一原因 |")
    L.append("|---|---|---|---|---|---|---|")
    for key in CONFIGS:
        if key not in data:
            continue
        fails, tag, single = fail_attribution(con, data[key][0])
        L.append(f"| {key[0]} / {key[1]} | {fails} | {tag['路径违反']} | {tag['必要事实判错']} | "
                 f"{tag['禁止事实被采信']} | {tag['条目未决']} | {single} |")

    text = "\n".join(L) + "\n"
    if args.out:
        out = pathlib.Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
        print(f"写入 {out}")
    else:
        sys.stdout.write(text)


if __name__ == "__main__":
    main()
