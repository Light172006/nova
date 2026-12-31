"""Refuse explicit remote Windows storage and reparse paths before opening them."""

import os
import re
import stat
from pathlib import Path

from .authorization import Rejected


def _drive_type(anchor: str) -> int:
    import ctypes

    return ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(anchor))


def require_local_path(path: Path) -> None:
    if os.name != "nt":
        return

    anchor = path.anchor
    if not re.fullmatch(r"[A-Za-z]:\\", anchor) or ".." in path.parts:
        raise Rejected("Use a path on a local Windows drive.")
    # DRIVE_REMOVABLE, DRIVE_FIXED, DRIVE_CDROM and DRIVE_RAMDISK.
    if _drive_type(anchor) not in {2, 3, 5, 6}:
        raise Rejected("Use a path on a local Windows drive.")

    current = Path(anchor)
    for part in path.parts[1:]:
        current /= part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise Rejected("Use a local Windows path without filesystem redirection.")
