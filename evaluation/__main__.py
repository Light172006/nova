"""Run Nova's local evaluation suites with synthetic inputs."""

import argparse
import json
import platform
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import httpx
from pydantic import ValidationError

from nova.ollama import LocalChat, ModelError, _check_local
from nova.settings import Settings

from .routing import CASES, classifier_report, classify_cases, route_cases, routing_report

PACKAGE = Path(__file__).resolve().parent
RESULTS = PACKAGE / "results"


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
        base_url="http://127.0.0.1:11434", trust_env=False, follow_redirects=False, timeout=5,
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
    settings: Settings, inventory: list[dict], reason: str, cases: list[dict], runs: int,
) -> tuple[dict, list[dict]]:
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
    if not reason:
        if item is None:
            reason = f"Model {requested} is missing from the local Ollama inventory."
        else:
            try:
                _check_local(tag)
            except ModelError as exc:
                reason = str(exc)
            else:
                chat = LocalChat(settings)
    details = item.get("details") if item else None
    metadata = {
        "kind": "model",
        "requested": requested,
        "model": tag,
        "digest": item.get("digest") if item else None,
        "quantization": details.get("quantization_level") if isinstance(details, dict) else None,
        "settings": settings.model_dump(mode="json"),
        "classifier_options": {"think": "omitted (Ollama default)", "num_predict": 8, "temperature": 0},
        "preflight": "ready" if chat is not None else "not run",
        "reason": reason or None,
    }
    return metadata, list(classify_cases(cases, tag, chat, reason, runs))


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--models", nargs="+", required=True, metavar="TAG")
    parser.add_argument("--suite", choices=["routing"], default="routing")
    parser.add_argument("--runs", type=int, default=1, help="classifier repeats per model and case")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be at least 1")
    try:
        configs = [Settings(local_model=tag) for tag in dict.fromkeys(args.models)]
    except ValidationError:
        parser.error("Use valid Ollama model tags.")

    cases = route_cases()
    version, models, unavailable = _inventory()
    commit = _command_output("git", "rev-parse", "HEAD")
    gpu = _command_output("nvidia-smi", "--query-gpu=name,driver_version", "--format=csv,noheader")
    run_info = {
        "kind": "run",
        "suite": args.suite,
        "case_data": CASES.name,
        "runs": args.runs,
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "ollama_version": version,
        "gpu_and_driver": gpu,
        "platform": platform.platform(),
        "python": platform.python_version(),
        "git_commit": commit,
    }
    report = [
        "# Nova routing evaluation",
        "",
        f"- Case data — `{CASES.name}`.",
        f"- Commit — `{commit or 'not recorded'}`.",
        f"- Platform — {run_info['platform']}, Python {run_info['python']}.",
        f"- Ollama version — {version or 'not recorded'}.",
        f"- GPU and driver — {gpu.replace(chr(10), ' / ') if gpu else 'not recorded (nvidia-smi unavailable or failed)'}.",
        "- Only routing decisions were evaluated. No actions or answers were dispatched.",
        "",
        *routing_report(cases),
    ]
    RESULTS.mkdir(parents=True, exist_ok=True)
    output = Path(tempfile.mkdtemp(prefix="routing-", dir=RESULTS))
    with (output / "results.jsonl").open("w", encoding="utf-8") as raw:
        for row in [run_info, *cases]:
            print(json.dumps(row, ensure_ascii=False), file=raw)
        for settings in configs:
            model, rows = _evaluate_model(settings, models, unavailable, cases, args.runs)
            for row in [model, *rows]:
                print(json.dumps(row, ensure_ascii=False), file=raw)
            if model["reason"]:
                print(f"{model['model']} — not run. {model['reason']}")
            report.extend([
                "",
                f"## Classifier — {model['model']}",
                "",
                f"- Digest — {model['digest'] or 'not recorded'}.",
                f"- Quantization — {model['quantization'] or 'not recorded'}.",
                "- Thinking setting — omitted (Ollama default). Output budget — 8 tokens.",
                *classifier_report(rows),
            ])
    (output / "summary.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    print(f"Results: {output}")


if __name__ == "__main__":
    main()
