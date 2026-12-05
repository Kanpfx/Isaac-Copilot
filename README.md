<p align="center">
  <img src="assets/desktop/icon.png" width="88" height="88" alt="撒一把的六面骰图标">
</p>

<h1 align="center">撒一把 · Isaac Copilot</h1>

<p align="center">《以撒的结合》中文桌面助手。查道具、问机制，也能根据当前一局给出建议。</p>

<p align="center">
  <img src="https://img.shields.io/badge/Version-v0.1.0-8064A2?style=flat-square" alt="Version v0.1.0">
  <img src="https://img.shields.io/badge/Agent-Pydantic%20AI%202.77.0-8B6CCF?style=flat-square" alt="Pydantic AI 2.77.0">
  <img src="https://img.shields.io/badge/API-FastAPI%200.165.0-009688?style=flat-square" alt="FastAPI 0.165.0">
  <img src="https://img.shields.io/badge/Desktop-Tauri%202.13.0-24C8DB?style=flat-square" alt="Tauri 2.13.0">
  <img src="https://img.shields.io/badge/Frontend-React%2019.3.1-149ECA?style=flat-square" alt="React 19.3.1">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-2E8B57?style=flat-square" alt="MIT License"></a>
</p>

<p align="center">
  <strong><a href="#快速开始">快速开始</a></strong> ·
  <a href="#功能与截图">功能与截图</a> ·
  <a href="docs/TECHNICAL.md">技术介绍</a> ·
  <a href="https://isaac.huijiwiki.com/">中文 Wiki</a>
</p>

<p align="center"><sub>v0.1.0 · Windows 11 x64 · Steam 版忏悔 / 忏悔+</sub></p>

<p align="center">
  <a href="assets/screenshots/home.png"><img src="assets/screenshots/home.png" width="600" alt="撒一把的初始主界面"></a>
  <br>
  <sub>初始主界面</sub>
</p>

## 功能与截图

- **随局提问**。连接游戏后，助手能结合当前楼层、房间、道具和资源回答问题。比如在宝物房问「现在要不要用 D6？」。
- **查道具和机制**。接入本地 Wiki 后可查道具、道具池和游戏机制。回答可附上 Wiki 原文链接，还能查看模型返回的思考、工具调用和用量。
- **在线与离线问答**。支持 DeepSeek、OpenRouter 和 OpenAI 兼容服务，也可用本机模型离线提问。DeepSeek 官方 Flash 模型支持在对话中开启联网搜索。
- **对话偏好与语音**。可调整回答详略、交互风格、思考强度和主题。配置 DeepSeek 官方服务后，可按住快捷键说话，松开后转成文字。

<table width="100%">
  <tr>
    <td width="50%" align="center" valign="top">
      <a href="assets/screenshots/QA.png">
        <img src="assets/screenshots/QA.png" width="100%" alt="战车卡与金电池的问答结果，包含 Wiki 引用和用量">
      </a>
      <br>
      <sub>Wiki 问答与引用</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <a href="assets/screenshots/reasoning.png">
        <img src="assets/screenshots/reasoning.png" width="100%" alt="展开后的思考和 Wiki 检索工具调用">
      </a>
      <br>
      <sub>思考与工具调用</sub>
    </td>
  </tr>
</table>

<p align="center">
  <a href="assets/screenshots/running.png">
    <img src="assets/screenshots/running.png" width="100%" alt="助手根据当前道具和资源回答是否使用六面骰">
  </a>
  <br>
  <sub>游戏局内实时问答</sub>
</p>

## 快速开始

### 1. 下载并安装

从仓库 **Releases** 下载 `Issac Agent_<版本>_x64-setup.exe`。按向导安装并记下安装目录，然后打开 **Issac Agent**。

也可以从源码构建安装器，产物在 `dist/`。 [从源码打包](docs/TECHNICAL.md#开发与打包)

> [!TIP]
> 安装后可以先用本地演示体验对话。配置好模型即可问道具和机制。想结合当前一局提问时，再完成 Mod 安装和游戏连接。

### 2. 安装 Lua Mod

1. 在 Steam 游戏库中右键《以撒的结合》，选择 **管理 → 浏览本地文件**，打开游戏目录。
2. 从应用的安装目录复制整个 `bridge\isaac-agent-bridge` 文件夹到游戏的 `mods` 目录。复制后应能看到这两个文件。

   ```text
   <游戏目录>\mods\isaac-agent-bridge\
   ├── main.lua
   └── metadata.xml
   ```

3. 启动游戏，在 **Mods** 菜单启用 **Isaac Agent Bridge**。重启后进入一局。

### 3. 配置模型

打开 **设置 → 模型服务**，选择供应商并填写 API Key。DeepSeek 和 OpenRouter 会自动填入 Base URL。

| 服务 | 模型 ID | 配置参考 |
| --- | --- | --- |
| DeepSeek | `deepseek-flash` | [首次调用 API](https://api-docs.deepseek.com/zh-cn/) · [创建 API Key](https://platform.deepseek.com/api_keys) |
| OpenRouter | 模型页显示的 `供应商/模型名` | [快速入门](https://openrouter.ai/docs/quickstart) |
| 自定义 | 服务端提供的模型 ID | 按服务端说明填写 Base URL |

DeepSeek 默认预填 `deepseek-flash`，也可点击 **+** 添加其他模型 ID。点击模型行的 **测试**，通过后点击 **保存配置**。首次配置成功后会自动启用列表中的第一个模型，之后可用模型左侧的单选按钮切换。

自定义服务需支持 OpenAI Chat Completions、流式响应和工具调用。远程地址使用 HTTPS。


### 4. 确认游戏连接并提问

保持游戏在一局内，打开 **设置 → 游戏连接**。留空时会在 Steam 游戏库中优先查找忏悔+，其次查找忏悔。也可以选择包含 `isaac-ng.exe` 的目录并保存，应用会优先使用手动设置的目录。

点击 **测试连接**。看到「Mod 已响应，连接正常」后，回到对话试着问「这局的道具适合怎么搭配？」。

### 安装本地 Wiki（可选）

使用本版本的建库工具生成 `knowledge.db`。按下方路径创建 `knowledge` 文件夹并放入数据库，然后重启应用。 [建库步骤](docs/TECHNICAL.md#从源码建库)

```text
%LOCALAPPDATA%\io.github.issac.agent\knowledge\knowledge.db
```

卸载时勾选「删除应用程序数据」，即可一并清理知识库、对话记录和模型配置。

## 许可与致谢

项目代码采用 MIT 许可证。默认玩家头像裁自原版角色图，游戏美术素材权利归原权利人。 [项目许可证](LICENSE) · [以撒角色资料](https://bindingofisaacrebirth.wiki.gg/wiki/Isaac)

感谢《以撒的结合》中文 Wiki 的编写者、校对者和维护者。（目前暂未取得 Wiki 授权，因此本次仅开源代码，不包含 Wiki 内容数据。） [中文 Wiki](https://isaac.huijiwiki.com/) · [Wiki 知识库来源与分发](docs/TECHNICAL.md#来源与分发)

## 贡献与后续计划

欢迎通过 [Issue](https://github.com/Kanpfx/Isaac-Copilot/issues) 反馈问题和建议，也欢迎提交 Pull Request 参与项目建设。

  - [ ] 取得 Wiki 数据使用许可，完善数据库，筹备多语言语料。
  - [ ] 补充社区讨论内容：如游戏梗、策略库等。
  - [ ] 进一步完善 Agent，如添加记忆模块、主动规划模块。
  - [ ] 持续完善游戏状态识别和数据查询。
  - [ ] 完善交互体验。