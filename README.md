# LeadKit

Free, local-first lead discovery and website opportunity research for people selling web design, software, automation and digital services. Python 3.9+, standard-library core, no telemetry, and no paid API required for core workflows.

## Android / Termux quickstart

    pkg update && pkg upgrade
    pkg install python git
    python -m pip install --upgrade pip
    python -m pip install "git+https://github.com/SHalimoosavi/LeadKit.git"
    leadkit --version
    leadkit --help

LeadKit stores files on your device. It does not upload lead lists to a LeadKit server and never sends outreach automatically.

## Commands

    leadkit discover --city "Warangal" --category dentist --radius 15
    leadkit discover --csv prospects.csv --out leads.csv
    leadkit audit leads.csv --out audit
    leadkit demo audit.json --brand "Your Studio" --theme clinic
    leadkit pitch audit.json --sender "Your name" --brand "Your Studio"
    leadkit run --city "Warangal" --category dentist
    leadkit suppress add +919876543210
    leadkit suppress list
    leadkit stats audit.json

OSM discovery and CSV import are available in Phase 2. The Google Places provider is optional and explicitly selected; it requires your own API key and may require Google Cloud billing. The remaining audit, demo, outreach and full-pipeline features are being completed in later phases. See CHANGELOG.md.

## Configuration

Create leadkit.toml in your working directory. CLI flags take precedence over file values.

    [general]
    output_dir = "output"
    country_code = "91"

    [discovery]
    radius_km = 15

    [audit]
    timeout_seconds = 12
    cache_ttl_days = 7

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
