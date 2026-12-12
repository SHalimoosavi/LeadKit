"""Self-contained, accessible niche demo-page generation."""
from __future__ import annotations
import html
import os
import re
from pathlib import Path
from typing import Dict, Iterable, Mapping, Tuple
from urllib.parse import quote, urlparse

THEMES: Dict[str, Tuple[str, str, str]] = {
    "clinic": ("Healthcare", "Care that puts people first.",
               "Appointments | Preventive care | Patient support"),
    "restaurant": ("Restaurant", "Good food. Warm hospitality.",
                   "Our menu | Fresh ingredients | Easy reservations"),
    "salon": ("Salon", "A little time for yourself.",
              "Hair styling | Beauty care | Personal appointments"),
    "gym": ("Fitness", "Build strength at your own pace.",
            "Personal training | Fitness plans | Member support"),
    "coaching": ("Learning", "Clear guidance. Confident progress.",
                "Expert tutors | Small batches | Student support"),
    "generic": ("Local business", "Local service. Personal attention.",
                "Our services | Helpful people | Easy contact"),
}
PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex,nofollow">
<meta name="googlebot" content="noindex,nofollow">
<title>{title}</title>
<meta name="description" content="{description}">
<style>
:root{{--bg:#f7f8f6;--fg:#17211c;--muted:#52635a;--surface:#fff;--accent:#176b4b;--line:#dce5df}}
@media(prefers-color-scheme:dark){{:root{{--bg:#101713;--fg:#edf4ef;--muted:#b0c0b6;--surface:#19231d;--accent:#66d5a1;--line:#34463b}}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--fg);font:16px/1.6 system-ui,sans-serif}}
a{{color:var(--accent)}}main{{max-width:760px;margin:auto;padding:clamp(20px,5vw,48px)}}
header{{padding:24px 0 34px;border-bottom:1px solid var(--line)}}.eyebrow{{font-size:.8rem;letter-spacing:.12em;text-transform:uppercase;color:var(--muted)}}
h1{{font-size:clamp(2rem,7vw,3.6rem);line-height:1.08;margin:.35em 0}}h2{{font-size:1.25rem}}
p{{color:var(--muted)}}.panel{{background:var(--surface);border:1px solid var(--line);border-radius:18px;padding:22px;margin:22px 0}}
.actions{{display:flex;flex-wrap:wrap;gap:12px;margin-top:24px}}.button{{display:inline-block;padding:12px 18px;border-radius:10px;background:var(--accent);color:#fff;text-decoration:none;font-weight:650}}
.button.secondary{{background:transparent;color:var(--accent);border:1px solid var(--accent)}}
footer{{border-top:1px solid var(--line);padding-top:18px;margin-top:32px;color:var(--muted);font-size:.85rem}}
:focus-visible{{outline:3px solid currentColor;outline-offset:3px}}
</style>
</head>
<body><main>
<header><div class="eyebrow">{category} · {city}</div><h1>{name}</h1>
<p>{tagline}</p><div class="actions">{call_link}{wa_link}</div></header>
<section class="panel" aria-labelledby="services"><h2 id="services">How we can help</h2><p>{services}</p></section>
<section class="panel" aria-labelledby="visit"><h2 id="visit">Visit or contact us</h2>
<p>{address}</p>{map_link}{rating}</section>
<footer>Concept preview prepared by {brand}. This is a design demonstration, not a live business website.</footer>
</main></body></html>
"""


def normalize_phone(phone: str, country_code: str = "91") -> str:
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 10:
        return country_code + digits
    if len(digits) == 11 and digits.startswith("0"):
        return country_code + digits[1:]
    return digits if 11 <= len(digits) <= 15 else ""


def slug(name: str, phone: str = "") -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.casefold()).strip("-")[:48] or "local-business"
    digits = re.sub(r"\D", "", phone or "")
    return base + ("-" + digits[-4:] if digits else "")


def _safe_map_link(url: str) -> str:
    parsed = urlparse(url or "")
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return ""
    return '<p><a href="{}" rel="noopener noreferrer">Open map</a></p>'.format(
        html.escape(url, quote=True))


def render_demo(lead: Mapping[str, object], brand: str = "LeadKit",
                theme: str = "generic", country_code: str = "91") -> str:
    if theme not in THEMES:
        raise ValueError("Unknown demo theme: {}".format(theme))
    category, tagline, services = THEMES[theme]
    name = html.escape(str(lead.get("name", "Local business")))
    city = html.escape(str(lead.get("city", ""))
    )
    address = html.escape(str(lead.get("address", "Contact us for directions")))
    number = normalize_phone(str(lead.get("phone", "")), country_code)
    call_link = ('<a class="button" href="tel:+{}">Call us</a>'.format(number)
                 if number else "")
    message = quote("Hello {}, I would like to know more.".format(str(lead.get("name", ""))))
    wa_link = ('<a class="button secondary" href="https://wa.me/{}?text={}" '
               'rel="noopener noreferrer">WhatsApp</a>'.format(number, message) if number else "")
    map_link = _safe_map_link(str(lead.get("maps_url", "")))
    rating = ""
    if lead.get("rating"):
        rating = "<p>Listing rating: {}</p>".format(html.escape(str(lead["rating"])))
    return PAGE.format(
        title=html.escape("{} | {}".format(name, category), quote=True),
        description=html.escape("{} — {}".format(name, tagline), quote=True),
        category=html.escape(category), city=city, name=name,
        tagline=html.escape(tagline), services=html.escape(services),
        call_link=call_link, wa_link=wa_link, address=address,
        map_link=map_link, rating=rating, brand=html.escape(brand),
    )


def generate_demos(leads: Iterable[Mapping[str, object]], brand: str = "LeadKit",
                   theme: str = "generic", output_dir: str = "demos",
                   country_code: str = "91", min_score: int = 80) -> int:
    target = Path(output_dir)
    target.mkdir(parents=True, exist_ok=True)
    count = 0
    for lead in leads:
        if str(lead.get("status", "")) == "live" or int(lead.get("score", 0)) < min_score:
            continue
        filename = slug(str(lead.get("name", "")), str(lead.get("phone", ""))) + ".html"
        (target / filename).write_text(
            render_demo(lead, brand, theme, country_code), encoding="utf-8")
        count += 1
    return count
