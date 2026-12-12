import json
from pathlib import Path

import pytest

from leadkit import discovery
from leadkit.discovery import DiscoveryError, OSMDiscovery


def test_build_query_includes_nodes_ways_and_missing_website_filter():
    query = OSMDiscovery.build_query(17.98, 79.59, 15, "dentist")
    assert 'node(around:15000,17.98,79.59)' in query
    assert 'way(around:15000,17.98,79.59)' in query
    assert '[!"website"]' in query
    assert '[!"contact:website"]' in query


def test_build_query_rejects_unknown_category_and_bad_radius():
    with pytest.raises(ValueError):
        OSMDiscovery.build_query(0, 0, 0, "dentist")
    with pytest.raises(ValueError):
        OSMDiscovery.build_query(0, 0, 10, "spaceship")


def test_osm_discovery_uses_recorded_response_and_filters_website(monkeypatch):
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
    assert len(leads) == 1
    assert leads[0]["name"] == "Sample Dental Care"
    assert leads[0]["phone"] == "+91 9876543210"
    assert leads[0]["address"] == "Main Road, Warangal"
    assert leads[0]["latitude"] == "17.9812"
    assert "openstreetmap.org" in leads[0]["maps_url"]


def test_geocode_empty_result_is_clear_error(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    client = OSMDiscovery(requester=lambda *args: b"[]")
    with pytest.raises(DiscoveryError, match="no location"):
        client.geocode("Nowhere")


def test_user_agent_must_be_descriptive():
    with pytest.raises(ValueError, match="User-Agent"):
        OSMDiscovery(user_agent="generic browser")
