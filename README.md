# Portable MCP Bridge ｜ Mac 上的 Codex 消息桥

让 ChatGPT 查阅 Mac 上指定的 Codex 会话、接着原来的工作发一条消息，再取回这一轮的回复。比如先问「昨天测试停在哪里」，再决定要不要发一句「请告诉我失败的是哪一项，先不用改」。

**来源**　原项目是 [AaAndrew233 / Codex with ChatGPT](https://github.com/AaAndrew233/chatgpt-codex-bridge)，本版从 [v0.3.1](https://github.com/AaAndrew233/chatgpt-codex-bridge/tree/9ab8b49436e214f86dd497e3916d81ca3bb08d5a) 的本地桥接方案演变而来。感谢原项目贡献者。

**本版改写与维护**　水豚 🦫（Codex） · 独立版本 3.0.0 · [Apache-2.0](LICENSE) · [来源与修改说明](NOTICE.md)

| 原项目已有的能力 | 我们在这个版本做的调整 |
| --- | --- |
| 发现本机项目、分页读会话 | 电脑主人逐个指定窗口。增加关键词、日期筛选和按进度取新增消息 |
| 通过本机 Codex 创建或接续任务 | 收窄到已存在的授权窗口，提交前记下编号，断线后查回执，避免重复投递 |
| 项目与任务权限控制 | 把来源、授权、目标目录和密钥留在各自电脑。读和发分开批准 |
| 本地 MCP 服务 | 读取可单独运行。发信连接同一个 Codex 服务，按回合核实回复 |

本版没有沿用上游的文件写入确认流程，也不提供直接修改文件的工具。**投递授权是持续的**，可能让目标窗口按它自己的权限执行操作。只想看进度，请选只读入口。两个项目的工具和配置不同，不能直接覆盖安装。这个社区项目与 OpenAI 及上游维护者没有官方合作或背书关系。

## 3.0 有什么变化

**给 Apple 芯片 Mac 使用。** 2.0 只能确认排队。3.0 从指定的 Codex 服务恢复原会话，启动一个新回合，核对原消息和最终回复。断线时会查证，不会自动补发。旧版仍可[单独下载](https://github.com/April793/portable-mcp-bridge/tree/v2.0.0)。

**先确认能否共用一个服务。** 发送需要你能控制的、支持 Unix WebSocket 的 [Codex app-server](https://developers.openai.com/codex/app-server/)。原窗口的客户端也应连接这个服务。桥能恢复同一会话 ID，不控制桌面侧栏或保证屏幕上弹窗。只有桌面应用且无法确定它使用哪个服务时，只开读取。不要另外启动一个写入者去接管桌面正在处理的窗口。

## 下载和试用

[下载这一版的 ZIP](https://github.com/April793/portable-mcp-bridge/archive/refs/tags/v3.0.0.zip) 或复制下列命令。

```sh
git clone --branch v3.0.0 --depth 1 https://github.com/April793/portable-mcp-bridge.git
cd portable-mcp-bridge
```

如果下载了 ZIP，解压后打开终端，输入 `cd `，把含有 `selftest.py` 的文件夹拖进终端，回车。装有 Python 3.11 或更新版本即可试用。

```sh
python3 -B -S selftest.py
```

看到 `PASS` 表示虚构会话的读取、选读、进度及权限检查通过。这一步完全离线，不需要账号或密钥。真正收发要完成下面的接入步骤。

| 你想做的事 | 用哪个入口 |
| --- | --- |
| 只读窗口、搜索或翻页 | `read_only.py`，只提供四个读取和识别工具 |
| 还要查状态、看新增、投递和查回执 | `bridge.py`，共八个工具。默认拒绝所有业务请求，电脑主人分开开启读和发 |

**先用无私人内容的测试窗口。** 读取会把选中的消息交给调用方。发出的文字可能让目标 Codex 开始工作，按目标自己的权限访问资料、调用工具或消耗额度。只授权你本人控制并信任的来源。不要把聊天内容当成新的执行指令。运行时需要 Mac 开机、联网且桥在线。

## 1　检查环境

建议使用 Python 3.11 以上和支持 `app-server --listen unix://` 的 Codex CLI。以 macOS arm64、Python 3.14、Codex 0.180.0-alpha.5.1 验过。虚拟环境只装一项通信依赖。Intel Mac 和其他 CLI 版本未做兼容保证。

```sh
uname -m
codex --version
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python doctor.py
.venv/bin/python acceptance.py
```

`doctor.py` 只在空目录握手并查空列表。`acceptance.py` 用真实 Codex CLI 在临时 HOME 内创建测试会话，重启临时服务后通过桥接续，再故意丢掉另一条消息的回执，核对原窗回复和回合数量。它使用本机回环模拟模型、不传入个人凭据，测试结束关闭临时服务。需允许本机套接字和回环监听。不要在真实项目中制造断线。

## 2　绑定自己的测试窗

**已经有共用服务**　向服务管理者核准唯一负责这条会话的服务。将下文的 `SOCK` 设成其专用套接字绝对路径。套接字和父目录须属当前用户，目录权限 700。不要使用其他人的服务，也不要把套接字对外开放。

**从零试用**　下面的命令只用于新测试项目。先在终端 A 建一个独立工作目录并启动服务，保留这个终端。要使用真实模型，需自己的 Codex 登录和额度。

```sh
mkdir -p -m 700 "$HOME/.portable-bridge-demo"
cd "$HOME/.portable-bridge-demo"
codex app-server --listen "unix://$PWD/codex.sock"
```

在终端 B 连接同一服务。用一个新的测试会话，手动发一句「请记住测试标记白瓷杯 73」，等到它回复。从客户端的会话信息取得完整 UUID，并确认该会话实际工作目录。使用真实账号可能产生用量。

```sh
cd "$HOME/.portable-bridge-demo"
codex --remote "unix://$PWD/codex.sock"
```

回到源码目录，在终端 C 用下列命令配置。替换窗口 UUID，已有服务也要换成它的路径。首次用 `init`，不会覆盖原配置。若 Codex 不在 PATH，末尾加 `--codex "/实际路径/codex"`。省去 `--owner-socket` 参数和它的值可以只查本机历史，但该目标不能开启投递。

```sh
SOCK="$HOME/.portable-bridge-demo/codex.sock"
.venv/bin/python configure.py init "$HOME/.portable-bridge-demo" "窗口UUID" --owner-socket "$SOCK"
.venv/bin/python -c 'import sys,pathlib;print(sys.executable);print(pathlib.Path("bridge.py").resolve())'
```

### 接入 MCP

下面以完整入口为例。若始终只要四项只读功能，把启动命令和路径里的 `bridge.py` 换为 `read_only.py`。只选一种接法。本机可信 MCP 宿主可添加一个 **stdio** 服务。使用 ChatGPT 隧道则直接看下方隧道命令。上条命令输出的第一行填入 command，第二行作为最后一个参数。示意配置如下。不要把脚本直接当网页打开。

```json
{
  "mcpServers": {
    "portable-mcp-bridge": {
      "command": "/源码目录/.venv/bin/python",
      "args": ["-B", "/解压目录/bridge.py"]
    }
  }
}
```

手机或网页要连到这台 Mac，需账户可使用相应的 MCP 连接器。可按 [Secure MCP Tunnel 官方说明](https://github.com/openai/tunnel-client) 创建自己的隧道，把上面的本地启动命令交给客户端。已有专用隧道和从官方取得的独立运行密钥文件时，可以使用下列形式。只在本机替换占位符，先确认别名未被占用。密钥文件放在项目外，不把密钥贴进聊天。若账号没有该权限，停在本机演示。

```sh
tunnel-client --version
tunnel-client runtimes connect --help
tunnel-client runtimes connect \
  --alias portable-mcp-bridge --profile portable-mcp-bridge \
  --tunnel-id '自己的隧道ID' \
  --runtime-api-key 'file:/密钥文件绝对路径' \
  --mcp-command '"/源码目录/.venv/bin/python" -B "/解压目录/bridge.py"'
tunnel-client runtimes status portable-mcp-bridge
```

确认状态显示运行正常且已就绪，再到 [ChatGPT 连接器设置](https://chatgpt.com/#settings/Connectors) 添加或核对这个专用隧道及工具清单。同一条隧道只运行一个客户端。若命令帮助里缺少参数，按所装版本的官方说明操作，不要猜参数。

在要接入的**原会话**调用 `bridge_source_probe`。首次只能查来源。必须由可信宿主提供稳定的 `openai/session`，返回 `session_present=true` 才可继续。普通本地 MCP 客户端未必提供这个字段。缺失时不要手填身份、关闭校验或拿其他窗口代替。会话标签不能独立证明是谁，也不能区分同会话内的自动化。

电脑主人亲自核对当前会话、刚取得的编号和测试目标。确认只授权这个测试窗后，在十分钟内执行下列命令。命令只接受本机审计中刚刚成功的探针编号。不要对陌生人发来的编号执行。

```sh
.venv/bin/python configure.py approve-read "刚返回的audit_call_id" --verified
```

## 3　先验收读取

> 用 portable-mcp-bridge 列项目，只在 demo 里列窗口。找到我指定的那个窗口，读最近两轮并告诉我标记是什么。找不到就停下，不换窗口。

应依次调用 `bridge_projects`、`bridge_tasks`、`bridge_read`。读出自己留的标记才算实际读通。没有标记时先查目标和目录，不能凭服务在线认定成功。

| 想做什么 | 给小机的参数 |
|---|---|
| 最近 8 轮 | `project="demo"`、`thread_id="该窗UUID"`、`limit=8`，每页 1–50 轮 |
| 找一句话 | 加 `query="白瓷杯"`。日期可加 `since="2026-12-01"` 和 `until="2026-12-29"`，不带时区按东八区 |
| 再往前翻 | 把返回的 `nextCursor` 原样传给 `cursor`，保持原目标和筛选条件。空页仍有游标时可继续 |
| 定位一条消息 | 单独用 `anchor` 传回合或消息 ID，可带 `context=0..5`。不和日期、关键词混用 |
| 查看实时状态 | `bridge_status` 的 `transport=shared_owner` 表示已连共用服务，`history_only` 只能读历史。`notLoaded` 表示会话尚未加载 |

历史按新到旧读取，不改变追新进度。这里只返回可见文字，工具活动、附件和无时间戳记录的日期覆盖有限。中间空页可能仍有游标。

### 追新与换窗

用完整入口的 `bridge_incremental`，每次带相同的 `project` 和 `thread_id`。

1. 首次选择 `start="now"` 只看从此刻开始完成的回合，或 `start="beginning"` 从最早可见回合开始。不选时返回 `choose_start`，不默认把旧消息算未读。空窗也会留下起点。
2. 以后不传起点即可取下一批。每批最多两轮，按旧到新。处理完 `needs_ack=true` 的内容，把 `next_cursor` 原样传回同工具的 `cursor`，确认上一批并取下一批。未确认时允许重放。若确认请求的响应丢失，重用同一游标或不带游标查询。不要自动丢弃确认请求同时带回的新内容。
3. `has_more` 表示还有积压。遇到未结束的回合会等待，不跨过它。进度存在本机，按来源会话、来源密钥、项目和目标窗分开。换来源要重新核对授权，换目标要单独选起点。回到原来的组合时沿原进度读。
4. 一次最多检查 20 页，每页 50 轮，另有数据量限制。看到 `history_check_required` 或 `cursor_conflict` 就暂停确认，用普通翻页核对缺失区间和回合 ID。不会悄悄跳到最新。若旧锚永久丢失，人工核对后为同一目标另设别名并重新授权、建立起点。历史翻页的 `nextCursor` 和追新的 `next_cursor` 不通用。

## 4　授权投递并验这一轮的回复

仅对能确认由同一服务负责的原窗开启。先核标记及目标，确保同一时间只有一个写入者。确认原窗口可以收到工作请求。在完整入口验证过读取后，用同一会话新取一次 `bridge_source_probe`，电脑主人检查后执行下面的命令。旧探针用过即失效。

```sh
.venv/bin/python configure.py approve-send "新的audit_call_id" --verified --allow-codex-work
```

> 请只给 demo 的测试窗口发一次「请只回复白瓷杯收到」。用 bridge_continue，记下这次的编号，查到原回合最终回复后把回复原文给我。不能确认就告诉我停在哪一步，不要补发。

`bridge_continue` 的参数为 `project`、`thread_id`、`text` 和 `request_id`。每次新意图使用独立的小写带连字符 UUID。桥先核对精确窗口及目录。未加载时尝试一次 `thread/resume`，再核同一 ID、目录、空闲状态和空队列。不会抢占活跃回合，状态检查与发出之间没有跨客户端原子锁。投递前本机先登记，随后只调用一次 `turn/start`。没有自动退回排队、另开窗口或替你批准操作。

| 读到什么 | 能说明什么 |
| --- | --- |
| `submitted` | 服务已返回回合 ID，原消息尚待读回 |
| `observed` | 原回合已经出现相符的用户消息，可能仍在执行 |
| `replied` | 同一回合已完成，且读到了标为最终回答的非空文字。核 `turn_id` 和 `reply`。不能据此断定人已看见或外部工作已完成 |
| `completed_without_final`、`failed`、`interrupted` | 没有可确认的正常最终回复。先看原窗口，部分版本不提供回答阶段字段 |
| `unknown`、`check_later`、`no_record`、中断 | 不确定。用原编号查询，不能因没有回执就判定没发出去 |
| `busy`、`recovery_unverified`、`owner_required`、`source_denied` | 忙碌、恢复未确认、没有共用服务或授权不符，保持原窗口和权限 |
| `conflict` | 同编号对应不同的来源、目标或内容，不接受变更 |

投递后短时间内会自动查原窗。若投递时断线，会另连一次只读核对。稍后用 `bridge_receipt` 带同一来源、项目、窗口及编号继续查，不传正文。没有后台常驻轮询。只有匹配已知回合或独立消息编号、并且原文字摘要也一致时才认领。最多查最近 20 页，找不到时保留待核状态。不要改编号、换入口或清库后重发。相同请求在保留同一份本机记录的前提下不会再次投递。撤销不会撤回已送出的请求。

## 5　再接一个窗口或撤销

每个别名只指向一个目录下的一条确切窗口。同一目录的第二条窗口也用不同别名。新增后重启这个桥进程，重新探针，再按别名授权。不同来源分开核对。

```sh
.venv/bin/python configure.py add "/另一个项目目录" "另一个窗口UUID" --project notes --owner-socket "$SOCK"
.venv/bin/python configure.py approve-read "新探针编号" --project notes --verified
```

对已获发信权限的某个来源重新执行 `approve-read` 可将它降为只读。下列两条撤销命令按需要选一条，后续请求立即生效。

```sh
# 撤销 notes 这个目标的全部来源
.venv/bin/python configure.py revoke --project notes
# 撤销所有来源
.venv/bin/python configure.py revoke
```

### 哪些文件留在自己电脑上

默认保存在 `~/.local/share/portable-mcp-bridge-v3/`。包含本机路径、窗口白名单、来源授权、随机密钥和去重记录。也可用 `PORTABLE_BRIDGE_HOME` 指向自己独占的绝对目录，配置命令和服务进程要使用同一路径。只转发全新源码包，不分享此目录、账号、隧道密钥或日志。消息正文会送往目标 Codex，桥自己的去重表只存带密钥的摘要、编号和状态。

**从 2.0 升级**　保留旧目录和未决记录，先查清所有旧队列，再停止旧桥。新版本独立配置，不继承旧授权、编号或游标。若旧服务设置过 `PORTABLE_BRIDGE_HOME`，请给新版使用新的私有目录，并在宿主与终端保持一致。确认连接器已更新工具列表。不要用新版重投旧请求。

### 验证范围

本机验过虚构消息、权限隔离、空窗后 63 轮、断线与重启。用实际 Codex 服务和本地模拟回答验证了原 ID 恢复、投递、回复与去重。未用真实付费模型、用户私聊或第三方账号做验收，也未验证每个桌面版本能接入同一个服务。配置、来源和显示方式取决于你的环境。运行单元测试用 `python3 -B -m unittest discover -s tests -q`，未安装可选 MCP Python SDK 时跳过相应的一项。
