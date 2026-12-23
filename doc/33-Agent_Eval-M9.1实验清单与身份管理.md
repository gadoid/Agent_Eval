# M9.1 实验清单与身份管理

[工程化复盘](32-Agent_Eval-M1至M8架构复盘与工程化评估.md) · [清单契约](../experiments/manifest.py) · [模板适配器](../experiments/preview.py) · [回归测试](../tests/test_experiment_manifest.py)

**同一试次的两组可以沿用相同的 episode_id，前提是分配独立的 run_id。** M8 默认 4 对生成 8 个样本，只有 4 个不同的旧会话编号，组合后得到 8 个不同的答案编号。本阶段只在内存中预分配标识，输出均为不可执行预览。

## 1. 生成清单

在项目根目录运行。第一条使用 M2 的三组演示，第二条使用 M8 的四对示例。第三条可读取从 M8 页面导出的 JSON，文件名替换为实际路径。

```powershell
python -B -m experiments --example scope
python -B -m experiments --example followup
python -B -m experiments --plan .\my-preview.json
```

需要项目 Python 依赖。M8 另需 Node 和编译快照 evalset/dist/evalset-v20261031-4.jsonl。程序只向标准输出写入 UTF-8 JSON，不需要模型配置。M2 支持原始演示预览，不接受仍有未审核来源的 10 题候选计划。M8 接受指定 ec-0401 版本的 ExperimentPreview，讨论文件和 CalibrationDraft 需先走 M8 设计步骤。

## 2. 清单的身份约束

| 层次 | 生成规则 | 作用 |
| --- | --- | --- |
| plan_id | 按原模板重编译核对整个预览 | 保留原计划身份，拒绝擅自变更组别、顺序和编号 |
| pair_id、sample_id | 按原计划顺序透传 | 三组设计保留 A、B、C，追问设计保留 control、candidate |
| qkey、standard_fp | M2 取重编译结果，M8 从有效用例分别计算 | 两侧输入不同，同题评分标准一致 |
| attempt_id | 计划、样本与正整数尝试号共同生成 | 默认首次为 1，同一次重建可复现 |
| run_id | exp- 加尝试摘要的前 32 个十六进制字符 | 每次尝试独立，清单内检查重复 |
| episode_id、answer_id | 延续 uid、natural、trial 的会话编号，复用评分库的 run_id/episode_id 规则 | 兼容已有编号，不改变普通评测 |
| manifest_id | 覆盖整份清单的内容摘要 | 变更某个尝试号只影响该行的尝试身份和清单摘要 |

M8 依据历史用例指纹验证整行数据，用深拷贝保留首轮、注入与评分定义，只更新实验组第二轮用户消息。生成清单不会把回答、模型凭据或完整评测内容写入结果。计划指纹只用于检查一致性，不能代替审批和执行授权。

## 3. 重试与恢复

以下示例只把第一个样本的尝试号改为 2，其他行保持不变。

```powershell
$plan = python -B -m experiments --example followup | ConvertFrom-Json
$sample = $plan.samples[0].sample_id
python -B -m experiments --example followup --retry "$sample=2"
```

每次预览都从原计划开始，可重复指定多个不同样本的 --retry。参数没有持久化，不能用于判断上次是否成功。对同一批已声明尝试再次预览会得到相同答案编号。后续执行入口必须根据持久化索引区分恢复、显式重试和新一批次，不能把重新生成清单当成新批次运行。

## 4. 验收范围

`python -B -m pytest -q tests/test_experiment_manifest.py` 覆盖两类模板、单侧重试、输入隔离、重编译防漂移和 Runner 编号兼容。需要本机编译评测集和已构建的 Runner 才能完成全部检查。

当前由适配器复用 doc 目录下的 M2、M8 编译器，统一入口位于 experiments 包。后续 M9.2 应先使用假适配器模拟完成一侧后中断，验证按样本恢复、失败尝试独立归档和已有答案保护。执行、正式入库和真实效果验证均尚未发生。
