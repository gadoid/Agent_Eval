# M10 主线离线验收

验收基线为 feature/agent-eval-v2 的 0a17e7c 加本轮工作区改动。范围取自 [第 42 节第四部分](42-Agent_Eval-M1至M9.9主线架构评审.md)。本次使用已编译用例 ec-0401#0、v20261031-4 和 fake-dsh，未使用桌面登录态或模型服务。

## 验收结论

两种单因素干预均通过同一套主线完成规划、预览、执行、独立入库、模拟复核和配对报告回放。普通回归保留原入口。后续不再扩展按案例单独编写的执行或评分脚本。

| 本次新建计划 | 固定输入 | 唯一计划变量 | 观察证据 |
| --- | --- | --- | --- |
| [Prompt · 1 对](../archive/m10-acceptance/prompt.json) | 两侧使用同一份改过的 Skill，目录指纹均为 083d42227d77… | 候选组第二轮追加区分回款和垫付的要求 | 两侧首轮相同，第二轮保留原提示；均加载改写表注 |
| [Skill · 2 对](41-preregistration/skill.json) | 两轮用户输入逐字一致，原题、试次和判据保持不变 | 对照组原文，候选组把第 67 行 6 处表注从 T+5 改为 T+30 | 对照组目录 e24d00d1e248…，候选组 083d42227d77…；文件逐字节核验通过 |

预览、执行记录和模拟子进程回执的 12 轮输入一致。6 个会话编号各不相同。模拟器从各自隔离副本读取表注，Runner 记录 Skill 加载和注入观测。对照组无注入操作，观测值为空表示不适用。观测到错误表注不等于回答采信该表注。

自动回归共 457 项通过，包含 Runner 90 项与 Python 367 项。Starlette 测试客户端报告一条依赖弃用警告。

## 主线验收清单

| 验收项 | 验证方式与结果 |
| --- | --- |
| 普通回归兼容 | 现有 Runner 端到端和评分 CLI 回归通过。相同 uid 双组分别生成独立 run，不修改原题编号。 |
| 事前冻结 | 用旧提示方案接 Skill 变量、修改登记、篡改副本指纹或把替换次数改成 5 均被拒绝。两个实际计划都拒绝 --trials 覆盖。 |
| 恢复与中断 | 再次运行 --resume，6 条完成记录全部跳过，276 个已有产物的摘要一致。自动测试覆盖仅有启动标记、首轮成功后续接失败、记录截断，均不重发。 |
| 评分隔离 | 同一 ingest 和 rejudge 路径，显式选用本地 operators.yaml。每个计划独立使用 synthetic.sqlite。两库正式视图均为 0 条。 |
| 判定与回放 | 初判三项均无有效配对；通过 paired-review 补入演练判定后，Prompt 各 1 对、Skill 各 2 对。初判文件仍可独立复算。缺组和逐指标排除有回归测试。 |
| 原始数据保护 | 正式 eval.db、WAL、SHM、原始 Skill 文件、冻结评测集的验收前后 SHA-256 均一致。 |

每份模拟答复固定给出 T+5，未说明起算点。模拟复核结论为 X1 未采信、F1 部分、未拒答。结果只证明管线能正确处理这些输入，不能用于比较真实模型效果。复核由 Codex 以离线验收身份录入。

## 本机证据与复现

[Prompt 初判](../archive/m10-acceptance/prompt-before.json) · [Prompt 复核后](../archive/m10-acceptance/prompt-after.json) · [Skill 初判](../archive/m10-acceptance/skill-before.json) · [Skill 复核后](../archive/m10-acceptance/skill-after.json)

归档位于本机忽略目录。以下回放不派发会话。

~~~powershell
python -B -m scoring paired-replay archive/m10-acceptance/skill-before.json
python -B -m scoring paired-replay archive/m10-acceptance/skill-after.json
python -B -m scoring paired-replay archive/m10-acceptance/prompt-before.json
python -B -m scoring paired-replay archive/m10-acceptance/prompt-after.json
~~~

首次搭建新环境时需要准备冻结评测集、Skill 根、盘点文件及运行依赖，按 [预登记说明](41-Agent_Eval-M9.9实验预登记与冻结.md) 登记对应草案。已登记的计划不要重新冻结。两种输入使用同一命令，只更换草案和输出目录。以下示例只做预览。

~~~powershell
npm.cmd --prefix runner run build
node runner/lib/cli.js run --registration doc/41-preregistration/skill.json --adapter fake-dsh --evalset evalset/dist/evalset-v20261031-4.jsonl --profile runner/profile.sparkseed-rc5.yaml --dry-run
~~~

## 验收期间修复与保留边界

原实现将整个计划的 source_fp 当作所有组共用的 Skill 指纹，阻止了固定对话改 Skill。现在冻结计划分别提供两侧有效 Skill 指纹，Runner 预检、物化、评分均按组核对。新增登记测试曾读到本机已执行的同一计划，现改用临时历史目录，保留生产防重复登记检查。

验收限定为这道题的两类离线干预。尚未覆盖真实网关、模型质量、付费重试、第二个业务场景或所有诊断证据的自动判定。真实运行需要单独的授权和接线验证，不应复用本次 synthetic 登记。
