"""Conservative, robots-aware website auditing with local SQLite caching."""
from __future__ import annotations

import ipaddress
import http.client
import ssl
from contextlib import closing
import json
import re
import socket
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.robotparser
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from threading import Lock
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .discovery import USER_AGENT

MAX_BYTES = 1_000_000
MAX_REDIRECTS = 5
DEFAULT_WEIGHTS = {
    "no_https": 15, "bad_ssl": 20, "no_viewport": 20, "slow": 10,
    "weak_title": 5, "no_meta_desc": 8, "no_h1": 4, "no_cta": 10,
    "stale_year": 15, "no_schema": 5, "no_og": 3, "img_alt": 4,
    "heavy": 5, "no_favicon": 2, "no_hreflang": 1, "broken_tel": 5,
    "broken_wa": 5, "unreachable": 85,
}
SOCIAL_HOSTS = ("facebook.com", "instagram.com", "linkedin.com", "youtube.com",
                "x.com", "twitter.com", "tiktok.com", "pinterest.com")
BUILDERS = ("wixsite.com", "weebly.com", "business.site", "wordpress.com",
            "godaddysites.com", "site123.me", "carrd.co", "webflow.io", "square.site")
_host_lock = Lock()
_host_last: Dict[str, float] = {}


class AuditError(RuntimeError):
    """Raised when a URL is unsafe or cannot be audited."""


class TLSVerificationError(AuditError):
    """Raised when a server certificate cannot be verified."""


def _parse_url(url: str) -> urllib.parse.ParseResult:
    parsed = urllib.parse.urlparse(url if "://" in url else "https://" + url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise AuditError("Only http and https URLs are allowed")
    if not parsed.hostname or parsed.username or parsed.password:
        raise AuditError("URL must contain a hostname and no embedded credentials")
    try:
        _ = parsed.port
    except ValueError as exc:
        raise AuditError("URL contains an invalid port") from exc
    return parsed


def _is_public_address(ip: Any) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    if isinstance(ip, ipaddress.IPv4Address) and ip in ipaddress.ip_network("100.64.0.0/10"):
        return False
    return bool(
        ip.is_global
        and not ip.is_loopback
        and not ip.is_private
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def _resolve_addresses(host: str, port: int, resolver: Any,
                       allow_local: bool = False) -> List[str]:
    try:
        records = resolver(host, port)
    except OSError as exc:
        raise AuditError("DNS lookup failed for {}: {}".format(host, exc)) from exc
    if not records:
        raise AuditError("Hostname resolved to no addresses")
    addresses: List[str] = []
    for record in records:
        try:
            ip = ipaddress.ip_address(str(record[4][0]).split("%", 1)[0])
        except (IndexError, ValueError) as exc:
            raise AuditError("DNS returned an invalid IP address for {}".format(host)) from exc
        if not allow_local and not _is_public_address(ip):
            raise AuditError("Blocked non-public destination: {}".format(ip))
        addresses.append(str(ip))
    return addresses


def validate_url(url: str, allow_local: bool = False) -> urllib.parse.ParseResult:
    parsed = _parse_url(url)
    if not allow_local:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        _resolve_addresses(parsed.hostname or "", port, socket.getaddrinfo, False)
    return parsed


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """HTTP connection that dials an already validated address, not DNS again."""
    def __init__(self, host: str, port: int, connect_ip: str, timeout: int) -> None:
        super().__init__(host, port, timeout=timeout)
        self.connect_ip = connect_ip

    def connect(self) -> None:
        self.sock = socket.create_connection(
            (self.connect_ip, self.port), self.timeout, getattr(self, "source_address", None))
        if getattr(self, "_tunnel_host", None):
            getattr(self, "_tunnel")()


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS connection pinned to an IP while retaining hostname SNI and Host."""
    def __init__(self, host: str, port: int, connect_ip: str, timeout: int,
                 context: ssl.SSLContext) -> None:
        super().__init__(host, port, timeout=timeout, context=context)
        self.connect_ip = connect_ip
        self._ssl_context: ssl.SSLContext = context

    def connect(self) -> None:
        sock = socket.create_connection(
            (self.connect_ip, self.port), self.timeout, getattr(self, "source_address", None))
        if getattr(self, "_tunnel_host", None):
            getattr(self, "_tunnel")()
        self.sock = self._ssl_context.wrap_socket(sock, server_hostname=self.host)


class SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Legacy helper retained for compatibility tests; SafeAuditor redirects manually."""
    def __init__(self, allow_local: bool, rate_limit: Any) -> None:
        super().__init__()
        self.allow_local = allow_local
        self.rate_limit = rate_limit
        self.redirect_count = 0

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> Any:
        self.redirect_count += 1
        if self.redirect_count > MAX_REDIRECTS:
            raise AuditError("Redirect limit exceeded")
        target = urllib.parse.urljoin(req.full_url, newurl)
        parsed = validate_url(target, self.allow_local)
        self.rate_limit(parsed.hostname or "")
        return super().redirect_request(req, fp, code, msg, headers, target)


class PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.in_title = False
        self.meta: Dict[str, str] = {}
        self.links: List[Dict[str, str]] = []
        self.h1_count = 0
        self.image_count = 0
        self.image_missing_alt = 0
        self.script_count = 0
        self.root_app = False
        self.text_chars = 0
        self.jsonld = False
        self.generator = ""

    def handle_starttag(self, tag: str, attrs: Sequence[Tuple[str, Optional[str]]]) -> None:
        values = {key: value or "" for key, value in attrs}
        if tag == "title":
            self.in_title = True
        elif tag == "meta":
            key = (values.get("name") or values.get("property") or "").lower()
            if key:
                self.meta[key] = values.get("content", "")
            if key == "generator":
                self.generator = values.get("content", "")
        elif tag == "h1":
            self.h1_count += 1
        elif tag == "img":
            self.image_count += 1
            if not values.get("alt", "").strip():
                self.image_missing_alt += 1
        elif tag == "script":
            self.script_count += 1
            if values.get("type", "").lower() == "application/ld+json":
                self.jsonld = True
        elif tag == "a" and values.get("href"):
            self.links.append({"href": values["href"], "rel": values.get("rel", ""),
                               "hreflang": values.get("hreflang", "")})
        elif tag == "link":
            self.links.append({"href": values.get("href", ""), "rel": values.get("rel", ""),
                               "hreflang": values.get("hreflang", "")})
        if values.get("id", "").lower() in ("root", "app", "__next", "__nuxt"):
            self.root_app = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "title":
            self.in_title = False

    def handle_data(self, data: str) -> None:
        if self.in_title:
            self.title += data
        self.text_chars += len(data.strip())


def is_spa(page: PageParser) -> bool:
    return page.root_app or (page.script_count >= 2 and page.text_chars < 120)


class SafeAuditor:
    def __init__(self, timeout: int = 12, allow_local: bool = False,
                 max_bytes: int = MAX_BYTES, host_interval: float = 1.0,
                 retries: int = 2, user_agent: str = USER_AGENT,
                 resolver: Optional[Any] = None, insecure_probe: bool = False) -> None:
        self.timeout = timeout
        self.allow_local = allow_local
        self.max_bytes = max_bytes
        self.host_interval = host_interval
        self.retries = retries
        self.user_agent = user_agent
        self.resolver = resolver or socket.getaddrinfo
        self.insecure_probe = insecure_probe
        self.robots_cache: Dict[str, urllib.robotparser.RobotFileParser] = {}

    def _rate_limit(self, host: str) -> None:
        if self.host_interval <= 0:
            return
        with _host_lock:
            now = time.monotonic()
            delay = self.host_interval - (now - _host_last.get(host, 0.0))
            if delay > 0:
                time.sleep(delay)
            _host_last[host] = time.monotonic()

    def _resolve_address(self, host: str, port: int) -> str:
        # Resolve once per hop, validate every answer, then dial only this pinned IP.
        return _resolve_addresses(host, port, self.resolver, self.allow_local)[0]

    def _request_once(self, parsed: urllib.parse.ParseResult, connect_ip: str,
                      insecure: bool = False) -> Tuple[int, Any, bytes, Optional[str]]:
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        if parsed.scheme == "https":
            context = ssl._create_unverified_context() if insecure else ssl.create_default_context()
            connection: Any = _PinnedHTTPSConnection(
                parsed.hostname or "", port, connect_ip, self.timeout, context)
        else:
            connection = _PinnedHTTPConnection(
                parsed.hostname or "", port, connect_ip, self.timeout)
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query
        # No cookies, Authorization headers, or user-supplied credentials are ever sent.
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "text/html,*/*;q=0.5",
            "Host": parsed.netloc,
        }
        try:
            connection.request("GET", target, headers=headers)
            response = connection.getresponse()
            status = int(response.status)
            location = response.getheader("Location")
            if status in (301, 302, 303, 307, 308) and location:
                return status, response.headers, b"", location
            length = response.getheader("Content-Length")
            if length and int(length) > self.max_bytes:
                raise AuditError("Response exceeds the {} byte limit".format(self.max_bytes))
            raw = response.read(self.max_bytes + 1)
            if len(raw) > self.max_bytes:
                raise AuditError("Response exceeds the {} byte limit".format(self.max_bytes))
            return status, response.headers, raw, None
        finally:
            connection.close()

    def _open(self, url: str) -> Tuple[bytes, str, int, float, str, bool]:
        started = time.monotonic()
        current_url = url
        insecure_used = False
        for hop in range(MAX_REDIRECTS + 1):
            parsed = _parse_url(current_url)
            host = parsed.hostname or ""
            port = parsed.port or (443 if parsed.scheme == "https" else 80)
            connect_ip = self._resolve_address(host, port)
            last_error: Optional[BaseException] = None
            response_data: Optional[Tuple[int, Any, bytes, Optional[str]]] = None
            for attempt in range(self.retries + 1):
                self._rate_limit(host)
                try:
                    response_data = self._request_once(parsed, connect_ip)
                except ssl.SSLCertVerificationError as exc:
                    if not self.insecure_probe or parsed.scheme != "https":
                        raise TLSVerificationError(
                            "TLS certificate verification failed for {}: {}".format(current_url, exc)
                        ) from exc
                    # Explicit opt-in: read-only GET, pinned IP, hostname SNI/Host, no credentials.
                    insecure_used = True
                    try:
                        response_data = self._request_once(parsed, connect_ip, insecure=True)
                    except ssl.SSLError as probe_exc:
                        raise TLSVerificationError(
                            "Explicit insecure probe failed for {}: {}".format(current_url, probe_exc)
                        ) from probe_exc
                except (OSError, http.client.HTTPException, ValueError) as exc:
                    last_error = exc
                    if attempt >= self.retries:
                        raise AuditError("Request failed for {}: {}".format(current_url, exc)) from exc
                    time.sleep(2 ** attempt)
                    continue
                status, headers, raw, location = response_data
                if status in (429, 500, 502, 503, 504) and attempt < self.retries:
                    try:
                        delay = min(30.0, float(headers.get("Retry-After", 2 ** attempt)))
                    except (TypeError, ValueError):
                        delay = float(2 ** attempt)
                    time.sleep(max(1.0, delay))
                    continue
                break
            if response_data is None:
                raise AuditError("Request failed for {}: {}".format(current_url, last_error))
            status, headers, raw, location = response_data
            if len(raw) > self.max_bytes:
                raise AuditError("Response exceeds the {} byte limit".format(self.max_bytes))
            if location and status in (301, 302, 303, 307, 308):
                if hop >= MAX_REDIRECTS:
                    raise AuditError("Redirect limit exceeded")
                current_url = urllib.parse.urljoin(current_url, location)
                continue
            charset = "utf-8"
            if hasattr(headers, "get_content_charset"):
                charset = headers.get_content_charset() or "utf-8"
            html = raw.decode(charset, "replace")
            return raw, html, status, time.monotonic() - started, current_url, insecure_used
        raise AuditError("Redirect limit exceeded")

    def _robots_allowed(self, url: str) -> bool:
        parsed = urllib.parse.urlparse(url)
        origin = "{}://{}".format(parsed.scheme, parsed.netloc)
        if origin not in self.robots_cache:
            robots_url = origin + "/robots.txt"
            parser = urllib.robotparser.RobotFileParser(robots_url)
            try:
                _, text, status, _, _, _ = self._open(robots_url)
                if status >= 500:
                    parser.parse(["User-agent: *", "Disallow: /"])
                else:
                    parser.parse(text.splitlines())
            except urllib.error.HTTPError as exc:
                if 400 <= exc.code < 500:
                    parser.parse(["User-agent: *", "Allow: /"])
                else:
                    parser.parse(["User-agent: *", "Disallow: /"])
            except TLSVerificationError:
                raise
            except (AuditError, OSError):
                parser.parse(["User-agent: *", "Disallow: /"])
            self.robots_cache[origin] = parser
        return self.robots_cache[origin].can_fetch(self.user_agent, url)

    def fetch(self, url: str) -> Dict[str, Any]:
        parsed = _parse_url(url)
        if not self._robots_allowed(url):
            raise AuditError("Blocked by robots.txt")
        raw, html, status, elapsed, final_url, insecure_used = self._open(url)
        return {"ok": 200 <= status < 400, "html": html, "bytes": len(raw),
                "status_code": status, "final_url": final_url, "secs": round(elapsed, 2),
                "scheme": parsed.scheme, "insecure_probe": insecure_used}


def classify_website(website: str) -> Tuple[str, str]:
    if not website.strip():
        return "no_website", ""
    url = website if "://" in website else "https://" + website
    host = (urllib.parse.urlparse(url).hostname or "").lower().removeprefix("www.")
    if any(host == domain or host.endswith("." + domain) for domain in SOCIAL_HOSTS):
        return "social_only", host
    if any(host == domain or host.endswith("." + domain) for domain in BUILDERS):
        return "free_builder", host
    return "live", host


def _social_links(page: PageParser, base_url: str) -> List[str]:
    found = []
    for item in page.links:
        absolute = urllib.parse.urljoin(base_url, item["href"])
        host = (urllib.parse.urlparse(absolute).hostname or "").lower()
        if any(host == domain or host.endswith("." + domain) for domain in SOCIAL_HOSTS):
            found.append(absolute)
    return sorted(set(found))


def _contact_urls(page: PageParser, base_url: str) -> List[str]:
    base_host = urllib.parse.urlparse(base_url).hostname
    candidates = []
    for item in page.links:
        href = item["href"]
        absolute = urllib.parse.urljoin(base_url, href)
        parsed = urllib.parse.urlparse(absolute)
        if parsed.scheme in ("http", "https") and parsed.hostname == base_host:
            if any(token in parsed.path.lower() for token in ("contact", "about", "support")):
                if absolute not in candidates:
                    candidates.append(absolute)
    return candidates[:2]


def _mailto_emails(page: PageParser, base_url: str) -> List[str]:
    base_host = (urllib.parse.urlparse(base_url).hostname or "").lower()
    emails = []
    for item in page.links:
        parsed = urllib.parse.urlparse(item["href"])
        if parsed.scheme != "mailto":
            continue
        for address in parsed.path.split(","):
            address = address.strip()
            if "@" not in address or address.rsplit("@", 1)[1].lower() != base_host:
                continue
            if address not in emails:
                emails.append(address)
    return emails


def analyze_page(result: Mapping[str, Any], weights: Optional[Mapping[str, int]] = None) -> Tuple[List[str], Dict[str, Any]]:
    weight_map = dict(DEFAULT_WEIGHTS)
    if weights:
        weight_map.update({key: int(value) for key, value in weights.items()})
    parser = PageParser()
    try:
        parser.feed(str(result.get("html", "")))
    except Exception:
        pass
    spa = is_spa(parser)
    issues: List[str] = []
    details: Dict[str, Any] = {"secs": result.get("secs", 0),
                               "generator": parser.generator, "js_rendered": spa}

    def add(code: str) -> None:
        issues.append(code)

    if result.get("scheme") == "http":
        add("no_https")
    if "viewport" not in parser.meta:
        add("no_viewport")
    if float(result.get("secs", 0)) > 4:
        add("slow")
    if len(parser.title.strip()) < 10:
        add("weak_title")
    if not parser.meta.get("description", "").strip():
        add("no_meta_desc")
    if not spa and parser.h1_count == 0:
        add("no_h1")
    hrefs = " ".join(item["href"] for item in parser.links)
    if not spa and not re.search(r"tel:|wa\.me|api\.whatsapp\.com|wa\.link", hrefs, re.I):
        add("no_cta")
    years = [int(value) for value in re.findall(
        r"(?:©|&copy;|copyright)[^0-9]{0,20}(?:\d{4}\s*[-–]\s*)?((?:19|20)\d\d)",
        str(result.get("html", "")), re.I)]
    if years and max(years) <= time.localtime().tm_year - 3:
        details["year"] = max(years)
        add("stale_year")
    if not parser.jsonld:
        add("no_schema")
    if "og:title" not in parser.meta:
        add("no_og")
    if parser.image_count and parser.image_missing_alt / parser.image_count > 0.5:
        add("img_alt")
    if int(result.get("bytes", 0)) >= 900_000:
        add("heavy")
    rels = [item["rel"].lower().split() for item in parser.links]
    if not any("icon" in rel for rel in rels):
        add("no_favicon")
    hreflangs = [item["hreflang"] for item in parser.links
                 if "alternate" in item["rel"].lower().split()]
    if not hreflangs or any(not re.fullmatch(r"[a-zA-Z]{2,3}(?:-[a-zA-Z0-9]{2,8})*", tag)
                            for tag in hreflangs):
        add("no_hreflang")
    for item in parser.links:
        href = item["href"].strip()
        if href.lower().startswith("tel:") and len(re.sub(r"\D", "", href[4:])) < 7:
            add("broken_tel")
        if re.search(r"(?:wa\.me/|api\.whatsapp\.com/send\?phone=|wa\.link/)", href, re.I):
            digits = re.sub(r"\D", "", urllib.parse.urlparse(href).path +
                            urllib.parse.urlparse(href).query)
            if len(digits) < 8:
                add("broken_wa")
    issues = sorted(set(issues), key=lambda code: (-weight_map.get(code, 0), code))
    return issues, details


def discover_contact_emails(auditor: SafeAuditor, home_url: str,
                            home_page: PageParser) -> List[str]:
    emails = _mailto_emails(home_page, home_url)
    for url in _contact_urls(home_page, home_url)[:2]:
        if len(emails) >= 10:
            break
        try:
            response = auditor.fetch(url)
            parser = PageParser()
            parser.feed(response["html"])
            for email in _mailto_emails(parser, home_url):
                if email not in emails:
                    emails.append(email)
        except (AuditError, OSError, ValueError):
            continue
    return emails[:10]


class AuditCache:
    """SQLite cache persisted after every completed lead for resumable audits."""
    def __init__(self, path: str = "leadkit-cache.sqlite3", ttl_days: int = 7) -> None:
        self.path = Path(path)
        self.ttl_seconds = max(0, ttl_days) * 86400
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(self.path))) as db:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS audit_cache "
                           "(url TEXT PRIMARY KEY, checked_at REAL NOT NULL, payload TEXT NOT NULL)")

    def get(self, url: str) -> Optional[Dict[str, Any]]:
        with closing(sqlite3.connect(str(self.path))) as db:
            row = db.execute("SELECT checked_at, payload FROM audit_cache WHERE url=?",
                             (url,)).fetchone()
        if not row or time.time() - float(row[0]) > self.ttl_seconds:
            return None
        return json.loads(row[1])

    def put(self, url: str, payload: Mapping[str, Any]) -> None:
        with closing(sqlite3.connect(str(self.path))) as db:
            with db:
                db.execute("INSERT OR REPLACE INTO audit_cache(url, checked_at, payload) VALUES(?,?,?)",
                           (url, time.time(), json.dumps(payload, ensure_ascii=False)))


def audit_lead(lead: Mapping[str, Any], auditor: SafeAuditor,
               cache: Optional[AuditCache] = None,
               weights: Optional[Mapping[str, int]] = None) -> Dict[str, Any]:
    result = dict(lead)
    status, host = classify_website(str(lead.get("website", "")))
    result.update({"status": status, "host": host, "issues": [], "details": {}, "score": 0})
    if status == "no_website":
        result["score"] = 100
        return result
    if status == "social_only":
        result["score"] = 90
        return result
    if status == "free_builder":
        result["score"] = 80
        return result
    website = str(lead.get("website", ""))
    cached = cache.get(website) if cache else None
    if cached is not None:
        result.update(cached)
        return result
    try:
        fetched = auditor.fetch(website)
        parser = PageParser()
        parser.feed(fetched["html"])
        issues, details = analyze_page(fetched, weights)
        emails = discover_contact_emails(auditor, fetched["final_url"], parser)
        social = _social_links(parser, fetched["final_url"])
        details.update({"http_status": fetched["status_code"], "emails": emails,
                        "social_links": social, "bytes": fetched["bytes"],
                        "final_url": fetched["final_url"],
                        "insecure_probe": bool(fetched.get("insecure_probe", False))})
        result["issues"] = issues
        result["details"] = details
        result["email"] = result.get("email") or (emails[0] if emails else "")
        result["score"] = min(80, sum((weights or DEFAULT_WEIGHTS).get(code, 0)
                                      for code in issues))
    except TLSVerificationError as exc:
        # A certificate failure is a distinct audit issue; do not parse page content.
        result["issues"] = ["bad_ssl"]
        result["details"] = {"error": str(exc), "tls": "certificate_verification_failed"}
        result["score"] = (weights or DEFAULT_WEIGHTS).get("bad_ssl", 20)
    except (AuditError, OSError, ValueError) as exc:
        result["status"] = "unreachable"
        result["issues"] = ["unreachable"]
        result["details"] = {"error": str(exc)}
        result["score"] = (weights or DEFAULT_WEIGHTS).get("unreachable", 85)
    if cache:
        cache.put(website, {key: result[key] for key in ("status", "issues", "details",
                                                         "score", "email") if key in result})
    return result


def pagespeed_insights(url: str, api_key: str, timeout: int = 20) -> Dict[str, Any]:
    """Optional Google PageSpeed Insights lookup; disabled unless caller supplies a key."""
    if not api_key:
        raise ValueError("PageSpeed Insights requires the user's API key")
    query = urllib.parse.urlencode({"url": url, "key": api_key, "category": "PERFORMANCE"})
    request = urllib.request.Request("https://www.googleapis.com/pagespeedonline/v5/runPagespeed?" + query,
                                     headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read(2_000_000).decode("utf-8"))
    score = payload.get("lighthouseResult", {}).get("categories", {}).get("performance", {}).get("score")
    return {"performance_score": score, "requested_url": url}
