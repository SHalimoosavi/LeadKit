import importlib.util
import json
from pathlib import Path


def _module():
    path = Path(__file__).resolve().parents[1] / "scripts" / "check_no_tracked_leads.py"
    spec = importlib.util.spec_from_file_location("privacy_guard", path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_privacy_guard_detects_csv_and_sqlite_paths(tmp_path):
    module = _module()
    assert module.tracked_lead_files(["leads.csv", "private.sqlite3"], tmp_path) == [
        "leads.csv", "private.sqlite3"]


def test_privacy_guard_rejects_real_looking_phone_in_any_text_file(tmp_path):
    module = _module()
    phone = "98765" + "43210"
    (tmp_path / "notes.py").write_text("contact = '" + phone + "'\n", encoding="utf-8")
    assert module.tracked_lead_files(["notes.py"], tmp_path) == ["notes.py"]


def test_privacy_guard_rejects_non_allowlisted_email(tmp_path):
    module = _module()
    email = "person@" + "example.com"
    (tmp_path / "notes.md").write_text("Contact: " + email, encoding="utf-8")
    assert module.tracked_lead_files(["notes.md"], tmp_path) == ["notes.md"]


def test_privacy_guard_allows_synthetic_fixture_without_path_exemption(tmp_path):
    module = _module()
    assert not hasattr(module, "SAFE_JSON_FIXTURES")
    fixture = tmp_path / "tests" / "fixtures" / "overpass_sample.json"
    fixture.parent.mkdir(parents=True)
    phone = "+91 " + "00000 " + "00001"
    fixture.write_text(json.dumps({
        "elements": [{"tags": {
            "name": "Fictional Dental Demo",
            "phone": phone,
            "addr:city": "Warangal",
        }}]
    }), encoding="utf-8")
    assert module.tracked_lead_files(
        ["tests/fixtures/overpass_sample.json"], tmp_path) == []
