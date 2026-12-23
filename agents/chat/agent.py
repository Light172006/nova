"""Standalone voice prototype. Use python -m nova for text-only chat."""
from nova.chat import ChatSession, GREETING
from nova.models import ModelManager
from nova.settings import ROOT, load_settings


def main():
    from agents.chat.memory import ConversationalMemory
    from voice.stt import STT
    from voice.tts import TextToSpeech

    session = ChatSession(ModelManager(load_settings()))
    memory = ConversationalMemory()
    stt = STT()
    tts = TextToSpeech(model_path=str(ROOT / "voice/models/en_US-libritts-high.onnx"))
    print(f"Nova: {GREETING}")
    tts.speak(GREETING, speaker_id=650)

    while True:
        text = input("You: ").strip()
        if text.lower() == "exit":
            break
        if text.lower() == "reset":
            session.reset()
            continue
        if text == "record":
            text = stt.listen().strip()
            print(text)
        if not text:
            continue
        recalled = memory.format_context_block(memory.retrieve_relevant(query=text))
        reply = session.respond(text, recalled=recalled)
        print(f"Nova: {reply.result}")
        if reply.status == "success":
            tts.speak(reply.result.replace("*", ""), speaker_id=850)


if __name__ == "__main__":
    main()
