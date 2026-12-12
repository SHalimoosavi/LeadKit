import json
from pathlib import Path


APP = Path(__file__).resolve().parents[1] / "src" / "leadkit" / "app"


def test_dashboard_assets_are_packaged_and_have_strict_csp():
    required = ["index.html", "app.js", "styles.css", "manifest.webmanifest", "sw.js", "icon.svg"]
    for name in required:
        assert (APP / name).is_file()
    html = (APP / "index.html").read_text(encoding="utf-8")
    assert '<html lang="en">' in html
    assert 'name="viewport"' in html
    assert "default-src 'self'" in html
    assert "script-src 'self'" in html
    assert "style-src 'self'" in html
    assert "unsafe-inline" not in html
    assert 'src="/app/app.js"' in html
    assert 'href="/app/styles.css"' in html


def test_dashboard_uses_safe_dom_apis_and_no_external_assets():
    script = (APP / "app.js").read_text(encoding="utf-8")
    html = (APP / "index.html").read_text(encoding="utf-8")
    css = (APP / "styles.css").read_text(encoding="utf-8")
    assert "textContent" in script
    assert "createElement(" in script
    assert "innerHTML" not in script
    assert "eval(" not in script
    assert "https://wa.me/" in script
    assert "https://fonts." not in css
    assert "@import" not in css
    assert "src=\"https://" not in html
    assert "prefers-reduced-motion" in css
    assert ':root[data-theme="dark"]' in css


def test_dashboard_manifest_and_service_worker_cache_only_app_assets():
    manifest = json.loads((APP / "manifest.webmanifest").read_text(encoding="utf-8"))
    worker = (APP / "sw.js").read_text(encoding="utf-8")
    assert manifest["start_url"] == "/app/"
    assert manifest["scope"] == "/app/"
    assert manifest["display"] == "standalone"
    assert manifest["theme_color"] == "#0E8A7D"
    assert "/app/app.js" in worker
    assert "/api/" not in worker
