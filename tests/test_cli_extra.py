import csv
import json

import pytest

from leadkit.cli import _load_rows, _write_audit, main


def test_load_rows_json_and_reject_non_array(tmp_path):
    path = tmp_path / "rows.json"
    path.write_text('[{"name":"A"}]', encoding="utf-8")
    assert _load_rows(str(path))[0]["name"] == "A"
    path.write_text('{"name":"A"}', encoding="utf-8")
    with pytest.raises(ValueError, match="JSON array"):
        _load_rows(str(path))


def test_write_audit_csv_formula_safe(tmp_path):
    _write_audit(str(tmp_path / "audit"), [
        {"name": "=2+2", "phone": "+91 00000 00003", "issues": ["no_https", "no_h1"]}
    ])
    with (tmp_path / "audit.csv").open(newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    assert row["name"].startswith("'=")
    assert row["phone"].startswith("'+")
    assert row["issues"] == "no_https|no_h1"


def test_discover_dry_run_avoids_network(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["discover", "--city", "Warangal", "--category", "dentist", "--dry-run"]) == 0
    assert "no network" in capsys.readouterr().out
    assert not (tmp_path / "leads.csv").exists()


def test_stats_excludes_suppressed_rows(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "suppression.txt").write_text("+91 00000 00001\n", encoding="utf-8")
    (tmp_path / "audit.json").write_text(json.dumps([
        {"name": "Blocked", "phone": "+91 00000 00001", "status": "no_website"},
        {"name": "Allowed", "phone": "+91 00000 00002", "status": "live"},
    ]), encoding="utf-8")
    assert main(["stats", "audit.json"]) == 0
    output = capsys.readouterr().out
    assert "Leads: 1" in output
    assert "live: 1" in output
