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
