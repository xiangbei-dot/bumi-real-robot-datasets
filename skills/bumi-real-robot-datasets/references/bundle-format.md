# 输入与检查记录格式

bundle是检查器内部的公开中间格式，不是机器人平台导入格式。代理负责把中文表格和规则字典映射到这里；中文考点有内容却无法转换时，标待确认，不能删掉要求凑通过。

顶层字段：

| 字段 | 内容 |
| --- | --- |
| schema_version | 当前为1 |
| synthetic | 是否为合成示例／测试资料；不代表人工已审核 |
| requirements | 本批话术数量、场景、抽样数量、比例、登记身份及短期窗口等 |
| rows | 中文10字段数组，一轮一行，Session/Turn稳定 |
| tool_catalog | 本批已授权工具清单及来源／版本，不能从示例推断实机能力 |
| memory_preload | 已确认的合成初始事实，每条含id、owner、text |
| assertions | 按“Session/Turn”索引的可检查考点与依赖 |

`rows`字段：Session、Turn、一级场景、二级场景、对话文本、难易程度、ASR 必含词、预期说话人、客观考点、主观考点。热词可逐行文本或数组；普通对话客观为空，不填“无需调用”。客观与主观考点从1连续编号。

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

支持JSON Schema的type、enum、properties、required、additionalProperties、数值范围、字符串与数组长度、items、oneOf、anyOf、allOf、not及常见说明字段。未支持关键字（如$ref）一律待确认；不要为了让检查器通过而删除真实契约约束，应使用经验证的适配或补充检查。

记忆断言例：

```json
{
  "memory_preload": [{"id": "drink", "owner": "测试用户甲", "text": "测试用户甲平时喜欢燕麦奶拿铁"}],
  "assertions": {
    "1/1": {"memory": [{"kind": "long_read", "owner": "测试用户甲", "fact": "drink", "source": "preload"}]},
    "2/1": {"memory": [{"kind": "short_write", "owner": "测试用户甲", "fact": "temporary-code"}]},
    "2/2": {"memory": [{"kind": "short_read", "owner": "测试用户甲", "fact": "temporary-code", "source": "2/1"}]}
  }
}
```

kind支持long_read／long_write／long_update／long_delete／short_read／short_write／isolation。长时回查的source指预置或先前写入／更新／删除轮，短时回查指先前short_write轮。完整事实的含义在中文考点和预置中明确；脚本只核对事实ID与主体，不拿“绿色”子串代替完整事实匹配。

告知后的长期回查分别计算同Session、同主体的完整中间轮，至少10轮且不短于已确认窗口。访客轮不计入主身份间隔。是否仍有历史、恢复前缀、意外复述或隔离失败须按方案实测；静态通过只表示设计计数合理。

短期专项的告知与回查须在同一用例且仍处于已确认的滚动窗口内；确定超窗时不能按短期可取回设计。

`depends_on`可列其他轮次ID，须存在且无循环。整例上下文、用例全部轮次的传递依赖及全局需求／清单／预置进入人工通过摘要；修改会使关联通过失效。隐含依赖需由语义复核补全。

语义复核必须使用脚本输出的模板：完成后status=completed，填写reviewer、当前全部reviewed_ids。每项finding包含rule（质量规则ID）、row_id、message、evidence，待确认项status=待确认。三个摘要任何一个变化都须重新复核；模板默认pending，不能当作检查通过结果。
