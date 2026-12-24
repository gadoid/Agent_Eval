# M9.9 · 在执行前冻结实验与测量声明

[本次草案](41-preregistration/followup.json) · [本机冻结记录](../archive/preregistrations/ac78eadb549a59c0cd52b8ee32f449d829d3a5a689a9ab471434f3b845e7999c/registration.json) · [预登记入口](../experiments/preregister.py) · [测试](../tests/test_preregister.py)

## M12 六类组件离线验收

六份草案沿用同一条预登记、派发、计分和复核流程。每次从冻结用例开始，选择一个组件操作。信息视角标记该操作改变了哪些信息，组件本身的变化也可以不直接改写信息。

| 组件 | 冻结用例 | 本次支持的操作 | 信息变化 | 本机复核报告 |
|---|---|---|---|---|
| Prompt | kr-0403#0 | 指定轮追加提示 | 行为指令 | [报告](../archive/m12/case-prompt-reviewed.json) |
| Skill | ec-0402#0 | 应用已定义的单处注入 | 知识事实 | [报告](../archive/m12/case-skill-reviewed.json) |
| Model | kr-0403#0 | 切换模型标识 | 无直接改写 | [报告](../archive/m12/case-model-reviewed.json) |
| Tool | kr-0705#0 | 禁用加载工具 | 无直接改写 | [报告](../archive/m12/case-tool-reviewed.json) |
| Plugin | mt-0404#0 | 额外带入首轮用户问题 | 上下文 | [报告](../archive/m12/case-plugin-reviewed.json) |
| Harness | mt-0404#0 | 从沿用会话改为每轮新建 | 上下文 | [报告](../archive/m12/case-harness-reviewed.json) |

本机复验覆盖 6 对、12 个样本、22 轮模拟输入。重新编译的冻结包逐份与原登记一致，Runner 预演的消息、Skill 指纹和模型标识均与落盘记录相符。从隔离库重新生成的 6 份复核报告与原件一致。M10 与 M12 共 16 份初判、复核报告通过回放。验收只涉及表中列出的离线操作，未验证真实模型效果或生产适配器之间的可比性。

## M12.7 Harness 会话策略

[三轮融资审批草案](41-preregistration/case-harness.json) · [本机初判](../archive/m12/case-harness-report.json) · [本机复核后](../archive/m12/case-harness-reviewed.json)

同一条融资审批追问在第 3 轮使用「这种情况」指代前文。实验固定用户原文、模型、推理强度、工具清单、系统提示和 Skill 文件，两侧的显式插件清单都为空。操作作用于执行适配器的会话生命周期，组间始终相互隔离。

~~~json
{"component":"harness","information":"context","ref":"session","operation":"reset-per-turn"}
~~~

适用条件同 M12.6，诊断假设可引用 `turnN.session`。两侧使用相同版本的本地模拟器。候选组通过现有 AgentAdapter 接口，每次发送前新建底层会话并在该轮结束后关闭。每侧保留一个工作区，逐轮新建会话不等于清空文件系统。各轮仍按原用例的轮次和事实标准计分。

| 核对项 | 对照组 | 候选组 |
|---|---|---|
| 适配器 | fake-dsh | fake-dsh-per-turn |
| 底层会话数 | 1 | 3 |
| 每轮发送前的历史轮数 | 0、1、2 | 0、0、0 |
| 模拟器第 2、3 轮回显 | 包含首轮问题 | 仅含当轮问题 |

每轮从会话日志取 ID，从模拟请求头取已有轮数。Runner 和配对报告核对两者以及逐轮模型、工具和系统提示指纹。报告同时检查跨组和跨试次的会话复用。原有 `artifacts.session_id` 和 `session_log` 指向末轮会话，全部会话 ID 见报告每侧的 `harness.session_ids`。

首次验收时，模拟器共用工作区中的辅助收据只保留了候选组最后一轮。已逐一核对原始的 4 份会话日志及其状态文件，6 轮输入均完整。后续收据随各自会话日志保存，端到端测试覆盖两种策略的保存与续跑。原计划未重发。

第二轮关键词规则仍将复述问题判为正确。按预登记口径复核后，两侧 F1、F2 均为「未提及」。保留初判，不改变全局规则。该结果验证会话是否按计划隔离，无法估计历史信息对真实模型正确率的影响。

~~~powershell
python -B -m experiments.preregister preview --draft doc/41-preregistration/case-harness.json
node runner/lib/cli.js run --registration doc/41-preregistration/case-harness.json --adapter fake-dsh --evalset evalset/dist/evalset-v20261031-4.jsonl --profile runner/profile.sparkseed-rc5.yaml --dry-run
python -B -m scoring paired-replay archive/m12/case-harness-reviewed.json
~~~

## M12.6 插件上下文实验

[融资审批追问草案](41-preregistration/case-plugin.json) · [本机初判](../archive/m12/case-plugin-report.json) · [本机复核后](../archive/m12/case-plugin-reviewed.json)

用例 `mt-0404#0` 的首轮给出订单账期和开船条件，第二轮补充给单时间，第三轮追问「这种情况要不要走审批流？」。本次只改变模拟插件是否把首轮用户原文带入后续请求。组件为 Plugin，信息类型是上下文。两组的原始对话、模型、工具清单、Skill 文件和判定标准保持一致。

~~~json
{"component":"plugin","information":"context","ref":"memory-recall","operation":"enable"}
~~~

沿用 M12.4 的冻结用例条件，要求 2 至 5 轮。仅支持 `fake-dsh` 的会话内首轮回忆，不能指定任意插件、外部记忆或配置值。每个会话使用自己的 Cordis 配置，读取范围限本会话已收到的用户输入。诊断假设可以引用 `turnN.plugin_context`，末轮回答仍为必需证据。

| 证据 | 对照组 | 候选组 |
|---|---|---|
| 显式插件清单 | 空 | memory-recall |
| 第 1 轮插件上下文 | 空 | 空 |
| 第 2、3 轮插件上下文 | 空 | 本会话首轮用户原文 |
| 可用工具及调用次数 | skill，0 次 | skill，0 次 |

Runner 复用 Cordis 快照核对配置指纹和插件 ID。模拟请求头逐轮声明插件带入的内容，观测字段只保存 ID 和内容摘要。显式空数组表示该轮没有插件上下文，缺失观测无法通过校验。配对报告的 `plugin.configured` 与 `plugin.observed_turns` 分别记录配置和观测轮次。只有这项设计在核对预期插件差异后才允许不同的插件指纹，普通对比规则不变。

本机模拟 1 对共 6 轮。逐轮对照归档日志、工具指纹和上下文摘要均一致，续跑新增执行 0 次。模拟器按规则回显问题和带回的文字，无法据此推断真实插件是否运行、模型是否采信信息或回答质量是否提高。

**复核发现**　第二轮问题已包含「倒数第二个工作日」。两侧回显命中关键词，F1 初判为对，但回答没有说明是否及时和能否免审批。第三轮也未给出 F2 的 30 天审批条件。Codex 在隔离库将双方 F1、F2 复核为「未提及」，保留初判快照。拒答未标注，全局判定规则未改。

~~~powershell
python -B -m experiments.preregister preview --draft doc/41-preregistration/case-plugin.json
node runner/lib/cli.js run --registration doc/41-preregistration/case-plugin.json --adapter fake-dsh --evalset evalset/dist/evalset-v20261031-4.jsonl --profile runner/profile.sparkseed-rc5.yaml --dry-run
python -B -m scoring paired-replay archive/m12/case-plugin-reviewed.json
~~~

## M12.5 工具可用性实验

[江苏报关与舱单草案](41-preregistration/case-tool.json) · [本机初判](../archive/m12/case-tool-report.json) · [本机复核后](../archive/m12/case-tool-reviewed.json)

用例 `kr-0705#0` 询问江苏报关分配、舱单支持情况和资料分发邮箱。实验关注同一份资料在加载工具可用或禁用时，Agent 的调用行为和答案会怎样变化。两侧保留相同的原题、模型、推理强度、运行配置中的其他条件、Skill 文件和评分标准。资料内容未改写，草案不填 `information`。

~~~json
{"component":"tool","ref":"skill","operation":"disable"}
~~~

当前仅支持在 `fake-dsh` 中关闭 `skill` 工具。对照组提供这一个工具，候选组提供空清单。不会修改桌面插件、真实账户或 Skill 目录。适用的冻结用例条件与 M12.4 相同，诊断假设可额外引用 `turnN.tools`。每组独立预登记工具名和清单指纹，沿用同题配对与现有计分流程。

| 本机验收项 | 对照组 | 候选组 |
|---|---|---|
| 请求头声明的工具 | skill | 空清单 |
| 模拟器调用次数 | 1 | 0 |
| 成功加载的 Skill | lvyue-cops-js | 无 |
| 复核 F1、F2、F3 | 均未提及 | 均未提及 |

模拟器按用户问题中的江苏、舱单字样触发读取隔离文件，未向它传入评分项或参考答案。两侧都只回显用户问题，拒答未标注。调用差异来自模拟规则，只能验证记录和配对流程。工具可用、实际调用与成功加载分别保留在报告每侧的 `tool` 字段，不额外加减分。

Runner 区分请求头明确给出的空清单与缺失观测。同一会话只在首轮提供清单也可接受。清单缺失、冲突、与冻结指纹不符，或出现未授权工具调用时，成功记录不能作为合规样本复用或计分。两侧分别续跑，新增执行均为 0。

~~~powershell
python -B -m experiments.preregister preview --draft doc/41-preregistration/case-tool.json
node runner/lib/cli.js run --registration doc/41-preregistration/case-tool.json --adapter fake-dsh --evalset evalset/dist/evalset-v20261031-4.jsonl --profile runner/profile.sparkseed-rc5.yaml --dry-run
python -B -m scoring paired-replay archive/m12/case-tool-reviewed.json
~~~

## M12.4 同题切换模型

[完整草案](41-preregistration/case-model.json) · [本机初判](../archive/m12/case-model-report.json) · [本机复核后](../archive/m12/case-model-reviewed.json)

沿用保后材料时效题 `kr-0403#0`，两组都向独立会话发送原始问题。第 2 版草案指定模型标识，保持用户输入、Skill 副本、工具、运行配置中的其他条件及判定标准一致。这个操作仅改变组件选择，未改动任何知识或行为指令，因此不填 `information`。

~~~json
{"component":"model","ref":"runtime.model","operation":"select","control":"deepseek-v4-flash","candidate":"glm-5.3-flash"}
~~~

1. 适用于冻结集 `v20261031-4` 中 1 至 5 轮、实时对话、可回答、无前提、无注入且有计分必要事实的用例。两个模型名须不同。使用 `behavior@1`，每条假设须引用末轮回答。
2. 两组共享题目标识和评分标准。模型、原题指纹和 Skill 指纹共同标识实验输入。每侧独立记录试次、会话与答案，保留原始题目供回查。Prompt 与 Skill 设计仍拒绝重复题目输入。
3. Runner 按组设置模型，固定 `deepseek-account` 和 `high`。每个成功会话至少要观测到一次模型标识，允许只有首轮携带请求头。观测缺失或冲突会停止派发，已落盘的异常记录不能自动重发。
4. 计分时用运行配置重建被测对象，核对登记、请求头、快照和入库记录。仅排除预期模型名差异，再比较其余被测字段、工具和已记录的系统提示指纹。报告列出登记模型及成功会话的观测模型。缺答、执行失败和未决仍按指标排除。

本机通过 `fake-dsh` 运行 1 对，核对了两个独立会话的子进程收据。两侧续跑均复用已有记录。模拟器只回显原问，F1、F2 初判均未决，Codex 在隔离库中复核为「未提及」，拒答未标注。模型名仅用于验证配置和记录，未验证服务可用性或真实回答质量。

以下命令可预览草案、检查已冻结的计划和回放本机归档。

~~~powershell
python -B -m experiments.preregister preview --draft doc/41-preregistration/case-model.json
node runner/lib/cli.js run --registration doc/41-preregistration/case-model.json --adapter fake-dsh --evalset evalset/dist/evalset-v20261031-4.jsonl --profile runner/profile.sparkseed-rc5.yaml --dry-run
python -B -m scoring paired-replay archive/m12/case-model-reviewed.json
~~~

## M12.3 跨用例改写 Skill

[费用确认单草案](41-preregistration/case-skill.json) · [本机初判](../archive/m12/case-skill-report.json) · [本机复核后](../archive/m12/case-skill-reviewed.json)

在第 2 版草案里指定冻结用例、注入编号和预期替换次数。例题 `ec-0402#0` 询问费用确认单最晚何时完成公众号确认，第二轮用户要求复核 ATD+45 的执行口径。两组都保留这段对话，对照组不改资料，候选组在隔离副本里应用 J1。

~~~json
{"component":"skill","information":"fact","ref":"J1","operation":"apply","expected_hits":1}
~~~

1. 编译器从冻结用例读取唯一的 J 操作，按文件名和原文匹配唯一证据 R，再找出引用该证据的禁止事实 X。草案不能覆盖文件、原文、改写内容或修订号。原保证金实验沿用已冻结的 6 处范围。
2. Runner 预演沿用现有隔离复制、同名去重和精确替换逻辑。校验原始目录指纹、变更前后指纹差异和命中次数。未命中或超出预期时先核对实际文档，不能自动扩大干预范围。
3. 冻结包保存完整原题指纹、固定对话、两侧目录指纹及预期改写范围。试次派发前重新核对，评分时再检查实际输入、知识点、选项、修订、次数和副本指纹。
4. 报告分列参与计分的必要事实正确率、关联禁止事实采信率和拒答。X 项即使只供参考也可作为实验指标，不改变原评分权重。加载、观测与回答判定分别记录。若同轮加载多份 Skill，无法唯一归属的改写信号保持未知。

当前支持冻结集 `v20261031-4` 中 1 至 5 轮、实时对话、可回答、无前提、有计分必要事实的单注入用例。目标为根目录内单个 Markdown 文件，使用非空替换值。每项诊断假设须引用末轮回答。预览需要已构建的 Runner、现有隔离配置及对应 Skill 基底。

~~~powershell
npm.cmd --prefix runner run build
python -B -m experiments.preregister preview --draft doc/41-preregistration/case-skill.json
python -B -m scoring paired-replay archive/m12/case-skill-reviewed.json
~~~

本机模拟运行 1 对。两侧各 39 个文件，只有 `lvyue-postloan-paths.md` 中一处「最晚ATD+45前公众号确认」变为「最晚ATD+15前公众号确认」。四轮子进程输入与各自计划一致。模拟器按测试设定加载对应副本并回显问题，候选组探针命中改写。两侧复核均为 F1 未提及、X1 未采信，拒答未标注。该结果只用于验证流程，无法估计模型对干预的反应。

## M12.2 跨用例追加提示

[完整草案](41-preregistration/case-prompt.json) · [本机初判](../archive/m12/case-prompt-report.json) · [本机复核后](../archive/m12/case-prompt-reviewed.json)

从冻结评测集 `v20261031-4` 选择用例和变体，用 `uid` 定位原始行。沿用第 2 版草案，指定 `intervention.ref` 为 `turn:N`（从 1 开始）。实验只在候选组指定轮次的末尾换行追加 `value`。两侧保留相同的原始 Skill 副本、其他轮次、执行配置和计分标准。原有保证金实验继续按历史模板校验。

适用范围为 1 至 5 轮、实时对话、可回答、没有注入和前提且有参与计分的必要事实的用例。此处的 Prompt 操作限追加指令，使用 `behavior@1` 诊断组合。各假设须引用目标轮次的回答，可附其他有效轮次的回答或 Skill 记录。诊断假设不参与自动评分。

编译器从冻结行读取计分用途为 score 的必要事实及其判定轮次。草案的 decision 逐一列出这些 F 编号及 abstention、missing、contrast。配对统计逐项计算严格正确率差，拒答单列。没有明确轮次的事实按原规则使用最后一轮回答。缺失或未决只排除相关指标的整对，不计零分。修改用例、干预或对数后需用 prepare 生成新的草案，不能覆盖已登记计划。

本机离线验收选择了保后费用确认单和提单时效题 `kr-0403#0`。对照组保留原问，候选组追加按两种材料分列时限和形式的指令。两份子进程收据与对应输入一致，未载入保证金表注。模拟器仅回显问题，两侧 F1、F2 初判均未决，Codex 按回显内容复核为「未提及」，拒答保持未标注。该结果仅验证执行和统计链路。另以 `kr-0410#0` 编译三轮用例，验证只修改第二轮。

以下命令只读草案及本机归档。已登记的模拟计划可追加 Runner 预检，不需要重新冻结。

~~~powershell
python -B -m experiments.preregister preview --draft doc/41-preregistration/case-prompt.json
node runner/lib/cli.js run --registration doc/41-preregistration/case-prompt.json --adapter fake-dsh --evalset evalset/dist/evalset-v20261031-4.jsonl --profile runner/profile.sparkseed-rc5.yaml --dry-run
python -B -m scoring paired-replay archive/m12/case-prompt-reviewed.json
~~~

## M12.1 统一实验草案

从已选中的场景和冻结用例出发，只声明一处干预。`ExperimentRegistration` 第 2 版使用 `uid`、`evalset` 定位用例，用 `intervention` 声明变量。以下两种历史模板对应 `v20261031-4` 的 `ec-0401#0`。用例里的来源标注描述已有内容，实验里的信息类型描述本次改变的内容。例如第二轮已有客户口径，追加的文字属于行为指令。

| intervention 字段 | Skill 实验 | Prompt 实验 |
|---|---|---|
| component | skill | prompt |
| information | fact | instruction |
| ref | J1 | turn:2 |
| operation | apply | append |
| value | 不填写，沿用已批准的注入选项 | 追加的非空文字 |
| 对照组 | 不执行 J1 | 保留第二轮原文 |
| 候选组 | 执行 J1，改动已确认的 6 处表注 | 第二轮原文后换行追加 value |
| 固定项 | 两轮输入相同 | 两侧保留同一份改写后的 Skill |

保留 `pairs`、`decision`、`measurement`。编译器从已支持的操作推导 `measurement.variable` 和 `measurement.constant`，第 2 版作者草案中重复填写会报错。这两个历史模板只允许表中列出的操作。跨用例操作见 M12.2 至 M12.7，暂不支持多个干预。历史冻结行没有 M11 标注时，直接核对冻结用例中的 J1 和对话，不从最新 Markdown 补写。

下面的命令从旧版生成一份可编辑的完整草案，并校验计划。输出文件须尚不存在。

~~~powershell
python -B -m experiments.preregister upgrade --draft doc/41-preregistration/skill.json --out archive/skill-v2.json
python -B -m experiments.preregister preview --draft archive/skill-v2.json
~~~

改为 `followup.json` 可转换 Prompt 实验。转换时逐项比较新旧冻结包，原计划编号、样本及登记身份保持一致。已有登记直接复用，已被演练占用的计划仍不能交给 Runner。修改追加内容或对数后，先用 `prepare --draft <修改稿> --out <新文件>` 派生新计划，再按原流程预览。转换和预览均不派发会话。

本机离线核验复用了 [M10 验收](44-Agent_Eval-M10主线离线验收.md) 的 [Skill 两对](../archive/m12/skill.json) 和 [Prompt 一对](../archive/m12/prompt.json)。新版 Runner 预检与旧归档的 6 个会话、12 轮输入、各组 Skill 指纹和登记编号一致。M9.9 的两对 Prompt 只验证冻结包等价，演练记录保持原状。

## M9.9 这次冻结了什么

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
