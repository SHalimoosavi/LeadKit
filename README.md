<!-- Paste at the very top of README.md. Files live in /assets at the repo root. -->
<p align="center">
  <img src="assets/hero.svg" alt="LeadKit: find businesses that need a website" width="100%">
</p>

## How it works

<p align="center">
  <img src="assets/pipeline.svg" alt="Discover, Audit, Demo, Pitch, Send" width="100%">
</p>

## Quickstart (Termux)

<p align="center">
  <img src="assets/terminal.svg" alt="Animated terminal demo with sample output" width="100%">
</p>

## Dashboard (design preview)

<p align="center">
  <img src="assets/dashboard-mockup.svg" alt="Mockup of the LeadKit dashboard with sample data" width="100%">
</p>

> The dashboard image is a design mockup with sample data. Replace it with a real screenshot once the app ships.

## Architecture

<p align="center">
  <img src="assets/architecture.svg" alt="Sources flow through the LeadKit engine to CLI, dashboards and exports" width="100%">
</p>

<!-- Paste inside <head> of site/index.html and site/app/index.html -->
<!--
<link rel="icon" href="/LeadKit/assets/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/LeadKit/assets/apple-touch-icon.png">
<meta property="og:image" content="https://shalimoosavi.github.io/LeadKit/assets/og-image.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="LeadKit: find local businesses with no website. Audit them. Pitch them.">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:image" content="https://shalimoosavi.github.io/LeadKit/assets/og-image.png">
-->


---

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

The CLI is delivered in staged phases. Phase 1 establishes packaging and command/config interfaces; features are enabled incrementally in subsequent pull requests. See CHANGELOG.md.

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
