# Changelog

## [0.1.0] - 2026-12-13

- Ship the installable, local-first LeadKit CLI with discover, audit, demo, pitch, run, auto, export, suppress and stats commands.
- Add free OpenStreetMap discovery, CSV import, category mapping, location-aware deduplication, throttling and retry handling.
- Add SSRF-resistant HTTP/HTTPS auditing with all-answer IP validation, pinned connections, redirect revalidation, verified TLS, response caps, robots handling and SQLite caching.
- Add multilingual opt-out-aware outreach templates, local demo pages, suppression matching, shared daily-cap/cooldown enforcement and human-confirmed WhatsApp drafts.
- Add the local discover → audit → demo → pitch pipeline and multi-source auto engine with intent/freshness scoring, source eligibility manifests and local SQLite storage.
- Add guarded dashboard exports, TOML configuration, Python 3.9-compatible parsing, XDG first-run notice handling and private local-data defaults.
- Add tracked lead-data and credential-pattern CI checks, subprocess CLI smoke tests, and a Python 3.9–3.14 CI matrix.
- Preserve the MIT license and dependency-free runtime core. LeadKit has no telemetry and never sends outreach automatically.

## Security and usage notes

- Public business listings are not proof of consent or current business details. Verify records and follow applicable privacy, anti-spam and platform rules.
- Keep lead databases, CSV/JSON exports, suppression files and provider credentials private.
- GitHub Secret scanning and Push protection should also be enabled in repository settings where available; the CI pattern scanner is supplemental.
- Phase 7a local server work is intentionally not included in this release.
