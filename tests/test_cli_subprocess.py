"""Run the installed CLI as a subprocess for every public help entry point."""
import subprocess
import sys

import pytest


@pytest.mark.parametrize("arguments", [
    ("--help",),
    ("discover", "--help"),
    ("audit", "--help"),
    ("demo", "--help"),
    ("pitch", "--help"),
    ("run", "--help"),
    ("auto", "--help"),
    ("export", "--help"),
    ("suppress", "--help"),
    ("stats", "--help"),
    ("serve", "--help"),
])
def test_cli_help_runs_in_a_fresh_process(arguments):
    result = subprocess.run(
        [sys.executable, "-m", "leadkit", *arguments],
        capture_output=True, text=True, check=False, timeout=15)
    assert result.returncode == 0, result.stderr
    assert "usage:" in result.stdout.lower()
