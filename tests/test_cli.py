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
    assert main(["suppress", "add", "Lead@example.invalid"]) == 0
    assert main(["suppress", "list"]) == 0
    assert "lead@example.invalid" in (tmp_path / "data" / "suppression.txt").read_text()


def test_fallback_config_and_override():
    parsed = _fallback_toml("[audit]\ntimeout_seconds = 15\nenabled = true\n")
    assert parsed["audit"]["timeout_seconds"] == 15
    assert parsed["audit"]["enabled"] is True
    merged = merge_config(parsed, {"audit": {"timeout_seconds": 20}})
    assert merged["audit"]["timeout_seconds"] == 20

def test_run_dry_run_never_needs_network_or_files(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["run", "--city", "Warangal", "--category", "dentist",
                 "--sender", "Ali", "--brand", "Studio", "--dry-run"]) == 0
    assert "Dry run" in capsys.readouterr().out
    assert not (tmp_path / "leadkit-output").exists()

def test_python_module_entrypoint(monkeypatch):
    import runpy
    import sys
    import pytest
    monkeypatch.setattr(sys, "argv", ["leadkit", "--version"])
    with pytest.raises(SystemExit) as exc:
        runpy.run_module("leadkit.__main__", run_name="__main__")
    assert exc.value.code == 0



def test_stats_without_data_is_helpful_and_successful(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["stats"]) == 0
    output = capsys.readouterr().out
    assert "No leads yet." in output
    assert "leadkit discover --city ... --category ..." in output


def test_doctor_offline_skips_network(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    import leadkit.cli as cli
    monkeypatch.setattr(cli, "doctor_network_checks", lambda *a: (_ for _ in ()).throw(AssertionError("network called")))
    assert main(["doctor", "--offline"]) == 0
    output = capsys.readouterr().out
    assert "Python:" in output
    assert "Config:" in output
    assert "Data directory: writable" in output
    assert "SQLite: available" in output
    assert "Network: skipped" in output


def test_doctor_online_uses_offline_stubbed_checks(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    import leadkit.cli as cli
    monkeypatch.setattr(cli, "doctor_network_checks", lambda mirrors: [
        ("https://nominatim.openstreetmap.org/search", 200, 12.5, "reachable"),
        ("https://overpass.example/api", 503, 23.0, "HTTP 503: unavailable"),
    ])
    assert main(["doctor"]) == 0
    output = capsys.readouterr().out
    assert "HTTP 200" in output and "12 ms" in output
    assert "HTTP 503" in output and "23 ms" in output


def test_discover_writes_output_and_reports_counts(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    import leadkit.cli as cli
    class FakeDiscovery:
        def __init__(self, **kwargs):
            pass
        def discover(self, city, category, radius, limit):
            return [
                {"name": "Clinic A", "website": "", "phone": "111"},
                {"name": "Clinic B", "website": "https://example.invalid", "phone": "222"},
            ]
    monkeypatch.setattr(cli, "OSMDiscovery", FakeDiscovery)
    assert main(["discover", "--city", "Warangal", "--category", "dentist"]) == 0
    assert (tmp_path / "leads.csv").is_file()
    output = capsys.readouterr().out
    assert "Found 2 businesses" in output
    assert "1 have no website" in output
    assert "leads.csv" in output
