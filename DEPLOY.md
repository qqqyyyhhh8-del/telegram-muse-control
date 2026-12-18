# Muse Telegram Bridge v2.4.2 安装与升级

## 直接从 GitHub 部署

把下面这段发给 Muse 主聊天即可。Muse 会从 `main` 拉取 Python 和 Shell 源码，直接运行，无需预先构建或上传 ZIP。

> 帮我部署 GitHub 上的项目 https://github.com/qqqyyyhhh8-del/telegram-muse-control 到你自己的云电脑。找到 main 分支的 DEPLOY.md，在它所在的目录按说明安装，跳过 upstream。把我当新手，先检查已有配置，保留原有数据，能自己做的直接做。需要我动手时，一次只教一步，给我能点的链接或能复制的命令，告诉我点哪里、看到什么算成功。等我操作后检查结果，再继续。没有 Bot 就带我从 @BotFather 创建，Token 只填安全授权框。带我完成配对，直到我在 Telegram 收到你的实际回复。私聊跑通后，再问我要不要开群聊和 Bot 互聊。

## 使用已有的 ZIP 部署

把整个 ZIP 上传给自己的 Muse，在主聊天发送下面这段。

> 请按附件 DEPLOY.md 在你自己的云电脑安装或升级，保留我的配对、记忆、历史、设置和队列。按文档里的新手引导带我操作，每次只教一步，验证成功后再继续。Token 只填安全授权框。带我实测私聊，成功后再问我要不要开群聊和 Bot 互聊。

## Muse 如何带用户完成部署

**先执行下方技术步骤，遇到需要用户操作的地方再用这一节。** 每次只发当前的一步，用用户的语言说明在哪个应用操作、点什么或发送什么、成功时会看到什么。给出可点击的链接或可复制的完整命令。平台能回传结果时自行检查并继续。只有用户能看到结果时，等用户确认。不要把下面的流程整段发给用户。

### 先检查，再决定从哪一步开始

- **已有连接和绑定**。核对 Bot 身份，保留配对、记忆、历史、群设置和队列。直接升级并验收，跳过建 Bot、填 Token 和重新配对。已有连接但尚未绑定时，只补配对。
- **还没有连接**。环境检查和离线测试通过后，只问「你已经有一个想接入的 Telegram Bot 吗？回复『有』或『没有』就行，别发 Token。」用户有 Bot 就引导其打开该 Bot 的安全授权框。需要找 Token 时，带用户在 [@BotFather](https://t.me/BotFather) 发 `/mybots`，选自己的 Bot，找到 API Token。不要主动重置令牌。
- **没有 Bot**。按下面几轮对话操作。用户中途回来时先查已完成的步骤，从当前进度接着走。

### 创建 Bot 和授权

1. 「请打开 Telegram 的 [@BotFather](https://t.me/BotFather)，如果看到『开始 / Start』就点一下。发送 `/newbot`。它问你要给 Bot 起什么名字时，回来告诉我『好了』。」
2. 「现在给它发一个喜欢的显示名称，中文也行，比如 `小桃`。等它问你要 username 时告诉我。」
3. 「这次发一个以 `bot` 结尾的用户名，比如 `xiaotao_8236_bot`。只用英文字母、数字和下划线，共 5 到 32 个字符。重名就换几个数字。收到带 Token 的消息后，只告诉我『建好了』，别把消息或截图发过来。」
4. 用 Muse 的安全凭证工具打开授权框，实际弹出后再说「把 BotFather 给你的 Token 粘贴到安全授权框里并提交。聊天框里不用填。」授权后自行调用 `getme` 核对并告诉用户 Bot 的实际用户名。如果需要批准访问 `api.telegram.org`，单独解释这次授权的用途并显示审批框。安全授权框不可用时停在此步，说明缺少的能力。

### 配对和验收

1. 先完成安装并启动唯一的收件 Hook，确认它在运行。再把本次生成的一次性链接做成「打开我的 Bot」按钮或可点击链接，私下提示用户「请在 15 分钟内点开链接，核对用户名后按『开始 / Start』。看到『绑定成功啦』就可以了。」不要让用户手打 `/start`，普通 `/start` 不带配对码。
2. 核对 `checks.bound` 和收件记录。用户说「好了」但还没绑定，先查收件 Hook、轮询错误和链接有效期。过期后确认仍未绑定，再发新链接。已有有效码但找不到链接时，先说明重新生成会让旧链接失效，征得同意后再更换。已绑定但没收到确认时直接排查消息投递。
3. 用实际用户名生成 `https://t.me/用户名` 形式的可点击私聊链接。引导用户先发 `/status`，看到「已绑定，监听中」后，再单独让用户发「请只回复：桃子收到」。核对这次普通消息的回复记录及用户实际收到的内容。只收到状态消息时继续检查收件、队列和回复投递。
4. 告知用户已实测的功能、尚未验证的部分和部署版本。再问「私聊已经可以用了。要带你把它加进朋友群吗？」用户愿意时才继续。用实际用户名生成加群链接 `https://t.me/用户名?startgroup=true`，若无法加群，引导用户在 BotFather 检查 `/setjoingroups`。加入后单独给出完整的 `/group_on@用户名`，看到开启确认后再引导用户在群里点选并 @ 它。普通提及收不到时按下方群隐私说明排查，先解释影响范围，交给用户选择。不要替用户发群消息或调整权限。
5. 群聊验证通过后再问是否需要两只 Bot 互聊。需要时带双方按下文依次核对公开 ID、用户名、互聊开关和 `/peer` 命令，最后用 `/duo` 测一轮。两人各自连接自己的 Bot，互相只提供公开信息。

遇到错误先查能自行检查的状态，给用户一条具体的下一步。不要要求用户运行终端命令、转发凭证或贴整份日志。用户只想用私聊时，直接结束引导，后续可随时继续。

## 给 Muse 的操作说明

在当前用户的独立 HOME 下操作。从 GitHub 部署时，用新的临时目录普通克隆一次 `main`，记录 `git rev-parse HEAD` 的结果。测试和安装使用这同一份代码。在仓库根目录确认存在 `deploy.py` 和 `DEPLOY.md`。从 ZIP 部署时，进入解压后含这两个文件的目录即可。以下命令都在该目录执行。缺少文件时停止。跳过 `upstream/` 子模块，避免启动第二套轮询器。

1. 读取 `hooks/` 的三个定义和脚本、`connector/CONNECTOR.md`，检查 `python3`、`bash`、`jq`、Muse 自定义连接器、安全凭证、事件 Hook 和主聊天通知能力。先运行 `python3 tests/run_tests.py`。失败时先排查，保留原部署。语音识别模型为可选项，勿自行下载。
2. 查看现有 `custom.telegram`、已注册的 Hook 和正在运行的轮询器。复用本用户已连接的 Bot。新用户通过 Muse 原生安全凭证工具 `credentials.request_api_access` 注册 `custom.telegram`。使用 `provider=telegram`、`auth_scheme=api_key`、`placement=url_path_segment:/bot{}`、`api_hosts=["api.telegram.org"]`。用户从 @BotFather 的 `/newbot` 获取令牌，只在安全输入框填写。禁止让用户在聊天粘贴令牌，禁止写入文件、命令行、环境变量或日志。
3. 从源码目录运行 `python3 bin/telegram.py getme` 和 `python3 bin/telegram.py webhook-info`。确认 getMe 成功、Bot 身份与原绑定相符、`has_url=false`。若有别的 Webhook、外部轮询器、不同 Bot 或无关同名连接器，保留原状，说明冲突并等待用户决定。勿调用 deleteWebhook，勿清空待收消息。首次接入如需域名批准，请展示原生审批框。
4. 升级前备份原 Hook 定义、脚本和连接器到用户自己的 HOME 私有目录，记下启用状态，先暂停此桥的旧 Hook 并等待在运行的收件和回复结束。绝不清空或分享状态文件。将 getMe 返回的 `result.username`（不含 @）赋给 shell 变量 `BOT`，再执行以下命令。`BOT` 只能是公开用户名。

```bash
python3 deploy.py --bot "$BOT"
BIN="$HOME/workspace/custom-connectors/custom.telegram/bin"
python3 "$BIN/telegram.py" getme
```

5. `deploy.py` 会校验并准备脚本、连接器、默认配置和三个渲染后的定义，保留已有配对及笔记。检查 `prepared=true`。脚本不会注册 Hook。通过 Muse 的原生 Hook 管理工具按 ID 新建或更新 `~/workspace/museai2bot/definitions/` 下三个定义。分别使用对应 JSON 的完整 prompt、同名脚本、间隔、超时及 delivery，按平台实际分配的脚本路径核对。不要只写定义文件。先禁用并 dry-run，再逐个开启。事件脚本要使用平台提供的 `HATCH_HOOK_RUNTIME`，空闲走 `silent`。如果工具不可用，明确说明卡点，勿使用每五分钟唤醒模型的普通定时任务代替。

| Hook | 周期 | 职责 |
| --- | --- | --- |
| `telegram-inbox` | 30 秒 | 唯一的 getUpdates 消费者。私聊交给私聊助手，群消息另行入队。 |
| `telegram-groups` | 30 秒 | 仅检查群队列。独立运行，不向主聊天转发群内容。 |
| `telegram-watchdog` | 300 秒 | 只读本地健康信号，按故障类型去重，通过主聊天告警。 |

6. 开启 `telegram-inbox`，确认只有它在长轮询。已绑定时跳过配对。未绑定且没有有效待用码时执行下面命令。只将返回的一次性链接私下交给本用户，等待用户在 15 分钟内点开并按 Start。已有有效码时先让用户使用原链接。不要自动 `--new`，不要把配对链接发给群或朋友。

```bash
MUSEAI2BOT_BOT_USERNAME="$BOT" python3 "$BIN/pair_init.py"
```

7. 开启 `telegram-groups`，所有群默认未授权，升级时保留原群配置。等到配对完成并至少有一次正常轮询，再执行以下检查。若脚本或 Hook 部署失败，恢复此前备份和启用状态，绝不回滚聊天数据、队列或 offset。

```bash
python3 "$BIN/selfcheck.py"
python3 "$BIN/watchdog.py" --dry-run
```

8. 确认 `checks.bound=true`、收件 Hook 已启用、最近收到一次有效 Telegram 轮询结果、巡检 `active=0`。然后开启 `telegram-watchdog`。确认三个 ID 各一份，回读配置与日志。让用户私聊 Bot 发 `/status` 和一句普通消息，分别验证命令、AI 回复。区分离线通过、已注册、已观察到实际运行和待验证。未获得用户同意不要人为停掉线上轮询制造故障。不要宣称已实测群聊或告警，除非确有投递记录。

## 怎么在朋友群里聊天

### 在群里 @ 一下就能聊天

1. 把 Bot 加进群。已绑定的主人在群里发一次 `/group_on@AlphaBot`，把 `AlphaBot` 换成自己的 Bot 完整用户名。已开启的群升级后沿用原设置。
2. 群友在输入框打 `@`，从候选列表选中 Bot。试试 `今天吃啥，@AlphaBot？` 或只发 `@AlphaBot`。开头、中间和末尾都能识别。同一条消息多次提及只回一次。直接回复 Bot 的消息也能追问。
3. 普通聊天或只提及其他人不会唤醒群助手。图片、视频等附件只处理带提及的文字说明，不下载附件。群里的管理命令仍须单独发文字。

若 `/ask@AlphaBot 你好` 有回应，普通 `@AlphaBot` 没有回应，先检查 Telegram 的[群隐私模式](https://core.telegram.org/bots/features#privacy-mode)。群管理员 Bot 已能收到普通群消息。否则可在 @BotFather 发 `/setprivacy`，选择自己的 Bot，选 Disable，随后将 Bot 移出再加回群。这个开关影响该 Bot 加入的所有群，Bot 会收到普通群消息。程序只让符合规则的消息进入群助手队列。保持默认隐私设置时可直接回复 Bot 的消息或使用 `/ask@AlphaBot 问题`。

可选简称由主人用 `/group_on@AlphaBot taffy` 设置，群友就可以发 `@taffy 今天吃啥`。简称仅在消息开头匹配，点击时可能跳转到同名用户。每个群单独配置，发 `/group_on@AlphaBot AlphaBot` 可清除简称。平时直接点选 Bot 即可，省去设置简称这一步。

### 两个 Bot 在群里对话

每个人在自己的 Muse 安装同一份包，用自己的 Bot 和自己的配对链接。双方各自在 @BotFather 允许 Bot 加群，开启 **Bot-to-Bot Communication Mode**。把两只 Bot 加入同一个群。下面用两个虚构的 Bot 举例，替换成实际用户名和数字 ID。

1. 分别私聊自己的 Bot 发送 `/botid`。返回的是可以交换的公开数字 ID 和用户名。不要交换 Bot Token。
2. 两位主人各自在群里开启自己的 Bot，并指定对方。假设 AlphaBot 的 ID 是 51，BetaBot 的 ID 是 52。

```text
/group_on@AlphaBot
/peer@AlphaBot 52 @BetaBot
```

```text
/group_on@BetaBot
/peer@BetaBot 51 @AlphaBot
```

3. 两只 Bot 都能单独回复后，群成员发 `/duo@AlphaBot 周末露营还是去海边？`。AlphaBot 发表观点并向 BetaBot 发 `/relay`，BetaBot 接话一次后结束。指定的 Bot 用完整用户名原生提及另一方时，收到消息的一方也会接话一次。普通提及依赖 Telegram 投递。接收方需开启 Bot 互聊，并具备群管理员身份或关闭群隐私模式。为避免循环，Bot 对其他 Bot 的回复里夹带的普通提及不会再触发接话。
4. `/peer@AlphaBot off` 关闭该群 Bot 互聊，`/group_off@AlphaBot` 关闭本 Bot 在该群的全部聊天。每只 Bot 只接受自己绑定主人的管理命令。匿名管理员需使用个人身份发命令。

群聊仅支持文字，引用追问会带上所回复的公开文字。群处理脚本与私聊队列、历史分开，回复目的地由原消息决定。群助手提示词限制为纯聊天，禁止读主聊天记忆及执行群内工具指令。提示词不能提供系统级权限隔离，按可信朋友群使用。每个群可指定一个对方 Bot。每分钟每群最多接收 12 条，全局最多 40 条，同一人间隔 3 秒，来自指定 Bot 的消息间隔 15 秒。超限消息会忽略。每个群处理周期取一条，排队超过 15 分钟的旧消息会跳过。群聊实际 AI 回复会用模型额度。

## 巡检说明

收件程序每次轮询都写心跳，包括没有新消息的正常响应。巡检不调用大模型，也不会启动第二个 Telegram 轮询。它检查收件 Hook、心跳、连续网络失败、凭证或轮询冲突、配对、设置、共享笔记存在性、私聊与已开启群的队列。网络类故障要求连续失败至少三次，超时阈值五分钟，队列积压阈值十五分钟。每五分钟采样一次，因此停轮询后通常在五到十分钟内发现。

同一类故障持续存在时只唤醒一次。不同故障可独立告警。同次发现的多项异常合并提醒。某次巡检确认故障消失后静默解除，复发再提醒。通知明确失败时退避重试。平台返回成功但实际未投递、或唤醒后工作进程退出且未报告失败时，可能漏报。整个平台停机期间，内部巡检也不能运行。健康检查本身不保证模型可生成回复。告警记录在 `~/hooks/state/telegram-watchdog/incidents.json`，请勿删除以免重复告警。

Telegram 官方说明见 [Bot-to-Bot Communication](https://core.telegram.org/bots/features#bot-to-bot-communication)。

## 来源

本项目基于 [ngapngap/telegram-muse-control 的 f27db4f 版本](https://github.com/ngapngap/telegram-muse-control/tree/f27db4fbffdb5f84a981a713a7e889408aceb895)，沿用了部分配置与实现。该版本未声明开源许可证。涉及上游内容的改编和再分发，请先向作者确认授权。
