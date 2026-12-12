"""Shared local outreach policy for suppression, daily caps and cooldowns."""
from __future__ import annotations

import json
import os
import tempfile
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from threading import Lock
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

from .suppression import canonical, lead_keys, load_suppression

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

_STATE_THREAD_LOCK = Lock()


class OutreachGuard:
    """Fail-closed policy shared by pitch generation, walk mode, exports and local APIs."""

    def __init__(self, suppressed: Optional[Set[str]] = None,
                 state_path: str = "outreach-state.json",
                 daily_cap: int = 30, cooldown_days: int = 30) -> None:
        if daily_cap < 1:
            raise ValueError("Daily cap must be at least 1")
        if cooldown_days < 0:
            raise ValueError("Cooldown days cannot be negative")
        values = load_suppression() if suppressed is None else suppressed
        self.suppressed = {canonical(str(value)) for value in values if canonical(str(value))}
        self.state_path = Path(state_path)
        self.daily_cap = daily_cap
        self.cooldown_days = cooldown_days

    @contextmanager
    def _state_lock(self):
        """Serialize state changes across threads and processes."""
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        with _STATE_THREAD_LOCK:
            if fcntl is not None:
                descriptor = os.open(str(self.state_path) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
                stream = os.fdopen(descriptor, "a+")
                try:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
                    yield
                finally:
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                    stream.close()
                return
            lock_dir = Path(str(self.state_path) + ".lockdir")
            deadline = time.monotonic() + 10.0
            while True:
                try:
                    lock_dir.mkdir()
                    break
                except FileExistsError:
                    try:
                        if time.time() - lock_dir.stat().st_mtime > 120:
                            lock_dir.rmdir()
                            continue
                    except OSError:
                        pass
                    if time.monotonic() >= deadline:
                        raise RuntimeError("Timed out waiting for the outreach state lock")
                    time.sleep(0.05)
            try:
                yield
            finally:
                try:
                    lock_dir.rmdir()
                except OSError:
                    pass

    def _write_state(self, state: Dict[str, Any]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(
            prefix=self.state_path.name + ".", suffix=".tmp", dir=str(self.state_path.parent))
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump(state, stream, ensure_ascii=False, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.state_path)
        except BaseException:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def _state(self) -> Dict[str, Any]:
        if not self.state_path.exists():
            return {"sent": {}, "daily": {}, "pending": {}}
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Cannot read outreach state; refusing to create drafts: {}".format(exc)) from exc
        if not isinstance(state, dict):
            raise RuntimeError("Invalid outreach state; refusing to create drafts")
        state.setdefault("sent", {})
        state.setdefault("daily", {})
        state.setdefault("pending", {})
        return state

    @staticmethod
    def _key(lead: Mapping[str, object]) -> str:
        supplied = str(lead.get("key", "") or "").strip()
        if supplied:
            return canonical(supplied)
        for field in ("phone", "email", "id", "lead_id"):
            value = canonical(str(lead.get(field, "") or ""))
            if value:
                return value
        return canonical(str(lead.get("name", "")))

    def _blocked(self, lead: Mapping[str, object], state: Mapping[str, Any],
                 check_daily: bool = True) -> bool:
        key = self._key(lead)
        if lead_keys(lead) & self.suppressed or key in self.suppressed:
            return True
        if not key:
            return True
        pending = state.get("pending", {})
        if key in pending:
            return True
        today = date.today().isoformat()
        daily = state.get("daily", {})
        pending_count = len(pending) if isinstance(pending, dict) else 0
        if check_daily and int(daily.get(today, 0) or 0) + pending_count >= self.daily_cap:
            return True
        sent = state.get("sent", {})
        last = float(sent.get(key, 0) or 0)
        return bool(last and time.time() - last < self.cooldown_days * 86400)

    def is_allowed(self, lead: Mapping[str, object]) -> bool:
        with self._state_lock():
            return not self._blocked(lead, self._state())

    def filter(self, leads: Iterable[Mapping[str, object]]) -> List[dict]:
        with self._state_lock():
            state = self._state()
            today = date.today().isoformat()
            daily = state.get("daily", {})
            pending = state.get("pending", {})
            pending_count = len(pending) if isinstance(pending, dict) else 0
            remaining = max(0, self.daily_cap - int(daily.get(today, 0) or 0) - pending_count)
            selected: List[dict] = []
            for lead in leads:
                if remaining <= 0:
                    break
                if self._blocked(lead, state, check_daily=False):
                    continue
                selected.append(dict(lead))
                remaining -= 1
            return selected

    def daily_status(self) -> Dict[str, int]:
        """Return today's cap usage while holding the same cross-process state lock."""
        with self._state_lock():
            state = self._state()
            today = date.today().isoformat()
            sent_today = int(state.get("daily", {}).get(today, 0) or 0)
            pending = state.get("pending", {})
            pending_count = len(pending) if isinstance(pending, dict) else 0
            return {"daily_cap": self.daily_cap, "sent_today": sent_today,
                    "pending": pending_count,
                    "remaining": max(0, self.daily_cap - sent_today - pending_count)}

    def get_reservation(self, lead: Mapping[str, object]) -> Optional[dict]:
        with self._state_lock():
            entry = self._state().get("pending", {}).get(self._key(lead))
            if isinstance(entry, dict) and isinstance(entry.get("draft"), dict):
                return dict(entry["draft"])
            return None

    def reserve(self, lead: Mapping[str, object], draft: Mapping[str, object]) -> dict:
        """Reserve one daily-cap slot atomically and persist its prepared draft."""
        with self._state_lock():
            state = self._state()
            key = self._key(lead)
            pending = state.setdefault("pending", {})
            existing = pending.get(key)
            if isinstance(existing, dict) and isinstance(existing.get("draft"), dict):
                return dict(existing["draft"])
            if self._blocked(lead, state, check_daily=False):
                raise RuntimeError("Outreach guard blocked this lead")
            today = date.today().isoformat()
            sent_today = int(state.get("daily", {}).get(today, 0) or 0)
            if sent_today + len(pending) >= self.daily_cap:
                raise RuntimeError("Daily outreach limit reached")
            pending[key] = {"created_at": time.time(), "draft": dict(draft)}
            self._write_state(state)
            return dict(draft)

    def cancel_reservation(self, lead: Mapping[str, object]) -> bool:
        with self._state_lock():
            state = self._state()
            pending = state.setdefault("pending", {})
            key = self._key(lead)
            if key not in pending:
                return False
            del pending[key]
            self._write_state(state)
            return True

    def record_sent(self, lead: Mapping[str, object]) -> None:
        with self._state_lock():
            state = self._state()
            key = self._key(lead)
            pending = state.setdefault("pending", {})
            reserved = key in pending
            if reserved:
                del pending[key]
                today_count = int(state.get("daily", {}).get(date.today().isoformat(), 0) or 0)
                if today_count >= self.daily_cap or self._blocked(lead, state, check_daily=False):
                    self._write_state(state)
                    raise RuntimeError("Outreach guard blocked this lead")
            elif self._blocked(lead, state):
                raise RuntimeError("Outreach guard blocked this lead")
            today = date.today().isoformat()
            state["sent"][key] = time.time()
            state["daily"][today] = int(state["daily"].get(today, 0) or 0) + 1
            self._write_state(state)


def export_dashboard_guarded(db_path: str, output_path: str, limit: int = 0,
                             state_path: str = "outreach-state.json",
                             daily_cap: int = 30, cooldown_days: int = 30) -> int:
    """Apply the shared guard to dashboard exports as well as pitch CSV creation."""
    from .auto_engine import export_dashboard

    export_dashboard(db_path, output_path, limit)
    target = Path(output_path)
    payload = json.loads(target.read_text(encoding="utf-8"))
    guard = OutreachGuard(state_path=state_path, daily_cap=daily_cap,
                          cooldown_days=cooldown_days)
    payload["leads"] = guard.filter(payload.get("leads", []))
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(payload["leads"])
