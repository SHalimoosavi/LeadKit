from pathlib import Path

from leadkit.source_registry import load_source_registry


def test_every_registered_source_has_terms_rate_auth_and_legal_status():
    repository = Path(__file__).resolve().parents[1]
    root = repository / "src" / "leadkit" / "sources"
    source_docs = repository / "sources"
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
        source_folder = "openstreetmap" if slug == "osm" else slug
        assert (source_docs / source_folder / "source.toml").read_text(encoding="utf-8") == (
            root / source_folder / "source.toml").read_text(encoding="utf-8")
