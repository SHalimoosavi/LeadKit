from pathlib import Path

from leadkit.source_registry import load_source_registry


def test_every_registered_source_has_terms_rate_auth_and_legal_status():
    root = Path(__file__).resolve().parents[1] / "src" / "leadkit" / "sources"
    manifests = sorted(root.glob("*/source.toml"))
    registry = load_source_registry()
    assert len(manifests) >= 12
    assert len(registry) == len(manifests)
    for slug, data in registry.items():
        assert data.get("name")
        assert data.get("terms_url", "").startswith("https://")
        assert data.get("rate_limit")
        assert isinstance(data.get("auth_required"), bool)
        assert isinstance(data.get("enabled_by_default"), bool)
        assert data.get("legal_status")
