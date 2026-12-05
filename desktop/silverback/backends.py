"""Per-OS window minimizers.

Linux uses xdotool and therefore an X11 session. macOS uses osascript and
needs Accessibility permission. Windows uses ShowWindow. The Linux minimize
and restore path is exercised when DISPLAY is set. macOS and Windows restore
code is covered by fake-runner tests and was not run on those systems.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from typing import Any

from silverback.actions import ActionResult, title_matches

_WINDOW_ID = re.compile(r"^[1-9][0-9]*$")
_ACCESSIBILITY_HINT = (
    "Allow the process that runs osascript under System Settings, "
    "Privacy and Security, Accessibility."
)

Runner = Callable[..., Any]
Which = Callable[[str], str | None]

_MAC_SCRIPT = r"""on run argv
  if (count of argv) < 1 then
    return ""
  end if
  set needle to item 1 of argv
  set collected to ""
  tell application "System Events"
    set procs to every process whose background only is false
    repeat with p in procs
      try
        repeat with w in windows of p
          try
            set windowName to name of w as text
            ignoring case
              if windowName contains needle then
                set value of attribute "AXMinimized" of w to true
                set collected to collected & windowName & linefeed
              end if
            end ignoring
          end try
        end repeat
      end try
    end repeat
  end tell
  return collected
end run
"""

_MAC_RESTORE_SCRIPT = r"""on run argv
  if (count of argv) < 1 then
    return "0"
  end if
  set hits to 0
  tell application "System Events"
    set procs to every process whose background only is false
    repeat with p in procs
      try
        repeat with w in windows of p
          try
            set windowName to name of w as text
            repeat with needle in argv
              if windowName is (needle as text) then
                set value of attribute "AXMinimized" of w to false
                set hits to hits + 1
              end if
            end repeat
          end try
        end repeat
      end try
    end repeat
  end tell
  return hits as text
end run
"""


def _failed(match: str, detail: str) -> ActionResult:
    return ActionResult(
        action="minimize",
        match=match,
        implemented=True,
        ok=False,
        detail=detail,
    )


def _ok(match: str, detail: str, targets: tuple[str, ...] = ()) -> ActionResult:
    return ActionResult(
        action="minimize",
        match=match,
        implemented=True,
        ok=True,
        detail=detail,
        targets=targets,
    )


def _macos_error(stderr: str, returncode: int) -> str:
    detail = stderr.strip() or f"osascript exited {returncode}"
    lowered = detail.casefold()
    if (
        "not authorized" in lowered
        or "assistive" in lowered
        or "1002" in detail
        or "-1743" in detail
    ):
        if "accessibility" not in lowered:
            detail = f"{detail}. {_ACCESSIBILITY_HINT}"
    return detail


class LinuxBackend:
    """Minimize X11 windows with xdotool. Wayland is a later backend."""

    def __init__(
        self,
        runner: Runner = subprocess.run,
        which: Which = shutil.which,
    ) -> None:
        self._runner = runner
        self._which = which

    def minimize_matching(self, match: str) -> ActionResult:
        if not match.strip():
            return _failed(match, "empty match")
        if self._which("xdotool") is None:
            return _failed(
                match,
                "xdotool is not installed; Linux minimize currently supports X11 via xdotool",
            )
        search = self._runner(
            ["xdotool", "search", "--onlyvisible", "--name", re.escape(match)],
            capture_output=True,
            text=True,
            check=False,
        )
        window_ids = [line.strip() for line in (search.stdout or "").splitlines() if line.strip()]
        minimized: list[str] = []
        minimized_ids: list[str] = []
        errors: list[str] = []
        for window_id in window_ids:
            name_proc = self._runner(
                ["xdotool", "getwindowname", window_id],
                capture_output=True,
                text=True,
                check=False,
            )
            name = (name_proc.stdout or "").strip()
            if name and not title_matches(name, match):
                continue
            proc = self._runner(
                ["xdotool", "windowminimize", window_id],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                minimized.append(name or window_id)
                if _WINDOW_ID.fullmatch(window_id):
                    minimized_ids.append(window_id)
            else:
                err = (proc.stderr or "").strip()
                if err:
                    errors.append(err)
        if not minimized:
            detail = errors[0] if errors else "no visible window title matches"
            return _failed(match, detail)
        return _ok(
            match,
            f"minimized {len(minimized)} window(s): " + ", ".join(minimized),
            tuple(minimized_ids),
        )

    def restore_minimized(self, window_ids: Sequence[str]) -> ActionResult:
        """Map windows that windowminimize iconified.

        Checked on the X11 display in this environment: windowmap cleared
        _NET_WM_STATE_HIDDEN. macOS and Windows use their own methods.
        """
        ids = [window_id for window_id in window_ids if _WINDOW_ID.fullmatch(str(window_id))]
        rejected = len(list(window_ids)) - len(ids)
        if not ids:
            detail = "no decimal window ids to restore"
            if rejected:
                detail = f"ignored {rejected} id(s) that were not decimal window ids"
            return ActionResult("restore", "", True, False, detail)
        if self._which("xdotool") is None:
            return ActionResult(
                "restore",
                "",
                True,
                False,
                "xdotool is not installed; Linux restore currently supports X11 via xdotool",
            )
        restored: list[str] = []
        errors: list[str] = []
        for window_id in ids:
            proc = self._runner(
                ["xdotool", "windowmap", window_id],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode == 0:
                restored.append(window_id)
            else:
                err = (proc.stderr or "").strip() or f"xdotool exited {proc.returncode}"
                errors.append(err)
        if rejected:
            errors.append(f"ignored {rejected} id(s) that were not decimal window ids")
        if not restored:
            return ActionResult("restore", "", True, False, errors[0] if errors else "restore failed")
        detail = f"windowmap issued for {len(restored)} window(s)"
        if errors:
            return ActionResult("restore", "", True, False, detail + "; " + errors[0], tuple(restored))
        return ActionResult("restore", "", True, True, detail, tuple(restored))


class MacOSBackend:
    """Minimize windows by title through System Events.

    The match is passed as an AppleScript argument, not interpolated into the
    script. osascript exits non-zero when Accessibility permission is missing.
    """

    def __init__(
        self,
        runner: Runner = subprocess.run,
        which: Which = shutil.which,
    ) -> None:
        self._runner = runner
        self._which = which

    def minimize_matching(self, match: str) -> ActionResult:
        if not match.strip():
            return _failed(match, "empty match")
        if self._which("osascript") is None:
            return _failed(match, "osascript is not available")
        proc = self._runner(
            ["osascript", "-", match],
            input=_MAC_SCRIPT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return _failed(match, _macos_error(proc.stderr or "", proc.returncode))
        titles = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
        if not titles:
            return _failed(match, "no window title matches")
        return _ok(
            match,
            f"minimized {len(titles)} window(s): " + ", ".join(titles),
            tuple(titles),
        )

    def restore_minimized(self, window_ids: Sequence[str]) -> ActionResult:
        """Set AXMinimized to false for titles this backend minimized.

        Not run on macOS in this environment. The unit test checks that
        titles are argv and are not pasted into the script.
        """
        titles = [str(title).strip() for title in window_ids if str(title).strip()]
        if not titles:
            return ActionResult("restore", "", True, False, "no window titles to restore")
        if self._which("osascript") is None:
            return ActionResult("restore", "", True, False, "osascript is not available")
        proc = self._runner(
            ["osascript", "-", *titles],
            input=_MAC_RESTORE_SCRIPT,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            return ActionResult("restore", "", True, False, _macos_error(proc.stderr or "", proc.returncode))
        text = (proc.stdout or "").strip()
        try:
            hits = int(text)
        except ValueError:
            hits = 0
        if hits <= 0:
            return ActionResult("restore", "", True, False, "no window title matches")
        return ActionResult("restore", "", True, True, f"osascript reported {hits} window(s)", tuple(titles))


class WindowsBackend:
    """Minimize top-level visible windows whose title contains the match.

    Uses SW_MINIMIZE (6). Checked by hand on Windows 11 against a Notepad
    window. There is no automated Windows test yet.
    """

    def minimize_matching(self, match: str) -> ActionResult:
        if not match.strip():
            return _failed(match, "empty match")
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows.argtypes = [enum_proc, wintypes.LPARAM]
        user32.EnumWindows.restype = wintypes.BOOL
        user32.IsWindowVisible.argtypes = [wintypes.HWND]
        user32.IsWindowVisible.restype = wintypes.BOOL
        user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
        user32.GetWindowTextLengthW.restype = ctypes.c_int
        user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        user32.GetWindowTextW.restype = ctypes.c_int
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL

        found: list[tuple[int, str]] = []

        def callback(hwnd: int, _lparam: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            title = buffer.value
            if title_matches(title, match):
                found.append((hwnd, title))
            return True

        user32.EnumWindows(enum_proc(callback), 0)
        if not found:
            return _failed(match, "no window title matches")
        titles: list[str] = []
        ids: list[str] = []
        for hwnd, title in found:
            user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
            titles.append(title)
            ids.append(str(int(hwnd)))
        return _ok(match, f"minimized {len(titles)} window(s): " + ", ".join(titles), tuple(ids))

    def restore_minimized(self, window_ids: Sequence[str]) -> ActionResult:
        """ShowWindow(SW_RESTORE) for hwnds recorded by minimize_matching.

        Not run on Windows in this environment. SW_RESTORE is 9. The return
        value of ShowWindow is not treated as success, because a minimized
        window can report that it was not previously visible.
        """
        hwnds: list[int] = []
        for window_id in window_ids:
            try:
                hwnd = int(str(window_id))
            except ValueError:
                continue
            if hwnd > 0:
                hwnds.append(hwnd)
        if not hwnds:
            return ActionResult("restore", "", True, False, "no window handles to restore")
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        for hwnd in hwnds:
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return ActionResult(
            "restore",
            "",
            True,
            True,
            f"issued SW_RESTORE for {len(hwnds)} window(s)",
            tuple(str(hwnd) for hwnd in hwnds),
        )


def get_backend() -> LinuxBackend | MacOSBackend | WindowsBackend:
    if sys.platform == "win32":
        return WindowsBackend()
    if sys.platform == "darwin":
        return MacOSBackend()
    return LinuxBackend()


def describe_minimize_support() -> str:
    if sys.platform == "win32":
        return (
            "Win32 ShowWindow SW_MINIMIZE (checked by hand on Windows 11 before this change). "
            "Restore uses SW_RESTORE and was not run on Windows here."
        )
    if sys.platform == "darwin":
        tool = "found" if shutil.which("osascript") else "missing"
        return (
            f"osascript {tool}; Accessibility permission is required. "
            "Restore sets AXMinimized to false and was not run on macOS here."
        )
    tool = shutil.which("xdotool")
    shown = "DISPLAY is set" if os.environ.get("DISPLAY") else "DISPLAY is unset"
    restore = "Restore uses windowmap."
    if tool:
        return f"X11 via xdotool ({tool}); {shown}. {restore} A Wayland backend is future work"
    return (
        f"X11 via xdotool (xdotool is not installed); {shown}. {restore} "
        "A Wayland backend is future work"
    )
