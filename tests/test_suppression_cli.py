import json

from leadkit.cli import main


def test_demo_command_honors_suppression(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    rows = [
        {"name": "Blocked", "phone": "9876543210", "status": "no_website", "score": 100},
        {"name": "Allowed", "phone": "9876543211", "status": "no_website", "score": 100},
    ]
    (tmp_path / "audit.json").write_text(json.dumps(rows), encoding="utf-8")
    assert main(["suppress", "add", "9876543210"]) == 0
    assert main(["demo", "audit.json", "--out", "demos"]) == 0
    pages = list((tmp_path / "demos").glob("*.html"))
    assert len(pages) == 1
    assert "Allowed" in pages[0].read_text(encoding="utf-8")
