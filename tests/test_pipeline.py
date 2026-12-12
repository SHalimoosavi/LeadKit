import json

from leadkit import pipeline


def test_pipeline_runs_all_stages_locally(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "discover_osm", lambda city, category, radius: [
        {"name": "Dental One", "phone": "+91 00000 00001", "website": "", "email": "",
         "city": city, "category": category, "address": "", "rating": "", "reviews": "",
         "maps_url": "", "latitude": "17.9", "longitude": "79.5"}
    ])
    monkeypatch.setattr(pipeline, "load_suppression", lambda: set())
    monkeypatch.setattr(pipeline, "audit_lead", lambda lead, auditor, cache, weights: dict(
        lead, status="no_website", host="", issues=[], details={}, score=100))
    result = pipeline.run_pipeline(
        city="Warangal", category="dentist", sender="Ali", brand="Studio",
        output_dir=str(tmp_path / "output"), theme="clinic")
    assert result["discovered"] == 1
    assert result["audited"] == 1
    assert result["demos"] == 1
    assert result["pitches"] == 1
    assert (tmp_path / "output" / "leads.csv").exists()
    audit = json.loads((tmp_path / "output" / "audit.json").read_text(encoding="utf-8"))
    assert audit[0]["status"] == "no_website"
    assert (tmp_path / "output" / "demos").is_dir()
    assert (tmp_path / "output" / "pitches.csv").exists()


def test_pipeline_rejects_missing_sender(tmp_path):
    try:
        pipeline.run_pipeline("Warangal", "dentist", "", "Studio", output_dir=str(tmp_path))
    except ValueError as exc:
        assert "sender and brand" in str(exc)
    else:
        raise AssertionError("Expected missing sender to be rejected")
