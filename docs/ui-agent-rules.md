# Nova desktop: rules for every implementation step

Project: Nova, a local-first, single-user assistant for Windows. RTX 4050 Laptop
(6 GB VRAM), 24 GB RAM. Python 3.12. Baseline commit 8ed6c16.
Source of truth: docs/ui-plan.md. If the plan and the code disagree, stop and tell me.

Working method
- Do ONLY the step I give you. Do not start the next one or refactor unrelated code.
- First read the named plan sections and source files. Then give me a short plan:
  files to add or change, design choices, risks. Wait for my OK before editing.
- Work on a branch ui/step-NN-short-name. Small commits. Do not push or merge unless asked.
- Inspect installed library and tool APIs before relying on documentation or memory.
- Flag added complexity, VRAM, latency or security risk as soon as you see it.
- I know Python and DSA. Explain architecture tradeoffs, not syntax.

Invariants
- Real-world side effects need a backend-enforced confirmation. Code decides this,
  never model output.
- Core modules (nova/, agents/, voice/) must import and run without desktop packages.
  The CLI keeps working.
- Keep the AgentResponse contract {status, result, needs_followup}.
- Conversation memory and activity history stay separate.
- GPU is for the LLM. Whisper, embeddings, Piper and wake detection stay on CPU.
  (Verify where Ollama actually places all-minilm and report it.)
- No silent cloud fallback, downloads, installs or model pulls.
- Never print, log, commit or copy secrets or private prompts. Never stage .env,
  config/config.yaml or their backups.
- Keep new UI dependencies optional and pinned with lockfiles.

Testing
- Run the existing pytest suite before and after. Report exact pass/fail counts.
- Use fake providers and inert targets. Never run shutdown, close my apps, move my
  real files or send real web requests in tests.
- Never weaken or delete a test to make it pass. If behaviour changes on purpose,
  update the test and say why.
- Separate what you verified from what needs my Windows hardware. Never claim a
  hardware measurement you did not take.

Finish every step with
1. What changed, by file.
2. Test commands and real results.
3. Each acceptance gate: pass, fail or needs-me (with exact commands for me to run).
4. Open risks and anything that differs from the plan.
5. A short entry appended to docs/ui-progress.md.