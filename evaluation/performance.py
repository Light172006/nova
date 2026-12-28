"""Measure live local generation and its hardware footprint."""

import math
import random
import shutil
import statistics
import subprocess
import threading
from contextlib import closing
from time import perf_counter

import httpx

from nova.ollama import LocalChat, ModelError, _post

from .quality import load_cases

_SERVER = "http://127.0.0.1:11434"
_METRICS = ("total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration",
            "eval_count", "eval_duration")


def _running(tag):
    try:
        response = httpx.get(f"{_SERVER}/api/ps", trust_env=False, follow_redirects=False, timeout=5)
        return next((item for item in response.raise_for_status().json()["models"]
                     if (item.get("model") or item.get("name")) == tag), None)
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        raise ModelError("Ollama residency could not be checked.") from exc


def _gpu_mib():
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=3, check=True,
        )
        used = [int(line.strip()) for line in result.stdout.splitlines()]
        return sum(used) if used else None
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _generate(chat, prompt, *, calibration=False):
    start = perf_counter()
    first = None
    usage = {}
    thinking_observed = False
    with closing(chat.stream_generation([{"role": "user", "content": prompt}])) as chunks:
        for chunk in chunks:
            now = perf_counter()
            message = chunk.get("message") or {}
            thinking_observed |= bool(message.get("thinking"))
            if first is None and message.get("content"):
                first = now - start
            if chunk.get("done") is True:
                usage = {key: chunk.get(key) for key in _METRICS}
    total = perf_counter() - start
    if first is None and not calibration:
        raise ModelError("Generation returned no visible token.")
    count, elapsed = usage["eval_count"], usage["eval_duration"]
    return {
        "first_token_s": first, "wall_s": total,
        "tokens_per_s": count * 1e9 / elapsed if count is not None and elapsed else None,
        "ollama": usage, "thinking_observed": thinking_observed,
    }


def _sample(chat, prompt):
    baseline = _gpu_mib() if shutil.which("nvidia-smi") else None
    samples = []
    finished = threading.Event()

    def sample():
        while not finished.is_set():
            value = _gpu_mib()
            if value is not None:
                samples.append(value)
            finished.wait(0.05)

    sampler = threading.Thread(target=sample, daemon=True) if baseline is not None else None
    if sampler is not None:
        sampler.start()
    try:
        row = _generate(chat, prompt)
    finally:
        if sampler is not None:
            finished.set()
            sampler.join()
    try:
        resident = _running(chat.settings.local_model)
    except ModelError:
        resident = None
    peak = max(samples) if samples else None
    vram = resident.get("size_vram") if resident else None
    size = resident.get("size") if resident else None
    return {
        **row, "gpu_idle_mib": baseline, "gpu_peak_mib": peak,
        "gpu_delta_mib": peak - baseline if peak is not None else None,
        "gpu_samples": len(samples), "size_vram_bytes": vram,
        "ollama_size_bytes": size,
        "partly_on_cpu": 0 < vram < size if vram is not None and size is not None else None,
        "cpu_only": vram == 0 if vram is not None and size is not None else None,
    }


def _near_prompt(chat, task):
    settings = chat.settings
    calibration = LocalChat(settings.model_copy(update={"max_new_tokens": 1}))
    context = settings.context_tokens
    ceiling = min(int(context * 0.92), context - settings.max_new_tokens)
    minimum = math.ceil(context * 0.80)
    if ceiling < minimum:
        raise ModelError("Insufficient space for both a near-context prompt and the reply.")
    # Counts saturate when Ollama truncates a request. Search in padding
    # units, halving the bracket even if multiple probes report the same cap.
    lower, upper = 1, context * 2
    count = max(1, context // 4)
    margin = (ceiling - minimum) // 4
    while lower <= upper:
        prompt = _large_text(count, task, seed=0)
        observed = _generate(calibration, prompt, calibration=True)["ollama"]["prompt_eval_count"]
        if not observed:
            break
        if minimum + margin <= observed <= ceiling - margin:
            return count
        if observed > ceiling - margin:
            upper = count - 1
        else:
            lower = count + 1
        count = (lower + upper) // 2
    raise ModelError("Could not calibrate a near-context prompt from Ollama's prompt token count.")


def _large_text(count, task, seed):
    randomizer = random.Random(seed)
    values = " ".join(str(randomizer.randrange(1000)) for _ in range(count))
    return f"{values}\n{task}"


def performance_rows(tag, chat, reason, runs):
    prompts = {item["id"]: item["text"] for item in load_cases("performance")}
    count = None
    near_reason = reason
    for mode, shape, repetitions in [("cold", "short", 1), ("warm", "short", runs), ("warm", "near-context", runs)]:
        if shape == "near-context" and chat is not None:
            try:
                count = _near_prompt(chat, prompts[shape])
            except ModelError as exc:
                near_reason = str(exc)
        for repeat in range(1, repetitions + 1):
            base = {"kind": "performance", "model": tag, "mode": mode, "shape": shape, "run": repeat}
            skipped = reason if chat is None else near_reason if shape == "near-context" and count is None else ""
            if skipped:
                yield {**base, "status": "not run", "reason": skipped}
                continue
            try:
                if mode == "cold":
                    if _running(tag) is not None:
                        _post("chat", tag, messages=[], keep_alive=0, stream=False)
                    if _running(tag) is not None:
                        raise ModelError("Requested model stayed loaded. A cold sample could not be verified.")
                elif _running(tag) is None:
                    _generate(chat, prompts["short"])
                    if _running(tag) is None:
                        raise ModelError("Requested model did not stay resident for a warm sample.")
                prompt = prompts[shape]
                if count is not None and shape == "near-context":
                    prompt = _large_text(count, prompt, seed=repeat)
                result = _sample(chat, prompt)
            except ModelError as exc:
                yield {**base, "status": "not run", "reason": str(exc)}
            else:
                ctx = chat.settings.context_tokens
                tokens = result["ollama"]["prompt_eval_count"]
                fraction = tokens / ctx if tokens is not None else None
                status = {"status": "measured"}
                if shape == "near-context":
                    if fraction is None or fraction < 0.80:
                        status = {"status": "not run", "reason": "The observed prompt did not reach 80% of context."}
                    elif tokens > ctx - chat.settings.max_new_tokens:
                        status = {"status": "not run", "reason": "Too little context remained for the reply."}
                yield {**base, **result, **status, "prompt_context_fraction": fraction}


def performance_report(rows):
    lines = []
    for mode, shape in dict.fromkeys((row["mode"], row["shape"]) for row in rows):
        subset = [row for row in rows if row["mode"] == mode and row["shape"] == shape]
        measured = [row for row in subset if row["status"] == "measured"]
        lines.append(f"- {mode.capitalize()} {shape} — {len(measured)}/{len(subset)} measured.")
        reasons = dict.fromkeys(row["reason"] for row in subset if row["status"] == "not run")
        lines.extend(f"  - Not run — {reason}" for reason in reasons)
        for key in ("first_token_s", "wall_s", "tokens_per_s", "gpu_idle_mib", "gpu_peak_mib",
                    "gpu_delta_mib", "size_vram_bytes", "prompt_context_fraction"):
            values = sorted(row[key] for row in measured if row[key] is not None)
            if not values:
                if measured:
                    lines.append(f"  - {key} — not run (measurement unavailable).")
                continue
            if mode == "cold":
                detail = f"{values[0]:.4g}"
            else:
                p95 = f"{values[math.ceil(len(values) * .95) - 1]:.4g}" if len(values) >= 10 else "not run (fewer than 10 samples)"
                detail = f"median {statistics.median(values):.4g}, p95 {p95}"
            lines.append(f"  - {key} — {detail} ({len(values)} samples).")
        if any(row["partly_on_cpu"] for row in measured):
            lines.append("  - Ollama reported partial CPU placement.")
        if any(row["cpu_only"] for row in measured):
            lines.append("  - Ollama reported CPU-only placement for at least one sample.")
    return lines
