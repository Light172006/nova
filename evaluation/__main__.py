"""Run Nova's local evaluation suites with synthetic inputs."""

import argparse
import json
import platform
import subprocess
import statistics
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
from pydantic import ValidationError

from nova.ollama import LocalChat, ModelError, _check_local, endpoint_url, thinking_options
from nova.settings import Settings
from nova.voice_io import DEFAULT_VOICE

from .performance import performance_report, performance_rows
from .quality import blind_sheet, quality_report, quality_rows
from .voice import turn_rows, turn_report, voice_rows
from .routing import classifier_report, classify_cases, route_cases, routing_report

PACKAGE = Path(__file__).resolve().parent
RESULTS = PACKAGE / "results"
SUITES = ("routing", "recall", "restart", "coding", "edits", "persona", "performance", "voice", "turns")


def _command_output(*args: str) -> str | None:
    try:
        result = subprocess.run(
            args, cwd=PACKAGE.parent, capture_output=True, text=True, timeout=5, check=True,
        )
        return result.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def _inventory() -> tuple[str | None, list[dict], str]:
    with httpx.Client(
        base_url=endpoint_url(), trust_env=False, follow_redirects=False, timeout=5,
    ) as client:
        try:
            version = client.get("/api/version").raise_for_status().json()
            tags = client.get("/api/tags").raise_for_status().json()
        except (httpx.HTTPError, ValueError) as exc:
            return None, [], f"Local Ollama inventory unavailable ({type(exc).__name__})."
    if not isinstance(version, dict) or not isinstance(tags, dict) or not isinstance(tags.get("models"), list):
        return None, [], "Local Ollama returned an unexpected inventory response."
    return version.get("version"), [item for item in tags["models"] if isinstance(item, dict)], ""


def _evaluate_model(
    settings: Settings, inventory: list[dict], reason: str,
) -> tuple[dict, LocalChat | None]:
    requested = settings.local_model
    # Ollama uses :latest for bare names. Retain explicit tags and namespaces.
    canonical = requested if ":" in requested.rsplit("/", 1)[-1] else f"{requested}:latest"
    names = {requested, canonical}
    item = next(
        (model for model in inventory if (model.get("model") or model.get("name")) in names),
        None,
    )
    tag = (item.get("model") or item.get("name")) if item else requested
    settings = settings.model_copy(update={"local_model": tag})
    chat = None
    think = "not run"
    if not reason:
        if item is None:
            reason = f"Model {requested} is missing from the local Ollama inventory."
        else:
            try:
                info = _check_local(tag)
            except ModelError as exc:
                reason = str(exc)
            else:
                chat = LocalChat(settings)
                think = thinking_options(info).get("think", "omitted (Ollama default)")
    details = item.get("details") if item else None
    metadata = {
        "kind": "model",
        "requested": requested,
        "model": tag,
        "digest": item.get("digest") if item else None,
        "quantization": details.get("quantization_level") if isinstance(details, dict) else None,
        "settings": settings.model_dump(mode="json"),
        "classifier_options": {"think": think, "num_predict": 8, "temperature": 0},
        "preflight": "ready" if chat is not None else "not run",
        "reason": reason or None,
    }
    return metadata, chat


def voice_report(rows, performance):
    lines = []
    medians = {}
    for kind, label in [("stt", "Whisper transcription"), ("tts", "Piper first audio chunk")]:
        times = [row["duration_s"] for row in rows if row["kind"] == kind and row["status"] == "measured"]
        if times:
            medians[kind] = statistics.median(times)
            lines.append(f"- {label} — median {medians[kind]:.4g} s ({len(times)} samples).")
        reasons = dict.fromkeys(row["reason"] for row in rows
                                if row["kind"] == kind and row["status"] == "not run")
        lines.extend(f"- {label} — not run. {reason}" for reason in reasons)
    for model, samples in performance.items():
        generation = [row["wall_s"] for row in samples
                      if row["status"] == "measured" and row["mode"] == "warm" and row["shape"] == "short"]
        if generation and len(medians) == 2:
            total = sum(medians.values()) + statistics.median(generation)
            lines.append(f"- {model} voice turn — {total:.4g} s, sum of measured medians (Whisper + full LLM reply + Piper first chunk).")
        else:
            lines.append(f"- {model} voice turn sum — not run (missing one or more component timings).")
    return lines


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", required=True, metavar="TAG")
    parser.add_argument("--suite", choices=[*SUITES, "all"], nargs="+", default=["all"])
    parser.add_argument("--runs", type=int, help="repeats per case (performance uses at least 10 warm samples)")
    parser.add_argument("--voice-model", type=Path, default=DEFAULT_VOICE)
    parser.add_argument("--whisper-model", default="base", help="cached Whisper tag or local model directory")
    args = parser.parse_args(argv)
    if args.runs is not None and args.runs < 1:
        parser.error("--runs must be at least 1")
    try:
        configs = [Settings(local_model=tag) for tag in dict.fromkeys(args.models)]
    except ValidationError:
        parser.error("Use valid Ollama model tags.")

    suites = list(SUITES) if "all" in args.suite else list(dict.fromkeys(args.suite))
    repeat = args.runs or 1
    cases = route_cases() if "routing" in suites else []
    version, models, unavailable = _inventory()
    commit = _command_output("git", "rev-parse", "HEAD")
    gpu = _command_output("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader")
    run_info = {
        "kind": "run",
        "suite": suites[0] if len(suites) == 1 else suites,
        "case_data": [f"{suite}-v1.json" for suite in suites],
        "runs": repeat,
        "warm_runs": max(10, repeat) if "performance" in suites else None,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "ollama_version": version,
        "gpu_and_driver": gpu,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "git_commit": commit,
    }
    report = [
        "# Nova local evaluation",
        "",
        f"- Case data — {', '.join(run_info['case_data'])}.",
        f"- Commit — `{commit or 'not recorded'}`.",
        f"- Platform — {run_info['platform']}, Python {run_info['python']}.",
        f"- Ollama version — {version or 'not recorded'}.",
        f"- GPU and driver — {gpu.replace(chr(10), ' / ') if gpu else 'not recorded (nvidia-smi unavailable or failed)'}.",
        "- No web or Windows automation actions were dispatched.",
    ]
    RESULTS.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix=f"{suites[0]}-" if len(suites) == 1 else "evaluation-", dir=RESULTS))
    if cases:
        report.extend(["", *routing_report(cases)])
    manual = []
    performance = {}
    with (output / "results.jsonl").open("w", encoding="utf-8") as raw:
        for row in [run_info, *cases]:
            print(json.dumps(row, ensure_ascii=False), file=raw)
        def record(rows):
            saved = []
            for row in rows:
                print(json.dumps(row, ensure_ascii=False), file=raw, flush=True)
                saved.append(row)
            return saved

        def run_models(workspace):
            for settings in configs:
                if all(suite == "voice" for suite in suites):
                    break
                model, chat = _evaluate_model(settings, models, unavailable)
                record([model])
                tag, reason = model["model"], model["reason"] or ""
                if reason:
                    print(f"{tag} — not run. {reason}")
                report.extend([
                    "", f"## Model — {tag}", "",
                    f"- Digest — {model['digest'] or 'not recorded'}.",
                    f"- Quantization — {model['quantization'] or 'not recorded'}.",
                    f"- Thinking setting — {model['classifier_options']['think']}.",
                ])
                for suite in suites:
                    if suite != "voice" and not reason:
                        print(f"Running {suite} — {tag}.", flush=True)
                    if suite == "routing":
                        rows = record(classify_cases(cases, tag, chat, reason, repeat))
                        report.extend(["", f"### Classifier — {tag}", "", *classifier_report(rows)])
                    elif suite == "performance":
                        rows = record(performance_rows(tag, chat, reason, max(10, repeat)))
                        performance[tag] = rows
                        report.extend(["", "### Performance", "", *performance_report(rows)])
                    elif suite == "turns":
                        rows = record(turn_rows(tag, chat, reason, args.voice_model, args.whisper_model, repeat))
                        report.extend(["", "### Measured turns", "", *turn_report(rows)])
                    elif suite != "voice":
                        rows = record(quality_rows(suite, tag, chat, reason, repeat, workspace))
                        report.extend(["", f"### {suite.capitalize()}", "", *quality_report(rows)])
                        if suite == "persona":
                            manual.extend(rows)

        with tempfile.TemporaryDirectory(prefix="nova-eval-") as workspace:
            run_models(workspace)

        if blind_sheet(manual, output):
            report.extend(["", "Review `persona-blind.csv` before opening `persona-key.json`."])
        if "voice" in suites:
            print("Running voice fixtures.", flush=True)
            rows = record(voice_rows(args.voice_model, args.whisper_model, repeat))
            report.extend(["", "## Voice", "", *voice_report(rows, performance)])
    (output / "summary.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"Results: {output}")


if __name__ == "__main__":
    main()
