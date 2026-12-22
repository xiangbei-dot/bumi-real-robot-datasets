# 工具字段

仅按已确认的清单填入 tools。每项含 name、arguments。voice 可直接使用，builtin 写明 condition，internal 与 app 不列为语音请求。parameters 为真实 JSON Schema，无法验证的约束留待确认。

- 调用从 1 编号。先决请求在前，同名请求按出现次序对应考点。编号本身不限定执行顺序。明确先后时用 `tool_order: [[1,2]]`，相应考点用“顺序”开头并按序列出两个工具名。多步计划指定内部顺序时在调用上设 `ordered_steps: true`，另写一条“顺序”开头的步骤要求，直接写动作名。回执、禁调分别以“回执”“禁止调用”开头，禁调工具另列 forbidden_tools。
- 互斥路径在本轮 assertions 下列 paths。每项含 condition，按编号选 tools、memory、forbidden_tools。省略某列表示该列全部共用，空数组表示本路径不含此项。示例 `[{"condition":"目标唯一","tools":[1,2]},{"condition":"目标不明","tools":[1]}]`。
- 动态字段列入清单 dynamic_parameters。arguments 中的合法示例值只供格式检查。schema_fixture_only 列字段名，argument_bindings 按名绑定真实来源。例 `{"value":{"kind":"call","turn":"1/1","call":1,"field":"volume"}}`。

| kind | 来源要求 |
|---|---|
| call | turn、call、field 指向先前调用的 result_fields。提醒 ID、revision、checkpoint_id 绑定对应结果。 |
| memory | turn、fact、field 指向有效读取，调用 condition 写明唯一有效条件。 |
| initial | evidence 写明初态依据。恢复原音量用原始读数，静音后改指定值写 fixed_target_reason。 |
| request | request_id 绑定单次逻辑请求的 scope，reuse_on_retry 为 true。 |

跨 Turn 来源列入 depends_on。同轮参数依赖自动计一次顺序，无需重复声明。
