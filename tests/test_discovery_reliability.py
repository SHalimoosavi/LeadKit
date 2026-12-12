import email.message
import json
import urllib.error
import urllib.request

import pytest

from leadkit import discovery
from leadkit.discovery import DiscoveryError, OSMDiscovery


def _http_error(url, status, body=b"temporary failure", retry_after=None):
    headers = email.message.Message()
    if retry_after is not None:
        headers["Retry-After"] = str(retry_after)
    return urllib.error.HTTPError(url, status, "provider error", headers, __import__("io").BytesIO(body))


def test_overpass_html_error_reports_mirror_status_and_clean_excerpt(tmp_path):
    mirror = "https://mirror-html.example/api"
    client = OSMDiscovery(mirrors=(mirror,), requester=lambda *a: b"<html><body>Proxy <b>overloaded</b></body></html>",
                          sleeper=lambda _: None, cache_dir=str(tmp_path), jitter=lambda *_: 0, cooldown_seconds=0)
    with pytest.raises(DiscoveryError) as error:
        client._overpass("[out:json];out;")
    message = str(error.value)
    assert mirror in message
    assert "HTTP 200" in message
    assert "Proxy overloaded" in message
    assert "<html>" not in message


@pytest.mark.parametrize("body", [b"", b'{"elements":['])
def test_overpass_empty_and_truncated_json_are_reported(tmp_path, body, monkeypatch):
    mirror = "https://mirror-invalid.example/api"
    monkeypatch.setitem(discovery._mirror_cooldowns, mirror, 0.0)
    client = OSMDiscovery(mirrors=(mirror,), requester=lambda *a: body,
                          sleeper=lambda _: None, cache_dir=str(tmp_path), jitter=lambda *_: 0)
    with pytest.raises(DiscoveryError) as error:
        client._overpass("[out:json];out;")
    assert mirror in str(error.value)
    assert "HTTP 200" in str(error.value)


def test_overpass_429_honors_retry_after(tmp_path):
    mirror = "https://mirror-429.example/api"
    delays = []
    calls = []
    def requester(url, data, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise _http_error(url, 429, b"rate limited", 7)
        return b'{"elements":[]}'
    client = OSMDiscovery(mirrors=(mirror,), requester=requester, sleeper=delays.append,
                          cache_dir=str(tmp_path), jitter=lambda *_: 0)
    assert client._overpass("[out:json];out;") == {"elements": []}
    assert delays == [7.0]
    assert len(calls) == 2


def test_overpass_504_retries_then_uses_next_mirror(tmp_path):
    first, second = "https://mirror-504.example/api", "https://mirror-ok.example/api"
    calls, delays = [], []
    def requester(url, data, timeout):
        calls.append(url)
        if url == first:
            raise _http_error(url, 504, b"gateway timeout")
        return b'{"elements":[]}'
    client = OSMDiscovery(mirrors=(first, second), requester=requester, sleeper=delays.append,
                          cache_dir=str(tmp_path), jitter=lambda *_: 0, cooldown_seconds=0)
    assert client._overpass("[out:json];out;") == {"elements": []}
    assert calls == [first] * 3 + [second]
    assert delays == [1.0, 2.0]


def test_valid_empty_elements_is_success(tmp_path):
    client = OSMDiscovery(mirrors=("https://empty.example/api",),
                          requester=lambda *a: b'{"elements":[]}',
                          cache_dir=str(tmp_path))
    assert client._overpass("[out:json];out;") == {"elements": []}


def test_stale_cache_is_used_when_all_mirrors_fail(tmp_path, monkeypatch, capsys):
    query = "[out:json];out;"
    client = OSMDiscovery(mirrors=("https://offline.example/api",),
                          requester=lambda *a: (_ for _ in ()).throw(OSError("offline")),
                          sleeper=lambda _: None, cache_dir=str(tmp_path), jitter=lambda *_: 0,
                          cooldown_seconds=0)
    client._write_cache(query, {"elements": [{"id": 7}]})
    path = client._cache_path(query)
    cached = json.loads(path.read_text())
    cached["saved_at"] = 1
    path.write_text(json.dumps(cached))
    assert client._overpass(query) == {"elements": [{"id": 7}]}
    assert "stale cached" in capsys.readouterr().err


def test_overpass_request_is_form_post_with_user_agent_and_accept(monkeypatch):
    seen = {}
    class Response:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, limit):
            return b'{"elements":[]}'
    def open_url(request, timeout):
        seen["method"] = request.get_method()
        seen["body"] = request.data.decode()
        seen["content_type"] = request.get_header("Content-type")
        seen["accept"] = request.get_header("Accept")
        seen["user_agent"] = request.get_header("User-agent")
        return Response()
    monkeypatch.setattr(urllib.request, "urlopen", open_url)
    result = discovery._request("https://overpass.example/api", b"data=query", 10)
    assert result == b'{"elements":[]}'
    assert seen["method"] == "POST"
    assert seen["body"] == "data=query"
    assert seen["content_type"] == "application/x-www-form-urlencoded"
    assert seen["accept"] == "application/json"
    assert seen["user_agent"].startswith("LeadKit/") and "github.com/SHalimoosavi/LeadKit" in seen["user_agent"]


def test_build_query_uses_bounded_bbox_timeout_25_and_center_tags():
    query = OSMDiscovery.build_query(17.98, 79.59, 8, "dentist",
                                     (17.9, 79.5, 18.0, 79.7), ("amenity", "dentist"))
    assert "[out:json][timeout:25]" in query
    assert 'node(17.9,79.5,18.0,79.7)' in query
    assert "out center tags;" in query
    assert "around:" not in query


def test_discover_splits_category_queries_and_caps_results(monkeypatch, tmp_path):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    payload = {"elements": [
        {"type": "node", "lat": 17.98, "lon": 79.59,
         "tags": {"name": "Demo Dentist", "amenity": "dentist", "phone": "111"}},
        {"type": "node", "lat": 17.981, "lon": 79.591,
         "tags": {"name": "Demo Dentist Two", "amenity": "dentist", "phone": "222"}},
    ]}
    queries = []
    def requester(url, data, timeout):
        if "nominatim" in url:
            return b'[{"lat":"17.98","lon":"79.59","boundingbox":["17.8","18.1","79.4","79.8"]}]'
        queries.append(data.decode())
        return json.dumps(payload).encode()
    client = OSMDiscovery(mirrors=("https://overpass.example/api",), requester=requester,
                          sleeper=lambda _: None, cache_dir=str(tmp_path), cooldown_seconds=0)
    rows = client.discover("Warangal", "dentist", limit=1)
    assert len(queries) == 1
    assert len(rows) == 1


def test_nominatim_invalid_body_includes_endpoint_and_excerpt(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    client = OSMDiscovery(requester=lambda *a: b"<html>Bad gateway</html>", sleeper=lambda _: None)
    with pytest.raises(DiscoveryError, match="Nominatim HTTP 200 returned invalid JSON"):
        client.geocode("Warangal")


def test_doctor_network_checks_report_status_and_latency(monkeypatch):
    monkeypatch.setattr(discovery, "_rate_limit_nominatim", lambda: None)
    monkeypatch.setattr(discovery, "_request", lambda *a: b"{}")
    results = discovery.doctor_network_checks(("https://overpass.example/api",))
    assert len(results) == 2
    assert all(status == 200 and latency >= 0 for _, status, latency, _ in results)
