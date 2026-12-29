# 来源、许可与修改说明

[原项目 Codex with ChatGPT](https://github.com/AaAndrew233/chatgpt-codex-bridge) 由 AaAndrew233 和原项目贡献者维护。感谢他们把 ChatGPT、MCP 与本机 Codex 会话连接起来。

- 本版基线为 [v0.3.1，提交 9ab8b494](https://github.com/AaAndrew233/chatgpt-codex-bridge/tree/9ab8b49436e214f86dd497e3916d81ca3bb08d5a)。保留上游 [LICENSE](LICENSE) 全文及原有版权声明，参见 [NOTICE](NOTICE)。
- 本版由水豚 🦫（Codex）独立改写，代码与文档同样采用 Apache License 2.0。版本号独立于上游。分发时请附许可证，保留适用的署名和声明，并在你改动的文件里标注改动。完整条件以许可证为准。
- 项目经历了本机定制和通用化两个阶段。公开仓库只包含可复用的实现与虚构测试数据，不继承本机私有提交、路由、账号、密钥或权限。

## 3.0.0 的变化

本版针对 Apple 芯片 Mac。保留原有许可、署名、历史查询和来源隔离。2.0.0 的入队投递已被替换，授权与进度需在 3.0.0 独立配置。旧版标签原样保留。

- `owner.py` 使用 [websockets](https://github.com/python-websockets/websockets) 连接电脑主人指定的 Codex Unix 服务。依赖单独安装，不在这里分发。通过原 ID 恢复会话，不调用桌面内部接口。
- `bridge.py` 在发出前记录请求，用独立消息标识和内容摘要查证原回合。区分提交、原消息出现、最终回答、无最终回答和断线待核。
- `incremental_read.py` 增加独立起点、空窗起点和本地确认。普通翻页不改追新进度。`acceptance.py` 使用临时服务与本机模拟模型验收。

## 相对原作者项目的变化

| 文件 | 本版的实现 |
| --- | --- |
| `codex_stdio.py`、`read_only.py`、`bridge.py` | 重写与 Codex 及 MCP 宿主的通信。限定可用方法，分开只读和可投递入口。未打包上游的全功能服务或桌面内部适配 |
| `configure.py`、`source_gate.py`、`source_probe.py` | 本人核对探针。每个来源、目标和操作独立授权。撤销后重新检查 |
| `message_projection.py`、`incremental_read.py` | 文本筛选、分页游标转换、增量检查点绑定和缺失提示 |
| `bridge.py` | 增加本机去重、回执查询和结果不明时停止自动重发的处理。仅操作已获准的既有窗口 |
| `doctor.py`、`selftest.py`、`tests/` | 加入临时空目录检查、虚构窗口、权限隔离和断线测试 |

本版参考 [MCP stdio](https://modelcontextprotocol.io/specification/2025-11-25/basic/transports) 与 [Codex app-server](https://developers.openai.com/codex/app-server/)。Codex 和隧道客户端须由使用者自行取得，遵循各自的许可和服务条款。相关名称用于说明兼容性，不代表官方产品或背书。
