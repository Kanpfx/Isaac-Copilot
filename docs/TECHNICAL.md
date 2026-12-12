# 技术介绍

[返回项目主页](../README.md)

## 整体架构

撒一把是面向 Windows 的以撒助手。游戏内 Mod 提供当前一局的状态，本地后端结合游戏快照和 Wiki 知识库向模型提供上下文，桌面界面流式展示回答。后端支持在线模型和本地模型服务。

```mermaid
flowchart LR
    UI["React · assistant-ui"] <-->|Tauri IPC| Host["Tauri 2 · Rust"]
    Host <-->|本机 HTTP / SSE| Backend["FastAPI · Pydantic AI Slim"]
    Backend <-->|文件消息| Game["Lua Bridge Mod"]
    Backend <-->|模型 API| Model["在线或本地模型"]
    Backend -->|读写| User[("会话与偏好 · SQLite")]
    Backend -->|检索| Wiki[("Wiki 知识库 · SQLite FTS5")]
```

| 模块 | 技术选型 | 职责 |
| --- | --- | --- |
| [桌面界面](../frontend/src/) | React、TypeScript、Vite、assistant-ui | 聊天交互、流式渲染和游戏状态展示 |
| [Windows 宿主](../frontend/src-tauri/src/) | Tauri 2、Rust、系统 WebView2 | 原生窗口、IPC、快捷键和后端进程管理 |
| [本地后端](../backend/src/issac_backend/) | Python、FastAPI、Uvicorn、Pydantic AI Slim | 对话编排、工具调用和模型接入 |
| [游戏桥接](../bridge/isaac-agent-bridge/) | Lua Mod | 采集游戏快照并响应后端请求 |

## 桌面宿主与流式问答

React 界面运行在 Tauri 管理的系统 WebView2 中。Rust 宿主负责 Windows 原生能力，并管理 Python 后端的启动、健康检查和退出。后端监听回环地址，宿主使用启动时生成的令牌调用 FastAPI。

FastAPI 将文本增量、模型返回的思考内容和工具调用转换为 SSE 事件。宿主通过 Tauri Channel 将事件转发给 React，assistant-ui 据此更新聊天界面。后端保存每轮执行的状态和结果，宿主可按运行 ID 取回已保存的回复。用户停止生成时，宿主将取消请求传给后端，由后端结束当前轮次。

## Agent 与对话上下文

Pydantic AI 负责模型调用和工具编排。应用可接入 DeepSeek 和兼容 OpenAI Chat Completions 的模型服务。模型根据问题查游戏状态或 Wiki。名称和游戏 Key 可定位条目，关键词可查找相关章节，读到的正文与游戏快照一起作为回答依据。后端把工具结果送回模型，模型可以继续查证或流式作答。一轮对话设有模型请求、工具调用和执行时间上限。

静态系统提示和工具定义构成稳定的请求前缀。应用状态与回答偏好分开提供，后续只在内容变化时追加更新。历史回放按轮数和字节数限制长度，优先保留近期问答和状态更新，再用剩余预算恢复工具调用与结果。正式回复、来源、用量和执行记录保存在本地，重新打开会话后仍可查看。

## 游戏快照

Lua Bridge Mod 跟踪对局、楼层和房间状态，借助游戏提供的 `LoadData` 和 `SaveData` 接口与 Python 后端交换本地 JSON 消息。后端可以分别发起连接探测和快照请求，并核对返回的请求 ID、对局标识和快照结构，避免把前一局的响应带入当前对话。

Agent 首次调用游戏状态工具时采集快照，同一轮后续调用复用这份快照。工具可按需返回角色面板、物品栏、当前房间、可见敌人和已揭示地图，也可与同一会话上次采集的快照比较，回答状态变化。会话关联到对应对局，Wiki 精确查询默认采用该轮的游戏版本，选择忏悔或忏悔+适用的属性。

## 本地工具

| 工具 | 调用示例 | 返回内容 |
| --- | --- | --- |
| `get_game_state` | `{"sections":["room","inventory"]}` | 查看本轮快照中的房间拾取物和物品栏。省略 `sections` 时返回简报。 |
| `wiki_lookup` | `{"key":"金色电池"}` | 精确定位中英文名称、别名或游戏 Key。唯一命中时返回 `pageid`、`category`、可用的 `sectionid` 和 `attributes`。通过别名匹配时，`aliases` 标明本次命中的名称。有多个匹配时返回候选，零命中时返回 `null`。 |
| `wiki_search` | `{"query":"golden battery damage","pageid":5090}` | 用英文关键词返回最多五条章节摘要，含页 ID、章节编号和引用。省略 `pageid` 时搜索全库。 |
| `wiki_read` | `{"pageid":5090,"sectionid":1}` | 读取指定章节的 Markdown 正文。省略 `sectionid` 时从整页开头读，长页首批附章节目录。把 `next` 原样传回即可续读，`null` 表示已读完该范围。 |

`wiki_lookup` 默认使用本轮游戏版本，指定 `version` 可查询 `repentance` 或 `repentance_plus`。工具先取通用 Cargo 属性，再应用所选版本的属性。有 Cargo 版本标记时用 `versions` 说明适用范围。

后端汇总并去重引用，前端将 Wiki 短链接还原为可点击地址。

## Wiki 知识库

知识库使用 SQLite。`pages` 和 `sections` 存储英文 Wiki 页面与 Markdown 章节，`entries` 存储对应的结构化条目和版本属性，`names` 索引中英文主名、别名和游戏 Key。条目通过页 ID 和可选的章节编号定位正文。

全文检索使用 SQLite FTS5 和 BM25 排序。标题、正文和表格分别参与排序。数据来源与获取方式见[知识库说明](../data/knowledge/DATA.txt)。

## 本地存储与分发

应用分别使用用户数据库和 Wiki 数据库。用户库通过 SQLAlchemy 管理会话、回复、执行记录和偏好，模型 API Key 由 Windows DPAPI 加密。Wiki 检索使用 SQLite 的只读连接，安装和更新通过替换数据库文件完成。

Python 后端由 PyInstaller 打包，Tauri 使用 NSIS 生成 Windows 安装器。GitHub Actions 对发布标签运行前端、后端和 Rust 检查，并将安装器附到 Release 草稿。Wiki 知识库通过 Release 附件 `knowledge.zip` 独立分发，由应用内的「游戏与数据」页安装。
