# 本地操作 · Python 3.10+

用 Skill 下的 scripts/review_loop.py 执行下表命令，每次加 `--run-dir 私有运行目录`。新批次使用新目录。脚本只负责检查和审核记录。

| 阶段 | 命令与操作 |
|---|---|
| 初始化 | `init --bundle input.json`，然后 `check`。首次 SEM01、NOV02 表示缺少语义及查重记录。 |
| 全检 | `semantic-template` 生成 semantic-template.json，复制到 semantic-review.json 后据实填写。运行 `check --semantic-review 审核文件路径`，查看 check-report.md。 |
| 抽检 | `sample --semantic-review 审核文件路径` 后 `serve`。提供本机链接并等待。正式提交后服务退出。 |
| 修订 | `revise --bundle revised.json --resolution 修复记录路径` 后重做全检。首次抽样前修正无需 resolution。 |
| 恢复 | `status` 查状态。待审时重新 serve 恢复草稿，需修订时先处理反馈。仅规则变化时用 `refresh --reason 原因`，保留原记录。会话中断后需恢复代理，脚本不会自行唤起模型。 |
| 明确免审 | `finalize --semantic-review 审核文件路径 --skip-human-review --reason 用户依据`。不伪造人工通过。 |

## 语义记录

保留模板摘要。填 status=completed、reviewer、全量 reviewed_ids 和 findings。每项问题写 rule、row_id、message、evidence，例如 `{"rule":"MEM03","row_id":"2/1","message":"偏好与预置不符","evidence":"预置雨声，考点写海浪声"}`。turn_reviews 按[全检表](checking-guide.md)逐轮写依据，不能只填“通过”。evidence 摘录本轮原文。branch 选正常、缺失、歧义、失败、拒绝、纠正、隔离或中断。safety、visual_objects 为类别和物品数组。

coverage 用原话连续片段对应“维度名+格内序号”，如 `{"你说‘早安’":["感知识别2","回复质量1"]}`。覆盖全部考点，固定声纹和语音表现除外。复核字段只留在本地。

novelty_review 填 reviewed_ids、reviewed_sessions、reviewed_history_batches。candidate_decisions 每对填 verdict 和 reason。不同题 distinct，重复 duplicate，仅批内 Turn 对照可用 contrast， 另填 variable 和 expected（按候选两侧顺序写两条不同预期）。非全新任务明确授权复用才填 authorized_reuse 和 authorization。

## 人工反馈修复记录

填 batch_id、全量 inspected_ids、rules（适用规则 description、反馈依据 evidence）、summary。repairs 按每个失败编号写 cause、scope（含自身的受影响编号数组）、rule（已登记编号）。原行不变须填 unchanged_reason。沿用已有规则，保留审核证据。
