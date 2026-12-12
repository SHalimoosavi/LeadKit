"""Local end-to-end discovery, audit, demo and pitch orchestration."""
from __future__ import annotations
import csv
import json
import sys
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .auditor import AuditCache, SafeAuditor, audit_lead, pagespeed_insights
from .csvio import write_leads
from .demos import generate_demos
from .discovery import discover_osm
from .outreach import prepare_pitches, walk_pitches, write_pitches
from .providers.google_places import discover_google_places
from .suppression import filter_suppressed, load_suppression


def _write_audit(prefix: Path, rows: list) -> None:
    prefix.parent.mkdir(parents=True, exist_ok=True)
    prefix.with_suffix(".json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    columns = ("score", "status", "name", "phone", "email", "city", "category",
               "rating", "reviews", "website", "host", "issues")
    with prefix.with_suffix(".csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        for row in rows:
            output = []
            for key in columns:
                value = "|".join(row.get(key, [])) if key == "issues" else str(row.get(key, "") or "")
                if value.startswith(("=", "+", "-", "@", "\t", "\r")):
                    value = "'" + value
                output.append(value)
            writer.writerow(output)


def run_pipeline(
    city: str,
    category: str,
    sender: str,
    brand: str,
    radius_km: float = 15.0,
    provider: str = "osm",
    api_key: str = "",
    country_code: str = "91",
    theme: str = "generic",
    language: str = "en",
    output_dir: str = "leadkit-output",
    min_demo_score: int = 80,
    min_pitch_score: int = 40,
    timeout: int = 12,
    cache_ttl_days: int = 7,
    allow_local: bool = False,
    weights: Optional[Mapping[str, int]] = None,
    daily_cap: int = 30,
    cooldown_days: int = 30,
    state_path: str = "outreach-state.json",
    demo_base: str = "",
    pagespeed_key: str = "",
    walk: bool = False,
) -> Dict[str, Any]:
    """Run each local pipeline stage; all writes remain under output_dir except walk state."""
    if not city.strip() or not category.strip():
        raise ValueError("run requires both city and category")
    if not sender.strip() or not brand.strip():
        raise ValueError("run requires both sender and brand")
    if provider == "osm":
        discovered = discover_osm(city, category, radius_km)
    elif provider == "google-places":
        discovered = discover_google_places(city, category, radius_km, api_key)
    else:
        raise ValueError("Unknown discovery provider: {}".format(provider))
    suppressed = load_suppression()
    leads = filter_suppressed(discovered, suppressed)
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    write_leads(str(target / "leads.csv"), leads)
    print("Discovery: {} leads after suppression.".format(len(leads)), file=sys.stderr)

    auditor = SafeAuditor(timeout=timeout, allow_local=allow_local)
    cache = AuditCache(str(target / "audit-cache.sqlite3"), ttl_days=cache_ttl_days)
    audited = []
    for index, lead in enumerate(leads, 1):
        result = audit_lead(lead, auditor, cache, weights)
        if pagespeed_key and result.get("status") == "live":
            try:
                result.setdefault("details", {})["pagespeed"] = pagespeed_insights(
                    str(lead.get("website", "")), pagespeed_key)
            except (OSError, ValueError) as exc:
                result.setdefault("details", {})["pagespeed_error"] = str(exc)
        audited.append(result)
        print("Audit: {}/{} {}".format(index, len(leads), lead.get("name", "unnamed")),
              file=sys.stderr)
    audited.sort(key=lambda row: int(row.get("score", 0)), reverse=True)
    _write_audit(target / "audit", audited)

    demo_count = generate_demos(audited, brand, theme, str(target / "demos"),
                                country_code=country_code, min_score=min_demo_score)
    pitches = prepare_pitches(audited, sender, brand, language, country_code,
                              demo_base=demo_base, min_score=min_pitch_score,
                              suppressed=suppressed)
    pitch_count = write_pitches(str(target / "pitches.csv"), pitches)
    confirmed = 0
    if walk:
        confirmed = walk_pitches(pitches, state_path, daily_cap, cooldown_days)
    return {
        "discovered": len(discovered),
        "suppressed": len(discovered) - len(leads),
        "audited": len(audited),
        "demos": demo_count,
        "pitches": pitch_count,
        "confirmed_sends": confirmed,
        "output_dir": str(target),
    }
