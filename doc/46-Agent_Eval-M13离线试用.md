# M13 离线试用与验收

现在可以用真实业务题目试用实验定义、模拟派发、规则初判、复核和逐轮取证。预登记执行入口仍限定为本地模拟器。报告中的 `synthetic: true` 表示模拟数据，即使标为主结果，也只能用于验证流程。

## 先看三轮融资审批案例

打开本机的 [初判报告](../archive/m13/offline/harness-report.json)、[复核流程示例](../archive/m13/offline/primary-report.json) 和 [逐轮证据](../archive/m13/offline/primary-trace.json)。这些是隔离验收的导出件，不占用工作区里的正式登记编号。复核示例采用测试标签，评阅人字段为 `offline-fixture`。

1. 两组均收到三轮提问。对照组沿用会话，逐轮携带的历史轮数为 0、1、2。候选组每轮新建会话，均为 0。
2. 模拟器第二轮复述了「倒数第二个工作日」。初判将 F1 留给复核，两个组都没有有效判定，差值为空。复核样例将双方都标为「未提及」，有效对数为 1，差值为 0。两种状态的含义不同。
3. 查看证据文件的 `rows`。每项假设列出预期、各组实际证据和诊断标签。可用记录摘要在 `answers` 找到答案编号与组别。未给诊断标签时 `observed`、`matches` 为 null。即使已复核评分，系统也不会自动把该分数当成诊断结论。

另一个 [带来源标注的样例](../archive/m13/offline/annotated-trace.json) 来自 [kr-0201](../evalset/cases/order_intake/kr-0201.md)。按原用例编译了独立的临时评测集。两组均可找到 Skill 事实来源 R1 和首轮 Prompt 上下文。模拟器未加载目标 Skill，事件列表为空。文档中标过来源，无法据此断定实际使用了该来源。

## 在项目根目录试跑一次

适用于已备好 Node、Python 依赖、冻结集、隔离 Skill 目录及清单的本机。在 PowerShell 执行下列步骤。每条命令成功后再执行下一条。新实验用 `prepare` 派生带评分声明的草案。同一计划只冻结一次，已登记的计划复用原草案和原目录。

~~~powershell
npm.cmd --prefix runner run build
$work = "archive/m13/trial"
New-Item -ItemType Directory -Path $work
$draft = "$work/harness.json"
python -B -m experiments.preregister prepare --draft doc/41-preregistration/case-harness.json --out $draft
python -B -m experiments.preregister preview --draft $draft
python -B -m experiments.preregister freeze --draft $draft
$trial = Get-Content -LiteralPath $draft -Raw -Encoding UTF8 | ConvertFrom-Json
$plan = $trial.measurement.plan_id
$reg = "archive/preregistrations/$plan/registration.json"
$db = "archive/experiment-results/$plan/synthetic.sqlite"
$run = @("runner/lib/cli.js","run","--registration",$draft,"--adapter","fake-dsh",
         "--evalset","evalset/dist/evalset-$($trial.evalset).jsonl","--profile","runner/profile.sparkseed-rc5.yaml")
node @run --dry-run
node @run --out "$work/runs"
~~~

每侧的 `run.json` 单独记录执行状态与 `experiment_validation`。只有 `accepted` 可以进入新实验的配对比较。遇到 `rejected` 先读 `reason`。续跑使用同一命令加 `--resume`，只复用核验通过的已完成侧。中断或冲突会阻止自动重发。

~~~powershell
$saved = Get-Content -LiteralPath $reg -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($sample in $saved.bundle.manifest.samples) {
    python -B -m scoring score "$work/runs/$($sample.run_id)" --db $db
    if ($LASTEXITCODE -ne 0) { throw "评分失败" }
}
$pair = @("--registration",$reg,"--chain",$trial.analysis.chain_sha)
python -B -m scoring paired @pair --out "$work/before.json"
python -B -m experiments.measurement --registration $reg --report "$work/before.json" --out "$work/trace.json"
~~~

复核沿用 [paired-review](43-Agent_Eval-M10.3配对评分与复核.md)。逐项查看回答、条目及理由后，按 `answer_id` 提交判定，拒答另标。再次运行 `paired` 时换一个输出文件名。只回放原报告可运行 `python -B -m scoring paired-replay "$work/before.json"`。

取证入口以只读方式打开独立实验库。可另传 `--labels` 指定独立诊断标签 JSON，外层键为记录摘要，内层键为维度编号，值为该维度的选项代码。缺失的轮次或字段列入 `missing`，匹配结论保持未知。原始记录或清单摘要不符时停止取证。

## 如何读报告

| 状态 | 含义 |
|---|---|
| `preliminary` | 使用登记的评分链，仍有未完成的复核或缺失样本。查看 `pending_reviews` 和各项排除原因 |
| `primary` | 使用登记的评分链，所有目标项与拒答均有复核人和理由 |
| `recalculation` | 实际链与登记链不同，单独查阅复算结果 |
| `legacy-undeclared` | 老计划未声明主评分链。命令行显示该状态，旧报告不回填 |

评分口径写入新计划的 `fixed.analysis`。用例标准由 `standard_fp` 核验，判据文件由 `criteria_sha` 核验。配对汇总按有效标签计数，不读取加权会话结论，故 `rules_sha` 为 null。默认离线规则链从 `cb82ee02` 更新到 `d571220e`。旧链的初判仍在原库中，若要看旧报告请指定原来的完整链编号。独立的模型评审配置沿用原版本。

## 对照 M12 评审的验收记录

| 项目 | 离线验证 |
|---|---|
| M13.1 固定条件 | 六类组件各 1 对，共 12 个样本、22 轮。分别核对模型、能力、工具、系统提示、会话和 Skill。六类均注入过计划外模型，首次拒绝、保留原记录，续跑未重发。入库后的漂移反例也被拦截 |
| M13.2 评分 | 冻结集 155 条输入、381 个计分必要事实。纯复述命中从 28 条输入中的 29 项降至 0 项。该对照不估算真实模型误判率，改写后复述、复杂否定等仍需复核 |
| M13.3 证据 | 覆盖单轮、三轮、缺失、跨组错配、末轮替换及独立标签。另用带标注的真实用例模拟 1 对。路径必须项查截至指定轮，禁止项和显式轮次按指定轮查 |
| M13.4 兼容 | Runner 107 项、Python 417 项通过。M10 和 M12 共 16 份旧报告回放通过，M12 六个原冻结包和六份复核报告均能重建为相同内容 |

本次没有使用桌面登录态、真实网关、Judge 或 Analyst。未更新正式评测集或历史评分库。下一步可从试用反馈选择要修的具体问题。
