"""CSV import/export helpers compatible with common business-lead exports."""
from __future__ import annotations
import csv
from pathlib import Path
from typing import Dict, Iterable, List, Mapping

ALIASES = {
    "name": ("title", "name", "business_name", "businessname"),
    "website": ("website", "web", "site", "domain"),
    "phone": ("phone", "phoneunformatted", "phone_number", "phonenumber"),
    "email": ("email", "emails/0", "emails_0", "email_1"),
    "city": ("city", "town"),
    "address": ("address", "street", "full_address", "formatted_address"),
    "category": ("categoryname", "category", "type", "main_category"),
    "rating": ("totalscore", "rating", "stars"),
    "reviews": ("reviewscount", "reviews", "user_ratings_total", "review_count"),
    "maps_url": ("url", "maps_url", "googleurl", "google_maps_url", "link"),
    "latitude": ("latitude", "lat"),
    "longitude": ("longitude", "lon", "lng"),
}
FIELDS = tuple(ALIASES)


def _safe_cell(value: object) -> object:
    """Neutralize spreadsheet formula prefixes in exported CSV cells."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def normalize_row(row: Mapping[str, object]) -> Dict[str, str]:
    lowered = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
    normalized: Dict[str, str] = {}
    for field, aliases in ALIASES.items():
        normalized[field] = next((lowered[a] for a in aliases if lowered.get(a)), "")
    return normalized


def read_leads(path: str) -> List[Dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8-sig") as stream:
        seen = set()
        leads = []
        for raw in csv.DictReader(stream):
            lead = normalize_row(raw)
            if not lead["name"]:
                continue
            key = (lead["name"].casefold(), "".join(c for c in lead["phone"] if c.isdigit()))
            if key not in seen:
                seen.add(key)
                leads.append(lead)
        return leads


def write_leads(path: str, leads: Iterable[Mapping[str, object]]) -> int:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with target.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS, extrasaction="ignore")
        writer.writeheader()
        for lead in leads:
            writer.writerow({field: _safe_cell(str(lead.get(field, "") or "")) for field in FIELDS})
            count += 1
    return count
