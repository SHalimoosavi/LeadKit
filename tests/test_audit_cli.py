import json

from leadkit.cli import main


def test_audit_dry_run_does_not_write_results(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "leads.csv").write_text("name,website\nExample,https://example.test\n",
                                        encoding="utf-8")
    assert main(["audit", "leads.csv", "--dry-run"]) == 0
    assert "Dry run" in capsys.readouterr().out
    assert not (tmp_path / "audit.json").exists()


def test_audit_no_website_lead_is_written(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "leads.csv").write_text("name,website\nNo Site,\n", encoding="utf-8")
    assert main(["audit", "leads.csv", "--out", "out/report"]) == 0
    rows = json.loads((tmp_path / "out/report.json").read_text(encoding="utf-8"))
    assert rows[0]["status"] == "no_website"
    assert rows[0]["score"] == 100
