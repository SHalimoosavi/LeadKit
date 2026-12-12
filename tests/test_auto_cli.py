import json

from leadkit import cli
from leadkit.auto_engine import LeadStore
from leadkit.cli import main


def test_auto_dry_run_uses_watchlist_without_network(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    config = ('[auto]\ncities = ["Warangal"]\ncategories = ["dentist"]\n'
              'enabled_sources = ["osm"]\ndatabase_path = "private.sqlite3"\n')
    (tmp_path / "leadkit.toml").write_text(config, encoding="utf-8")
    assert main(["--config", "leadkit.toml", "auto", "--dry-run"]) == 0
    assert "1 sources, 1 cities, 1 categories" in capsys.readouterr().out
    assert not (tmp_path / "private.sqlite3").exists()


def test_auto_command_prints_local_store_summary(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "run_auto", lambda *a, **k: {
        "dry_run": False, "collected": 2, "stored": 1, "suppressed": 1,
        "database_path": str(tmp_path / "leads.sqlite3"), "new_total": 1,
        "new_records": 1, "errors": {}})
    assert main(["auto"]) == 0
    assert "collected 2, stored 1, suppressed 1" in capsys.readouterr().out


def test_export_and_stats_use_sqlite_database(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    db = str(tmp_path / "leads.sqlite3")
    with LeadStore(db) as store:
        store.upsert({"name": "Dental One", "phone": "+91 00000 00001",
                      "city": "Warangal", "category": "dentist", "source": "osm"})
        store.upsert({"name": "Gym One", "phone": "+91 00000 00002",
                      "city": "Warangal", "category": "gym", "source": "osm"})
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "suppression.txt").write_text("+91 00000 00001\n", encoding="utf-8")
    out = tmp_path / "dashboard.json"
    assert main(["export", "--dashboard", str(out), "--db", db]) == 0
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["leads"][0]["name"] == "Gym One"
    assert main(["stats", "--db", db]) == 0
    assert "Leads: 1" in capsys.readouterr().out
