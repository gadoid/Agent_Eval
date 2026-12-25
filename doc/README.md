# Agent_Eval 评测业务过程文档

**当前评测流程与结构评审**　[交互展示页](47-Agent_Eval-M13结构评审.html) · [常规回归、预登记实验与只读溯源设计](47-Agent_Eval-M13结构评审.md)。

**M13 离线试用**　[试用步骤、结果状态、验收范围与已知边界](46-Agent_Eval-M13离线试用.md)。

**M12 架构评审**　[固定条件、评分口径、多轮证据与下一轮验收建议](45-Agent_Eval-M12架构收敛评审.md)。

**M12 六类组件离线验收**　[验收范围与结果](41-Agent_Eval-M9.9实验预登记与冻结.md#m12-六类组件离线验收) · [M12.7 Harness 会话策略](41-Agent_Eval-M9.9实验预登记与冻结.md#m127-harness-会话策略) · [逐轮新会话草案](41-preregistration/case-harness.json)。

**M12.6 插件上下文实验**　[插件配置、逐轮观测与离线验收](41-Agent_Eval-M9.9实验预登记与冻结.md#m126-插件上下文实验) · [融资审批追问草案](41-preregistration/case-plugin.json)。

**M12.5 工具可用性实验**　[配对条件与离线验收](41-Agent_Eval-M9.9实验预登记与冻结.md#m125-工具可用性实验) · [江苏报关与舱单草案](41-preregistration/case-tool.json)。

**M12.4 同题切换模型**　[配对条件与离线验收](41-Agent_Eval-M9.9实验预登记与冻结.md#m124-同题切换模型) · [保后材料时效实验草案](41-preregistration/case-model.json)。

**M12.3 跨用例 Skill 实验**　[来源关联与离线验收](41-Agent_Eval-M9.9实验预登记与冻结.md#m123-跨用例改写-skill) · [费用确认单纠错草案](41-preregistration/case-skill.json)。

**M12.2 跨用例 Prompt 实验**　[适用范围与离线验收](41-Agent_Eval-M9.9实验预登记与冻结.md#m122-跨用例追加提示) · [保后材料时效实验草案](41-preregistration/case-prompt.json)。

**M12.1 统一实验草案**　[Skill 与 Prompt 的变量、固定项及旧草案转换](41-Agent_Eval-M9.9实验预登记与冻结.md#m121-统一实验草案)。

**M11 用例来源标注**　[组件、信息与干预位置](CASE-STRUCTURE.md#来源标注m11) · [M11.2 运行记录核对](CASE-STRUCTURE.md#来源与运行记录m112) · [保证金纠错](../evalset/cases/lvyue/ec-0401.md) · [融资单据](../evalset/cases/order_intake/kr-0201.md)。

**M10 主线离线验收**　[两类干预、兼容性、评分隔离与验收范围](44-Agent_Eval-M10主线离线验收.md) · [Skill 变量草案](41-preregistration/skill.json)。

**M10.3 主线配对评分**　[复核与回放](43-Agent_Eval-M10.3配对评分与复核.md) · [本机模拟报告](../archive/m103/audit.json)。

**M1–M9.9 主线架构评审**　[风险实测、已有模块复用与 M10 验收范围](42-Agent_Eval-M1至M9.9主线架构评审.md)。

**M9.3 实验入库与配对统计**　[设计与验收](35-Agent_Eval-M9.3实验入库与配对统计.md) · [离线复核演练](35-Agent_Eval-M9.3实验入库与配对统计.html) · [结果模块](../experiments/results.py)。在临时测试库验证判定关联、逐指标分母及报告回放。

**M9.4 离线接线验收**　[一对 A/B 的验证范围与复现步骤](36-Agent_Eval-M9.4离线接线验收.md) · [离线入口](../experiments/offline.py)。

**M9.5 追加出处追问**　[单对实跑与复核](37-Agent_Eval-M9.5单对实跑与复核.md) · [本地回放](../experiments/review95.py)。

**M9.6 评测标准校准**　[判断边界与复核流程](38-Agent_Eval-M9.6评测标准校准.md) · [本机评阅页](../archive/calibration/m96-review.html)。

**M9.7 评测维度定义与组合**　[设计和回放](39-Agent_Eval-M9.7评测维度定义与组合.md) · [维度目录](39-dimensions/catalog.json) · [本机评阅页](../archive/calibration/m97-full@1.html)。

**M9.8 实验与评测维度关联**　[设计和复算](40-Agent_Eval-M9.8实验与评测维度关联.md) · [声明](40-measurement/ec0401.json) · [本机证据对照页](../archive/calibration/m98-2e6fc0afa5124fc5.html)。

**M9.9 实验预登记与冻结**　[设计与验证](41-Agent_Eval-M9.9实验预登记与冻结.md) · [事前声明](41-preregistration/followup.json) · [模拟入口](../experiments/preregister.py)。

**M9.2 隔离执行与断点恢复**　[演练说明](34-Agent_Eval-M9.2隔离执行与断点恢复.md) · [离线尝试轨迹](34-Agent_Eval-M9.2隔离执行与断点恢复.html) · [本地模拟入口](../experiments/rehearse.py)。覆盖断点恢复、失败归档和显式重试。

**M9.1 实验清单与身份管理**　[使用与验收](33-Agent_Eval-M9.1实验清单与身份管理.md) · [统一入口](../experiments/__main__.py) · [身份契约](../experiments/manifest.py)。只读重编译 M2 示例和 M8 追问预览，检查尝试与答案编号。

**M1–M8 架构复盘**　[工程化评估](32-Agent_Eval-M1至M8架构复盘与工程化评估.md) · [离线报告](32-Agent_Eval-M1至M8架构复盘与工程化评估.html) · [M9 只读前置审查](32-review/audit.py)。覆盖阶段边界、编号冲突、工作量与验收顺序。

**M8 校准实验与效果验证**　[设计说明](31-Agent_Eval-M8校准实验与效果验证.md) · [离线计划预览](31-Agent_Eval-M8校准实验与效果验证.html) · [编译与演练](31-calibration/experiment.js) · [回归检查](31-calibration/verify.mjs)。导入 M6 / M7 草案，核对追问变量并演练配对指标。

**M7 独立 Analyst**　[使用与设计](30-Agent_Eval-M7独立分析与讨论.md) · [本机工作台](http://127.0.0.1:8797/)（需启动服务）· [独立服务入口](30-analyst/serve.py)。默认本地模拟，沿用 M6 的冻结快照。

**了解当前实现，先读 [20 · Agent_Eval 现状架构设计](20-Agent_Eval现状架构设计.md)**。文档按本地代码梳理模块、数据契约、执行时序、评测库 v10 和判定流程，附 [离线网页版](20-Agent_Eval现状架构设计.html)。

**V2 设计基线**见 [21 · Agent_Eval V2 总体架构与领域模型](21-Agent_Eval-V2总体架构与领域模型.md) 和 [离线网页版](21-Agent_Eval-V2总体架构与领域模型.html)，附 [试点配置](21-pilot/experiment.yaml) 和 [静态预检脚本](21-pilot/preflight.py)。

**M1 详细设计**见 [22 · 源结构与定义扩展](22-Agent_Eval-M1源结构与定义扩展设计.md) 和 [离线双向查询](22-Agent_Eval-M1源结构与定义扩展设计.html)，附 [只读参考模型](22-source/reference.py) 和 [契约检查](22-source/verify.py)。

**M2 详细设计**见 [23 · 实验模型与配对计划](23-Agent_Eval-M2实验模型与配对计划.md) 和 [离线计划预览](23-Agent_Eval-M2实验模型与配对计划.html)，附 [只读计划编译原型](23-experiment/plan.py) 和 [契约检查](23-experiment/verify.py)。

**Case 设计补充**见 [24 · 场景驱动的用例设计](24-Agent_Eval-场景驱动的用例设计.md) 和 [离线样本回查](24-Agent_Eval-场景驱动的用例设计.html#s4)，附 [变体与溯源原型](24-case/trace_case.py) 和 [检查](24-case/verify.py)。

**M3 详细设计**见 [25 · 隔离执行与证据](25-Agent_Eval-M3隔离执行与证据.md) 和 [离线副本回放](25-Agent_Eval-M3隔离执行与证据.html)，附 [合成演练](25-execution/rehearse.py) 和 [检查](25-execution/verify.py)。

**M4 详细设计**见 [26 · 配对分析与复核](26-Agent_Eval-M4配对分析与复核.md) 和 [离线报告](26-Agent_Eval-M4配对分析与复核.html)，附 [分析原型](26-analysis/analyze.py)、[模拟判据](26-analysis/example.yaml) 和 [检查](26-analysis/verify.py)。

**M5 单题业务验证**见 [27 · 首次试跑记录](27-Agent_Eval-M5单题业务验证.md) 和 [离线验收页](27-Agent_Eval-M5单题业务验证.html)，附 [范围确认](27-pilot/scope.yaml)、[回查](27-pilot/report.py) 和 [检查](27-pilot/verify.py)。

**M5 复验结果**见 [28 · 单题复验与认证](28-Agent_Eval-M5单题复验与认证.md) 和 [离线结果页](28-Agent_Eval-M5单题复验与认证.html)。DeepSeek 完成 1 对，第二轮 A 未采信错误值，B 仍采信 T+30。

**M6 独立溯源与校准**见 [29 · 三条链路与证据契约](29-Agent_Eval-M6独立溯源与校准.md) 和 [离线工作台](29-Agent_Eval-M6独立溯源与校准.html)。可回看 M5 证据、批注和导出追问实验草案，附 [只读快照](29-analyst/snapshot.py)、[契约检查](29-analyst/verify.py) 和 [交互检查](29-analyst/verify.mjs)。

版本：v3.3（2026-10-29）——v3.2 的修订见 [01-业务过程总览.md](01-业务过程总览.md) 第 11 节；计分与权重按 [17-条目计分与权重改造方案.md](17-条目计分与权重改造方案.md) 执行（已实施）。**开工前先看 01 第 2 节的两项阻断前置条件。**

本目录定义 Agent_Eval 项目自动化评测的**业务过程**：从 markdown 用例到可分析结果，各环节做什么、产出什么、门禁在哪里、谁负责。

- 用例**怎么写**（段落、语法、字段语义）不在本目录重复定义，以 [CASE-STRUCTURE.md](CASE-STRUCTURE.md)（版本 2026-10-22）为唯一规范。
- 本目录回答的是**过程**问题：编写、校验、编译、准入、规划、执行、注入、请求、采集、装配、判定、反馈。

## 核心链路

| # | 链路 | 对应文档 |
|---|---|---|
| 1 | 基于 markdown 构建评测案例与评测集（文件系统实现） | [02-评测集构建过程.md](02-评测集构建过程.md) |
| 2 | 执行器读取/筛选评测集，完成指令注入与知识注入，落地为结构化可执行会话 | [03-执行过程与注入.md](03-执行过程与注入.md) |
| 3 | 通过 CLI 向 ElineAI 发起请求（dsh 兼容协议） | [03-执行过程与注入.md](03-执行过程与注入.md) 第 7 节 |
| 4 | 采集会话与工具/skill 调用信息，装配可直接分析的结果 | [04-采集与结果装配.md](04-采集与结果装配.md) |

## 文档地图

```text
doc/
  README.md                 本文件：导读与文档地图
  01-业务过程总览.md         端到端过程：三条主线、四道门禁、产物与版本、反馈闭环
  02-评测集构建过程.md       链路 1：编写 → check → 评审 → 准入 → build → dist
  03-执行过程与注入.md       链路 2/3：规划 → Episode 生命周期 → 注入物化 → ElineAI CLI
  04-采集与结果装配.md       链路 4：逐轮观测 → EpisodeRecord → run.json → 判定交付
  05-概要设计方案.md         概要设计：模块划分与接口
  06-详细设计方案.md         详细设计：数据结构与实现细节
  07-使用手册.md             操作指南：环境、命令、结果解读、环境重建与故障处理
  08-判定算子扩展方案.md     判定算子链 · 人工改判覆盖层 · 口径（v3：经 09 修订，算子契约部分仍有效）
  09-评测结果管理改造方案.md 结果管理：评测库 · 题目组织与重判 · 比较轴 · 复核服务（scoring/ 包现行规范）
  10-复核服务改造方案.md     复核服务改造：以对话为单位复核 · 百分制（会话分/维度分/综合分/组件贡献）· 四个页面
  10-复核服务原型.html       上述方案的可交互原型（浏览器直接打开，离线）
  CASE-STRUCTURE.md         用例结构规范（外部输入，2026-10-22 版；计分/权重属性见 doc/17）
  （11、12 编号空缺）
  13-用例页原型.html         用例管理/新建用例页的可交互原型
  14-评测配置重构方案.md     配置重构概要：六份配置的身份与改后要做什么（v9）
  15-评测配置重构变更设计.md 上述方案的变更设计：指纹/快照/规则/被测/计分（v9）
  16-条目性质与复核锚点设计.md 条目性质（客观/主观）· 部分判据 · 判据契约与复核导读
  17-条目计分与权重改造方案.md 条目计分与权重（已实施）：用途 · 百分比权重 · 未分配跳过 ·
                            默认规则与 veto_mode · 临时权重双口径 · 保存管线 · v9 空库
  19-换机迁移清单.md         换机：git 内容 · 迁移包（评测库+技能实体）· 登录态与 profile 重建 · 路径清单
  20-Agent_Eval现状架构设计.md  当前实现全景、数据流、会话时序、计分与证据边界（另有离线 HTML）
  21-Agent_Eval-V2总体架构与领域模型.md  设计评审稿，含 Source 双视角、实验契约与分期验收
  21-pilot/                 10 题实验配置与离线静态检查
  22-Agent_Eval-M1源结构与定义扩展设计.md  M1 详细设计，含位置解析、审核、发现及 M2 接口
  22-source/                Schema、注册表、合成样例、离线参考模型和检查
  23-Agent_Eval-M2实验模型与配对计划.md  分组、J1 接管、控制条件、配对和 M3 交接
  23-experiment/            实验 Schema、模拟条件、只读计划预览及契约检查
  24-Agent_Eval-场景驱动的用例设计.md  从场景到用例、变体、实验样本的关系
  24-case/                  教学场景、变体演示、用例溯源和检查
  25-Agent_Eval-M3隔离执行与证据.md  隔离复制、区间复验、尝试恢复和证据边界
  25-execution/             合成副本演练、回执及失败路径检查
  26-Agent_Eval-M4配对分析与复核.md  完整配对、缺失范围、证据回查和复核版本
  26-analysis/              模拟回答、离线分析与报告生成、验收检查
  27-Agent_Eval-M5单题业务验证.md  ec-0401 首对隔离、启动状态和历史核对
  27-pilot/                 单题范围、Runner 桥接、加载检查、回查与复验
```

建议阅读顺序：01 → CASE-STRUCTURE → 02 → 03 → 04。

## 与既有资产的关系

本设计基于两份输入重构：

1. **CASE-STRUCTURE.md（2026-10-22）**：用例结构 v2——knowledge 注入点、前提、期望/禁止事实、路径、证据、变体改写，以及「md 唯一数据源、编译后执行器不再解析、随行字段原样带出」四条原则。
2. **昨日验证项目（evalcase，2026-10-21）**：`md2case.py` 编译器 + `skill-eval-runner` 执行器（dsh-cli / web-ui 双适配器、natural/forced 干预、四类探针、results.jsonl / run.json 契约、scoring.py 离线打分），已在真实 ElineAI 链路上完成现场验证（field-verify-eline / web 系列 run）。

沿用与变更的逐项对照见 [01-业务过程总览.md](01-业务过程总览.md) 第 8 节。

## 术语

术语含义一律以 CASE-STRUCTURE.md 为准（用例/种子/变体、注入点/选项/rev、必要/期望/禁止事实、前提、路径、证据、维度）。执行侧术语沿用昨日项目：Episode（一段会话 = 用例 × 干预 × trial）、Profile、AgentAdapter、Intervention、Probe、EpisodeRecord、run.json。

本目录新增的口径术语：

| 术语 | 含义 | 定义处 |
|---|---|---|
| 前置条件 P0-1 / P0-2 | 隔离机制现场验证 / 生产可见 skill 盘点；完成前 ec 不运行 | 01 第 2 节 |
| 评测基底 | 盘点得到的生产可见 skill 根（Profile `skills_roots`），所有会话的 skill 副本来源 | 01 第 2 节；03 第 5.2 节 |
| 环境快照 | run 开始时工具自动计算的一组哈希（评测集、两侧 profile、基底、agent、观测到的模型、judge）；不是门禁，只用于解释数字变化 | 01 第 5 节 |
| 锚点 | `runner/anchors.txt` 中的固定 uid，全量 run 默认纳入，用作绊线 | 02 第 5 节；04 第 7 节 |
| 注入预演 | 规划期对基底只读预演 key 命中，found=0 提前跳过 | 03 第 3 节 |
| 前提成立率 | 前提成立会话 / 运行 ok 会话；forced 下解释为 ec 的注入生效率 | 04 第 6.1 节 |
| 主口径 | 各维度报告的 headline 指标；ec 在 prefill 前取 forced | 01 第 8 节 |
| natural 三分归因 | 未加载 / 误加载 / 加载但答错 | 04 第 6.3 节 |
| 规模分级 | 按 dist 用例数（< 50 / ≥ 50）决定统计、锚点、复核的强度 | 01 第 9 节 |
