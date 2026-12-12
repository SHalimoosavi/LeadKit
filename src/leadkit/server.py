"""Authenticated loopback-only local API and static app server."""
from __future__ import annotations

import csv
import hmac
import io
import json
import secrets
import sqlite3
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlsplit

from .auditor import AuditCache, SafeAuditor, audit_lead
from .auto_engine import LeadStore
from .discovery import OVERPASS_MIRRORS, discover_osm
from .outreach import prepare_pitches
from .outreach_guard import OutreachGuard
from .suppression import filter_suppressed, load_suppression, update_suppression

MAX_BODY_BYTES = 1_048_576
ALLOWED_STATUSES = {"new", "contacted", "replied", "won", "lost"}
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _db_path(config: Mapping[str, Any]) -> str:
    auto = config.get("auto", {})
    return str(auto.get("database_path", "~/.leadkit/leads.sqlite3"))


def _guard_settings(config: Mapping[str, Any]) -> Dict[str, Any]:
    outreach = config.get("outreach", {})
    return {
        "state_path": str(outreach.get("state_path", "~/.leadkit/outreach-state.json")),
        "daily_cap": int(outreach.get("daily_cap", 30)),
        "cooldown_days": int(outreach.get("cooldown_days", 30)),
    }


def _lead_by_id(store: LeadStore, lead_id: str) -> Optional[Dict[str, Any]]:
    for row in store.list_leads():
        if row.get("lead_id") == lead_id or row.get("id") == lead_id:
            return row
    return None


class _LocalHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: Tuple[str, int], token: str, db_path: str,
                 config: Mapping[str, Any], max_body_bytes: int) -> None:
        super().__init__(address, _Handler)
        self.token = token
        self.db_path = db_path
        self.config = dict(config)
        self.max_body_bytes = max_body_bytes


class _Handler(BaseHTTPRequestHandler):
    server: _LocalHTTPServer
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: object) -> None:
        # Avoid writing lead names, paths, tokens or request bodies to terminal logs.
        return

    def _send_json(self, status: int, payload: Mapping[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        origin = getattr(self, "_allowed_origin", None)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()
        self.wfile.write(body)

    def _send_text(self, status: int, body: bytes, content_type: str,
                   extra: Optional[Mapping[str, str]] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def _validate_host_and_origin(self) -> bool:
        host_header = self.headers.get("Host", "")
        try:
            host = urlsplit("//" + host_header)
            hostname = (host.hostname or "").lower()
            port = host.port
        except ValueError:
            hostname, port = "", None
        if hostname not in LOOPBACK_HOSTS or (port is not None and port != self.server.server_port):
            self._send_json(403, {"error": "Host header is not allowed"})
            return False
        origin = self.headers.get("Origin")
        self._allowed_origin = None
        if origin:
            try:
                parsed = urlsplit(origin)
                origin_host = (parsed.hostname or "").lower()
                origin_port = parsed.port
            except ValueError:
                origin_host, origin_port, parsed = "", None, None
            if (parsed is None or parsed.scheme != "http" or origin_host not in LOOPBACK_HOSTS
                    or origin_port not in (None, self.server.server_port)
                    or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
                self._send_json(403, {"error": "Origin is not allowed"})
                return False
            self._allowed_origin = origin
        return True

    def _authenticated(self) -> bool:
        authorization = self.headers.get("Authorization", "")
        supplied = authorization[7:].strip() if authorization.startswith("Bearer ") else ""
        if not supplied:
            supplied = self.headers.get("X-LeadKit-Token", "")
        if not hmac.compare_digest(supplied, self.server.token):
            self._send_json(401, {"error": "A valid local API token is required"})
            return False
        return True

    def _read_json(self) -> Dict[str, Any]:
        if self.headers.get("Transfer-Encoding"):
            raise ValueError("Chunked request bodies are not supported")
        raw_length = self.headers.get("Content-Length", "0")
        try:
            length = int(raw_length)
        except ValueError as exc:
            raise ValueError("Invalid Content-Length") from exc
        if length < 0 or length > self.server.max_body_bytes:
            raise OverflowError("Request body exceeds the configured size limit")
        if length == 0:
            return {}
        if self.headers.get_content_type() != "application/json":
            raise ValueError("Content-Type must be application/json")
        raw = self.rfile.read(length)
        if len(raw) != length:
            raise ValueError("Incomplete request body")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError("Request body must be valid UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("Request JSON must be an object")
        return payload

    def _api(self, method: str) -> None:
        if not self._validate_host_and_origin() or not self._authenticated():
            return
        parsed = urlsplit(self.path)
        path = parsed.path
        try:
            if method == "GET" and path == "/api/health":
                self._send_json(200, {"ok": True, "service": "LeadKit local API"})
                return
            if method == "GET" and path == "/api/suppress":
                self._send_json(200, {"values": sorted(load_suppression())})
                return
            if method == "GET" and path == "/api/today":
                settings = _guard_settings(self.server.config)
                guard = OutreachGuard(**settings)
                daily = guard.daily_status()
                with LeadStore(self.server.db_path) as store:
                    rows = filter_suppressed(store.list_leads(), load_suppression())
                eligible = guard.filter(rows)
                self._send_json(200, {"daily": daily,
                                      "next_lead": eligible[0] if eligible else None})
                return
            if method == "GET" and path == "/api/leads":
                query = urllib.parse.parse_qs(parsed.query)
                limit = max(0, min(500, int(query.get("limit", ["0"])[0])))
                with LeadStore(self.server.db_path) as store:
                    rows = filter_suppressed(store.list_leads(limit), load_suppression())
                self._send_json(200, {"leads": rows})
                return
            if path.startswith("/api/leads/") and method in ("GET", "PATCH"):
                lead_id = urllib.parse.unquote(path[len("/api/leads/"):]).strip("/")
                if not lead_id or "/" in lead_id:
                    self._send_json(404, {"error": "Lead not found"})
                    return
                with LeadStore(self.server.db_path) as store:
                    row = _lead_by_id(store, lead_id)
                    if row is None:
                        self._send_json(404, {"error": "Lead not found"})
                        return
                    if method == "GET":
                        self._send_json(200, {"lead": row})
                        return
                    payload = self._read_json()
                    status = str(payload.get("status", "")).strip().lower()
                    if status not in ALLOWED_STATUSES:
                        raise ValueError("Status must be one of: {}".format(", ".join(sorted(ALLOWED_STATUSES))))
                    store.connection.execute("UPDATE leads SET status=? WHERE lead_id=?", (status, lead_id))
                    store.connection.commit()
                    updated = _lead_by_id(store, lead_id)
                self._send_json(200, {"lead": updated})
                return
            if method == "POST":
                payload = self._read_json()
                if path == "/api/settings":
                    daily_cap = int(payload.get("daily_cap", 30))
                    if daily_cap < 1 or daily_cap > 500:
                        raise ValueError("Daily cap must be between 1 and 500")
                    outreach_config = self.server.config.setdefault("outreach", {})
                    outreach_config["daily_cap"] = daily_cap
                    self._send_json(200, {"saved": True, "daily_cap": daily_cap})
                    return
                if path == "/api/import":
                    incoming = payload.get("leads")
                    if not isinstance(incoming, list) or len(incoming) > 500:
                        raise ValueError("Import must contain a leads array with at most 500 rows")
                    safe_rows = filter_suppressed(
                        [row for row in incoming if isinstance(row, dict) and str(row.get("name", "")).strip()],
                        load_suppression())
                    stored = []
                    with LeadStore(self.server.db_path) as store:
                        for row in safe_rows:
                            item = dict(row)
                            status = str(item.get("status", "new")).lower()
                            item.update({"kind": str(item.get("kind", "supply")),
                                         "source": "import", "status": status if status in ALLOWED_STATUSES else "new",
                                         "score": int(item.get("score", 0) or 0),
                                         "title": item.get("title") or item.get("name", "")})
                            stored.append(store.upsert(item))
                    self._send_json(200, {"imported": len(stored), "ids": stored})
                    return
                if path == "/api/discover":
                    city = str(payload.get("city", "")).strip()
                    category = str(payload.get("category", "")).strip()
                    if not city or not category:
                        raise ValueError("City and category are required")
                    discovery_config = self.server.config.get("discovery", {})
                    radius = float(payload.get("radius_km", discovery_config.get("radius_km", 8)))
                    limit = int(payload.get("limit", discovery_config.get("limit", 300)))
                    mirrors = discovery_config.get("mirrors", list(OVERPASS_MIRRORS))
                    rows = discover_osm(city, category, radius, limit,
                                        mirrors=mirrors, cache_dir=discovery_config.get("cache_dir"))
                    rows = filter_suppressed(rows, load_suppression())
                    stored = []
                    with LeadStore(self.server.db_path) as store:
                        for row in rows:
                            item = dict(row)
                            item.update({"kind": "supply", "source": "osm", "status": "new",
                                         "score": 100, "title": row.get("name", ""),
                                         "source_url": row.get("maps_url", ""),
                                         "url": row.get("maps_url", "")})
                            stored.append(store.upsert(item))
                    self._send_json(200, {"found": len(rows), "stored": len(stored), "ids": stored})
                    return
                if path == "/api/audit":
                    lead_id = str(payload.get("lead_id", "")).strip()
                    with LeadStore(self.server.db_path) as store:
                        lead = _lead_by_id(store, lead_id)
                    if lead is None:
                        self._send_json(404, {"error": "Lead not found"})
                        return
                    audit_config = self.server.config.get("audit", {})
                    auditor = SafeAuditor(timeout=int(audit_config.get("timeout_seconds", 12)))
                    cache_path = str(audit_config.get("cache_path", "~/.leadkit/audit-cache.sqlite3"))
                    cache = AuditCache(str(Path(cache_path).expanduser()),
                                       ttl_days=int(audit_config.get("cache_ttl_days", 7)))
                    result = audit_lead(lead, auditor, cache, audit_config.get("weights", {}))
                    self._send_json(200, {"audit": result})
                    return
                if path == "/api/outreach/confirm":
                    lead_id = str(payload.get("lead_id", "")).strip()
                    with LeadStore(self.server.db_path) as store:
                        lead = _lead_by_id(store, lead_id)
                    if lead is None:
                        self._send_json(404, {"error": "Lead not found"})
                        return
                    guard = OutreachGuard(**_guard_settings(self.server.config))
                    try:
                        guard.record_sent(lead)
                    except RuntimeError as exc:
                        self._send_json(409, {"error": str(exc)})
                        return
                    self._send_json(200, {"confirmed": True, "daily": guard.daily_status()})
                    return
                if path == "/api/outreach/cancel":
                    lead_id = str(payload.get("lead_id", "")).strip()
                    with LeadStore(self.server.db_path) as store:
                        lead = _lead_by_id(store, lead_id)
                    if lead is None:
                        self._send_json(404, {"error": "Lead not found"})
                        return
                    guard = OutreachGuard(**_guard_settings(self.server.config))
                    cancelled = guard.cancel_reservation(lead)
                    self._send_json(200, {"cancelled": cancelled, "daily": guard.daily_status()})
                    return
                if path == "/api/pitch":
                    lead_id = str(payload.get("lead_id", "")).strip()
                    sender = str(payload.get("sender", "")).strip()
                    brand = str(payload.get("brand", "")).strip()
                    language = str(payload.get("language", "en"))
                    if not sender or not brand:
                        raise ValueError("Sender and brand are required")
                    with LeadStore(self.server.db_path) as store:
                        lead = _lead_by_id(store, lead_id)
                    if lead is None:
                        self._send_json(404, {"error": "Lead not found"})
                        return
                    settings = _guard_settings(self.server.config)
                    guard = OutreachGuard(**settings)
                    if language not in ("en", "hinglish", "hi", "te"):
                        raise ValueError("Language must be en, hinglish, hi or te")
                    if not filter_suppressed([lead], load_suppression()):
                        guard.cancel_reservation(lead)
                        self._send_json(200, {"draft": None, "blocked": True, "reserved": False})
                        return
                    existing_draft = guard.get_reservation(lead)
                    if existing_draft:
                        self._send_json(200, {"draft": existing_draft, "blocked": False, "reserved": True})
                        return
                    general = self.server.config.get("general", {})
                    pitch_lead = dict(lead)
                    pitch_lead["status"] = "no_website" if not str(lead.get("website", "")).strip() else "live"
                    drafts = prepare_pitches(
                        [pitch_lead], sender, brand, language=language,
                        country_code=str(general.get("country_code", "91")), min_score=0,
                        suppressed=load_suppression(), **settings)
                    if not drafts:
                        self._send_json(200, {"draft": None, "blocked": True, "reserved": False})
                        return
                    try:
                        reserved_draft = guard.reserve(lead, drafts[0])
                    except RuntimeError:
                        self._send_json(200, {"draft": None, "blocked": True, "reserved": False})
                        return
                    self._send_json(200, {"draft": reserved_draft, "blocked": False, "reserved": True})
                    return
                if path == "/api/suppress":
                    action = str(payload.get("action", "add"))
                    value = str(payload.get("value", "")).strip()
                    if action not in ("add", "remove") or not value:
                        raise ValueError("Provide action add/remove and a suppression value")
                    update_suppression(action, value)
                    self._send_json(200, {"updated": True, "action": action})
                    return
                self._send_json(404, {"error": "API route not found"})
                return
            if method == "GET" and path == "/api/export":
                query = urllib.parse.parse_qs(parsed.query)
                export_format = query.get("format", ["json"])[0].lower()
                with LeadStore(self.server.db_path) as store:
                    rows = filter_suppressed(store.list_leads(), load_suppression())
                rows = OutreachGuard(**_guard_settings(self.server.config)).filter(rows)
                if export_format == "csv":
                    output = io.StringIO()
                    columns = ("id", "name", "phone", "email", "city", "category", "status", "score")
                    writer = csv.DictWriter(output, fieldnames=columns)
                    writer.writeheader()
                    for row in rows:
                        writer.writerow({key: row.get(key, "") for key in columns})
                    self._send_text(200, output.getvalue().encode("utf-8"), "text/csv; charset=utf-8",
                                    {"Content-Disposition": 'attachment; filename="leadkit-export.csv"'})
                elif export_format == "json":
                    self._send_json(200, {"leads": rows})
                else:
                    raise ValueError("Export format must be json or csv")
                return
            self._send_json(404, {"error": "API route not found"})
        except OverflowError as exc:
            self._send_json(413, {"error": str(exc)})
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
        except (OSError, RuntimeError, sqlite3.Error) as exc:
            self._send_json(500, {"error": str(exc)})

    def do_OPTIONS(self) -> None:
        if not self._validate_host_and_origin():
            return
        self.send_response(204)
        self.send_header("Content-Length", "0")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-LeadKit-Token")
        self.send_header("Access-Control-Max-Age", "300")
        origin = getattr(self, "_allowed_origin", None)
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
        self.end_headers()

    def do_GET(self) -> None:
        if not self._validate_host_and_origin():
            return
        if self.path == "/":
            self.send_response(302)
            self.send_header("Location", "/app/")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.path.startswith("/api/"):
            self._api("GET")
            return
        self._static()

    def do_POST(self) -> None:
        self._api("POST")

    def do_PATCH(self) -> None:
        self._api("PATCH")

    def _static(self) -> None:
        if not self._validate_host_and_origin():
            return
        root = (Path(__file__).parent / "app").resolve()
        path = urlsplit(self.path).path
        if path == "/app" or path == "/app/":
            relative = "index.html"
        elif path.startswith("/app/"):
            relative = urllib.parse.unquote(path[len("/app/"):])
        else:
            self._send_json(404, {"error": "Not found"})
            return
        candidate = (root / relative).resolve()
        if candidate != root and root not in candidate.parents:
            self._send_json(403, {"error": "Static path is not allowed"})
            return
        if not candidate.is_file():
            self._send_json(404, {"error": "Static file not found"})
            return
        try:
            body = candidate.read_bytes()
        except OSError:
            self._send_json(404, {"error": "Static file not found"})
            return
        import mimetypes
        self._send_text(200, body, mimetypes.guess_type(candidate.name)[0] or "application/octet-stream")


def create_server(host: str = "127.0.0.1", port: int = 8765, db_path: Optional[str] = None,
                  config: Optional[Mapping[str, Any]] = None, token: Optional[str] = None,
                  max_body_bytes: int = MAX_BODY_BYTES) -> Tuple[_LocalHTTPServer, str]:
    """Create, but do not start, the local server. Only loopback bind addresses are allowed."""
    if host not in LOOPBACK_HOSTS:
        raise ValueError("LeadKit server may bind only to loopback addresses")
    if port < 0 or port > 65535:
        raise ValueError("Port must be between 0 and 65535")
    if max_body_bytes < 1:
        raise ValueError("Request body limit must be positive")
    settings = dict(config or {})
    database = db_path or _db_path(settings)
    api_token = token or secrets.token_urlsafe(32)
    return _LocalHTTPServer((host, port), api_token, database, settings, max_body_bytes), api_token


def serve(host: str = "127.0.0.1", port: int = 8765, db_path: Optional[str] = None,
          config: Optional[Mapping[str, Any]] = None) -> None:
    server, token = create_server(host, port, db_path, config)
    actual_host, actual_port = server.server_address[:2]
    display_host = "127.0.0.1" if actual_host in ("0.0.0.0", "") else str(actual_host)
    print("LeadKit dashboard: http://{}:{}/app/".format(display_host, actual_port), flush=True)
    print("Local API token: {}".format(token), flush=True)
    print("Press Ctrl+C to stop the local server.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
