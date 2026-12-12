import json
import urllib.error
from datetime import datetime, timedelta, timezone

import pytest

from leadkit import auto_engine as engine


def test_score_intent_rewards_budget_deadline_and_caps_provider_offer():
    strong = engine.score_intent(
        "Need a website and MVP developer. Budget is paid, urgent deadline, freelance contract.",
        datetime.now(timezone.utc).isoformat())
    provider = engine.score_intent(
        "Freelance developer available for contract work",
        datetime.now(timezone.utc).isoformat(), kind="provider_offer")
    assert strong > provider
    assert provider <= 25


def test_freshness_factor_decays_old_posts():
    now = datetime.now(timezone.utc)
    assert engine.freshness_factor(now.isoformat(), now) == 1.0
    assert 0.30 <= engine.freshness_factor((now - timedelta(days=365)).isoformat(), now) < 0.31


def test_fingerprint_deduplicates_supply_sources_by_name_city_and_category():
    first = {"name": "Dental One", "city": "Warangal", "category": "dentist", "source": "osm"}
    second = {"name": " dental one ", "city": "warangal", "category": "dentist", "source": "wikidata"}
    assert engine._fingerprint(first) == engine._fingerprint(second)


def test_lead_store_upsert_tracks_first_seen_sources_and_status(tmp_path):
    path = str(tmp_path / "leads.sqlite3")
    row = {"name": "Dental One", "phone": "+91 00000 00001", "city": "Warangal",
           "category": "dentist", "source": "osm", "score": 55}
    with engine.LeadStore(path) as store:
        lead_id = store.upsert(row)
        store.connection.execute("UPDATE leads SET status='contacted' WHERE lead_id=?", (lead_id,))
        store.connection.commit()
        first_seen = store.list_leads()[0]["first_seen"]
        row2 = dict(row, source="wikidata", score=70)
        assert store.upsert(row2) == lead_id
        result = store.list_leads()[0]
        assert result["sources"] == ["osm", "wikidata"]
        assert result["first_seen"] == first_seen
        assert result["status"] == "contacted"
        assert result["score"] == 70
        assert store.stats()["total"] == 1


def test_fetch_url_rejects_non_http_urls():
    with pytest.raises(engine.AutoEngineError, match="http or https"):
        engine.fetch_url("file:///etc/passwd")


def test_fetch_url_uses_user_agent_and_reads_bounded_response(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, size):
            return b"ok"

    seen = {}

    def opener(request, timeout):
        seen["agent"] = request.get_header("User-agent")
        seen["timeout"] = timeout
        return Response()

    monkeypatch.setattr(engine, "_host_delay", lambda *args: None)
    assert engine.fetch_url("https://fixture.test/data", opener=opener) == b"ok"
    assert "LeadKit" in seen["agent"]
    assert seen["timeout"] == 20


def test_fetch_url_rejects_oversized_response(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, size):
            return b"x" * (engine.MAX_RESPONSE_BYTES + 1)

    monkeypatch.setattr(engine, "_host_delay", lambda *args: None)
    with pytest.raises(engine.AutoEngineError, match="4 MB"):
        engine.fetch_url("https://fixture.test/large", opener=lambda *a, **k: Response())


def test_fetch_url_retries_transient_http_error(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def read(self, size):
            return b"ready"

    calls = []
    def opener(request, timeout):
        calls.append(1)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)
        return Response()

    monkeypatch.setattr(engine, "_host_delay", lambda *args: None)
    assert engine.fetch_url("https://fixture.test/retry", opener=opener,
                            sleeper=lambda delay: None) == b"ready"
    assert len(calls) == 2


def test_hackernews_collects_monthly_thread_comments(monkeypatch):
    calls = []
    def fake_json(url, headers=None, requests_per_second=1.0):
        calls.append(url)
        if "tags=story" in url:
            phrase = "Who wants to be hired?" if "Who+wants" in url or "Who%20wants" in url else "Freelancer? Seeking freelancer?"
            return {"hits": [{"objectID": "100", "title": phrase}]}
        return {"hits": [{"objectID": "200", "author": "builder",
                          "comment_text": "Need a website and MVP developer, budget is paid, urgent.",
                          "created_at": "2026-12-10T12:00:00Z"}]}
    monkeypatch.setattr(engine, "_json", fake_json)
    rows = engine.collect_hackernews(["website"], limit=10)
    assert rows
    assert rows[0]["source"] == "hackernews"
    assert "news.ycombinator.com/item?id=200" in rows[0]["url"]
    assert len(calls) >= 2


def test_remoteok_filters_keywords_and_keeps_original_link(monkeypatch):
    monkeypatch.setattr(engine, "_json", lambda *a, **k: [
        {"id": "1", "position": "Freelance React Developer", "company": "Acme",
         "description": "Build an MVP", "url": "https://remoteok.com/remote-jobs/1",
         "date": "2026-12-10"},
        {"id": "2", "position": "Accountant", "company": "Other",
         "description": "Finance", "url": "https://remoteok.com/remote-jobs/2"},
    ])
    rows = engine.collect_remoteok(["MVP"])
    assert len(rows) == 1
    assert rows[0]["name"] == "Acme"
    assert rows[0]["url"].endswith("/1")


def test_weworkremotely_parses_rss_and_filters(monkeypatch):
    xml = b"""<rss><channel><item><title>Freelance Web Developer</title>
    <link>https://weworkremotely.com/jobs/1</link><description>Build a website</description>
    <pubDate>Fri, 11 Dec 2026 10:00:00 GMT</pubDate></item></channel></rss>"""
    monkeypatch.setattr(engine, "fetch_url", lambda *a, **k: xml)
    rows = engine.collect_weworkremotely(["website"])
    assert len(rows) == 1
    assert rows[0]["source"] == "weworkremotely"


def test_weworkremotely_rejects_invalid_xml(monkeypatch):
    monkeypatch.setattr(engine, "fetch_url", lambda *a, **k: b"<rss>")
    with pytest.raises(engine.AutoEngineError, match="invalid RSS"):
        engine.collect_weworkremotely(["website"])


def test_github_issues_excludes_pull_requests_and_uses_token(monkeypatch):
    seen = {}
    def fake_json(url, headers=None, requests_per_second=1.0):
        seen["headers"] = headers
        return {"items": [
            {"title": "Need a website", "body": "MVP contract", "html_url": "https://github.com/a/b/issues/1",
             "created_at": "2026-12-11", "user": {"login": "buyer"}},
            {"title": "PR not issue", "body": "", "html_url": "https://github.com/a/b/pull/2",
             "pull_request": {"url": "x"}, "user": {"login": "dev"}},
        ]}
    monkeypatch.setattr(engine, "_json", fake_json)
    rows = engine.collect_github_issues(["website"], token="secret")
    assert len(rows) == 1
    assert seen["headers"]["Authorization"] == "Bearer secret"


def test_wikidata_maps_entities_without_website(monkeypatch):
    monkeypatch.setattr(engine.OSMDiscovery, "geocode",
                        lambda self, city: (17.98, 79.59, city))
    monkeypatch.setattr(engine, "_json", lambda *a, **k: {
        "results": {"bindings": [{
            "item": {"value": "https://www.wikidata.org/entity/Q123"},
            "itemLabel": {"value": "Sample Restaurant"},
            "coord": {"value": "Point(79.59 17.98)"},
        }]}})
    rows = engine.collect_wikidata("Warangal", "restaurant")
    assert len(rows) == 1
    assert rows[0]["name"] == "Sample Restaurant"
    assert rows[0]["website"] == ""


def test_wikidata_skips_unsupported_category():
    assert engine.collect_wikidata("Warangal", "repair") == []


def test_data_gov_requires_key_and_normalizes_records(monkeypatch):
    with pytest.raises(engine.AutoEngineError, match="license_confirmed"):
        engine.collect_data_gov({}, "Warangal", "dentist")
    with pytest.raises(engine.AutoEngineError, match="resource_id"):
        engine.collect_data_gov({"license_confirmed": True}, "Warangal", "dentist")
    monkeypatch.setattr(engine, "_json", lambda *a, **k: {
        "records": [{"business_name": "Public Clinic", "city": "Warangal",
                     "phone": "+91 00000 00001", "category": "clinic"}]})
    rows = engine.collect_data_gov({"resource_id": "abc", "api_key": "test", "license_confirmed": True},
                                   "Warangal", "clinic")
    assert rows[0]["name"] == "Public Clinic"
    assert rows[0]["source"] == "data_gov_in"


def test_geoapify_requires_key_and_maps_features(monkeypatch):
    with pytest.raises(engine.AutoEngineError, match="GEOAPIFY_API_KEY"):
        engine.collect_geoapify("Warangal", "dentist", 10, "")
    monkeypatch.setattr(engine.OSMDiscovery, "geocode",
                        lambda self, city: (17.98, 79.59, city))
    monkeypatch.setattr(engine, "_json", lambda *a, **k: {"features": [{
        "properties": {"name": "Dental One", "contact": {"phone": "+91 00000 00001"},
                       "formatted": "Main Road", "datasource": {"raw": {"url": "https://example.test"}}},
        "geometry": {"coordinates": [79.59, 17.98]},
    }]})
    rows = engine.collect_geoapify("Warangal", "dentist", 10, "key")
    assert rows[0]["name"] == "Dental One"
    assert rows[0]["latitude"] == 17.98


def test_run_auto_dry_run_has_no_database_side_effect(tmp_path):
    config = {"auto": {"cities": ["Warangal"], "categories": ["dentist"],
                       "enabled_sources": ["osm"], "database_path": str(tmp_path / "db.sqlite3")}}
    result = engine.run_auto(config, dry_run=True)
    assert result["dry_run"] is True
    assert not (tmp_path / "db.sqlite3").exists()


def test_run_auto_stores_and_deduplicates_local_records(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(engine, "discover_osm", lambda city, category, radius: [{
        "name": "Dental One", "phone": "+91 00000 00001", "website": "",
        "city": city, "category": category, "maps_url": "https://www.openstreetmap.org/node/1",
    }])
    config = {"auto": {"cities": ["Warangal"], "categories": ["dentist"],
                       "enabled_sources": ["osm"], "database_path": str(tmp_path / "leads.sqlite3")}}
    first = engine.run_auto(config)
    second = engine.run_auto(config)
    assert first["stored"] == 1
    assert second["new_total"] == 1
    assert second["new_records"] == 0
    with engine.LeadStore(str(tmp_path / "leads.sqlite3")) as store:
        assert store.stats()["total"] == 1


def test_run_auto_applies_suppression_before_storage(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "suppression.txt").write_text("+91 00000 00001\n", encoding="utf-8")
    monkeypatch.setattr(engine, "discover_osm", lambda *a: [{
        "name": "Dental One", "phone": "+91 00000 00001", "city": "Warangal",
        "category": "dentist",
    }])
    config = {"auto": {"cities": ["Warangal"], "categories": ["dentist"],
                       "enabled_sources": ["osm"], "database_path": str(tmp_path / "leads.sqlite3")}}
    result = engine.run_auto(config)
    assert result["suppressed"] == 1
    assert result["stored"] == 0


def test_run_auto_requires_watchlist_and_rejects_disabled_source():
    with pytest.raises(engine.AutoEngineError, match="cities"):
        engine.run_auto({"auto": {"enabled_sources": ["osm"], "categories": ["dentist"]}}, dry_run=True)
    with pytest.raises(engine.AutoEngineError, match="disabled"):
        engine.run_auto({"auto": {"enabled_sources": ["reddit"]}}, dry_run=True)


def test_csv_source_imports_only_local_files(tmp_path):
    csv_path = tmp_path / "leads.csv"
    csv_path.write_text("name,phone,city,category\nClinic,+91 00000 00001,Warangal,dentist\n",
                        encoding="utf-8")
    rows = engine._load_csv_sources([str(csv_path)])
    assert rows[0]["source"] == "csv"
    assert rows[0]["name"] == "Clinic"


def test_export_dashboard_filters_suppression_and_writes_schema(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "suppression.txt").write_text("+91 00000 00001\n", encoding="utf-8")
    db = str(tmp_path / "leads.sqlite3")
    with engine.LeadStore(db) as store:
        store.upsert({"name": "Clinic", "phone": "+91 00000 00001", "city": "Warangal",
                      "category": "dentist", "source": "osm"})
        store.upsert({"name": "Gym", "phone": "+91 00000 00002", "city": "Warangal",
                      "category": "gym", "source": "osm"})
    out = tmp_path / "dashboard.json"
    assert engine.export_dashboard(db, str(out)) == 1
    payload = json.loads(out.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["leads"][0]["name"] == "Gym"


def test_run_auto_csv_source_from_watchlist_config(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    csv_path = tmp_path / "leads.csv"
    csv_path.write_text("name,phone,city,category\nSalon,+91 00000 00001,Warangal,salon\n",
                        encoding="utf-8")
    config = {"auto": {"enabled_sources": ["csv"], "csv_paths": [str(csv_path)],
                       "database_path": str(tmp_path / "leads.sqlite3")}}
    result = engine.run_auto(config)
    assert result["stored"] == 1
