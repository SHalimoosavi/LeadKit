# Scheduling LeadKit on Termux

LeadKit does not schedule itself or run a background daemon. Use the Android scheduler you control. Automatic discovery never sends messages.

## 1. Configure the watchlist

From your Termux home directory:

```sh
cp leadkit.toml.example leadkit.toml
nano leadkit.toml
```

Set cities, categories and keywords. The default sources are OpenStreetMap, Wikidata, Hacker News, Remote OK, We Work Remotely and public GitHub help-wanted issues. Reddit and restricted map-provider sources are not called.

Run a dry run first, then the first collection:

```sh
leadkit auto --dry-run
leadkit auto
leadkit stats --db "$HOME/.leadkit/leads.sqlite3"
leadkit export --dashboard "$HOME/leadkit-dashboard.json"
```

The default database is `~/.leadkit/leads.sqlite3`. It stays on this device. Keep the exported JSON private; it contains lead information.

## 2. Cronie (daily)

Install and start Cronie:

```sh
pkg install cronie
crond
mkdir -p "$HOME/.leadkit"
```

Edit your crontab with `crontab -e` and add one line (adjust the time and paths):

```cron
30 8 * * * $HOME/.local/bin/leadkit --config $HOME/leadkit.toml auto >> $HOME/.leadkit/auto.log 2>&1
```

Check the executable path with `command -v leadkit`; pip installations may place it under `$PREFIX/bin/leadkit`. Use that absolute path in crontab if necessary. Android battery optimization may stop background processes; allow Termux background activity if you rely on cron.

## 3. Termux:API job scheduler

Install the Termux:API app and its matching package from the same trusted Termux distribution. Create a script such as `$HOME/bin/leadkit-auto.sh`:

```sh
#!/data/data/com.termux/files/usr/bin/sh
exec "$PREFIX/bin/leadkit" --config "$HOME/leadkit.toml" auto
```

Then:

```sh
chmod 700 "$HOME/bin/leadkit-auto.sh"
termux-job-scheduler --script "$HOME/bin/leadkit-auto.sh" --period-ms 86400000 --persisted true --network any
```

Confirm the options supported by your installed Termux:API version with `termux-job-scheduler --help`. Android may defer jobs according to battery and network policy.

## 4. Optional GitHub Actions schedule — private repositories only

The example workflow is stored at `examples/private-repo-auto.yml`, outside `.github/workflows` so it cannot run in this public repository. Copy it into `.github/workflows/` of a **private repository you control**. It checks `github.event.repository.private` before running and uploads the database only as a short-retention private Actions artifact. Do not copy the workflow into a public repository or commit the database, CSV exports, JSON exports, or screenshots containing real leads.

GitHub-hosted runners are ephemeral. The example is a scheduled collection run and artifact snapshot, not a permanent database service. Download and manage private artifacts according to your retention and privacy needs.
