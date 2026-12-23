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

1. Install the Windows CUDA build of PyTorch using the [official selector](https://pytorch.org/get-started/locally/). Run its pip command inside the same environment. The current NF4 adapter requires CUDA. The development target is an RTX 4050 with 6 GB VRAM.
2. Request access to [Gemma 2 2B IT](https://huggingface.co/google/gemma-2-2b-it) and accept the model terms. Create a read token for that account.
3. Install the local stack and create private files if missing.

```powershell
python -m pip install -r requirements-local.txt
python -c "import torch; print(torch.cuda.is_available())"
if (!(Test-Path .env)) { Copy-Item .env.example .env }
if (!(Test-Path config/config.yaml)) { Copy-Item config/config.example.yaml config/config.yaml }
```

4. Check that the CUDA command prints `True`. Set `HF_TOKEN` in `.env` and temporarily set `allow_downloads: true` in `config/config.yaml`. Launch `python -m nova` and ask “Give me three names for a Python project.” Allow time for the first download.
5. Exit, set `allow_downloads: false` and relaunch to verify the cache. A local model directory also works as `local_model` if it supports the same chat template and quantization.

The CLI accepts `--config path/to/settings.yaml`. An explicit file must exist. Missing default config uses built-in settings. YAML fields are validated and unknown keys are rejected. Existing environment variables take precedence over the root `.env`. Restart after editing. Use `max_new_tokens` (1–2048) to limit reply length. Long sessions still grow the input prompt. Use `/reset` if context or GPU memory runs low.

## Optional web research

```powershell
python -m pip install -r requirements-web.txt
```

Create the private files as above. Set `GEMINI_API_KEY` and `TAVILY_API_KEY`. Choose a tool-capable `gemini_model` available to your account. Enable both `allow_cloud` and `allow_web` only if you agree to send requests externally.

Run `python -m agents.web.agent`. Ask “What changed in Python 3.13?” and inspect the JSON summary, citations and caveats. Type `exit` to stop. A disabled configuration stops before model creation. Search needs Tavily credentials. If the provider rejects the model, check its availability and your quota. The agent uses one configured model for research and any JSON repair.

Gemini receives the request and tool results. Tavily receives search terms. Wikipedia and fetched sites receive HTTP requests. Avoid sensitive input. The date tool defaults to Asia/Kolkata and accepts an IANA zone via `NOVA_TIMEZONE`.

## Optional voice prototype

Complete local setup, then install `python -m pip install -r requirements.txt`. Place the [Piper LibriTTS high voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/libritts/high) files `en_US-libritts-high.onnx` and `en_US-libritts-high.onnx.json` in `voice/models/`. Enable microphone access and select working default audio devices in Windows.

Run `python -m agents.chat.agent`. Use `record` for one utterance, `reset` to reset chat or `exit` to quit. Whisper, Silero VAD and MiniLM may download assets independently of the local chat setting. Silero loads code through Torch Hub. Review the upstream source before running. The Chroma store at `memory/conversational_store/` is local and survives a session reset.

## Tests

```powershell
python -m pip install -r requirements-web.txt pytest
python -m pytest -q
```

The suite uses simulated model and network responses. It does not qualify a Windows GPU, microphone, voice files or live API credentials. For a release, also run the manual checks above on the target machine.
