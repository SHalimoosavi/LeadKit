"""CI guard: reject tracked lead exports, contact details and local databases."""
from __future__ import annotations

import ipaddress
import re
import subprocess
import sys
from pathlib import Path

LEAD_NAME = re.compile(
    r"(?:^|[/_-])(leads?|prospects?|audit|pitches?|customers?|contacts?|dashboard)(?:[/_.-]|$)",
    re.I,
)
PHONE_PATTERN = re.compile(r"(?<![\\w])\\+?\\d(?:[\\s().-]*\\d){9,12}(?![\\w])")
EMAIL_PATTERN = re.compile(r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\\.[A-Z]{2,}", re.I)

# Deliberately synthetic, non-routable test values only.
FAKE_PHONE_NUMBERS = {
    "91" + "00000" + "00001",
    "91" + "00000" + "00002",
    "91" + "00000" + "00003",
}
FAKE_EMAIL_PATTERN = re.compile(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\\.invalid$", re.I)


def _is_ip_address(value: str) -> bool:
    try:
        ipaddress.ip_address(value.strip())
        return True
    except ValueError:
        return False


def _contains_real_contact_data(text: str) -> bool:
    for match in PHONE_PATTERN.finditer(text):
        digits = re.sub(r"\\D", "", match.group(0))
        if digits in FAKE_PHONE_NUMBERS or _is_ip_address(match.group(0)):
            continue
        return True
    for match in EMAIL_PATTERN.finditer(text):
        if FAKE_EMAIL_PATTERN.fullmatch(match.group(0)):
            continue
        return True
    return False


def tracked_lead_files(paths: list[str], root: Path) -> list[str]:
    """Return tracked paths containing lead exports or non-fake contact data."""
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
        if suffix == ".json" and LEAD_NAME.search(normalized):
            unsafe.append(normalized)
            continue
        try:
            text = (root / path).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError):
            # Binary assets are not text contact-data sources.
            continue
        if _contains_real_contact_data(text):
            unsafe.append(normalized)
    return unsafe


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=str(root), check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    paths = [item.decode("utf-8") for item in result.stdout.split(b"\\0") if item]
    unsafe = tracked_lead_files(paths, root)
    if unsafe:
        print("ERROR: tracked files contain lead exports or non-synthetic contact details:", file=sys.stderr)
        for path in unsafe:
            print("  - {}".format(path), file=sys.stderr)
        return 1
    print("Privacy guard passed: no tracked lead exports or non-synthetic contact details.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
