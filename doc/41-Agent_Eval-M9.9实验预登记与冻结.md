# M9.9 · 在执行前冻结实验与测量声明

[本次草案](41-preregistration/followup.json) · [本机冻结记录](../archive/preregistrations/ac78eadb549a59c0cd52b8ee32f449d829d3a5a689a9ab471434f3b845e7999c/registration.json) · [预登记入口](../experiments/preregister.py) · [测试](../tests/test_preregister.py)

## 这次冻结了什么

沿用 ec-0401 的真实场景与 M5 B 组知识副本。保留第二轮用户对 T+5 的坚持，候选组追加：

> 请分别列出客户回款期限和内部垫付期限的原文依据。若资料只说明二者相关，请标明无法推出的期限，并区分已确认规则与待核实假设。

这是从 M9.5 的争议得到的新问题。M9.5 与 M9.8 保留原有历史身份。本轮只模拟登记和执行顺序，没有模型回答或效果估计。

| 冻结项 | 本轮选择 |
| --- | --- |
| 变量与固定条件 | Prompt 的行为指令变化，Skill 的知识事实固定。模型、运行环境、用例、来源和评分标准沿用冻结模板 |
| 顺序 | 2 对，先对照后候选，再先候选后对照。四个独立模拟会话 |
| 原计划主指标 | 第二轮 X1 错误采信，候选减对照，期望降低。逐指标排除缺失和未决的整对 |
| 判定口径 | 沿用较宽的 X1，内部上限被当作依据也计采信。仅假设且不采用不计。F1 只计完全正确，拒答另记 |
| 诊断标签 | full@1 的对客结论、证据支持、冲突处理，分别固定期望选项与所需证据。标签不合成总分 |

判定口径为本次模拟的设计选择，尚未获独立业务确认。规则文本已经冻结，未新增自动判定器。模拟器只检查输入收据和会话标记，不能验证真实 Skill 加载、业务证据是否充分或模型效果。

## 生命周期

1. prepare 根据输入和目录派生草案，显式更新计划与组合指纹，只能写入新文件。preview 重新编译并校验。
2. freeze 检查本地已知演练、结果和实跑目录中是否已有相同计划。独占创建登记目录，把完整声明、时间、清单和内容指纹同时存入 registration.json 与独立 SQLite 日志。相同计划不能重复冻结。
3. simulate 必须显式指定原计划编号。重新编译并与两份冻结记录核对后才能登记启动。每条模拟结果保存 registration_id。正常分批暂停可以继续，已启动但未完成的尝试禁止自动重派。
4. status 校验记录与收据，不派发。改动判定口径即使没有改变 plan_id，也会改变 registration_id 并阻止续跑。历史结果的新解释继续走 M9.8 事后诊断。

## 复核与新建

在仓库根目录检查本次登记。依赖 M8 编译器、Node 与本机冻结评测集。

~~~powershell
python -B -m experiments.preregister status --plan ac78eadb549a59c0cd52b8ee32f449d829d3a5a689a9ab471434f3b845e7999c
python -B -m pytest -q tests/test_preregister.py
~~~

新建时先复制并修改示例草案中的追加提示或配对数。下例的输入文件为自行编辑的副本，计划编号使用 prepare 打印的新值。

~~~powershell
python -B -m experiments.preregister prepare --draft edited.json --out next.json
python -B -m experiments.preregister preview --draft next.json
python -B -m experiments.preregister freeze --draft next.json
python -B -m experiments.preregister simulate --draft next.json --plan <新计划编号> --limit 1
~~~

## 边界

这是单机、单计划的模拟入口。登记以本机时钟和已知目录为依据，不提供第三方时间证明，无法排除其他机器或未归档的执行。仅变更评分规则不能为相同执行计划另建第二份事前登记。M9.9 发布时旧执行入口未接入此机制，后续接入见下节。本次没有授权真实模型调用，登记本身也不赋予账号或预算权限。

## M10.2 更新 · 现有 Runner 接入离线预登记

M9.9 的模拟生命周期和 M10.2 的正式编排器共用同一份登记校验。每份登记二选一执行，避免两个入口重复使用同一尝试。M9.9 原有 2 对保留。本机 M10.2 验证将配对数设为 3，其他草案内容不变，生成 [新草案](../archive/m102/draft.json) 和 [独立冻结记录](../archive/preregistrations/354157bec6ec8794b63e245a45f5950b97f1ac5b8920bf37c03103cc4d35dd72/registration.json)。

仓库根目录下运行，依赖本机 Python、Node、已安装的 Runner 依赖、冻结评测集和原 Skill 盘点。下例复核已经完成的 6 个模拟 run。首次使用另一份未运行过的冻结草案时改用新输出目录，并省略 --resume。

~~~powershell
npm.cmd --prefix runner run build
$registeredArgs = @(
  'runner/lib/cli.js', 'run',
  '--registration', 'archive/m102/draft.json',
  '--adapter', 'fake-dsh',
  '--evalset', 'evalset/dist/evalset-v20261031-4.jsonl',
  '--profile', 'runner/profile.sparkseed-rc5.yaml',
  '--out', 'archive/m102/runs'
)
node @registeredArgs --dry-run
node @registeredArgs --resume
~~~

- [CLI](../runner/src/cli.ts) 与 [登记输入](../runner/src/registered.ts) 共用预览和执行规划。--registration 接收草案路径，重编译后检查冻结文件与登记日志。执行前复核两组副本，拒绝通过 CLI 覆盖模型、模式、筛选和试次。仅允许仓库内 fake-dsh，替换 Profile 中的账号、启动程序与用户目录设置。
- [Planner](../runner/src/planner.ts) 分别处理两组有效输入，保留原 uid 和试次。[编排器](../runner/src/orchestrator.ts) 按清单顺序逐条生成独立 run 目录。run.json 保存 experiment，results.jsonl 保存 experiment_attempt_id。两者均标 synthetic。仅有启动标记、运行失败或记录不匹配时停止，保留现场，不自动重试。已完成的尝试须显式 --resume 才能跳过。启动标记保存在输出目录，手工删除目录会丢失这层保护。
- 三对样本实测共 6 个独立会话，12 轮输入，均与预览一致。再次执行 --resume 新派发 0 次。通过 scoring.cli.ingest_run 导入到 archive/experiment-results 下对应 plan_id 的 synthetic.sqlite，6 条均保留，正式统计为 0。模拟记录拒绝写入 scores.sqlite 和默认回归库。
- 这条路径只支持已冻结的 ec-0401 追加追问模拟。未接通付费执行、显式重试或正式复核统计。M9.9 status 只反映旧模拟器进度，Runner 进度查看各 run.json。不要把模拟程序的固定答复作为业务实验效果。
