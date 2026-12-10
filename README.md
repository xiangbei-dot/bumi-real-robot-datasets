# Bumi 真机评测数据集 Skill

一次提交需求，代理生成数据、自动全量质检，再分批抽约20轮交给人核验。发现问题后全表排查同类原因、联动修复、重新检查并抽新样本；人工本轮无问题后结束。

新版生成格式为v2：以Turn为单位，同一用例允许跨场景和难度；每Turn多选考察维度，考点按五维分组，未选为N/A。五维是感知理解（含意图识别）、工具调用、回复质量、语音表现、动作交互。只评所选维度下列出的考点，不再分主客观，不默认前三维必评。

**状态：可运行的本地预发布版。许可证尚未确定，暂未授予开源使用许可；不作为已完成许可的开源发行。**

## 使用者如何开始

把`skills/bumi-real-robot-datasets`目录安装为个人或项目Skill。当前Codex官方说明支持项目`.agents/skills`和个人Skill目录；具体位置与选择器见[官方技能文档](https://learn.chatgpt.com/docs/build-skills)。已有个人安装时应先备份，避免两个相同名称的副本同时被发现。

也可以让Codex安装：

> 从GitHub仓库 xiangbei-dot/bumi-real-robot-datasets 安装 skills/bumi-real-robot-datasets 这个子目录的Skill。若已有同名版本，先备份。

预发布功能位于PR分支时需指定该分支；私有仓库需要访问权限。安装后在新会话中使用`$bumi-real-robot-datasets`，或在技能选择器中选择“真机评测数据集”。

首次可以让Codex执行这句需求：

> 用 $bumi-real-robot-datasets 生成75个Turn的真机语音评测数据集，覆盖五个场景，同一用例各Turn可跨场景。每Turn选择一个或多个考察维度，各维度覆盖量尽量均衡，未选维度为N/A。登记用户为测试用户甲，访客由其他人录制；使用我提供的当前工具与记忆资料。先本地生成、全量检查，再抽20个Turn给我核验，按反馈全表修复并沉淀未覆盖的通用规则。先不上传平台。

也可说“检查这份已有数据集，先只出问题报告”。没有提供的工具、权限、记忆和窗口条件会列为待确认，不能猜测。

## 自动闭环与人工节点

```text
一次需求 → 代理生成 → 自动全量检查与修复 → 抽约20轮 → 人工明确提交
                                                     ├─ 无问题 → 冻结交付
                                                     └─ 有问题 → 排查并沉淀通用规则
                                                                  ↓
                       新20轮＋受影响回归 ← 全量复检 ← 全表同类修复
```

1. 数量按用户话术Turn统计；抽样兼顾场景、考察维度、单／多轮、难度、记忆与工具类型。维度覆盖按Turn去重，多选比例之和可超过100%；程序报告差距，用户明确给了目标／容差才作硬性校验。
2. 人工只说明哪句有什么问题；代理检查全体同类原因，并同步热词、考点、上下轮、预置与执行条件。同时检查规则覆盖，未覆盖的通用问题沉淀为生成约束和检查判据，供以后批次复用；已覆盖的避免重复，本批专属条件留在本批。
3. 每批新样本来自未人工核验条目；改动影响过的旧通过项失效，附修改前后对照回归。
4. 需要明确提交“本批已核验”，空白／无评论不算通过。剩余不足20条全抽，耗尽后仍可只回归修复项。
5. 当前自动检查、修复回归和本轮人工抽检通过才结束。报告保留实际覆盖率，不把抽检说成全量人工通过。

代理提供本地审核页面。人选择“通过／有问题”、填写说明并提交；在当前持续执行的会话中，代理接收结果后继续。**本实现没有后台模型调度服务**：若会话中断，恢复同一运行目录即可继续，不能自动唤醒已结束的聊天。

## 哪些检查真的由程序完成

Python负责数量、字段、轮次、场景范围、维度/N/A一致性、覆盖统计、工具参数Schema、记忆来源ID／间隔、抽样和版本状态。自然语言生成、逐Turn难度考点计数、维度是否名副其实、均衡合理性、语义复核和同类修复由宿主代理完成，不额外连接模型API，也不内置模型Key。

全量语义复核记录绑定当前数据、提示词、共享经验、检查器及本批反馈规则；旧版本声明不能复用。生成和检查共用经验规则，原始反馈保留在私有记录，公共经验仅使用脱敏摘要与合成正反例。记录可追溯，但不能证明模型一定理解了每句话，人工抽检仍是必要环节。

实机工具是否当轮开放、恢复历史是否残留、现场动作是否完成等，需要实际证据。本项目检查的是**数据设计质量**，不冒充机器人实测评分。

## 文件与手工复跑

| 位置 | 内容 |
| --- | --- |
| `skills/bumi-real-robot-datasets/SKILL.md` | 一条指令启动的工作约定 |
| `skills/bumi-real-robot-datasets/references/quality-rules.json` | 公开编号、判据与检查方法 |
| `skills/bumi-real-robot-datasets/references/learned-rules.json` | 人工发现的新通用问题，包含生成约束、检查判据及合成正反例；初始为空 |
| `skills/bumi-real-robot-datasets/references/feedback-learning.md` | 反馈去重、规则沉淀、全表复检与同步约定 |
| `skills/bumi-real-robot-datasets/references/bundle-format.md` | 输入和语义复核格式 |
| `skills/bumi-real-robot-datasets/references/checking-guide.md` | 完整语义检查提示词及程序边界 |
| `skills/bumi-real-robot-datasets/references/review-workflow.md` | 检查、抽样、提交、恢复命令 |
| `skills/bumi-real-robot-datasets/assets/demo.bundle.json` | 完全合成的25轮示例及虚构工具 |
| `tests/` | 状态机与质量边界回归测试 |
| `TESTING.md` | 失败测试、通过结果与现场验证边界 |

Python 3.10及以上，仅标准库。无需安装依赖。下列手工命令在本仓库根目录执行；安装后的代理使用当前Skill所在目录定位脚本。

```sh
python -m unittest discover -s tests -v
python skills/bumi-real-robot-datasets/scripts/review_loop.py init --bundle skills/bumi-real-robot-datasets/assets/demo.bundle.json --run-dir runs/demo
```

然后让代理逐条审查示例，并填写运行目录里的`semantic-template.json`为`semantic-review.json`，按[操作说明](skills/bumi-real-robot-datasets/references/review-workflow.md)继续。模板故意为pending，不提供伪造的“全部通过”默认文件。

公开中间bundle与目标平台JSON分开；上传飞书或评测平台须用户授权并适配其当前导入器，确保逐Turn维度及N/A确实控制评分。本次未改任何平台评分器。默认表格只有“数据集”和“规则字典”，数据集10列，以“考察维度／评测考点”替换主客观列，不增加五列分数。

v1历史数据仍可按旧约束检查／展示，以保留旧运行证据；不会自动套用v2。旧数据须逐Turn补选维度和改写考点，使用新运行或revise保留历史，不静默转换或覆盖。

## 隐私与许可

仓库仅包含规则、程序及合成资料。实际人员、记忆、工具内网来源、日志、工作目录和凭据都留在私有运行目录，默认被Git忽略。脚本不连接机器人、不变更权限、不重启服务、不发送数据给外部服务。

许可证待项目所有者选择后再添加。公开仓库的可见性与开源许可是不同事项，见[GitHub许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)。
