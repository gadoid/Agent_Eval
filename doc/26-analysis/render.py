"""根据 Markdown 和同一批 M3 回执生成静态离线报告。额外依赖 Python-Markdown。"""
from html import escape as esc

import markdown

from analyze import HERE, m3, reports

DOC = HERE.parent
NAMES = {"copies": "M3 原始回执", "example": "模拟初判", "reviewed": "模拟复核后"}
LABEL = {"copy_only": "仅副本", "no_attempt": "未尝试", "timeout": "超时",
         "no_answer": "缺回答", "undecided": "未决"}
CSS = """
.reports{padding:18px;border:1px solid #b7dbd3;background:#f1f8f7;border-radius:12px;margin:20px 0}
.reports input{accent-color:#096b62;margin-left:10px}
.reports label{padding:6px;cursor:pointer;font-size:14px;white-space:nowrap}
.reports input:checked+label{font-weight:700;color:#04685e}
.sheet{display:none;margin-top:16px}
#copies:checked~.copies,#example:checked~.example,#reviewed:checked~.reviewed{display:block}
.scoregrid{display:grid;grid-template-columns:1fr 1fr;gap:12px}
.metric{border:1px solid #c9deda;background:white;padding:14px;border-radius:8px}
.metric b{font-size:14px;color:#21576b}
.metric strong{display:block;font-size:26px;letter-spacing:-.5px;color:#095d54}
.sheet small{display:block;color:#4d6372;font-size:13px}
.sheet details{border-top:1px solid #d5e5e2;margin:9px 0;padding-top:9px}
.sheet summary{font-size:15px;color:#173e52;font-weight:600}
.sheet .pairrow{background:#fff;border-radius:7px;padding:10px 15px;margin:8px 0;font-size:14px}
.sheet .pairrow b{color:#0a675c}.sheet .missing{color:#92501b}
.sheet .pairrow p{margin:4px 0}.sheet .reason{color:#845013}
@media(max-width:680px){.scoregrid{grid-template-columns:1fr}.reports{padding:10px}.reports label{padding:3px;font-size:13px}.reports input{margin-left:4px}}
@media print{.sheet{display:block}.reports label,.reports input{display:none}}
"""


def pp(value):
    if value is None:
        return "不可计算"
    return (f"{value:+.1f}" if value else "0.0") + " 个百分点"


def metric(title, contrast):
    bounds = contrast["bounds_pp"]
    note = "没有完整对" if not bounds else "缺失范围　" + " 至 ".join(f"{v:.1f}" for v in bounds)
    if bounds and contrast["valid"] == contrast["eligible"]:
        note = "全部合格对均有结果"
    return (f'<div class="metric"><b>{title}　{contrast["valid"]}/{contrast["eligible"]} 对</b>'
            f'<strong>{pp(contrast["delta_pp"])}</strong><small>{note}</small></div>')


def cell_view(g, cell):
    verdict = LABEL[cell["reason"]] if cell["reason"] else cell["effective"]
    attempts = "　".join(f'#{r["sequence"]} ' + ("副本通过" if r["status"] == "copy_verified" else "模拟超时")
                         + " · " + r["attempt_id"][:10] for r in cell["attempts"])
    body = f'<b>{g} 组　{verdict}</b>　改写 {cell["changes"]} 处'
    if "answer" in cell:
        ans = cell["answer"]
        body += f'<p>{esc(ans["text"])}</p><small>初判　'
        body += " · ".join(f'{k} {esc(v["result"])}' for k, v in ans["criteria"].items()) + "</small>"
    if "review" in cell:
        body += f'<p class="reason">模拟复核　{esc(cell["review"]["reason"])}</p>'
    return (f'<div class="pairrow">{body}<small>样本 {cell["sample_id"][:10]}　'
            f'{attempts}</small></div>')


def sheet(key, report):
    c = report["contrasts"]
    text = f'<div class="sheet {key}"><div class="scoregrid">'
    text += metric("B−A 主对比", c["B-A"]) + metric("C−B 次对比", c["C-B"]) + "</div>"
    text += f'<small>{NAMES[key]}　·　报告 {report["analysis_id"][:12]}　·　计划 {report["plan_id"][:12]}</small>'
    for i, block in enumerate(report["blocks"]):
        summaries = []
        for name, contrast in c.items():
            pair = contrast["pairs"][i]
            assert block["pair_id"] == pair["pair_id"]
            result = "、".join(g + LABEL[r] for g, r in pair["missing"].items())
            summaries.append(name + " " + (result or str(pair["diff"])))
        opened = " open" if block["trial"] == 3 else ""
        text += f'<details{opened}><summary>采样 {block["trial"]}　' + "　·　".join(summaries) + "</summary>"
        text += f'<small>{esc(block["uid"])}　·　配对块 {block["pair_id"][:12]}</small>'
        text += "".join(cell_view(g, block["cells"][g]) for g in "ABC") + "</details>"
    return text + "</div>"


def render():
    raw = m3.run_demo()
    snapshots = reports(raw)
    widget = '<div class="reports" role="group" aria-label="分析报告版本">'
    for key, name in NAMES.items():
        state = " checked" if key == "example" else ""
        widget += f'<input type="radio" name="view" id="{key}"{state}><label for="{key}">{name}</label>'
    widget += "".join(sheet(k, r) for k, r in snapshots.items()) + "</div>"
    source = next(DOC.glob("26-*.md"))
    style = next(DOC.glob("24-*.html")).read_text(encoding="utf-8").split("<style>")[1].split("</style>")[0]
    md = source.read_text(encoding="utf-8")
    title = md.splitlines()[0][2:]
    text = markdown.markdown(md, extensions=["tables", "fenced_code", "sane_lists"])
    text = text.replace("<table>", '<div class="table"><table>').replace("</table>", "</table></div>")
    text = text.replace(f'<a href="{source.stem}.html">离线报告</a>', "下面的报告")
    text = text.replace('<div class="table">', widget + '<div class="table">', 1)
    for num in ("23", "24", "25"):
        page = next(DOC.glob(num + "-*.html"))
        text = text.replace(page.stem + ".md", page.name)
    head, *parts = text.split("<h2>")
    nav, body = "", ""
    for n, part in enumerate(parts, 1):
        label, content = part.split("</h2>")
        label = f"<em>{n:02}</em>" + label.split(". ", 1)[1]
        nav += f'<a href="#s{n}">{label}</a>'
        body += f'<section id="s{n}"><h2>{label}</h2>{content}</section>'
    links = "".join(f'<a href="{next(DOC.glob(n+"-*.html")).name}">{label} ↗</a>'
                    for n, label in [("25", "M3 执行与证据"), ("24", "Case 场景设计"),
                                     ("23", "M2 实验计划"), ("21", "V2 总体架构")])
    page = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>{style}{CSS}</style></head>
<body><div class="layout" id="top"><aside><div class="stick"><div class="brand">Agent_Eval</div>
<div class="tag">V2 ANALYSIS　/　26</div><nav aria-label="章节">{nav}</nav>
<div class="notes">M4 详细设计　0.1{links}<a href="{source.name}">Markdown 文档 ↗</a>
<a href="README.md">项目文档目录 ↗</a></div></div></aside>
<main><header>{head}</header>{body}<footer>Agent_Eval V2　/　M4 详细设计稿 0.1<a href="#top">返回顶部 ↑</a>
</footer></main></div></body></html>"""
    source.with_suffix(".html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    render()
