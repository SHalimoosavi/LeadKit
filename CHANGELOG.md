# Changelog

## [0.1.0] - 2026-12-12

- Begin migration from standalone scripts to an installable Python package.
- Add the leadkit console entry point and seven command namespaces.
- Add Python 3.9-compatible configuration loading and CLI/config merging.
- Establish a dependency-free core, contributor/security guidance, and CI matrix.
- Preserve original standalone scripts during staged migration.

## Unreleased — Phase 2

- Add free OpenStreetMap discovery using Nominatim geocoding and Overpass node/way queries.
- Add common SMB category mappings and omit records with website/contact:website tags.
- Add custom User-Agent, Nominatim throttling, retry/backoff and Overpass mirror fallback.
- Add Apify/Outscraper-style CSV aliases and spreadsheet formula-injection protection.
- Add an explicit opt-in Google Places provider requiring the user's own API key.
- Connect discover and CSV import to the packaged CLI.

## Unreleased — Phase 3

- Add public-IP validation, HTTP/HTTPS-only fetching, safe redirect validation, response size caps and verified TLS defaults.
- Add per-host throttling, bounded retries and robots.txt enforcement.
- Add SPA detection to avoid false H1 and CTA issues on JavaScript-rendered pages.
- Add same-domain mailto discovery (maximum two contact/about pages), social links, favicon, hreflang and malformed tel/WhatsApp link checks.
- Add configurable issue weights, SQLite TTL caching and per-lead persistence for interrupted-run resumption.
- Add optional PageSpeed Insights lookup when a user-provided key is explicitly configured.

## Unreleased — Phase 4

- Add editable English, Hinglish, Hindi and Telugu outreach templates with mandatory opt-out wording.
- Add accessible, dark-mode-aware, self-contained noindex demo pages for clinic, restaurant, salon, gym, coaching and generic niches.
- Add local suppression matching by phone, email and lead ID across discovery, audit, demo, pitch and stats.
- Add manual WhatsApp walk mode with a default 30-confirmation daily cap and 30-day per-lead cooldown.
- Keep all outreach human initiated; LeadKit only opens a draft link and never presses Send.

## Unreleased — Phase 5

- Add the full local discover → audit → demo → pitch pipeline.
- Add no-network dry-run behavior, per-stage progress output and verbose error diagnostics.
- Complete offline tests for pipeline orchestration and quality safeguards.

## Unreleased — Phase 6

- Add the multi-source `leadkit auto` engine for OSM, Wikidata, Hacker News, Remote OK, We Work Remotely and GitHub help-wanted issues.
- Add intent and freshness scoring, source-aware deduplication and a private SQLite lead store with first-seen/last-seen timestamps.
- Add opt-in data.gov.in and Geoapify adapters; register source terms, quotas, authentication and eligibility in `sources/*/source.toml` and `docs/SOURCES.md`.
- Disable Reddit pending explicit commercial API approval; exclude Google Places and HERE from automatic persistent lead storage; keep Foursquare disabled pending terms review.
- Add `leadkit export --dashboard`, TOML watchlists, Python 3.9 array parsing and Termux/private-repository scheduling guidance.

- Package source eligibility manifests with the CLI and validate disabled/prohibited sources before auto collection.
- Add verbose per-source progress and continue the watchlist when one upstream source fails.
- Add a CI privacy guard for tracked lead exports and local database files.
