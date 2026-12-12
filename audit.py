#!/usr/bin/env python3
"""audit.py - Google Maps CSV -> website audit.

Python 3.8+, stdlib only. No pip, no native builds (Termux-safe).

Usage:
  python audit.py leads.csv -o audit --workers 6 --timeout 12 [--limit 50]

Outputs: audit.json (used by pitch.py/demo.py) and audit.csv (for review).
Score = opportunity (higher = better lead): 100 no website, 90 social-only,
80 free builder, 85 unreachable, else 0-80 from detected site issues.
"""
import argparse
import csv
import json
import re
import ssl
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser
from urllib.parse import urlparse

UA = ("Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Mobile Safari/537.36")

SOCIAL = ("facebook.com", "instagram.com", "linktr.ee", "wa.me", "youtube.com",
          "twitter.com", "x.com", "justdial.com", "indiamart.com", "sulekha.com",
          "booksy.com", "fresha.com", "practo.com", "zomato.com", "swiggy.com")
BUILDERS = ("wixsite.com", "weebly.com", "business.site", "blogspot.com",
            "wordpress.com", "godaddysites.com", "site123.me", "carrd.co",
            "webflow.io", "square.site", "mystrikingly.com")

# CSV header aliases, matched case-insensitively (Apify / Outscraper / manual).
ALIASES = {
    "name": ("title", "name", "business_name", "businessname"),
    "website": ("website", "web", "site", "domain"),
    "phone": ("phone", "phoneunformatted", "phone_number", "phonenumber"),
    "email": ("email", "emails/0", "emails_0", "email_1"),
    "city": ("city", "town"),
    "address": ("address", "street", "full_address"),
    "category": ("categoryname", "category", "type", "main_category"),
    "rating": ("totalscore", "rating", "stars"),
    "reviews": ("reviewscount", "reviews", "user_ratings_total", "review_count"),
    "maps_url": ("url", "maps_url", "googleurl", "google_maps_url", "link"),
}


def pick(row, key):
    for a in ALIASES[key]:
        v = (row.get(a) or "").strip()
        if v:
            return v
    return ""


class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self._in_title = "", False
        self.meta, self.links = {}, []
        self.h1 = self.imgs = self.imgs_noalt = 0
        self.jsonld = False
        self.generator = ""

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "title":
            self._in_title = True
        elif tag == "meta":
            k = (a.get("name") or a.get("property") or "").lower()
            if k:
                self.meta[k] = a.get("content", "")
            if k == "generator":
                self.generator = a.get("content", "")
        elif tag == "h1":
            self.h1 += 1
        elif tag == "a" and a.get("href"):
            self.links.append(a["href"])
        elif tag == "img":
            self.imgs += 1
            if not a.get("alt", "").strip():
                self.imgs_noalt += 1
        elif tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self.jsonld = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def classify(site):
    """-> (status, host). status in no_website|social_only|free_builder|live"""
    if not site:
        return "no_website", ""
    u = site if re.match(r"https?://", site, re.I) else "http://" + site
    host = re.sub(r"^www\.", "", urlparse(u).netloc.lower())
    if any(host == d or host.endswith("." + d) for d in SOCIAL):
        return "social_only", host
    if any(host == d or host.endswith("." + d) for d in BUILDERS):
        return "free_builder", host
    return "live", host


def _is_ssl_err(e):
    return (isinstance(e, ssl.SSLError)
            or isinstance(getattr(e, "reason", None), ssl.SSLError)
            or "CERTIFICATE" in str(e).upper())


def fetch(site, timeout):
    rest = re.sub(r"^https?://", "", site, flags=re.I)
    err, ssl_err = "", False
    for scheme, verify in (("https://", True), ("https://", False), ("http://", True)):
        if not verify and not ssl_err:
            continue  # only retry unverified when the failure was a cert problem
        ctx = ssl.create_default_context()
        if not verify:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        try:
            t = time.time()
            req = urllib.request.Request(scheme + rest, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as r:
                raw = r.read(600000)
                cs = r.headers.get_content_charset() or "utf-8"
                return {"ok": True, "final": r.geturl(), "secs": round(time.time() - t, 2),
                        "html": raw.decode(cs, "ignore"), "bytes": len(raw),
                        "ssl_bad": scheme == "https://" and not verify}
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {e}"[:120]
            if scheme == "https://" and verify:
                ssl_err = _is_ssl_err(e)
    return {"ok": False, "err": err}


def analyze(res):
    """-> (issues: list[(code, weight)], details: dict, reachable: bool)"""
    if not res["ok"]:
        return [("unreachable", 85)], {"err": res["err"]}, False
    html = res["html"]
    p = Page()
    try:
        p.feed(html)
    except Exception:  # noqa: BLE001 - malformed HTML is common
        pass
    issues, det = [], {"secs": res["secs"], "generator": p.generator}

    def add(code, w):
        issues.append((code, w))

    if res["final"].startswith("http://"):
        add("no_https", 15)
    if res["ssl_bad"]:
        add("bad_ssl", 20)
    if "viewport" not in p.meta:
        add("no_viewport", 20)
    if res["secs"] > 4:
        add("slow", 10)
    if len(p.title.strip()) < 10:
        add("weak_title", 5)
    if not p.meta.get("description", "").strip():
        add("no_meta_desc", 8)
    if p.h1 == 0:
        add("no_h1", 4)
    if not re.search(r"tel:|wa\.me|api\.whatsapp\.com|wa\.link",
                     " ".join(p.links), re.I):
        add("no_cta", 10)
    years = [int(y) for y in re.findall(
        r"(?:©|&copy;|copyright)[^0-9]{0,20}(?:\d{4}\s*[-–]\s*)?((?:19|20)\d\d)", html, re.I)]
    if years and max(years) <= time.localtime().tm_year - 3:
        det["year"] = max(years)
        add("stale_year", 15)
    if not p.jsonld:
        add("no_schema", 5)
    if "og:title" not in p.meta:
        add("no_og", 3)
    if p.imgs and p.imgs_noalt / p.imgs > 0.5:
        add("img_alt", 4)
    if res["bytes"] >= 600000:
        add("heavy", 5)
    issues.sort(key=lambda x: -x[1])
    return issues, det, True


def audit_lead(lead):
    status, host = classify(lead["website"])
    out = dict(lead, status=status, host=host, issues=[], details={})
    if status == "no_website":
        out["score"] = 100
    elif status == "social_only":
        out["score"] = 90
    elif status == "free_builder":
        out["score"] = 80
    else:
        issues, det, ok = analyze(fetch(lead["website"], lead["_timeout"]))
        if not ok:
            out["status"] = "unreachable"
        out["issues"] = [c for c, _ in issues]
        out["details"] = det
        out["score"] = min(85 if not ok else 80, sum(w for _, w in issues))
    out.pop("_timeout", None)
    return out


def load(path, timeout):
    seen, leads = set(), []
    with open(path, newline="", encoding="utf-8-sig") as f:
        for raw in csv.DictReader(f):
            row = {(k or "").lower().strip(): (v or "") for k, v in raw.items()}
            lead = {k: pick(row, k) for k in ALIASES}
            if not lead["name"]:
                continue
            key = (lead["name"].lower(), re.sub(r"\D", "", lead["phone"]))
            if key in seen:
                continue
            seen.add(key)
            lead["_timeout"] = timeout
            leads.append(lead)
    return leads


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv")
    ap.add_argument("-o", "--out", default="audit", help="output prefix")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--timeout", type=int, default=12)
    ap.add_argument("--limit", type=int, default=0, help="audit first N leads (0=all)")
    a = ap.parse_args()

    leads = load(a.csv, a.timeout)
    if a.limit:
        leads = leads[:a.limit]
    print(f"{len(leads)} unique leads", file=sys.stderr)

    results = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(audit_lead, l) for l in leads]
        for i, f in enumerate(as_completed(futs), 1):
            results.append(f.result())
            print(f"\r{i}/{len(leads)}", end="", file=sys.stderr)
    print(file=sys.stderr)

    results.sort(key=lambda r: -r["score"])
    with open(a.out + ".json", "w", encoding="utf-8") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)
    cols = ["score", "status", "name", "phone", "email", "city", "category",
            "rating", "reviews", "website", "issues"]
    with open(a.out + ".csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in results:
            w.writerow([("|".join(r[c]) if c == "issues" else r[c]) for c in cols])
    print(f"wrote {a.out}.json, {a.out}.csv", file=sys.stderr)


if __name__ == "__main__":
    main()
