# 自动质检与人工抽检操作

普通使用者只需向代理发一句需求。下面命令由代理自动执行；程序与规则公开，便于自行复跑。Python 3.10及以上，无第三方依赖。

以当前加载的`SKILL.md`所在目录为Skill根目录；以下`<SKILL_DIR>`必须替换成它的真实绝对路径，不能假定用户工作区含本仓库布局。把生成的bundle放到私有工作位置，运行目录也保持私有，不放入Git。

```sh
python "<SKILL_DIR>/scripts/review_loop.py" init --bundle input.json --run-dir runs/batch-a
python "<SKILL_DIR>/scripts/review_loop.py" check --run-dir runs/batch-a
```

第一次检查会标记SEM01待确认。代理按`checking-guide.md`读取共享经验及全部Turn、上下文和关联材料，再填写`semantic-review.json`，不能只把模板改成完成。核对逐Turn维度／N/A与覆盖报告，不沿用v1同例同场景、前三维默认必评或主客观分列约束。填写当前数据／提示词／检查器／本批反馈摘要、实际复核者、全部已读ID及问题原文证据。

v2初始化前还须写入真实的`novelty`模式、历史范围及私有快照。检查同时生成文字候选；按[内容新颖性](novelty.md)全量对照历史与本批，填写`novelty_review`及候选判定，查出的语义重复也进入findings。缺历史时保留限制说明，不宣称完成跨批次去重。此门禁完成后才允许sample。

```sh
python "<SKILL_DIR>/scripts/review_loop.py" sample --run-dir runs/batch-a --semantic-review runs/batch-a/semantic-review.json
python "<SKILL_DIR>/scripts/review_loop.py" serve --run-dir runs/batch-a
```

`sample`仅在自动检查无阻断项且全量语义复核记录对应当前版本时成功。服务只监听127.0.0.1，输出本地URL。代理把URL交给用户，在当前会话等待服务完成：人工页面逐条选择、填写问题并勾选本批完成后提交，服务退出并输出阶段。不要模拟人工意见，也不要把没有评论当通过。

有问题时阶段变为`needs_revision`。代理根据人工反馈归纳**本批检查规则**，逐句检查所有同类问题，修复整例相关字段。同时按[反馈沉淀](feedback-learning.md)检查现有规则，未覆盖的通用问题写入共享经验，已有规则按需补强，本批专属条件不写成通用要求。新bundle保留已审ID，记录修复说明：

```json
{
  "batch_id": "batch-001",
  "inspected_ids": ["1/1", "2/1"],
  "rules": [{"description": "本批新增的同类问题检查规则", "evidence": "人工原反馈及代表原句"}],
  "summary": "实际检查范围、同类修复；规则覆盖判断、规则ID或位置、新增或补强文件及同步结果"
}
```

`inspected_ids`须列当前全部轮次，上面仅演示格式。检查器记录全量排查声明，但不能证明代理真正理解了所有语言内容，人工抽检依然必要。

```sh
python "<SKILL_DIR>/scripts/review_loop.py" revise --run-dir runs/batch-a --bundle revised.json --resolution resolution.json
python "<SKILL_DIR>/scripts/review_loop.py" semantic-template --run-dir runs/batch-a
```

新版本需要重新全量语义复核，再运行`sample`与`serve`。自动初检阶段尚未人工抽样时，也可`revise`修正自动发现的问题，无需`resolution`。

## 状态与证据

`checking → awaiting_review → completed`，或`awaiting_review → needs_revision → checking`。

- `versions/`：不可静默覆盖的历次bundle。
- `batches/`：每批新样本与回归项，附数据及规则摘要。
- `feedback/`：明确提交的人工判断。
- `resolutions/`：本批新增规则和全量修复记录。
- `semantic-reviews/`：绑定版本的语义复核声明与证据。
- `rule-snapshots/`：按摘要保存每批实际使用的规则、提示词（含默认入口）及检查器内容；更新后仍保留旧版供对照。
- `check-report.md`：全量检查结论与待确认项。
- `final-report.md`：实际人工覆盖与交付结论。

旧人工通过绑定整例内容和全局前置的摘要；相同用例、被引用来源或全局资料变化会使相关通过项失效。每批新样本不重复抽取，回归项单列并附修改前后对照。规则／工具／预置变化的影响范围须在语义复核中再次确认。

每次只接受当前批次、当前数据和当前规则的完整提交。抽样前核对语义声明、检查报告、规则快照与当前版本一致；过程中发生更新则终止并重新复核，不混用新旧判据。升级前没有内容快照的旧批次只保留原摘要，不能声称已还原旧规则。剩余不足20条时全抽；没有新条目仍有修复项时只做回归。人工本轮无问题时可结束，不要求每条都被人工看过，报告按实际覆盖率表述。

## 外部表格

检查器、提示词或共享经验更新使旧批次规则摘要失效时，保留旧版本、反馈和抽样证据。已有人工问题先通过revise修复全表并按新规则重审；待审或已完成阶段执行：

```sh
python "<SKILL_DIR>/scripts/review_loop.py" refresh --run-dir runs/batch-a --reason "规则或提示词更新，按新版本重审"
```

`refresh`只处理规则摘要变化，不可用来跳过人工问题修复。已见条目全部回归，重新全量语义复核再抽样；旧批次不能提交。不手改state或删除旧审核证据。已完成运行重开后，旧final-report只代表历史版本，当前状态以state和新报告为准。

飞书继续保留“数据集”和“规则字典”，不增加机器人打分列。代理把当前授权表格读成bundle，保留样式并核对版本；人工页面是本地审核入口。若改用飞书批注收集反馈，代理必须在用户明确完成本批后，把实际人工意见转换为相同反馈格式，不能因无批注自行提交。

脚本不实现飞书登录／持续事件订阅，也不提供后台模型服务。宿主会话中断后可查看`status`恢复；恢复已存在批次不重新抽样。
