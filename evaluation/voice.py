"""Time cached voice models using fixed synthetic audio, without audio devices."""

import statistics
import wave
from time import perf_counter

from nova.chat import ChatSession
from nova.models import ModelError, ModelManager
from nova.orchestrator import Orchestrator, route
from nova.settings import Settings

from .quality import CASES, load_cases


def _adapters(piper_model, whisper_model):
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
    return stt, tts, stt_reason, tts_reason


def voice_rows(piper_model, whisper_model, runs):
    cases = load_cases("voice")
    stt, tts, stt_reason, tts_reason = _adapters(piper_model, whisper_model)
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


def timed_turn(app, case, stt=None, tts=None):
    """One wall clock spans input through text completion or first generated audio."""
    start = perf_counter()
    text = case["text"] if stt is None else _transcribe(stt, CASES / case["wav"])["transcript"]
    if text.startswith("/") or route(text).action not in {"chat", "classify"}:
        raise ModelError("The synthetic input did not route to a local conversation.")
    response = app.respond(text)
    if response.status != "success":
        raise ModelError("The local turn failed.")
    if tts is not None:
        chunks = tts.audio_chunks(response.result)
        try:
            next(chunk for chunk in chunks if len(chunk))
        finally:
            chunks.close()
    return {"wall_s": perf_counter() - start}


def turn_rows(tag, chat, reason, piper_model, whisper_model, runs):
    stt = tts = None
    if chat is not None:
        stt, tts, stt_error, tts_error = _adapters(piper_model, whisper_model)
        manager = ModelManager(Settings(local_model=tag))
        manager.chat = chat
    for repeat in range(1, runs + 1):
        for case in load_cases("turns"):
            for mode in ("text", "voice"):
                row = {"kind": "turns", "model": tag, "id": case["id"], "run": repeat, "mode": mode}
                if chat is None:
                    yield {**row, "status": "not run", "reason": reason}
                    continue
                if mode == "voice" and (stt is None or tts is None):
                    yield {**row, "status": "not run", "reason": stt_error if stt is None else tts_error}
                    continue
                app = Orchestrator(ChatSession(manager))
                try:
                    timing = timed_turn(app, case, stt, tts) if mode == "voice" else timed_turn(app, case)
                except Exception as exc:
                    yield {**row, "status": "not run", "reason": f"Turn failed ({type(exc).__name__})."}
                else:
                    yield {**row, "status": "measured", **timing}


def turn_report(rows):
    for mode, label in [("text", "Text to complete reply"), ("voice", "WAV to first audio chunk")]:
        subset = [row for row in rows if row["mode"] == mode]
        times = [row["wall_s"] for row in subset if row["status"] == "measured"]
        detail = f"median {statistics.median(times):.4g} s" if times else "not run"
        yield f"- {label} — {detail} ({len(times)}/{len(subset)} measured)."
        for reason in dict.fromkeys(row["reason"] for row in subset if row["status"] == "not run"):
            yield f"  - Not run — {reason}"
