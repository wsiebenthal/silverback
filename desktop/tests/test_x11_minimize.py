"""Live check that `silverback trigger` minimizes a real X11 window.

Skipped unless DISPLAY, xdotool, xmessage, and xprop are available. GitHub
Actions has no display, so CI runs the unit tests and skips this one.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time

import pytest

from silverback.backends import LinuxBackend
from silverback.cli import main
from silverback.config import load_config
from silverback.listener import Debouncer, Session, handle_line

pytestmark = pytest.mark.skipif(
    not os.environ.get("DISPLAY")
    or shutil.which("xdotool") is None
    or shutil.which("xmessage") is None
    or shutil.which("xprop") is None,
    reason="requires DISPLAY, xdotool, xmessage, and xprop",
)


def _search(title: str) -> list[str]:
    proc = subprocess.run(
        ["xdotool", "search", "--onlyvisible", "--name", title],
        capture_output=True,
        text=True,
        check=False,
    )
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def _wait_visible(title: str) -> str:
    deadline = time.time() + 5
    while time.time() < deadline:
        found = _search(title)
        if found:
            return found[0]
        time.sleep(0.1)
    raise AssertionError(f"window {title!r} did not appear")


def _wm_state(window_id: str) -> str:
    proc = subprocess.run(
        ["xprop", "-id", window_id, "_NET_WM_STATE"],
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout


def test_simulated_trigger_minimizes_a_window(tmp_path, capsys):
    title = f"SilverBackTest{os.getpid()}"
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps(
            {
                "version": 1,
                "debounce_ms": 2000,
                "serial": {"port": None, "baud": 115200},
                "actions": [{"type": "minimize", "match": title, "enabled": True}],
            }
        ),
        encoding="utf-8",
    )
    proc = subprocess.Popen(
        ["xmessage", "-title", title, "-buttons", "close", "-timeout", "30", "silverback test"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        window_id = _wait_visible(title)
        dry = main(["trigger", "--config", str(config), "--dry-run"])
        assert dry == 0
        assert "_NET_WM_STATE_HIDDEN" not in _wm_state(window_id)
        capsys.readouterr()

        code = main(["trigger", "--config", str(config)])
        captured = capsys.readouterr()
        assert code == 0, captured.out + captured.err
        assert "simulated approach" in captured.out
        assert title in captured.out
        assert "[ok] minimize" in captured.out

        deadline = time.time() + 2
        last = ""
        while time.time() < deadline:
            last = _wm_state(window_id)
            if "_NET_WM_STATE_HIDDEN" in last:
                break
            time.sleep(0.1)
        assert "_NET_WM_STATE_HIDDEN" in last, last
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()


def _wait_hidden(window_id: str, hidden: bool) -> str:
    deadline = time.time() + 2
    last = ""
    while time.time() < deadline:
        last = _wm_state(window_id)
        if ("_NET_WM_STATE_HIDDEN" in last) == hidden:
            return last
        time.sleep(0.1)
    return last


def test_listen_restores_a_minimized_window(tmp_path):
    """Minimize and restore one xmessage window in a single listen session.

    This checks windowmap on the X11 display available here. It does not
    exercise macOS, Windows, or a PIR module.
    """
    title = f"SilverBackRestore{os.getpid()}"
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "version": 1,
                "debounce_ms": 0,
                "warmup_ms": 60000,
                "actions": [{"type": "minimize", "match": title, "enabled": True}],
            }
        ),
        encoding="utf-8",
    )
    config = load_config(config_path)
    proc = subprocess.Popen(
        ["xmessage", "-title", title, "-buttons", "close", "-timeout", "30", "silverback restore test"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        window_id = _wait_visible(title)
        backend = LinuxBackend()
        session = Session()
        debouncer = Debouncer(0)
        approach = handle_line(
            json.dumps({"v": 1, "type": "presence", "state": "approach", "uptime_ms": 70000}),
            config,
            backend,
            debouncer,
            0,
            session,
        )
        assert approach is not None and approach.results[0].ok, approach
        assert window_id in approach.results[0].targets
        hidden = _wait_hidden(window_id, True)
        assert "_NET_WM_STATE_HIDDEN" in hidden, hidden

        restored = handle_line(
            json.dumps({"v": 1, "type": "presence", "state": "clear", "uptime_ms": 90000}),
            config,
            backend,
            debouncer,
            1000,
            session,
        )
        assert restored is not None and restored.results[0].ok, restored
        shown = _wait_hidden(window_id, False)
        assert "_NET_WM_STATE_HIDDEN" not in shown, shown
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
