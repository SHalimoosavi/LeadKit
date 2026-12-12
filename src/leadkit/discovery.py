"""Free OpenStreetMap discovery via Nominatim and Overpass."""
from __future__ import annotations

import hashlib
import html
import json
import math
import random
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from threading import Lock
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import __version__

USER_AGENT = "LeadKit/{} (+https://github.com/SHalimoosavi/LeadKit)".format(__version__)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.openstreetmap.fr/api/interpreter",
)
CATEGORY_TAGS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "clinic": (("amenity", "clinic"), ("amenity", "doctors")),
    "dentist": (("amenity", "dentist"),),
    "salon": (("shop", "hairdresser"), ("shop", "beauty")),
    "gym": (("leisure", "fitness_centre"), ("sport", "fitness")),
    "restaurant": (("amenity", "restaurant"), ("amenity", "fast_food"), ("amenity", "cafe")),
    "coaching": (("amenity", "language_school"), ("office", "educational_institution")),
    "school": (("amenity", "school"), ("amenity", "college")),
    "lawyer": (("office", "lawyer"),),
    "ca": (("office", "accountant"),),
    "real_estate": (("office", "estate_agent"),),
    "repair": (("shop", "car_repair"), ("craft", "electronics_repair"),
               ("shop", "mobile_phone")),
}
_nominatim_lock = Lock()
_last_nominatim = 0.0
_mirror_cooldowns: Dict[str, float] = {}


class DiscoveryError(RuntimeError):
    """Raised when a discovery provider cannot return usable results."""

    def __init__(self, message: str, status: Optional[int] = None,
                 retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _body_excerpt(raw: bytes) -> str:
    text = raw[:200].decode("utf-8", errors="replace")
    text = re.sub(r"<[^>]*>", " ", text)
    return " ".join(html.unescape(text).split())[:200] or "<empty body>"


def _request(url: str, data: Optional[bytes], timeout: int,
             user_agent: str = USER_AGENT) -> bytes:
    headers = {"User-Agent": user_agent, "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    request = urllib.request.Request(url, data=data, headers=headers, method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = int(getattr(response, "status", 200))
            raw = response.read(8_000_000)
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(8_000_000)
        except (AttributeError, KeyError, OSError):
            raw = b""
        raise DiscoveryError("{} HTTP {}: {}".format(url, exc.code, _body_excerpt(raw)),
                             status=exc.code,
                             retry_after=_retry_after(exc) if exc.code == 429 else None) from exc
    if status != 200:
        raise DiscoveryError("{} HTTP {}: {}".format(url, status, _body_excerpt(raw)),
                             status=status)
    return raw


def _rate_limit_nominatim() -> None:
    global _last_nominatim
    with _nominatim_lock:
        now = time.monotonic()
        delay = 1.0 - (now - _last_nominatim)
        if delay > 0:
            time.sleep(delay)
        _last_nominatim = time.monotonic()


def _retry_after(exc: urllib.error.HTTPError) -> float:
    value = exc.headers.get("Retry-After", "")
    try:
        return min(60.0, max(1.0, float(value)))
    except (TypeError, ValueError):
        return 2.0


def _backoff(attempt: int, jitter: Callable[[float, float], float]) -> float:
    base = min(30.0, float(2 ** attempt))
    return base + jitter(0.0, min(1.0, base * 0.25))


def _normal(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).casefold()
    return " ".join(re.sub(r"[^\w]+", " ", value).split())


class OSMDiscovery:
    def __init__(
        self,
        user_agent: str = USER_AGENT,
        mirrors: Sequence[str] = OVERPASS_MIRRORS,
        requester: Callable[[str, Optional[bytes], int], bytes] = _request,
        sleeper: Callable[[float], None] = time.sleep,
        cache_dir: Optional[str] = None,
        cooldown_seconds: int = 60,
        jitter: Callable[[float, float], float] = random.uniform,
    ) -> None:
        if not user_agent.strip() or "LeadKit" not in user_agent:
            raise ValueError("A descriptive LeadKit User-Agent is required")
        self.user_agent = user_agent
        self.mirrors = tuple(mirrors)
        self.requester = requester
        self.sleeper = sleeper
        self.cache_dir = Path(cache_dir or "~/.leadkit/discovery-cache").expanduser()
        self.cooldown_seconds = max(0, int(cooldown_seconds))
        self.jitter = jitter
        self._last_bbox: Optional[Tuple[float, float, float, float]] = None

    def _fetch(self, url: str, data: Optional[bytes], timeout: int) -> bytes:
        if self.requester is _request:
            return _request(url, data, timeout, self.user_agent)
        return self.requester(url, data, timeout)

    @staticmethod
    def _provider_error(provider: str, status: int, raw: bytes) -> DiscoveryError:
        return DiscoveryError("{} HTTP {}: {}".format(provider, status, _body_excerpt(raw)),
                              status=status)

    def geocode(self, city: str) -> Tuple[float, float, str]:
        if not city.strip():
            raise ValueError("City must not be empty")
        query = urllib.parse.urlencode({"q": city, "format": "jsonv2", "limit": 1})
        raw: Optional[bytes] = None
        last_error: Optional[BaseException] = None
        for attempt in range(3):
            _rate_limit_nominatim()
            try:
                raw = self._fetch(NOMINATIM_URL + "?" + query, None, 20)
                break
            except urllib.error.HTTPError as exc:
                try:
                    raw_body = exc.read(8_000_000)
                except (AttributeError, KeyError, OSError):
                    raw_body = b""
                last_error = self._provider_error("Nominatim", exc.code, raw_body)
                if exc.code not in (429, 502, 503, 504) or attempt == 2:
                    break
                self.sleeper(_retry_after(exc) if exc.code == 429 else _backoff(attempt, self.jitter))
            except (OSError, DiscoveryError) as exc:
                last_error = exc
                if attempt < 2:
                    delay = exc.retry_after if isinstance(exc, DiscoveryError) and exc.retry_after else _backoff(attempt, self.jitter)
                    self.sleeper(delay)
        if raw is None:
            raise DiscoveryError("Nominatim geocoding failed: {}".format(last_error))
        try:
            results = json.loads(raw.decode("utf-8"))
            if not isinstance(results, list):
                raise ValueError("expected a JSON array")
            if not results:
                raise DiscoveryError("Nominatim found no location for {!r}".format(city))
            item = results[0]
            if isinstance(item.get("boundingbox"), list) and len(item["boundingbox"]) == 4:
                south, north, west, east = (float(v) for v in item["boundingbox"])
                self._last_bbox = (south, west, north, east)
            return float(item["lat"]), float(item["lon"]), str(item.get("display_name", city))
        except (UnicodeError, ValueError, KeyError, TypeError) as exc:
            raise DiscoveryError("Nominatim HTTP 200 returned invalid JSON: {}".format(
                _body_excerpt(raw))) from exc

    @staticmethod
    def _bounded_bbox(lat: float, lon: float, radius_km: float,
                      nominatim_bbox: Optional[Tuple[float, float, float, float]]) -> Tuple[float, float, float, float]:
        if radius_km <= 0 or radius_km > 100:
            raise ValueError("Radius must be greater than 0 and no more than 100 km")
        lat_delta = radius_km / 111.0
        lon_delta = radius_km / max(1.0, 111.0 * abs(__import__("math").cos(__import__("math").radians(lat))))
        south, west, north, east = lat - lat_delta, lon - lon_delta, lat + lat_delta, lon + lon_delta
        if nominatim_bbox:
            ns, nw, nn, ne = nominatim_bbox
            south, west, north, east = max(south, ns), max(west, nw), min(north, nn), min(east, ne)
        if south >= north or west >= east:
            raise DiscoveryError("Nominatim returned a bounding box that does not cover the requested city center")
        return south, west, north, east

    @staticmethod
    def build_query(lat: float, lon: float, radius_km: float,
                    category: str, bbox: Optional[Tuple[float, float, float, float]] = None,
                    tag: Optional[Tuple[str, str]] = None) -> str:
        key = category.strip().lower().replace("-", "_").replace(" ", "_")
        if key not in CATEGORY_TAGS:
            raise ValueError("Unsupported category {!r}; choose from {}".format(
                category, ", ".join(sorted(CATEGORY_TAGS))))
        bounds = bbox or OSMDiscovery._bounded_bbox(lat, lon, radius_km, None)
        south, west, north, east = bounds
        tags = (tag,) if tag else CATEGORY_TAGS[key]
        selectors: List[str] = []
        for tag_name, value in tags:
            selectors.extend((
                'node({},{},{},{})["{}"="{}"]["name"][!"website"][!"contact:website"];'.format(
                    south, west, north, east, tag_name, value),
                'way({},{},{},{})["{}"="{}"]["name"][!"website"][!"contact:website"];'.format(
                    south, west, north, east, tag_name, value),
            ))
        return "[out:json][timeout:25];" + "".join(selectors) + "out center tags;"

    def _cache_path(self, query: str) -> Path:
        digest = hashlib.sha256(query.encode("utf-8")).hexdigest()
        return self.cache_dir / (digest + ".json")

    def _read_cache(self, query: str) -> Tuple[Optional[Dict[str, Any]], bool]:
        path = self._cache_path(query)
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            payload = cached["payload"]
            age = max(0.0, time.time() - float(cached["saved_at"]))
            if isinstance(payload, dict) and isinstance(payload.get("elements"), list):
                return payload, age >= 86400
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None, False

    def _write_cache(self, query: str, payload: Dict[str, Any]) -> None:
        path = self._cache_path(query)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"saved_at": time.time(), "payload": payload}),
                             encoding="utf-8")
        temporary.replace(path)

    def _overpass(self, query: str) -> Dict[str, Any]:
        cached, stale = self._read_cache(query)
        if cached is not None and not stale:
            return cached
        body = urllib.parse.urlencode({"data": query}).encode("utf-8")
        errors: List[str] = []
        now = time.monotonic()
        available = [m for m in self.mirrors if _mirror_cooldowns.get(m, 0.0) <= now]
        available.extend(m for m in self.mirrors if m not in available)
        for mirror in available:
            if _mirror_cooldowns.get(mirror, 0.0) > time.monotonic():
                continue
            failed = False
            for attempt in range(3):
                try:
                    raw = self._fetch(mirror, body, 60)
                    if not raw.strip().startswith(b"{"):
                        raise DiscoveryError("{} HTTP 200: {}".format(mirror, _body_excerpt(raw)))
                    try:
                        payload = json.loads(raw.decode("utf-8"))
                    except (UnicodeError, ValueError) as exc:
                        raise DiscoveryError("{} HTTP 200: {}".format(mirror, _body_excerpt(raw))) from exc
                    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
                        raise DiscoveryError("{} HTTP 200: {}".format(mirror, _body_excerpt(raw)))
                    if "remark" in payload and re.search(r"runtime error|timed out", str(payload["remark"]), re.I):
                        raise DiscoveryError("{} HTTP 200: {}".format(mirror, _body_excerpt(raw)))
                    self._write_cache(query, payload)
                    return payload
                except urllib.error.HTTPError as exc:
                    raw_error = exc.read(8_000_000)
                    detail = "{} HTTP {}: {}".format(mirror, exc.code, _body_excerpt(raw_error))
                    errors.append(detail)
                    retryable = exc.code in (429, 502, 503, 504)
                    if not retryable or attempt == 2:
                        failed = True
                        break
                    self.sleeper(_retry_after(exc) if exc.code == 429 else _backoff(attempt, self.jitter))
                except (OSError, DiscoveryError) as exc:
                    detail = str(exc)
                    if mirror not in detail:
                        detail = "{} HTTP ?: {}".format(mirror, detail)
                    errors.append(detail)
                    retryable = isinstance(exc, OSError) or bool(
                        re.search(r"runtime error|timed out|HTTP 200:|HTTP 429|HTTP 502|HTTP 503|HTTP 504", detail, re.I))
                    if not retryable or attempt == 2:
                        failed = True
                        break
                    delay = exc.retry_after if isinstance(exc, DiscoveryError) and exc.retry_after else _backoff(attempt, self.jitter)
                    self.sleeper(delay)
            if failed:
                _mirror_cooldowns[mirror] = time.monotonic() + self.cooldown_seconds
        if cached is not None:
            print("Notice: all Overpass mirrors failed; using stale cached discovery data.", file=sys.stderr)
            return cached
        raise DiscoveryError("All Overpass mirrors failed: " + "; ".join(errors[-12:]))

    @staticmethod
    def _address(tags: Dict[str, str], city: str) -> str:
        full = tags.get("addr:full", "")
        if full:
            return full
        parts = [tags.get("addr:housenumber", ""), tags.get("addr:street", ""),
                 tags.get("addr:suburb", ""), tags.get("addr:city", "") or city,
                 tags.get("addr:postcode", "")]
        return ", ".join(part for part in parts if part)

    def discover(self, city: str, category: str, radius_km: float = 8.0,
                 limit: int = 300) -> List[Dict[str, str]]:
        if limit < 1:
            raise ValueError("Limit must be at least 1")
        lat, lon, _display = self.geocode(city)
        bbox = self._bounded_bbox(lat, lon, radius_km, self._last_bbox)
        elements: List[dict] = []
        for tag in CATEGORY_TAGS.get(category.strip().lower().replace("-", "_").replace(" ", "_"), ()):
            query = self.build_query(lat, lon, radius_km, category, bbox, tag)
            payload = self._overpass(query)
            elements.extend(payload["elements"])
            if len(elements) >= limit:
                elements = elements[:limit]
                break
        leads: List[Dict[str, str]] = []
        seen: List[Tuple[str, str, float, float]] = []
        for element in elements:
            tags = element.get("tags") or {}
            if tags.get("website") or tags.get("contact:website") or not tags.get("name"):
                continue
            center = element.get("center", element)
            elat, elon = center.get("lat"), center.get("lon")
            if elat is None or elon is None:
                continue
            address = self._address(tags, city)
            normalized_name = _normal(tags["name"])
            phone = re.sub(r"\D", "", tags.get("phone", tags.get("contact:phone", "")))
            latitude, longitude = float(elat), float(elon)
            duplicate = False
            for previous_name, previous_phone, previous_lat, previous_lon in seen:
                if previous_name != normalized_name:
                    continue
                phone_matches = bool(phone and previous_phone and phone == previous_phone)
                lat1, lat2 = math.radians(latitude), math.radians(previous_lat)
                delta_lat = lat2 - lat1
                delta_lon = math.radians(previous_lon - longitude)
                haversine = (math.sin(delta_lat / 2) ** 2
                             + math.cos(lat1) * math.cos(lat2) * math.sin(delta_lon / 2) ** 2)
                distance_m = 6_371_000 * 2 * math.asin(min(1.0, math.sqrt(haversine)))
                if phone_matches or distance_m < 25.0:
                    duplicate = True
                    break
            if duplicate:
                continue
            seen.append((normalized_name, phone, latitude, longitude))
            leads.append({
                "name": tags["name"], "website": "",
                "phone": tags.get("phone", tags.get("contact:phone", "")),
                "email": tags.get("email", tags.get("contact:email", "")),
                "city": tags.get("addr:city", city), "address": address,
                "category": tags.get("amenity", tags.get("shop", tags.get("office",
                            tags.get("leisure", tags.get("craft", category))))),
                "rating": "", "reviews": "",
                "maps_url": "https://www.openstreetmap.org/?mlat={}&mlon={}#map=18/{}/{}".format(
                    elat, elon, elat, elon),
                "latitude": str(elat), "longitude": str(elon),
            })
            if len(leads) >= limit:
                break
        return leads


def doctor_network_checks(mirrors: Sequence[str] = OVERPASS_MIRRORS) -> List[Tuple[str, Optional[int], float, str]]:
    """Perform small real reachability checks without parsing or storing lead data."""
    checks: List[Tuple[str, Optional[int], float, str]] = []
    _rate_limit_nominatim()
    targets: List[Tuple[str, Optional[bytes]]] = [(NOMINATIM_URL + "?" + urllib.parse.urlencode(
        {"q": "Hyderabad", "format": "jsonv2", "limit": 1}), None)]
    query = "[out:json][timeout:5];node(0,0,0,0);out;"
    body = urllib.parse.urlencode({"data": query}).encode("utf-8")
    targets.extend((mirror, body) for mirror in mirrors)
    for url, data in targets:
        started = time.monotonic()
        status: Optional[int] = None
        message = "reachable"
        try:
            raw = _request(url, data, 12, USER_AGENT)
            status = 200
            if not raw.strip():
                message = "HTTP 200, empty response"
        except DiscoveryError as exc:
            status = exc.status
            message = str(exc)
        except OSError as exc:
            message = str(exc)
        checks.append((url, status, (time.monotonic() - started) * 1000.0, message))
    return checks


def discover_osm(city: str, category: str, radius_km: float = 8.0,
                 limit: int = 300, mirrors: Sequence[str] = OVERPASS_MIRRORS,
                 cache_dir: Optional[str] = None) -> List[Dict[str, str]]:
    return OSMDiscovery(mirrors=mirrors, cache_dir=cache_dir).discover(
        city, category, radius_km, limit)
