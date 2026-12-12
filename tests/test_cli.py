from leadkit.cli import main, _notice_marker, _show_notice_once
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


def test_fallback_config_keeps_hash_inside_quoted_strings():
    parsed = _fallback_toml(
        '[app]\nlabel = "clinic #2" # this is a comment\n'
        "note = 'owner #1' # another comment\n"
        'escaped = "a quote: \\" and hash #3"\n'
    )
    assert parsed["app"]["label"] == "clinic #2"
    assert parsed["app"]["note"] == "owner #1"
    assert parsed["app"]["escaped"] == 'a quote: " and hash #3'


def test_notice_marker_uses_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert _notice_marker() == tmp_path / "xdg" / "leadkit" / ".notice-shown"


def test_notice_marker_falls_back_to_user_config(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert _notice_marker() == tmp_path / ".config" / "leadkit" / ".notice-shown"


def test_notice_write_failure_does_not_crash(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(blocker))
    _show_notice_once()
    assert "Compliance reminder" in capsys.readouterr().err
