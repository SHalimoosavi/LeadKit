from pathlib import Path
import re


def test_no_runtime_dependencies_declared():
    text = Path("pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r"(?m)^dependencies\s*=\s*(\[[^\]]*\])", text)
    assert match is not None
    assert not match.group(1).strip("[] \t\r\n")
