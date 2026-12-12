"""Shared local suppression-list handling for all lead workflows."""
from __future__ import annotations
import re
from pathlib import Path
from typing import Iterable, List, Mapping, Set


def canonical(value: str) -> str:
    value = (value or "").strip().casefold()
    if "@" in value:
        return value
    digits = re.sub(r"\D", "", value)
    return digits if len(digits) >= 7 else value


def lead_keys(lead: Mapping[str, object]) -> Set[str]:
    values = [
        str(lead.get("phone", "")),
        str(lead.get("email", "")),
        str(lead.get("id", lead.get("place_id", ""))),
        str(lead.get("lead_id", "")),
    ]
    return {key for key in (canonical(value) for value in values) if key}


def load_suppression(path: str = "data/suppression.txt") -> Set[str]:
    source = Path(path)
    if not source.exists():
        return set()
    return {canonical(value) for value in source.read_text(encoding="utf-8").splitlines()
            if canonical(value)}


def update_suppression(action: str, value: str, path: str = "data/suppression.txt") -> Set[str]:
    if action not in ("add", "remove"):
        raise ValueError("Suppression action must be add or remove")
    key = canonical(value)
    if not key:
        raise ValueError("Suppression value must not be empty")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    values = load_suppression(path)
    if action == "add":
        values.add(key)
    else:
        values.discard(key)
    target.write_text("\n".join(sorted(values)) + ("\n" if values else ""), encoding="utf-8")
    return values


def filter_suppressed(leads: Iterable[Mapping[str, object]],
                      suppressed: Set[str]) -> List[dict]:
    return [dict(lead) for lead in leads if not (lead_keys(lead) & suppressed)]
