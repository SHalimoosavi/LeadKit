"""Free OpenStreetMap discovery via Nominatim and Overpass."""
from __future__ import annotations
import json
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from threading import Lock
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

USER_AGENT = "LeadKit/0.2 (+https://github.com/SHalimoosavi/LeadKit)"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OVERPASS_MIRRORS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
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


class DiscoveryError(RuntimeError):
    """Raised when a discovery provider cannot return usable results."""

    def __init__(self, message: str, status: Optional[int] = None,
                 retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def _request(url: str, data: Optional[bytes], timeout: int, user_agent: str = USER_AGENT) -> bytes:
    request = urllib.request.Request(url, data=data, headers={
        "User-Agent": user_agent,
        "Accept": "application/json",
        "Content-Type": "application/x-www-form-urlencoded" if data else "application/json",
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read(8_000_000)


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
        try:
            parsed = email.utils.parsedate_to_datetime(value)
            return min(60.0, max(1.0, parsed.timestamp() - time.time()))
        except (TypeError, ValueError, OverflowError):
            return 2.0


class OSMDiscovery:
    def __init__(
        self,
        user_agent: str = USER_AGENT,
        mirrors: Sequence[str] = OVERPASS_MIRRORS,
        requester: Callable[[str, Optional[bytes], int], bytes] = _request,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        if not user_agent.strip() or "LeadKit" not in user_agent:
            raise ValueError("A descriptive LeadKit User-Agent is required")
        self.user_agent = user_agent
        self.mirrors = tuple(mirrors)
        self.requester = requester
        self.sleeper = sleeper

    def _fetch(self, url: str, data: Optional[bytes], timeout: int) -> bytes:
        if self.requester is _request:
            return _request(url, data, timeout, self.user_agent)
        return self.requester(url, data, timeout)

    def geocode(self, city: str) -> Tuple[float, float, str]:
        if not city.strip():
            raise ValueError("City must not be empty")
        self._last_bbox = None
        query = urllib.parse.urlencode({"q": city, "format": "jsonv2", "limit": 1})
        raw: Optional[bytes] = None
        last_error: Optional[BaseException] = None
        for attempt in range(3):
            _rate_limit_nominatim()
            try:
                raw = self._fetch(NOMINATIM_URL + "?" + query, None, 20)
                break
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    break
                self.sleeper(_retry_after(exc) if exc.code == 429 else 2 ** attempt)
            except OSError as exc:
                last_error = exc
                if attempt < 2:
                    self.sleeper(2 ** attempt)
        if raw is None:
            raise DiscoveryError("Nominatim geocoding failed: {}".format(last_error))
        try:
            results = json.loads(raw.decode("utf-8"))
            if not results:
                raise DiscoveryError("Nominatim found no location for {!r}".format(city))
            item = results[0]
            return float(item["lat"]), float(item["lon"]), str(item.get("display_name", city))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            if isinstance(exc, DiscoveryError):
                raise
            raise DiscoveryError("Nominatim geocoding failed: {}".format(exc)) from exc

    @staticmethod
    def build_query(lat: float, lon: float, radius_km: float,
                    category: str) -> str:
        if radius_km <= 0 or radius_km > 100:
            raise ValueError("Radius must be greater than 0 and no more than 100 km")
        key = category.strip().lower().replace("-", "_").replace(" ", "_")
        if key not in CATEGORY_TAGS:
            raise ValueError("Unsupported category {!r}; choose from {}".format(
                category, ", ".join(sorted(CATEGORY_TAGS))))
        radius = int(radius_km * 1000)
        selectors: List[str] = []
        for tag, value in CATEGORY_TAGS[key]:
            selectors.extend((
                'node(around:{},{},{})["{}"="{}"]["name"][!"website"][!"contact:website"];'.format(
                    radius, lat, lon, tag, value),
                'way(around:{},{},{})["{}"="{}"]["name"][!"website"][!"contact:website"];'.format(
                    radius, lat, lon, tag, value),
            ))
        return "[out:json][timeout:45];(" + "".join(selectors) + ");out center tags;"

    def _overpass(self, query: str) -> Dict[str, Any]:
        body = urllib.parse.urlencode({"data": query}).encode("utf-8")
        errors = []
        for mirror in self.mirrors:
            for attempt in range(3):
                try:
                    raw = self._fetch(mirror, body, 60)
                    payload = json.loads(raw.decode("utf-8"))
                    if not isinstance(payload, dict) or not isinstance(payload.get("elements"), list):
                        raise DiscoveryError("Overpass returned an unexpected response")
                    return payload
                except urllib.error.HTTPError as exc:
                    errors.append("{}: HTTP {}".format(mirror, exc.code))
                    if exc.code not in (429, 500, 502, 503, 504):
                        break
                    self.sleeper(_retry_after(exc) if exc.code == 429 else 2 ** attempt)
                except (OSError, ValueError, UnicodeError, DiscoveryError) as exc:
                    errors.append("{}: {}".format(mirror, exc))
                    if attempt < 2:
                        self.sleeper(2 ** attempt)
        raise DiscoveryError("All Overpass mirrors failed: " + "; ".join(errors[-6:]))

    @staticmethod
    def _address(tags: Dict[str, str], city: str) -> str:
        full = tags.get("addr:full", "")
        if full:
            return full
        parts = [tags.get("addr:housenumber", ""), tags.get("addr:street", ""),
                 tags.get("addr:suburb", ""), tags.get("addr:city", "") or city,
                 tags.get("addr:postcode", "")]
        return ", ".join(part for part in parts if part)

    def discover(self, city: str, category: str, radius_km: float = 15.0) -> List[Dict[str, str]]:
        lat, lon, display = self.geocode(city)
        payload = self._overpass(self.build_query(lat, lon, radius_km, category))
        leads: List[Dict[str, str]] = []
        seen: set[tuple[str, str, tuple[object, ...]]] = set()
        for element in payload["elements"]:
            tags = element.get("tags") or {}
            if tags.get("website") or tags.get("contact:website") or not tags.get("name"):
                continue
            center = element.get("center", element)
            elat, elon = center.get("lat"), center.get("lon")
            if elat is None or elon is None:
                continue
            address = self._address(tags, city)
            normalized_name = unicodedata.normalize("NFKC", tags["name"]).casefold()
            normalized_name = " ".join(re.sub(r"[^\w]+", " ", normalized_name).split())
            phone = re.sub(r"\D", "", tags.get("phone", tags.get("contact:phone", "")))
            normalized_address = unicodedata.normalize("NFKC", address).casefold()
            normalized_address = " ".join(re.sub(r"[^\w]+", " ", normalized_address).split())
            # OSM address tags often contain only the city, which is not
            # specific enough to distinguish separate branches. Prefer the
            # mapped coordinates when present; use normalized address only
            # for records without coordinates.
            location_key: tuple[object, ...]
            if elat is not None and elon is not None:
                location_key = ("coords", round(float(elat), 4), round(float(elon), 4))
            else:
                location_key = ("address", normalized_address)
            key = (normalized_name, phone, location_key)
            if key in seen:
                continue
            seen.add(key)
            leads.append({
                "name": tags["name"], "website": "",
                "phone": tags.get("phone", tags.get("contact:phone", "")),
                "email": tags.get("email", tags.get("contact:email", "")),
                "city": tags.get("addr:city", city),
                "address": address,
                "category": tags.get("amenity", tags.get("shop", tags.get("office",
                            tags.get("leisure", tags.get("craft", category))))),
                "rating": "", "reviews": "",
                "maps_url": "https://www.openstreetmap.org/?mlat={}&mlon={}#map=18/{}/{}".format(
                    elat, elon, elat, elon),
                "latitude": str(elat), "longitude": str(elon),
            })
        return leads


def doctor_network_checks(mirrors: Sequence[str] = OVERPASS_MIRRORS) -> List[Tuple[str, Optional[int], float, str]]:
    """Perform small real reachability checks without parsing or storing lead data."""
    checks: List[Tuple[str, Optional[int], float, str]] = []
    _rate_limit_nominatim()
    targets = [(NOMINATIM_URL + "?" + urllib.parse.urlencode(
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


def discover_osm(city: str, category: str, radius_km: float = 15.0) -> List[Dict[str, str]]:
    return OSMDiscovery().discover(city, category, radius_km)
