from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from nova.automation import Automation, AutomationError, Command, Window, Windows
from nova.chat import ChatSession
from nova.models import ModelManager
from nova.orchestrator import Orchestrator
from nova.settings import Settings


@pytest.fixture
def desktop(tmp_path):
    source = tmp_path / "Documents"
    source.mkdir()
    dest = tmp_path / "Archive"
    dest.mkdir()
    exe = tmp_path / "editor.exe"
    exe.touch()
    backend = Mock(spec=Windows)
    backend.battery.return_value = "Battery is 88%."
    backend.disk.return_value = "C has 20 GiB free."
    backend.audio.return_value = "Volume is 30%."
    backend.windows.return_value = (Window(5, 30, 50.0),)
    settings = Settings(
        automation={
            "enabled": True,
            "apps": {"editor": {"executable": str(exe), "args": ["--new-window"]}},
            "folders": {"Documents": str(source), "archive": str(dest)},
            "routines": {"start coding": ["editor", "Documents"]},
        }
    )
    manager = ModelManager(settings)
    manager.chat = Mock()
    manager.chat.generate.return_value = "chat"
    app = Orchestrator(ChatSession(manager))
    app.automation = Automation(settings.automation, backend)
    return app, backend, source, dest, exe


def test_launch_and_read_only_actions_stay_out_of_chat(desktop):
    app, backend, source, _, exe = desktop
    assert app.respond("Open Editor.").status == "success"
    assert app.respond("/open documents").status == "success"
    assert app.respond("how much battery is left?").result == "Battery is 88%."
    assert app.respond("how much space is free on C?").result == "C has 20 GiB free."
    assert app.respond("Set volume to 30 percent.").status == "success"
    assert app.respond("mute the speakers").status == "success"
    assert app.respond("/unmute").status == "success"
    backend.launch.assert_any_call(exe, ["--new-window"])
    backend.launch.assert_any_call(source, [])
    backend.disk.assert_called_once_with("c")
    backend.audio.assert_any_call("volume", "30")
    backend.audio.assert_any_call("mute", "mute")
    backend.audio.assert_any_call("mute", "unmute")
    assert not app.session.models.chat.generate.called


def test_allowlist_ranges_and_partial_routine(desktop):
    app, backend, *_ = desktop
    assert app.respond("open powershell.exe").status == "error"
    assert app.respond("/volume 200").status == "error"
    backend.audio.assert_not_called()
    backend.launch.assert_not_called()
    backend.launch.side_effect = [None, OSError()]
    result = app.respond("Start coding.")
    assert result.status == "partial"
    assert "editor: launch requested" in result.result
    assert "Documents: launch failed" in result.result


def test_close_uses_exact_preview_and_consumes_confirmation(desktop):
    app, backend, *_, exe = desktop
    preview = app.respond("close editor")
    assert preview.needs_followup and str(exe) in preview.result
    backend.close.assert_not_called()
    assert app.respond("/confirm").status == "success"
    backend.close.assert_called_once_with(exe, (Window(5, 30, 50.0),))
    assert app.respond("/confirm").status == "error"


@pytest.mark.parametrize("interruption", ["/cancel", "/reset", "/battery", "hello"])
def test_shutdown_cancel_or_intervening_input(desktop, interruption):
    app, backend, *_ = desktop
    assert app.respond("shut down my PC").needs_followup
    app.respond(interruption)
    assert app.respond("/confirm").status == "error"
    backend.shutdown.assert_not_called()
    app.respond("/shutdown")
    assert app.respond("/confirm").status == "success"
    backend.shutdown.assert_called_once()


def test_move_checks_scope_and_rejects_changed_or_existing_file(desktop, tmp_path):
    app, backend, source, dest, _ = desktop
    outside = tmp_path / "private.txt"
    outside.touch()
    assert app.respond(f'/move "{outside}" to "archive"').status == "error"
    file = source / "meeting notes.txt"
    file.write_text("original")
    command = f'/move "{file}" to "archive"'
    assert app.respond(command).needs_followup
    pending = app.pending
    backend.move.assert_not_called()
    file.write_text("updated")
    backend.move.side_effect = Windows().move
    assert "changed" in app.respond("/confirm").result
    assert file.exists() and not pending.move.destination.exists()
    assert app.respond(command).needs_followup
    (dest / file.name).write_text("keep me")
    assert "already exists" in app.respond("/confirm").result
    assert (dest / file.name).read_text() == "keep me"
    assert file.read_text() == "updated"


def test_disabled_or_unavailable_actions_stop_before_dispatch(desktop):
    app, backend, *_ = desktop
    disabled = Automation(Settings().automation, backend)
    result, pending = disabled.request(Command("shutdown"))
    assert result.status == "error" and pending is None
    backend.ensure_available.assert_not_called()
    backend.ensure_available.side_effect = AutomationError("Windows automation requires Windows.")
    assert app.respond("/shutdown").status == "error"
    backend.shutdown.assert_not_called()


def test_invalid_routine_cannot_contain_arbitrary_commands():
    with pytest.raises(ValidationError, match="configured app or folder"):
        Settings(automation={"routines": {"coding": ["shutdown /s"]}})


def test_confirm_moves_a_real_temporary_file(desktop):
    app, backend, source, dest, _ = desktop
    file = source / "sample.txt"
    file.write_text("content")
    backend.move.side_effect = Windows().move
    assert app.respond(f'/move "{file}" to "archive"').needs_followup
    assert file.exists() and not (dest / file.name).exists()
    assert app.respond("/confirm").status == "success"
    assert not file.exists() and (dest / file.name).read_text() == "content"


def test_closed_or_replaced_windows_need_a_fresh_preview(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    executable = tmp_path / "editor.exe"
    original = Window(10, 100, 123.0)
    backend = Windows()
    monkeypatch.setattr(backend, "windows", lambda path: (Window(10, 100, 124.0),))
    post = Mock()
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(WM_CLOSE=16))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(PostMessage=post))
    monkeypatch.setitem(
        sys.modules,
        "win32process",
        SimpleNamespace(
            GetWindowThreadProcessId=lambda handle: (1, 100),
        ),
    )
    with pytest.raises(AutomationError, match="changed"):
        backend.close(executable, (original,))
    post.assert_not_called()

    monkeypatch.setattr(backend, "windows", lambda path: (original,))
    backend.close(executable, (original,))
    post.assert_called_once_with(10, 16, 0, 0)
