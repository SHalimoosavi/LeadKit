"""Load source eligibility metadata shipped with the LeadKit package."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict

from .config import load_config

SOURCE_ROOT = Path(__file__).resolve().parent / "sources"
REQUIRED_FIELDS = ("name", "terms_url", "rate_limit", "auth_required",
                   "enabled_by_default", "legal_status")


def load_source_registry() -> Dict[str, Dict[str, Any]]:
    """Return validated source manifests bundled with the installed package."""
    registry: Dict[str, Dict[str, Any]] = {}
    if not SOURCE_ROOT.is_dir():
        raise RuntimeError("LeadKit source manifests are missing from this installation")
    for manifest in sorted(SOURCE_ROOT.glob("*/source.toml")):
        data = load_config(str(manifest))
        missing = [field for field in REQUIRED_FIELDS if field not in data]
        if missing:
            raise ValueError("{} is missing: {}".format(manifest, ", ".join(missing)))
        if not str(data["terms_url"]).startswith("https://"):
            raise ValueError("{} must declare an HTTPS terms URL".format(manifest))
        if not isinstance(data["auth_required"], bool) or not isinstance(
            data["enabled_by_default"], bool
        ):
            raise ValueError("{} has invalid auth/default flags".format(manifest))
        slug = "osm" if manifest.parent.name == "openstreetmap" else manifest.parent.name
        registry[slug] = data
    if not registry:
        raise RuntimeError("No LeadKit source manifests were packaged")
    return registry
