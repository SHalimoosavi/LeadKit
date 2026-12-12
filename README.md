# LeadKit

Free, local-first lead discovery and website opportunity research for people selling web design, software, automation and digital services. Python 3.9+, standard-library core, no telemetry, and no paid API required for core workflows.

## Android / Termux quickstart

    pkg update && pkg upgrade
    pkg install python git
    python -m pip install --upgrade pip
    python -m pip install "git+https://github.com/SHalimoosavi/LeadKit.git"
    leadkit --version
    leadkit --help

LeadKit stores files on your device. It does not upload lead lists to a LeadKit server and never sends outreach automatically. The original root-level audit.py, demo.py and pitch.py entry points are compatibility shims; use the leadkit command for new workflows.

## Commands

    leadkit discover --city "Warangal" --category dentist --radius 15
    leadkit discover --csv prospects.csv --out leads.csv
    leadkit audit leads.csv --out audit
    leadkit demo audit.json --brand "Your Studio" --theme clinic
    leadkit pitch audit.json --sender "Your name" --brand "Your Studio"
    leadkit run --city "Warangal" --category dentist --sender "Your name" --brand "Your Studio"
    leadkit suppress add +919876543210
    leadkit suppress list
    leadkit stats audit.json

OSM discovery, CSV import and the secure website audit engine are available in Phases 2–3. Audits validate public IP destinations, obey robots.txt, limit redirects and response sizes, and cache results locally in SQLite. Use --allow-local only for sites you control. The optional Google Places and PageSpeed providers require your own API keys and may require billing. Niche demo pages and opt-out-aware outreach drafts are available in Phase 4. Edit the templates under src/leadkit/templates/. Manual WhatsApp walk mode opens a draft for your review; you must tap Send. It enforces a 30-send daily cap and 30-day per-lead cooldown by default. The full local discover → audit → demo → pitch pipeline is available with leadkit run. See CHANGELOG.md.

## Configuration

Create leadkit.toml in your working directory. CLI flags take precedence over file values.

    [general]
    output_dir = "output"
    country_code = "91"

    [discovery]
    provider = "osm"
    radius_km = 15

    [audit]
    timeout_seconds = 12
    cache_ttl_days = 7

    [demo]
    theme = "generic"
    min_score = 80

    [pitch]
    language = "en"
    min_score = 40

    [outreach]
    daily_cap = 30
    cooldown_days = 30

Python 3.11+ uses tomllib; Python 3.9-3.10 use a small fallback parser supporting sections and scalar strings, integers, floats and booleans.

## Privacy and responsible use

- No telemetry or LeadKit-hosted data collection.
- Keep local data secure; do not commit lead exports.
- Respect OSM service policies, robots.txt, applicable privacy/data-protection laws, platform policies and opt-out requests.
- Outreach is human-reviewed. WhatsApp links open a draft; the user must tap Send.
- The compliance notice is general information, not legal advice.

## Current scope

OpenStreetMap coverage varies by city and category. A missing website tag is not proof that a business has no website. Verify records before contacting anyone. LeadKit is a research aid, not a guarantee of lead quality or consent.

## Development

    python -m pip install -e ".[dev]"
    pytest
    ruff check .
    mypy src/leadkit

See CONTRIBUTING.md and SECURITY.md.
