#!/usr/bin/env python3
"""demo.py - audit.json -> one static preview page per lead without a real site.

Python 3.8+, stdlib only. Output: demos/<slug>.html (self-contained, mobile-first).
Host the folder free (GitHub Pages, Cloudflare Pages, Netlify) and pass the
public URL to pitch.py via --demo-base.

Usage:
  python demo.py audit.json --brand "Sayanjali Nexus" [--min-score 80]
"""
import argparse
import json
import os
import re
from html import escape
from urllib.parse import quote

PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="robots" content="noindex">
<title>{name} - {category}</title>
<meta name="description" content="{name} - {category} in {city}. Call or WhatsApp us.">
<style>
:root{{--bg:#fff;--fg:#14202b;--mut:#5b6b7a;--ac:#0b6e4f;--card:#f3f6f8}}
@media(prefers-color-scheme:dark){{:root{{--bg:#10161c;--fg:#e8eef3;--mut:#9aabb9;--ac:#3fbf8f;--card:#18212a}}}}
*{{box-sizing:border-box}}body{{margin:0;font:16px/1.5 system-ui,sans-serif;background:var(--bg);color:var(--fg)}}
main{{max-width:560px;margin:0 auto;padding:24px 18px 60px}}
.tag{{color:var(--mut);text-transform:uppercase;letter-spacing:.08em;font-size:12px}}
h1{{font-size:30px;margin:6px 0 4px}}.card{{background:var(--card);border-radius:14px;padding:16px;margin:18px 0}}
.btns{{display:flex;gap:10px;flex-wrap:wrap;margin:18px 0}}
a.b{{flex:1;min-width:150px;text-align:center;padding:14px;border-radius:12px;font-weight:600;text-decoration:none;
background:var(--ac);color:#fff}}a.b.o{{background:transparent;color:var(--ac);border:2px solid var(--ac)}}
small{{color:var(--mut)}}
</style></head><body><main>
<div class="tag">{category}{city_tag}</div>
<h1>{name}</h1>
{rating}
<div class="btns">{call}{wa}</div>
<div class="card"><strong>Find us</strong><br>{address}<br>{maps}</div>
<small>Free design preview by {brand}. Not a live website.</small>
</main></body></html>
"""


def norm_phone(p, cc):
    d = re.sub(r"\D", "", p or "")
    if len(d) == 10:
        return cc + d
    if len(d) == 11 and d.startswith("0"):
        return cc + d[1:]
    return d if len(d) >= 11 else ""


def slug(name, phone=""):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "lead"
    d = re.sub(r"\D", "", phone or "")
    return base + ("-" + d[-4:] if d else "")


def render(l, brand, cc):
    e = escape
    num = norm_phone(l["phone"], cc)
    rating = ""
    if l.get("rating"):
        rev = f" from {e(l['reviews'])} reviews" if l.get("reviews") else ""
        rating = f"<p>&#9733; {e(l['rating'])} on Google{rev}</p>"
    call = f'<a class="b" href="tel:+{num}">Call now</a>' if num else ""
    wa_text = quote(f"Hi {l['name']}, I found you online and have a question.")
    wa = (f'<a class="b o" href="https://wa.me/{num}?text={wa_text}">WhatsApp</a>'
          if num else "")
    maps = (f'<a href="{e(l["maps_url"])}">Open in Google Maps</a>'
            if l.get("maps_url", "").startswith("http") else "")
    return PAGE.format(
        name=e(l["name"]), category=e(l["category"] or "Local business"),
        city=e(l["city"] or "your area"),
        city_tag=f" &middot; {e(l['city'])}" if l["city"] else "",
        rating=rating, call=call, wa=wa,
        address=e(l["address"] or ""), maps=maps, brand=e(brand))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit_json")
    ap.add_argument("--brand", required=True)
    ap.add_argument("--cc", default="91")
    ap.add_argument("--min-score", type=int, default=80)
    ap.add_argument("--out", default="demos")
    a = ap.parse_args()

    os.makedirs(a.out, exist_ok=True)
    n = 0
    for l in json.load(open(a.audit_json, encoding="utf-8")):
        if l["status"] == "live" or l["score"] < a.min_score:
            continue
        path = os.path.join(a.out, slug(l["name"], l["phone"]) + ".html")
        with open(path, "w", encoding="utf-8") as f:
            f.write(render(l, a.brand, a.cc))
        n += 1
    print(f"{n} demo pages -> {a.out}/")


if __name__ == "__main__":
    main()
