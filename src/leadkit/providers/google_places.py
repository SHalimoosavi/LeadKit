"""Explicit opt-in Google Places provider; requires the user's own API key."""
from __future__ import annotations
import json
import urllib.request
from typing import Any, Dict, List

ENDPOINT = "https://places.googleapis.com/v1/places:searchText"


def discover_google_places(city: str, category: str, radius_km: float, api_key: str) -> List[Dict[str, str]]:
    if not api_key:
        raise ValueError("Google Places requires --api-key or GOOGLE_PLACES_API_KEY")
    body = json.dumps({"textQuery": "{} in {}".format(category, city),
                       "pageSize": 20}).encode("utf-8")
    request = urllib.request.Request(ENDPOINT, data=body, headers={
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": "places.displayName,places.websiteUri,places.nationalPhoneNumber,"
                            "places.formattedAddress,places.location,places.types",
        "User-Agent": "LeadKit/0.2 (+https://github.com/SHalimoosavi/LeadKit)",
    })
    with urllib.request.urlopen(request, timeout=30) as response:
        data = json.loads(response.read(2_000_000).decode("utf-8"))
    leads = []
    for place in data.get("places", []):
        if place.get("websiteUri"):
            continue
        location = place.get("location", {})
        display = place.get("displayName", {})
        leads.append({
            "name": display.get("text", ""),
            "website": "",
            "phone": place.get("nationalPhoneNumber", ""),
            "email": "",
            "city": city,
            "address": place.get("formattedAddress", ""),
            "category": category,
            "rating": "",
            "reviews": "",
            "maps_url": "",
            "latitude": str(location.get("latitude", "")),
            "longitude": str(location.get("longitude", "")),
        })
    return [lead for lead in leads if lead["name"]]
