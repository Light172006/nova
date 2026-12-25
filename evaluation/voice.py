"""Time cached voice models using fixed synthetic audio, without audio devices."""

import wave
from time import perf_counter

from .quality import CASES, load_cases


def voice_rows(piper_model, whisper_model, runs):
    cases = load_cases("voice")
    stt = tts = None
    stt_reason = "Whisper unavailable."
    tts_reason = "Piper unavailable."
    try:
        from voice.stt import STT

        stt = STT(model_size=whisper_model, local_files_only=True)
    except Exception as exc:
        stt_reason = f"Cached Whisper model or dependencies unavailable ({type(exc).__name__})."
    if piper_model.is_file() and piper_model.with_suffix(".onnx.json").is_file():
        try:
            import onnxruntime

            from voice.tts import TextToSpeech

            onnxruntime.disable_telemetry_events()
            tts = TextToSpeech(str(piper_model))
        except Exception as exc:
            tts_reason = f"Piper could not load ({type(exc).__name__})."
    else:
        tts_reason = "Local Piper .onnx or .onnx.json is missing."
    for repeat in range(1, runs + 1):
        for case in cases:
            for kind, adapter, reason in [("stt", stt, stt_reason), ("tts", tts, tts_reason)]:
                row = {"kind": kind, "id": case["id"], "run": repeat,
                       "voice_model": whisper_model if kind == "stt" else piper_model.name}
                if adapter is None:
                    yield {**row, "status": "not run", "reason": reason}
                    continue
                try:
                    if kind == "stt":
                        result = _transcribe(adapter, CASES / case["wav"])
                    else:
                        start = perf_counter()
                        chunks = adapter.audio_chunks(case["text"])
                        try:
                            next(chunk for chunk in chunks if len(chunk))
                            result = {"duration_s": perf_counter() - start}
                        finally:
                            chunks.close()
                except Exception as exc:
                    yield {**row, "status": "not run", "reason": f"Voice measurement failed ({type(exc).__name__})."}
                else:
                    yield {**row, **result, "status": "measured"}


def _transcribe(stt, path):
    import numpy as np

    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (16000, 1, 2):
            raise ValueError("Expected 16 kHz mono PCM16.")
        audio = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2").astype(np.float32) / 32768
    start = perf_counter()
    transcript = stt.transcribe(audio)
    return {"duration_s": perf_counter() - start, "transcript": transcript}
