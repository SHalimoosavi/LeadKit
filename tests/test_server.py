import json
import threading
import urllib.error
import urllib.request

import pytest

import leadkit.server as server_module
from leadkit.server import create_server


@pytest.fixture
def running_server(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    server, token = create_server(
        port=0,
        db_path=str(tmp_path / "private.sqlite3"),
        config={"outreach": {"state_path": str(tmp_path / "state.json"),
                             "daily_cap": 10, "cooldown_days": 30}},
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:{}".format(server.server_port)
    try:
        yield base, token, server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def call(base, path, token=None, method="GET", payload=None, headers=None):
    request_headers = dict(headers or {})
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        request_headers["Content-Type"] = "application/json"
    if token:
        request_headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request(base + path, data=data, headers=request_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            body = response.read()
            try:
                parsed = json.loads(body.decode("utf-8"))
            except (UnicodeError, ValueError):
                parsed = body
            return response.status, parsed, response.headers
    except urllib.error.HTTPError as error:
        body = error.read()
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeError, ValueError):
            parsed = body
        return error.code, parsed, error.headers


def test_static_app_is_served_without_api_token_and_database_is_not_public(running_server):
    base, _token, _server = running_server
    status, body, _headers = call(base, "/app/")
    assert status == 200
    assert b"LeadKit" in body
    status, _body, _headers = call(base, "/private.sqlite3")
    assert status == 404


def test_api_requires_token_and_validates_host_and_cors(running_server):
    base, token, server = running_server
    status, body, _headers = call(base, "/api/health")
    assert status == 401
    assert "token" in body["error"].lower()
    status, _body, _headers = call(
        base, "/api/health", token,
        headers={"Host": "attacker.example:{}".format(server.server_port)})
    assert status == 403
    status, _body, _headers = call(
        base, "/api/health", token, headers={"Origin": "https://attacker.example"})
    assert status == 403
    origin = "http://127.0.0.1:{}".format(server.server_port)
    status, body, headers = call(base, "/api/health", token, headers={"Origin": origin})
    assert status == 200 and body["ok"] is True
    assert headers.get("Access-Control-Allow-Origin") == origin


def test_api_discover_leads_status_pitch_suppression_and_export(running_server, monkeypatch):
    base, token, _server = running_server
    monkeypatch.setattr(server_module, "discover_osm", lambda *args, **kwargs: [{
        "name": "Fictional Dental Demo", "phone": "+91 00000 00001", "email": "",
        "website": "", "city": "Warangal", "category": "dentist",
        "maps_url": "https://www.openstreetmap.org/?mlat=17.98&mlon=79.59",
    }])
    status, found, _headers = call(
        base, "/api/discover", token, "POST", {"city": "Warangal", "category": "dentist"})
    assert status == 200 and found["stored"] == 1
    status, listing, _headers = call(base, "/api/leads", token)
    assert status == 200 and len(listing["leads"]) == 1
    lead_id = listing["leads"][0]["id"]
    status, lead, _headers = call(base, "/api/leads/" + lead_id, token)
    assert status == 200 and lead["lead"]["name"] == "Fictional Dental Demo"
    status, updated, _headers = call(
        base, "/api/leads/" + lead_id, token, "PATCH", {"status": "contacted"})
    assert status == 200 and updated["lead"]["status"] == "contacted"
    status, _invalid, _headers = call(
        base, "/api/leads/" + lead_id, token, "PATCH", {"status": "administrator"})
    assert status == 400
    status, _missing, _headers = call(base, "/api/leads/not-a-real-id", token)
    assert status == 404
    status, draft, _headers = call(
        base, "/api/pitch", token, "POST",
        {"lead_id": lead_id, "sender": "Ali", "brand": "Studio"})
    assert status == 200 and draft["draft"]["wa_link"].startswith("https://wa.me/")
    status, _invalid_language, _headers = call(
        base, "/api/pitch", token, "POST",
        {"lead_id": lead_id, "sender": "Ali", "brand": "Studio", "language": "fr"})
    assert status == 400
    status, exported, _headers = call(base, "/api/export", token)
    assert status == 200 and len(exported["leads"]) == 1
    status, _suppression, _headers = call(
        base, "/api/suppress", token, "POST",
        {"action": "add", "value": "+91 00000 00001"})
    assert status == 200
    status, _invalid_suppression, _headers = call(
        base, "/api/suppress", token, "POST", {"action": "delete", "value": "x"})
    assert status == 400
    status, blocked, _headers = call(
        base, "/api/pitch", token, "POST",
        {"lead_id": lead_id, "sender": "Ali", "brand": "Studio"})
    assert status == 200 and blocked["blocked"] is True and blocked["draft"] is None
    status, hidden, _headers = call(base, "/api/leads", token)
    assert status == 200 and hidden["leads"] == []


def test_api_audit_uses_stubbed_auditor_without_network(running_server, monkeypatch):
    base, token, _server = running_server
    monkeypatch.setattr(server_module, "discover_osm", lambda *args, **kwargs: [{
        "name": "Demo Clinic", "phone": "+91 00000 00002", "website": "https://example.invalid",
        "city": "Warangal", "category": "dentist", "maps_url": "",
    }])
    status, found, _headers = call(
        base, "/api/discover", token, "POST", {"city": "Warangal", "category": "dentist"})
    lead_id = found["ids"][0]
    monkeypatch.setattr(server_module, "audit_lead",
                        lambda lead, auditor, cache, weights: {"status": "offline-test"})
    status, result, _headers = call(base, "/api/audit", token, "POST", {"lead_id": lead_id})
    assert status == 200 and result["audit"]["status"] == "offline-test"


def test_request_body_size_limit_returns_413(tmp_path):
    server, token = create_server(port=0, db_path=str(tmp_path / "private.sqlite3"),
                                  max_body_bytes=32)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = "http://127.0.0.1:{}".format(server.server_port)
    try:
        status, body, _headers = call(base, "/api/discover", token, "POST",
                                      {"city": "Warangal", "category": "dentist", "extra": "x" * 100})
        assert status == 413
        assert "size limit" in body["error"]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_server_rejects_non_loopback_bind_and_invalid_status(tmp_path, running_server):
    with pytest.raises(ValueError, match="loopback"):
        create_server(host="0.0.0.0", port=0, db_path=str(tmp_path / "db.sqlite"))
    base, token, _server = running_server
    status, body, _headers = call(
        base, "/api/leads/missing", token, "PATCH", {"status": "admin"})
    assert status == 404


def test_preflight_and_csv_export(running_server, tmp_path):
    base, token, server = running_server
    from leadkit.auto_engine import LeadStore
    with LeadStore(server.db_path) as store:
        store.upsert({"name": "Export Demo", "phone": "+91 00000 00001",
                      "city": "Warangal", "category": "dentist", "score": 90,
                      "kind": "supply", "source": "osm", "status": "new"})
    origin = "http://127.0.0.1:{}".format(server.server_port)
    status, _body, headers = call(base, "/api/health", method="OPTIONS",
                                  headers={"Origin": origin})
    assert status == 204
    assert "PATCH" in headers.get("Access-Control-Allow-Methods", "")
    status, body, headers = call(base, "/api/export?format=csv", token)
    assert status == 200
    assert b"Export Demo" in body
    assert headers.get_content_type() == "text/csv"


def test_discover_and_suppress_validation_errors(running_server):
    base, token, _server = running_server
    status, body, _headers = call(base, "/api/discover", token, "POST", {})
    assert status == 400 and "City and category" in body["error"]
    status, body, _headers = call(base, "/api/suppress", token, "POST", {})
    assert status == 400 and "action" in body["error"]


def test_dashboard_today_settings_suppression_and_import_api(running_server):
    base, token, _server = running_server
    status, saved, _headers = call(base, "/api/settings", token, "POST", {"daily_cap": 2})
    assert status == 200 and saved["daily_cap"] == 2
    status, today, _headers = call(base, "/api/today", token)
    assert status == 200
    assert today["daily"]["daily_cap"] == 2
    status, imported, _headers = call(
        base, "/api/import", token, "POST",
        {"leads": [{"name": "Imported Demo", "city": "Warangal",
                    "category": "dentist", "phone": "+91 00000 00001"}]})
    assert status == 200 and imported["imported"] == 1
    status, listing, _headers = call(base, "/api/leads", token)
    assert status == 200 and listing["leads"][0]["name"] == "Imported Demo"
    status, suppression, _headers = call(base, "/api/suppress", token)
    assert status == 200 and isinstance(suppression["values"], list)


def test_dashboard_pitch_reserves_daily_slot_then_confirm_or_cancel(running_server, monkeypatch):
    base, token, _server = running_server
    monkeypatch.setattr(server_module, "discover_osm", lambda *args, **kwargs: [{
        "name": "Reserved Clinic", "phone": "+91 00000 00001", "website": "",
        "city": "Warangal", "category": "dentist", "maps_url": "",
    }])
    status, found, _headers = call(
        base, "/api/discover", token, "POST", {"city": "Warangal", "category": "dentist"})
    lead_id = found["ids"][0]
    status, draft, _headers = call(
        base, "/api/pitch", token, "POST",
        {"lead_id": lead_id, "sender": "Ali", "brand": "Studio"})
    assert status == 200 and draft["reserved"] is True
    status, today, _headers = call(base, "/api/today", token)
    assert status == 200 and today["daily"]["pending"] == 1
    status, confirmed, _headers = call(
        base, "/api/outreach/confirm", token, "POST", {"lead_id": lead_id})
    assert status == 200 and confirmed["daily"]["sent_today"] == 1
    assert confirmed["daily"]["pending"] == 0


def test_dashboard_pitch_reservation_can_be_cancelled(running_server, monkeypatch):
    base, token, _server = running_server
    monkeypatch.setattr(server_module, "discover_osm", lambda *args, **kwargs: [{
        "name": "Cancel Clinic", "phone": "+91 00000 00002", "website": "",
        "city": "Warangal", "category": "dentist", "maps_url": "",
    }])
    _status, found, _headers = call(
        base, "/api/discover", token, "POST", {"city": "Warangal", "category": "dentist"})
    lead_id = found["ids"][0]
    _status, draft, _headers = call(
        base, "/api/pitch", token, "POST",
        {"lead_id": lead_id, "sender": "Ali", "brand": "Studio"})
    assert draft["reserved"] is True
    status, cancelled, _headers = call(
        base, "/api/outreach/cancel", token, "POST", {"lead_id": lead_id})
    assert status == 200 and cancelled["cancelled"] is True
    assert cancelled["daily"]["pending"] == 0
