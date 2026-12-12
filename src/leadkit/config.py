"""Configuration loading with tomllib and a small TOML fallback."""
from __future__ import annotations
import ast
import re
from pathlib import Path
from typing import Any, Dict

try:
    import tomllib  # type: ignore[import-not-found]
except ImportError:  # Python 3.9-3.10
    tomllib = None  # type: ignore[assignment]


def _without_comment(raw: str) -> str:
    """Strip a TOML comment only when # is outside a quoted string."""
    quote = ""
    escaped = False
    for index, char in enumerate(raw):
        if escaped:
            escaped = False
            continue
        if quote == '"' and char == "\\":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = ""
            continue
        if char in ('"', "'"):
            quote = char
        elif char == "#":
            return raw[:index].rstrip()
    return raw.strip()


def _fallback_toml(text: str) -> Dict[str, Any]:
    """Parse sections and scalar strings, integers, floats and booleans."""
    result: Dict[str, Any] = {}
    current = result
    for number, original in enumerate(text.splitlines(), 1):
        line = original.strip()
        if not line or line.startswith("#"):
            continue
        section = re.fullmatch(r"\[([A-Za-z0-9_.-]+)\]", line)
        if section:
            current = result
            for part in section.group(1).split("."):
                current = current.setdefault(part, {})
            continue
        match = re.fullmatch(r"([A-Za-z0-9_-]+)\s*=\s*(.+)", line)
        if not match:
            raise ValueError("Unsupported TOML syntax on line {}".format(number))
        key, raw = match.groups()
        raw = _without_comment(raw).strip()
        if raw in ("true", "false"):
            value: Any = raw == "true"
        elif re.fullmatch(r"[+-]?\d+", raw):
            value = int(raw)
        elif re.fullmatch(r"[+-]?(?:\d+\.\d*|\d*\.\d+)", raw):
            value = float(raw)
        elif raw.startswith("[") and raw.endswith("]"):
            try:
                value = ast.literal_eval(raw)
            except (SyntaxError, ValueError) as exc:
                raise ValueError("Invalid array on line {}".format(number)) from exc
            if not isinstance(value, list) or any(
                not isinstance(item, (str, int, float, bool)) for item in value
            ):
                raise ValueError("Only flat scalar arrays are supported on line {}".format(number))
        elif raw.startswith(('"', "'")):
            try:
                value = ast.literal_eval(raw)
            except (SyntaxError, ValueError) as exc:
                raise ValueError("Invalid string on line {}".format(number)) from exc
            if not isinstance(value, str):
                raise ValueError("Only strings are supported on line {}".format(number))
        else:
            raise ValueError("Unsupported value on line {}".format(number))
        current[key] = value
    return result


def load_config(path: str = "leadkit.toml") -> Dict[str, Any]:
    config_path = Path(path)
    if not config_path.exists():
        return {}
    if tomllib is not None:
        with config_path.open("rb") as stream:
            return tomllib.load(stream)
    return _fallback_toml(config_path.read_text(encoding="utf-8"))


def merge_config(config: Dict[str, Any], overrides: Dict[str, Any]) -> Dict[str, Any]:
    """Deep-merge non-None CLI overrides over file configuration."""
    merged = dict(config)
    for key, value in overrides.items():
        if value is None:
            continue
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = merge_config(merged[key], value)
        else:
            merged[key] = value
    return merged
