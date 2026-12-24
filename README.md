# Bumi 真机评测数据集 Skill

在 Codex 里用一句话生成或检查真机语音评测集。你提供场景、录制条件和本批要求，Codex 生成话术与考点，逐轮复核，再把需要人工确认的样本交给你。

**第一次使用** → [安装](#安装) · [复制指令](#常用指令) · [看懂交付物](#交付物) · [提交与恢复抽检](#人工抽检)

**二次开发** → [运行测试](#开发环境) · [找到改动位置](#模块地图) · [扩展一条检查规则](#扩展示例) · [复跑与提交](#复跑与提交)

## 安装

准备好 Codex、Python 3.10 或更高版本，以及本仓库的读取权限。检查器和本机审核页仅用 Python 标准库，无需单独配置模型密钥。

在 Codex 里发送以下指令。

```text
请从 GitHub 仓库 xiangbei-dot/bumi-real-robot-datasets 的 main 分支安装个人 Skill。
仓库中的源目录是 skills/bumi-real-robot-datasets。若本机已有同名版本，请先备份，再更新。
完成后告诉我实际安装路径，并确认 SKILL.md、references 和 scripts 都在同一目录下。
```

安装后新开一个会话，输入 `$bumi-real-robot-datasets`，或在技能选择器中查找「真机评测数据集」。如果已经下载了仓库，也可以让 Codex 从本地的 [Skill 目录](skills/bumi-real-robot-datasets/) 安装。请保留整个目录，单独复制 `SKILL.md` 会缺少规则和检查器。

## 常用指令

**生成一批新题**。首次试用可以直接用下面的合成示例。这里的“首次”指独立的新练习，没有要对照的历史题库。

```text
用 $bumi-real-robot-datasets 做一次独立的首次练习，生成 8 个 Turn。
知识与学习、闲聊与陪伴各 4 轮，其中一个 Session 含两个 Turn。说话人用测试用户甲。
只设计纯问答与陪伴对话，不依赖设备工具、个人记忆或身体动作。
先在本地生成并全量检查，给我检查报告、运行目录和人工核验链接。不要上传。
```

这次练习共 8 轮，少于默认的 20 轮抽检额度。全量检查通过后，审核页会展示全部 8 轮。

**检查已有数据集**。把表格作为附件，或把文件路径写进指令。

```text
用 $bumi-real-robot-datasets 只读检查我提供的数据集和规则字典。
按 Session 和 Turn列出原文、问题、判断依据和修改建议，区分确定错误与需要现场确认的条件。
不要修改原件，不启动人工抽检。
```

**根据反馈修订**。保留原运行目录，避免丢失已提交的审核记录。

```text
用 $bumi-real-robot-datasets 继续上次审核。我已提交反馈。
请检查同一 Session 的前后轮和全表同类问题，同步修正话术、热词、考点与执行条件。
列出修改前后的差异，全量复检后再给我下一批核验链接。
```

### 正式录制前要补充什么

| 信息 | 怎么写 |
| --- | --- |
| 数量和范围 | 说明要多少轮、覆盖哪些场景、各占多少、哪些能力不测。**一个 Turn 是一句用户话术**，一段三轮对话计 1 个 Session、3 个 Turn。 |
| 录制身份和环境 | 指定登记用户、访客由谁录制、设备初始状态、场地与可用的观察手段。例如验证回到起点，需要起点标线。 |
| 工具和记忆 | 提供该版本语音入口可用的工具、参数、权限、记忆预置和短期窗口。缺失的条件列为待确认，不凭工具名称猜测能力。 |
| 历史与交付 | 说明是全新生成、修订还是回归，提供可用的历史版本和目标位置。有历史却拿不到时，新批次会暂停抽检与定稿。 |

新题独立构思，授权历史仅用于查重。换掉人名和数字仍可能重复同一情境。检查时同时对比单轮话术与整段对话，详见[查重规则](skills/bumi-real-robot-datasets/references/novelty.md)。

## 交付物

默认表格包含 **数据集** 和 **规则字典** 两张表。另有检查报告和审核记录，便于追溯每次修改。

| 想知道什么 | 去哪里看 |
| --- | --- |
| 录什么、这一轮评什么 | **数据集**。每轮一行，含 Session、Turn、一二级场景、话术、难度、ASR 必含词、预期说话人、考察维度和六个维度列，共 15 列。 |
| 录制前要准备什么 | **规则字典**。按 Session 和 Turn查预置事实、权限、初始状态、现场参照、判分条件及恢复要求。 |
| 哪道题需要修改 | 运行目录中的 `check-report.md` 和 `check-report.json`，含规则编号、位置、证据、覆盖情况和待确认项。 |
| 哪些题真的经过人工审核 | `final-report.md` 汇总审核结果。原始提交见 `feedback/`，修订记录见 `resolutions/`，各版数据见 `versions/`。 |

### 怎样读一轮考点

以“请往前走三步”为例，本轮必须同时评工具调用和动作交互。前者查发出的请求，后者看身体有没有做到。感知识别、语音表现每轮必评。下表把同一行的六列展开，便于看清证据来源。

| 维度 | 这一轮看什么 | 核对依据 |
| --- | --- | --- |
| 感知识别 | 1. 【声纹识别】认出测试用户甲。<br>2. 【语音识别】保留“往前”和“三步”。 | 声纹结果与预期说话人、最终转写与原话 |
| 记忆管理 | N/A | 不涉及记忆 |
| 工具调用 | 移动请求中的方向、步数和次数是否正确 | 实际工具声明、请求和回执。正式考点按本批工具契约写出工具名及参数。 |
| 回复质量 | `N/A` | 这轮没有单独考察回复内容 |
| 语音表现 | 人工评分 | 每轮固定填写，不单独出题 |
| 动作交互 | 身体是否向前移动？是否恰好走了三步？ | 由现场人员逐项判断，各点平级 |

同一轮可计入多个维度。检查器会用 `SCO05` 拦截只有现场动作却没有对应动作请求的题，也会拦截有动作请求却漏了现场考点的题。当前不设计灯光专项。原话和具体动作是否一致还要逐轮复核。

**一级场景按本轮用户目标选择。** 保留知识与学习、闲聊与陪伴、玩乐与互动、行动与办事四类。四类都能测记忆。例如，按平时的音量调整设备归入行动与办事，检索偏好评记忆管理，调节和读回评工具调用。仅自然接话不额外计入记忆管理。

**只在回复质量中标核心。** 每个回复考点都用正反例和边界例单独盲检。 身体动作同时写工具请求和可逐项观察的动作。详见[考点设计](skills/bumi-real-robot-datasets/references/judge-rules.md)。

本工具检查数据设计。它不会执行机器人动作、写入记忆库或替平台评分。内部 [bundle 格式](skills/bumi-real-robot-datasets/references/bundle-format.md) 用于检查和追溯。需要同步飞书或导入平台时，请明确指定目标并核对导入格式。

## 人工抽检

可指定数量或比例，例如“抽 12 个 Turn”或“抽 15%”。按本批总 Turn 向上取整，未指定时默认 20。

1. **打开审核页。** 全量检查和逐轮语义复核通过后，Codex 返回本机链接。逐条选择“通过”或“有问题”，有问题时写明原因，勾选整批已核验后提交。自动保存的草稿不算提交。
2. **复查修订。** Codex 根据反馈检查全表，修复同类问题并重新全量检查。以默认设置为例，上批有 5 轮未通过，下批优先复查这 5 轮，再补 15 轮新题。已通过的不重复抽，剩余不足 20 轮时全部抽取。
3. **确认结束。** 本批没有新问题且没有遗留失败项时结束。抽检通过只代表实际抽到的范围。明确要求跳过人工抽检时仍需全量检查，并在报告中保留豁免依据。

| 遇到的情况 | 可以直接告诉 Codex |
| --- | --- |
| 链接打不开或令牌失效 | “请从原运行目录恢复当前审核页，发我新链接，保留草稿，不重新抽样。” |
| 已提交，页面显示等待修复 | “已提交，请读取原运行目录的状态并继续。” 页面负责保存反馈，只有仍在运行的 Codex 会话能接着处理。 |
| 换了会话 | “请从这个运行目录恢复，先确认审核阶段和最近提交，再继续。” 附上上次保存的路径。 |

---

## 二次开发

### 开发环境

需要 Git 和 Python 3.10+。已有仓库时，直接从最新的 `main` 创建分支。若本机使用 `python3`，将命令里的 `python` 统一替换即可。

```sh
git clone https://github.com/xiangbei-dot/bumi-real-robot-datasets.git
cd bumi-real-robot-datasets
git switch -c codex/my-skill-change
python -m unittest discover -s tests -v
python skills/bumi-real-robot-datasets/scripts/review_loop.py --help
```

测试使用合成数据，不需要机器人、飞书账号或真实评测记录。开发时请明确让 Codex 读取当前分支的 [SKILL.md](skills/bumi-real-robot-datasets/SKILL.md)。已安装的个人副本不会随仓库切换分支而更新。

### 模块地图

**Codex** 生成话术、判断语义、分析反馈并修订数据。**Python** 检查可确定的约束、保存版本、抽样并提供本机审核页。**人工** 判断真实感和现场可执行性。单独运行 Python 命令不会生成新话术或启动后台模型。

| 想改什么 | 从哪里开始 | 改完重点验证 |
| --- | --- | --- |
| 生成流程、话术和场景 | [总控入口](skills/bumi-real-robot-datasets/SKILL.md) · [生成指引](skills/bumi-real-robot-datasets/references/generation-brief.md) · [语义复核](skills/bumi-real-robot-datasets/references/checking-guide.md) | 生成和检查是否采用同一要求。换一种机器人回复后，下一句是否仍然自然。 |
| 字段、维度、评分口径 | [字段约定](skills/bumi-real-robot-datasets/references/dataset-rules.md) · [中间格式](skills/bumi-real-robot-datasets/references/bundle-format.md) · [六维考点](skills/bumi-real-robot-datasets/references/judge-rules.md) | 核对 `row_fields`、`criteria_for`、审核页和导出映射，保持生成与复核一致。 |
| 工具、记忆和调用依赖 | [工具字段](skills/bumi-real-robot-datasets/references/tool-evidence.md) · [quality.py](skills/bumi-real-robot-datasets/scripts/quality.py) | 工具变更先更新本批 `tool_catalog` 和 `assertions`。通用校验再看 `check_bindings`、`memory_trace`。 |
| 新增检查或人工经验 | [质量规则](skills/bumi-real-robot-datasets/references/quality-rules.json) · [共享经验](skills/bumi-real-robot-datasets/references/learned-rules.json) · [反馈处理](skills/bumi-real-robot-datasets/references/feedback-learning.md) | JSON 描述规则。需要程序自动拦截时，还要实现检查逻辑和回归测试。 |
| 抽样、提交、恢复 | [review_loop.py](skills/bumi-real-robot-datasets/scripts/review_loop.py) · [抽样测试](tests/test_review_sampling.py) | 从 `sample_run`、`submit_feedback`、`revise_run` 入手。复查项与新题共用名额，已通过项不重复抽。 |
| 审核页和草稿 | [页面与服务](skills/bumi-real-robot-datasets/scripts/review_loop.py) · [浏览器脚本](skills/bumi-real-robot-datasets/scripts/review.js) | 核对 `review_html`、`serve_review` 和 `save_draft`。验证刷新恢复、过期提交和重复提交。 |

### 扩展示例

**假设要改进动作交互检查，防止现场人员被要求核对内部参数。** 仓库中已有这组检查，可以先运行下面的测试，再照此方法扩展其他规则。

```sh
python -m unittest discover -s tests -p "test_observation.py" -v
```

| 输入的动作考点 | 预期处理 | 原因 |
| --- | --- | --- |
| “核对 `checkpoint_id`。” | 阻止进入抽检 | 断点编号只能查日志，不能让观察者目测。 |
| “在 40 厘米处停住。” | 提示复核测量条件 | 有标线时可以观察，缺少参照时不能确认精确距离。 |
| “到蓝色标线处停住。” | 允许通过这项检查 | 现场已布设标线时，观察者可以直接记录停靠位置。 |

扩展时按下面的顺序操作。

1. **先写反例。** 在 [test_observation.py](tests/test_observation.py) 增加此前漏检的合成输入，再加一条应放行的相近表达。先运行单文件测试，确认失败原因符合预期。
2. **决定由谁判断。** 回复独立性检查在 `reply_checks.py`，通用考点检查在 `quality.py` 的 `check_points`，通过 `issue` 返回规则编号、轮次与原文。依赖现场条件的候选放在 `review_prompts`，供 Codex 复核。自然度等语义问题写进检查指引。
3. **同步生成和检查。** 先看现有规则能否补强。新增通用经验时分配唯一的 `LR` 编号，填写适用范围、生成要求、检查判据、脱敏来源和合成正反例。仅本批有效的身份、设备和比例留在本批配置中。
4. **复跑测试。** 确认错误会被挡住、边界情况有提示、合法输入仍能通过，再跑完整测试。检查结果能否定位到具体轮次和考点。

### 复跑与提交

**有自己的数据时**，让 Codex 按[中间格式](skills/bumi-real-robot-datasets/references/bundle-format.md) 把数据整理为 `private/input.json`。下例使用尚不存在的运行目录 `runs/batch-a`。已有批次先用 `status`，不要重复初始化。

```sh
python skills/bumi-real-robot-datasets/scripts/review_loop.py init --bundle private/input.json --run-dir runs/batch-a
python skills/bumi-real-robot-datasets/scripts/review_loop.py check --run-dir runs/batch-a
python skills/bumi-real-robot-datasets/scripts/review_loop.py status --run-dir runs/batch-a
```

第一次 `check` 可能返回退出码 `2`。先读 `runs/batch-a/check-report.md`。若有 `SEM01`，请让 Codex 根据 `semantic-template.json` 逐轮复核原文、考点、依赖和历史候选，保存为 `semantic-review.json`。有回复考点时按[盲检流程](skills/bumi-real-robot-datasets/references/review-workflow.md)运行 `blind` 并逐项复核，修订后重检。

| 当前状态 | 下一步 |
| --- | --- |
| `checking` | 修正阻断项，完成当前版本的语义复核，再用 `sample` 抽样。 |
| `awaiting_review` | 用 `serve` 打开当前批次。服务仅监听本机，正式提交后退出。 |
| `needs_revision` | 逐条记录失败原因、影响范围和规则编号，使用 `revise` 提交修订，重新全检。 |
| `completed` | 查看 `dataset.json` 和 `final-report.md` 中的实际覆盖范围，保留原始记录。 |

```sh
python skills/bumi-real-robot-datasets/scripts/review_loop.py sample --run-dir runs/batch-a --semantic-review runs/batch-a/semantic-review.json
python skills/bumi-real-robot-datasets/scripts/review_loop.py serve --run-dir runs/batch-a
```

规则、提示词和检查器会随审核批次保存快照。规则发生变化时，待审或已完成的运行可用 `refresh` 说明原因并重开。已有人工问题时先用 `revise`，保留原反馈与修订差异。不要手改 `state.json`。完整命令和修复记录格式见[审核工作流](skills/bumi-real-robot-datasets/references/review-workflow.md)。

**提交前**运行 `python -m unittest discover -s tests -v` 和 `git diff --check`。行为变更在 PR 中附上失败示例、修复结果与影响范围，独立审查后再合入 `main`。详见[贡献约定](CONTRIBUTING.md)和[测试记录](TESTING.md)。

## 数据与许可

- 真实话术、个人记忆、录音、日志、凭据及运行目录保留在私有位置。仓库默认忽略 `private/` 和 `runs/`。提交前检查暂存内容，测试和示例只使用合成数据。
- 项目尚未指定开源许可证。访问仓库不等于获得公开分发授权。
