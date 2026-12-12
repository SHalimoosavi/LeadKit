# Contributing

Thanks for helping improve LeadKit.

## Principles

- Python 3.9+; keep the core standard-library-only.
- Android/Termux is the primary runtime. Do not introduce native compilation.
- No telemetry, paid API requirement, or automatic outreach.
- Keep network access explicit, rate-limited and policy-aware.
- Add offline tests for every new behavior; tests must not depend on live APIs.
- Preserve local-first storage and sanitize exported data.

## Workflow

1. Open an issue describing the problem or proposed change.
2. Create a focused branch and pull request.
3. Add tests and update documentation/CHANGELOG.md.
4. Run pytest, ruff check . and mypy src/leadkit.
5. Explain network behavior, data retention, and new configuration.

Do not include real lead exports, API keys, private contact data or credentials in commits.

## Adding a lead source

- Add `sources/<source-id>/source.toml` with the source name, terms URL, rate policy, authentication requirement, default-enabled flag and legal status.
- Read the source's current terms before implementing a request. Do not use scraping as a substitute for an API/feed. Never bypass authentication, quotas, robots rules or access controls.
- Keep adapters in the standard library. Add offline fixtures and tests; CI must not call live source APIs.
- Preserve attribution and original links. Do not enable a source whose terms prohibit lead extraction, local retention, or the intended commercial use.
- Never commit real lead data, local databases, API keys, or private exports. The CI privacy guard rejects tracked CSV and lead-shaped JSON/database files.
- Add a source eligibility note to `docs/SOURCES.md` and update the source's `source.toml` whenever its legal status changes.
