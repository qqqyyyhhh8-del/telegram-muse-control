# museai2bot

在 Muse 云电脑上运行自己的 Telegram Bot。支持私聊、群聊 @ 提及、双 Bot 接话和每五分钟一次的静默巡检。同一故障持续期间只提醒一次。

## 让 Muse 带你安装

把下面这段发给 Muse 主聊天。已有部署可以用同一段话升级。

> 帮我部署 GitHub 上的项目 https://github.com/qqqyyyhhh8-del/telegram-muse-control 到你自己的云电脑。找到 main 分支的 DEPLOY.md，在它所在的目录按说明安装，跳过 upstream。把我当新手，先检查已有配置，保留原有数据，能自己做的直接做。需要我动手时，一次只教一步，给我能点的链接或能复制的命令，告诉我点哪里、看到什么算成功。等我操作后检查结果，再继续。没有 Bot 就带我从 @BotFather 创建，Token 只填安全授权框。带我完成配对，直到我在 Telegram 收到你的实际回复。私聊跑通后，再问我要不要开群聊和 Bot 互聊。

[复制纯文本提示词](Muse一键部署提示词.txt) · [安装与群聊](DEPLOY.md) · [运行说明](docs/README.md) · [恢复与回滚](docs/RECOVERY.md)

## 项目结构

| 位置 | 用途 |
| --- | --- |
| `deploy.py` | 准备连接器和三个事件 Hook，注册由 Muse 完成 |
| `bin/` | Telegram 收发、配对、队列、群聊和巡检 |
| `connector/`、`hooks/` | Muse 连接器配置和事件脚本 |
| `tests/`、`tools/` | 离线测试和源码包校验 |
| `upstream/` | 上游仓库的固定版本引用，仅供查阅 |

## 本地验证

使用 Python 3.12、Bash 和 jq，在 Linux 仓库根目录执行。测试使用临时 HOME 和模拟 Telegram 消息，无需提供 Bot Token。

```bash
python3 tests/run_tests.py
```

从已提交的代码生成仅包含部署文件的 ZIP 时，运行以下命令。

```bash
git archive --format=zip --prefix=Muse-Telegram-v2.4.2/ --output=Muse-Telegram-v2.4.2.zip HEAD -- bin connector docs hooks tests deploy.py DEPLOY.md Muse一键部署提示词.txt shared-notes.template.md
```

## 上游与授权

本仓库 fork 自 [ngapngap/telegram-muse-control](https://github.com/ngapngap/telegram-muse-control)。`upstream/` 通过 Git 子模块引用[原始提交 f27db4f](https://github.com/ngapngap/telegram-muse-control/tree/f27db4fbffdb5f84a981a713a7e889408aceb895)。普通克隆即可安装和测试。需要对照原项目时再运行 `git submodule update --init -- upstream`。

当前版本沿用了上游的连接器配置和部分实现。上述提交没有声明开源许可证。涉及上游内容的改编和再分发，请先向原作者确认授权。参见 [GitHub 的仓库许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)。
