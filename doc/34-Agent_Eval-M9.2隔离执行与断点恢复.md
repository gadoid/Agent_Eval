# M9.2 隔离执行与断点恢复

[查看本机模拟轨迹](34-Agent_Eval-M9.2隔离执行与断点恢复.html) · [M9.1 身份契约](33-Agent_Eval-M9.1实验清单与身份管理.md) · [演练入口](../experiments/rehearse.py) · [持久化日志](../experiments/journal.py)

**先登记，再执行，结果单独提交。** 计划中的每个样本拥有独立的尝试序列。模拟执行只写本地输入指纹、会话标记和合成输出，既不读取登录态，也不会写入评分库。M9.1 输出的清单仍不可直接执行。

## 1. 本机验证结果

采用 M8 默认的 4 对预览，按计划顺序完成以下步骤。

| 操作 | 本次新增尝试 | 累计成功样本 | 待首次执行 | 最新失败 |
| --- | ---: | ---: | ---: | ---: |
| 完成第一侧后暂停 | 1 | 1 | 7 | 0 |
| 恢复并模拟第二侧失败 | 1 | 1 | 6 | 1 |
| 明确指定该失败尝试重试 | 1 | 2 | 6 | 0 |
| 恢复剩余样本 | 6 | 8 | 0 | 0 |
| 对同一完整计划再运行 | 0 | 8 | 0 | 0 |

最终 8 个样本、9 次尝试。表中的失败数只统计每个样本最后一次尝试。第 2 个样本的首次失败仍可从 attempts 查询。complete 只表示模拟生命周期完成，不能推断回答正确或校准有效。

另用独立子进程验证进程意外退出。M2 的 9 个样本中，第 1 个已成功，第 2 个已写会话标记但尚未提交结果。进程退出后保留 1 个成功、1 个结果未知、7 个未开始。恢复只处理后 7 个。指定第 2 个样本的原尝试编号后才会重新执行。

## 2. 如何继续或重试

在项目根目录运行。默认 M8 示例在本机已完成，重复运行不会重置。也可用 --plan 指向 M8 页面导出的原始 ExperimentPreview。使用另一份计划可独立演练。

```powershell
python -B -m experiments.rehearse --example followup --status
python -B -m experiments.rehearse --example followup
```

以下是首次使用一份新计划时的演练顺序。--fail-at 取清单中从 1 开始的绝对序号，--limit 只限制本次新增尝试数。

```powershell
python -B -m experiments.rehearse --example scope --limit 1
$report = python -B -m experiments.rehearse --example scope --fail-at 2 | ConvertFrom-Json
python -B -m experiments.rehearse --example scope --retry $report.retryable[0]
python -B -m experiments.rehearse --example scope
```

M9.1 的 --retry 用于预览尝试号。M9.2 的 --retry 只接受最新失败或中断的完整 attempt_id，成功、过期、跨计划的编号均拒绝。重试只处理指定的一条，原计划中的其他样本需另行恢复。对结果未知的真实任务，未来应先核对远端状态和费用，再决定是否重新发送。

## 3. 恢复规则与存储

| 最新状态 | 普通恢复 | 指定重试 |
| --- | --- | --- |
| 没有尝试 | 按原序执行 | 不允许 |
| ok | 跳过，核对历史证据 | 不允许 |
| failed | 保留失败，继续未开始样本 | 创建下一次尝试 |
| interrupted | 保留现场，继续未开始样本 | 创建下一次尝试 |

数据位于 archive/rehearsals/计划编号/。同一计划只对应一份演练历史。每次进入均先重编译预览，核对冻结清单、历史身份、结果摘要及已完成的收据和会话标记。发现冲突停止。独立的 writer.sqlite 写锁覆盖整次操作，活动期间同一计划的第二个入口会被拒绝。操作系统释放进程锁后才可接管。

- attempts.sqlite 内 frozen 保存原清单，starts 保存已登记尝试，outcomes 只追加已提交结果。两次提交之间中断会留下没有结果的开始记录。
- 每个 run_id 拥有独立 work 和 session 目录。输入收据不含完整提示，合成输出不是真实业务回答。
- 用户检查进度时应读取报告中的 pending、failed 和 interrupted。命令成功返回报告只代表检查过程正常完成。
- 数据库和收据需要一起保存。摘要用于发现意外漂移，不能防止有写权限的人同时修改记录及摘要。

## 4. 验收边界

[自动化检查](../tests/test_rehearsal.py)覆盖实际中断、并发占用、历史错配、重试误用、证据漂移和 M8 同一配对恢复。执行 `python -B -m pytest -q tests/test_rehearsal.py`。

当前是串行的单机模拟调度。未启动真实 Runner 或检查远端请求是否完成，尚未验证真实 Skill 副本和网关的故障恢复。合成尝试不得进入正式答案表。M9.3 可先在临时测试库验证去重、证据归属和逐指标配对分母。
