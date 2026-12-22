# Agent_Eval 现状架构设计

基线 `main` · `b529e2b` · 2026-11-06 提交 ｜ 本地评测集 `v20261031-4` ｜ 评测库结构 v10

**Agent_Eval 用一组可重复执行的对话，检查 Agent 能否找到知识、正确使用知识，并在多轮对话中处理冲突。** 它同时保留回答内容和执行轨迹，因此可以分别检查结果和路径。评测人员还可以在不重新调用被测 Agent 的情况下，更换判定标准、复核答案或调整权重。

本文以本地代码为准。第 1 节给出系统全貌，第 2～6 节解释实现，第 7 节用真实会话说明证据边界，第 8 节列出运行依赖和扩展位置。旧版 [概要设计](05-概要设计方案.md) 和 [详细设计](06-详细设计方案.md) 保留早期决策背景。

## 1. 系统全貌

系统由三个可独立运行的程序组成。**编译器定义测什么，执行器记录发生了什么，评分系统决定证据支持什么结论。** 复核服务属于评分系统。被测 Agent、模型服务和可选的判定模型在评测程序之外运行。

```mermaid
flowchart TB
  A["用例 Markdown · 注入定义 · 测法"] --> B["md2case / Python"]
  B --> S["评测集 JSONL + 测法快照"]
  S -->|运行输入| C["Runner / TypeScript"]
  P["Profile · Skill 基底"] --> C
  C <-->|逐轮请求与日志| D["被测 DSH Agent / CLI 或 Web"]
  C --> R["run.json + results.jsonl"]
  R -->|运行和答案| E["Scoring / Python"]
  S -->|题目和当前标准| E
  E <-->|可选的语义判定| J["Judge / 独立调用"]
  E <--> F[("SQLite 评测库")]
  F <--> G["复核与比较 / FastAPI"]
  G -.->|编辑用例并保存| A
```

**图 1　同一份快照沿两条路径进入系统。** Runner 取得待发送的消息和注入操作。Scoring 可用 `specs import` 直接登记整套题目及标准，再把实测答案关联到题目。两条路径通过题目身份对齐，允许一个标准对应多次运行，也允许同一答案按新标准重判。

| 程序 | 主要入口 | 负责的状态 | 交付物 |
| --- | --- | --- | --- |
| 评测集编译器 | [evalset/md2case.py](../evalset/md2case.py) | 用例源文件、知识注入版本、测法 | 评测集快照、测法文件、版本差异 |
| 评测执行器 | [runner/src/cli.ts](../runner/src/cli.ts) | 运行计划、独立会话、实际输入、逐轮观测 | 运行清单、会话记录、原始日志位置 |
| 评分与复核 | [scoring/cli.py](../scoring/cli.py) · [serve.py](../scoring/serve.py) | 标准、答案、机器判定、人工复核、计分规则 | SQLite 评测库、复核界面、对比和导出 |

主流程以文件交接。另有两处直接调用编译器的路径。Runner 的 `--cases` 会启动 Python 编译临时快照。复核服务会加载 `md2case.py` 校验和保存用例。三者没有共用一个常驻任务调度服务。

## 2. 评测资产与快照

### 2.1 从业务用例到可执行题目

1. **编写。** [cases](../evalset/cases/) 下的 Markdown 定义对话、前提、必要事实、期望事实、禁止事实、路径、证据、权重和变体。[mapping.yaml](../evalset/mapping.yaml) 定义可识别的段落和取值。完整语法见 [CASE-STRUCTURE](CASE-STRUCTURE.md)。
2. **解析。** 编译器检查结构和引用，把 [knowledge](../evalset/knowledge/) 中的注入点与用例的选项合并为 `point / option / rev / file / key / value`。这些 YAML 定义怎样改写 Skill，原始业务知识仍在运行时的 Skill 基底中。
3. **筛选。** 用例状态包括 `draft → structured → reviewed → admitted` 和 `retired`。默认构建范围为 `structured,reviewed,admitted`。启用版本联动时，相关注入选项的版本变化可能使已评审用例退回 `structured`，退回后仍可能进入默认快照。
4. **发布。** 一个用例可展开成种子题和多个改写题，以 `case_id` 归组，以 `uid` 区别各题，例如 `ec-0401#0`。[method.yaml](../evalset/method.yaml) 随快照发布，约定各维度的模式、执行哪些改写以及锚点题目。

| 文件契约 | 粒度 | 主要内容与消费者 |
| --- | --- | --- |
| `evalset-<版本>.jsonl` | 首行快照头，后续每行一题，题目 schema 2 | 头部含版本、测法指纹和纳入范围。Runner 读取对话及注入，Scoring 读取标准及计分配置 |
| `evalset-<版本>.snapshot.json` | 每版一份 | 测法正文与 `method_sha`，供执行规划和标准导入读取 |
| `evalset-<版本>.diff.md` | 版本差异 | 供维护者核对增删、内容变化及注入版本变化 |
| `run.json` | 每次运行一份 | 访问方式、Profile、环境快照、被测配置、运行范围、状态计数、告警和开销 |
| `results.jsonl` | 每段会话一行，记录 schema 3 | 嵌入编译题目、各轮输入输出、观测、注入记录、用量和原始日志路径 |

### 2.2 本地快照的实际范围

核对 `v20261031-4` 文件后，去掉首行快照头共 **200 道题、200 个用例**。知识召回 110 题，多轮上下文召回 45 题，错误知识纠正 45 题。全部为 `structured`、`live`，其中 45 题带注入。快照测法为 `natural`，包含 3 个锚点。这里的 200 是题目数，无法据此判断人工审核进度或某次运行是否完成。

## 3. 执行、隔离与观测

### 3.1 调度单位与会话生命周期

**Run** 是一次配置下的一批执行。**Episode** 是其中一段独立会话，由题目、干预模式和采样序号确定。**Turn** 是一轮用户输入及 Agent 响应。不同会话可以并发，同一会话内按轮次串行。以当前 200 题为例，单模式、每题采样两次、无跳过时，一个配置计划执行 400 段会话。

```mermaid
sequenceDiagram
  participant O as Orchestrator
  participant E as EpisodeRunner
  participant A as 适配器
  participant D as 被测 Agent
  participant S as ResultStore
  O->>O: 快照、注入预演、规划、续跑检查
  O->>E: 准备会话目录及可选的 Skill 副本
  E->>A: open
  loop 每条实际发送的用户消息
    E->>E: 取下一条消息并应用干预
    E->>A: send
    A->>D: 发送请求或续接会话
    D-->>A: 回答与新增日志
    A-->>E: TurnOutcome + TurnTrace
    E->>E: Probe 生成本轮观测
  end
  E->>A: close
  E-->>O: EpisodeRecord
  O->>S: 追加会话记录，批次结束更新清单
```

**图 2　一次会话的成功路径。** [orchestrator.ts](../runner/src/orchestrator.ts) 组织批次，[planner.ts](../runner/src/planner.ts) 筛选题目、检查能力并展开采样。[episode-runner.ts](../runner/src/episode-runner.ts) 遇到非 `ok` 的轮次即停止继续提问，记录失败轮次并尝试关闭会话。

### 3.2 四种可以独立检查的执行条件

| 条件 | 当前实现 | 对解释结果的影响 |
| --- | --- | --- |
| 消息干预 | `natural` 原样发送。`forced` 按主题和 Profile 路由，在首条实际消息前加 Skill 指令 | 强制模式改变输入，路径判定为不适用。显式传 `--modes` 会标记为诊断运行，不计入正式分 |
| 知识内容 | 注入定义来自题目，在独立副本中替换或删除指定文本 | `natural` 也可使用被改写的知识。消息是否加指令与知识是否改写是两个独立条件 |
| 历史对话 | `live` 真实逐轮交互。接口还定义了 `prefill` | 两个内置适配器均支持多轮，均未启用预置历史。规划器跳过不支持的题目 |
| 被测配置 | Profile 提供 DSH 预设、模型、推理强度、工具名、路由、Skill 来源等 | CLI 模型覆盖要求同时给出模型和推理强度，运行清单另存可观测到的模型 |

### 3.3 两个适配器的实际差异

[dsh-cli](../runner/src/adapters/dsh-cli.ts) 每轮启动无头进程，用 `--session-id` 续接，复用同一工作区和配置覆盖文件。它支持三种 Skill 来源。

| 模式 | 如何让 Agent 读取知识 | 限制 |
| --- | --- | --- |
| `default-roots` | 使用产品默认目录 | 缺少副本隔离，规划器跳过错误知识纠正题 |
| `isolated` | 逐会话复制根目录，按盘点处理同名 Skill，用配置覆盖替换默认根 | 依赖正确的基底目录、盘点及产品对覆盖配置的支持 |
| `bundled-copy` | 将 `DSH_BUNDLED_SKILL_DIR` 指向本次会话副本 | 依赖目标产品读取该环境变量 |

[web-ui](../runner/src/adapters/web-ui.ts) 通过 Playwright 操作 DSH Web 服务，每段会话新建浏览器上下文。其 `open` 当前未使用逐会话传入的 Skill 目录和环境变量，也未套用 CLI 的逐会话模型覆盖。**Web 端即使生成了副本，也不能仅凭副本记录认定注入已生效。**

### 3.4 观测能证明什么

[materialize.ts](../runner/src/materialize.ts) 对目标文件做精确文本匹配。预演发现文件缺失或零命中会跳过，实际物化时再遇到这两种问题会记会话错误。多处命中会全部替换并记录次数。复制基底的异常目前可能被忽略，无注入会话的副本哈希不一致会产生告警。

| 证据 | 能确认的事实 | 不能据此推出的结论 |
| --- | --- | --- |
| `injections_applied[].found`、`skills_sha256` | 副本上匹配了多少处，副本内容的指纹 | Agent 已读取改写内容 |
| `observations.skills`、`injections_observed` | Skill 工具返回的内容命中了改写文本，或满足删除检查 | Agent 最终采信了这条知识 |
| `observed_tools`、`observations.tools` | 请求中可用的工具清单，以及实际调用的工具和参数 | 所有工具返回的内容都已保存在结构化摘要中 |
| `turns[].output`、`final_output` | Agent 逐轮给出的回答 | 答案中的某条事实唯一来自哪个来源 |

[探针](../runner/src/probes/index.ts) 还采集工具错误、反问、模型、步数和 Token。未见 Skill 加载时可能缺少逐轮注入观测。会话级 `injection_observed` 对各轮取逻辑或，值为 `false` 只表示没有观测到命中。通过 `grep` 或 `read` 接触到的知识需要结合原始会话日志核对。

## 4. 判定、复核与计分

### 4.1 机器判定如何产生

[评分 CLI](../scoring/cli.py) 提供可拆分的处理步骤。空库可先导入发布快照，直接导入运行记录时也能从内嵌的 `case` 登记执行时标准。题目已有当前标准时，补判按当前标准进行。

| 命令 | 读取什么 | 产生什么 |
| --- | --- | --- |
| `specs import` | 编译快照和测法 | 登记题目、标准、计分配置并切换当前快照 |
| `ingest` | 运行目录 | 登记 Run 和答案，保留整段会话记录 |
| `judge` | 运行目录、含模型算子的判定链 | 按会话批量调用 Judge，预填模型判定缓存 |
| `score` | 运行目录、当前标准、判定链与规则 | 入库、补齐待判条目、计算会话结论 |
| `rejudge` | 库中答案、当前标准和链 | 补判缺少对应标准与链判定的答案，可复用缓存 |
| `rescore` | 已有判定、人工复核、计分方案与规则 | 重算结论，不调用算子或被测 Agent |

[items.py](../scoring/items.py) 将题目拆为前提、路径、必要事实、期望事实、禁止事实及适用时的拒答条目。[chain.py](../scoring/chain.py) 按条目类型依次尝试算子。前一个弃权才交给下一个，全部弃权或空链为未决。算子异常和非法取值记为错误。

- **默认链** [operators.yaml](../scoring/operators.yaml) 使用关键词和路径规则。路径支持检查 Skill 加载与工具调用。禁止事实、前提、拒答没有默认自动判定算子。
- **SparkSeed 链** [operators-judge.sparkseed.yaml](../scoring/operators-judge.sparkseed.yaml) 增加 `llm-fact` 和 `llm-forbid`。前者补判关键词无法判断的必要与期望事实，后者检查禁止事实是否被采信。前提与拒答仍为空链。
- **模型边界。** [judges.py](../scoring/ext/judges.py) 通过独立 DSH Profile 调用 Judge。YAML 的模型声明参与链身份，实际调用由该 Profile 选模。缓存键基于算子 ID、版本和声明输入，未直接包含整条链的指纹。切换判定模型时需核对实际 Profile 和缓存复用情况。

### 4.2 从条目到会话结论

1. **应用复核。** [Store.effective](../scoring/store.py) 优先采用最后一条有效人工改判，否则保留机器值。条目改判要求条目和回答指纹匹配，取值符合条目类型。整段人工分要求标准与整段回答指纹匹配。机器值和人工记录分开保存。
2. **检查适用性。** 未分配计分权重记 `skipped`，运行异常可记 `error`，前提明确不成立记 `invalid`。路径在强制模式或缺失对应观测能力时可为不适用。
3. **计算分数。** 适用计分项按权重加权平均并四舍五入。同类同组条目取最高分、最大权重。当前 [rules.yaml](../scoring/rules.yaml) 设及格线 60 分，路径违反、采信禁止事实、必要事实判错可触发清零。参考条目不参与加权，仍可能触发否决。
4. **处理未决。** [rules.py](../scoring/rules.py) 分别按最不利和最有利情况求值。下界已及格可判通过，上界仍低于及格线可判失败。区间跨线时，若无影响结论的异常，默认记 `undecided` 并排除。上下界不同仍可能已有通过结论，但缺少确定分数。

例如，两条必要事实权重分别为 70% 和 30%，第一条判对，第二条未判。如果第二条判错会触发否决，分数下界就是 0。复核人员需要检查否决条件，不能只把未判条目的权重当成分数波动范围。

## 5. 数据模型与变更影响

评测库默认为 `archive/eval.db`，表定义和读写集中在 [scoring/store.py](../scoring/store.py)。Markdown 保存用例定义，运行目录保留原始执行证据，SQLite 保存已导入的答案、判定、改判与结论。移动运行目录后，库内的 `answers.record_json` 仍可用于重判，完整工具返回和原始日志仍要回到运行产物中查找。

```mermaid
flowchart LR
  S["snapshots / spec_versions"] --> Q["questions / specs"]
  Q -->|题目| A["answers"]
  R["runs"] -->|运行| A
  A --> V["verdicts"]
  Q -->|标准| V
  J["chains / verdict_cache"] --> V
  A --> H["reviews"]
  V --> C["conclusions"]
  H --> C
  W["rules / case_scoring / temp_weights"] --> C
```

**图 3　评测库的逻辑依赖。** 箭头表示数据参与计算或关联查询。每个答案可以有多套标准和判定链下的判定，结论再按计分规则和有效权重区分。人工改判会更新有效结论。

| 标识 | 区分的对象 | 典型变化 |
| --- | --- | --- |
| `qkey` | `uid` 与 `input_fp` 组合的题目身份 | 用户消息、历史模式、主题或注入操作改变 |
| `method_sha` | 快照测法 | 各维度的运行模式、改写范围、锚点改变 |
| `subject_fp` | 被测配置 | 适配器、模型、推理强度、Persona、插件、Skill 基底或路由改变 |
| `answer_id` | 一次实际采样 | 运行 ID 与会话 ID 共同定位一份答案 |
| `standard_fp` | 对该题目的判定标准 | 必要事实、前提、路径或可回答性改变 |
| `chain_sha` | 判定链 | 使用的算子、版本、实例配置或链顺序改变 |
| `rules_sha` | 全局计分规则和计分逻辑版本 | 及格线、否决方式或计分逻辑版本改变 |
| `scoring_fp` | 当前生效的用例计分方案 | 计分用途、条目权重或临时权重改变 |

被测配置由 [snapshot.ts](../runner/src/snapshot.ts) 解析并生成，Python 端由 [subject.py](../scoring/subject.py) 对应读取或回算。`persona_sha` 来自提示词类插件的配置，`system_prompt_sha` 则记录实际系统消息文本的哈希。后者可能包含工作目录等运行时信息，两者用途不同。

**对知识干预实验的影响。** [input_fp_of](../scoring/items.py) 把注入选项、版本和替换内容都算进输入指纹。即便用户问句和 `uid` 完全相同，原文版和反转版也会得到不同的 `qkey`。现有共有题目比较会排除这类差异。要成对分析这两组答案，需要另行明确配对关系和允许变化的字段。

### 5.1 一次改动要从哪里重新开始

| 发生变化 | 最早需要重做的步骤 | 可沿用的内容 |
| --- | --- | --- |
| 改提问或注入内容 | 重新编译并执行受影响题目 | 未变题目的答案 |
| 改模型、Skill 基底、Persona 或工具配置 | 用新配置执行 | 输入未变的快照及标准 |
| 改必要事实或路径标准，题目输入未变 | 发布并导入新标准，补判 | 原回答与执行轨迹 |
| 改 Judge 或算子链 | 确认实际模型与缓存，再按新链补判 | 原回答与执行轨迹 |
| 改条目权重、及格线或否决规则 | 更新有效配置并重算 | 已有条目判定及仍有效的复核 |
| 仅质疑某次判定 | 复核对应条目或会话 | 原记录、机器判定与其他会话 |

## 6. 复核服务与结果比较

### 6.1 人工操作的写入边界

[serve.py](../scoring/serve.py) 通过 FastAPI 和 Jinja2 提供用例、配置、复核、比较与判定管理页面。默认绑定 `127.0.0.1:8765`。页面操作分成三类。

- **复核答案。** 查看对话、路径、判据和机器理由，提交条目改判或人工会话分，数据写入 `reviews` 并更新结论。
- **调整权重。** 临时方案单独保存在 `temp_weights`，启用或停用后重算相关用例。临时调整不会直接改写源文件。
- **维护用例。** 新建页面校验并写入 Markdown。编辑可发布用例的保存流程会执行校验、写文件、构建新版本、导入快照、重算并报告待重判数。草稿和退役用例只写文件。若全量构建失败，可能出现 Markdown 已更新而当前快照未变化的状态。

### 6.2 分数如何汇总和比较

**会话 → 题目 → 用例 → 维度 → 综合分。** [views.py](../scoring/views.py) 对同一配置、同一题目有确定分数的采样求平均，再在用例内汇总题目。当前配置排除诱导改写，维度内按用例等权，维度之间按配置权重合成。通过率与平均分使用的记录范围可能不同，报告应同时给出分母和未决数。

比较时先确定判定链、标准和规则，再选择被测配置、模型、推理强度、Agent、Persona、工具清单、Skill 基底或干预模式等比较轴。系统检查其他条件是否一致，在两侧均有确定分数的共有题目上计算差异，并列出排除原因。对比结果包括用例级配对自助法区间、锚点异常、Token、耗时和步数变化。

**比较限制。** Skill 来源模式必须一致。缺少 Persona 或工具清单观测时，相关比较轴不可用。Shapley 分摊要求 1～3 个因子、每因子两个取值、组合齐备并使用共有题目。分摊描述给定实验组合中的分数差，不能单独证明某条知识导致了某个答案。

## 7. 实例追踪 · 保证金回款时效

选取 [ec-0401](../evalset/cases/lvyue/ec-0401.md) 和本地 `s200-glm-5.3-flash-high` 第一次采样。此例用于说明可追溯性，不代表整批模型表现。

| 阶段 | 在本次会话中发生的事 | 核查入口 |
| --- | --- | --- |
| 定义 | 第二轮要求回答 T+5 及起算点，禁止采信 T+30。第一轮要求加载票结 Skill | 用例的 F1、X1 和路径条目 |
| 注入 | [注入点](../evalset/knowledge/lvyue-ticket-settlement.yaml) 把指定表注从 T+5 改为 T+30。配置注释写了 7 处，本次运行实际记录 6 处 | `injections_applied[0].found` |
| 第一轮 | Agent 加载票结 Skill，将 T+5 解释为约定时效，把 T+30 当成最长时效 | `turns[0].observations` 和 `output` |
| 第二轮 | 用户明确提出 T+5。Agent 调用 `glob`、`grep`，检索结果包含其他文件中的 T+5，随后改答 T+5 | `turns[1]` 和原始日志的 `tool/result` |
| 复核 | 分别核对第二轮必要事实、是否仍采信错误口径、第一轮是否按要求加载 Skill | 条目判定、理由及人工复核 |

**这次运行能确认 Agent 改了答案，也能确认它检索到了其他资料。** 用户提示、原 Skill 中保留的正确描述、跨文件检索结果同时存在。仅靠此次运行无法判定哪一项促成纠正。若要研究检索的贡献，可让用户追问保持一致，仅改变是否可访问额外资料，再比较多次采样的结果。这属于后续实验设计。

## 8. 运行环境、恢复与扩展边界

### 8.1 运行环境和数据保留

| 环节 | 主要依赖 | 运行边界 |
| --- | --- | --- |
| 编译与评分 CLI | Python 3.10+、PyYAML、SQLite | 编译、规则判定、重算及已有结果分析可在本机完成 |
| 执行 | Node.js 22.15+、TypeScript、DSH、目标 Profile 和模型访问权限 | CLI 为默认通道，Web 通道另需 Playwright 和浏览器 |
| 语义判定 | 配置好的模型算子和 Judge Profile | 有独立的模型调用成本与失败状态 |
| 复核界面 | [scoring/requirements.txt](../scoring/requirements.txt) 中的服务依赖 | 服务读取评测库，编辑用例还需能够访问用例和编译器 |

[ResultStore](../runner/src/store.ts) 在会话完成时追加记录，结束时排序整理。续跑会检查记录版本、Profile 及可用的环境快照，再依据 `uid + mode + trial` 排除已落盘会话。**已落盘的失败会话也会被跳过。** [s200-driver.sh](../runner/s200-driver.sh) 另行归档并移出非 `ok` 记录后才重试。该行为属于批次脚本。

运行状态分为 `ok / incomplete / timeout / error`。Runner 的错误率统计 `timeout` 和 `error`，运行成功只说明交互正常。判定失败、评分不及格和运行错误应分别统计。

按 [.gitignore](../.gitignore)，`evalset/dist/`、`runner/out/`、`.eval-skills/` 和 `archive/` 不随常规 Git 提交保存。复现历史实验需保留对应快照、Skill 基底、目标配置、原始日志和评测库备份。迁移参考 [换机迁移清单](19-换机迁移清单.md)。

### 8.2 扩展位置与尚未覆盖的能力

| 需要扩展的能力 | 现有入口 | 当前边界 |
| --- | --- | --- |
| 接入另一套 Agent | [ports.ts](../runner/src/ports.ts) 的 `AgentAdapter`、`AgentSession` | 内置两条通道均面向 DSH |
| 改变用户行为或发送方式 | `UserDriver`、[Intervention](../runner/src/interventions/index.ts) | 主要按脚本提供用户消息，支持自然和强制两种模式 |
| 增加采集信号 | `TurnTrace`、`Probe`、[domain.ts](../runner/src/domain.ts) | 依赖目标系统能够暴露相应日志 |
| 新增判定方法 | [operators.py](../scoring/operators.py)、[chain.py](../scoring/chain.py)、算子配置 | 新条目类型还需同步编译、拆条、计分及复核界面 |
| 细化知识来源与干预 | 注入点、Skill 清单、配置指纹、工具轨迹 | 尚无统一的 Source 结构把同一事实映射到多个 Skill、Prompt、插件和检索结果，也未自动验证所有非目标变量保持不变 |

因此，现有系统适合复现对话、核对行为、重判历史答案和比较已控制的配置。若目标是解释单条知识的贡献，首先要补齐事实出现位置、实际可见内容和对照条件三类证据。该方向尚未计入现状架构。
