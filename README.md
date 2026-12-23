# Nova

Nova is a personal assistant for one Windows PC. I’m building it to learn how far local models can go on a 6 GB laptop GPU, with optional hosted research for questions that need the web.

**Current milestone · Phase 1** — Local text chat, voice experiments and web research have separate entry points. Automatic routing is planned.

![Current Nova entry points and data flows](docs/nova-architecture.svg)

## Try the text interface

From PowerShell with Python 3.11 or 3.12 and Git installed, run these commands.

```powershell
git clone https://github.com/Light172006/nova.git
cd nova
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-core.txt
python -m nova
```

Try `/reset` and `/exit`. This checks the shell without a GPU, microphone, API keys or model download. **Generating replies requires the [local model setup](docs/setup.md#local-replies)**, including CUDA-enabled PyTorch and access to Gemma 2 2B.

## What works today

| Run from the repository root | What it does | Requirements |
| --- | --- | --- |
| `python -m nova --text` | Local chat with the v2 persona and in-session history | Core for startup, local stack for replies |
| `python -m agents.chat.agent` | Speaks replies with Piper. Type `record` to use Whisper. Retrieves existing Chroma memories | Full dependencies, audio hardware and voice files |
| `python -m agents.web.agent` | Returns structured research with sources and caveats using Gemini, Tavily, page extraction and Wikipedia | Web dependencies, explicit permissions and keys |

The chat loops do not yet save new exchanges. The web agent reads public pages. It cannot interact with forms or control a browser.

## Privacy and configuration

Defaults keep local chat on the machine and restrict model loading to cached files. Copy [the example](config/config.example.yaml) to `config/config.yaml` to change settings. Keep keys in `.env`. Both private files are ignored by Git.

Web research sends queries and tool output to external services. It requires both `allow_cloud` and `allow_web`. Local inference never falls back to Gemini. Voice and memory dependencies can download their own assets. See [setup and data flows](docs/setup.md) before using them.

## Building Nova

- [Architecture](docs/architecture.md) covers the runtime, model ownership and proposed orchestrator.
- [Roadmap](docs/roadmap.md) tracks the path to an integrated assistant.
- [Setup and tests](docs/setup.md) covers installation, examples and troubleshooting.
- [Experiment notes](experiments/note.md) record the early persona iterations.

`nova/` contains the CLI, settings, contracts, session and model manager. `agents/` contains the prototypes and prompts, `voice/` the audio adapters, and `tests/` the automated checks. Experiments stay separate from runtime code.

## License

[MIT](LICENSE). Model weights and services have their own terms.
