"""Apply warmup, debounce, and restore for one sensor line."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from silverback.actions import ActionResult, Minimizer, run_actions
from silverback.config import AppConfig
from silverback.protocol import Event, ProtocolError, parse_line


class Debouncer:
    """Suppress repeated approach events inside a time window.

    The window is measured from the last accepted approach, using the
    computer's clock. A clear event does not reset it. Warmup lines and
    hello do not count as accepted approaches. hello clears the window so
    a rebooted board is not stuck behind an old timestamp.
    """

    def __init__(self, window_ms: int) -> None:
        self.window_ms = window_ms
        self._last: dict[str, int] = {}

    def allow(self, key: str, now_ms: int) -> bool:
        if self.window_ms <= 0:
            self._last[key] = now_ms
            return True
        previous = self._last.get(key)
        if previous is not None and now_ms - previous < self.window_ms:
            return False
        self._last[key] = now_ms
        return True

    def reset(self) -> None:
        self._last.clear()


@dataclass
class Session:
    """Windows minimized by the current occupancy, in this process only.

    A second approach while the session is open does not run actions again.
    clear closes the session after attempting restore. The list is not
    written to disk. A new `silverback trigger` process does not see it.
    """

    open: bool = False
    ids: list[str] = field(default_factory=list)
    matches: list[str] = field(default_factory=list)

    def close(self) -> None:
        self.open = False
        self.ids.clear()
        self.matches.clear()

    def note_approach(self, results: Sequence[ActionResult], *, dry_run: bool) -> None:
        self.open = True
        if dry_run:
            self.ids.clear()
            self.matches = [result.match for result in results if result.implemented and result.ok]
            return
        ids: list[str] = []
        matches: list[str] = []
        for result in results:
            if result.action != "minimize" or not result.implemented or not result.ok:
                continue
            if result.match not in matches:
                matches.append(result.match)
            for window_id in result.targets:
                if window_id not in ids:
                    ids.append(window_id)
        self.ids = ids
        self.matches = matches


@dataclass(frozen=True)
class Outcome:
    event: Event | None
    error: str | None
    suppressed: bool
    note: str | None
    results: tuple[ActionResult, ...]


def in_sensor_warmup(event: Event, warmup_ms: int) -> bool:
    """True when a presence line is still inside the sensor's warmup.

    The stock sketch stamps uptime_ms from millis() since boot. Lines with
    no uptime_ms are not treated as warmup, so a hand-written event still
    runs. warmup_ms of 0 disables the guard.
    """
    if warmup_ms <= 0 or event.uptime_ms is None:
        return False
    return event.uptime_ms < warmup_ms


def handle_line(
    line: str,
    config: AppConfig,
    backend: Minimizer,
    debouncer: Debouncer,
    now_ms: int,
    session: Session,
    *,
    dry_run: bool = False,
) -> Outcome | None:
    """Handle one line. Blank lines return None so the caller can skip them."""
    if not line.strip():
        return None
    try:
        event = parse_line(line)
    except ProtocolError as exc:
        return Outcome(None, str(exc), False, None, ())

    if event.type == "hello":
        debouncer.reset()
        fw = event.fw or "?"
        transport = event.transport or "?"
        return Outcome(event, None, False, f"hello fw={fw} transport={transport}", ())

    if event.type == "heartbeat":
        return Outcome(event, None, False, "heartbeat", ())

    if event.type == "presence" and in_sensor_warmup(event, config.warmup_ms):
        state = event.state or "presence"
        return Outcome(event, None, True, f"{state} ignored during sensor warmup", ())

    if event.state == "clear":
        return _restore(event, backend, session, dry_run=dry_run)

    if not debouncer.allow("approach", now_ms):
        return Outcome(event, None, True, "approach suppressed by debounce", ())

    if session.open:
        return Outcome(event, None, True, "approach ignored; session already open", ())

    results = run_actions(config, backend, dry_run=dry_run)
    session.note_approach(results, dry_run=dry_run)
    return Outcome(event, None, False, "approach", tuple(results))


def _restore(
    event: Event,
    backend: Minimizer,
    session: Session,
    *,
    dry_run: bool,
) -> Outcome:
    if not session.open:
        return Outcome(event, None, False, "clear received; nothing to restore", ())

    label = ", ".join(session.matches) if session.matches else "windows"
    if dry_run:
        results = tuple(
            ActionResult("restore", match, True, True, "dry-run: not executed")
            for match in session.matches
        )
        session.close()
        if not results:
            return Outcome(event, None, False, "clear received; nothing to restore", ())
        return Outcome(event, None, False, "clear", results)

    if not session.ids:
        session.close()
        return Outcome(event, None, False, "clear received; nothing to restore", ())

    restore = getattr(backend, "restore_minimized", None)
    if restore is None:
        session.close()
        result = ActionResult(
            "restore",
            label,
            False,
            False,
            "restore is not available on this backend",
        )
        return Outcome(event, None, False, "clear", (result,))

    raw = restore(list(session.ids))
    result = ActionResult(
        "restore",
        label,
        raw.implemented,
        raw.ok,
        raw.detail,
        raw.targets,
    )
    # Close even when restore fails so a later approach can try again.
    session.close()
    return Outcome(event, None, False, "clear", (result,))
