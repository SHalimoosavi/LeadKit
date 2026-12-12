"""Command-line interface for LeadKit."""
from __future__ import annotations
import argparse
import csv
import json
import sys
import os
import sqlite3
import tempfile
import platform
from pathlib import Path
from typing import Any, Dict, List, Optional
from . import __version__
from .config import load_config, merge_config
from .csvio import read_leads, write_leads
from .discovery import discover_osm, OVERPASS_MIRRORS, doctor_network_checks
from .auditor import AuditCache, SafeAuditor, audit_lead, pagespeed_insights
from .demos import generate_demos
from .outreach import prepare_pitches, write_pitches, walk_pitches
from .suppression import filter_suppressed, load_suppression, update_suppression
from .pipeline import run_pipeline
from .auto_engine import LeadStore, run_auto
from .outreach_guard import export_dashboard_guarded

NOTICE = ("Compliance reminder: use public business information responsibly. Consider the India "
          "DPDP Act, GDPR where applicable, WhatsApp Business policies, and local anti-spam rules. "
          "This is general information, not legal advice. LeadKit never sends messages automatically.")

_SUPPORTED_AUTO_SOURCES = {
    "osm", "wikidata", "hackernews", "remoteok", "weworkremotely",
    "github_issues", "csv", "data_gov_in", "geoapify",
}
_UNIMPLEMENTED_SOURCES = {"google_places", "foursquare", "here"}


def _auto_source(value: str) -> str:
    if value in _UNIMPLEMENTED_SOURCES:
        raise argparse.ArgumentTypeError("{} is not implemented".format(value))
    if value not in _SUPPORTED_AUTO_SOURCES:
        raise argparse.ArgumentTypeError("unknown source {!r}".format(value))
    return value



def _notice_marker() -> Path:
    """Return the per-user marker path, honoring XDG_CONFIG_HOME."""
    config_home = os.environ.get("XDG_CONFIG_HOME")
    root = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return root / "leadkit" / ".notice-shown"


def _is_read_only(args: argparse.Namespace) -> bool:
    if args.command == "stats":
        return True
    if args.command == "suppress" and args.action == "list":
        return True
    return bool(getattr(args, "dry_run", False))


def _show_notice_once() -> None:
    """Show the reminder once without failing if the user config is unwritable."""
    marker = _notice_marker()
    try:
        if marker.exists():
            return
    except OSError:
        pass
    print(NOTICE, file=sys.stderr)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("shown\n", encoding="utf-8")
    except OSError:
        # A read-only or unavailable config directory must not block the command.
        return


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leadkit", description="Free, local-first lead toolkit.")
    parser.add_argument("--version", action="version", version="leadkit {}".format(__version__))
    parser.add_argument("--config", default="leadkit.toml")
    sub = parser.add_subparsers(dest="command", required=True)
    discover = sub.add_parser("discover", help="discover businesses without a listed website")
    discover.add_argument("--city")
    discover.add_argument("--category")
    discover.add_argument("--radius", type=float, default=None)
    discover.add_argument("--limit", type=int, default=None)
    discover.add_argument("--csv", dest="csv_path")
    discover.add_argument("--provider", choices=("osm", "google-places", "foursquare", "here"),
                          default=None, help=argparse.SUPPRESS)
    discover.add_argument("--out", default="leads.csv")
    discover.add_argument("--dry-run", action="store_true")
    discover.add_argument("--verbose", action="store_true")
    audit = sub.add_parser("audit", help="audit imported or discovered leads")
    audit.add_argument("input", nargs="?")
    audit.add_argument("--out", default="audit")
    audit.add_argument("--limit", type=int, default=0)
    audit.add_argument("--timeout", type=int, default=None)
    audit.add_argument("--ttl-days", type=int, default=None)
    audit.add_argument("--cache-path", default=None)
    audit.add_argument("--allow-local", action="store_true")
    audit.add_argument("--insecure-probe", action="store_true",
                       help="read-only GET with TLS verification disabled only after a cert failure; sends no cookies or credentials")
    audit.add_argument("--pagespeed-key", default=None, help="optional PageSpeed API key")
    audit.add_argument("--dry-run", action="store_true")
    audit.add_argument("--verbose", action="store_true")
    demo = sub.add_parser("demo", help="generate a local preview website")
    demo.add_argument("input", nargs="?")
    demo.add_argument("--brand", default=None)
    demo.add_argument("--theme", choices=("clinic", "restaurant", "salon", "gym", "coaching", "generic"), default=None)
    demo.add_argument("--out", default=None)
    demo.add_argument("--cc", default=None)
    demo.add_argument("--min-score", type=int, default=None)
    demo.add_argument("--dry-run", action="store_true")
    demo.add_argument("--verbose", action="store_true")
    pitch = sub.add_parser("pitch", help="prepare opt-out-aware outreach drafts")
    pitch.add_argument("input", nargs="?")
    pitch.add_argument("--sender", default="")
    pitch.add_argument("--brand", default="")
    pitch.add_argument("--language", choices=("en", "hinglish", "hi", "te"), default=None)
    pitch.add_argument("--walk", action="store_true")
    pitch.add_argument("--cc", default=None)
    pitch.add_argument("--min-score", type=int, default=None)
    pitch.add_argument("--demo-base", default=None)
    pitch.add_argument("--daily-cap", type=int, default=None)
    pitch.add_argument("--cooldown-days", type=int, default=None)
    pitch.add_argument("--state-path", default=None)
    pitch.add_argument("--out", default=None)
    pitch.add_argument("--dry-run", action="store_true")
    pitch.add_argument("--verbose", action="store_true")
    run = sub.add_parser("run", help="run the complete lead pipeline")
    run.add_argument("--city")
    run.add_argument("--category")
    run.add_argument("--radius", type=float, default=None)
    run.add_argument("--provider", choices=("osm", "google-places", "foursquare", "here"),
                     default=None, help=argparse.SUPPRESS)
    run.add_argument("--sender", default="")
    run.add_argument("--brand", default="")
    run.add_argument("--theme", choices=("clinic", "restaurant", "salon", "gym", "coaching", "generic"), default=None)
    run.add_argument("--language", choices=("en", "hinglish", "hi", "te"), default=None)
    run.add_argument("--out-dir", default=None)
    run.add_argument("--cc", default=None)
    run.add_argument("--min-demo-score", type=int, default=None)
    run.add_argument("--min-pitch-score", type=int, default=None)
    run.add_argument("--allow-local", action="store_true")
    run.add_argument("--pagespeed-key", default=None)
    run.add_argument("--daily-cap", type=int, default=None)
    run.add_argument("--cooldown-days", type=int, default=None)
    run.add_argument("--state-path", default=None)
    run.add_argument("--demo-base", default=None)
    run.add_argument("--walk", action="store_true")
    run.add_argument("--dry-run", action="store_true")
    run.add_argument("--verbose", action="store_true")
    auto = sub.add_parser("auto", help="run configured multi-source lead discovery")
    auto.add_argument("--db", default=None, help="local SQLite database path")
    auto.add_argument("--source", action="append", type=_auto_source,
                      help="repeatable source ID (supported: osm, wikidata, hackernews, remoteok, "
                           "weworkremotely, github_issues, csv, data_gov_in, geoapify)")
    auto.add_argument("--dry-run", action="store_true")
    auto.add_argument("--verbose", action="store_true")
    export = sub.add_parser("export", help="export local leads for the web dashboard")
    export.add_argument("--dashboard", required=True, help="destination JSON file")
    export.add_argument("--db", default=None, help="local SQLite database path")
    export.add_argument("--limit", type=int, default=0)
    export.add_argument("--verbose", action="store_true")
    suppress = sub.add_parser("suppress", help="manage the local do-not-contact list")
    suppress.add_argument("action", choices=("add", "remove", "list"))
    suppress.add_argument("value", nargs="?")
    suppress.add_argument("--verbose", action="store_true")
    stats = sub.add_parser("stats", help="summarise local lead data")
    stats.add_argument("input", nargs="?", default="audit.json")
    stats.add_argument("--db", default=None, help="summarise a local SQLite lead database")
    stats.add_argument("--verbose", action="store_true")
    doctor = sub.add_parser("doctor", help="check local setup and provider reachability")
    doctor.add_argument("--offline", action="store_true", help="skip network checks")
    doctor.add_argument("--verbose", action="store_true")
    serve = sub.add_parser("serve", help="start the authenticated local dashboard API")
    serve.add_argument("--host", choices=("127.0.0.1", "localhost", "::1"), default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--db", default=None, help="private local SQLite database path")
    serve.add_argument("--verbose", action="store_true")
    return parser


def _load_rows(path: str) -> List[Dict[str, Any]]:
    source = Path(path)
    if source.suffix.lower() == ".json":
        data = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected a JSON array of lead records")
        return data
    with source.open(newline="", encoding="utf-8-sig") as stream:
        return list(csv.DictReader(stream))


def _suppression(args: argparse.Namespace) -> int:
    if args.action == "list":
        for value in sorted(load_suppression()):
            print(value)
        return 0
    if not args.value:
        raise ValueError("suppress {} requires a phone, email, or lead ID".format(args.action))
    update_suppression(args.action, args.value)
    print("{} suppression entry.".format("Added" if args.action == "add" else "Removed"))
    return 0

def _stats(path: str) -> int:
    if not Path(path).is_file():
        print("No leads yet. Run: leadkit discover --city ... --category ...")
        return 0
    rows = filter_suppressed(_load_rows(path), load_suppression())
    counts: Dict[str, int] = {}
    for row in rows:
        status = str(row.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1
    print("Leads: {}".format(len(rows)))
    for status, count in sorted(counts.items()):
        print("{}: {}".format(status, count))
    return 0


def _write_audit(prefix: str, rows: List[Dict[str, Any]]) -> None:
    json_path = Path(prefix + ".json")
    csv_path = Path(prefix + ".csv")
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    columns = ("score", "status", "name", "phone", "email", "city", "category",
               "rating", "reviews", "website", "host", "issues")
    with csv_path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(columns)
        for row in rows:
            values = []
            for key in columns:
                value = "|".join(row.get(key, [])) if key == "issues" else str(row.get(key, "") or "")
                if value.startswith(("=", "+", "-", "@", "\\t", "\\r")):
                    value = "'" + value
                values.append(value)
            writer.writerow(values)


def _audit_command(args: argparse.Namespace, config: Dict[str, Any]) -> int:
    if not args.input:
        raise ValueError("audit requires an input CSV or JSON file")
    leads = filter_suppressed(_load_rows(args.input), load_suppression())
    if args.limit > 0:
        leads = leads[:args.limit]
    if args.dry_run:
        print("Dry run: {} leads queued; no network requests or output files.".format(len(leads)))
        return 0
    audit_config = config.get("audit", {})
    timeout = args.timeout if args.timeout is not None else int(audit_config.get("timeout_seconds", 12))
    ttl = args.ttl_days if args.ttl_days is not None else int(audit_config.get("cache_ttl_days", 7))
    cache_path = args.cache_path or audit_config.get("cache_path", "leadkit-cache.sqlite3")
    weights = audit_config.get("weights", {})
    auditor = SafeAuditor(timeout=timeout, allow_local=args.allow_local,
                           insecure_probe=args.insecure_probe)
    if args.insecure_probe:
        print("INSECURE PROBE ENABLED: read-only GET, no cookies or credentials; certificate verification may be bypassed.",
              file=sys.stderr)
    cache = AuditCache(str(cache_path), ttl_days=ttl)
    pagespeed_key = args.pagespeed_key or os.environ.get("PAGESPEED_API_KEY", "")
    results = []
    for index, lead in enumerate(leads, 1):
        result = audit_lead(lead, auditor, cache, weights)
        if pagespeed_key and result.get("status") == "live":
            try:
                result.setdefault("details", {})["pagespeed"] = pagespeed_insights(
                    str(lead.get("website", "")), pagespeed_key)
            except (OSError, ValueError) as exc:
                result.setdefault("details", {})["pagespeed_error"] = str(exc)
        results.append(result)
        if result.get("details", {}).get("insecure_probe"):
            print("INSECURE PROBE USED: {}".format(result.get("name", "unnamed")), file=sys.stderr)
        print("Auditing {}/{}: {}".format(index, len(leads), result.get("name", "unnamed")),
              file=sys.stderr)
    results.sort(key=lambda item: int(item.get("score", 0)), reverse=True)
    _write_audit(args.out, results)
    print("Audited {} leads -> {}.json and {}.csv".format(len(results), args.out, args.out))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config)
        settings = merge_config(config, {k: v for k, v in vars(args).items()
                              if k not in ("config", "command") and v is not None})
        if not _is_read_only(args):
            _show_notice_once()
        if args.command == "suppress":
            return _suppression(args)
        if args.command == "doctor":
            data_dir = Path(settings.get("general", {}).get("data_dir", "~/.leadkit")).expanduser()
            config_path = Path(args.config).expanduser().resolve()
            print("LeadKit doctor")
            print("Python: {}".format(platform.python_version()))
            print("Config: {}".format(config_path))
            writable = False
            try:
                data_dir.mkdir(parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(prefix=".leadkit-doctor-", dir=str(data_dir), delete=True):
                    writable = True
            except OSError as exc:
                print("Data directory: NOT writable ({}) — {}".format(data_dir, exc))
            else:
                print("Data directory: writable ({})".format(data_dir))
            try:
                with sqlite3.connect(":memory:") as connection:
                    connection.execute("SELECT 1").fetchone()
                print("SQLite: available")
            except sqlite3.Error as exc:
                print("SQLite: unavailable — {}".format(exc))
            if args.offline:
                print("Network: skipped (--offline)")
            else:
                discovery_config = settings.get("discovery", {})
                mirrors = discovery_config.get("mirrors", list(OVERPASS_MIRRORS))
                for url, status, latency, message in doctor_network_checks(mirrors):
                    label = "Nominatim" if "nominatim" in url else "Overpass"
                    print("{} {}: HTTP {}; {:.0f} ms — {}".format(
                        label, url, status if status is not None else "unavailable", latency, message))
            return 0 if writable else 1
        if args.command == "serve":
            from .server import serve as serve_local
            auto_config = settings.get("auto", {})
            database = args.db or auto_config.get("database_path", "~/.leadkit/leads.sqlite3")
            serve_local(args.host, args.port, str(database), settings)
            return 0
        if args.command == "stats":
            if args.db:
                if not Path(args.db).expanduser().is_file():
                    print("No leads yet. Run: leadkit discover --city ... --category ...")
                    return 0
                with LeadStore(args.db) as store:
                    rows = filter_suppressed(store.list_leads(), load_suppression())
                by_kind: Dict[str, int] = {}
                by_source: Dict[str, int] = {}
                for row in rows:
                    kind = str(row.get("kind", "unknown"))
                    source = str(row.get("source", "unknown"))
                    by_kind[kind] = by_kind.get(kind, 0) + 1
                    by_source[source] = by_source.get(source, 0) + 1
                print("Leads: {}".format(len(rows)))
                for kind, count in sorted(by_kind.items()):
                    print("{}: {}".format(kind, count))
                for source, count in sorted(by_source.items()):
                    print("source {}: {}".format(source, count))
                return 0
            return _stats(args.input)
        if args.command == "auto":
            result = run_auto(settings, db_path=args.db, dry_run=args.dry_run,
                              source_filter=args.source, verbose=args.verbose)
            if result.get("dry_run"):
                print("Dry run: {} sources, {} cities, {} categories; no network or files.".format(
                    len(result["sources"]), result["cities"], result["categories"]))
                return 0
            print("Auto discovery: collected {collected}, stored {stored}, suppressed {suppressed}.".format(**result))
            print("Local database: {}".format(result["database_path"]))
            for source, message in sorted(result.get("errors", {}).items()):
                print("Warning [{}]: {}".format(source, message), file=sys.stderr)
            if result.get("errors") and not result.get("collected"):
                return 1
            return 0
        if args.command == "export":
            auto_config = settings.get("auto", {})
            database = args.db or auto_config.get("database_path", "~/.leadkit/leads.sqlite3")
            outreach_config = settings.get("outreach", {})
            count = export_dashboard_guarded(
                str(database), args.dashboard, args.limit,
                state_path=str(outreach_config.get("state_path", "outreach-state.json")),
                daily_cap=int(outreach_config.get("daily_cap", 30)),
                cooldown_days=int(outreach_config.get("cooldown_days", 30)))
            print("Exported {} unsuppressed leads -> {}".format(count, args.dashboard))
            return 0
        if args.command == "audit":
            return _audit_command(args, settings)
        if args.command == "demo":
            if not args.input:
                raise ValueError("demo requires an audit JSON or CSV input")
            rows = filter_suppressed(_load_rows(args.input), load_suppression())
            if args.dry_run:
                print("Dry run: {} unsuppressed leads considered; no pages written.".format(len(rows)))
                return 0
            demo_config = settings.get("demo", {})
            general_config = settings.get("general", {})
            demo_brand = args.brand or demo_config.get("brand", "LeadKit")
            demo_theme = args.theme or demo_config.get("theme", "generic")
            demo_out = args.out or demo_config.get("output_dir", "demos")
            country_code = args.cc or str(general_config.get("country_code", "91"))
            min_score = args.min_score if args.min_score is not None else int(demo_config.get("min_score", 80))
            count = generate_demos(rows, demo_brand, demo_theme, demo_out, country_code, min_score)
            print("Generated {} local demo pages -> {}/".format(count, demo_out))
            return 0
        if args.command == "pitch":
            if not args.input:
                raise ValueError("pitch requires an audit JSON or CSV input")
            if not args.sender.strip() or not args.brand.strip():
                raise ValueError("pitch requires --sender and --brand")
            rows = filter_suppressed(_load_rows(args.input), load_suppression())
            outreach_config = settings.get("outreach", {})
            pitch_config = settings.get("pitch", {})
            general_config = settings.get("general", {})
            daily_cap = args.daily_cap if args.daily_cap is not None else int(outreach_config.get("daily_cap", 30))
            cooldown = args.cooldown_days if args.cooldown_days is not None else int(outreach_config.get("cooldown_days", 30))
            state_path = args.state_path or outreach_config.get("state_path", "outreach-state.json")
            language = args.language or pitch_config.get("language", "en")
            country_code = args.cc or str(general_config.get("country_code", "91"))
            min_score = args.min_score if args.min_score is not None else int(pitch_config.get("min_score", 40))
            demo_base = args.demo_base or pitch_config.get("demo_base", "")
            pitch_out = args.out or pitch_config.get("output", "pitches.csv")
            if args.dry_run:
                print("Dry run: {} unsuppressed leads considered; no drafts or links written.".format(len(rows)))
                return 0
            pitches = prepare_pitches(
                rows, args.sender, args.brand, language, country_code,
                demo_base, min_score, load_suppression(), str(state_path),
                daily_cap, cooldown)
            count = write_pitches(pitch_out, pitches)
            print("Prepared {} outreach drafts -> {}".format(count, pitch_out))
            if args.walk:
                confirmed = walk_pitches(pitches, str(state_path), daily_cap, cooldown)
                print("Manually confirmed sends: {}".format(confirmed))
            return 0
        if args.command == "run":
            if not args.city or not args.category:
                raise ValueError("run requires --city and --category")
            if not args.sender.strip() or not args.brand.strip():
                raise ValueError("run requires --sender and --brand")
            discovery_config = settings.get("discovery", {})
            provider = args.provider or discovery_config.get("provider", "osm")
            if provider != "osm":
                raise ValueError("{} provider is not implemented".format(provider))
            if args.dry_run:
                print("Dry run: would discover {} leads in {} and run audit, demo and pitch stages; no network or files.".format(args.category, args.city))
                return 0
            audit_config = settings.get("audit", {})
            outreach_config = settings.get("outreach", {})
            demo_config = settings.get("demo", {})
            pitch_config = settings.get("pitch", {})
            general_config = settings.get("general", {})
            radius = args.radius if args.radius is not None else float(discovery_config.get("radius_km", 8))
            pagespeed_key = args.pagespeed_key or os.environ.get("PAGESPEED_API_KEY", "")
            summary = run_pipeline(
                city=args.city, category=args.category, radius_km=radius,
                provider=provider, api_key="",
                country_code=args.cc or str(general_config.get("country_code", "91")),
                sender=args.sender, brand=args.brand,
                theme=args.theme or demo_config.get("theme", "generic"),
                language=args.language or pitch_config.get("language", "en"),
                output_dir=args.out_dir or general_config.get("output_dir", "leadkit-output"),
                min_demo_score=args.min_demo_score if args.min_demo_score is not None else int(demo_config.get("min_score", 80)),
                min_pitch_score=args.min_pitch_score if args.min_pitch_score is not None else int(pitch_config.get("min_score", 40)),
                timeout=int(audit_config.get("timeout_seconds", 12)),
                cache_ttl_days=int(audit_config.get("cache_ttl_days", 7)),
                allow_local=args.allow_local, weights=audit_config.get("weights", {}),
                daily_cap=args.daily_cap if args.daily_cap is not None else int(outreach_config.get("daily_cap", 30)),
                cooldown_days=args.cooldown_days if args.cooldown_days is not None else int(outreach_config.get("cooldown_days", 30)),
                state_path=args.state_path or outreach_config.get("state_path", "outreach-state.json"),
                demo_base=args.demo_base or pitch_config.get("demo_base", ""),
                pagespeed_key=pagespeed_key, walk=args.walk)
            print("Pipeline complete: {}".format(", ".join("{}={}".format(k, v) for k, v in summary.items())))
            return 0
        if args.command == "discover":
            discovery_config = settings.get("discovery", {})
            radius = args.radius if args.radius is not None else float(discovery_config.get("radius_km", 8))
            limit = args.limit if args.limit is not None else int(discovery_config.get("limit", 300))
            provider = args.provider or discovery_config.get("provider", "osm")
            if not args.csv_path and provider != "osm":
                raise ValueError("{} provider is not implemented".format(provider))
            if args.dry_run and not args.csv_path:
                if not args.city or not args.category:
                    raise ValueError("discover requires --city and --category (or --csv)")
                print("Dry run: would discover {} in {} within {} km; no network or files.".format(
                    args.category, args.city, radius))
                return 0
            if args.csv_path:
                rows = read_leads(args.csv_path)
            else:
                if not args.city or not args.category:
                    raise ValueError("discover requires --city and --category (or --csv)")
                if provider != "osm":
                    raise ValueError("This provider cannot be used for persistent lead exports under its terms")
                mirrors = discovery_config.get("mirrors")
                cache_dir = discovery_config.get("cache_dir")
                if mirrors is None and cache_dir is None and limit == 300:
                    rows = discover_osm(args.city, args.category, radius)
                else:
                    rows = discover_osm(args.city, args.category, radius, limit,
                                        mirrors=mirrors or OVERPASS_MIRRORS, cache_dir=cache_dir)
            rows = filter_suppressed(rows, load_suppression())
            if args.dry_run:
                print("Dry run: {} unsuppressed leads found; no output written.".format(len(rows)))
                return 0
            count = write_leads(args.out, rows)
            no_website = sum(1 for row in rows if not str(row.get("website", "")).strip())
            if count == 0:
                print("Found 0 businesses. Wrote an empty leads file to {}.".format(args.out))
            else:
                print("Found {} businesses; {} have no website. Wrote {}.".format(
                    count, no_website, args.out))
            return 0
        print("{} is being implemented in the next delivery phase.".format(args.command),
              file=sys.stderr)
        return 2
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print("leadkit: {}".format(exc), file=sys.stderr)
        if getattr(args, "verbose", False):
            import traceback
            traceback.print_exc()
        return 1
