"""Shared local outreach policy for suppression, daily caps and cooldowns."""
from __future__ import annotations

import json
import time
from datetime import date
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Set

from .suppression import canonical, lead_keys, load_suppression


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

    def _state(self) -> Dict[str, Any]:
        if not self.state_path.exists():
            return {"sent": {}, "daily": {}}
        try:
            state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Cannot read outreach state; refusing to create drafts: {}".format(exc)) from exc
        if not isinstance(state, dict):
            raise RuntimeError("Invalid outreach state; refusing to create drafts")
        state.setdefault("sent", {})
        state.setdefault("daily", {})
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
        today = date.today().isoformat()
        daily = state.get("daily", {})
        if check_daily and int(daily.get(today, 0) or 0) >= self.daily_cap:
            return True
        sent = state.get("sent", {})
        last = float(sent.get(key, 0) or 0)
        return bool(last and time.time() - last < self.cooldown_days * 86400)

    def is_allowed(self, lead: Mapping[str, object]) -> bool:
        return not self._blocked(lead, self._state())

    def filter(self, leads: Iterable[Mapping[str, object]]) -> List[dict]:
        state = self._state()
        today = date.today().isoformat()
        daily = state.get("daily", {})
        remaining = max(0, self.daily_cap - int(daily.get(today, 0) or 0))
        selected: List[dict] = []
        for lead in leads:
            if remaining <= 0:
                break
            if self._blocked(lead, state, check_daily=False):
                continue
            selected.append(dict(lead))
            remaining -= 1
        return selected

    def record_sent(self, lead: Mapping[str, object]) -> None:
        state = self._state()
        if self._blocked(lead, state):
            raise RuntimeError("Outreach guard blocked this lead")
        key = self._key(lead)
        today = date.today().isoformat()
        state["sent"][key] = time.time()
        state["daily"][today] = int(state["daily"].get(today, 0) or 0) + 1
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        self.state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2),
                                   encoding="utf-8")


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
