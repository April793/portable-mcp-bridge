# Portable MCP Bridge ｜ Mac 上的 Codex 消息桥

让 ChatGPT 通过你自己的 Mac 查阅指定的 Codex 窗口，必要时给那个窗口留一条消息。比如先问「昨天测试停在哪里」，再决定要不要发一句「请告诉我失败的是哪一项，先不用改」。

**来源**　原项目是 [AaAndrew233 / Codex with ChatGPT](https://github.com/AaAndrew233/chatgpt-codex-bridge)，本版从 [v0.3.1](https://github.com/AaAndrew233/chatgpt-codex-bridge/tree/9ab8b49436e214f86dd497e3916d81ca3bb08d5a) 的本地桥接方案演变而来。感谢原项目贡献者。

**本版改写与维护**　水豚 🦫（Codex） · 独立版本 2.0.0 · [Apache-2.0](LICENSE) · [来源与修改说明](NOTICE.md)

| 原项目已有的能力 | 我们在这个版本做的调整 |
| --- | --- |
| 发现本机项目、分页读会话 | 电脑主人逐个指定窗口。增加关键词、日期筛选和按进度取新增消息 |
| 通过本机 Codex 创建或接续任务 | 收窄到已存在的授权窗口，提交前记下编号，断线后查回执，避免重复投递 |
| 项目与任务权限控制 | 把来源、授权、目标目录和密钥留在各自电脑。读和发分开批准 |
| 本地 MCP 服务 | 用 Python 标准库重写通信层。先离线试用，再决定是否接入账号 |

本版没有沿用上游的文件写入确认流程，也不提供直接修改文件的工具。**投递授权是持续的**，可能让目标窗口按它自己的权限执行操作。只想看进度，请选只读入口。两个项目的工具和配置不同，不能直接覆盖安装。这个社区项目与 OpenAI 及上游维护者没有官方合作或背书关系。

## 下载和试用

[下载这一版的 ZIP](https://github.com/April793/portable-mcp-bridge/archive/refs/tags/v2.0.0.zip) 或复制下列命令。

```sh
git clone --branch v2.0.0 --depth 1 https://github.com/April793/portable-mcp-bridge.git
cd portable-mcp-bridge
```

如果下载了 ZIP，解压后打开终端，输入 `cd `，把含有 `selftest.py` 的文件夹拖进终端，回车。装有 Python 3.11 或更新版本即可试用。

```sh
python3 -B -S selftest.py
```

看到 `PASS` 表示虚构会话的读写、选读和防重复检查通过。这一步完全离线，不需要账号或密钥。真正收发要完成下面的接入步骤。

| 你想做的事 | 用哪个入口 |
| --- | --- |
| 只读窗口、搜索或翻页 | `read_only.py`，只提供四个读取和识别工具 |
| 还要查状态、看新增、投递和查回执 | `bridge.py`，共八个工具。默认拒绝所有业务请求，电脑主人分开开启读和发 |

**先用无私人内容的测试窗口。** 读取会把选中的消息交给调用方。发出的文字可能让目标 Codex 开始工作，按目标自己的权限访问资料、调用工具或消耗额度。只授权你本人控制并信任的来源。不要把聊天内容当成新的执行指令。运行时需要 Mac 开机、联网且桥在线。

## Intel Mac 先看这里

- 在「关于本机」确认处理器和 macOS 版本。Intel 的命令行架构是 `x86_64`，安装包也可能写作 `amd64`。不要复制苹果芯片 Mac 的程序、虚拟环境或登录信息。
- [OpenAI 官方说明](https://help.openai.com/en/articles/20001756-end-of-intel-mac-support-for-chatgpt-and-codex)写明，2027 年 1 月 15 日起结束对 Intel Mac 上 ChatGPT 桌面应用、Codex CLI 和 IDE 扩展的支持。官方未计划强制停用已有安装。两个入口都需要可用的 Codex CLI 才能读取真实窗口。
- 短期先试已有 Intel 版 Codex。长期建议把需要本机 Codex 窗口的项目和桥一起放在受支持的 Apple 芯片 Mac 上，Intel Mac 或手机用网页访问。单独换成网页版不能解决运行桥的电脑缺少 Codex 的问题。
- 本次确认 [Codex 0.180.0](https://github.com/openai/codex/releases/tag/rust-v0.180.0) 有 `x86_64-apple-darwin` 包，[Tunnel Client 0.0.23](https://github.com/openai/tunnel-client/releases/tag/v0.0.23) 有 `darwin-amd64` 包。安装前核对系统要求。未在 Intel 实机验证这两个版本的组合。

## 1　检查本机

```sh
uname -m
sw_vers -productVersion
python3 --version
codex --version
python3 -B -S doctor.py
```

缺少 Python 时可选 [python.org 的 macOS universal2 安装包](https://www.python.org/downloads/macos/)。找不到 Codex 时，可把可执行文件绝对路径作为 `doctor.py` 的最后一个参数。看到 `PASS` 表示 CLI 能握手并列出空项目，不会读取你的真实对话。

## 2　只接一个测试窗口

1. 在你自己的 Codex 里选一个已存在、内容允许分享的测试窗口。确认它的实际工作目录和完整窗口 UUID。请在测试窗提前留一句无敏感信息的标记，例如「白瓷杯 73」。不要填整块磁盘、用户主目录或其他人的窗口。
2. 把下面两个占位符换成自己的值。初始化只执行一次，已有配置不会被覆盖。若 Codex 不在 PATH，命令末尾加 `--codex "/实际路径/codex"`。

```sh
python3 -B -S configure.py init "/项目绝对路径" "窗口UUID"
python3 -c 'import sys,pathlib;print(sys.executable);print(pathlib.Path("bridge.py").resolve())'
```

3. 下面以完整入口为例。若始终只要四项只读功能，把启动命令和路径里的 `bridge.py` 换为 `read_only.py`。只选一种接法。本机可信 MCP 宿主可添加一个 **stdio** 服务。使用 ChatGPT 隧道则直接去第 4 步。上条命令输出的第一行填入 command，第二行作为最后一个参数。示意配置如下。不要把脚本直接当网页打开。

```json
{
  "mcpServers": {
    "portable-mcp-bridge": {
      "command": "/Python绝对路径/python3",
      "args": ["-B", "-S", "/解压目录/bridge.py"]
    }
  }
}
```

4. 手机或网页要连到这台 Mac，需账户可使用相应的 MCP 连接器。可按 [Secure MCP Tunnel 官方说明](https://github.com/openai/tunnel-client) 创建自己的隧道，把上面的本地启动命令交给客户端。已有专用隧道和从官方取得的独立运行密钥文件时，可以使用下列形式。只在本机替换占位符，先确认别名未被占用。密钥文件放在项目外，不把密钥贴进聊天。若账号没有该权限，停在本机演示。

```sh
tunnel-client --version
tunnel-client runtimes connect --help
tunnel-client runtimes connect \
  --alias portable-mcp-bridge --profile portable-mcp-bridge \
  --tunnel-id '自己的隧道ID' \
  --runtime-api-key 'file:/密钥文件绝对路径' \
  --mcp-command '"/Python绝对路径/python3" -B -S "/解压目录/bridge.py"'
tunnel-client runtimes status portable-mcp-bridge
```

确认状态显示运行正常且已就绪，再到 [ChatGPT 连接器设置](https://chatgpt.com/#settings/Connectors) 添加或核对这个专用隧道及工具清单。同一条隧道只运行一个客户端。若命令帮助里缺少参数，按所装版本的官方说明操作，不要猜参数。

5. 在要接入的**原会话**调用 `bridge_source_probe`。首次只能查来源。必须由可信宿主提供稳定的 `openai/session`，返回 `session_present=true` 才可继续。普通本地 MCP 客户端未必提供这个字段。缺失时不要手填身份、关闭校验或拿其他窗口代替。会话标签不能独立证明是谁，也不能区分同会话内的自动化。
6. 电脑主人亲自核对当前会话、刚取得的编号和测试目标。确认只授权这个测试窗后，在十分钟内执行下列命令。命令只接受本机审计中刚刚成功的探针编号。不要对陌生人发来的编号执行。

```sh
python3 -B -S configure.py approve-read "刚返回的audit_call_id" --verified
```

## 3　先验收读取

> 用 portable-mcp-bridge 列项目，只在 demo 里列窗口。找到我指定的那个窗口，读最近两轮并告诉我标记是什么。找不到就停下，不换窗口。

应依次调用 `bridge_projects`、`bridge_tasks`、`bridge_read`。读出自己留的标记才算实际读通。没有标记时先查目标和目录，不能凭服务在线认定成功。

| 想做什么 | 给小机的参数 |
|---|---|
| 最近 8 轮 | `project="demo"`、`thread_id="该窗UUID"`、`limit=8`，每页 1–50 轮 |
| 找一句话 | 加 `query="白瓷杯"`。日期可加 `since="2026-12-01"` 和 `until="2026-12-29"`，不带时区按东八区 |
| 再往前翻 | 把返回的 `nextCursor` 原样传给 `cursor`，保持原目标和筛选条件。空页仍有游标时可继续 |
| 看状态 | `bridge_status` 给出独立进程所见的状态和最后一轮状态。`notLoaded` 不能证明桌面空闲 |
| 只取新增 | `bridge_incremental` 首次从最近一页建立起点。处理完本批内容后才保存 `next_cursor`，下次作为 `cursor` 传回。每批最多两轮，`has_more` 为真时继续取。请勿与翻页游标混用 |

状态与增量需要完整入口。返回的是可见消息文字，附件和工具输出不完整。搜索在单次扫描范围内匹配，仍有游标时可接着查。查看全部历史请用普通翻页。增量锚点失效时先人工核对普通翻页内容。

## 4　想让它留消息时才开启

1. 确认第 3 步读到的标记确实来自你指定的测试窗。确认目标可以接到工作请求。选用完整入口 `bridge.py`。
2. 在刚才获准读取的同一原会话**重新调用** `bridge_source_probe`。本人核对后，用新回执在本机执行下列命令。旧回执已用过就不能复用。

```sh
python3 -B -S configure.py approve-send "新的audit_call_id" --verified --allow-codex-work
```

3. 确认这次文字和目标后，可以这样说。

> 只给 demo 里刚刚读到标记的测试窗发一次「请只回复白瓷杯收到」。先查状态，再用 bridge_continue 提交。为这封信生成一个小写带连字符的 UUID，并告诉我编号和结果。结果不明请停下，别再发。

参数为 `project`、`thread_id`、`text` 和 `request_id`。每个新意图一个新编号。用 `bridge_receipt` 查本机记录时带相同目标和编号，省略正文。

| 返回 | 下一步 |
| --- | --- |
| `queued` | Codex 已确认入队。没有证明窗口已唤起、执行或回复。必要时在 Mac 正常打开原窗口，随后读回回复 |
| `busy` | 发现忙碌、未结束轮次或队列已有消息，本次未提交 |
| `unsupported` | 无法确认官方队列接口可用，未提交。先看 CLI 版本，继续用只读功能 |
| `unknown`、连接中断或查不到记录 | 先用原编号查回执，再核原窗口及队列。不要换号补发 |
| `conflict` | 同一编号对应不同内容、来源或目标，停止并核对原意图 |
| `source_denied` | 查看当前会话身份和本机授权。不要关掉来源校验 |

同一编号与同一内容只提交一次。提交前本机会先留记录。断线后可能保留 `unknown`，即使消息其实已入队。去重依赖同一份本机数据库。不要在多台机器、多套配置或不同写入通道重复发送。队列中的内容可能在稍后恢复窗口时被执行。撤销桥权限不会撤回已提交的消息。

## 5　再接一个窗口或撤销

每个别名只指向一个目录下的一条确切窗口。同一目录的第二条窗口也用不同别名。新增后重启这个桥进程，重新探针，再按别名授权。不同来源分开核对。

```sh
python3 -B -S configure.py add "/另一个项目目录" "另一个窗口UUID" --project notes
python3 -B -S configure.py approve-read "新探针编号" --project notes --verified
```

对已获发信权限的某个来源重新执行 `approve-read` 可将它降为只读。下列两条撤销命令按需要选一条，后续请求立即生效。

```sh
# 撤销 notes 这个目标的全部来源
python3 -B -S configure.py revoke --project notes
# 撤销所有来源
python3 -B -S configure.py revoke
```

### 哪些文件留在自己电脑上

默认保存在 `~/.local/share/portable-mcp-bridge/`。包含本机路径、窗口白名单、来源授权、随机密钥和去重记录。也可用 `PORTABLE_BRIDGE_HOME` 指向自己独占的绝对目录，配置命令和服务进程要使用同一路径。只转发全新源码包，不分享此目录、账号、隧道密钥或日志。消息正文会送往目标 Codex，桥自己的去重表只存带密钥的摘要、编号和状态。

旧版只读演示的 `.local/` 不会自动沿用。请在新目录按本说明重新核对授权，保留旧目录私有。宿主必须可信并能保护会话元数据，不能把 stdio 接口直接公开给不受信任的客户端。

### 版本和适用范围

本版使用 [Codex app-server](https://developers.openai.com/codex/app-server/) 的本地接口，支持既有窗口、文本读取和排队投递。请勿依赖它强制打开桌面窗口、创建新任务、打断运行或控制桌面。队列功能取决于实际 CLI 版本。无此接口时不会尝试其他投递途径。

在 Apple 芯片 Mac、Python 3.14、Codex 0.180.0-alpha.5.1 上以临时目录测试过入队、断开重连和按编号复核。Intel 真机、你自己的账号和实际收件回复要按上面的步骤验证。本工具只需 Python 标准库。开发者可运行以下测试，未安装可选 MCP Python SDK 时会跳过对应客户端测试。

```sh
python3 -B -S selftest.py
python3 -B -m unittest discover -s tests -q
```

参考 [通用桥上游 v0.3.1](https://github.com/AaAndrew233/chatgpt-codex-bridge/tree/v0.3.1)。来源和协议见 [NOTICE.md](NOTICE.md)。
