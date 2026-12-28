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


def test_packaged_app_launch_and_close_use_same_registered_id():
    app_id = "SpotifyAB.SpotifyMusic_test!Spotify"
    settings = Settings(automation={"enabled": True, "apps": {"music": {"app_id": app_id}}})
    backend = Mock(spec=Windows)
    backend.windows.return_value = (Window(4, 8, 10.0),)
    automation = Automation(settings.automation, backend)
    opened, _ = automation.request(Command("open", "music"))
    assert opened.status == "success"
    backend.launch.assert_called_once_with(app_id, [])
    preview, pending = automation.request(Command("close", "music"))
    assert preview.needs_followup and pending is not None
    backend.close.assert_not_called()
    backend.windows.assert_called_once_with(app_id)
    assert automation.execute(pending).status == "success"
    backend.close.assert_called_once_with(app_id, (Window(4, 8, 10.0),))


def test_launch_stub_can_have_a_distinct_close_executable(tmp_path):
    stub = tmp_path / "stub.exe"
    owner = tmp_path / "owner.exe"
    stub.touch()
    owner.touch()
    settings = Settings(
        automation={
            "enabled": True,
            "apps": {
                "editor": {"executable": str(stub), "close_executable": str(owner)},
            },
        }
    )
    backend = Mock(spec=Windows)
    backend.windows.return_value = (Window(1, 2, 3.0),)
    automation = Automation(settings.automation, backend)
    automation.request(Command("open", "editor"))
    automation.request(Command("close", "editor"))
    backend.launch.assert_called_once_with(stub, [])
    backend.windows.assert_called_once_with(owner)


def test_packaged_launch_uses_windows_shell(monkeypatch):
    import sys
    from types import SimpleNamespace

    launch = Mock()
    monkeypatch.setitem(
        sys.modules,
        "win32com.shell",
        SimpleNamespace(
            shell=SimpleNamespace(ShellExecuteEx=launch),
        ),
    )
    Windows().launch("Microsoft.WindowsNotepad_test!App", [])
    launch.assert_called_once_with(
        lpVerb="open",
        lpFile=r"shell:AppsFolder\Microsoft.WindowsNotepad_test!App",
        nShow=1,
    )


@pytest.mark.parametrize(
    "app",
    [
        {"app_id": r"Microsoft.Notepad!App\bad"},
        {"app_id": "Microsoft.Notepad!App", "executable": "C:/notepad.exe"},
        {"app_id": "Microsoft.Notepad!App", "args": ["x"]},
    ],
)
def test_packaged_app_config_rejects_mixed_or_invalid_targets(app):
    with pytest.raises(ValidationError):
        Settings(automation={"apps": {"editor": app}})


def test_packaged_window_match_uses_application_identity(monkeypatch):
    import sys
    from types import SimpleNamespace

    from nova import automation

    app_id = "Microsoft.WindowsNotepad_test!App"

    def enumerate_windows(visit, context):
        for handle in (1, 2, 3):
            visit(handle, context)

    def process(pid):
        return SimpleNamespace(create_time=lambda: float(pid))

    monkeypatch.setitem(sys.modules, "psutil", SimpleNamespace(Process=process))
    monkeypatch.setitem(sys.modules, "pywintypes", SimpleNamespace(error=OSError))
    monkeypatch.setitem(
        sys.modules,
        "win32gui",
        SimpleNamespace(
            IsWindowVisible=lambda handle: handle != 3,
            EnumWindows=enumerate_windows,
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "win32process",
        SimpleNamespace(
            GetWindowThreadProcessId=lambda handle: (0, handle * 10),
        ),
    )
    monkeypatch.setattr(
        automation, "_process_app_id", lambda pid: app_id.lower() if pid == 10 else None
    )
    assert Windows().windows(app_id) == (Window(1, 10, 10.0),)


@pytest.mark.parametrize(
    "app_id", ["Chrome", "Microsoft.AutoGenerated.{1234}", r"{1234}\Vendor\App.exe"]
)
def test_desktop_app_ids_load_and_route_without_becoming_paths(app_id):
    settings = Settings(automation={"enabled": True, "apps": {"browser": {"app_id": app_id}}})
    backend = Mock(spec=Windows)
    automation = Automation(settings.automation, backend)
    assert automation.request(Command("open", "browser"))[0].status == "success"
    backend.launch.assert_called_once_with(app_id, [])
    assert "close_executable" in automation.request(Command("close", "browser"))[0].result
    backend.windows.assert_not_called()


def test_desktop_launch_requires_exact_registered_item(monkeypatch):
    import sys
    from types import SimpleNamespace

    item = SimpleNamespace(Path="Chrome", InvokeVerb=Mock())
    other = SimpleNamespace(Path="ChromeBeta", InvokeVerb=Mock())
    folder = SimpleNamespace(Items=lambda: [other, item])
    shell = SimpleNamespace(NameSpace=Mock(return_value=folder))
    monkeypatch.setitem(
        sys.modules, "win32com.client", SimpleNamespace(Dispatch=lambda name: shell)
    )

    Windows().launch("chrome", [])
    shell.NameSpace.assert_called_once_with("shell:AppsFolder")
    item.InvokeVerb.assert_called_once_with("open")
    with pytest.raises(AutomationError, match="not found"):
        Windows().launch("ChromeOther", [])
    other.InvokeVerb.assert_not_called()


@pytest.mark.parametrize("broken", ["resolution", "launch"])
def test_routine_reports_every_step_after_failure(desktop, broken):
    app, backend, *_ = desktop
    if broken == "resolution":
        app.automation.folders["documents"] = "relative"
    else:
        backend.launch.side_effect = [AutomationError("not registered"), None]
    result = app.respond("/routine start coding")
    assert result.status == "partial"
    assert len(result.result.splitlines()) == 2
    assert "editor:" in result.result and "Documents:" in result.result
    assert "failed" in result.result and "requested" in result.result
