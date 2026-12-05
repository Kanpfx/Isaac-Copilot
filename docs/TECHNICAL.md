# 技术介绍

[返回项目主页](../README.md)

## 整体架构

撒一把由桌面界面、Windows 宿主、本地 Python 后端和游戏内 Lua Mod 组成。桌面与游戏在本机交换状态，后端可接入在线模型或本机模型服务。

```mermaid
flowchart LR
    UI["React · assistant-ui"] <-->|Tauri IPC| Host["Tauri 2 · Rust"]
    Host <-->|本机 HTTP / SSE| Backend["FastAPI · Pydantic AI Slim"]
    Backend <-->|本机文件| Game["以撒 Lua Mod"]
    Backend <-->|模型 API| Model["在线或本机模型"]
    Backend -->|只读检索| Wiki[("Wiki · SQLite FTS5")]
    Backend -->|会话与偏好| User[("用户数据 · SQLite")]
```

| 模块 | 技术栈与职责 |
| --- | --- |
| [桌面界面](../frontend/src/) | React、TypeScript、Vite 和 assistant-ui。负责聊天、游戏状态、对话偏好和流式渲染。 |
| [Windows 宿主](../frontend/src-tauri/src/) | Tauri 2 和系统 WebView2。负责窗口、IPC、目录选择、语音快捷键及后端进程生命周期。 |
| [本地后端](../backend/src/issac_backend/) | FastAPI、Uvicorn 和 Pydantic AI Slim。负责模型调用、工具执行、会话存储和 Wiki 检索。 |
| [游戏桥接](../bridge/isaac-agent-bridge/) | Lua Mod。应答连接探测，并按需读取当前一局的游戏快照。 |

## 主要实现

### 问答与执行记录

Tauri 启动随包后端，通过带会话令牌的回环 HTTP 调用本地 API。FastAPI 以 SSE 返回文本增量、思考和工具事件，Tauri 使用 Channel 将事件转发给界面。

Agent 通过 Pydantic AI 编排模型、Wiki 工具和游戏状态工具。每轮有模型调用、工具调用和执行时间上限。对话复用稳定的指令和有界历史，历史中的游戏快照按需压缩。完成后保留模型返回的思考内容、工具调用顺序、引用及用量，界面将相邻工具调用合并展示。

### 游戏联动

宿主优先使用手动选择的游戏目录。自动查找时按 Steam 库中的目录名优先寻找忏悔+，再寻找忏悔。Python 与 Lua Mod 通过本机 `data/isaac-agent-bridge/` 下的存档槽文件交换请求和响应。连接成功后，以 Mod 返回的版本作为本轮版本，供 Agent 提示词和 Wiki 查询使用。未连接时根据所选目录名推断版本。

### 本地数据

| 内容 | 默认位置 |
| --- | --- |
| 会话、执行记录和偏好 | `%APPDATA%\io.github.issac.agent\app.db` |
| 模型连接配置 | `%APPDATA%\io.github.issac.agent\model-providers.json` |
| Wiki 知识库 | `%LOCALAPPDATA%\io.github.issac.agent\knowledge\knowledge.db` |

应用首次运行时通过 SQLAlchemy 创建用户库，模型 API Key 由 Windows DPAPI 保护。Wiki 数据库由同版本的建库工具生成，应用以只读方式打开。开发模式默认使用 `.dev/profile/` 和 `data/knowledge/knowledge.db`。调试时可以用 `ISSAC_DATA_DIR` 或 `ISSAC_KNOWLEDGE_DB` 指定独立路径。

安装版通过 Tauri 的应用数据目录定位用户数据和知识库。卸载时勾选「删除应用程序数据」，NSIS 会清理上表中的默认目录。

## 本地 Wiki

离线清洗将 MediaWiki XML 和结构化表格转换为条目、段落及道具数据，并保留原始来源。数据库结合结构化查询、jieba 分词和 FTS5 全文检索，供 Agent 查道具、道具池与机制。回答中的来源链接指向原始 Wiki 页面。

### 从源码建库

按来源清单将启用的表格与 MediaWiki XML 放入 `data/raw/huiji/` 的对应位置。 [Wiki 来源清单](../data/raw/huiji/manifest.json)

在仓库根目录运行以下命令。

```powershell
uv run --project backend --locked --group data python -m issac_backend.knowledge.offline.clean
uv run --project backend --locked --group data python -m issac_backend.knowledge.offline.build
```

清洗结果写入 `data/clean/`，成品为 `data/knowledge/knowledge.db`。安装版按上表中的路径放置成品。

### 来源与分发

仓库保留 Wiki 来源清单。原始导出、清洗结果和生成的知识库在本地单独管理。发布 `knowledge.db` 时，数据包随附 `DATA-LICENSES.md`，按实际收录的资料列明来源页面、署名、适用许可和修改情况。

根据中文 Wiki 的分享协议，译自英文 Wiki 的部分适用 CC BY-SA 3.0，物品测试等原创内容适用 CC BY-NC-SA 3.0。分发时各部分沿用原许可，其中适用 NC 条款的内容限非商业使用。 [中文 Wiki 著作权声明和分享协议](https://isaac.huijiwiki.com/wiki/Project:著作权声明和分享协议) · [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/deed.zh-hans) · [CC BY-NC-SA 3.0](https://creativecommons.org/licenses/by-nc-sa/3.0/deed.zh-hans)

## 开发与打包

在 Windows 上准备 Node.js 24、Corepack、uv、Rust stable MSVC、Windows C++ Build Tools、Windows SDK 和 WebView2。从仓库根目录在 PowerShell 中运行。

```powershell
# 开发运行
./scripts/windows.ps1 -Mode Dev

# 构建 Windows x64 安装包
./scripts/windows.ps1 -Mode Package
```

开发模式从 `backend/.venv` 启动后端。打包使用 uv 管理的 CPython 3.12 和独立构建环境，经 PyInstaller 冻结后验证后端，再用 NSIS 将桌面程序、运行时、Lua Mod 和许可证打包。安装器导出到 `dist/`，构建命令输出 SHA-256。

锁文件固定前后端与宿主依赖。推送 `v*` 版本标签时，Windows CI 运行检查并构建安装器，将 `.exe` 附到 GitHub Release 草稿，供人工审核发布。 [Windows CI](../.github/workflows/ci.yml)

已有知识库时，可以验证冻结后端的 Wiki 检索。这条命令使用本机模型夹具完成测试。

```powershell
uv run --project backend --locked python scripts/smoke-backend.py --knowledge data/knowledge/knowledge.db
```
