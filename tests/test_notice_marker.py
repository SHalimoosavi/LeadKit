from pathlib import Path

from leadkit.cli import _notice_marker, main


def test_notice_marker_uses_xdg_config_home(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert _notice_marker() == tmp_path / "xdg" / "leadkit" / ".notice-shown"


def test_notice_marker_falls_back_to_user_config(tmp_path, monkeypatch):
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    assert _notice_marker() == tmp_path / ".config" / "leadkit" / ".notice-shown"


def test_read_only_suppression_list_does_not_create_marker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert main(["suppress", "list"]) == 0
    assert not _notice_marker().exists()


def test_dry_run_does_not_create_marker(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    (tmp_path / "leadkit.toml").write_text(
        '[auto]\ncities = ["Warangal"]\ncategories = ["dentist"]\n'
        'enabled_sources = ["osm"]\n', encoding="utf-8")
    assert main(["--config", "leadkit.toml", "auto", "--dry-run"]) == 0
    assert not _notice_marker().exists()


def test_notice_marker_write_failure_does_not_crash(tmp_path, monkeypatch, capsys):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(blocker))
    monkeypatch.chdir(tmp_path)
    assert main(["suppress", "add", "test@example.invalid"]) == 0
    assert "Compliance reminder" in capsys.readouterr().err
    assert not Path(".leadkit-notice-shown").exists()
