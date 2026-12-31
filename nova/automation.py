"""Deterministic Windows actions. The user's config supplies launch targets."""

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from hashlib import file_digest
from pathlib import Path
from typing import Literal

from .authorization import (
    ExecutionFailed,
    Invocation,
    Operation,
    PartialCompletion,
    Rejected,
    StepPreview,
    UnknownOutcome,
    _Permit,
    require_permit,
)
from .automation_config import AutomationSettings
from .contracts import AgentResponse
from .local_paths import require_local_path

Action = Literal[
    "open", "close", "routine", "battery", "disk", "volume", "mute", "move", "shutdown"
]


class AutomationError(Rejected):
    pass


@dataclass(frozen=True)
class Command:
    action: Action
    argument: str = ""


def automation_command(text: str) -> Command | None:
    text = text.strip().rstrip("?.!").strip()
    patterns: tuple[tuple[Action, str], ...] = (
        ("open", r"(?:/open|open) (.+)"),
        ("close", r"(?:/close|close) (.+)"),
        ("routine", r"(?:/routine|run routine) (.+)"),
        ("battery", r"(?:/battery|battery status|how much battery is left)"),
        ("disk", r"(?:/disk|disk space on|how much space is free on) ([a-z]:?)"),
        (
            "volume",
            r"(?:/volume|(?:set (?:the )?volume|turn (?:the )?volume (?:up|down)) to) (\d+)\s*(?:%|percent)?",
        ),
        ("mute", r"/?(mute|unmute)(?: (?:the )?(?:speakers|audio|volume))?"),
        ("move", r'(?:/move|move(?: file)?) (".+"\s+to\s+".+")'),
        ("shutdown", r"(?:/shutdown|shutdown|shut down(?: (?:my |the )?(?:pc|computer))?)"),
    )
    for action, pattern in patterns:
        match = re.fullmatch(pattern, text, re.I)
        if match:
            return Command(action, match[1].strip() if match.lastindex else "")
    return None


@dataclass(frozen=True)
class FileMove:
    source: Path
    destination: Path
    fingerprint: tuple[int, int, int, int, int]
    digest: bytes
    source_folder_id: tuple[int, int]
    destination_folder_id: tuple[int, int]


@dataclass(frozen=True)
class Window:
    handle: int
    pid: int
    started_at: float


@dataclass(frozen=True)
class Launch:
    target: Path | str
    args: tuple[str, ...]
    identity: tuple[int, ...]
    folder: bool


@dataclass(frozen=True)
class AudioState:
    endpoint: str
    level: float
    muted: bool


_SHUTDOWN_ARGS = ("/s", "/t", "0")


def _reply(message: str, *, error: bool = False, followup: bool = False) -> AgentResponse[str]:
    return AgentResponse[str](
        status="error" if error else "success", result=message, needs_followup=followup
    )


def _path(value: str) -> Path:
    path = Path(os.path.expandvars(value)).expanduser()
    if not path.is_absolute():
        raise AutomationError("Configure an absolute Windows path.")
    require_local_path(path)
    return path.resolve(strict=True)


def _identity(path: Path) -> tuple[int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino


def _fingerprint(path: Path) -> tuple[int, int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_size


def _content_digest(path: Path) -> bytes:
    with path.open("rb") as source:
        return file_digest(source, "sha256").digest()


def _process_app_id(pid: int) -> str | None:
    import ctypes
    from ctypes import wintypes

    import win32api

    get_id = ctypes.WinDLL("kernel32").GetApplicationUserModelId
    get_id.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.UINT), wintypes.LPWSTR]
    get_id.restype = wintypes.LONG
    buffer = ctypes.create_unicode_buffer(512)
    length = wintypes.UINT(len(buffer))
    # PROCESS_QUERY_LIMITED_INFORMATION, sufficient to read package identity.
    process = win32api.OpenProcess(0x1000, False, pid)
    try:
        if get_id(int(process), ctypes.byref(length), buffer) == 0:
            return buffer.value
    finally:
        process.Close()
    return None


class Windows:
    def ensure_available(self) -> None:
        if sys.platform != "win32":
            raise AutomationError("Windows automation requires Windows.")

    def launch(self, launch: Launch, *, permit: _Permit | None = None) -> str:
        permit = require_permit(permit, self.launch, launch)
        target = launch.target
        if isinstance(target, str) and "!" in target:
            from win32com.shell import shell

            permit.checkpoint()
            shell.ShellExecuteEx(lpVerb="open", lpFile=f"shell:AppsFolder\\{target}", nShow=1)
        elif isinstance(target, str):
            item = self._registered_item(target)
            permit.checkpoint()
            item.InvokeVerb("open")
        else:
            require_local_path(target)
            identity = _identity(target) if launch.folder else _fingerprint(target)
            if target.resolve(strict=True) != target or identity != launch.identity:
                raise AutomationError("The launch target changed. Request a new preview.")
            permit.checkpoint()
            if launch.folder:
                os.startfile(str(target))
            else:
                subprocess.Popen([str(target), *launch.args], cwd=target.parent)
        return f"Requested opening {target}."

    @staticmethod
    def _registered_item(app_id: str):
        from win32com.client import Dispatch

        # Classic Start menu IDs can look like paths. Resolve them only by
        # exact membership in AppsFolder and invoke the registered item.
        folder = Dispatch("Shell.Application").NameSpace("shell:AppsFolder")
        expected_id = app_id.casefold()
        if folder is not None:
            for item in folder.Items():
                if (item.Path or "").casefold() == expected_id:
                    return item
        raise AutomationError(
            "App ID not found in Windows AppsFolder. Copy AppID from Get-StartApps."
        )

    @staticmethod
    def _speakers():
        from pycaw.pycaw import AudioUtilities

        return AudioUtilities.GetSpeakers()

    @staticmethod
    def _audio_state(device, volume) -> AudioState:
        return AudioState(device.id, volume.GetMasterVolumeLevelScalar(), bool(volume.GetMute()))

    def audio_state(self) -> AudioState:
        device = self._speakers()
        return self._audio_state(device, device.EndpointVolume)

    def audio(
        self, action: Action, argument: str, expected: AudioState, *,
        permit: _Permit | None = None,
    ) -> str:
        permit = require_permit(permit, self.audio, action, argument, expected)
        device = self._speakers()
        volume = device.EndpointVolume
        if self._audio_state(device, volume) != expected:
            raise AutomationError("The speaker endpoint or settings changed. Request a new preview.")
        permit.checkpoint()
        if action == "mute":
            volume.SetMute(argument == "mute", None)
        else:
            level = int(argument)
            if not 0 <= level <= 100:
                raise AutomationError("Use a volume from 0 to 100 percent.")
            volume.SetMasterVolumeLevelScalar(level / 100, None)
        actual = round(volume.GetMasterVolumeLevelScalar() * 100)
        return f"Volume is {actual}% ({'muted' if volume.GetMute() else 'unmuted'})."

    def battery(self) -> str:
        import psutil

        battery = psutil.sensors_battery()
        if battery is None:
            return "Windows reports no battery."
        return f"Battery is {battery.percent:g}% ({'plugged in' if battery.power_plugged else 'unplugged'})."

    def disk(self, drive: str) -> str:
        root = f"{drive[0].upper()}:\\"
        require_local_path(Path(root))
        usage = shutil.disk_usage(root)
        return f"{root} has {usage.free / (1024**3):.1f} GiB free of {usage.total / (1024**3):.1f} GiB."

    def windows(self, executable: Path | str) -> tuple[Window, ...]:
        import psutil
        import pywintypes
        import win32gui
        import win32process

        matches = []

        def collect(handle, _):
            if not win32gui.IsWindowVisible(handle):
                return
            _, pid = win32process.GetWindowThreadProcessId(handle)
            if not pid:
                return
            try:
                process = psutil.Process(pid)
                if isinstance(executable, str):
                    identity = _process_app_id(pid)
                    matches_target = (
                        identity is not None and identity.casefold() == executable.casefold()
                    )
                else:
                    matches_target = Path(process.exe()).resolve() == executable
                if matches_target:
                    matches.append(Window(handle, pid, process.create_time()))
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError, pywintypes.error):
                return

        win32gui.EnumWindows(collect, None)
        return tuple(matches)

    def close(
        self, executable: Path | str, expected: tuple[Window, ...], *,
        permit: _Permit | None = None,
    ) -> str:
        permit = require_permit(permit, self.close, executable, expected)
        import psutil
        import win32con
        import win32gui
        import win32process

        if set(self.windows(executable)) != set(expected):
            raise AutomationError("The app windows changed. Request a new preview.")
        for sent, window in enumerate(expected):
            try:
                _, pid = win32process.GetWindowThreadProcessId(window.handle)
                if pid != window.pid or psutil.Process(pid).create_time() != window.started_at:
                    raise AutomationError("Window owner changed.")
            except Exception as exc:
                message = f"Window identity changed. Requested closure of {sent} of {len(expected)} windows."
                if sent:
                    raise PartialCompletion(message) from exc
                raise AutomationError(message) from exc
            try:
                permit.checkpoint()
            except Rejected as exc:
                if sent:
                    raise PartialCompletion(
                        f"Requested closure of {sent} of {len(expected)} windows. {exc}"
                    ) from exc
                raise
            try:
                win32gui.PostMessage(window.handle, win32con.WM_CLOSE, 0, 0)
            except (Exception, KeyboardInterrupt) as exc:
                raise UnknownOutcome(
                    f"Requested closure of {sent} of {len(expected)} windows before a close "
                    "request had an unknown outcome. Check the windows before retrying."
                ) from exc
        return "Windows received the close requests. The app may ask you to save your work."

    def shutdown_target(self) -> Path:
        return _path(str(Path(os.environ["SystemRoot"]) / "System32" / "shutdown.exe"))

    def shutdown(
        self, executable: Path, identity: tuple[int, ...], *, permit: _Permit | None = None,
    ) -> str:
        permit = require_permit(permit, self.shutdown, executable, identity)
        if self.shutdown_target() != executable or _fingerprint(executable) != identity:
            raise AutomationError("The shutdown target changed. Request a new preview.")
        permit.checkpoint()
        try:
            subprocess.run(
                [str(executable), *_SHUTDOWN_ARGS], check=True, capture_output=True, timeout=10
            )
        except subprocess.CalledProcessError as exc:
            raise ExecutionFailed("Windows rejected the shutdown request.") from exc
        return "Windows accepted the shutdown request."

    def move(self, move: FileMove, *, permit: _Permit | None = None) -> str:
        permit = require_permit(permit, self.move, move)
        require_local_path(move.source)
        require_local_path(move.destination.parent)
        if (
            move.source.resolve(strict=True) != move.source
            or move.destination.parent.resolve(strict=True) != move.destination.parent
            or _identity(move.source.parent) != move.source_folder_id
            or _identity(move.destination.parent) != move.destination_folder_id
            or _fingerprint(move.source) != move.fingerprint
            or _content_digest(move.source) != move.digest
            or _fingerprint(move.source) != move.fingerprint
        ):
            raise AutomationError("The file or folder changed. Request a new preview.")
        if os.path.lexists(move.destination):
            raise AutomationError("The destination already exists. Nothing was overwritten.")
        # Windows rename refuses an existing destination, including after the check.
        if sys.platform != "win32":
            raise AutomationError("File moves require Windows no-overwrite rename.")
        permit.checkpoint()
        try:
            os.rename(move.source, move.destination)
        except FileExistsError as exc:
            raise ExecutionFailed("The destination already exists. Nothing was overwritten.") from exc
        except OSError as exc:
            raise ExecutionFailed("Windows could not move the file. Check access to both folders.") from exc
        return f"Moved file to {move.destination}."


class Automation:
    def __init__(self, settings: AutomationSettings, windows: Windows | None = None):
        self.settings = settings
        self.windows = windows if windows is not None else Windows()

    @property
    def apps(self):
        return {name.strip().casefold(): app for name, app in self.settings.apps.items()}

    @property
    def folders(self):
        return {name.strip().casefold(): folder for name, folder in self.settings.folders.items()}

    @property
    def routines(self):
        return {name.strip().casefold(): steps for name, steps in self.settings.routines.items()}

    def _require_enabled(self) -> None:
        if not self.settings.enabled:
            raise AutomationError(
                "Enable automation.enabled in config/config.yaml to use Windows actions."
            )
        self.windows.ensure_available()

    def _app_target(self, name: str, *, closing: bool = False) -> Path | str:
        if name not in self.apps:
            raise AutomationError("Use an app alias from automation.apps.")
        app = self.apps[name]
        if closing and app.close_executable:
            value = app.close_executable
        elif app.app_id is not None:
            if closing and "!" not in app.app_id:
                raise AutomationError(
                    "Set close_executable to the window owner's .exe for this desktop AppID."
                )
            return app.app_id
        else:
            value = app.executable
            if any(
                part.casefold() == "windowsapps" for part in Path(os.path.expandvars(value)).parts
            ):
                raise AutomationError(
                    "For Microsoft Store apps, configure app_id from Get-StartApps."
                )
        path = _path(value)
        if not path.is_file() or path.suffix.lower() != ".exe":
            raise AutomationError("An app alias must point to an existing .exe file.")
        return path

    def _launch_target(self, name: str) -> Launch:
        if name in self.folders:
            path = _path(self.folders[name])
            if not path.is_dir():
                raise AutomationError("A folder alias must point to an existing directory.")
            return Launch(path, (), _identity(path), True)
        target = self._app_target(name)
        identity = _fingerprint(target) if isinstance(target, Path) else ()
        return Launch(target, tuple(self.apps[name].args), identity, False)

    def _prepare_move(self, argument: str) -> FileMove:
        match = re.fullmatch(r'"([^"]+)"\s+to\s+"([^"]+)"', argument, re.I)
        if not match:
            raise AutomationError('Use /move "full file path" to "folder alias".')
        raw_source, alias = match.groups()
        name = alias.strip().casefold()
        roots = []
        for target in self.folders.values():
            try:
                root = _path(target)
            except (OSError, Rejected):
                continue
            if root.is_dir():
                roots.append(root)
        if name not in self.folders:
            raise AutomationError("Use a configured folder alias as the destination.")
        target = _path(self.folders[name])
        source = _path(raw_source)
        if (
            not target.is_dir()
            or not source.is_file()
            or not any(source.is_relative_to(root) for root in roots)
        ):
            raise AutomationError(
                "Choose a file inside a configured folder and a configured destination folder."
            )
        destination = target / source.name
        if os.path.lexists(destination):
            raise AutomationError("The destination already exists. Nothing was overwritten.")
        if source.stat().st_dev != target.stat().st_dev:
            raise AutomationError("Choose a destination on the same drive.")
        fingerprint = _fingerprint(source)
        digest = _content_digest(source)
        if _fingerprint(source) != fingerprint:
            raise AutomationError("The file changed while preparing the move. Try again.")
        return FileMove(source, destination, fingerprint, digest, _identity(source.parent), _identity(target))

    def _steps(self, command: Command) -> tuple[Invocation, ...]:
        name = command.argument.casefold()
        if command.action in {"open", "routine"}:
            aliases = (name,)
            if command.action == "routine":
                if name not in self.routines:
                    raise AutomationError("Use a routine alias from automation.routines.")
                aliases = tuple(self.routines[name])
            steps = []
            for alias in aliases:
                launch = self._launch_target(alias.strip().casefold())
                details = [("Alias", alias)]
                if launch.identity:
                    details.append(("Resource identity", str(launch.identity[:2])))
                if isinstance(launch.target, Path) and not launch.folder:
                    details.append(("Working directory", str(launch.target.parent)))
                steps.append(Invocation(
                    StepPreview(
                        str(launch.target),
                        "Open this folder in Windows." if launch.folder else "Ask Windows to launch this application.",
                        launch.args, tuple(details),
                    ),
                    self.windows.launch, (launch,),
                ))
            return tuple(steps)
        if command.action in {"mute", "volume"}:
            if command.action == "volume":
                try:
                    level = int(name)
                except ValueError as exc:
                    raise AutomationError("Use a volume from 0 to 100 percent.") from exc
                if not 0 <= level <= 100:
                    raise AutomationError("Use a volume from 0 to 100 percent.")
                name = str(level)
            elif name not in {"mute", "unmute"}:
                raise AutomationError("Choose mute or unmute.")
            state = self.windows.audio_state()
            return (Invocation(
                StepPreview(
                    state.endpoint, "Change the Windows speaker setting.",
                    details=(
                        ("Current", f"{state.level * 100:g}% ({'muted' if state.muted else 'unmuted'})"),
                        ("Set volume" if command.action == "volume" else "Set mute",
                         f"{name}%" if command.action == "volume" else name),
                    ),
                ),
                self.windows.audio, (command.action, name, state),
            ),)
        if command.action == "move":
            move = self._prepare_move(command.argument)
            return (Invocation(
                StepPreview(
                    str(move.source), "Move this file to the destination without overwriting.",
                    details=(("Destination", str(move.destination)),
                             ("File identity", str(move.fingerprint[:2])),
                             ("Destination folder identity", str(move.destination_folder_id))),
                ),
                self.windows.move, (move,),
            ),)
        if command.action == "close":
            executable = self._app_target(name, closing=True)
            windows = tuple(sorted(self.windows.windows(executable), key=lambda window: window.handle))
            if not windows:
                raise AutomationError(
                    "No visible windows matched this app. Check that it is open and use its "
                    "Get-StartApps app_id or set close_executable to the window owner's .exe."
                )
            identity = _fingerprint(executable) if isinstance(executable, Path) else None
            return (Invocation(
                StepPreview(
                    str(executable), "Request window closure. The app may ask you to save your work.",
                    details=(("Application identity", str(identity)),
                             *(("Window", f"handle {w.handle}, PID {w.pid}, started {w.started_at}")
                               for w in windows)),
                ),
                self.windows.close, (executable, windows),
            ),)
        if command.action == "shutdown":
            executable = self.windows.shutdown_target()
            identity = _fingerprint(executable)
            return (Invocation(
                StepPreview(
                    str(executable), "Shut down this Windows PC immediately.",
                    _SHUTDOWN_ARGS, (("Executable identity", str(identity[:2])),),
                ),
                self.windows.shutdown, (executable, identity),
            ),)
        raise AutomationError("Unsupported automation action.")

    def request(self, command: Command) -> tuple[AgentResponse[str], Operation | None]:
        try:
            self._require_enabled()
            if command.action == "battery":
                return _reply(self.windows.battery()), None
            if command.action == "disk":
                if not re.fullmatch(r"[a-z]:?", command.argument.casefold()):
                    raise AutomationError("Choose a drive letter.")
                return _reply(self.windows.disk(command.argument.casefold())), None
            steps = self._steps(command)

            def revalidate() -> None:
                self._require_enabled()
                if self._steps(command) != steps:
                    raise AutomationError("The Windows action or target changed. Request a new preview.")

            return _reply("Windows action ready for review.", followup=True), Operation(
                "automation", command.action, steps, revalidate
            )
        except Exception as exc:
            return self._failure(exc), None

    @staticmethod
    def _failure(exc: Exception) -> AgentResponse[str]:
        if isinstance(exc, AutomationError):
            return _reply(str(exc), error=True)
        if isinstance(exc, ImportError):
            return _reply("Install requirements-automation.txt for this action.", error=True)
        return _reply(
            f"Windows action failed ({type(exc).__name__}). Check the configured path or device.",
            error=True,
        )
