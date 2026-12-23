from nova.__main__ import main
from nova.settings import ROOT


if __name__ == "__main__":
    main(persona=ROOT / "agents/chat/persona_prompt_v1.txt")
