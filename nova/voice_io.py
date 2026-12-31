"""Optional audio adapters for the interactive CLI."""

from pathlib import Path
from typing import TYPE_CHECKING

from .local_paths import require_local_path
from .settings import ROOT

if TYPE_CHECKING:
    from voice.stt import STT
    from voice.tts import TextToSpeech

DEFAULT_VOICE = ROOT / "voice/models/en_US-libritts-high.onnx"


class VoiceIO:
    def __init__(self, model_path: Path | None = None):
        self.model_path = model_path if model_path is not None else DEFAULT_VOICE
        self._stt: STT | None = None
        self._tts: TextToSpeech | None = None

    def listen(self) -> str:
        try:
            if self._stt is None:
                from voice.stt import STT

                self._stt = STT(local_files_only=True)
            text = self._stt.listen().strip()
        except ImportError:
            print("Microphone unavailable. Install requirements-voice.txt, or type your message.")
            return ""
        except Exception:
            print("Could not record or transcribe. Check the microphone and cached Whisper model.")
            return ""
        if not text:
            print("No speech detected.")
        return text

    def say(self, text: str) -> None:
        # Keep source URLs available in the terminal without reading them aloud.
        spoken = text.split("\nSources\n", 1)[0]
        try:
            if self._tts is None:
                require_local_path(self.model_path.absolute())
                require_local_path(Path(f"{self.model_path}.json").absolute())
                if not self.model_path.is_file() or not Path(f"{self.model_path}.json").is_file():
                    print("Speech output unavailable. Check the Piper .onnx and .onnx.json files.")
                    return
                from voice.tts import TextToSpeech

                self._tts = TextToSpeech(model_path=str(self.model_path))
            self._tts.speak_stream(spoken)
        except ImportError:
            print("Speech output unavailable. Install requirements-voice.txt.")
        except Exception:
            print("Could not play audio. Check Piper and the default output device.")
