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

Type `/chat What is two plus two?` for a local reply. The first response can take longer while Ollama loads the model. Ollama manages acceleration and can run on CPU. Check `ollama ps` in another terminal to see the active model and processor.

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

## Conversation memory

The live session keeps recent complete exchanges. Nova reserves space for the persona, your current message and the reply. If the message is too large, shorten it or increase `context_tokens` within your model’s supported window. The default is 8192. Nova estimates prompt size conservatively, so long messages may reach this limit early.

Nova can answer direct questions about names, favorites and preferred items from explicit user statements. For example, “My fav thing to do is sleep” matches “Whats my fav thing to do?” and “What is my favourite activity?” An updated statement such as “My favorite activity is swimming” replaces the earlier answer. The original exchange stays in the transcript.

Use a short standalone statement like “My favorite tea is jasmine” or “My preferred editor is VS Code”. Free-form hints, compound statements and arbitrary paraphrases may fall back to semantic recall. Existing Phase 2 user messages work without a database migration.

Persistent recall is optional. After installing the core requirements and chat model, run the following.

```powershell
python -m pip install -r requirements-memory.txt
ollama pull all-minilm
python -m nova --memory
```

Try “My favorite tea is jasmine.” Exit with `/exit`, launch again with `--memory` and ask “What is my favorite tea?” Nova should answer “Your favorite tea is jasmine.” Check for storage warnings if the statement is missing after restart.

| Setting | Default | Effect |
| --- | --- | --- |
| `memory_enabled` | `false` | Enable both reads and writes for text and voice. CLI flags override this for one run |
| `memory_top_k` | `4` | Maximum number of ranked sources in the recall prompt |
| `memory_max_distance` | `0.55` | Semantic search cutoff. Direct facts bypass this filter |

Nova saves raw text and vectors in `memory/conversational_store/` under the repository root. This Git-ignored directory has no application-level encryption or automatic expiry. Protect it like a private transcript. The current `chat_history_ollama_minilm` collection is separate from legacy `chat_history` vectors, which require re-embedding to reuse.

`/reset` starts a fresh session. Prior exchanges can still be recalled. Use `python -m nova --no-memory` to disable persistent conversation reads and writes. The startup banner reports conversation memory, activity and profile separately. Activity and profile each follow their own settings. To retire a store, close Nova and move the directory to a private backup location. The next memory-enabled session starts with an empty store. This moves all collections, including legacy data.

If Chroma cannot open, Nova warns and continues in session-only mode. If embedding, retrieval or saving fails, the current reply remains available. Check `ollama list` for `all-minilm` and verify directory permissions. Web research does not use this store.

### Diagnosing a missed memory

Run `python -m nova --memory --debug-memory` and ask the question again. The extra lines report counts and decisions. Your normal terminal transcript still contains your messages and replies. Share only the lines prefixed with `[memory]` for debugging.

| Diagnostic | Interpretation |
| --- | --- |
| `saved=True` | The last exchange was written to Chroma |
| `history` | Nova recognized a personal history question. `saved_statements` counts eligible past statements, excluding questions and the current session |
| `vector_hits=0` | No vector results passed the cutoff. Personal history can still match the wording of a saved statement |
| `candidates` and `in_budget` | Number of ranked statements and how many fit into the selection prompt |
| `prior_topic=True` | The previous selected source is available to resolve a follow-up |
| `selected source` | Nova quoted a user statement from the numbered candidates |
| `direct fact` or `chat` | Nova used a profile lookup or regular chat instead of historical source selection |

For a restart check, describe an event and your contribution in two statements. Exit, restart with memory on, ask about the event, then ask about your contribution. Try a detail you never gave. Nova should ask for clarification when it cannot verify the answer. The history lookup understands common English constructions. It may miss unusual wording, questions embedded in longer messages or details mentioned only by the assistant.

## Optional web research

```powershell
python -m pip install -r requirements-web.txt
```

Copy `.env.example` to `.env` and `config/config.example.yaml` to `config/config.yaml` if missing. Existing environment variables take precedence over `.env`. Set `GEMINI_API_KEY` and `TAVILY_API_KEY`. Choose a tool-capable `gemini_model` available to your account. Enable both `allow_cloud` and `allow_web` only if you agree to send requests externally.

Run `python -m nova` in an interactive terminal. Type `/web What changed in Python 3.13?` or ask “Search the web for Python 3.13”. The terminal shows the provider, purpose, destination and exact disclosure before each request. Type `/confirm` to approve that request, `/deny` to reject or `/cancel` to stop. Tool calls, webpage redirects, Gemini requests with tool results and structured repairs each need their own decision. Any new message cancels the current review and starts a new turn. The research result includes the summary, sources and caveats. Keep the subject in follow-up questions because research stays outside chat memory.

Public information questions also trigger previews, including questions about stable facts. Clear personal history questions bypass classification. When both web permissions are enabled, Ollama classifies ambiguous input locally. An unavailable classifier or an unrecognized label leads to a preview. With either permission off, ambiguous messages receive a labelled local reply. Explicit research and obvious public questions still report that research is disabled. If automatic routing misses a question, use `/web` or `/chat` explicitly. The text CLI’s `/time` and `/date` use the system clock without invoking a model.

To check failure recovery, start with either permission disabled and try `/web test`. Expect a permission message. Then use `/time` or `/chat hello` in the same session. When research is enabled, a batch exceeding five tool calls or three page fetches in a single request stops the research. Try narrowing the query.

For standalone JSON results with interactive disclosure review, run `python -m agents.web.agent` in a terminal. Ask “What changed in Python 3.13?” and inspect the JSON summary, citations and caveats. Type `exit` to stop. A disabled configuration stops before model creation. Search needs Tavily credentials. If the provider rejects the model, check its availability and your quota. The agent uses one configured model for research and any JSON repair.

When approved, Gemini receives the reviewed research request and tool results. Tavily receives the search terms. Wikipedia and fetched sites receive the reviewed URL and parameters. Private chat history, memory, profile and local files are never added automatically. Avoid sensitive input. [Outbound authorization and limits](desktop-outbound.md) The date tool defaults to Asia/Kolkata and accepts an IANA zone via `NOVA_TIMEZONE`.

### Research-backed drafts

With web research enabled and Ollama running, try:

```text
/draft latest Python 3.13 release notes | Short update for the engineering team
```

Review each research disclosure for the query before the pipe. The optional writing brief after the pipe stays on your machine. Ollama composes the draft from the returned findings, and Nova appends the research sources and caveats. If research yields no verified sources, Nova reports the problem.

Read the full draft preview, then type `/confirm` to get the approved text for copying and manual delivery. Use `/cancel` to discard either preview. Any other input expires the pending approval. To revise a draft, start a new `/draft` with an updated brief.

## Optional voice

Complete local chat setup, then install the audio dependencies.

```powershell
python -m pip install -r requirements-voice.txt
python -c "from faster_whisper.utils import download_model; download_model('base')"
python -m nova --voice
```

The default Piper voice is stored in Git LFS. Install [Git LFS](https://git-lfs.com/), then run `git lfs pull` from the repository root to fetch the weights. The matching configuration is included in `voice/models/`. To use a different Piper voice, pass `--voice-model path/to/voice.onnx` and keep its `.onnx.json` beside it.

Enable microphone access in Windows and select working default audio devices. Type `/listen` to record one English utterance. Recording ends after a pause following speech or after 15 seconds. The setup command downloads the Whisper model. Recording uses the cached model. The microphone opens only when you request a recording.

Alternate typing and recording in the same session. For a smoke test, type an introduction, then say “What is my name?” on the next turn. Try saying “What time is it now?” and check that the terminal and spoken reply agree. Type slash commands such as `/confirm` yourself. Starting `/listen` or `record` clears a previous approval even if transcription fails. Voice mode announces the status of code previews and drafts over 400 characters. Review the complete text on screen. A spoken request to search online still shows a preview for you to confirm. Web source links appear in the terminal.

Use `--memory` if you have enabled persistent memory. Use `--text` if you prefer silent replies. You can still use `/listen` in text mode. Missing audio dependencies or devices leave typed input and printed replies available. The old `python -m agents.chat.agent` command opens the same CLI in voice mode, and `record` still works as an alias for `/listen`.

## Windows automation

Install the optional Windows adapters in your existing environment.

```powershell
python -m pip install -r requirements-automation.txt
```

Add this section to your private `config/config.yaml`. Change the example paths to folders and executables on your PC. Nova expands Windows environment variables such as `%USERPROFILE%`. Use local drive paths without filesystem redirection. Restart Nova after changing the config.

```yaml
automation:
  enabled: true
  apps:
    notepad:
      executable: 'C:\Windows\System32\notepad.exe'
    vscode:
      executable: '%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe'
      args: ['C:\Projects\nova']
  folders:
    downloads: '%USERPROFILE%\Downloads'
    my nova project: 'C:\Projects\nova'
  routines:
    start coding: [vscode, my nova project]
```

| Input in Nova | Windows action |
| --- | --- |
| `open my Nova project` or `/open notepad` | Ask Windows to open the configured target |
| `set volume to 30 percent`, `/mute`, or `/unmute` | Change and read back the default speaker state |
| `/battery` or `/disk C` | Read battery status or drive free space |
| `start coding` or `/routine start coding` | Review the configured launches in order and approve them together |
| `/move "C:\Users\You\Downloads\sample.txt" to "my nova project"` | Preview a move. The source must be within a configured folder and on the same drive as the destination. Adjust the example for your paths |
| `close notepad` or `/shutdown` | Preview normal app closure or immediate Windows shutdown |

Launch, volume, routine, move, close, and shutdown requests all require review. Type `/confirm` in the interactive terminal within 120 seconds, or use `/deny` or `/cancel`. A new request or a recording discards the current review. Use a disposable file for the move test. Nova refuses to overwrite a destination file. Closure sends a normal Windows close request so the app can display its own save prompt. For Microsoft Store apps and classic apps registered in the Start menu, use the registered app ID. Run this in PowerShell and copy the `AppID` values from your own machine.

```powershell
Get-StartApps | Where-Object Name -Match 'Spotify|Notepad|Chrome|Antigravity' | Format-Table Name, AppID -AutoSize
```

Replace the existing `executable` entry for a registered app with `app_id: 'paste the AppID here'` under the same alias. Both desktop IDs and packaged IDs such as `PackageFamily!Application` work for launching. Nova can match packaged windows by process app ID. For a desktop AppID or an app whose visible window belongs to a separate executable, set `close_executable` to the window owner's exact path. Closing still requires confirmation.

Routines accept configured launch aliases. A failed or changed step stops subsequent launches and the response shows how far the routine got. Multiword spoken or typed open and close requests need an exact alias. Voice mode accepts spoken requests such as “open my Nova project” and “mute the speakers”. Review and decide in the terminal.

## Activity and profile

Add the settings you want to your private `config/config.yaml` and restart Nova. Both features are off by default. They use Python's built-in SQLite.

```yaml
activity_enabled: true
activity_retention_days: 90
activity_summary_months: 24
profile_enabled: true
```

### Review what Nova did

`/activity today`, `/activity week`, and `/activity month` summarize outcome counts by operation. Weeks start on Monday. Use `/activity last week` or `/activity last month` to review a prior period. “What did you do this week?” works from text or speech.

Each summary lists event IDs. Use `/activity event 12` to inspect event 12. If there are more events, the summary displays the next page command. Local review and execution each produce lifecycle events, so one request can contribute more than one row. The journal retains capability, action, timestamp and outcome. Review contents stay in the session.

Nova stores daily counts from raw events, weekly counts from daily summaries, and monthly counts from the weekly summaries. A week that crosses a month boundary is split for the monthly totals. To look up an older period, use commands such as `/activity day 2026-08-03`, `/activity week 2026-08-03`, or `/activity month 2026-08`. The date supplied for a week can be any day in that week.

Raw event detail is retained for `activity_retention_days` calendar days, including today. Summary counts are kept for `activity_summary_months` calendar months, including the current month. An event ID stops opening once the corresponding raw event expires, and the summary shows how many events are available only as counts.

Nova updates the rollups and applies retention when it records or reads activity with logging enabled. Turning logging off pauses both. The first activity operation backfills summaries from raw events still in the existing database. Events that were already pruned cannot be recovered.

### Manage your profile

| Input | Result |
| --- | --- |
| `/profile set name = Debjit` | Save or update the name |
| `/profile set favorite tea = jasmine` | Save or update a preference |
| `/profile show` | List explicit values |
| `/profile get favorite tea` | Read one value |
| `/profile forget favorite tea` | Remove the value and prevent that direct question from reviving it from older chats |

Set and forget commands show the current and proposed state before writing. Type `/confirm` to apply the reviewed change. For direct name and preference questions, Nova checks the explicit profile first. Custom keys also work through `/profile get`. A removed value may still appear if you ask Nova to recall the original exchange from Chroma.

Activity and profile data are stored under `data/nova.sqlite3` in the repository root and ignored by Git. The database is local and unencrypted. Neither activity nor profile data is sent automatically to Gemini.

## Tests

```powershell
python -m pip install -r requirements-web.txt -r requirements-memory.txt pytest
python -m pytest -q
```

The suite blocks external Python sockets and DNS while permitting numeric loopback fixtures. It uses simulated model and network responses and a temporary Chroma store for the restart test. It does not qualify a Windows GPU, microphone, voice files or live API credentials. For a release, also run the manual checks above on the target machine.

## Workspace coding

Set an existing absolute directory in your Nova config to enable coding mode:

```yaml
coding_workspace: 'D:\Projects\sample'
```

Start with a disposable workspace. Put three lines in `notes.txt`, then try these commands one at a time:

```text
/code notes.txt:2-2 | Replace the selected line with "Phase 8 smoke test"
/confirm
/code summary.txt | Create a one-line summary for the smoke test
/confirm
```

Each command shows a diff for review. Type `/confirm` in the interactive terminal to apply it, `/deny` to reject it, or `/cancel` to discard it. The terminal shows **Editing** or **Creating** during the write and **Task completed** after verification. Check that the first and third lines in `notes.txt` stayed the same and that `summary.txt` was created.

Use inclusive line numbers for an existing file. For a new file, omit the range and use a relative path whose parent directory already exists. Ollama receives only the selected text, filename, and request. Nova streams unchanged bytes during the write and verifies the replacement and file size afterward. Run any project tests separately.

Coding proposals default to 1,024 output tokens, capped at half of `context_tokens` to leave room for instructions and the selected source. Adjust `coding_max_new_tokens` for larger proposals. Chat replies use `max_new_tokens`. If Ollama reaches the coding limit, Nova discards the incomplete proposal.

Nova checks syntax for new Python files without executing them. It parses an edited Python selection as dedented statements. Select a complete block when possible. A rejected proposal gets one retry before the operation stops.

For C and C++ proposals, Nova removes outer Markdown fences and escapes bare line breaks inside ordinary literals before preview. It parses newly generated C/C++ files for syntax and asks Ollama for one correction if needed. The syntax check uses the parsers in `requirements-core.txt`. Line-range edits are checked for response formatting within the selected excerpt. Check your project with its usual build tools after applying the diff.

## Local model evaluation

Use an up-to-date checkout and models already installed in Ollama. The evaluation uses synthetic data, temporary workspaces and a fresh settings object. Run both models with:

```powershell
python -m evaluation --models gemma2:2b qwen3:1.7b --suite all
```

Use `--suite routing recall restart coding edits persona performance voice turns` to choose subsets. `--runs N` repeats cases. The performance suite takes at least ten warm samples for each prompt type. Run it when other GPU applications and Ollama chats are idle so the device-wide memory samples are easier to interpret. It may unload the requested model to obtain a cold sample.

Use `--voice-model PATH` to specify a local Piper voice and `--whisper-model PATH_OR_CACHED_TAG` to select an existing Whisper model. The voice suite uses two fixed synthetic WAVs and synthesizes Piper audio without playback. See the report directory printed by the command for raw JSONL and the Markdown summary. [Evaluation methods and results](evaluation.md)

### Ctrl+C checks

At `You:`, Ctrl+C exits Nova. During a reply, recording or speech, Ctrl+C should stop the current operation and return to `You:`. Start Nova in text mode to try interrupting a long local reply, then restart in voice mode to check recording with `/listen` and playback with a longer reply. A speech interruption can happen after the reply was already printed and saved. If Nova reports an unknown outcome after an interrupted confirmation, check the target before retrying.

## Known limitations

- With the original persona, a 4,096-token context can reject the first message before session calibration. Keep the default 8,192 unless you have tested another value. The budget is an estimate.
- Routing and recall use English patterns. A personal question can still reach a preview. Cancel it or use `/chat`. The classifier cannot send a preview without confirmation.
- Event detail expires after `activity_retention_days`. A retained daily, weekly or monthly count can outlive its event IDs. Summary expiry follows `activity_summary_months`. Conversation transcripts have separate retention.
- Source numbers track the surviving URLs. Removed or invalid numbers display as `[unverified]`. Nova cannot establish that every sentence is supported by a cited source. Check draft claims before copying.
- A Python selection can lack context from the rest of the module. Syntax checks cannot establish runtime correctness. C/C++ range edits receive formatting checks only.
- A launch request can succeed before an app becomes visible. An interrupted confirmation can leave its outcome unknown. Inspect the target before repeating a request.

## Windows release checklist

Use a disposable checkout, sample settings, cached assets and a temporary coding folder. Keep web, cloud and Windows automation off. Ensure `ollama list` includes `gemma2:2b` and `all-minilm`. Install the optional memory and voice dependencies and cache Whisper and Piper before disconnecting.

1. Disconnect outside network access while keeping loopback available. Run `python -m nova --text --no-memory` and verify the three storage indicators. Try `hello`, `/time`, `I could use some ideas`, `open source is better for sharing`, and `/web today's news`. Expect local conversation, a clock result, an offline notice for ambiguous input, no launch, and a disabled-web response.
2. Run `python -m nova --text --memory`. Enter `/chat I built the spectral classifier for the Aurora project.`, then `/exit`. Restart with the same command. Ask “What did I build for the Aurora project?” Check the quote and ask about an unrecorded detail. Expect clarification when evidence is missing.
3. Preview `/code sample.py | print a greeting` in the empty coding folder. Type `/listen` and stay silent, then type `/confirm`. Expect no pending action and no file. With `--voice`, check that only a status is spoken for the diff.
4. Time Ctrl+C separately during a long local reply, history selection, coding generation, recording and speech. For classification, enable both web flags in the disposable config while still offline and use an ambiguous sentence. Never confirm a web preview. Record the interval from keypress to the next prompt and, during playback, to silence. Use a recording with timestamps, repeat five times, and record the median and maximum. Compare silence latency with the 300 ms goal. Check `/confirm` has nothing pending and a new local turn succeeds. Ctrl+C at an idle prompt exits.
