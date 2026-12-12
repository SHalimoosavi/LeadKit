import subprocess
import sys
from pathlib import Path


def test_legacy_script_entrypoints_delegate_to_cli():
    root = Path(__file__).resolve().parents[1]
    for script, command in (("audit.py", "audit"), ("demo.py", "demo"), ("pitch.py", "pitch")):
        result = subprocess.run(
            [sys.executable, str(root / "legacy" / script), "--help"],
            cwd=str(root), capture_output=True, text=True, timeout=15)
        assert result.returncode == 0
        assert "usage: leadkit {}".format(command) in result.stdout
