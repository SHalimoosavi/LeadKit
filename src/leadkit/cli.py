"""Command-line interface for LeadKit."""
from __future__ import annotations
import argparse
import csv
import json
import sys
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from . import __version__
from .config import load_config, merge_config
from .csvio import read_leads, write_leads
from .discovery import discover_osm
from .providers.google_places import discover_google_places

NOTICE = ("Compliance reminder: use public business information responsibly. Consider the India "
          "DPDP Act, GDPR where applicable, WhatsApp Business policies, and local anti-spam rules. "
          "This is general information, not legal advice. LeadKit never sends messages automatically.")


def _notice_marker() -> Path:
    """Return the per-user notice marker path, honoring XDG_CONFIG_HOME."""
    config_home = os.environ.get("XDG_CONFIG_HOME")
    root = Path(config_home).expanduser() if config_home else Path.home() / ".config"
    return root / "leadkit" / ".notice-shown"


def _show_notice_once() -> None:
    """Show the compliance notice without making an unwritable config dir fatal."""
    marker = _notice_marker()
    if marker.exists():
        return
    print(NOTICE, file=sys.stderr)
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("shown\n", encoding="utf-8")
    except OSError:
        # A read-only home/config directory must not prevent the requested command.
        return


def _is_read_only(args: argparse.Namespace) -> bool:
    if args.command == "stats":
        return True
    if args.command == "suppress" and args.action == "list":
        return True
    if bool(getattr(args, "dry_run", False)):
        return True
    return False


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="leadkit", description="Free, local-first lead toolkit.")
    parser.add_argument("--version", action="version", version="leadkit {}".format(__version__))
    parser.add_argument("--config", default="leadkit.toml")
    parser.add_argument("--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    discover = sub.add_parser("discover", help="discover businesses without a listed website")
    discover.add_argument("--city")
    discover.add_argument("--category")
    discover.add_argument("--radius", type=float, default=15)
    discover.add_argument("--csv", dest="csv_path")
    discover.add_argument("--provider", choices=("osm", "google-places"), default="osm")
    discover.add_argument("--api-key", default=None, help="Google Places API key; optional provider only")
    discover.add_argument("--out", default="leads.csv")
    discover.add_argument("--dry-run", action="store_true")
    audit = sub.add_parser("audit", help="audit imported or discovered leads")
    audit.add_argument("input", nargs="?")
    audit.add_argument("--out", default="audit")
    audit.add_argument("--limit", type=int, default=0)
    audit.add_argument("--dry-run", action="store_true")
    demo = sub.add_parser("demo", help="generate a local preview website")
    demo.add_argument("input", nargs="?")
    demo.add_argument("--brand", default="LeadKit")
    demo.add_argument("--theme", choices=("clinic", "restaurant", "salon", "gym", "coaching", "generic"), default="generic")
    demo.add_argument("--out", default="demos")
    demo.add_argument("--dry-run", action="store_true")
    pitch = sub.add_parser("pitch", help="prepare opt-out-aware outreach drafts")
    pitch.add_argument("input", nargs="?")
    pitch.add_argument("--sender", default="")
    pitch.add_argument("--brand", default="")
    pitch.add_argument("--language", choices=("en", "hinglish", "hi", "te"), default="en")
    pitch.add_argument("--walk", action="store_true")
    pitch.add_argument("--dry-run", action="store_true")
    run = sub.add_parser("run", help="run the complete lead pipeline")
    run.add_argument("--city")
    run.add_argument("--category")
    run.add_argument("--radius", type=float, default=15)
    run.add_argument("--dry-run", action="store_true")
    suppress = sub.add_parser("suppress", help="manage the local do-not-contact list")
    suppress.add_argument("action", choices=("add", "remove", "list"))
    suppress.add_argument("value", nargs="?")
    stats = sub.add_parser("stats", help="summarise local lead data")
    stats.add_argument("input", nargs="?", default="audit.json")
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
    path = Path("data/suppression.txt")
    path.parent.mkdir(parents=True, exist_ok=True)
    values = set(path.read_text(encoding="utf-8").splitlines()) if path.exists() else set()
    if args.action == "list":
        for value in sorted(values):
            print(value)
        return 0
    if not args.value:
        raise ValueError("suppress {} requires a phone, email, or lead ID".format(args.action))
    value = args.value.strip().lower()
    if args.action == "add":
        values.add(value)
    else:
        values.discard(value)
    path.write_text("\n".join(sorted(values)) + ("\n" if values else ""), encoding="utf-8")
    print("{} suppression entry.".format("Added" if args.action == "add" else "Removed"))
    return 0


def _stats(path: str) -> int:
    rows = _load_rows(path)
    counts: Dict[str, int] = {}
    for row in rows:
        status = str(row.get("status", "unknown"))
        counts[status] = counts.get(status, 0) + 1
    print("Leads: {}".format(len(rows)))
    for status, count in sorted(counts.items()):
        print("{}: {}".format(status, count))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        config = load_config(args.config)
        merge_config(config, {k: v for k, v in vars(args).items()
                              if k not in ("config", "command") and v is not None})
        if not _is_read_only(args):
            _show_notice_once()
        if args.command == "suppress":
            return _suppression(args)
        if args.command == "stats":
            return _stats(args.input)
        if args.command == "discover":
            if args.csv_path:
                rows = read_leads(args.csv_path)
            else:
                if not args.city or not args.category:
                    raise ValueError("discover requires --city and --category (or --csv)")
                if args.provider == "osm":
                    rows = discover_osm(args.city, args.category, args.radius)
                else:
                    key = args.api_key or os.environ.get("GOOGLE_PLACES_API_KEY", "")
                    rows = discover_google_places(args.city, args.category, args.radius, key)
            if args.dry_run:
                print("Dry run: {} leads found; no output written.".format(len(rows)))
                return 0
            count = write_leads(args.out, rows)
            print("Discovered/imported {} leads -> {}".format(count, args.out))
            return 0
        print("{} is being implemented in the next delivery phase.".format(args.command),
              file=sys.stderr)
        return 2
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print("leadkit: {}".format(exc), file=sys.stderr)
        return 1
