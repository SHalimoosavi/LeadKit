from pathlib import Path

from leadkit.config import load_config


def test_every_registered_source_has_terms_rate_auth_and_legal_status():
    root = Path(__file__).resolve().parents[1] / "sources"
    manifests = sorted(root.glob("*/source.toml"))
    assert len(manifests) >= 12
    for manifest in manifests:
        data = load_config(str(manifest))
        assert data.get("name")
        assert data.get("terms_url", "").startswith("https://")
        assert data.get("rate_limit")
        assert isinstance(data.get("auth_required"), bool)
        assert data.get("legal_status")
