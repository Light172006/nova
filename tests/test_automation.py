from unittest.mock import ANY, Mock

import pytest
from conftest import approve
from pydantic import ValidationError

from nova.authorization import ExecutionFailed
from nova.automation import (
    AudioState,
    Automation,
    AutomationError,
    Command,
    Window,
    Windows,
)
from nova.chat import ChatSession
from nova.models import ModelManager
from nova.orchestrator import Orchestrator
from nova.settings import Settings


def runtime(settings, backend):
    manager = ModelManager(settings)
    manager.chat = Mock()
    manager.chat.generate.return_value = "chat"
    app = Orchestrator(ChatSession(manager))
    app.automation = Automation(settings.automation, backend)
    return app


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
    backend.audio_state.return_value = AudioState("Test endpoint", 0.50, False)
    backend.windows.return_value = (Window(5, 30, 50.0),)
    backend.shutdown_target.return_value = exe
    backend.shutdown.return_value = "Windows accepted the shutdown request."
    backend.close.return_value = "Windows received the close requests."
    backend.launch.side_effect = lambda launch, **_: f"Requested opening {launch.target}."
    settings = Settings(
        automation={
            "enabled": True,
            "apps": {"editor": {"executable": str(exe), "args": ["--new-window"]}},
            "folders": {"Documents": str(source), "archive": str(dest)},
            "routines": {"start coding": ["editor", "Documents"]},
        }
    )
    return runtime(settings, backend), backend, source, dest, exe


def test_launch_and_read_only_actions_stay_out_of_chat(desktop):
    app, backend, source, _, exe = desktop
    assert app.respond("Open Editor.").needs_followup
    backend.launch.assert_not_called()
    assert approve(app).status == "success"
    assert app.respond("/open documents").needs_followup
    assert approve(app).status == "success"
    assert app.respond("how much battery is left?").result == "Battery is 88%."
    assert app.respond("how much space is free on C?").result == "C has 20 GiB free."
    for command in ("Set volume to 30 percent.", "mute the speakers", "/unmute"):
        assert app.respond(command).needs_followup
        assert approve(app).status == "success"
    launches = [call.args[0] for call in backend.launch.call_args_list]
    assert [(launch.target, launch.args) for launch in launches] == [
        (exe, ("--new-window",)), (source, ()),
    ]
    backend.disk.assert_called_once_with("c")
    assert [call.args[:2] for call in backend.audio.call_args_list] == [
        ("volume", "30"), ("mute", "mute"), ("mute", "unmute"),
    ]
    assert not app.session.models.chat.generate.called


def test_allowlist_ranges_and_partial_routine(desktop):
    app, backend, *_ = desktop
    assert app.respond("open powershell.exe").status == "error"
    assert app.respond("/volume 200").status == "error"
    backend.audio.assert_not_called()
    backend.launch.assert_not_called()
    backend.launch.side_effect = ["editor: launch requested", ExecutionFailed("Documents: launch failed.")]
    assert app.respond("Start coding.").needs_followup
    backend.launch.assert_not_called()
    result = approve(app)
    assert result.status == "partial"
    assert "editor: launch requested" in result.result
    assert "Documents: launch failed" in result.result


def test_close_uses_exact_preview_and_consumes_confirmation(desktop):
    app, backend, *_, exe = desktop
    preview = app.respond("close editor")
    assert preview.needs_followup and str(exe) in preview.result
    backend.close.assert_not_called()
    assert approve(app).status == "success"
    backend.close.assert_called_once_with(exe, (Window(5, 30, 50.0),), permit=ANY)
    assert app.respond("/confirm").status == "error"


@pytest.mark.parametrize("interruption", ["/cancel", "/reset", "/battery", "hello"])
def test_shutdown_cancel_or_intervening_input(desktop, interruption):
    app, backend, *_ = desktop
    assert app.respond("shut down my PC").needs_followup
    app.respond(interruption)
    assert app.respond("/confirm").status == "error"
    backend.shutdown.assert_not_called()
    app.respond("/shutdown")
    assert approve(app).status == "success"
    backend.shutdown.assert_called_once()
    assert backend.shutdown.call_args.args[0] == desktop[-1]


def test_move_checks_scope_and_rejects_changed_or_existing_file(desktop, tmp_path):
    app, backend, source, dest, _ = desktop
    outside = tmp_path / "private.txt"
    outside.touch()
    assert app.respond(f'/move "{outside}" to "archive"').status == "error"
    file = source / "meeting notes.txt"
    file.write_text("original")
    command = f'/move "{file}" to "archive"'
    assert app.respond(command).needs_followup
    backend.move.assert_not_called()
    file.write_text("updated")
    assert "changed" in approve(app).result
    backend.move.assert_not_called()
    assert file.exists() and not (dest / file.name).exists()
    assert app.respond(command).needs_followup
    (dest / file.name).write_text("keep me")
    assert "already exists" in approve(app).result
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
    windows = Windows()
    windows.ensure_available = backend.ensure_available
    app.automation = Automation(app.automation.settings, windows)
    assert app.respond(f'/move "{file}" to "archive"').needs_followup
    assert file.exists() and not (dest / file.name).exists()
    assert approve(app).status == "success"
    assert not file.exists() and (dest / file.name).read_text() == "content"


def test_closed_or_replaced_windows_need_a_fresh_preview(monkeypatch, tmp_path):
    import sys
    from types import SimpleNamespace

    executable = tmp_path / "editor.exe"
    executable.touch()
    original = Window(10, 100, 123.0)
    backend = Windows()
    monkeypatch.setattr(backend, "ensure_available", lambda: None)
    monkeypatch.setattr(backend, "windows", lambda path: (original,))
    post = Mock()
    monkeypatch.setitem(sys.modules, "win32con", SimpleNamespace(WM_CLOSE=16))
    monkeypatch.setitem(sys.modules, "win32gui", SimpleNamespace(PostMessage=post))
    monkeypatch.setitem(
        sys.modules, "psutil", SimpleNamespace(Process=lambda pid: SimpleNamespace(create_time=lambda: 123.0))
    )
    monkeypatch.setitem(
        sys.modules,
        "win32process",
        SimpleNamespace(
            GetWindowThreadProcessId=lambda handle: (1, 100),
        ),
    )
    settings = Settings(automation={"enabled": True, "apps": {"editor": {"executable": str(executable)}}})
    app = runtime(settings, backend)
    assert app.respond("/close editor").needs_followup
    monkeypatch.setattr(backend, "windows", lambda path: (Window(10, 100, 124.0),))
    assert "changed" in approve(app).result
    post.assert_not_called()

    monkeypatch.setattr(backend, "windows", lambda path: (original,))
    assert app.respond("/close editor").needs_followup
    assert approve(app).status == "success"
    post.assert_called_once_with(10, 16, 0, 0)


def test_packaged_app_launch_and_close_use_same_registered_id():
    app_id = "SpotifyAB.SpotifyMusic_test!Spotify"
    settings = Settings(automation={"enabled": True, "apps": {"music": {"app_id": app_id}}})
    backend = Mock(spec=Windows)
    backend.windows.return_value = (Window(4, 8, 10.0),)
    backend.launch.return_value = "Launch requested."
    backend.close.return_value = "Close requested."
    app = runtime(settings, backend)
    assert app.respond("/open music").needs_followup
    assert approve(app).status == "success"
    assert backend.launch.call_args.args[0].target == app_id
    assert app.respond("/close music").needs_followup
    backend.close.assert_not_called()
    backend.windows.assert_called_with(app_id)
    assert approve(app).status == "success"
    backend.close.assert_called_once_with(app_id, (Window(4, 8, 10.0),), permit=ANY)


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
    backend.launch.return_value = "Launch requested."
    app = runtime(settings, backend)
    assert app.respond("/open editor").needs_followup
    assert approve(app).status == "success"
    assert app.respond("/close editor").needs_followup
    assert backend.launch.call_args.args[0].target == stub
    backend.windows.assert_called_with(owner)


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
    backend = Windows()
    monkeypatch.setattr(backend, "ensure_available", lambda: None)
    settings = Settings(automation={
        "enabled": True, "apps": {"editor": {"app_id": "Microsoft.WindowsNotepad_test!App"}},
    })
    app = runtime(settings, backend)
    assert app.respond("/open editor").needs_followup
    launch.assert_not_called()
    assert approve(app).status == "success"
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
    backend.launch.return_value = "Launch requested."
    app = runtime(settings, backend)
    assert app.respond("/open browser").needs_followup
    assert approve(app).status == "success"
    assert backend.launch.call_args.args[0].target == app_id
    assert "close_executable" in app.respond("/close browser").result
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

    backend = Windows()
    monkeypatch.setattr(backend, "ensure_available", lambda: None)
    app = runtime(Settings(automation={
        "enabled": True,
        "apps": {"browser": {"app_id": "chrome"}, "other": {"app_id": "ChromeOther"}},
    }), backend)
    assert app.respond("/open browser").needs_followup
    assert approve(app).status == "success"
    shell.NameSpace.assert_called_once_with("shell:AppsFolder")
    item.InvokeVerb.assert_called_once_with("open")
    assert app.respond("/open other").needs_followup
    assert "not found" in approve(app).result
    other.InvokeVerb.assert_not_called()


@pytest.mark.parametrize("broken", ["resolution", "launch"])
def test_routine_stops_after_failure(desktop, broken):
    app, backend, *_ = desktop
    if broken == "resolution":
        app.automation.settings.folders["Documents"] = "relative"
        assert app.respond("/routine start coding").status == "error"
        backend.launch.assert_not_called()
    else:
        backend.launch.side_effect = [ExecutionFailed("Launch failed."), None]
        assert app.respond("/routine start coding").needs_followup
        assert approve(app).result == "Launch failed."
        assert backend.launch.call_count == 1


@pytest.mark.parametrize("change", ["arguments", "routine", "permission", "target"])
def test_changed_launch_plan_invalidates_before_any_dispatch(desktop, change):
    app, backend, _, _, exe = desktop
    preview = app.respond("/routine start coding")
    assert preview.needs_followup and "--new-window" in preview.result
    settings = app.session.models.settings
    if change == "arguments":
        settings.automation.apps["editor"].args.append("--different")
    elif change == "routine":
        settings.automation.routines["start coding"].reverse()
    elif change == "permission":
        app.session.models.settings = settings.model_copy(update={"automation": Settings().automation})
    else:
        exe.write_bytes(b"different test executable")
    assert "changed" in approve(app).result
    backend.launch.assert_not_called()


def test_routine_revalidates_targets_after_each_reviewed_step(desktop):
    app, backend, source, _, _ = desktop

    def replace_folder(launch, **_):
        source.rename(source.with_name("previous"))
        source.mkdir()
        return f"Requested opening {launch.target}."

    backend.launch.side_effect = replace_folder
    assert app.respond("/routine start coding").needs_followup
    result = approve(app)
    assert result.status == "partial"
    assert "Requested opening" in result.result and "target changed" in result.result
    backend.launch.assert_called_once()


def test_audio_real_executor_keeps_endpoint_and_value_bound(desktop, monkeypatch):
    from types import SimpleNamespace

    app, fake, *_ = desktop
    speakers = SimpleNamespace(id="one")
    volume = Mock()
    volume.GetMasterVolumeLevelScalar.return_value = 0.50
    volume.GetMute.return_value = False
    speakers.EndpointVolume = volume
    backend = Windows()
    monkeypatch.setattr(backend, "_speakers", lambda: speakers)
    monkeypatch.setattr(backend, "ensure_available", fake.ensure_available)
    app.automation = Automation(app.automation.settings, backend)
    assert "50%" in app.respond("/volume 30").result
    speakers.id = "two"
    assert approve(app).status == "error"
    volume.SetMasterVolumeLevelScalar.assert_not_called()
    assert app.respond("/volume 30").needs_followup
    assert approve(app).status == "success"
    volume.SetMasterVolumeLevelScalar.assert_called_once_with(0.30, None)


def test_shutdown_real_executor_dispatches_only_fixed_argv(desktop, monkeypatch, tmp_path):
    from nova import automation

    app, fake, *_ = desktop
    system_dir = tmp_path / "System32"
    system_dir.mkdir()
    executable = system_dir / "shutdown.exe"
    executable.touch()
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    run = Mock()
    monkeypatch.setattr(automation.subprocess, "run", run)
    backend = Windows()
    monkeypatch.setattr(backend, "ensure_available", fake.ensure_available)
    app.automation = Automation(app.automation.settings, backend)
    preview = app.respond("/shutdown")
    assert preview.needs_followup and str(executable) in preview.result
    assert "['/s', '/t', '0']" in preview.result
    run.assert_not_called()
    assert approve(app).status == "success"
    assert approve(app).status == "error"
    run.assert_called_once_with(
        [str(executable), "/s", "/t", "0"], check=True, capture_output=True, timeout=10,
    )
