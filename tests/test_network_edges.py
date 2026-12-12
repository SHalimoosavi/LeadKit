import json
import socket
import ssl
import urllib.error
import urllib.request

import pytest

from leadkit import auditor
from leadkit.auditor import (
    MAX_REDIRECTS,
    AuditError,
    SafeAuditor,
    TLSVerificationError,
    _PinnedHTTPSConnection,
    _parse_url,
    pagespeed_insights,
)
from leadkit.providers.google_places import discover_google_places


class FakeHeaders(dict):
    def get_content_charset(self):
        return "utf-8"


def _public_resolver(host, port):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]


def _ok_response(parsed, connect_ip, insecure=False):
    return 200, FakeHeaders({"Content-Length": "4"}), b"test", None


def test_safe_auditor_open_uses_bounded_pinned_response():
    auditor_instance = SafeAuditor(host_interval=0, resolver=_public_resolver)
    calls = []
    auditor_instance._request_once = lambda parsed, ip, insecure=False: (
        calls.append((parsed.hostname, ip, insecure)) or _ok_response(parsed, ip, insecure))
    result = auditor_instance._open("https://example.test/")
    assert result[0] == b"test"
    assert result[2] == 200
    assert result[4] == "https://example.test/"
    assert calls == [("example.test", "93.184.216.34", False)]


def test_safe_auditor_enforces_response_size():
    instance = SafeAuditor(host_interval=0, max_bytes=10, resolver=_public_resolver)
    instance._request_once = lambda *args, **kwargs: (
        200, FakeHeaders({"Content-Length": "11"}), b"x" * 11, None)
    with pytest.raises(AuditError, match="byte limit"):
        instance._open("https://example.test/")


def test_safe_auditor_retries_transient_http_status(monkeypatch):
    monkeypatch.setattr(auditor.time, "sleep", lambda delay: None)
    instance = SafeAuditor(host_interval=0, retries=1, resolver=_public_resolver)
    calls = {"count": 0}

    def request(parsed, ip, insecure=False):
        calls["count"] += 1
        if calls["count"] == 1:
            return 503, FakeHeaders({"Retry-After": "1"}), b"", None
        return _ok_response(parsed, ip, insecure)

    instance._request_once = request
    result = instance._open("https://example.test/")
    assert result[2] == 200
    assert calls["count"] == 2


def test_dns_rebinding_second_answer_is_never_used(monkeypatch):
    calls = []

    def resolver(host, port):
        calls.append(host)
        address = "93.184.216.34" if len(calls) == 1 else "127.0.0.1"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    instance = SafeAuditor(host_interval=0, resolver=resolver)
    instance._robots_allowed = lambda url: True
    used = {}

    def request(parsed, connect_ip, insecure=False):
        used["ip"] = connect_ip
        return _ok_response(parsed, connect_ip, insecure)

    instance._request_once = request
    result = instance.fetch("https://example.test/")
    assert result["ok"] is True
    assert calls == ["example.test"]
    assert used["ip"] == "93.184.216.34"


def test_every_dns_answer_is_validated():
    def resolver(host, port):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port)),
        ]

    instance = SafeAuditor(host_interval=0, resolver=resolver)
    with pytest.raises(AuditError, match="non-public"):
        instance._open("https://example.test/")


def test_redirect_revalidates_new_host(monkeypatch):
    calls = []

    def resolver(host, port):
        calls.append(host)
        address = "93.184.216.34" if host == "example.test" else "169.254.169.254"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, port))]

    instance = SafeAuditor(host_interval=0, resolver=resolver)
    instance._robots_allowed = lambda url: True
    instance._request_once = lambda parsed, ip, insecure=False: (
        302, FakeHeaders(), b"", "https://metadata.test/latest")
    with pytest.raises(AuditError, match="non-public"):
        instance.fetch("https://example.test/")
    assert calls == ["example.test", "metadata.test"]


def test_redirect_final_url_is_returned():
    instance = SafeAuditor(host_interval=0, resolver=_public_resolver)
    instance._robots_allowed = lambda url: True
    calls = {"count": 0}

    def request(parsed, ip, insecure=False):
        calls["count"] += 1
        if calls["count"] == 1:
            return 302, FakeHeaders(), b"", "/final"
        return _ok_response(parsed, ip, insecure)

    instance._request_once = request
    result = instance.fetch("https://example.test/start")
    assert result["final_url"] == "https://example.test/final"
    assert calls["count"] == 2


def test_redirect_hop_limit_is_enforced():
    instance = SafeAuditor(host_interval=0, resolver=_public_resolver)
    instance._request_once = lambda parsed, ip, insecure=False: (
        302, FakeHeaders(), b"", "/next")
    with pytest.raises(AuditError, match="Redirect limit"):
        instance._open("https://example.test/")


def test_tls_failure_is_recorded_as_bad_ssl_without_content_analysis():
    instance = SafeAuditor(host_interval=0, resolver=_public_resolver)
    instance._robots_allowed = lambda url: True
    calls = []

    def request(parsed, ip, insecure=False):
        calls.append(insecure)
        raise ssl.SSLCertVerificationError("certificate verify failed")

    instance._request_once = request
    from leadkit.auditor import audit_lead
    result = audit_lead({"name": "Example", "website": "https://example.test"}, instance)
    assert result["issues"] == ["bad_ssl"]
    assert result["details"]["tls"] == "certificate_verification_failed"
    assert calls == [False]


def test_explicit_insecure_probe_is_labelled_and_read_only():
    instance = SafeAuditor(host_interval=0, resolver=_public_resolver, insecure_probe=True)
    instance._robots_allowed = lambda url: True
    calls = []

    def request(parsed, ip, insecure=False):
        calls.append(insecure)
        if not insecure:
            raise ssl.SSLCertVerificationError("certificate verify failed")
        return _ok_response(parsed, ip, insecure)

    instance._request_once = request
    result = instance.fetch("https://example.test/")
    assert calls == [False, True]
    assert result["insecure_probe"] is True


def test_pinned_https_uses_ip_for_connect_and_hostname_for_sni(monkeypatch):
    seen = {}
    class FakeSocket:
        def close(self):
            pass
    class FakeContext:
        verify_mode = ssl.CERT_REQUIRED
        check_hostname = True
        def wrap_socket(self, sock, server_hostname):
            seen["sni"] = server_hostname
            return sock
    def connect(address, timeout, source_address=None):
        seen["address"] = address
        return FakeSocket()
    monkeypatch.setattr(socket, "create_connection", connect)
    connection = _PinnedHTTPSConnection(
        "example.test", 443, "93.184.216.34", 5, FakeContext())
    connection.connect()
    connection.close()
    assert seen["address"] == ("93.184.216.34", 443)
    assert seen["sni"] == "example.test"


def test_request_uses_hostname_host_header_and_no_credentials(monkeypatch):
    seen = {}
    class FakeConnection:
        def __init__(self, host, port, connect_ip, timeout, context):
            seen["ip"] = connect_ip
        def request(self, method, target, headers):
            seen.update({"method": method, "target": target, "headers": headers})
        def getresponse(self):
            class Response:
                status = 200
                headers = FakeHeaders()
                def getheader(self, name):
                    return None
                def read(self, size):
                    return b"ok"
            return Response()
        def close(self):
            pass
    monkeypatch.setattr(auditor, "_PinnedHTTPSConnection", FakeConnection)
    instance = SafeAuditor(host_interval=0, resolver=_public_resolver)
    instance._request_once(_parse_url("https://example.test/path?q=1"), "93.184.216.34")
    assert seen["headers"]["Host"] == "example.test"
    assert seen["target"] == "/path?q=1"
    assert "Cookie" not in seen["headers"]
    assert "Authorization" not in seen["headers"]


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
