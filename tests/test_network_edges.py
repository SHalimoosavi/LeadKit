import json
import socket
import urllib.error
import urllib.request

import pytest

from leadkit import auditor
from leadkit.auditor import AuditError, SafeAuditor, pagespeed_insights
from leadkit.providers.google_places import discover_google_places


class FakeHeaders(dict):
    def get_content_charset(self):
        return "utf-8"


class FakeResponse:
    status = 200
    headers = FakeHeaders({"Content-Length": "4"})
    def __enter__(self):
        return self
    def __exit__(self, *args):
        return False
    def geturl(self):
        return "https://example.test/final"
    def read(self, size):
        return b"test"


def test_safe_auditor_open_reads_bounded_response(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
    ])
    monkeypatch.setattr(urllib.request, "build_opener", lambda handler: type(
        "Opener", (), {"open": lambda self, request, timeout: FakeResponse()})())
    result = SafeAuditor(host_interval=0)._open("https://example.test/")
    assert result[0] == b"test"
    assert result[2] == 200
    assert result[4] == "https://example.test/final"


def test_safe_auditor_enforces_response_size(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
    ])
    class LargeResponse(FakeResponse):
        headers = FakeHeaders({"Content-Length": "100"})
    monkeypatch.setattr(urllib.request, "build_opener", lambda handler: type(
        "Opener", (), {"open": lambda self, request, timeout: LargeResponse()})())
    with pytest.raises(AuditError, match="byte limit"):
        SafeAuditor(host_interval=0, max_bytes=10)._open("https://example.test/")


def test_safe_auditor_retries_transient_http_error(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
    ])
    monkeypatch.setattr(auditor.time, "sleep", lambda delay: None)
    calls = {"count": 0}
    class Opener:
        def open(self, request, timeout):
            calls["count"] += 1
            if calls["count"] == 1:
                raise urllib.error.HTTPError(request.full_url, 503, "busy", {}, None)
            return FakeResponse()
    monkeypatch.setattr(urllib.request, "build_opener", lambda handler: Opener())
    result = SafeAuditor(host_interval=0, retries=1)._open("https://example.test/")
    assert result[2] == 200
    assert calls["count"] == 2


def test_robots_4xx_allows_but_5xx_disallows(monkeypatch):
    instance = SafeAuditor(host_interval=0)
    def not_found(url):
        raise urllib.error.HTTPError(url, 404, "missing", {}, None)
    monkeypatch.setattr(instance, "_open", not_found)
    assert instance._robots_allowed("https://example.test/") is True
    instance = SafeAuditor(host_interval=0)
    def unavailable(url):
        raise urllib.error.HTTPError(url, 503, "unavailable", {}, None)
    monkeypatch.setattr(instance, "_open", unavailable)
    assert instance._robots_allowed("https://example.test/") is False


def test_pagespeed_uses_user_key_and_parses_score(monkeypatch):
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, size):
            return json.dumps({"lighthouseResult": {"categories": {
                "performance": {"score": 0.91}}}}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Response())
    result = pagespeed_insights("https://example.test", "my-key")
    assert result["performance_score"] == 0.91
    assert result["requested_url"] == "https://example.test"


def test_google_places_requires_key_and_filters_existing_websites(monkeypatch):
    with pytest.raises(ValueError, match="api-key"):
        discover_google_places("Warangal", "dentist", 15, "")
    class Response:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False
        def read(self, size):
            return json.dumps({"places": [
                {"displayName": {"text": "No Website"}, "nationalPhoneNumber": "+91 00000 00001",
                 "location": {"latitude": 17.9, "longitude": 79.5}},
                {"displayName": {"text": "Has Website"}, "websiteUri": "https://example.test"}
            ]}).encode()
    monkeypatch.setattr(urllib.request, "urlopen", lambda request, timeout: Response())
    leads = discover_google_places("Warangal", "dentist", 15, "test-key")
    assert len(leads) == 1
    assert leads[0]["name"] == "No Website"
    assert leads[0]["latitude"] == "17.9"
