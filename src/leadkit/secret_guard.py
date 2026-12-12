"""High-confidence secret-pattern checks for tracked repository files."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import List, Tuple

_PATTERNS = (
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("aws-access-key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    ("github-fine-grained-token", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{50,}\b")),
    ("slack-token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("stripe-live-key", re.compile(r"\b(?:sk|rk)_live_[0-9A-Za-z]{24,}\b")),
)


def find_secret_patterns(text: str) -> List[str]:
    """Return labels only; never return the matched credential itself."""
    return [label for label, pattern in _PATTERNS if pattern.search(text)]


def scan_tracked_files(root: str = ".") -> List[Tuple[str, str]]:
    """Scan tracked UTF-8 text files; untracked local secrets are not committed."""
    result = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True)
    failures: List[Tuple[str, str]] = []
    for raw_path in result.stdout.split(b"\0"):
        if not raw_path:
            continue
        path = Path(root) / raw_path.decode("utf-8", "replace")
        try:
            data = path.read_bytes()
            if len(data) > 2_000_000:
                continue
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for label in find_secret_patterns(text):
            failures.append((str(path), label))
    return failures
