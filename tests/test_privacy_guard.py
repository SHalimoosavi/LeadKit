import importlib.util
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


def test_privacy_guard_detects_json_lead_records(tmp_path):
    module = _module()
    (tmp_path / "records.json").write_text(
        '[{"name":"Clinic","phone":"1234567890","website":"","city":"Warangal"}]',
        encoding="utf-8")
    assert module.tracked_lead_files(["records.json"], tmp_path) == ["records.json"]


def test_privacy_guard_allows_recorded_overpass_fixture(tmp_path):
    module = _module()
    assert module.tracked_lead_files(
        ["tests/fixtures/overpass_sample.json"], tmp_path) == []
