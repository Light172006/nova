# Nova

Nova is a local-first, hybrid multi-agent AI assistant — a single orchestrator that reasons about what you need and delegates to specialized agents for chat, automation, web browsing, coding, and writing. Local models running on your own machine are the default, privacy-preserving path, while hosted API models are an optional path for tasks that need more capability. You choose which path is used.

This is a solo, learning-driven passion project — not a polished product. Progress and setbacks are being documented as it's built.

![Nova architecture](docs/nova-architecture.svg)

## Why Nova is built this way

Most "AI assistant" projects either wrap a single chat model with a nice UI, or depend entirely on a hosted cloud API. Nova is built around two ideas:

- **Local-first, hybrid by choice.** Local inference is the default so everyday usage stays private, offline-capable, and free of per-request API fees. At the same time, a 6GB consumer GPU puts a real ceiling on model size, context window, and reasoning depth. Supporting API models as an optional backend lets you trade cost, latency, internet dependency, and sending prompts to a third party for stronger capability when a task calls for it — under your control, not forced.
- **Hierarchical memory instead of a single flat log.** Nova keeps a day-level activity log, which gets compressed into a week-level summary, which gets compressed into a month-level summary. This keeps Nova's context read bounded and fast even after months of use, rather than re-reading an ever-growing raw log on every boot.

## Architecture

Nova's own reasoning (the orchestrator) and the chat agent's conversation share the same underlying LLM role, just with different system prompts. The orchestrator plans — deciding whether a request needs a direct answer, a single agent, or a fixed chain of agents — and hands off execution accordingly.

| Component | Role |
|---|---|
| **Nova (orchestrator)** | Reasons about input, builds a plan, calls agents as tools |
| **Chat / voice agent** | Direct Q&A, and narrates what other agents did |
| **Automation agent** | OS-level actions — opening apps, voice-triggered commands |
| **Browsing agent** | Fetches and navigates the web |
| **Writer / scribe agent** | Summarization, email drafting, activity log compression |
| **Coding agent** | Code editing and generation, wraps existing tooling |
| **Activity log** | Day → week → month hierarchical memory of what Nova has done |
| **Conversational memory** | Vector-based semantic recall for the chat agent |

### Model backends

Each role that requires an LLM — the orchestrator/chat model and any LLM-backed agent — is designed to work with either a local model or a hosted API model, selectable per role via configuration. On the local path, Nova and the chat agent share one loaded model to stay within 6GB of VRAM.

> **Design goal:** Hybrid backend selection is part of the planned architecture and is not yet implemented in code. Current prototypes load a local Hugging Face model directly.

Full architecture notes and diagram: [`docs/architecture.md`](docs/architecture.md) · [`docs/nova-architecture.svg`](docs/nova-architecture.svg)

## Status

Actively being built, evenings and weekends. This checklist reflects what actually exists in the repository right now — nothing is marked done before it works.

- [x] Voice I/O (`voice/stt.py` with `faster-whisper` + Silero VAD, `voice/tts.py` with Piper)
- [x] Chat persona experiments and prompt iterations (`experiments/`, `agents/chat/persona_prompt_v1.txt` & `v2.txt`)
- [x] Conversational memory store (`agents/chat/memory.py` with ChromaDB)
- [ ] Chat agent completion (`agents/chat/agent.py` has a prototype with local Gemma 2 2B, voice I/O, and memory retrieval; storing new turns and config loading are not wired up yet)
- [ ] Hybrid model backend (local + API)
- [ ] Nova orchestrator — routing and planning
- [ ] Automation agent
- [ ] Activity log (day/week/month)
- [ ] Browsing agent
- [ ] Writer/scribe agent
- [ ] Coding agent
- [ ] Configuration (`config/config.yaml`), `.env` loading, and setup script polish

## Tech stack

- **Local LLM inference:** `transformers` + `bitsandbytes` (4-bit NF4 quantization) + `torch` + `accelerate`. Gemma 2 2B (`google/gemma-2-2b-it`) is currently being evaluated in `experiments/` and `agents/chat/agent.py` (not a final model choice; QLoRA fine-tuning is planned if prompting alone isn't enough).
- **API LLM providers *(planned)*:** Provider-agnostic hosted LLM support via user-supplied API keys.
- **Conversational memory:** ChromaDB (`chromadb`) with CPU-side `all-MiniLM-L6-v2` embeddings (`sentence-transformers`); pgvector *(planned option)*.
- **Activity memory *(planned)*:** JSON Lines log files, filesystem-based (`day → week → month`).
- **STT:** `faster-whisper` + Silero VAD + `sounddevice` (local, CPU).
- **TTS:** Piper (`piper-tts`) + `sounddevice` (local); Coqui *(planned alternative)*.
- **Automation *(planned)*:** `pyautogui`, `pywin32`.
- **Browsing *(planned)*:** Playwright / `browser-use`.
- **Coding *(planned)*:** wraps Aider or similar existing tooling.
- **Language:** Python throughout.

## Requirements

- Windows (this is a Windows-only project for now — no cross-platform support yet)
- Python 3.10+
- **GPU (local path only):** A CUDA-capable GPU with at least 6GB VRAM (developed and tested on an RTX 4050). API-only usage needs no GPU.
- **API key (API path only):** Your own API key for a supported provider, placed in a `.env` file (never committed; `.env` is gitignored).

## Setup

Automated setup (`setup.bat` / `docs/setup.md`) is **not yet implemented**. For now, you can clone the repo and install the current Python dependencies manually:

```bash
git clone https://github.com/Light172006/nova.git
cd nova
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

> If you are running local models on an NVIDIA GPU, install the CUDA build of PyTorch from [pytorch.org](https://pytorch.org/get-started/locally/) before or after installing `requirements.txt`, as `pip`'s default `torch` wheel may be CPU-only.

## Configuration

**Intended design (not yet implemented):** Backend selection (`local` vs `api`), model names, enabled agents, and hotkeys are meant to live in `config/config.yaml`, with API keys kept separately in `.env` (gitignored and never committed).

The `config/` directory does not exist in the repository yet; model IDs and prompt file paths are currently hardcoded in `agents/chat/agent.py` and `experiments/`.

## Project structure

```text
nova/
├── agents/         # agent implementations (currently chat agent + persona prompts)
├── voice/          # STT / TTS wrappers (faster-whisper + Silero VAD, Piper)
├── experiments/    # model and persona prompt experiments + notes
├── docs/           # architecture notes and diagram
├── nova/           # (planned) orchestrator — planning and routing
├── memory/         # (planned) activity log + summarization
├── training/       # (planned) fine-tuning pipeline, kept separate from runtime code
└── config/         # (planned) config.yaml — backend, model, and agent settings
```

## A note on scope

Nova is built for a single user, on a single machine, and isn't designed to scale beyond that — this is a hobby project, not a startup. It is no longer strictly offline-only when you opt into the API backend (or web browsing), so any requests routed to a hosted provider will leave your machine. If you're evaluating this for production use, it isn't intended for that; if you're here because you're building something similar for yourself, the architecture notes in `docs/` should be useful regardless of what you end up building on top of them.

## License

MIT — see [`LICENSE`](LICENSE).
