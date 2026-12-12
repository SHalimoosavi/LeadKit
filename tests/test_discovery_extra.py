import email.message
import json
import urllib.error
import urllib.request

import pytest

from leadkit import discovery
from leadkit.discovery import OSMDiscovery, _retry_after


def test_rate_limit_waits_until_one_second(monkeypatch):
    calls = []
    monkeypatch.setattr(discovery, "_last_nominatim", 10.0)
    monkeypatch.setattr(discovery.time, "monotonic", lambda: 10.5)
    monkeypatch.setattr(discovery.time, "sleep", lambda delay: calls.append(delay))
    discovery._rate_limit_nominatim()
    assert calls == [0.5]


def test_request_sets_custom_user_agent(monkeypatch):
    seen = {}
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            seen["limit"] = limit
            return b"{}"
    def open_url(request, timeout):
        seen["ua"] = request.get_header("User-agent")
        seen["timeout"] = timeout
        return Response()
    monkeypatch.setattr(urllib.request, "urlopen", open_url)
    assert discovery._request("https://example.test", None, 9, "LeadKit/test") == b"{}"
    assert seen == {"ua": "LeadKit/test", "timeout": 9, "limit": 8_000_000}


def test_retry_after_header_is_bounded():
    headers = email.message.Message()
    headers["Retry-After"] = "120"
    error = urllib.error.HTTPError("https://example.test", 429, "slow", headers, None)
    assert _retry_after(error) == 60.0
    headers.replace_header("Retry-After", "bad")
    assert _retry_after(error) == 2.0


def test_overpass_falls_back_to_next_mirror():
    calls = []
    def requester(url, data, timeout):
        calls.append(url)
        if "mirror-one" in url:
            raise OSError("mirror unavailable")
        return b'{"elements":[]}'
    client = OSMDiscovery(mirrors=("https://mirror-one.test", "https://mirror-two.test"),
                          requester=requester, sleeper=lambda delay: None)
    assert client._overpass("[out:json];out;") == {"elements": []}
    assert calls == ["https://mirror-one.test"] * 3 + ["https://mirror-two.test"]


def test_discovery_extracts_contact_tags_and_deduplicates(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    payload = {"elements": [
        {"type": "way", "center": {"lat": 17.9, "lon": 79.5},
         "tags": {"name": "Repair One", "craft": "electronics_repair",
                  "contact:phone": "+91 00000 00001", "contact:email": "help@example.invalid"}},
        {"type": "node", "lat": 17.9, "lon": 79.5,
         "tags": {"name": "Repair One", "craft": "electronics_repair",
                  "contact:phone": "+91 00000 00001"}},
    ]}
    calls = []
    def requester(url, data, timeout):
        calls.append(url)
        if "nominatim" in url:
            return b'[{"lat":"17.9","lon":"79.5"}]'
        return json.dumps(payload).encode()
    client = OSMDiscovery(mirrors=("https://overpass.test",), requester=requester)
    leads = client.discover("Warangal", "repair")
    assert len(leads) == 1
    assert leads[0]["phone"] == "+91 00000 00001"
    assert leads[0]["email"] == "help@example.invalid"
    assert leads[0]["category"] == "electronics_repair"


def test_geocode_retries_transient_http_errors(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    calls = []
    headers = email.message.Message()
    def requester(url, data, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 503, "busy", headers, None)
        return b'[{"lat":"17.9","lon":"79.5"}]'
    client = OSMDiscovery(requester=requester, sleeper=lambda delay: None)
    assert client.geocode("Warangal")[:2] == (17.9, 79.5)
    assert len(calls) == 2


def test_bad_user_agent_and_empty_city_are_rejected():
    with pytest.raises(ValueError):
        OSMDiscovery(user_agent="curl")
    with pytest.raises(ValueError):
        OSMDiscovery().geocode(" ")
