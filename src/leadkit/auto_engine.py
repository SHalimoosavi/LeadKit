"""Polite multi-source lead collection and private SQLite storage.

All networking uses urllib and all records remain in the user's local database.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import urlparse

from .csvio import read_leads
from .discovery import OSMDiscovery, USER_AGENT, discover_osm
from .suppression import filter_suppressed, load_suppression
from .source_registry import load_source_registry

def _default_sources() -> Tuple[str, ...]:
    return tuple(name for name, manifest in load_source_registry().items()
                 if manifest.get("enabled_by_default") is True)


DEFAULT_SOURCES = _default_sources()
DEFAULT_KEYWORDS = (
    "need a website", "looking for a developer", "hire a developer",
    "freelance developer", "MVP", "app developer", "build an app",
    "website redesign", "web development", "software development",
)
INTENT_TERMS = (
    "need a website", "website needed", "looking for a developer",
    "seeking a developer", "hire a developer", "freelancer",
    "freelance developer", "app developer", "build an app",
    "build an mvp", "need an mvp", "software development",
    "web development", "website redesign", "looking for an agency",
)
BUDGET_TERMS = ("budget", "paid", "payment", "compensation", "usd", "inr",
                "₹", "$", "€", "£", "fixed price", "hourly rate")
DEADLINE_TERMS = ("asap", "urgent", "deadline", "by next week", "within a week",
                  "this month", "launch date")
CONTRACT_TERMS = ("freelance", "contract", "project-based", "short-term", "part-time")
WIKIDATA_CLASSES = {
    "clinic": "Q1774898",
    "dentist": "Q1774898",
    "restaurant": "Q11707",
    "school": "Q3914",
    "gym": "Q443020",
    "salon": "Q1527050",
    "lawyer": "Q18534542",
    "ca": "Q207765",
}
GEOAPIFY_CATEGORIES = {
    "clinic": "healthcare.clinic",
    "dentist": "healthcare.dentist",
    "salon": "commercial.hairdresser",
    "gym": "leisure.fitness_centre",
    "restaurant": "catering.restaurant",
    "school": "education.school",
    "lawyer": "office.lawyer",
    "ca": "office.accountant",
    "real_estate": "office.estate_agent",
    "repair": "service.vehicle.repair",
}
MAX_RESPONSE_BYTES = 4_000_000
_HOST_LOCK = Lock()
_HOST_LAST_REQUEST: Dict[str, float] = {}


class AutoEngineError(RuntimeError):
    """Raised when auto-run configuration or local storage is invalid."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _progress(verbose: bool, message: str) -> None:
    if verbose:
        print("Auto: {}".format(message), file=sys.stderr)


def _parse_date(value: object) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            parsed = parsedate_to_datetime(text)
        except (TypeError, ValueError, OverflowError):
            try:
                parsed = datetime.fromtimestamp(float(text), timezone.utc)
            except (TypeError, ValueError, OverflowError, OSError):
                return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def freshness_factor(published_at: object, now: Optional[datetime] = None) -> float:
    """Return a 0.30–1.00 decay factor; missing dates are treated as 30 days old."""
    current = now or datetime.now(timezone.utc)
    published = _parse_date(published_at)
    age_days = max(0.0, (current - published).total_seconds() / 86400) if published else 30.0
    return max(0.30, 1.0 - min(age_days, 90.0) / 130.0)


def score_intent(text: str, published_at: object = None,
                 kind: str = "demand") -> int:
    """Score explicit project-buying intent; never infer a person's sensitive traits."""
    lowered = (text or "").casefold()
    score = 12
    score += min(45, sum(9 for term in INTENT_TERMS if term in lowered))
    score += min(20, sum(5 for term in BUDGET_TERMS if term in lowered))
    score += min(15, sum(5 for term in DEADLINE_TERMS if term in lowered))
    score += min(12, sum(4 for term in CONTRACT_TERMS if term in lowered))
    if kind == "provider_offer":
        score = min(score, 25)
    return max(0, min(100, round(score * freshness_factor(published_at))))


def _host_delay(host: str, interval: float, sleeper: Callable[[float], None]) -> None:
    if interval <= 0:
        return
    with _HOST_LOCK:
        now = time.monotonic()
        previous = _HOST_LAST_REQUEST.get(host, 0.0)
        delay = interval - (now - previous)
        if delay > 0:
            sleeper(delay)
        _HOST_LAST_REQUEST[host] = time.monotonic()


def fetch_url(
    url: str,
    headers: Optional[Mapping[str, str]] = None,
    timeout: int = 20,
    requests_per_second: float = 1.0,
    attempts: int = 3,
    opener: Callable[..., Any] = urllib.request.urlopen,
    sleeper: Callable[[float], None] = time.sleep,
) -> bytes:
    """GET a bounded response with a descriptive UA, host pacing and backoff."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise AutoEngineError("Source URL must use http or https")
    host = parsed.hostname.lower()
    interval = 1.0 / max(0.01, requests_per_second)
    request_headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    request_headers.update(dict(headers or {}))
    last_error: Optional[BaseException] = None
    for attempt in range(max(1, attempts)):
        _host_delay(host, interval, sleeper)
        try:
            request = urllib.request.Request(url, headers=request_headers)
            with opener(request, timeout=timeout) as response:
                body = response.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise AutoEngineError("Source response exceeded the 4 MB safety limit")
                return body
        except urllib.error.HTTPError as exc:
            last_error = exc
            if exc.code not in (429, 500, 502, 503, 504) or attempt + 1 >= attempts:
                raise AutoEngineError("Source returned HTTP {}".format(exc.code)) from exc
            retry = exc.headers.get("Retry-After", "") if exc.headers else ""
            try:
                delay = min(60.0, max(1.0, float(retry)))
            except (TypeError, ValueError):
                try:
                    retry_date = parsedate_to_datetime(retry)
                    delay = max(1.0, min(60.0, (retry_date - datetime.now(timezone.utc)).total_seconds()))
                except (TypeError, ValueError, OverflowError):
                    delay = float(2 ** attempt)
            sleeper(delay)
        except (OSError, TimeoutError) as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                raise AutoEngineError("Source request failed: {}".format(exc)) from exc
            sleeper(float(2 ** attempt))
    raise AutoEngineError("Source request failed: {}".format(last_error))


def _json(url: str, headers: Optional[Mapping[str, str]] = None,
          requests_per_second: float = 1.0) -> Any:
    try:
        return json.loads(fetch_url(url, headers=headers,
                                    requests_per_second=requests_per_second).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise AutoEngineError("Source returned invalid JSON") from exc


def _text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _phone_digits(value: object) -> str:
    return re.sub(r"\D", "", str(value or ""))


def _domain(value: object) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw if "://" in raw else "https://" + raw)
    return (parsed.hostname or "").lower().removeprefix("www.")


def _fingerprint(lead: Mapping[str, Any]) -> str:
    name = _text(lead.get("name") or lead.get("company") or lead.get("title")).casefold()
    phone = _phone_digits(lead.get("phone"))
    domain = _domain(lead.get("website") or lead.get("domain"))
    if phone or domain:
        identity = "|".join((name, phone, domain))
    elif name and _text(lead.get("kind")) == "demand":
        description = re.sub(r"\W+", " ", _text(lead.get("description")).casefold())[:160]
        identity = "|".join((name, _text(lead.get("title")).casefold(), description))
    elif name:
        identity = "|".join((name, _text(lead.get("city")).casefold(),
                             _text(lead.get("category")).casefold()))
    else:
        identity = _text(lead.get("url") or lead.get("source_url")).casefold()
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


class LeadStore:
    """Private SQLite store. Database paths are chosen by the user and never uploaded."""

    def __init__(self, path: str) -> None:
        expanded = Path(path).expanduser()
        expanded.parent.mkdir(parents=True, exist_ok=True)
        self.path = str(expanded)
        self.connection = sqlite3.connect(self.path)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS leads (
                lead_id TEXT PRIMARY KEY,
                kind TEXT NOT NULL,
                source TEXT NOT NULL,
                sources TEXT NOT NULL,
                source_url TEXT NOT NULL,
                name TEXT NOT NULL,
                phone TEXT NOT NULL,
                email TEXT NOT NULL,
                website TEXT NOT NULL,
                city TEXT NOT NULL,
                category TEXT NOT NULL,
                title TEXT NOT NULL,
                description TEXT NOT NULL,
                url TEXT NOT NULL,
                published_at TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                score INTEGER NOT NULL,
                status TEXT NOT NULL DEFAULT 'new'
            )
        """)
        self.connection.commit()

    def upsert(self, lead: Mapping[str, Any]) -> str:
        lead_id = _fingerprint(lead)
        now = _now()
        values: Dict[str, Any] = {
            "kind": _text(lead.get("kind") or "supply"),
            "source": _text(lead.get("source") or "unknown"),
            "sources": json.dumps([_text(lead.get("source") or "unknown")]),
            "source_url": _text(lead.get("source_url") or ""),
            "name": _text(lead.get("name") or lead.get("company") or lead.get("title")),
            "phone": _text(lead.get("phone")),
            "email": _text(lead.get("email")),
            "website": _text(lead.get("website")),
            "city": _text(lead.get("city")),
            "category": _text(lead.get("category")),
            "title": _text(lead.get("title")),
            "description": _text(lead.get("description")),
            "url": _text(lead.get("url") or lead.get("source_url")),
            "published_at": _text(lead.get("published_at")),
            "first_seen": now,
            "last_seen": now,
            "score": int(lead.get("score", 0) or 0),
            "status": _text(lead.get("status") or "new"),
        }
        existing = self.connection.execute(
            "SELECT sources, first_seen, score, status FROM leads WHERE lead_id=?", (lead_id,)
        ).fetchone()
        if existing:
            sources = set(json.loads(existing["sources"] or "[]"))
            sources.add(values["source"])
            values["sources"] = json.dumps(sorted(sources))
            values["first_seen"] = existing["first_seen"]
            values["score"] = max(int(values["score"]), int(existing["score"]))
            values["status"] = existing["status"]
            assignments = ", ".join("{}=?".format(key) for key in values)
            self.connection.execute("UPDATE leads SET {} WHERE lead_id=?".format(assignments),
                                    tuple(values.values()) + (lead_id,))
        else:
            columns = ", ".join(values.keys())
            placeholders = ", ".join("?" for _ in values)
            self.connection.execute(
                "INSERT INTO leads (lead_id, {}) VALUES (?, {})".format(columns, placeholders),
                (lead_id,) + tuple(values.values()))
        self.connection.commit()
        return lead_id

    def list_leads(self, limit: int = 0) -> List[Dict[str, Any]]:
        sql = "SELECT * FROM leads ORDER BY score DESC, last_seen DESC"
        params: Tuple[Any, ...] = ()
        if limit > 0:
            sql += " LIMIT ?"
            params = (limit,)
        rows = [dict(row) for row in self.connection.execute(sql, params).fetchall()]
        for row in rows:
            row["sources"] = json.loads(row["sources"] or "[]")
            row["id"] = row["lead_id"]
        return rows

    def stats(self) -> Dict[str, Any]:
        total = self.connection.execute("SELECT COUNT(*) FROM leads").fetchone()[0]
        by_kind = {row[0]: row[1] for row in self.connection.execute(
            "SELECT kind, COUNT(*) FROM leads GROUP BY kind")}
        by_source = {row[0]: row[1] for row in self.connection.execute(
            "SELECT source, COUNT(*) FROM leads GROUP BY source")}
        return {"total": total, "by_kind": by_kind, "by_source": by_source}

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "LeadStore":
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()


def _supply_lead(raw: Mapping[str, Any], source: str, city: str = "",
                 category: str = "") -> Dict[str, Any]:
    lead = dict(raw)
    lead.update({"kind": "supply", "source": source, "city": lead.get("city") or city,
                 "category": lead.get("category") or category})
    lead.setdefault("source_url", lead.get("maps_url") or lead.get("url") or "")
    lead.setdefault("url", lead.get("source_url", ""))
    lead.setdefault("title", lead.get("name", ""))
    lead.setdefault("description", "")
    lead.setdefault("published_at", "")
    lead["score"] = int(lead.get("score", 0) or 0)
    return lead


def _demand_lead(source: str, title: str, description: str, url: str,
                 published_at: object = None, name: str = "", city: str = "",
                 kind: str = "demand") -> Dict[str, Any]:
    combined = "{} {}".format(title, description)
    return {
        "kind": kind, "source": source, "source_url": url, "url": url,
        "name": name or title or source, "title": _text(title),
        "description": _text(description), "city": city, "category": "software_services",
        "published_at": _text(published_at), "score": score_intent(combined, published_at, kind),
        "phone": "", "email": "", "website": "",
    }


def collect_hackernews(keywords: Sequence[str], limit: int = 50) -> List[Dict[str, Any]]:
    """Read monthly HN freelancer/hiring threads through Algolia's public HN search API."""
    results: List[Dict[str, Any]] = []
    thread_queries = (
        ("Freelancer? Seeking freelancer?", "demand"),
        ("Who wants to be hired?", "provider_offer"),
    )
    for phrase, kind in thread_queries:
        query = urllib.parse.urlencode({"query": phrase, "tags": "story", "hitsPerPage": "10"})
        search = _json("https://hn.algolia.com/api/v1/search_by_date?" + query,
                       requests_per_second=1.0)
        hits = search.get("hits", []) if isinstance(search, dict) else []
        roots = [hit for hit in hits if phrase.casefold() in _text(hit.get("title")).casefold()]
        for root in roots[:2]:
            story_id = str(root.get("objectID", ""))
            if not story_id.isdigit():
                continue
            params = urllib.parse.urlencode({"tags": "comment,story_{}".format(story_id),
                                             "hitsPerPage": str(min(limit, 100))})
            comments = _json("https://hn.algolia.com/api/v1/search_by_date?" + params,
                             requests_per_second=1.0)
            for hit in comments.get("hits", []):
                body = _text(hit.get("comment_text") or hit.get("story_text"))
                if not body:
                    continue
                title = _text(root.get("title") or phrase)
                author = _text(hit.get("author"))
                object_id = _text(hit.get("objectID"))
                url = "https://news.ycombinator.com/item?id={}".format(object_id)
                item = _demand_lead("hackernews", title, body, url,
                                    hit.get("created_at"), author, kind=kind)
                if kind == "demand" and keywords and not any(
                    word.casefold() in body.casefold() for word in keywords
                ) and item["score"] < 35:
                    continue
                results.append(item)
    return results


def collect_remoteok(keywords: Sequence[str], limit: int = 100) -> List[Dict[str, Any]]:
    """Read Remote OK's public JSON feed; preserve original job links and attribution."""
    payload = _json("https://remoteok.com/api", headers={"Accept": "application/json"},
                    requests_per_second=0.5)
    results = []
    for item in payload if isinstance(payload, list) else []:
        if not isinstance(item, dict) or not item.get("id") or not item.get("url"):
            continue
        title = _text(item.get("position"))
        description = _text(item.get("description"))
        combined = (title + " " + description).casefold()
        if keywords and not any(word.casefold() in combined for word in keywords):
            continue
        results.append(_demand_lead(
            "remoteok", title, description, _text(item.get("url")),
            item.get("date"), _text(item.get("company")), _text(item.get("location"))))
        if len(results) >= limit:
            break
    return results


def collect_weworkremotely(keywords: Sequence[str], limit: int = 100) -> List[Dict[str, Any]]:
    """Read the public WWR RSS feed; attribution and original links are retained."""
    raw = fetch_url("https://weworkremotely.com/remote-jobs.rss",
                    headers={"Accept": "application/rss+xml, application/xml"},
                    requests_per_second=0.5)
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise AutoEngineError("We Work Remotely returned invalid RSS") from exc
    results = []
    for item in root.findall(".//item"):
        title = _text(item.findtext("title"))
        description = _text(item.findtext("description"))
        combined = (title + " " + description).casefold()
        if keywords and not any(word.casefold() in combined for word in keywords):
            continue
        link = _text(item.findtext("link"))
        if not link:
            continue
        results.append(_demand_lead("weworkremotely", title, description, link,
                                    item.findtext("pubDate")))
        if len(results) >= limit:
            break
    return results


def collect_github_issues(keywords: Sequence[str], limit: int = 50,
                          token: str = "") -> List[Dict[str, Any]]:
    """Search public help-wanted issues via GitHub REST; never crawls repository pages."""
    terms = [word for word in keywords if re.search(r"[A-Za-z0-9]", word)]
    selected = terms[:8] or list(DEFAULT_KEYWORDS[:6])
    query = 'is:issue is:open label:"help wanted" (' + " OR ".join(
        '"{}"'.format(word.replace('"', "")) for word in selected) + ")"
    params = urllib.parse.urlencode({"q": query, "per_page": str(min(limit, 100)),
                                     "sort": "created", "order": "desc"})
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = "Bearer " + token
    payload = _json("https://api.github.com/search/issues?" + params,
                    headers=headers, requests_per_second=0.15)
    results = []
    for item in payload.get("items", []) if isinstance(payload, dict) else []:
        if item.get("pull_request"):
            continue
        title = _text(item.get("title"))
        body = _text(item.get("body"))
        user = item.get("user") or {}
        results.append(_demand_lead("github_issues", title, body,
                                    _text(item.get("html_url")), item.get("created_at"),
                                    _text(user.get("login"))))
    return results


def collect_wikidata(city: str, category: str, radius_km: float = 15.0,
                     limit: int = 50) -> List[Dict[str, Any]]:
    """Find CC0 Wikidata entities with coordinates and no official-website property."""
    qid = WIKIDATA_CLASSES.get(category.casefold().replace("-", "_").replace(" ", "_"))
    if not qid:
        return []
    lat, lon, _ = OSMDiscovery().geocode(city)
    sparql = (
        "SELECT ?item ?itemLabel ?coord WHERE { "
        "?item wdt:P31/wdt:P279* wd:%s; wdt:P625 ?coord. "
        "FILTER NOT EXISTS { ?item wdt:P856 ?officialWebsite. } "
        "SERVICE wikibase:around { ?item wdt:P625 ?coord; "
        "bd:serviceParam wikibase:center \"Point(%s %s)\"^^geo:wktLiteral; "
        "wikibase:radius \"%s\"; wikibase:distance ?distance. } "
        "SERVICE wikibase:label { bd:serviceParam wikibase:language \"en\". } "
        "} ORDER BY ?distance LIMIT %s"
    ) % (qid, lon, lat, radius_km, limit)
    params = urllib.parse.urlencode({"query": sparql, "format": "json"})
    payload = _json("https://query.wikidata.org/sparql?" + params,
                    headers={"Accept": "application/sparql-results+json"},
                    requests_per_second=0.2)
    results = []
    for binding in payload.get("results", {}).get("bindings", []):
        coord = _text(binding.get("coord", {}).get("value"))
        match = re.search(r"Point\(([-0-9.]+)\s+([-0-9.]+)\)", coord)
        if not match:
            continue
        item_url = _text(binding.get("item", {}).get("value"))
        results.append(_supply_lead({
            "name": _text(binding.get("itemLabel", {}).get("value")),
            "latitude": match.group(2), "longitude": match.group(1),
            "website": "", "phone": "", "url": item_url,
            "maps_url": "https://www.openstreetmap.org/?mlat={}&mlon={}".format(
                match.group(2), match.group(1)),
        }, "wikidata", city, category))
    return results


def collect_data_gov(config: Mapping[str, Any], city: str, category: str,
                     limit: int = 100) -> List[Dict[str, Any]]:
    """Read a user-selected open government dataset after checking its license."""
    resource_id = _text(config.get("resource_id"))
    api_key = _text(config.get("api_key") or os.environ.get("DATA_GOV_IN_API_KEY", ""))
    if config.get("license_confirmed") is not True:
        raise AutoEngineError("Confirm the selected dataset license with license_confirmed = true")
    if not resource_id or not api_key:
        raise AutoEngineError("data.gov.in requires resource_id and DATA_GOV_IN_API_KEY")
    params = urllib.parse.urlencode({"api-key": api_key, "format": "json",
                                     "limit": str(min(limit, 1000))})
    payload = _json("https://api.data.gov.in/resource/{}?{}".format(
        urllib.parse.quote(resource_id, safe=""), params), requests_per_second=0.2)
    records = payload.get("records", []) if isinstance(payload, dict) else []
    results = []
    for row in records:
        name = row.get("business_name") or row.get("name") or row.get("establishment_name")
        if not name:
            continue
        row_city = row.get("city") or row.get("district") or city
        if city and city.casefold() not in _text(row_city).casefold():
            continue
        results.append(_supply_lead({
            "name": name, "phone": row.get("phone") or row.get("mobile"),
            "address": row.get("address"), "website": row.get("website") or "",
            "city": row_city, "category": row.get("category") or category,
            "url": row.get("source_url") or "",
        }, "data_gov_in", city, category))
    return results


def collect_geoapify(city: str, category: str, radius_km: float,
                     api_key: str, limit: int = 50) -> List[Dict[str, Any]]:
    """Optional Geoapify Places adapter; caller must configure attribution and quotas."""
    if not api_key:
        raise AutoEngineError("Geoapify requires GEOAPIFY_API_KEY")
    category_key = category.casefold().replace("-", "_").replace(" ", "_")
    place_category = GEOAPIFY_CATEGORIES.get(category_key)
    if not place_category:
        return []
    lat, lon, _ = OSMDiscovery().geocode(city)
    params = urllib.parse.urlencode({
        "categories": place_category,
        "filter": "circle:{},{},{}".format(lon, lat, int(radius_km * 1000)),
        "limit": str(min(limit, 100)), "apiKey": api_key,
    })
    payload = _json("https://api.geoapify.com/v2/places?" + params,
                    requests_per_second=0.2)
    results = []
    for feature in payload.get("features", []) if isinstance(payload, dict) else []:
        props = feature.get("properties", {})
        if props.get("website") or props.get("contact", {}).get("website"):
            continue
        coordinates = feature.get("geometry", {}).get("coordinates") or []
        if len(coordinates) < 2:
            continue
        results.append(_supply_lead({
            "name": props.get("name", ""), "phone": props.get("contact", {}).get("phone", ""),
            "address": props.get("formatted", ""), "website": "",
            "latitude": coordinates[1], "longitude": coordinates[0],
            "url": props.get("datasource", {}).get("raw", {}).get("url", ""),
        }, "geoapify", city, category))
    return results


def _load_csv_sources(paths: Sequence[str]) -> List[Dict[str, Any]]:
    results = []
    for path in paths:
        for row in read_leads(path):
            results.append(_supply_lead(row, "csv", row.get("city", ""), row.get("category", "")))
    return results


def run_auto(
    config: Mapping[str, Any],
    db_path: Optional[str] = None,
    dry_run: bool = False,
    source_filter: Optional[Sequence[str]] = None,
    verbose: bool = False,
) -> Dict[str, Any]:
    """Run configured source watchlists and persist deduplicated leads locally."""
    settings = dict(config.get("auto", {}))
    cities = [str(x) for x in settings.get("cities", [])]
    categories = [str(x) for x in settings.get("categories", [])]
    keywords = [str(x) for x in settings.get("keywords", DEFAULT_KEYWORDS)]
    enabled = list(source_filter or settings.get("enabled_sources", DEFAULT_SOURCES))
    registry = load_source_registry()
    unknown = sorted(set(enabled) - set(registry))
    if unknown:
        raise AutoEngineError("Unknown source(s): {}".format(", ".join(unknown)))
    disabled = sorted(name for name in enabled if str(
        registry[name].get("legal_status", "")).startswith(
            ("disabled", "prohibited", "not_enabled")))
    if disabled:
        raise AutoEngineError("Source(s) disabled by their terms: {}".format(", ".join(disabled)))
    if not cities and any(source in enabled for source in ("osm", "wikidata", "geoapify")):
        raise AutoEngineError("Configure [auto].cities in leadkit.toml before enabling place sources")
    if not categories and any(source in enabled for source in ("osm", "wikidata", "geoapify")):
        raise AutoEngineError("Configure [auto].categories in leadkit.toml before enabling place sources")
    configured_db = db_path or settings.get("database_path", "~/.leadkit/leads.sqlite3")
    if dry_run:
        return {"dry_run": True, "sources": enabled, "cities": len(cities),
                "categories": len(categories), "database_path": str(configured_db),
                "collected": 0, "stored": 0, "suppressed": 0}
    limit = int(settings.get("max_results_per_source", 50))
    radius = float(settings.get("radius_km", 15))
    source_config = config.get("sources", {})
    collected: List[Dict[str, Any]] = []
    errors: Dict[str, str] = {}

    if "osm" in enabled:
        for city in cities:
            for category in categories:
                _progress(verbose, "OpenStreetMap {} / {}".format(city, category))
                try:
                    collected.extend(_supply_lead(row, "osm", city, category)
                                     for row in discover_osm(city, category, radius))
                except (OSError, ValueError, RuntimeError) as exc:
                    errors["osm:{}:{}".format(city, category)] = str(exc)
    if "wikidata" in enabled:
        for city in cities:
            for category in categories:
                _progress(verbose, "Wikidata {} / {}".format(city, category))
                try:
                    collected.extend(collect_wikidata(city, category, radius, limit))
                except (OSError, ValueError, RuntimeError) as exc:
                    errors["wikidata:{}:{}".format(city, category)] = str(exc)
    if "hackernews" in enabled:
        try:
            _progress(verbose, "source hackernews")
            collected.extend(collect_hackernews(keywords, limit))
        except (OSError, ValueError, RuntimeError) as exc:
            errors["hackernews"] = str(exc)
    if "remoteok" in enabled:
        try:
            _progress(verbose, "source remoteok")
            collected.extend(collect_remoteok(keywords, limit))
        except (OSError, ValueError, RuntimeError) as exc:
            errors["remoteok"] = str(exc)
    if "weworkremotely" in enabled:
        try:
            _progress(verbose, "source weworkremotely")
            collected.extend(collect_weworkremotely(keywords, limit))
        except (OSError, ValueError, RuntimeError) as exc:
            errors["weworkremotely"] = str(exc)
    if "github_issues" in enabled:
        try:
            _progress(verbose, "source github_issues")
            token = os.environ.get("GITHUB_TOKEN", "")
            collected.extend(collect_github_issues(keywords, limit, token))
        except (OSError, ValueError, RuntimeError) as exc:
            errors["github_issues"] = str(exc)
    if "csv" in enabled:
        _progress(verbose, "importing configured CSV files")
        try:
            collected.extend(_load_csv_sources(settings.get("csv_paths", [])))
        except (OSError, ValueError) as exc:
            errors["csv"] = str(exc)
    if "data_gov_in" in enabled:
        data_config = source_config.get("data_gov_in", {})
        _progress(verbose, "source data.gov.in")
        try:
            for city in cities or [""]:
                for category in categories or [""]:
                    collected.extend(collect_data_gov(data_config, city, category, limit))
        except (OSError, ValueError, RuntimeError) as exc:
            errors["data_gov_in"] = str(exc)
    if "geoapify" in enabled:
        geo_config = source_config.get("geoapify", {})
        api_key = os.environ.get("GEOAPIFY_API_KEY", "") or _text(geo_config.get("api_key"))
        _progress(verbose, "source Geoapify")
        try:
            if geo_config.get("terms_confirmed") is not True:
                raise AutoEngineError("Confirm current Geoapify plan terms and attribution with terms_confirmed = true")
            for city in cities:
                for category in categories:
                    collected.extend(collect_geoapify(city, category, radius, api_key, limit))
        except (OSError, ValueError, RuntimeError) as exc:
            errors["geoapify"] = str(exc)

    suppressed_keys = load_suppression()
    for lead in collected:
        lead["lead_id"] = _fingerprint(lead)
    safe_rows = filter_suppressed(collected, suppressed_keys)
    with LeadStore(str(configured_db)) as store:
        before = store.stats()["total"]
        for lead in safe_rows:
            store.upsert(lead)
        after = store.stats()["total"]
    return {
        "dry_run": False, "sources": enabled, "cities": len(cities),
        "categories": len(categories), "database_path": str(Path(configured_db).expanduser()),
        "collected": len(collected), "stored": len(safe_rows),
        "suppressed": len(collected) - len(safe_rows), "new_total": after,
        "new_records": max(0, after - before), "errors": errors,
    }


def export_dashboard(db_path: str, output_path: str, limit: int = 0) -> int:
    """Export the user's local records to a dashboard-import JSON file."""
    suppressed = load_suppression()
    with LeadStore(db_path) as store:
        rows = filter_suppressed(store.list_leads(limit), suppressed)
    payload = {"schema_version": 1, "exported_at": _now(), "leads": rows}
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(rows)
