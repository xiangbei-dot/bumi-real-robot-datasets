# 输入与检查记录格式

bundle是检查器内部的公开中间格式，不是机器人平台导入格式。代理负责把中文表格和规则字典映射到这里；中文考点有内容却无法转换时，标待确认，不能删掉要求凑通过。

顶层字段：

| 字段 | 内容 |
| --- | --- |
| schema_version | 新生成使用2；历史1仍按旧格式检查和展示，不自动迁移 |
| synthetic | 是否为合成示例／测试资料；不代表人工已审核 |
| requirements | 本批话术数量、场景、抽样数量、比例、登记身份及短期窗口等 |
| rows | 中文10字段数组，一轮一行，Session/Turn稳定 |
| tool_catalog | 本批已授权工具清单及来源／版本，不能从示例推断实机能力 |
| memory_preload | 已确认的合成初始事实，每条含id、owner、text |
| assertions | 按“Session/Turn”索引的可检查考点与依赖 |
| novelty | v2必填：生成模式、实际历史对照范围及私有历史快照；见[内容查重格式](novelty.md) |

v2的`rows`字段：Session、Turn、一级场景、二级场景、对话文本、难易程度、ASR 必含词、预期说话人、考察维度、评测考点。同Session各Turn可跨场景和难度，按原顺序相邻排列，不强制按场景全表排序。

`考察维度`为至少一个不重复的五维名称列表。`评测考点`对象须包含五维：选中值为非空考点文本数组，未选值准确为字符串`N/A`。JSON数组不内嵌编号，表格与审核页各自从1展示；表格维度多选换行，考点同一格内分维度组织，不保留主客观分列。

以下为单行的维度字段示例，完整行还需其余8字段：

```json
{
  "考察维度": ["回复质量"],
  "评测考点": {
    "感知理解": "N/A", "工具调用": "N/A",
    "回复质量": ["本Turn要求回答的具体事实或内容要点。"],
    "语音表现": "N/A", "动作交互": "N/A"
  }
}
```

旧数据升级须逐Turn重选维度、重写考点并核对场景和难度，不机械搬运旧列。选择新运行目录或通过revise保留旧版本与编号，不改历史bundle。v1检查成功不代表满足v2要求。

编写热词时直接提取原话连续片段，不把“把房间收拾好了”概括为“收拾房间”。检查器只忽略空白、大小写和全半角；数字、日期的识别等价形式交由目标评分器处理，不在源热词里改写。

```json
{
  "requirements": {
    "target_rounds": 75,
    "round_tolerance": 0,
    "scenarios": ["知识与学习", "闲聊与陪伴", "玩乐与互动", "个性化记忆", "行动与办事"],
    "sample_size": 20,
    "seed": 2026,
    "member_speaker": "测试用户甲",
    "visitor_label": "未登记访客",
    "short_term_window": 12,
    "history_isolation_plan": "录制时核对实际模型输入，排除短期与恢复历史；条件不成立时不宣称长期通过。"
  }
}
```

这只是字段示例，不能当作完整bundle。`memory_tool_ratio`（0—1）、`cover_all_voice_tools`按本批明确要求选填，不继承旧80%等比例。窗口12也是示例值，实际必须核对。纯专项可只填写需要的场景。

覆盖按Turn去重，报告各维`turns`及`ratio`（分母为总Turn数）、最大差距和缺口。用户明确要求时才配置`max_dimension_spread`（五维覆盖数最大差距），或`dimension_targets`（维度到目标Turn数映射）及`dimension_tolerance`（非负计数容差，默认0）。不由代理随意发明阈值；未配置时仍须语义复核均衡性及条件限制，不能只看程序无阻断。

工具项例（**完全虚构，只演示契约格式**）：

```json
{
  "tool_catalog": {
    "source": "synthetic-demo",
    "version": "demo-v1",
    "tools": {
      "demo_set_volume": {
        "entry": "voice",
        "parameters": {
          "type": "object",
          "properties": {"value": {"type": "integer", "minimum": 0, "maximum": 100}},
          "required": ["value"], "additionalProperties": false
        }
      }
    }
  },
  "assertions": {
    "1/1": {"tools": [{"name": "demo_set_volume", "arguments": {"value": 40}}]}
  }
}
```

entry为voice／builtin／internal／app。普通模型调用只允许voice；builtin另写`condition`说明当轮真实声明。内部记忆用memory断言，不伪装tool。`forbidden_tools`须来自真实目录，专门禁调才填写。`tools`数组表达预期顺序；条件与动态结果依赖用`condition`及中文规则完整说明，语义复核核对两者一致。

v2的`tools`、`memory`、`forbidden_tools`是工具调用维度评分断言：只允许用于选中该维度的Turn，选中该维度也须有相应断言。未考察工具调用但执行仍需某能力时，将能力条件写规则字典供语义复核，不追加工具评分。工具和记忆示例仅为片段，完整行还须配合该Turn维度与考点。

支持JSON Schema的type、enum、properties、required、additionalProperties、数值范围、字符串与数组长度、items、oneOf、anyOf、allOf、not及常见说明字段。未支持关键字（如$ref）一律待确认；不要为了让检查器通过而删除真实契约约束，应使用经验证的适配或补充检查。

记忆断言例：

```json
{
  "memory_preload": [{"id": "fact-a", "owner": "测试用户甲", "text": "测试用户甲的本批合成事实A。"}],
  "assertions": {
    "1/1": {"memory": [{"kind": "long_read", "owner": "测试用户甲", "fact": "fact-a", "source": "preload"}]},
    "2/1": {"memory": [{"kind": "short_write", "owner": "测试用户甲", "fact": "temporary-code"}]},
    "2/2": {"memory": [{"kind": "short_read", "owner": "测试用户甲", "fact": "temporary-code", "source": "2/1"}]}
  }
}
```

kind支持long_read／long_write／long_update／long_delete／short_read／short_write／isolation。长时回查的source指预置或先前写入／更新／删除轮，短时回查指先前short_write轮。完整事实的含义在中文考点和预置中明确；脚本只核对事实ID与主体，不拿“绿色”子串代替完整事实匹配。

告知后的长期回查分别计算同Session、同主体的完整中间轮，至少10轮且不短于已确认窗口。访客轮不计入主身份间隔。是否仍有历史、恢复前缀、意外复述或隔离失败须按方案实测；静态通过只表示设计计数合理。

短期专项的告知与回查须在同一用例且仍处于已确认的滚动窗口内；确定超窗时不能按短期可取回设计。

`depends_on`可列其他轮次ID，须存在且无循环。整例上下文、传递依赖及全局需求／清单／预置进入人工记录的内容摘要，用于前后对照和来源追溯。修改后由代理全量复核，不把历史人工通过改成新版本的通过，也不自动将通过项重新抽检。隐含依赖需由语义复核补全。

语义复核必须使用脚本输出的模板：完成后status=completed，填写reviewer、当前全部reviewed_ids。每项finding包含rule（质量规则ID）、row_id、message、evidence，待确认项status=待确认。三个摘要任何一个变化都须重新复核；模板默认pending，不能当作检查通过结果。

v2还须填写模板中的`novelty_review`：覆盖全部Turn、Session和声明的历史批次，对每对文字候选给实际结论及理由。历史快照变化进入数据摘要，使旧记录失效。历史v2升级时在新版本补真实范围，不静默把旧批次标为首次生成。
