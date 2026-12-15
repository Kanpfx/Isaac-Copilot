<p align="center">
  <img src="assets/desktop/icon.png" width="88" height="88" alt="撒一把的六面骰图标">
</p>

<h1 align="center">撒一把 · Isaac Copilot</h1>

<p align="center">《以撒的结合：重生》中英文桌面助手：查道具、问机制，也能结合当前游戏进度提供建议。</p>

<p align="center">
  <img src="https://img.shields.io/badge/Agent-Pydantic%20AI%202.77.0-8B6CCF?style=flat-square" alt="Pydantic AI 2.77.0">
  <img src="https://img.shields.io/badge/API-FastAPI%200.165.0-009688?style=flat-square" alt="FastAPI 0.165.0">
  <img src="https://img.shields.io/badge/Desktop-Tauri%202.13.0-24C8DB?style=flat-square" alt="Tauri 2.13.0">
  <img src="https://img.shields.io/badge/Frontend-React%2019.3.1-149ECA?style=flat-square" alt="React 19.3.1">
  <a href="LICENSE"><img src="https://img.shields.io/badge/Code-MIT-2E8B57?style=flat-square" alt="Code licensed under MIT"></a>
</p>

<p align="center">
  <strong><a href="#快速开始">快速开始</a></strong> ·
  <a href="#功能与截图">功能与截图</a> ·
  <a href="docs/TECHNICAL.md">技术介绍</a> ·
  <a href="README_EN.md">English</a>
</p>

<p align="center">
  <a href="assets/screenshots/home.png">
    <img src="assets/screenshots/home.png" width="90%" alt="撒一把的初始主界面">
  </a>
  <br>
  <sub>初始主界面</sub>
</p>

## 功能与截图

- **随局提问**。连接游戏后，助手会结合当前楼层、房间、道具和资源回答问题。例如，在宝物房询问「现在要不要使用 D6？」。
- **查询道具与机制**。配置模型后，可以询问道具、道具池和游戏机制。安装 Wiki 数据库后，回答可引用 Wiki 条目。界面可展示工具调用记录，以及模型服务返回的思考内容和用量信息。
- **在线与离线问答**。支持 DeepSeek、OpenRouter 和其他兼容 OpenAI Chat Completions 的服务。使用兼容的本机模型服务可离线问答。使用 DeepSeek 官方服务的 `deepseek-flash` 时，可在对话中启用联网搜索。
- **对话偏好与语音输入**。可以调整回答详略、交互风格和主题。思考强度取决于所选模型。使用 DeepSeek 官方 API 时，可按住快捷键说话，松开后由 DeepSeek 转写录音。

<table align="center" width="90%">
  <tr>
    <td width="50%" align="center" valign="top">
      <a href="assets/screenshots/QA.png">
        <img src="assets/screenshots/QA.png" width="100%" alt="战车卡与金电池的问答结果，包含 Wiki 引用和用量">
      </a>
      <br>
      <sub>Wiki 问答与引用（历史示例）</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <a href="assets/screenshots/reasoning.png">
        <img src="assets/screenshots/reasoning.png" width="100%" alt="展开后的思考和 Wiki 检索工具调用">
      </a>
      <br>
      <sub>思考与 Wiki 检索工具调用（历史示例）</sub>
    </td>
  </tr>
</table>

<p align="center">
  <a href="assets/screenshots/running.png">
    <img src="assets/screenshots/running.png" width="90%" alt="助手根据当前道具和资源回答是否使用六面骰">
  </a>
  <br>
  <sub>游戏局内实时问答</sub>
</p>

## 快速开始

### 1. 下载安装包

从 [GitHub Releases](https://github.com/Kanpfx/Isaac-Copilot/releases) 下载 v0.2.1 的 Windows x64 安装包 `Issac Agent_0.2.1_x64-setup.exe`。运行安装程序后，启动 **Issac Agent**。

### 2. 按需安装 Bridge Mod 和 Wiki 数据库

进入 **设置 → 游戏与数据**。

- **安装 Bridge Mod**。Bridge 用于读取忏悔（Repentance）和忏悔+（Repentance+）的当前对局。如果应用未能识别游戏目录，点击 **选择目录**，选择包含 `isaac-ng.exe` 的文件夹。点击 **安装 Bridge → 同意并安装**，在游戏的 **Mods** 菜单中启用 **Isaac Agent Bridge**，然后重启游戏。进入一局后，可在应用中点击 **测试连接**。
- **安装 Wiki 数据库**。需要本地资料检索和引用时，点击 **下载数据库**，由应用完成安装。

### 3. 配置模型

进入 **设置 → 模型服务**，选择供应商并填写 API Key。选择 DeepSeek 或 OpenRouter 时，Base URL 会自动填入。

| 服务 | 模型 ID | 配置参考 |
| --- | --- | --- |
| DeepSeek | `deepseek-flash` | [首次调用 API](https://api-docs.deepseek.com/zh-cn/) · [创建 API Key](https://platform.deepseek.com/api_keys) |
| OpenRouter | 模型页面显示的 `供应商/模型名` | [快速入门](https://openrouter.ai/docs/quickstart) |
| 自定义 | 服务端提供的模型 ID | 根据服务端说明填写 Base URL |

DeepSeek 默认预填 `deepseek-flash`。如需使用其他模型，可点击 **+** 添加模型 ID。可通过对应模型行中的 **测试** 检查连接，再点击 **保存配置**。首次保存有效配置时，应用会自动启用该供应商列表中的第一个模型。之后可通过模型左侧的单选按钮切换。

自定义服务需兼容 OpenAI Chat Completions 接口，并支持流式响应和工具调用。远程服务地址须使用 HTTPS，本机回环地址可使用 HTTP。无需鉴权的本机服务可在 API Key 字段填写该服务接受的占位值。

### 4. 调整其他设置

在 **设置 → 常规** 中调整主题和语言。界面和回答默认跟随系统语言，可手动选择简体中文或 English。在 **设置 → 对话偏好** 中调整回答详略、交互风格、可用的思考选项和语音快捷键。

## 许可与致谢

感谢 The Binding of Isaac: Rebirth Wiki 英文站的编写者、校对者和维护者，也感谢 External Item Descriptions（EID）提供中文名称参考。

[Wiki 首页](https://bindingofisaacrebirth.wiki.gg/) · [Wiki 版权说明](https://bindingofisaacrebirth.wiki.gg/wiki/The_Binding_of_Isaac_Rebirth_Wiki%3ACopyrights) · [EID](https://github.com/wofsauge/External-Item-Descriptions) · [知识库来源与获取](data/knowledge/DATA.txt)

- **项目代码**采用 [MIT 许可证](LICENSE)。
- **Wiki 语料**随知识库单独分发。Wiki 有权授权的内容及本项目对这些内容的改编适用[署名—相同方式共享 4.0 国际许可协议（CC BY-SA 4.0）](https://creativecommons.org/licenses/by-sa/4.0/deed.zh-hans)。
- **游戏美术**的权利归原权利人所有。默认玩家头像由原版角色图裁切而来，参见[以撒角色资料](https://bindingofisaacrebirth.wiki.gg/wiki/Isaac)。

## 贡献与后续计划

欢迎通过 [Issue](https://github.com/Kanpfx/Isaac-Copilot/issues) 反馈问题和建议，也欢迎提交 Pull Request，参与项目建设。

- [ ] 完善 Wiki 语料，补充缺失内容并规范格式。
- [ ] 优化预设人设与提示词，补充游戏经验和深度策略知识。
- [ ] 补充社区内容，如游戏梗、讨论和策略库。
- [ ] 扩展 Agent 能力，如记忆和主动规划。
- [ ] 提高游戏状态识别的准确性。
- [ ] 优化交互体验与应用性能。
