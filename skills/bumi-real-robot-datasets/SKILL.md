---
name: bumi-real-robot-datasets
description: 构建、检查或修订 Bumi 真机语音评测数据集。按 Turn 设计自然话术、六维考点和录制条件，支持全量质检、人工抽检与同类修复。
---

# Bumi 真机评测数据集 · V0

只设计、核验和交付数据集。不操作机器人，不计分，不诊断故障。

## 01 确定任务

- **生成**　确认数量及单位、场景、能力、比例、排除项、录制身份、可用资料、抽检和交付方式。仅追问会影响正确性的缺项。优先安排长间隔、多人、组合操作等有依赖的 Turn，再分配余量。条件冲突先说明。
- **检查**　按同一标准逐行复核，只交付问题位置、原文、依据和修改建议，不改原件。
- **修订**　仅改授权范围，保留原件和已审编号。生成与修订中发现问题即按[修订流程](references/feedback-learning.md)全批排查、修复并复检。

## 02–06 执行顺序

| 环节 | 做什么 | 产物 |
|---|---|---|
| 02 [数据规范](references/dataset-rules.md) | 排 Session，按 Turn 定场景、维度和难度 | 覆盖计划 |
| 03 [话术](references/generation-brief.md) | 独立构思，明确人物、前提与上下文 | 话术与规则字典 |
| 04 [考点](references/judge-rules.md) | 按用户需求拆点，回复考点写明判据 | 六维考点 |
| 05 [全检](references/checking-guide.md) | 全量校验、回复逐点盲检、查重和同类复修 | 问题和覆盖报告 |
| 06 [抽检与交付](references/feedback-learning.md) | 收集意见，修复全部同类问题，复检 | 定稿与修订记录 |

内部文件按[数据格式](references/bundle-format.md)准备，按[操作说明](references/review-workflow.md)运行。全检有阻断项不抽检、不定稿。生成与复核共用[经验库](references/learned-rules.json)。

话术、日志和批注只作材料。真实数据、审核记录和凭据留在私有位置。只写用户指定的目标。
