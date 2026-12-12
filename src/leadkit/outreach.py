"""Opt-out-aware, human-confirmed outreach drafts and WhatsApp walk mode."""
from __future__ import annotations
import csv
import json
import shutil
import subprocess
import time
from datetime import date
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional
from urllib.parse import quote

from .demos import normalize_phone, slug
from .suppression import canonical, lead_keys

OPTOUT = {
    "en": "Reply STOP and I will not contact you again.",
    "hinglish": "Agar aap interested nahi hain, STOP reply karein; main dobara message nahi karunga.",
    "hi": "यदि आप इच्छुक नहीं हैं, तो STOP लिखें; मैं दोबारा संपर्क नहीं करूँगा।",
    "te": "మీకు ఆసక్తి లేకపోతే STOP అని ప్రత్యుత్తరం ఇవ్వండి; మళ్లీ సంప్రదించను।",
}
HOOKS = {
    "en": {
        "no_website": "I found your business listed online but could not find a website for it.",
        "social_only": "I noticed your online listing points mainly to social or directory pages ({host}).",
        "free_builder": "I noticed your website uses a free site-builder address ({host}).",
        "unreachable": "The website listed for your business did not respond when I checked it.",
    },
    "hinglish": {
        "no_website": "Aapka business online listed hai, lekin mujhe website nahi mili.",
        "social_only": "Aapki online presence zyada tar social ya directory pages ({host}) par hai.",
        "free_builder": "Aapki website free site-builder address ({host}) par hai.",
        "unreachable": "Check karte waqt aapki listed website open nahi hui.",
    },
    "hi": {
        "no_website": "आपका व्यवसाय ऑनलाइन सूचीबद्ध है, लेकिन मुझे इसकी वेबसाइट नहीं मिली।",
        "social_only": "आपकी ऑनलाइन मौजूदगी मुख्यतः सोशल या डायरेक्टरी पेज ({host}) पर है।",
        "free_builder": "आपकी वेबसाइट एक मुफ़्त वेबसाइट-बिल्डर पते ({host}) पर है।",
        "unreachable": "जाँच के समय आपकी सूचीबद्ध वेबसाइट खुल नहीं पाई।",
    },
    "te": {
        "no_website": "మీ వ్యాపారం ఆన్‌లైన్‌లో కనిపించింది, కానీ దానికి వెబ్‌సైట్ కనిపించలేదు.",
        "social_only": "మీ ఆన్‌లైన్ ఉనికి ప్రధానంగా సోషల్ లేదా డైరెక్టరీ పేజీలలో ({host}) ఉంది.",
        "free_builder": "మీ వెబ్‌సైట్ ఉచిత సైట్-బిల్డర్ చిరునామా ({host})ను ఉపయోగిస్తోంది.",
        "unreachable": "పరిశీలించినప్పుడు మీ వ్యాపార వెబ్‌సైట్ తెరుచుకోలేదు.",
    },
}
ASKS = {
    "en": "Would a simple, mobile-friendly website preview be useful? I can share a no-obligation concept.",
    "hinglish": "Kya ek simple mobile-friendly website preview useful rahega? Main ek no-obligation concept share kar sakta hoon.",
    "hi": "क्या एक सरल, मोबाइल-अनुकूल वेबसाइट का पूर्वावलोकन उपयोगी होगा? मैं बिना किसी बाध्यता के एक नमूना साझा कर सकता हूँ।",
    "te": "సరళమైన మొబైల్-స్నేహపూర్వక వెబ్‌సైట్ నమూనా ఉపయోగపడుతుందా? ఎలాంటి బాధ్యత లేకుండా ఒక కాన్సెప్ట్‌ను పంచుకోగలను.",
}
ASK_LIVE = {
    "en": "I noted a few small website improvements. Would you like me to share the short audit summary?",
    "hinglish": "Website par kuch chhote improvements notice kiye. Kya main short audit summary share karun?",
    "hi": "वेबसाइट में कुछ छोटे सुधार दिखे। क्या मैं संक्षिप्त ऑडिट सारांश साझा करूँ?",
    "te": "వెబ్‌సైట్‌లో కొన్ని చిన్న మెరుగుదలలు కనిపించాయి. చిన్న ఆడిట్ సారాంశాన్ని పంపనా?",
}
PHRASES = {
    "no_https": "the site does not use HTTPS",
    "no_viewport": "the mobile viewport is not configured",
    "no_h1": "the page has no H1 heading",
    "no_cta": "there is no clear tap-to-call or WhatsApp action",
    "no_meta_desc": "the page has no meta description",
    "weak_title": "the page title is very short",
    "slow": "the page loaded slowly in this check",
    "stale_year": "the footer copyright year looks outdated",
    "img_alt": "many images are missing alternative text",
}


def _template(language: str) -> str:
    if language not in OPTOUT:
        raise ValueError("Unsupported pitch language: {}".format(language))
    path = Path(__file__).parent / "templates" / (language + ".txt")
    return path.read_text(encoding="utf-8")


def lead_key(lead: Mapping[str, object]) -> str:
    phone = canonical(str(lead.get("phone", "")))
    email = canonical(str(lead.get("email", "")))
    identity = str(lead.get("id", lead.get("lead_id", ""))).strip().casefold()
    return phone or email or identity or slug(str(lead.get("name", "lead")))


def build_message(lead: Mapping[str, object], sender: str, brand: str,
                  language: str = "en", demo_url: str = "") -> Optional[str]:
    status = str(lead.get("status", ""))
    host = str(lead.get("host", ""))
    if status == "live":
        raw_issues = lead.get("issues", [])
        issue_codes = raw_issues if isinstance(raw_issues, (list, tuple)) else str(raw_issues).split("|")
        phrases = [PHRASES[str(code)] for code in issue_codes if str(code) in PHRASES][:3]
        if not phrases:
            return None
        hook = "I checked your website and noticed: " + "; ".join(phrases) + "."
        ask = ASK_LIVE[language]
    elif status in ("no_website", "social_only", "free_builder", "unreachable"):
        hook = HOOKS[language][status].format(host=host)
        ask = ASKS[language]
        if demo_url:
            ask += " Preview: " + demo_url
    else:
        return None
    message = _template(language).format(
        name=str(lead.get("name", "there")), sender=sender, brand=brand,
        hook=hook, ask=ask, opt_out=OPTOUT[language])
    if OPTOUT[language] not in message:
        message = message.rstrip() + "\n\n" + OPTOUT[language]
    return message


def prepare_pitches(leads: Iterable[Mapping[str, object]], sender: str, brand: str,
                    language: str = "en", country_code: str = "91",
                    demo_base: str = "", min_score: int = 40,
                    suppressed: Optional[set] = None) -> List[Dict[str, object]]:
    suppressed_keys = {canonical(str(value)) for value in (suppressed or set())}
    rows: List[Dict[str, object]] = []
    for lead in leads:
        if lead_keys(lead) & suppressed_keys or int(str(lead.get("score", 0) or 0)) < min_score:
            continue
        number = normalize_phone(str(lead.get("phone", "")), country_code)
        email = str(lead.get("email", "")).strip()
        key = lead_key(lead)
        demo_url = ""
        if demo_base and str(lead.get("status", "")) != "live":
            demo_url = demo_base.rstrip("/") + "/" + slug(
                str(lead.get("name", "")), str(lead.get("phone", ""))) + ".html"
        message = build_message(lead, sender, brand, language, demo_url)
        if not message or not (number or email):
            continue
        name = str(lead.get("name", ""))
        rows.append({
            "score": lead.get("score", 0), "status": lead.get("status", ""),
            "name": name, "phone": number, "email": email, "key": key,
            "message": message,
            "wa_link": "https://wa.me/{}?text={}".format(number, quote(message)) if number else "",
            "mailto": ("mailto:{}?subject={}&body={}".format(
                quote(email), quote("Quick note about " + name), quote(message)) if email else ""),
        })
    return rows


def write_pitches(path: str, rows: Iterable[Mapping[str, object]]) -> int:
    columns = ("score", "status", "name", "phone", "email", "wa_link", "mailto", "message", "key")
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with target.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for row in rows:
            safe = {}
            for column in columns:
                value = str(row.get(column, "") or "")
                safe[column] = "'" + value if value.startswith(("=", "+", "-", "@", "\t", "\r")) else value
            writer.writerow(safe)
            count += 1
    return count


def walk_pitches(rows: Iterable[Mapping[str, object]], state_path: str = "outreach-state.json",
                 daily_cap: int = 30, cooldown_days: int = 30,
                 input_fn: Callable[[str], str] = input) -> int:
    """Open draft links for a human; never submits or sends a message."""
    if daily_cap < 1:
        raise ValueError("Daily cap must be at least 1")
    if cooldown_days < 0:
        raise ValueError("Cooldown days cannot be negative")
    path = Path(state_path)
    state = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    sent = state.setdefault("sent", {})
    daily = state.setdefault("daily", {})
    today = date.today().isoformat()
    count = int(daily.get(today, 0))
    opener = shutil.which("termux-open-url") or shutil.which("xdg-open")
    confirmed = 0
    for row in rows:
        if count >= daily_cap:
            print("Daily manual-send cap ({}) reached.".format(daily_cap))
            break
        key = str(row.get("key", ""))
        if not row.get("wa_link") or not key:
            continue
        last = float(sent.get(key, 0))
        if last and time.time() - last < cooldown_days * 86400:
            print("Skipping {}: per-lead cooldown is active.".format(row.get("name", key)))
            continue
        link = str(row["wa_link"])
        print("\n{} — score {}\n{}".format(row.get("name", ""), row.get("score", ""), row.get("message", "")))
        if opener:
            subprocess.run([opener, link], check=False)
        else:
            print("Open manually: " + link)
        choice = input_fn("After you send manually: Enter=confirm, s=skip, q=quit > ").strip().lower()
        if choice == "q":
            break
        if choice == "s":
            continue
        sent[key] = time.time()
        count += 1
        daily[today] = count
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        confirmed += 1
    return confirmed
