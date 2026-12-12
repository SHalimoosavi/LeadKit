from pathlib import Path

from leadkit.demos import generate_demos, render_demo


def test_demo_is_escaped_noindex_dark_mode_and_self_contained():
    html = render_demo({
        "name": '<script>alert("x")</script>',
        "city": "Warangal",
        "phone": "+91 00000 00001",
        "address": "<b>Unsafe</b>",
        "maps_url": "javascript:alert(1)",
        "status": "no_website",
    }, brand="Studio", theme="clinic")
    assert "<meta name=\"robots\" content=\"noindex,nofollow\">" in html
    assert "&lt;script&gt;" in html
    assert "<script>alert" not in html
    assert "&lt;b&gt;Unsafe&lt;/b&gt;" in html
    assert "javascript:alert" not in html
    assert "prefers-color-scheme:dark" in html
    assert "href=\"tel:+91+91 00000 00001\"" in html
    assert "<script" not in html


def test_generate_demos_skips_live_leads(tmp_path):
    rows = [
        {"name": "No Site", "phone": "+91 00000 00001", "score": 100, "status": "no_website"},
        {"name": "Live Site", "phone": "+91 00000 00002", "score": 70, "status": "live"},
    ]
    assert generate_demos(rows, output_dir=str(tmp_path), theme="restaurant") == 1
    pages = list(Path(tmp_path).glob("*.html"))
    assert len(pages) == 1
    assert "No Site" in pages[0].read_text(encoding="utf-8")
