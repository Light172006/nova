# Setup and troubleshooting

Use PowerShell from the repository root. Python 3.12 is the example below. For Python 3.11 substitute `py -3.11`. Use module commands so Python can resolve the shared package.

## Core shell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements-core.txt
python -m nova
```

If script activation is restricted, use `.\.venv\Scripts\python.exe` in place of `python` throughout. The shell prints the configured model. Type `/reset` to clear the session and `/exit` to stop. The first ordinary message triggers model loading.

## Local replies

1. Install [Ollama for Windows](https://ollama.com/download/windows) and open it. If the shell above is still running, type `/exit`.
2. In PowerShell, download the default model once and start Nova.

```powershell
ollama pull gemma2:2b
ollama list
python -m nova
```

Ask “What is two plus two?” The first response can take longer while Ollama loads the model. Ollama manages acceleration and can run on CPU. Check `ollama ps` in another terminal to see the active model and processor.

### Upgrading an existing checkout

Run `python -m pip install -r requirements-core.txt` in the existing environment. No uninstall is needed. Nova maps the old `google/gemma-2-2b-it` default to `gemma2:2b` and ignores the retired `allow_downloads` key. It leaves private files untouched. You can remove that key and the old `HF_TOKEN` entry if unused elsewhere. If you configured a different checkpoint, replace it with an installed Ollama name.

### Changing models

```powershell
if (!(Test-Path config/config.yaml)) { Copy-Item config/config.example.yaml config/config.yaml }
ollama pull llama3.2:3b
```

Set `local_model: llama3.2:3b` in `config/config.yaml` or use another local chat model from `ollama list`. Restart Nova. The CLI also accepts `--config path/to/settings.yaml`. An explicit file must exist. Unknown fields are rejected. Use `max_new_tokens` (1–2048) to limit reply length.

| Symptom | What to check |
| --- | --- |
| Cannot reach Ollama | Open the app or run `ollama serve` if the service is stopped. Nova uses `127.0.0.1:11434`. A port-in-use message may mean it is already running. |
| Model unavailable | Match the name and tag in `ollama list` or run the suggested pull command. Nova never pulls models automatically. |
| Hosted model rejected | Select a local model. To disable cloud features in Ollama itself, set `OLLAMA_NO_CLOUD=1` in its environment and restart Ollama. |
| Timeout | Try `/reset`, check `ollama ps` and try a smaller model. |

## Optional web research

```powershell
python -m pip install -r requirements-web.txt
```

Copy `.env.example` to `.env` and `config/config.example.yaml` to `config/config.yaml` if missing. Existing environment variables take precedence over `.env`. Set `GEMINI_API_KEY` and `TAVILY_API_KEY`. Choose a tool-capable `gemini_model` available to your account. Enable both `allow_cloud` and `allow_web` only if you agree to send requests externally.

Run `python -m agents.web.agent`. Ask “What changed in Python 3.13?” and inspect the JSON summary, citations and caveats. Type `exit` to stop. A disabled configuration stops before model creation. Search needs Tavily credentials. If the provider rejects the model, check its availability and your quota. The agent uses one configured model for research and any JSON repair.

Gemini receives the request and tool results. Tavily receives search terms. Wikipedia and fetched sites receive HTTP requests. Avoid sensitive input. The date tool defaults to Asia/Kolkata and accepts an IANA zone via `NOVA_TIMEZONE`.

## Optional voice prototype

Complete local setup, then install `python -m pip install -r requirements.txt`. Place the [Piper LibriTTS high voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/libritts/high) files `en_US-libritts-high.onnx` and `en_US-libritts-high.onnx.json` in `voice/models/`. Enable microphone access and select working default audio devices in Windows.

Run `python -m agents.chat.agent`. Use `record` for one utterance, `reset` to reset chat or `exit` to quit. Faster Whisper can fetch speech weights from Hugging Face on first use and includes Silero voice detection. Piper uses separate voice files. Neither speech engine is required for text chat.

For semantic recall, run `ollama pull all-minilm`. The prototype queries Ollama only when the collection contains records. The local store at `memory/conversational_store/` survives reset. The new `chat_history_ollama_minilm` collection keeps old vectors separate. Existing `chat_history` records are preserved but need re-embedding before they can be recalled. Chat loops do not yet write new turns.

## Tests

```powershell
python -m pip install -r requirements-web.txt pytest
python -m pytest -q
```

The suite uses simulated model and network responses. It does not qualify a Windows GPU, microphone, voice files or live API credentials. For a release, also run the manual checks above on the target machine.
