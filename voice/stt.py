import math

import numpy as np
from faster_whisper import WhisperModel
from faster_whisper.vad import get_speech_timestamps


class STT:
    def __init__(self, model_size="base", device="cpu", compute_type="int8", *, local_files_only=False):
        # base/int8 on CPU: good accuracy/speed tradeoff, zero GPU contention
        # bump to "small" if accuracy is rough for your mic/accent, at ~2x latency cost
        self.model = WhisperModel(
            model_size, device=device, compute_type=compute_type, local_files_only=local_files_only,
        )
        self.sample_rate = 16000

    def record_until_silence(self, max_seconds=15, silence_ms=800):
        """
        Records from mic, stops once VAD detects `silence_ms` of trailing silence.
        Returns raw float32 numpy audio at 16kHz.
        """
        import sounddevice as sd

        chunk_duration = 0.5  # seconds per chunk fed to VAD
        chunk_samples = int(self.sample_rate * chunk_duration)
        buffer = []
        silence_chunks = 0
        max_silence_chunks = max(1, math.ceil(silence_ms / (chunk_duration * 1000)))
        speech_detected = False

        with sd.InputStream(samplerate=self.sample_rate, channels=1, dtype="float32") as stream:
            for _ in range(math.ceil(max_seconds / chunk_duration)):
                chunk, _ = stream.read(chunk_samples)
                chunk = chunk.flatten()
                buffer.append(chunk)

                if get_speech_timestamps(chunk, sampling_rate=self.sample_rate):
                    speech_detected = True
                    silence_chunks = 0
                elif speech_detected:
                    silence_chunks += 1
                    if silence_chunks >= max_silence_chunks:
                        break

        return np.concatenate(buffer) if speech_detected else np.empty(0, dtype=np.float32)

    def transcribe(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(audio, language="en", beam_size=5)
        return " ".join(seg.text.strip() for seg in segments)

    def listen(self) -> str:
        """Convenience wrapper: record + transcribe in one call."""
        audio = self.record_until_silence()
        return self.transcribe(audio) if audio.size else ""
