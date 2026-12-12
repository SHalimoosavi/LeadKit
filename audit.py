"""Compatibility entry point; use the installed leadkit audit command."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from leadkit.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main(["audit"] + sys.argv[1:]))
