"""Compatibility entry point; use the installed leadkit demo command."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from leadkit.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["demo"] + sys.argv[1:]))
