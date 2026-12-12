import pytest
import multiprocessing
import leadkit.outreach_guard as guard_module
import json
from datetime import date
from time import time

from leadkit.outreach import OPTOUT, build_message, prepare_pitches, walk_pitches
from leadkit.outreach_guard import OutreachGuard
from leadkit.suppression import canonical, filter_suppressed, load_suppression, update_suppression


def sample_lead():
    return {"name": "Example Dental", "phone": "+91 00000 00001", "email": "",
            "status": "no_website", "score": 100, "host": "", "issues": []}


def test_every_template_has_mandatory_optout_line():
    lead = sample_lead()
    for language, line in OPTOUT.items():
        message = build_message(lead, "Ali", "Studio", language)
        assert message is not None
        assert line in message


def test_pitch_suppression_and_wa_link():
    lead = sample_lead()
    pitches = prepare_pitches([lead], "Ali", "Studio")
    assert len(pitches) == 1
    assert pitches[0]["wa_link"].startswith("https://wa.me/910000000001?")
    suppressed = prepare_pitches([lead], "Ali", "Studio", suppressed={"+91 00000 00001"})
    assert suppressed == []


def test_pitch_generation_never_links_suppressed_or_over_cap_leads(tmp_path):
    first = sample_lead()
    second = dict(sample_lead(), name="Second Dental", phone="+91 00000 00002")
    state_path = tmp_path / "state.json"
    state_path.write_text(json.dumps({
        "sent": {"910000000002": time()},
        "daily": {date.today().isoformat(): 0},
    }), encoding="utf-8")
    rows = prepare_pitches([first, second], "Ali", "Studio",
                           state_path=str(state_path), daily_cap=1)
    assert [row["name"] for row in rows] == ["Example Dental"]
    assert rows[0]["wa_link"].startswith("https://wa.me/")
    blocked = prepare_pitches(
        [first], "Ali", "Studio", suppressed={"+91 00000 00001"},
        state_path=str(state_path), daily_cap=1)
    assert blocked == []
    state_path.write_text(json.dumps({
        "sent": {}, "daily": {date.today().isoformat(): 1},
    }), encoding="utf-8")
    over_cap = prepare_pitches([first], "Ali", "Studio",
                               state_path=str(state_path), daily_cap=1)
    assert over_cap == []


def test_walk_guard_rechecks_suppression_by_prepared_key(tmp_path):
    guard = OutreachGuard(suppressed={"lead-123"}, state_path=str(tmp_path / "state.json"))
    assert not guard.is_allowed({"key": "lead-123", "wa_link": "https://wa.me/123"})


def test_suppression_normalizes_phone_and_filters(tmp_path):
    path = str(tmp_path / "data" / "suppression.txt")
    update_suppression("add", "+91 00000 00001", path)
    values = load_suppression(path)
    assert "910000000001" in values
    assert filter_suppressed([sample_lead()], values) == []
    assert canonical("A@EXAMPLE.INVALID") == "a@example.invalid"


def test_walk_mode_enforces_daily_cap_and_cooldown(tmp_path, monkeypatch):
    monkeypatch.setattr("leadkit.outreach.shutil.which", lambda command: None)
    state_path = tmp_path / "state.json"
    rows = [
        {"name": "One", "key": "one", "wa_link": "https://wa.me/+91 00000 00001",
         "score": 100, "message": "Hi"},
        {"name": "Two", "key": "two", "wa_link": "https://wa.me/+91 00000 00002",
         "score": 90, "message": "Hi"},
    ]
    assert walk_pitches(rows, str(state_path), daily_cap=1, input_fn=lambda prompt: "") == 1
    state = json.loads(state_path.read_text(encoding="utf-8"))
    assert list(state["sent"]) == ["one"]
    assert sum(state["daily"].values()) == 1
    assert walk_pitches(rows[:1], str(state_path), daily_cap=30,
                        input_fn=lambda prompt: "") == 0


def _record_from_process(state_path, key, queue):
    guard = OutreachGuard(suppressed=set(), state_path=state_path, daily_cap=3)
    try:
        guard.record_sent({"key": key})
    except RuntimeError:
        queue.put(False)
    else:
        queue.put(True)


def test_daily_cap_is_atomic_across_parallel_processes(tmp_path):
    context = multiprocessing.get_context("fork")
    queue = context.Queue()
    state_path = str(tmp_path / "parallel-state.json")
    workers = [
        context.Process(target=_record_from_process, args=(state_path, "lead-{}".format(i), queue))
        for i in range(10)
    ]
    for worker in workers:
        worker.start()
    results = [queue.get(timeout=15) for _ in workers]
    for worker in workers:
        worker.join(timeout=15)
        assert worker.exitcode == 0
    assert sum(results) == 3
    state = json.loads((tmp_path / "parallel-state.json").read_text(encoding="utf-8"))
    assert sum(state["daily"].values()) == 3
    assert len(state["sent"]) == 3


def test_atomic_state_fallback_without_fcntl(tmp_path, monkeypatch):
    monkeypatch.setattr(guard_module, "fcntl", None)
    path = tmp_path / "fallback" / "state.json"
    guard = OutreachGuard(suppressed=set(), state_path=str(path), daily_cap=1)
    guard.record_sent({"key": "fallback-lead"})
    assert json.loads(path.read_text(encoding="utf-8"))["daily"]
    assert not (tmp_path / "fallback" / "state.json.lockdir").exists()


def test_dashboard_reservations_consume_cap_and_confirm_or_cancel(tmp_path):
    state_path = str(tmp_path / "reserved.json")
    guard = OutreachGuard(suppressed=set(), state_path=state_path, daily_cap=2)
    first = {"name": "First Clinic", "phone": "+91 00000 00001"}
    second = {"name": "Second Clinic", "phone": "+91 00000 00002"}
    draft = {"message": "Hello", "wa_link": "https://wa.me/910000000001"}
    guard.reserve(first, draft)
    assert guard.daily_status() == {
        "daily_cap": 2, "sent_today": 0, "pending": 1, "remaining": 1}
    assert guard.get_reservation(first) == draft
    assert guard.filter([first, second]) == [second]
    guard.record_sent(first)
    assert guard.daily_status() == {
        "daily_cap": 2, "sent_today": 1, "pending": 0, "remaining": 1}
    guard.reserve(second, {"message": "Second", "wa_link": "https://wa.me/910000000002"})
    assert guard.cancel_reservation(second) is True
    assert guard.daily_status()["pending"] == 0
    assert guard.cancel_reservation(second) is False


def test_reserved_send_respects_daily_cap_if_limit_is_lowered(tmp_path):
    guard = OutreachGuard(suppressed=set(), state_path=str(tmp_path / "lowered.json"), daily_cap=2)
    already_sent = {"name": "Sent Clinic", "phone": "+91 00000 00001"}
    reserved = {"name": "Reserved Clinic", "phone": "+91 00000 00002"}
    guard.record_sent(already_sent)
    guard.reserve(reserved, {"message": "Hello", "wa_link": "https://wa.me/910000000002"})
    guard.daily_cap = 1
    with pytest.raises(RuntimeError, match="blocked"):
        guard.record_sent(reserved)
    status = guard.daily_status()
    assert status["sent_today"] == 1
    assert status["pending"] == 0
