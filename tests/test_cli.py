from leadkit.cli import main
from leadkit.config import _fallback_toml, merge_config


def test_cli_version(capsys):
    import pytest
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert "leadkit" in capsys.readouterr().out


def test_suppression_roundtrip(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["suppress", "add", "Example@Email.com"]) == 0
    assert main(["suppress", "list"]) == 0
    assert "example@email.com" in (tmp_path / "data" / "suppression.txt").read_text()


def test_fallback_config_and_override():
    parsed = _fallback_toml("[audit]\ntimeout_seconds = 15\nenabled = true\n")
    assert parsed["audit"]["timeout_seconds"] == 15
    assert parsed["audit"]["enabled"] is True
    merged = merge_config(parsed, {"audit": {"timeout_seconds": 20}})
    assert merged["audit"]["timeout_seconds"] == 20
