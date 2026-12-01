from datetime import datetime
from pathlib import Path



from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain.agents.middleware import ModelFallbackMiddleware
from langchain.chat_models import init_chat_model

try:
    from agents.web.tools import get_datetime, web_search, fetch_page
except ModuleNotFoundError:
    from tools import get_datetime, web_search, fetch_page

load_dotenv()
MODEL_NAME = "google_genai:gemini-3.1-flash-lite"
FALLBACK_MODELS = [
    "google_genai:gemini-3.5-flash-lite",   # Very fast, high-throughput lightweight model
    "google_genai:gemini-3-flash-preview",  # Base Gemini 3 Flash speed
    "google_genai:gemini-3.6-flash",        # Balanced speed and multimodal performance
    "google_genai:gemini-3.8-flash",        # High-capability workhorse for agents and tools
    "google_genai:gemini-4-hydrogen",       # Most capable free-tier model (slightly higher latency)
]

PROMPT_PATH = Path(__file__).with_name("persona_prompt.txt")


def load_system_prompt() -> str:
    template = PROMPT_PATH.read_text(encoding="utf-8")
    current_dt = datetime.now().strftime("%Y-%m-%d %H:%M")
    return template.replace("{current_datetime}", current_dt)


def create_web_agent(model=MODEL_NAME):
    primary = init_chat_model(model) if isinstance(model, str) else model
    fallbacks = [init_chat_model(m) for m in FALLBACK_MODELS if m != model]
    return create_agent(
        model=primary,
        tools=[get_datetime,web_search,fetch_page],
        system_prompt=load_system_prompt(),
        middleware=[ModelFallbackMiddleware(*fallbacks)],
    )


def main() -> None:
    agent = create_web_agent()

    while True:
        query = input("You: ").strip()
        if query.lower() in {"exit", "quit"}:
            break
        if not query:
            continue

        result = agent.invoke({"messages": [{"role": "user", "content": query}]})
        print(result["messages"][-1].text)


if __name__ == "__main__":
    main()
