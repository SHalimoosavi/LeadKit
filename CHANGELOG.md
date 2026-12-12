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
