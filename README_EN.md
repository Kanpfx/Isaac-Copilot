<p align="center">
  <img src="assets/desktop/icon.png" width="88" height="88" alt="Isaac Copilot's six-sided dice icon">
</p>

<h1 align="center">Isaac Copilot</h1>

<p align="center">A Chinese-language desktop assistant for The Binding of Isaac. Look up items, ask about game mechanics, and get advice based on your current run.</p>

<p align="center">
  <img src="https://img.shields.io/badge/Agent-Pydantic%20AI%202.77.0-8B6CCF?style=flat-square" alt="Pydantic AI 2.77.0">
  <img src="https://img.shields.io/badge/API-FastAPI%200.165.0-009688?style=flat-square" alt="FastAPI 0.165.0">
  <img src="https://img.shields.io/badge/Desktop-Tauri%202.13.0-24C8DB?style=flat-square" alt="Tauri 2.13.0">
  <img src="https://img.shields.io/badge/Frontend-React%2019.3.1-149ECA?style=flat-square" alt="React 19.3.1">
  <a href="LICENSE"><img src="https://img.shields.io/badge/Code-MIT-2E8B57?style=flat-square" alt="Code licensed under MIT"></a>
</p>

<p align="center">
  <strong><a href="#quick-start">Quick start</a></strong> ·
  <a href="#features-and-screenshots">Features and screenshots</a> ·
  <a href="docs/TECHNICAL.md">Technical documentation (Chinese)</a> ·
  <a href="README.md">中文</a>
</p>

<p align="center">
  <a href="assets/screenshots/home.png">
    <img src="assets/screenshots/home.png" width="90%" alt="Isaac Copilot's initial screen">
  </a>
  <br>
  <sub>Initial screen</sub>
</p>

## Features and screenshots

- **Ask questions about your current run.** Once connected to the game, the assistant can use your current floor, room, items, and resources to answer questions. For example, you can ask “Should I use the D6 now?” while in a Treasure Room.
- **Look up items and game mechanics.** After configuring a model, ask about items, item pools, and game mechanics. With the Wiki database installed, answers can cite Wiki articles. The app can show tool calls and any reasoning or usage information returned by the model service.
- **Chat online or offline.** The app supports DeepSeek, OpenRouter, and other services compatible with OpenAI Chat Completions. A compatible local model service can work offline. You can enable web search in a conversation when using `deepseek-flash` on DeepSeek's official service.
- **Set conversation preferences and use voice input.** Adjust response detail, interaction style, and theme. Reasoning effort depends on the selected model. When using DeepSeek's official API, hold the voice shortcut to speak and release it to let DeepSeek transcribe the recording.

<table align="center" width="90%">
  <tr>
    <td width="50%" align="center" valign="top">
      <a href="assets/screenshots/QA.png">
        <img src="assets/screenshots/QA.png" width="90%" alt="An answer about The Chariot and the Golden Battery, with Wiki citations and usage information">
      </a>
      <br>
      <sub>Wiki answers and citations (historical example)</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <a href="assets/screenshots/reasoning.png">
        <img src="assets/screenshots/reasoning.png" width="90%" alt="Expanded reasoning and Wiki search tool calls">
      </a>
      <br>
      <sub>Reasoning and Wiki search tool calls (historical example)</sub>
    </td>
  </tr>
</table>

<p align="center">
  <a href="assets/screenshots/running.png">
    <img src="assets/screenshots/running.png" width="90%" alt="The assistant advises whether to use the D6 based on current items and resources">
  </a>
  <br>
  <sub>Real-time assistance during a run</sub>
</p>

## Quick start

### 1. Download the installer

Download the v0.2.0 Windows x64 installer `Issac Agent_0.2.0_x64-setup.exe` from [GitHub Releases](https://github.com/Kanpfx/Isaac-Copilot/releases). Run the installer and launch **Issac Agent**.

### 2. Install the optional Bridge Mod and Wiki database

Open **设置 → 游戏与数据** (Settings → Game & Data).

- **Install the Bridge Mod.** The Bridge reads the current run in Repentance and Repentance+. If the app cannot find your game directory, click **选择目录** (Select directory) and choose the folder containing `isaac-ng.exe`. Select **安装 Bridge → 同意并安装** (Install Bridge → Agree and install), enable **Isaac Agent Bridge** in the game's **Mods** menu, and restart the game. After starting a run, select **测试连接** (Test connection) in the app.
- **Install the Wiki database.** To enable local lookup and citations, select **下载数据库** (Download database). The app handles installation.

### 3. Configure a model

Open **设置 → 模型服务** (Settings → Model Services), select a provider, and enter your API key. The Base URL is filled in automatically for DeepSeek and OpenRouter.

| Service | Model ID | Setup reference |
| --- | --- | --- |
| DeepSeek | `deepseek-flash` | [Make your first API call](https://api-docs.deepseek.com/) · [Create an API key](https://platform.deepseek.com/api_keys) |
| OpenRouter | The `provider/model` ID shown on the model page | [Quickstart](https://openrouter.ai/docs/quickstart) |
| Custom | The model ID provided by the service | Enter the Base URL specified by the service |

DeepSeek is prefilled with `deepseek-flash`. To use another model, click **+** to add its model ID. Use **测试** (Test) on the corresponding row to check the connection, then select **保存配置** (Save settings). When you first save a valid provider configuration, the app selects the first model in that provider's list. You can switch models later using the radio buttons.

Custom services must be compatible with the OpenAI Chat Completions API and support streaming responses and tool calling. Remote URLs require HTTPS. Local loopback URLs can use HTTP. For a local service without authentication, enter a placeholder it accepts in the API key field.

### 4. Adjust other settings

Adjust the theme under **设置 → 外观与资料** (Settings → Appearance & Profile). Adjust response detail, interaction style, available reasoning options, and the voice shortcut under **设置 → 对话偏好** (Settings → Conversation Preferences).

## License and acknowledgments

Thanks to the writers, reviewers, and maintainers of the English-language The Binding of Isaac: Rebirth Wiki. The project manually exported articles and data tables using the wiki's built-in `Special:Export` page and Cargo tools, then cleaned and structured the material to build the local knowledge base.

[Wiki home](https://bindingofisaacrebirth.wiki.gg/) · [Wiki copyright notice](https://bindingofisaacrebirth.wiki.gg/wiki/The_Binding_of_Isaac_Rebirth_Wiki%3ACopyrights) · [Data export, processing, and licensing](data/knowledge/DATA.txt)

- **Project code** is licensed under the [MIT License](LICENSE).
- **Wiki content** is distributed separately in the database. Content the wiki has the right to license and this project's adaptations of that content are covered by the [Creative Commons Attribution-ShareAlike 4.0 International License (CC BY-SA 4.0)](https://creativecommons.org/licenses/by-sa/4.0/).
- **Game art** remains the property of its respective rights holders. The default player avatar is cropped from the original character artwork. See the [Isaac character page](https://bindingofisaacrebirth.wiki.gg/wiki/Isaac).

## Contributing and roadmap

Use [GitHub Issues](https://github.com/Kanpfx/Isaac-Copilot/issues) to report problems or suggest improvements. Pull requests are also welcome.

- [ ] Improve the Wiki corpus and fix missing or incomplete content.
- [ ] Refine preset personas and prompts with deeper gameplay and strategic knowledge.
- [ ] Add community content, such as memes, discussions, and strategy guides.
- [ ] Expand Agent capabilities, such as memory and proactive planning.
- [ ] Improve game state detection accuracy.
- [ ] Optimize user experience and application performance.
