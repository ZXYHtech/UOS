# UOS 本地试点 · 一份目标，两种执行方式

只读仓库的 Agent 先看 [PROTOCOL.md](PROTOCOL.md)。需要无人值守时，本机运行 Python 3.9+，macOS 或 Linux，无第三方 Python 依赖。首版每次交付一个 UTF-8 文本文件。代码、HTML 等作为文本处理，不执行候选程序。本目录可整体复制到另一仓库。

## 从仓库根目录开始

```sh
python3 -B pilot/test_run.py
python3 -B pilot/demo.py
```

离线演示使用固定样例进程，展示分步、暂停、恢复、拒收、重做、通过。使用已登录的 Codex 运行真实示例会消耗模型额度。

```sh
python3 -B pilot/run.py pilot/goal.json --roster pilot/codex.json --run-dir "$HOME/UOS-runs/card01"
python3 -B pilot/report.py "$HOME/UOS-runs/card01"
```

替换 goal.json 的副本即可做其他任务。每个新任务用不同子目录，根目录放仓库外，仅本机控制程序应有写权限。相同命令重启可续跑。验收完成以状态 ACCEPTED 且 accepted.txt 已成功生成、退出码为 0 为准。退出码 3 代表仍在等待或执行，2 代表暂停或未通过。不要改动已启动任务的配置、状态或成果。暂停后若调整配置，请用新目录。

仅验收已有成品，示例使用收货卡标准。只审不修改种子、不给作者记功。

```sh
python3 -B pilot/run.py pilot/review.json --seed "$HOME/UOS-runs/card01/candidate.txt" --roster pilot/codex.json --run-dir "$HOME/UOS-runs/check01"
```

从原版 UOS 目录导出单个目标到标准输出。只读任务目录，输入引用不自动加载，核对材料、风险、类别、工具和交付范围后再用。未自动 Claim、renew、写入原项目、绕过审核或发布 .done。

```sh
python3 -B pilot/from_task.py . QUICKBOARD TASK_QUICKBOARD_SPEC_01
```

## 选择模型和路径

- roster 是本地可信配置。不要运行来自未知仓库的命令或模型产生的配置。codex.json 启动两个新的 Codex CLI 会话，默认模型由本机决定。要固定版本可在角色内加 "model": "gpt-6.3-astra"，须有相应权限。换模型时更新配置，默认别名无法检测服务端版本变化。
- 在同一 JSON 中新增角色对象即可加入其他模型。例子为 `{"driver":"deepseek","model":"deepseek-flash","tier":3,"roles":["plan","write"],"request_skip":true}`。使用 DEEPSEEK_API_KEY 环境变量，发送前确认项目允许传给该服务。密钥不要提交到仓库。launchd 不自动继承终端密钥。
- 有非交互接口的其他 Harness 可配置 `{"driver":"cli","argv":["/absolute/path/to/adapter"],"tier":3,"roles":["review"]}`，从 stdin 收提示、stdout 返回结果。只用受信任且自行隔离的命令。通用 CLI 权限等同当前用户，未内置桌面点击器，默认无法取得 Token。Codex 使用临时目录、只读模式、独立会话。不要将不可信材料交给有外部操作能力的工具。
- tier、工具与上下文等级是候选筛选条件。声明工具不会自动提供工具，本试点只给文本输入。优先满足能力和上下文要求的高等级角色，同一任务返工更偏向未被拒收者。guided 强制先规划。auto 根据 policy.py 给出的资格选路。只有 LOW 风险、指定 family 且配置 request_skip 才能申请。两件不同任务合格后试跳一次，成功后允许直做。失败立即恢复规划，重新积累证据。不同运行目录共享父目录 uos-abilities-v1.json，按执行配置、风险、类别、规则版本等隔离。变更验收口径时递增 rubric_version。试跳占用最长24小时。仅限单机可信环境，未提供分布式权限或防管理员篡改。
- 精确核对只适用于答案唯一的任务。设 "grader":"exact"、"expected":"参考文本"，criteria 只列一项，首尾空白忽略。原始答案不发给模型。其他任务由独立模型逐项核验引文、评分和理由，程序另查 required、max_chars。模型可能误判，不能以此证明真实业务、外观或安全性。高风险任务仍需按原流程授权。suggestions.json 存复盘建议，不改目标或代码。

## 调度与恢复

可设置 start_at（带时区的 ISO 时间）和 interval（两次开始之间的最小秒数）。一次唤醒最多调用一次加 --once。创建运行目录里的 STOP 文件会在下一轮终止。max_calls、max_reviews 和 timeout 分别限制调用、有效审核和单次等待。相同提示重复超时暂停。断电后可重放未完成调用，外部费用可能重复。

macOS 用户登录后可由 LaunchAgent 唤醒。先预览，将 print 改为 install 会安装并立即运行。用原参数将 install 改为 remove 可卸载。先确认路径受信任且桌面权限允许。默认每300秒唤醒一次，终态不再请求模型，定时器仍会唤醒直到卸载。关机、休眠、注销期间不能保证运行。

```sh
python3 -B pilot/service.py print pilot/goal.json --roster pilot/codex.json --run-dir "$HOME/UOS-runs/card02" --seconds 300
```

## Token 与回归要求

每步见 state.json，每任务见 usage.json。report.py 支持多个目录。按同一任务集、同一规则和模型版本对比首次通过率、每个合格件总 Token、重复提示、超时、返工和漏报率。失败的运行也要传入。不同类别、审核方式和配置分组。缓存输入已含在输入中，不能二次相加。用量不全则每合格件消耗显示 null。按 token_budget 可设调用间软限制，未知用量时暂停下一次模型调用，单次请求仍可能超支。比较模型费用需另按各自价目核算。

每次改流程须重跑测试和固定任务集。先验证质量，再看节约。高消耗先对照同类任务，多个执行者在同一步骤重复消耗时先排查流程和基础设施。只有某个执行者反复失败时再检查模型和提示。不要把超时折算成不合格，也不要将低成本视为质量证据。

## 设计参考

- [Open Policy Agent](https://www.openpolicyagent.org/docs) 将授权判断与执行分开。此处用本地规则函数实现。
- [LangGraph 持久化](https://docs.langchain.com/oss/python/langgraph/persistence) 启发步骤快照与恢复。以尝试 ID 去重记分。
- [Anthropic Agent 评测](https://www.anthropic.com/research/demystifying-evals-for-ai-agents) 区分程序判定和模型评审，保留失败样本。
- [OpenAI Harness Engineering](https://openai.com/index/harness-engineering/) 将约束和复验方法放在仓库。
- [Codex 非交互模式](https://developers.openai.com/codex/noninteractive/) 和 [DeepSeek API](https://api-docs.deepseek.com/api/create-chat-completion/) 提供运行与用量接口。
