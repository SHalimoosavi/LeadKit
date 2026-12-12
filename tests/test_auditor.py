from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from leadkit.auditor import (
    AuditCache,
    AuditError,
    PageParser,
    SafeAuditor,
    analyze_page,
    audit_lead,
    is_spa,
    validate_url,
)


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/robots.txt":
            body = b"User-agent: *\nDisallow: /private\n"
            self.send_response(200)
        elif self.path == "/private":
            body = b"blocked"
            self.send_response(200)
        elif self.path == "/contact":
            body = b'<a href="mailto:hello@example.invalid">Email</a>'
            self.send_response(200)
        else:
            body = (
                b'<html><head><title>Example Dental Clinic Website</title>'
                b'<meta name="viewport" content="width=device-width">'
                b'<meta name="description" content="Dental care">'
                b'<meta property="og:title" content="Example">'
                b'<link rel="icon" href="/favicon.ico">'
                b'<link rel="alternate" hreflang="en" href="/">'
                b'</head><body><h1>Dental care</h1>'
                b'<a href="/contact">Contact</a>'
                b'<a href="mailto:team@example.invalid">Email</a>'
                b'<a href="https://instagram.com/example">Instagram</a>'
                b'<a href="tel:123">Call</a>'
                b'<a href="https://wa.me/123">WhatsApp</a>'
                b'<script type="application/ld+json">{}</script>'
                b'</body></html>'
            )
            self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


@pytest.fixture
def local_site():
    server = HTTPServer(("127.0.0.1", 0), FixtureHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield "http://127.0.0.1:{}".format(server.server_port)
    finally:
        server.shutdown()
        thread.join(timeout=2)
        server.server_close()


def test_rejects_non_http_and_private_addresses():
    with pytest.raises(AuditError, match="Only http and https"):
        validate_url("file:///etc/passwd", allow_local=True)
    with pytest.raises(AuditError, match="non-public"):
        validate_url("http://127.0.0.1:80/")


def test_fetch_respects_robots_and_parses_contact(local_site):
    auditor = SafeAuditor(allow_local=True, host_interval=0)
    with pytest.raises(AuditError, match="robots.txt"):
        auditor.fetch(local_site + "/private")
    response = auditor.fetch(local_site + "/")
    assert response["status_code"] == 200
    parser = PageParser()
    parser.feed(response["html"])
    assert parser.h1_count == 1
    assert not is_spa(parser)
    issues, details = analyze_page(response)
    assert "broken_tel" in issues
    assert "broken_wa" in issues
    assert details["js_rendered"] is False


def test_spa_avoids_false_h1_and_cta_issues():
    result = {"html": '<div id="root"></div><script src="app.js"></script>',
              "secs": 1, "bytes": 200, "scheme": "https"}
    issues, details = analyze_page(result)
    assert details["js_rendered"] is True
    assert "no_h1" not in issues
    assert "no_cta" not in issues


def test_audit_cache_persists_and_ttl_expires(tmp_path):
    cache = AuditCache(str(tmp_path / "cache.sqlite3"), ttl_days=1)
    cache.put("https://example.test", {"score": 25})
    assert cache.get("https://example.test") == {"score": 25}
    expired = AuditCache(str(tmp_path / "cache.sqlite3"), ttl_days=0)
    assert expired.get("https://example.test") is None


def test_audit_lead_scores_missing_website_without_network():
    auditor = SafeAuditor()
    result = audit_lead({"name": "No Site", "website": ""}, auditor)
    assert result["status"] == "no_website"
    assert result["score"] == 100


def test_email_discovery_is_same_domain_and_mailto_only():
    from leadkit.auditor import _mailto_emails
    page = PageParser()
    page.feed('<a href="mailto:one@example.invalid">One</a>'
              '<a href="mailto:other@outside.invalid">Other</a>'
              '<a href="https://example.test/contact">Contact</a>')
    assert _mailto_emails(page, "https://example.test/") == ["one@example.invalid"]
