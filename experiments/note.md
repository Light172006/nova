# Experiment Notes

## Baseline model (no prompt engineering)
Capabilities observed out of the box:
- Writing: stories, poems, emails, articles
- Research: gathers and summarizes information on a topic
- Brainstorming: generates ideas on request
- Translation: handles multiple languages
- Conversation: general chit-chat, no strong personality

Verdict: competent generalist, but flat — no distinct voice, feels like a default assistant.

## persona_prompt_v1
Gave the model a personal-assistant persona.
Verdict: it feels forced

## persona_prompt_v2
Adjusted to a professional-assistant tone, with more defined style and behavior.
Verdict: now the tone feels natural
## Repeating the experiments

The observations above are historical. Run these from the repository root with the current Ollama model. Use the same model and questions across runs.

- `python -m experiments.01_gemma2B_base` starts text chat without a persona.
- `python -m experiments.02_persona_prompt_v1` uses the first persona.
- `python -m nova` uses v2 in text mode.
- `python -m experiments.03_persona_prompt_v2` uses v2 with the optional voice stack.
