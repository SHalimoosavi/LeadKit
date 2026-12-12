# Security Policy

## Supported versions

Security fixes are accepted for the latest release and current development branch.

## Reporting a vulnerability

Please do not publish exploitable details in a public issue. Use GitHub's private vulnerability reporting for this repository where available, or contact maintainers privately through GitHub.

Include affected version/commit, impact, reproduction steps and a suggested mitigation. Do not include real personal data or live credentials.

LeadKit is a local-first research tool. Users remain responsible for securing local files, validating imported data and complying with applicable law and third-party service policies.

## Local lead data

LeadKit stores lead records in the SQLite path selected in `leadkit.toml` (default `~/.leadkit/leads.sqlite3`). Treat the database, CSV imports, dashboard JSON exports, suppression list and provider credentials as confidential. Keep them outside public repositories and public web roots. Use OS-level device encryption and file permissions where available. LeadKit has no hosted account, telemetry endpoint or central backup.
