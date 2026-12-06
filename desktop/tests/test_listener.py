import json

from silverback.actions import ActionResult
from silverback.config import load_config
from silverback.listener import Debouncer, Session, handle_line


class RecordingBackend:
    def __init__(self):
        self.matches = []
        self.restored = []
        self.fail_restore = False

    def minimize_matching(self, match):
        self.matches.append(match)
        return ActionResult("minimize", match, True, True, "recorded", ("win-1",))

    def restore_minimized(self, window_ids):
        self.restored.extend(window_ids)
        if self.fail_restore:
            return ActionResult("restore", "", True, False, "restore failed", ())
        return ActionResult(
            "restore",
            "",
            True,
            True,
            f"windowmap issued for {len(window_ids)} window(s)",
            tuple(window_ids),
        )


def _config(tmp_path, debounce_ms=2000, warmup_ms=60000, actions=None):
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "version": 1,
                "debounce_ms": debounce_ms,
                "warmup_ms": warmup_ms,
                "actions": actions or [{"type": "minimize", "match": "Notes"}],
            }
        ),
        encoding="utf-8",
    )
    return load_config(path)


def _approach(uptime_ms):
    return json.dumps({"v": 1, "type": "presence", "state": "approach", "uptime_ms": uptime_ms})


def _clear(uptime_ms):
    return json.dumps({"v": 1, "type": "presence", "state": "clear", "uptime_ms": uptime_ms})


def test_debouncer_window_and_zero():
    debouncer = Debouncer(1000)
    assert debouncer.allow("approach", 0)
    assert not debouncer.allow("approach", 999)
    assert debouncer.allow("approach", 1000)
    assert not debouncer.allow("approach", 1500)
    open_window = Debouncer(0)
    assert open_window.allow("approach", 5)
    assert open_window.allow("approach", 5)
    debouncer.reset()
    assert debouncer.allow("approach", 1500)


def test_blank_and_invalid_lines(tmp_path):
    config = _config(tmp_path)
    backend = RecordingBackend()
    debouncer = Debouncer(config.debounce_ms)
    session = Session()
    assert handle_line("  \n", config, backend, debouncer, 0, session) is None
    outcome = handle_line("{", config, backend, debouncer, 0, session)
    assert outcome is not None
    assert outcome.error
    assert outcome.results == ()
    assert backend.matches == []


def test_hello_heartbeat_and_idle_clear_do_not_minimize(tmp_path):
    config = _config(tmp_path)
    backend = RecordingBackend()
    debouncer = Debouncer(config.debounce_ms)
    session = Session()
    hello = handle_line(
        '{"v":1,"type":"hello","fw":"0.1.0","transport":"usb-serial"}',
        config,
        backend,
        debouncer,
        0,
        session,
    )
    beat = handle_line('{"v":1,"type":"heartbeat"}', config, backend, debouncer, 1, session)
    clear = handle_line(_clear(90000), config, backend, debouncer, 2, session)
    assert hello.note == "hello fw=0.1.0 transport=usb-serial"
    assert beat.note == "heartbeat"
    assert clear.note == "clear received; nothing to restore"
    assert backend.matches == []
    assert backend.restored == []


def test_approach_runs_once_inside_the_debounce_window(tmp_path):
    config = _config(tmp_path, debounce_ms=2000, warmup_ms=0)
    backend = RecordingBackend()
    debouncer = Debouncer(config.debounce_ms)
    session = Session()
    line = _approach(100)
    first = handle_line(line, config, backend, debouncer, 100, session)
    second = handle_line(line, config, backend, debouncer, 500, session)
    third = handle_line(line, config, backend, debouncer, 2100, session, dry_run=True)
    assert first.note == "approach"
    assert first.results[0].detail == "recorded"
    assert second.suppressed
    assert second.note == "approach suppressed by debounce"
    assert second.results == ()
    assert third.note == "approach ignored; session already open"
    assert backend.matches == ["Notes"]


def test_warmup_edges_do_not_retrigger_after_two_seconds(tmp_path):
    """A PIR can chatter for a minute. Gaps longer than debounce must not run actions."""
    config = _config(tmp_path, debounce_ms=2000, warmup_ms=60000)
    backend = RecordingBackend()
    debouncer = Debouncer(config.debounce_ms)
    session = Session()
    ignored = []
    for uptime, now in ((800, 0), (4000, 5000), (20000, 25000), (59000, 60000)):
        outcome = handle_line(_approach(uptime), config, backend, debouncer, now, session)
        ignored.append(outcome.note)
        assert outcome.suppressed
        assert outcome.results == ()
    assert ignored == ["approach ignored during sensor warmup"] * 4
    assert backend.matches == []
    assert not session.open

    # A warmup clear must not restore, and must not arm a session.
    warmup_clear = handle_line(_clear(9000), config, backend, debouncer, 70000, session)
    assert warmup_clear.note == "clear ignored during sensor warmup"
    assert backend.restored == []

    ran = handle_line(_approach(65000), config, backend, debouncer, 80000, session)
    assert ran.note == "approach"
    assert backend.matches == ["Notes"]
    assert session.open
    assert session.ids == ["win-1"]

    # Another approach after debounce, still in the same visit, does not run again.
    again = handle_line(_approach(80000), config, backend, debouncer, 90000, session)
    assert again.note == "approach ignored; session already open"
    assert backend.matches == ["Notes"]


def test_warmup_boundary_is_exclusive(tmp_path):
    config = _config(tmp_path, debounce_ms=0, warmup_ms=60000)
    backend = RecordingBackend()
    outcome = handle_line(_approach(60000), config, backend, Debouncer(0), 0, Session())
    assert outcome.note == "approach"
    assert backend.matches == ["Notes"]


def test_clear_restores_and_ends_the_session(tmp_path):
    config = _config(tmp_path, debounce_ms=0, warmup_ms=60000)
    backend = RecordingBackend()
    debouncer = Debouncer(config.debounce_ms)
    session = Session()
    handle_line(_approach(70000), config, backend, debouncer, 0, session)
    # A warmup clear in the middle of a visit must leave the windows minimized.
    handle_line(_clear(1000), config, backend, debouncer, 1000, session)
    assert backend.restored == []
    assert session.open

    restored = handle_line(_clear(90000), config, backend, debouncer, 2000, session)
    assert restored.note == "clear"
    assert restored.results[0].ok
    assert restored.results[0].match == "Notes"
    assert "windowmap issued for 1" in restored.results[0].detail
    assert backend.restored == ["win-1"]
    assert not session.open

    handle_line(_approach(100000), config, backend, debouncer, 3000, session)
    assert backend.matches == ["Notes", "Notes"]


def test_failed_restore_still_ends_the_session(tmp_path):
    config = _config(tmp_path, debounce_ms=0, warmup_ms=0)
    backend = RecordingBackend()
    backend.fail_restore = True
    debouncer = Debouncer(0)
    session = Session()
    handle_line(_approach(100), config, backend, debouncer, 0, session)
    outcome = handle_line(_clear(200), config, backend, debouncer, 1, session)
    assert outcome.results[0].ok is False
    assert not session.open
    handle_line(_approach(300), config, backend, debouncer, 2, session)
    assert backend.matches == ["Notes", "Notes"]


def test_hello_resets_debounce_but_keeps_the_session(tmp_path):
    config = _config(tmp_path, debounce_ms=5000, warmup_ms=0)
    backend = RecordingBackend()
    debouncer = Debouncer(config.debounce_ms)
    session = Session()
    handle_line(_approach(100), config, backend, debouncer, 0, session)
    hello = handle_line(
        '{"v":1,"type":"hello","fw":"0.1.0","transport":"usb-serial","uptime_ms":1}',
        config,
        backend,
        debouncer,
        100,
        session,
    )
    assert hello.note.startswith("hello ")
    assert session.open
    again = handle_line(_approach(70000), config, backend, debouncer, 200, session)
    assert again.note == "approach ignored; session already open"
    assert backend.matches == ["Notes"]
    restored = handle_line(_clear(90000), config, backend, debouncer, 300, session)
    assert backend.restored == ["win-1"]
    assert restored.results[0].ok


def test_missing_uptime_is_not_warmup(tmp_path):
    config = _config(tmp_path, debounce_ms=0, warmup_ms=60000)
    backend = RecordingBackend()
    session = Session()
    outcome = handle_line(
        '{"v":1,"type":"presence","state":"approach"}',
        config,
        backend,
        Debouncer(0),
        0,
        session,
    )
    assert outcome.note == "approach"
    assert backend.matches == ["Notes"]


def test_dry_run_clear_does_not_call_restore(tmp_path):
    config = _config(tmp_path, debounce_ms=0, warmup_ms=0)
    backend = RecordingBackend()
    session = Session()
    debouncer = Debouncer(0)
    handle_line(_approach(100), config, backend, debouncer, 0, session, dry_run=True)
    assert backend.matches == []
    outcome = handle_line(_clear(200), config, backend, debouncer, 1, session, dry_run=True)
    assert outcome.note == "clear"
    assert outcome.results[0].detail == "dry-run: not executed"
    assert outcome.results[0].match == "Notes"
    assert backend.restored == []
    assert not session.open
