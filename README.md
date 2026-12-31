# Nova

Nova is a personal assistant for one Windows PC. I’m building it to learn how far local models can go on a 6 GB laptop GPU, with optional hosted research for questions that need the web.

**Current milestone · Phase 9** — Nova has a local evaluation harness for model quality, timing, and VRAM. Windows comparison and interruption measurements are in progress. [Evaluation notes](docs/evaluation.md)

![Current Nova entry points and data flows](docs/nova-architecture.svg)

## Quick start on Windows

Install [Ollama](https://ollama.com/download/windows), open the app and run these commands in PowerShell with Git and Python 3.12 installed.

```powershell
ollama pull gemma2:2b
git clone https://github.com/Light172006/nova.git
cd nova
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-core.txt
python -m nova
```

Ask a question, then use `/reset` to clear the conversation or `/exit` to quit. Ollama handles CPU and GPU selection. Text chat needs no API key, Hugging Face account, Python GPU packages or voice files. See [local setup](docs/setup.md#local-replies) for troubleshooting and model selection.

## Try the router

- Type `/help` for commands. `What time is it?` and `/date` use your computer’s clock.
- Greetings and personal conversation stay local. Public knowledge questions preview web research. Use `/chat TEXT` to force local chat.
- After [enabling research](docs/setup.md#optional-web-research), use `/web Python 3.13 release notes` to start research. Review each outbound request before sending it.
- Try “Search the web for Python 3.13 release notes”. Check the provider, destination and content. Type `/confirm`, `/deny` or `/cancel` at the review prompt. A new message discards that review and starts a new turn.

- Use `/draft QUERY | BRIEF` to research a topic and prepare a sourced draft. Review each research request, then review the draft and confirm to get the text for copying. [Writing setup](docs/setup.md#research-backed-drafts)
- Use `/code PATH:START-END | REQUEST` to preview a local edit, or omit the range to propose a new file. [Coding setup](docs/setup.md#workspace-coding)

## What works today

| Run from the repository root | What it does | Requirements |
| --- | --- | --- |
| `python -m nova --text` | Local chat, date and time, optional web research | Ollama with `gemma2:2b` by default |
| `python -m nova --voice` | Speaks replies with Piper. Type `/listen` to record a message with Whisper. | Optional audio dependencies, audio hardware and voice files |
| `python -m agents.web.agent` | Returns structured research with sources and caveats using Gemini, Tavily, page extraction and Wikipedia | Web dependencies, explicit permissions and keys |

See [voice setup](docs/setup.md#optional-voice) for the audio dependencies and Piper files.

The web agent reads public pages. It cannot interact with forms or control a browser.

## Remember conversations across restarts

By default, conversations stay in the current session. To save and recall successful exchanges locally, run these commands after the quick start.

```powershell
python -m pip install -r requirements-memory.txt
ollama pull all-minilm
python -m nova --memory
```

Use `--memory` again on the next launch. Set `memory_enabled: true` in `config/config.yaml` to enable it for both text and voice. Saved conversations include the full text of your questions and replies. **Reset clears only the current session.** Use `python -m nova --no-memory` to skip conversation reads and writes. Activity and profile storage have separate settings. See [memory setup](docs/setup.md#conversation-memory).

When Nova recognizes a personal history question, it looks for your own statements and quotes the matching source. Follow-ups can use the previous source to find related details. See [diagnosing a missed memory](docs/setup.md#diagnosing-a-missed-memory) for the optional `--debug-memory` flag.

## Windows automation

Enable automation to open configured apps and folders, change speaker volume, check storage or battery, and run launch routines. Nova previews each local change before accepting approval in the interactive terminal. Battery and disk checks run immediately. See the [Windows setup](docs/setup.md#windows-automation).

## Activity and profile

Use `activity_enabled: true` to record review and execution outcomes. Stored daily, weekly, and monthly summaries have their own retention. Try `/activity week` for a summary or `/activity event 1` for the first event. Set `profile_enabled: true` to manage explicit facts with `/profile`. Typing `/confirm` at the review prompt approves a profile change. [Local history setup](docs/setup.md#activity-and-profile)

## Privacy and configuration

Nova sends chat to the local Ollama service on port 11434. Pull models explicitly with Ollama. Copy [the example](config/config.example.yaml) to `config/config.yaml` to change settings. Keep keys in `.env`. Both private files are ignored by Git.

Web research sends queries and tool output to external services. It requires both `allow_cloud` and `allow_web`, plus approval for each request. [Outbound authorization](docs/desktop-outbound.md) Local inference never falls back to Gemini. Optional speech tools need separate voice assets. See [setup and data flows](docs/setup.md) before using them.

## Building Nova

- [Architecture](docs/architecture.md) covers the runtime, model ownership and orchestrator.
- [Roadmap](docs/roadmap.md) tracks the path to an integrated assistant.
- [Setup and tests](docs/setup.md) covers installation, examples and troubleshooting.
- [Experiment notes](experiments/note.md) record the early persona iterations.

`nova/` contains the CLI, settings, contracts, session and model manager. `agents/` contains the prototypes and prompts, `voice/` the audio adapters, and `tests/` the automated checks. Experiments stay separate from runtime code.

## License

[MIT](LICENSE). Model weights and services have their own terms.
