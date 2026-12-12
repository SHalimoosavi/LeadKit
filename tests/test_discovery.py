import json
from pathlib import Path

import pytest

from leadkit import discovery
from leadkit.discovery import DiscoveryError, OSMDiscovery


def test_build_query_includes_nodes_ways_and_missing_website_filter():
    query = OSMDiscovery.build_query(17.98, 79.59, 15, "dentist")
    assert query.startswith("[out:json][timeout:25]")
    assert "node(" in query and "way(" in query
    assert "around:" not in query
    assert "out center tags;" in query
    assert '[!"website"]' in query
    assert '[!"contact:website"]' in query


def test_build_query_rejects_unknown_category_and_bad_radius():
    with pytest.raises(ValueError):
        OSMDiscovery.build_query(0, 0, 0, "dentist")
    with pytest.raises(ValueError):
        OSMDiscovery.build_query(0, 0, 10, "spaceship")


def test_osm_discovery_dedupes_by_name_phone_and_location(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    fixture = Path("tests/fixtures/overpass_sample.json").read_bytes()

    def requester(url, data, timeout):
        if "nominatim" in url:
            return b'[{"lat":"17.98","lon":"79.59","display_name":"Warangal"}]'
        assert timeout == 60
        assert data is not None
        return fixture

    client = OSMDiscovery(mirrors=("https://overpass.fixture.test/api",),
                          requester=requester, sleeper=lambda delay: None)
    leads = client.discover("Warangal", "dentist", 15)
    assert len(leads) == 2
    assert leads[0]["name"] == leads[1]["name"] == "Fictional Dental Demo One"
    assert leads[0]["phone"] == leads[1]["phone"] == "+91 00000 00001"
    assert {lead["address"] for lead in leads} == {"Main Road, Warangal", "Market Road, Warangal"}
    assert {lead["latitude"] for lead in leads} == {"17.9812", "17.9842"}
    assert all("openstreetmap.org" in lead["maps_url"] for lead in leads)


def test_geocode_empty_result_is_clear_error(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    client = OSMDiscovery(requester=lambda *args: b"[]")
    with pytest.raises(DiscoveryError, match="no location"):
        client.geocode("Nowhere")


def test_user_agent_must_be_descriptive():
    with pytest.raises(ValueError, match="User-Agent"):
        OSMDiscovery(user_agent="generic browser")


def test_dedupe_requires_same_normalized_name_and_phone_or_distance_under_25m(monkeypatch, tmp_path):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    elements = [
        {"type": "node", "lat": 17.9800, "lon": 79.5900,
         "tags": {"name": "North Dental", "amenity": "dentist", "phone": "111"}},
        {"type": "node", "lat": 17.9900, "lon": 79.6000,
         "tags": {"name": " north dental ", "amenity": "dentist", "phone": "111"}},
        {"type": "node", "lat": 17.98005, "lon": 79.59005,
         "tags": {"name": "NORTH DENTAL", "amenity": "dentist", "phone": "222"}},
        {"type": "node", "lat": 17.9850, "lon": 79.5950,
         "tags": {"name": "North Dental", "amenity": "dentist", "phone": "333"}},
        {"type": "node", "lat": 17.9800, "lon": 79.5900,
         "tags": {"name": "South Dental", "amenity": "dentist", "phone": "111"}},
    ]
    def requester(url, data, timeout):
        if "nominatim" in url:
            return b'[{"lat":"17.98","lon":"79.59","boundingbox":["17.8","18.1","79.4","79.8"]}]'
        return json.dumps({"elements": elements}).encode("utf-8")
    client = OSMDiscovery(mirrors=("https://overpass-dedupe.example/api",),
                          requester=requester, cache_dir=str(tmp_path), cooldown_seconds=0)
    rows = client.discover("Warangal", "dentist")
    assert len(rows) == 3
    assert [row["name"].strip().casefold() for row in rows] == [
        "north dental", "north dental", "south dental"]
