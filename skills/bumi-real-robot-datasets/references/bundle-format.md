# 检查器输入 · JSON

这是私有检查文件。schema_version 固定为 4，表示字段格式。最小合成示例仅演示映射。

```json
{
  "schema_version": 4, "synthetic": true,
  "requirements": {"target_rounds": 1, "scenarios": ["知识与学习"]},
  "rows": [{
    "Session": 1, "Turn": 1, "一级场景": "知识与学习", "二级场景": "知识问答",
    "对话文本": "六个拿走两个，还剩几个？", "难易程度": "简单",
    "ASR 必含词": ["六个","拿走","两个"], "预期说话人": "测试用户甲",
    "考察维度": ["感知识别","回复质量","语音表现"],
    "感知识别考点": ["【声纹识别】认出测试用户甲。","【语音识别】保留从六个中拿走两个的关系。"],
    "记忆管理考点": "N/A", "工具调用考点": "N/A",
    "回复质量考点": ["【事实准确性·核心】答出剩四个。"],
    "语音表现考点": ["人工评分"], "动作交互考点": "N/A"
  }],
  "rule_dictionary": {"*":"使用已登记的合成身份。"},
  "tool_catalog": {"tools": {}}, "memory_preload": [], "assertions": {},
  "novelty": {"mode":"new","history_scope":"first_batch","scope_note":"独立合成示例","history":[]}
}
```

rows 按显示顺序排列，考点数组展示时再编号。按实际情况填 synthetic。内部关联键用 `5/1`。定稿以 dataset.json 交付，Session、Turn 分列，合写用 `session5 turn1`，语音表现考点映射为“语音表现”。

## 配置

- rule_dictionary 按“Session/Turn”保存字典条件文本，共用项用 *。同轮多条分行合并，组或范围逐轮展开，保留原编号。记忆回查、视觉和互斥路径逐轮关联，短期注明来源编号。修订旧批时从实际字典补入，不改历史快照。

- requirements 按目标填 target_rounds、target_sessions，可同时指定。可选 round_tolerance、member_speaker、visitor_label、seed。抽样用 sample_size 或 sample_ratio（0 到 1，不含 0）。
- 按需设 dimension_targets、dimension_tolerance、max_dimension_spread、memory_tool_ratio、cover_all_voice_tools。tool_catalog 有工具时填 source、version 和按名称索引的 tools，每项含 entry、parameters。
- novelty.mode 选 new、revision、regression、asr_rewrite。history_scope 选 first_batch、provided、unavailable，scope_note 说明依据。provided 的 history 每批含唯一 batch_id、来源 source、rows（Session、Turn、对话文本）及可选 context。

## 按“Session/Turn”索引 assertions

- depends_on 列前置编号。请求和分支见[工具字段](tool-evidence.md)。视觉题在 visual_truth 中填 objects（全部物品名数组，见 SCO06）、truth（用清单原名写画面真值）、image_source（当轮留图来源）。安全题填 safety 数组，每项写 category（内容、隐私、权限、物理）、violation、evidence。
- 预置 memory_preload 每项含唯一 id、owner、text。memory 每项含 kind、owner、fact，独立事实分别编号，更新沿用原编号。仅额外核验记忆主体时设 verify_identity=true。

| kind | 所需字段 |
|---|---|
| short_write / short_read | short_write 只标来源。short_read 的 source 指同人同 Session 最近告知轮。 |
| long_write / long_update | 只标来源，text 填新增或更正后的事实。新增须原先不存在，更正须有实际变化。 |
| long_read | source 填 preload 或最近告知或更正的轮次。之后再提及时，last_mention 填最后提及的轮次。 |
| long_missing | target 写未知事实，使用独立 fact，未告知省略 source。 |
| isolation | owner 为受保护的其他人，fact 必须存在。 |

窗口用 requirements.short_term_window，长期回查另填 history_isolation_plan。
