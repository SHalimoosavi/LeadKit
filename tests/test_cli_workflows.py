import csv
import json

from leadkit import cli
from leadkit.cli import main


def test_pitch_command_writes_optout_draft(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rows = [{"name": "Dental One", "phone": "+91 00000 00001", "email": "",
             "status": "no_website", "score": 100, "issues": []}]
    (tmp_path / "audit.json").write_text(json.dumps(rows), encoding="utf-8")
    assert main(["pitch", "audit.json", "--sender", "Ali", "--brand", "Studio",
                 "--out", "drafts.csv"]) == 0
    with (tmp_path / "drafts.csv").open(newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    assert "Reply STOP" in row["message"]
    assert row["wa_link"].startswith("https://wa.me/")


def test_run_command_delegates_to_pipeline(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "run_pipeline", lambda **kwargs: {
        "discovered": 3, "audited": 3, "demos": 2, "pitches": 3})
    assert main(["run", "--city", "Warangal", "--category", "dentist",
                 "--sender", "Ali", "--brand", "Studio"]) == 0
    assert "discovered=3" in capsys.readouterr().out


def test_suppress_requires_value_and_verbose_reports_error(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["suppress", "add", "--verbose"]) == 1
    output = capsys.readouterr().err
    assert "requires a phone" in output
    assert "Traceback" in output


def test_discover_csv_import_uses_normalized_schema(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "source.csv").write_text(
        "title,phoneUnformatted,categoryName\nDental One,+91 00000 00001,dentist\n",
        encoding="utf-8")
    assert main(["discover", "--csv", "source.csv", "--out", "leads.csv"]) == 0
    with (tmp_path / "leads.csv").open(newline="", encoding="utf-8") as stream:
        row = next(csv.DictReader(stream))
    assert row["name"] == "Dental One"
    assert row["category"] == "dentist"

def test_discover_cli_radius_flag_overrides_toml(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "leadkit.toml").write_text("[discovery]\nradius_km = 23\n", encoding="utf-8")
    seen = []
    monkeypatch.setattr(cli, "discover_osm", lambda city, category, radius: seen.append(radius) or [])
    assert main(["--config", "leadkit.toml", "discover", "--city", "Warangal",
                 "--category", "dentist", "--out", "from-config.csv"]) == 0
    assert seen[-1] == 23
    assert main(["--config", "leadkit.toml", "discover", "--city", "Warangal",
                 "--category", "dentist", "--radius", "5", "--out", "from-flag.csv"]) == 0
    assert seen[-1] == 5


def test_demo_and_pitch_read_config_defaults(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    config = ('[general]\ncountry_code = "91"\n'
              '[demo]\nbrand = "Config Studio"\ntheme = "clinic"\n'
              'output_dir = "configured-demos"\nmin_score = 80\n'
              '[pitch]\nlanguage = "te"\noutput = "configured-pitches.csv"\nmin_score = 40\n')
    (tmp_path / "leadkit.toml").write_text(config, encoding="utf-8")
    rows = [{"name": "Clinic", "phone": "+91 00000 00001", "status": "no_website",
             "score": 100, "issues": []}]
    (tmp_path / "audit.json").write_text(json.dumps(rows), encoding="utf-8")
    assert main(["--config", "leadkit.toml", "demo", "audit.json"]) == 0
    demo = next((tmp_path / "configured-demos").glob("*.html")).read_text(encoding="utf-8")
    assert "Config Studio" in demo
    assert "Healthcare" in demo
    assert main(["--config", "leadkit.toml", "pitch", "audit.json",
                 "--sender", "Ali", "--brand", "Studio"]) == 0
    with (tmp_path / "configured-pitches.csv").open(newline="", encoding="utf-8") as stream:
        pitch = next(csv.DictReader(stream))
    assert "మీకు ఆసక్తి లేకపోతే STOP" in pitch["message"]
