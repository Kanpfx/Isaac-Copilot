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

Pydantic AI 负责模型调用和工具编排。应用可接入 DeepSeek 和兼容 OpenAI Chat Completions 的模型服务。模型根据问题决定是否调用本地工具，后端执行查询并把结果送回模型，供后续工具调用或生成答复。一轮对话设有模型请求、工具调用和执行时间上限。

每轮上下文由用户问题、近期会话、回答偏好和游戏版本组成。历史回放按轮数和序列化后的字节数限制长度，优先保留近期问答，再用剩余预算恢复工具调用与结果。后端将正式回复、来源、用量和执行记录保存在本地，界面可在重新打开会话后展示这些信息。

## 游戏快照

Lua Bridge Mod 跟踪对局、楼层和房间状态，借助游戏提供的 `LoadData` 和 `SaveData` 接口与 Python 后端交换本地 JSON 消息。后端可以分别发起连接探测和快照请求，并核对返回的请求 ID、对局标识和快照结构，避免把前一局的响应带入当前对话。

Agent 首次调用游戏状态工具时采集快照，同一轮后续调用复用这份快照。工具可按需返回角色面板、物品栏、当前房间、可见敌人和已揭示地图，也可与同一会话上次采集的快照比较，回答状态变化。会话关联到对应对局，Wiki 精确查询默认采用该轮的游戏版本，选择忏悔或忏悔+适用的属性。

## Wiki 知识库

Wiki 正文和 Cargo 数据表来自 The Binding of Isaac: Rebirth Wiki 英文站。正文按页面和章节转换为 Markdown，Cargo 数据整理为结构化条目。别名指向条目，条目通过页 ID 与正文关联。属性以 DLC 位掩码区分通用值和版本专属值。FTS5 索引引用章节的显式整数主键，压缩数据库后仍能定位同一章节。构建时先优化全文索引，再通过 `VACUUM INTO` 生成并校验最终数据库。

检索由三个工具完成，模型可以从名称、关键词或已知页面继续查找。

| 工具 | 查询方式 | 返回内容 |
| --- | --- | --- |
| `wiki_lookup` | 通过英文名、中文别名或游戏内短 Key 精确匹配 | 页 ID、章节目录和对应游戏版本的属性。名称歧义时返回候选条目。 |
| `wiki_search` | 用英文关键词检索全部章节，或限定在指定页面内 | 最多五条结果，包含页 ID、页内章节编号和命中摘要。 |
| `wiki_read` | 按页 ID 读取整页，或额外指定页内章节编号 | 分段返回 Markdown 正文，并提供续读位置。 |

全文检索使用 SQLite FTS5 的 BM25 排序，页面标题和章节标题的权重高于正文。搜索优先取命中全部关键词的章节，数量不足时再补充部分匹配。工具将查到的条目和正文片段作为模型的回答上下文。后端依据工具结果汇总、去重来源，前端将 Wiki 短链接还原为可点击地址，用于文中引用和回复末尾的来源列表。

## 本地存储与分发

应用分别使用用户数据库和 Wiki 数据库。用户库通过 SQLAlchemy 管理会话、回复、执行记录和偏好，模型 API Key 由 Windows DPAPI 加密。Wiki 检索使用 SQLite 的只读连接，安装和更新通过替换数据库文件完成。

Python 后端由 PyInstaller 打包，Tauri 使用 NSIS 生成 Windows 安装器。GitHub Actions 对发布标签运行前端、后端和 Rust 检查，并将安装器附到 Release 草稿。Wiki 知识库随同版本独立发布，由应用内的「游戏与数据」页安装。
