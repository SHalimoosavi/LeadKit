<p align="center">
  <img src="assets/hero.svg" alt="LeadKit: find businesses that need a website" width="100%">
</p>

# LeadKit

Free, local-first lead discovery and website opportunity research for people selling web design, software, automation and digital services. Python 3.9+, standard-library core, no telemetry, and no paid API required for core workflows.

<p align="center">
  <img src="assets/pipeline.svg" alt="LeadKit workflow: discover, audit, demo, pitch and human-reviewed outreach" width="100%">
</p>

## Android / Termux quickstart

```sh
pkg update && pkg upgrade
pkg install python git
python -m pip install --upgrade pip
python -m pip install "git+https://github.com/SHalimoosavi/LeadKit.git"
leadkit --version
cp leadkit.toml.example leadkit.toml
nano leadkit.toml
leadkit auto --dry-run
leadkit auto
leadkit stats --db "$HOME/.leadkit/leads.sqlite3"
leadkit export --dashboard "$HOME/leadkit-dashboard.json"
```

The installation command targets `main` after the staged PRs are merged. Until then, install from the Phase 6 branch explicitly:

```sh
python -m pip install "git+https://github.com/SHalimoosavi/LeadKit.git@feat/auto-engine-phase-6"
```

LeadKit stores lead records in a local SQLite database. It does not upload leads to a LeadKit server, run telemetry, or send outreach automatically. Keep dashboard exports private.

## How it works

<p align="center">
  <img src="assets/architecture.svg" alt="LeadKit source adapters feed a local engine, SQLite store, CLI and dashboard export" width="100%">
</p>

- **Supply-side discovery:** find businesses with no listed website using OpenStreetMap, Wikidata and user-selected open datasets.
- **Demand-side discovery:** find public project requests and relevant contract opportunities from Hacker News, Remote OK, We Work Remotely and GitHub help-wanted issues.
- **Local scoring:** rank project intent using budget, service need, deadline and freshness signals.
- **Private storage:** deduplicate records in SQLite; export only when you choose.
- **Human-reviewed outreach:** templates and one-tap links never send a message for you.

## Commands

```sh
leadkit discover --city "Warangal" --category dentist --radius 15
leadkit discover --csv prospects.csv --out leads.csv
leadkit audit leads.csv --out audit
leadkit demo audit.json --brand "Your Studio" --theme clinic
leadkit pitch audit.json --sender "Your name" --brand "Your Studio"
leadkit run --city "Warangal" --category dentist --sender "Your name" --brand "Your Studio"
leadkit auto --dry-run
leadkit auto
leadkit stats --db "$HOME/.leadkit/leads.sqlite3"
leadkit export --dashboard "$HOME/leadkit-dashboard.json"
leadkit suppress add +91 00000 00001
leadkit suppress list
```

## Configure the auto engine

Copy `leadkit.toml.example` to `leadkit.toml`. Set the cities, business categories and intent keywords under `[auto]`. The default database is `~/.leadkit/leads.sqlite3`.

```toml
[auto]
cities = ["Warangal"]
categories = ["dentist", "clinic"]
keywords = ["need a website", "MVP", "app developer"]
enabled_sources = ["osm", "wikidata", "hackernews", "remoteok", "weworkremotely", "github_issues"]
database_path = "~/.leadkit/leads.sqlite3"
max_results_per_source = 25
radius_km = 15
```

CLI flags override TOML settings. Python 3.11+ uses `tomllib`; Python 3.9–3.10 use the small fallback parser, including flat scalar arrays.

## Sources and terms

See [docs/SOURCES.md](docs/SOURCES.md) for the source-by-source terms register, rate limits, authentication requirements and legal status. Reddit is deliberately disabled because commercial use requires explicit written approval. Google Places is not used for persistent lead storage; HERE terms prohibit extracting sales leads. Foursquare is disabled pending review. Geoapify and data.gov.in are optional and off by default.

Lead feeds are not necessarily buyer requests. The HN "Who wants to be hired" thread is classified as a provider offer, not a buyer lead. Remote job feeds contain employment listings and must be qualified manually. OSM coverage varies by region; a missing website tag is not proof that a business has no website.

## Privacy and responsible use

- No telemetry, accounts, hosted database or third-party scripts.
- Lead records stay in the local SQLite file until you explicitly export them.
- Suppression entries are applied before records are stored or exported.
- Do not commit CSV, JSON or SQLite lead data to a public repository or GitHub Pages.
- Public information is not consent to contact. Verify each record, follow applicable privacy and anti-spam rules, and honor opt-outs.
- WhatsApp links open a draft; the user must tap Send.
- The compliance reminder is general information, not legal advice.

## Scheduling

See [docs/AUTOMATION.md](docs/AUTOMATION.md) for Cronie, Termux:API and the private-repository GitHub Actions template.

## Development

```sh
python -m pip install -e ".[dev]"
pytest
ruff check .
mypy src/leadkit
```

See [CONTRIBUTING.md](CONTRIBUTING.md), [SECURITY.md](SECURITY.md), [CHANGELOG.md](CHANGELOG.md) and [docs/SOURCES.md](docs/SOURCES.md).

<p align="center">
  <img src="assets/terminal.svg" alt="Illustrative LeadKit terminal workflow; replace with a real CLI recording when available" width="100%">
</p>

<p align="center">
  <img src="assets/dashboard-mockup.svg" alt="Concept illustration of the planned LeadKit dashboard, not a live product screenshot" width="100%">
</p>
