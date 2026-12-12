import email.message
import json
import socket
import urllib.error
import urllib.request

import pytest

from leadkit import auditor
from leadkit.auditor import (
    MAX_REDIRECTS,
    AuditError,
    AuditCache,
    PageParser,
    SafeAuditor,
    SafeRedirectHandler,
    _contact_urls,
    _mailto_emails,
    _social_links,
    analyze_page,
    audit_lead,
    classify_website,
    discover_contact_emails,
    is_spa,
    pagespeed_insights,
    validate_url,
)


def _public_dns(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *args: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
    ])


def test_validate_url_accepts_public_host_and_rejects_credentials(monkeypatch):
    _public_dns(monkeypatch)
    assert validate_url("example.test").scheme == "https"
    with pytest.raises(AuditError, match="credentials"):
        validate_url("https://user:pass@example.test")


def test_validate_url_reports_dns_failure(monkeypatch):
    def fail(*args):
        raise socket.gaierror("no DNS")
    monkeypatch.setattr(socket, "getaddrinfo", fail)
    with pytest.raises(AuditError, match="DNS lookup failed"):
        validate_url("https://unresolved.example")


def test_redirect_handler_blocks_private_and_caps_hops(monkeypatch):
    handler = SafeRedirectHandler(False, lambda host: None)
    req = urllib.request.Request("https://example.test/")
    with pytest.raises(AuditError, match="non-public"):
        handler.redirect_request(req, None, 302, "Found", {}, "http://127.0.0.1/")
    _public_dns(monkeypatch)
    handler.redirect_count = MAX_REDIRECTS
    with pytest.raises(AuditError, match="limit"):
        handler.redirect_request(req, None, 302, "Found", {}, "https://example.test/next")


def test_page_parser_collects_metadata_and_detects_spa():
    page = PageParser()
    page.feed('<title>Long enough title here</title><meta name="description" content="desc">'
              '<meta name="viewport" content="width=device-width">'
              '<h1>Heading</h1><img src="x"><a href="https://facebook.com/a">Social</a>'
              '<link rel="icon" href="/favicon.ico">'
              '<link rel="alternate" hreflang="en" href="/">'
              '<script type="application/ld+json">{}</script>')
    assert page.title == "Long enough title here"
    assert page.h1_count == 1
    assert page.image_missing_alt == 1
    assert page.jsonld is True
    assert page.meta["description"] == "desc"
    assert is_spa(page) is False


def test_classify_website_categories():
    assert classify_website("")[0] == "no_website"
    assert classify_website("instagram.com/example")[0] == "social_only"
    assert classify_website("https://example.wixsite.com")[0] == "free_builder"
    assert classify_website("https://example.org")[0] == "live"


def test_analyze_page_detects_weighted_issues():
    html = ('<title>x</title><img src="one"><img src="two" alt="">'
            '<a href="tel:12">Call</a><a href="https://wa.me/12">WA</a>'
            '<footer>Copyright 2020</footer>')
    issues, details = analyze_page({"html": html, "scheme": "http", "secs": 8, "bytes": 999999},
                                   {"slow": 99, "no_https": 88})
    assert issues[0] == "slow"
    assert "no_https" in issues
    assert "no_viewport" in issues
    assert "no_meta_desc" in issues
    assert "no_h1" in issues
    assert "no_cta" not in issues
    assert "stale_year" in issues
    assert "no_schema" in issues
    assert "no_og" in issues
    assert "img_alt" in issues
    assert "heavy" in issues
    assert "no_favicon" in issues
    assert "no_hreflang" in issues
    assert "broken_tel" in issues
    assert "broken_wa" in issues
    assert details["js_rendered"] is False


def test_social_contact_and_mailto_helpers():
    page = PageParser()
    page.feed('<a href="https://instagram.com/acme">Social</a>'
              '<a href="/contact">Contact</a><a href="/about">About</a>'
              '<a href="/support">Support</a><a href="mailto:hello@example.test">Email</a>'
              '<a href="mailto:bad@elsewhere.test">External</a>')
    assert len(_social_links(page, "https://example.test/")) == 1
    assert len(_contact_urls(page, "https://example.test/")) == 2
    assert _mailto_emails(page, "https://example.test/") == ["hello@example.test"]


def test_contact_discovery_uses_at_most_two_same_domain_pages():
    class FakeAuditor:
        def __init__(self):
            self.visited = []
        def fetch(self, url):
            self.visited.append(url)
            return {"html": '<a href="mailto:contact@example.test">Contact</a>'}

    home = PageParser()
    home.feed('<a href="/contact">Contact</a><a href="/about">About</a>'
              '<a href="/support">Support</a>')
    fake = FakeAuditor()
    emails = discover_contact_emails(fake, "https://example.test/", home)
    assert emails == ["contact@example.test"]
    assert len(fake.visited) == 2


def test_audit_lead_live_path_and_cache(monkeypatch, tmp_path):
    _public_dns(monkeypatch)
    html = ('<title>Example Dental Clinic Site</title><meta name="viewport" content="width=device-width">'
            '<meta name="description" content="Dental"><h1>Dental</h1>'
            '<a href="mailto:hello@example.test">Email</a><a href="tel:+919876543210">Call</a>')
    class FakeAuditor:
        calls = 0
        def fetch(self, url):
            self.calls += 1
            return {"html": html, "secs": 1, "bytes": len(html), "status_code": 200,
                    "final_url": url, "scheme": "https"}
    fake = FakeAuditor()
    cache = AuditCache(str(tmp_path / "cache.sqlite3"))
    lead = {"name": "Example", "website": "https://example.test"}
    first = audit_lead(lead, fake, cache)
    assert first["status"] == "live"
    assert first["email"] == "hello@example.test"
    second = audit_lead(lead, fake, cache)
    assert second["email"] == "hello@example.test"
    assert fake.calls == 1


def test_audit_lead_unreachable_result():
    class FailedAuditor:
        def fetch(self, url):
            raise AuditError("blocked")
    result = audit_lead({"name": "Bad", "website": "https://bad.example"}, FailedAuditor())
    assert result["status"] == "unreachable"
    assert result["issues"] == ["unreachable"]


def test_pagespeed_requires_key_without_network():
    with pytest.raises(ValueError, match="API key"):
        pagespeed_insights("https://example.test", "")


def test_robots_unavailable_fails_closed(monkeypatch):
    auditor_instance = SafeAuditor(host_interval=0)
    def fail(url):
        raise AuditError("robots unavailable")
    monkeypatch.setattr(auditor_instance, "_open", fail)
    assert auditor_instance._robots_allowed("https://example.test/") is False
