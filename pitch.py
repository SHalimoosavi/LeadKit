#!/usr/bin/env python3
"""pitch.py - audit.json -> personalised pitch messages + wa.me links.

Python 3.8+, stdlib only.

Usage:
  python pitch.py audit.json --sender "Ali" --brand "Sayanjali Nexus" \
      --min-score 40 --demo-base https://you.github.io/demos
  python pitch.py audit.json --sender "Ali" --brand "Sayanjali Nexus" --walk

Outputs pitches.csv. With --walk, opens each wa.me link in turn (via
termux-open-url if present) and YOU press send. Nothing is sent automatically.
Leads you confirm are logged in sent.txt and skipped on later runs.
"""
import argparse
import csv
import json
import os
import re
import shutil
import subprocess
from urllib.parse import quote

# Edit these to change tone/wording. Issue phrases are ordered by audit weight.
PHRASES = {
    "bad_ssl": "its security certificate is invalid, so browsers show a warning",
    "no_https": "it isn't served over HTTPS, so browsers label it 'Not secure'",
    "no_viewport": "it isn't set up for mobile screens",
    "slow": "it takes about {secs}s to load",
    "no_cta": "there's no tap-to-call or WhatsApp button",
    "stale_year": "the footer still says {year}, which makes it look abandoned",
    "no_meta_desc": "Google has no description to show in search results",
    "weak_title": "the page title is too thin to rank well",
}
CLOSE = "- {sender}, {brand}. Reply STOP and I won't message again."


def slug(name, phone=""):
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:50] or "lead"
    d = re.sub(r"\D", "", phone or "")
    return base + ("-" + d[-4:] if d else "")


def norm_phone(p, cc):
    d = re.sub(r"\D", "", p or "")
    if len(d) == 10:
        return cc + d
    if len(d) == 11 and d.startswith("0"):
        return cc + d[1:]
    return d if len(d) >= 11 else ""


def build(l, a):
    name, host, st = l["name"], l.get("host", ""), l["status"]
    demo = ""
    if a.demo_base and st != "live":
        demo = f"{a.demo_base.rstrip('/')}/{slug(name, l['phone'])}.html"

    if st == "no_website":
        hook = f"I found {name} on Google Maps but didn't see a website listed."
    elif st == "social_only":
        hook = (f"I noticed {name} only has a social/directory page "
                f"({host}) instead of its own website.")
    elif st == "free_builder":
        hook = f"I noticed {name} is on a free site-builder address ({host}), not its own domain."
    elif st == "unreachable":
        hook = f"I tried opening the website listed for {name} ({host}) and it wouldn't load."
    else:
        pts = [PHRASES[c].format(**l["details"]) for c in l["issues"] if c in PHRASES][:3]
        if not pts:
            return None
        hook = f"I ran a quick check on {host} and noticed: " + "; ".join(pts) + "."

    if st == "live":
        ask = "These are quick fixes. Want a short free report sent here?"
    elif demo:
        ask = f"I made a free 1-page preview for you: {demo} - happy to refine it. Interested?"
    else:
        ask = "I can put together a free 1-page preview for you. Want me to send it here?"

    greet = f"Hi, this is {a.sender} from {a.brand}, Hyderabad."
    msg = f"{greet} {hook} {ask} " + CLOSE.format(sender=a.sender, brand=a.brand)
    return msg


def walk(rows, sent_path):
    sent = set(open(sent_path).read().split()) if os.path.exists(sent_path) else set()
    opener = shutil.which("termux-open-url") or shutil.which("xdg-open")
    todo = [r for r in rows if r["wa_link"] and r["key"] not in sent]
    print(f"{len(todo)} to go ({len(sent)} already sent)")
    for i, r in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] score {r['score']} - {r['name']} ({r['status']})\n{r['message']}\n")
        if opener:
            subprocess.run([opener, r["wa_link"]])
        else:
            print(r["wa_link"])
        c = input("Enter = sent, s = skip, q = quit > ").strip().lower()
        if c == "q":
            break
        if c != "s":
            with open(sent_path, "a") as f:
                f.write(r["key"] + "\n")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audit_json")
    ap.add_argument("--sender", required=True)
    ap.add_argument("--brand", required=True)
    ap.add_argument("--min-score", type=int, default=40)
    ap.add_argument("--cc", default="91", help="default country code for 10-digit numbers")
    ap.add_argument("--demo-base", default="", help="public base URL where demos/ is hosted")
    ap.add_argument("--out", default="pitches.csv")
    ap.add_argument("--sent", default="sent.txt")
    ap.add_argument("--walk", action="store_true")
    a = ap.parse_args()

    leads = json.load(open(a.audit_json, encoding="utf-8"))
    rows = []
    for l in leads:
        if l["score"] < a.min_score:
            continue
        msg = build(l, a)
        num = norm_phone(l["phone"], a.cc)
        if not msg or not (num or l.get("email")):
            continue
        rows.append({
            "score": l["score"], "status": l["status"], "name": l["name"],
            "phone": num, "email": l.get("email", ""),
            "wa_link": f"https://wa.me/{num}?text={quote(msg)}" if num else "",
            "mailto": (f"mailto:{l['email']}?subject={quote('Quick note about ' + l['name'])}"
                       f"&body={quote(msg)}") if l.get("email") else "",
            "message": msg, "key": slug(l["name"], l["phone"]),
        })

    cols = ["score", "status", "name", "phone", "email", "wa_link", "mailto", "message", "key"]
    with open(a.out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} pitches -> {a.out}")
    if a.walk:
        walk(rows, a.sent)


if __name__ == "__main__":
    main()
