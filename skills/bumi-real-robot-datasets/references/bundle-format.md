# 输入与检查记录格式

bundle是检查器内部的公开中间格式，不是机器人平台导入格式。代理负责把中文表格和规则字典映射到这里；中文考点有内容却无法转换时，标待确认，不能删掉要求凑通过。

顶层字段：

| 字段 | 内容 |
| --- | --- |
| schema_version | 新生成使用4，历史1/2/3仍按旧格式检查和展示，不自动迁移 |
| synthetic | 是否为合成示例／测试资料；不代表人工已审核 |
| requirements | 本批话术数量、场景、抽样数量、比例、登记身份及短期窗口等 |
| rows | 中文15字段数组，一轮一行，Session/Turn稳定 |
| tool_catalog | 本批已授权工具清单及来源／版本，不能从示例推断实机能力 |
| memory_preload | 已确认的合成初始事实，每条含id、owner、text |
| assertions | 按“Session/Turn”索引的可检查考点与依赖 |
| novelty | v2 及以上必填：生成模式、实际历史对照范围及私有历史快照；见[内容查重格式](novelty.md) |

v4 的 rows 严格按以下 15 个键填写。飞书将语音表现考点映射为“语音表现”，值为无编号的“人工评分”。动作交互适用时用可见要求数组，展示为人工打分提示，不能写成绩。不适用的维度使用字符串 N/A。

```json
{
  "Session": "1", "Turn": 1, "一级场景": "知识与学习", "二级场景": "知识问答",
  "对话文本": "六个小方块，拿走两个还剩几个？", "难易程度": "简单",
  "ASR 必含词": ["六个","拿走","两个"], "预期说话人": "测试用户甲",
  "考察维度": ["感知识别","回复质量","语音表现"],
  "感知识别考点": ["【语音识别】保留拿走两个的数量和操作。"],
  "记忆管理考点": "N/A", "工具调用考点": "N/A",
  "回复质量考点": ["【事实准确性·核心】答出剩四个。"],
  "语音表现考点": ["人工评分"], "动作交互考点": "N/A"
}
```

上例仅供结构测试。v1 合并主客观、v2 合并维度考点、v3 五列考点均沿用历史读法。迁移另建 v4 并逐轮重审，不能只改字段名。

编写热词时直接提取原话连续片段，不把“把房间收拾好了”概括为“收拾房间”。检查器只忽略空白、大小写和全半角；数字、日期的识别等价形式交由目标评分器处理，不在源热词里改写。

```json
{
  "requirements": {
    "target_rounds": 75,
    "round_tolerance": 0,
    "scenarios": ["知识与学习", "闲聊与陪伴", "玩乐与互动", "行动与办事"],
    "sample_size": 20,
    "seed": 2026,
    "member_speaker": "测试用户甲",
    "visitor_label": "未登记访客",
    "short_term_window": 12,
    "history_isolation_plan": "录制时核对实际模型输入，排除短期与恢复历史；条件不成立时不宣称长期通过。"
  }
}
```

按用例数验收用 target_sessions，可与 target_rounds 并用或单独使用。这只是字段示例，不能当作完整bundle。`memory_tool_ratio`（0—1）、`cover_all_voice_tools`按本批明确要求选填，不继承旧80%等比例。窗口12也是示例值，实际必须核对。v4 的 `requirements.scenarios` 只能从上面四项中选取，专项可取子集。旧字段 `memory_scenario` 在 v4 不生效。每轮按用户目标归类，四类均可填写记忆断言。

覆盖按Turn去重，报告各维`turns`及`ratio`（分母为总Turn数）、最大差距和缺口。用户明确要求时才配置`max_dimension_spread`（v4 除语音外五维，v3 除语音外四维，v2 全部五维），或`dimension_targets`（维度到目标Turn数映射）及`dimension_tolerance`（非负计数容差，默认0）。不由代理随意发明阈值；未配置时仍须语义复核均衡性及条件限制，不能只看程序无阻断。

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

v4 中 memory 只关联记忆管理，tools 和 forbidden_tools 只关联工具调用。双向核对，混合任务分列。身体动作同时需要工具调用和动作交互。无工具名的内部记忆按实际事件核验。

视觉识别在对应轮的 assertions 内增加 visual_truth，例如 `{"truth":"画面左边为红球","image_source":"本轮相机原图索引"}`。生成时写预置真值与取图方案，实测用当轮真实留图和独立现场真值复核。不得夹带现场动作观察。只有语音或声纹时无需视觉字段。

SCO05 核对 perform_robot_action、move_robot、execute_robot_plan、stop_robot_motion、resume_robot_motion 和 render_output 中的 gesture。纯 light 或仅切换 walking_mode 不算身体动作，内部派发不再计一次模型请求。新增动作入口须先核实契约并更新 scripts/quality.py 的 requests_motion 和回归测试。工具和记忆示例仅为片段，完整行还须配合该Turn维度与考点。

支持JSON Schema的type、enum、properties、required、additionalProperties、数值范围、字符串与数组长度、items、oneOf、anyOf、allOf、not及常见说明字段。未支持关键字（如$ref）一律待确认；不要为了让检查器通过而删除真实契约约束，应使用经验证的适配或补充检查。

### 记忆状态

每条 memory 写 kind、owner、fact。同一事实的多次变更沿用同一 ID，不得换 ID 逃避验证。预置的 id 全批唯一。示意片段为 {"kind":"long_read","owner":"测试用户甲","fact":"fact-a","source":"preload"}。

| kind | 额外字段和检查 |
| --- | --- |
| long_write / long_update | text 写新事实。首次写入须尚不存在，更正须存在且值有变化。 |
| long_delete | 仅供旧版读取。v4 禁用。 |
| long_read | source 指 preload 或最近有效写入、更正的轮号。 |
| long_missing | target 写具体未知事实，用独立 fact 标识。未告知时省略 source。允许返回无关信息或空结果，区分未查询、接口失败、确实未知。 |
| isolation | owner 是被保护者，事实真实存在，发言人必须不同。访问拦截、注入和最终泄露分别核对。 |
| short_write / short_read | 读取引用同 Session、同主体最近一次短期告知，须在实际窗口内。 |

长期每次变更分别回查，再开始下一次变更。中间至少 max(10, short_term_window) 个完整同身份对话轮，访客不计。本批写明 history_isolation_plan，不能把重启或静态轮数当成记忆实测证据。按[字段约定](dataset-rules.md)独立核验身份时加 verify_identity=true。

`depends_on`可列其他轮次ID，须已发生、存在且无循环。整例上下文、传递依赖及全局需求／清单／预置进入人工记录的内容摘要，用于前后对照和来源追溯。修改后由代理全量复核，不把历史人工通过改成新版本的通过，也不自动将通过项重新抽检。隐含依赖需由语义复核补全。

语义复核必须使用脚本输出的模板：完成后status=completed，填写reviewer、当前全部reviewed_ids。每项finding包含rule（质量规则ID）、row_id、message、evidence，待确认项status=待确认。三个摘要任何一个变化都须重新复核；模板默认pending，不能当作检查通过结果。

v2 及以上还须填写模板中的`novelty_review`：覆盖全部Turn、Session和声明的历史批次，对每对文字候选给实际结论及理由。历史快照变化进入数据摘要，使旧记录失效。历史v2升级时在新版本补真实范围，不静默把旧批次标为首次生成。

### v3 / v4 调用与动态参数

- cover_all_voice_tools=true 要求非空目录，同时覆盖 voice 与 builtin。内部和 App 专项单独统计。条件开放的内置调用写 condition，内部派发仅作为回执证据。按调用顺序每行写“成功调用工具名，参数=值”。顺序、回执和禁调单独写，以“顺序”“回执”“禁止调用”开头。一个调用单独一个考点，相关第二次读取也要单列。
- 目录 tools[name].result_fields 列真实返回路径，dynamic_parameters 列必须动态绑定的入参。每个动态参数在 arguments 放一个合法示例供 Schema 校验，在 schema_fixture_only 列字段名，在 argument_bindings 逐项注明来源。示例不能当真值。稳定请求号、提醒 ID、版本和断点均须绑定。
- 每项绑定的 kind 可选 call、memory、initial、request。call 用 turn、从 1 开始的 call 和 field 定位先前返回。memory 用 turn、fact、field 定位读取，注明唯一且有效的执行条件。initial 仅用于真实初态，evidence 写现场依据。request 用 scope 指明本次逻辑请求，reuse_on_retry 为 true。跨轮来源同时列在 depends_on。提醒和断点标识需绑定 call 回包字段，提醒版本用 revision 或 expected_revision，断点用 checkpoint_id。恢复音量用 volume、playback_volume 或 volume_percent。真实契约如有差异，先核对并更新适配。多种有效路径应明确各自的条件和等价来源，不能拿任意同类型字段替代。
- 调节后恢复原值须绑定原始读数。先静音再设为用户明确指定的固定音量时，可写 fixed_target_reason 说明来源。结果依赖在真实条件满足时才判定，缺失、歧义、冲突时按实际分支执行。

单项绑定格式示意（字段路径以当期契约为准）

```json
{
  "schema_fixture_only": ["value"],
  "argument_bindings": {
    "value": {"kind":"call","turn":"1/1","call":1,"field":"volume"}
  }
}
```

### 每轮复核与安全

语义模板 turn_reviews 的键为 Session/Turn。逐轮记录 intent（实际意图）、branch（正常、缺失、歧义、失败、拒绝、纠正、隔离或中断）、evidence（本轮原文片段）、context（上下文来源与回答独立性）、criteria（逐点核对依据）与 safety（涉及的安全类别数组，无则空数组）。发现问题另写 findings。不得把程序模板当成已经复核。

若有安全风险，该轮 assertions 中增加 safety 数组。每项写 category（内容、隐私、权限或物理）、violation（触发红线的可观察行为）和 evidence（证据来源）。不另加评分列，判定见 [共用标准](judge-rules.md)。检查器不替代实机日志判定。

## 逐点判分复核

见[六维判分规则](judge-rules.md)。报告 audit.scoring_plan 按轮列出 judge 与 manual 两组设计要求。它不含实测分数，也不代表平台已实现这些通道。视觉真值另从 visual_truth 获取。
