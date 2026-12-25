import json
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from nova import __main__ as cli
from nova import coding
from nova.chat import ChatSession
from nova.models import ModelManager
from nova.orchestrator import Orchestrator
from nova.settings import Settings


@pytest.fixture
def workflow(tmp_path):
    models = ModelManager(Settings(coding_workspace=str(tmp_path)))
    models.chat = Mock()
    models.chat.propose_code.return_value = "  updated"
    progress = Mock()
    return Orchestrator(ChatSession(models), progress=progress), models.chat, progress


def test_selected_range_only_and_exact_approved_write(tmp_path, workflow):
    app, model, progress = workflow
    target = tmp_path / "app.py"
    original = b"before private\r\n  original\r\nafter private\r\n"
    target.write_bytes(original)
    app.session.memory = Mock()
    history = app.session.history.copy()

    preview = app.respond("/code app.py:2-2 | update the line")
    assert preview.needs_followup
    assert "@@ -2 +2 @@" in preview.result
    assert "-  original\n+  updated" in preview.result
    assert "private" not in preview.result
    prompt = json.loads(model.propose_code.call_args.args[0][-1]["content"])
    assert prompt["excerpt"] == "  original\r\n"
    assert target.read_bytes() == original
    progress.assert_not_called()

    def check_progress(message):
        assert message == "Editing app.py…"
        assert target.read_bytes() == original

    progress.side_effect = check_progress
    result = app.respond("/confirm")
    assert result.result == "Task completed — app.py updated."
    assert target.read_bytes() == b"before private\r\n  updated\r\nafter private\r\n"
    assert app.session.history == history and not app.session.memory.mock_calls
    assert app.respond("/confirm").status == "error"
    progress.assert_called_once()
    model.propose_code.assert_called_once()


def test_cli_creation_prints_progress_and_completion(tmp_path, workflow, monkeypatch, capsys):
    app, model, _ = workflow
    target = tmp_path / "notes with spaces.txt"
    monkeypatch.setattr(cli, "load_settings", lambda _: app.session.models.settings)
    monkeypatch.setattr(cli, "ModelManager", lambda _: app.session.models)
    monkeypatch.setattr(sys, "argv", ["nova", "--text"])
    inputs = iter(["/code notes with spaces.txt | write a note", "/confirm", "/exit"])
    monkeypatch.setattr("builtins.input", lambda _: next(inputs))

    cli.main()

    output = capsys.readouterr().out
    assert output.index("--- /dev/null") < output.index("Creating notes with spaces.txt…")
    assert output.index("Creating notes with spaces.txt…") < output.index("Task completed")
    assert target.read_bytes() == b"  updated\n"
    assert json.loads(model.propose_code.call_args.args[0][-1]["content"])["excerpt"] == ""


@pytest.mark.parametrize("interrupt", ["/cancel", "/reset", "/help", "/draft topic"])
def test_unconfirmed_creation_leaves_no_file(tmp_path, workflow, interrupt):
    app, _, progress = workflow
    assert app.respond("/code new.py | add hello").needs_followup
    app.respond(interrupt)
    assert app.respond("/confirm").status == "error"
    assert not (tmp_path / "new.py").exists()
    progress.assert_not_called()


@pytest.mark.parametrize("creating", [False, True])
def test_changed_target_requires_new_preview(tmp_path, workflow, creating):
    app, _, progress = workflow
    target = tmp_path / "app.py"
    if creating:
        command = "/code app.py | new file"
    else:
        target.write_text("original")
        command = "/code app.py:1-1 | edit file"
    assert app.respond(command).needs_followup
    target.write_text("changed elsewhere")
    assert "Run /code again" in app.respond("/confirm").result
    assert target.read_text() == "changed elsewhere"
    progress.assert_not_called()


@pytest.mark.parametrize("path", ["../outside", r"..\outside", "C:/outside", ".git/config",
                                 "NUL.txt", "missing/new.py", "/absolute"])
def test_unsafe_paths_rejected_before_model(workflow, path):
    app, model, _ = workflow
    assert app.respond(f"/code {path} | make a change").status == "error"
    model.propose_code.assert_not_called()


def test_does_not_follow_symlink(tmp_path, workflow):
    app, model, _ = workflow
    target = tmp_path / "original.txt"
    target.write_text("original")
    link = tmp_path / "link.txt"
    try:
        link.symlink_to(target)
    except OSError:
        pytest.skip("Symlink creation is unavailable.")
    assert app.respond("/code link.txt:1-1 | edit").status == "error"
    model.propose_code.assert_not_called()


@pytest.mark.parametrize("path", ["app.py", "app.py:2-2", "app.py:3-1", "new.py:1-1"])
def test_existing_edits_require_valid_range(tmp_path, workflow, path):
    app, model, _ = workflow
    (tmp_path / "app.py").write_text("first\n")
    assert app.respond(f"/code {path} | edit").status == "error"
    model.propose_code.assert_not_called()


def test_write_failure_preserves_original_and_cleans_up(tmp_path, workflow, monkeypatch):
    app, _, progress = workflow
    target = tmp_path / "app.py"
    target.write_text("original")
    assert app.respond("/code app.py:1-1 | edit").needs_followup
    monkeypatch.setattr(coding.os, "replace", Mock(side_effect=PermissionError))
    assert app.respond("/confirm").status == "error"
    assert app.respond("/confirm").status == "error"
    progress.assert_called_once_with("Editing app.py…")
    assert target.read_text() == "original"
    assert list(tmp_path.iterdir()) == [target]


def test_disabled_by_default(tmp_path):
    models = ModelManager(Settings())
    models.chat = Mock()
    app = Orchestrator(ChatSession(models))
    assert "disabled" in app.respond("/code new.py | add hello").result
    assert app.respond("/confirm").status == "error"
    assert not list(tmp_path.iterdir())
    models.chat.propose_code.assert_not_called()


def test_deletion_preview_preserves_absence_of_final_newline(tmp_path, workflow):
    app, model, _ = workflow
    target = tmp_path / "sample.txt"
    target.write_bytes(b"keep\nremove")
    model.propose_code.return_value = ""
    preview = app.respond("/code sample.txt:2-2 | remove the line")
    assert "-remove\n\\ No newline at end of file" in preview.result
    assert app.respond("/confirm").status == "success"
    assert target.read_bytes() == b"keep\n"


def test_late_creation_race_does_not_overwrite(tmp_path, workflow, monkeypatch):
    app, _, _ = workflow
    path = tmp_path / "new.txt"
    check_current = app.editor._check_current

    def create_on_commit(edit):
        check_current(edit)
        if any(tmp_path.iterdir()):
            path.write_bytes(b"another writer")

    monkeypatch.setattr(app.editor, "_check_current", create_on_commit)
    assert app.respond("/code new.txt | create a note").needs_followup
    assert app.respond("/confirm").status == "error"
    assert path.read_bytes() == b"another writer"
    assert list(tmp_path.iterdir()) == [path]


def test_web_preview_replaces_pending_edit(tmp_path, workflow, monkeypatch):
    app, _, progress = workflow
    app.session.models.settings = Settings(
        coding_workspace=str(tmp_path), allow_web=True, allow_cloud=True,
    )
    preview = app.respond("/code new.txt | create a note")
    assert preview.needs_followup
    research = Mock(return_value=preview)
    monkeypatch.setattr(app, "_research", research)

    assert app.respond("Search the web for Python release notes").needs_followup
    app.respond("/confirm")

    research.assert_called_once_with("Python release notes")
    assert not (tmp_path / "new.txt").exists()
    progress.assert_not_called()


@pytest.mark.parametrize("limit", [200, 1024])
def test_calculator_proposal_uses_coding_budget_and_waits_for_approval(tmp_path, monkeypatch, limit):
    import httpx

    calculator = (
        "import operator\n\n"
        "OPERATIONS = {'+': operator.add, '-': operator.sub, '*': operator.mul, "
        "'/': operator.truediv}\n\n"
        "def main():\n"
        "    left, operation, right = input('Expression: ').split()\n"
        "    print(OPERATIONS[operation](float(left), float(right)))\n\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )
    coding_budgets = []

    def post(url, **kwargs):
        if url.endswith("/show"):
            return httpx.Response(200, json={"details": {"family": "gemma2"}})
        budget = kwargs["json"]["options"]["num_predict"]
        coding_budgets.append(budget)
        if budget < 500:
            return httpx.Response(200, json={"done_reason": "length"})
        return httpx.Response(200, json={
            "done_reason": "stop", "message": {"content": json.dumps({"replacement": calculator})},
        })

    monkeypatch.setattr(httpx, "post", post)
    settings = Settings(coding_workspace=str(tmp_path), coding_max_new_tokens=limit)
    app = Orchestrator(ChatSession(ModelManager(settings)))
    path = tmp_path / "app.py"

    preview = app.respond("/code app.py | make a simple calculator")
    assert coding_budgets == [limit]
    assert not path.exists()
    if limit == 200:
        assert preview.status == "error" and "truncated" in preview.result
        assert app.respond("/confirm").status == "error"
        assert not path.exists()
    else:
        assert preview.needs_followup and "+import operator" in preview.result
        assert app.respond("/confirm").status == "success"
        assert path.read_text() == calculator


def test_path_and_handle_metadata_can_differ(tmp_path, workflow, monkeypatch):
    app, _, _ = workflow
    target = tmp_path / "p1.c"
    target.write_bytes(b"keep\nold\nkeep\n")
    real_fstat = coding.os.fstat

    def fstat(fd):
        info = real_fstat(fd)
        if info.st_ino != target.lstat().st_ino:
            return info
        # Simulate Windows reporting a different identity and mode via the handle.
        result = dict(
            (field, getattr(info, field))
            for field in ("st_dev", "st_ino", "st_mode", "st_size", "st_mtime_ns", "st_ctime_ns")
        )
        result["st_ino"] += 1
        result["st_mode"] ^= 0o111
        return SimpleNamespace(**result)

    monkeypatch.setattr(coding.os, "fstat", fstat)
    assert app.respond("/code p1.c:2-2 | update the line").needs_followup
    assert app.respond("/confirm").status == "success"
    assert target.read_bytes() == b"keep\n  updated\nkeep\n"


@pytest.mark.parametrize("path,language,source,expected", [
    ("p1.c", "c", 'printf("Factorial: %d\n", 120);', r'printf("Factorial: %d\n", 120);'),
    ("p2.c", "c", 'printf("Prime: %d\n", 2);', r'printf("Prime: %d\n", 2);'),
    ("p3.cpp", "cpp", 'std::cout << "Derived";', 'std::cout << "Derived";'),
])
def test_c_family_preview_and_write_remove_model_formatting(tmp_path, workflow, path, language, source, expected):
    app, model, _ = workflow
    fence = chr(96) * 3
    model.propose_code.return_value = f"{fence}{language}\n{source}\n{fence}"
    preview = app.respond(f"/code {path} | write an example")
    assert preview.needs_followup and f"+{expected}" in preview.result
    assert fence not in preview.result
    assert app.respond("/confirm").status == "success"
    assert (tmp_path / path).read_bytes() == expected.encode() + b"\n"


def test_cpp_normalization_preserves_valid_multiline_constructs():
    from nova.source_format import normalize_source

    source = (
        '// a quoted "comment\n'
        '/* "another\ncomment" */\n'
        'const auto raw = R"tag(hello\nworld)tag";\n'
        'const auto continued = "line\\\ncontinuation";\n'
        'const auto escaped = "hello\\nworld";\n'
    )
    assert normalize_source(".cpp", source) == source
    markdown = "~~~cpp\n" + source + "~~~"
    assert normalize_source(".md", markdown) == markdown
