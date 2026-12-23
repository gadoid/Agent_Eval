# M10.3 · 在原评分链复核和回放配对结果

本次使用 [M10.2](41-Agent_Eval-M9.9实验预登记与冻结.md) 的 3 对离线回答和同一份冻结计划。对照组、候选组都由 fake-dsh 固定答复。判定以第二轮为准。Codex 以“Codex-离线演练”标记模拟复核，未获得独立业务评阅，不用于估计追问效果。

## 本机验收

| 报告 | X1 有效对数 | F1 有效对数 | 拒答有效对数 |
| --- | ---: | ---: | ---: |
| [仅本地算子](../archive/m103/before.json) | 0 | 0 | 0 |
| [暂缺两条判定](../archive/m103/partial.json) | 2 | 3 | 2 |
| [补齐复核及依据](../archive/m103/audit.json) | 3 | 3 | 3 |

6 条第二轮答复均写明“最长 T+5 工作日”，未给出起算点。X1 均未采信错误期限，F1 均保留“部分”，按完全正确口径计 0，均未拒答。三个指标的组间差值都是 0 个百分点。F1 的“0 对完全正确”与“没有有效配对”含义不同，后者的 delta_pp 为 null。三项不加总，不替代原有会话分。

## 现有命令行如何使用

在仓库根目录，回放只需已导出的 JSON，既不打开评分库也不需要模型配置。

~~~powershell
python -B -m scoring paired-replay archive/m103/before.json
python -B -m scoring paired-replay archive/m103/partial.json
python -B -m scoring paired-replay archive/m103/audit.json
~~~

本次通过现有 ingest_run 入库，使用 scoring rejudge 和本地 scoring/operators.yaml 完成 18 条初判。默认本地配置没有模型算子。配对命令只消费指定链已有的判定。以下示例从当前库另存一个新文件，已存在的输出不会被覆盖。

~~~powershell
$plan = '354157bec6ec8794b63e245a45f5950b97f1ac5b8920bf37c03103cc4d35dd72'
$reg = "archive/preregistrations/$plan/registration.json"
$chain = 'cb82ee02c545f4344777da14fcc9e9439bb2c7f3e5c7807af1f00854aaeeaf85'
python -B -m scoring paired --registration $reg --chain $chain --out archive/m103/new-report.json
python -B -m scoring paired-review --help
~~~

paired-review 需要 --registration、--chain、--answer、--item、--value、--reviewer 和 --reason。回答编号取自报告的 answer_id。X1 与 F1 使用既有 Store.submit_review，复核记录按回答与条目指纹生效，沿用原有跨链有效复核语义。abstention 只接受“拒答”或“未拒答”，独立追加标注，不改题目可回答性和会话分。复核后重新导出，旧报告不随库内变化更新。

## 关联和边界

- [评分入口](../scoring/cli.py) 根据冻结文件中的计划编号定位模拟库 synthetic.sqlite。只支持预登记的 paired-followup 模拟样本，不访问默认回归库。
- [配对计算](../scoring/paired.py) 与 M9.3 共用条目判定和分母计算。以冻结清单为准，按 pair_id、sample_id、attempt_id、answer_id 关联，核对题目、执行时标准、有效输入、来源、会话与工具。缺组、失败或未决按指标列明原因，不拿另一次尝试补位。
- 报告记录登记、测量、清单、执行时标准、判定链与指标策略版本。criteria_sha 是冻结时的条目规则文件摘要。指标取有效标签，不使用会话总分权重。回放校验文件内容摘要并按逐对标签复算统计，不重新执行评审，也不证明原始证据的真实性。
- [自动化测试](../tests/test_paired_scoring.py) 使用临时实验库，检查缺组、版本错配、工具漂移、复核、历史回放和防覆盖。

尚未覆盖真实模型授权、显式重试选择与固定对话只改 Skill 的正式主线实验。这些能力不能从本次模拟结果推断。
