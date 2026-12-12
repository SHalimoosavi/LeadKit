"""CI guard: reject tracked lead exports and local databases."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

LEAD_NAME = re.compile(r"(?:^|[/_-])(leads?|prospects?|audit|pitches?|customers?|contacts?|dashboard)(?:[/_.-]|$)", re.I)
SAFE_JSON_FIXTURES = {"tests/fixtures/overpass_sample.json"}


def _contains_lead_record(value: Any) -> bool:
    if isinstance(value, dict):
        keys = {str(key).casefold() for key in value}
        has_identity = bool(keys & {"name", "business_name", "company", "title"})
        has_contact = bool(keys & {"phone", "email", "mobile"})
        has_context = bool(keys & {"website", "address", "city", "category", "url"})
        if has_identity and has_contact and has_context:
            return True
        return any(_contains_lead_record(item) for item in value.values())
    if isinstance(value, list):
        return any(_contains_lead_record(item) for item in value)
    return False


def tracked_lead_files(paths: list[str], root: Path) -> list[str]:
    unsafe = []
    for relative in paths:
        path = Path(relative)
        suffix = path.suffix.casefold()
        normalized = path.as_posix()
        if suffix in {".csv", ".db", ".sqlite", ".sqlite3"} or normalized.endswith(
            (".sqlite3-wal", ".sqlite3-shm")
        ):
            unsafe.append(normalized)
            continue
        if suffix != ".json" or normalized in SAFE_JSON_FIXTURES:
            continue
        if LEAD_NAME.search(normalized):
            unsafe.append(normalized)
            continue
        try:
            payload = json.loads((root / path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if _contains_lead_record(payload):
            unsafe.append(normalized)
    return unsafe


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=str(root), check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    paths = [item.decode("utf-8") for item in result.stdout.split(b"\0") if item]
    unsafe = tracked_lead_files(paths, root)
    if unsafe:
        print("ERROR: lead exports or local databases must never be tracked:", file=sys.stderr)
        for path in unsafe:
            print("  - {}".format(path), file=sys.stderr)
        return 1
    print("Privacy guard passed: no tracked lead exports or local databases.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
