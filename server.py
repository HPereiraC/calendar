#!/usr/bin/env python3
"""Backend HTTP / WSGI léger pour MasterCal.

Expose sans framework externe :
- GET /api/ics?level=M1&parcours=STL&ue=UM4IN500:1,UM4IN800:4&general=1&cancelled=keep&clean=0
- GET /api/catalog   -> catalogue JSON M1/M2 des parcours, UEs et groupes (cache 30 min)
- GET /api/health    -> état du service
- GET /*             -> fichiers statiques de docs/

Optimisations intégrées :
- Cache TTL en mémoire sur les flux CalDAV déjà parsés (15 min) et sur le catalogue (30 min).
- Validation conditionnelle ETag / If-None-Match (HTTP 304 Not Modified).
- Compression gzip automatique lorsque le client l'accepte.
- Compatible lancement direct (`python3 server.py`) ou WSGI (`gunicorn server:application`).
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import logging
import mimetypes
import os
import re
import threading
import time
from pathlib import Path
from socketserver import ThreadingMixIn
from typing import Any, Callable, Iterable
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer

from src.caldav_resolver import SPECIALTIES, CalDAVFetcher, normalize_specialty
from src.parser_filter import CourseFilterSpec
from src.service import CalendarService, ScheduleRequest

logger = logging.getLogger("mastercal-api")

ROOT_DIR = Path(__file__).resolve().parent
DOCS_DIR = ROOT_DIR / "docs"

MAX_UES_PER_REQUEST = 20
MAX_QUERY_STRING_BYTES = 2048
MAX_UE_PARAM_CHARS = 1024
MAX_GROUP_NUMBER = 99
MAX_ROOM_CHARS = 80
MIN_ACADEMIC_YEAR = 2017
MAX_ACADEMIC_YEAR = 2035
GZIP_MIN_BYTES = 512
DEFAULT_FEED_CACHE_TTL = float(os.environ.get("FEED_CACHE_TTL", "900"))       # 15 min
DEFAULT_CATALOG_CACHE_TTL = float(os.environ.get("CATALOG_CACHE_TTL", "1800"))  # 30 min

_RE_VALID_UE_CODE = re.compile(r"^[A-Z0-9_-]{2,24}$")
_RE_VALID_YEAR = re.compile(r"^(\d{4})(?:-\d{4})?$")
_RE_VALID_ROOM = re.compile(r"^[^\x00-\x1f\x7f<>]{1,80}$")
HTML_CSP = (
    "default-src 'none'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "connect-src 'self'; "
    "base-uri 'none'; "
    "form-action 'none'; "
    "frame-ancestors 'none'"
)


def parse_ue_query_param(raw_ue: str) -> list[CourseFilterSpec]:
    """Parse et valide strictement `ue=UM4IN500:1,UM4IN800:4,ANGLAIS` en CourseFilterSpec."""
    if len(raw_ue) > MAX_UE_PARAM_CHARS:
        raise ValueError("Paramètre 'ue' trop long.")

    specs: list[CourseFilterSpec] = []
    seen: set[tuple[str, int | None]] = set()

    for token in raw_ue.split(","):
        item = token.strip()
        if not item:
            continue

        if ":" in item:
            code_part, group_part = item.split(":", 1)
            code = code_part.strip().upper()
            grp_str = group_part.strip()
            if grp_str in ("", "*", "all", "ALL"):
                group = None
            else:
                if not grp_str.isdigit():
                    raise ValueError("Numéro de groupe invalide.")
                group = int(grp_str)
                if group < 1 or group > MAX_GROUP_NUMBER:
                    raise ValueError("Numéro de groupe hors limites.")
        else:
            code = item.upper()
            group = None

        if not _RE_VALID_UE_CODE.match(code):
            raise ValueError("Code UE invalide.")

        dedup_key = (code, group)
        if dedup_key not in seen:
            seen.add(dedup_key)
            specs.append(CourseFilterSpec(code=code, group=group))

    if len(specs) > MAX_UES_PER_REQUEST:
        raise ValueError(f"Trop d'UEs demandées (maximum {MAX_UES_PER_REQUEST}).")
    return specs


def _validate_academic_year(raw_year: str) -> str:
    val = raw_year.strip().lower()
    if not val or val == "auto":
        return "auto"
    match = _RE_VALID_YEAR.match(val)
    if not match:
        raise ValueError("Paramètre 'year' invalide.")
    start_year = int(match.group(1))
    if start_year < MIN_ACADEMIC_YEAR or start_year > MAX_ACADEMIC_YEAR:
        raise ValueError("Année universitaire hors plage autorisée.")
    return val


def _validate_room_param(raw_room: str) -> str | None:
    cleaned = raw_room.strip()
    if not cleaned:
        return None
    if len(cleaned) > MAX_ROOM_CHARS or not _RE_VALID_ROOM.match(cleaned):
        raise ValueError("Paramètre 'anglais_room' invalide.")
    return cleaned


def _parse_bool_flag(values: list[str] | None, default: bool) -> bool:
    if not values:
        return default
    return values[0].strip().lower() in ("1", "true", "yes", "on")


def _compute_etag(payload: bytes) -> str:
    return f'"{hashlib.sha256(payload).hexdigest()[:16]}"'


class MasterCalBackend:
    """Application WSGI thread-safe avec cache TTL, Stale-While-Revalidate, ETag et gzip."""

    def __init__(
        self,
        service: CalendarService | None = None,
        docs_dir: Path = DOCS_DIR,
        catalog_ttl: float = DEFAULT_CATALOG_CACHE_TTL,
        persist_catalog: bool = False,
        enable_background_refresh: bool = True,
    ) -> None:
        if service is None:
            local_dir = os.environ.get("LOCAL_ICS_DIR") or None
            fetcher = CalDAVFetcher(
                local_dir=local_dir,
                cache_ttl_seconds=DEFAULT_FEED_CACHE_TTL,
            )
            service = CalendarService(fetcher=fetcher, parsed_cache_ttl=DEFAULT_FEED_CACHE_TTL)

        self.service = service
        self.docs_dir = docs_dir.resolve()
        self.catalog_ttl = catalog_ttl
        self.persist_catalog = persist_catalog
        self.enable_background_refresh = enable_background_refresh

        self._catalog_lock = threading.Lock()
        self._catalog_cache: tuple[float, bytes] | None = None
        self._refreshing_catalog = False

        # Précharge docs/catalog.json en RAM dès l'instanciation (< 1 ms)
        static_path = self.docs_dir / "catalog.json"
        if static_path.is_file():
            try:
                raw_bytes = static_path.read_bytes()
                # ts = 0.0 -> servi instantanément, puis rafraîchi en tâche de fond
                self._catalog_cache = (0.0, raw_bytes)
            except OSError:
                pass

    def _refresh_catalog_worker(self) -> None:
        """Met à jour le catalogue et préchauffe les 20 flux CalDAV sans bloquer les requêtes."""
        try:
            catalog = self.service.build_catalog("auto")
            if any(catalog["parcours"].values()):
                compact = json.dumps(catalog, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                with self._catalog_lock:
                    self._catalog_cache = (time.monotonic(), compact)
                if self.persist_catalog:
                    target = self.docs_dir / "catalog.json"
                    tmp = self.docs_dir / ".catalog.json.tmp"
                    tmp.write_text(
                        json.dumps(catalog, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    tmp.replace(target)
                logger.info("Catalogue rafraîchi en tâche de fond (%d octets).", len(compact))
        except Exception as exc:
            logger.warning("Rafraîchissement du catalogue en arrière-plan ignoré : %s", exc)
        finally:
            with self._catalog_lock:
                self._refreshing_catalog = False

    def start_background_warmup(self) -> None:
        """Déclenche au plus un thread de rafraîchissement non bloquant (anti thundering herd)."""
        if not self.enable_background_refresh:
            return
        with self._catalog_lock:
            if self._refreshing_catalog:
                return
            self._refreshing_catalog = True
        thread = threading.Thread(
            target=self._refresh_catalog_worker,
            name="mastercal-catalog-warmup",
            daemon=True,
        )
        thread.start()

    def _get_catalog_json_bytes(self) -> bytes:
        """Retourne le catalogue en < 1 ms (Stale-While-Revalidate) sans jamais bloquer l'UI."""
        with self._catalog_lock:
            cached = self._catalog_cache

        if cached is not None:
            ts, payload = cached
            if (time.monotonic() - ts) >= self.catalog_ttl:
                self.start_background_warmup()
            return payload

        # Premier démarrage sans aucun catalog.json sur disque -> calcul synchrone unique
        catalog = self.service.build_catalog("auto")
        if any(catalog["parcours"].values()):
            payload = json.dumps(catalog, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            with self._catalog_lock:
                self._catalog_cache = (time.monotonic(), payload)
            return payload
        raise RuntimeError("Catalogue indisponible (CalDAV injoignable et aucun catalog.json local).")

    def _base_headers(self, include_cors: bool = True) -> list[tuple[str, str]]:
        headers = [
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "no-referrer"),
            ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
        ]
        if include_cors:
            headers.extend(
                [
                    ("Access-Control-Allow-Origin", "*"),
                    ("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS"),
                    ("Access-Control-Allow-Headers", "Content-Type"),
                ]
            )
        return headers

    def _respond(
        self,
        environ: dict[str, Any],
        start_response: Callable[..., Any],
        status: str,
        body: bytes,
        content_type: str,
        extra_headers: list[tuple[str, str]] | None = None,
        head_only: bool = False,
        enable_etag: bool = False,
        include_cors: bool = True,
    ) -> Iterable[bytes]:
        headers = self._base_headers(include_cors=include_cors)
        if extra_headers:
            headers.extend(extra_headers)

        # Validation conditionnelle ETag / 304 Not Modified (évite tout transfert inutile)
        if enable_etag and status.startswith("200"):
            etag = _compute_etag(body)
            headers.append(("ETag", etag))
            if_none_match = environ.get("HTTP_IF_NONE_MATCH", "")
            if etag in (tag.strip() for tag in if_none_match.split(",")):
                start_response("304 Not Modified", headers)
                return [b""]

        # Compression gzip pour les réponses textuelles >= 512 octets
        accept_encoding = environ.get("HTTP_ACCEPT_ENCODING", "")
        is_compressible = any(
            token in content_type for token in ("text/", "application/json", "javascript", "svg")
        )
        if (
            is_compressible
            and len(body) >= GZIP_MIN_BYTES
            and "gzip" in accept_encoding.lower()
        ):
            body = gzip.compress(body, compresslevel=6)
            headers.append(("Content-Encoding", "gzip"))
            headers.append(("Vary", "Accept-Encoding"))

        headers.append(("Content-Type", content_type))
        headers.append(("Content-Length", str(len(body))))
        start_response(status, headers)
        return [b""] if head_only else [body]

    def _json_error(
        self,
        environ: dict[str, Any],
        start_response: Callable[..., Any],
        status: str,
        message: str,
    ) -> Iterable[bytes]:
        payload = json.dumps({"error": message}, ensure_ascii=False).encode("utf-8")
        return self._respond(
            environ, start_response, status, payload, "application/json; charset=utf-8"
        )

    def _handle_ics(
        self,
        environ: dict[str, Any],
        query: dict[str, list[str]],
        start_response: Callable[..., Any],
        head_only: bool,
    ) -> Iterable[bytes]:
        raw_level = (query.get("level") or ["M1"])[0].strip().upper()
        if raw_level not in ("M1", "M2"):
            return self._json_error(
                environ, start_response, "400 Bad Request", "Paramètre 'level' invalide (M1 ou M2)."
            )

        raw_parcours = (query.get("parcours") or [""])[0].strip()
        specialty: str | None = None
        if raw_parcours:
            if "_" in raw_parcours and raw_parcours[:2].upper() in ("M1", "M2"):
                raw_level, raw_parcours = raw_parcours[:2].upper(), raw_parcours[3:]
            specialty = normalize_specialty(raw_parcours)
            if specialty not in SPECIALTIES:
                return self._json_error(
                    environ,
                    start_response,
                    "400 Bad Request",
                    "Parcours inconnu.",
                )

        raw_ue = (query.get("ue") or [""])[0]
        try:
            courses = parse_ue_query_param(raw_ue)
            academic_year = _validate_academic_year((query.get("year") or ["auto"])[0])
            anglais_room = _validate_room_param((query.get("anglais_room") or [""])[0])
        except ValueError as exc:
            return self._json_error(environ, start_response, "400 Bad Request", str(exc))

        include_general = _parse_bool_flag(query.get("general"), default=True)
        include_weeks = _parse_bool_flag(query.get("weeks"), default=False)
        clean_summaries = _parse_bool_flag(query.get("clean"), default=False)
        enrich_locations = _parse_bool_flag(query.get("rooms"), default=False)
        force_download = _parse_bool_flag(query.get("download"), default=False)
        cancelled_mode = (query.get("cancelled") or ["keep"])[0].strip().lower()

        if cancelled_mode not in ("keep", "hide"):
            return self._json_error(
                environ, start_response, "400 Bad Request", "Paramètre 'cancelled' invalide (keep ou hide)."
            )
        if not courses and not (include_general and specialty):
            return self._json_error(
                environ,
                start_response,
                "400 Bad Request",
                "Sélectionnez au moins une UE (paramètre 'ue') ou un parcours.",
            )

        cal_name = f"EDT {raw_level} {specialty} — Sorbonne" if specialty else f"EDT {raw_level} — Sorbonne"
        req = ScheduleRequest(
            courses=courses,
            level=raw_level,
            specialty=specialty,
            include_general=include_general,
            include_week_numbers=include_weeks,
            cancelled_mode=cancelled_mode,
            clean_summaries=clean_summaries,
            academic_year=academic_year,
            calendar_name=cal_name,
            anglais_room=anglais_room,
            enrich_locations=enrich_locations,
        )

        try:
            result = self.service.generate_schedule(req)
        except ValueError as exc:
            return self._json_error(environ, start_response, "400 Bad Request", str(exc))
        except Exception as exc:
            logger.error("Erreur génération /api/ics : %s", exc)
            return self._json_error(
                environ,
                start_response,
                "502 Bad Gateway",
                "Service CalDAV temporairement indisponible.",
            )

        filename = f"edt-{raw_level.lower()}-{specialty.lower()}.ics" if specialty else "edt.ics"
        disposition = "attachment" if force_download else "inline"
        return self._respond(
            environ,
            start_response,
            "200 OK",
            result.ics_content.encode("utf-8"),
            "text/calendar; charset=utf-8",
            extra_headers=[
                ("Content-Disposition", f'{disposition}; filename="{filename}"'),
                ("Cache-Control", "public, max-age=900"),
            ],
            head_only=head_only,
            enable_etag=True,
        )

    def _handle_conflicts(
        self,
        environ: dict[str, Any],
        query: dict[str, list[str]],
        start_response: Callable[..., Any],
        head_only: bool,
    ) -> Iterable[bytes]:
        raw_level = (query.get("level") or ["M1"])[0].strip().upper()
        if raw_level not in ("M1", "M2"):
            return self._json_error(
                environ, start_response, "400 Bad Request", "Paramètre 'level' invalide (M1 ou M2)."
            )

        raw_parcours = (query.get("parcours") or [""])[0].strip()
        specialty: str | None = None
        if raw_parcours:
            if "_" in raw_parcours and raw_parcours[:2].upper() in ("M1", "M2"):
                raw_level, raw_parcours = raw_parcours[:2].upper(), raw_parcours[3:]
            specialty = normalize_specialty(raw_parcours)
            if specialty not in SPECIALTIES:
                return self._json_error(
                    environ, start_response, "400 Bad Request", "Parcours inconnu."
                )

        raw_ue = (query.get("ue") or [""])[0]
        try:
            courses = parse_ue_query_param(raw_ue)
            academic_year = _validate_academic_year((query.get("year") or ["auto"])[0])
        except ValueError as exc:
            return self._json_error(environ, start_response, "400 Bad Request", str(exc))

        if len(courses) < 2:
            body = b'{"conflict_count":0,"conflicts":[]}'
            return self._respond(
                environ,
                start_response,
                "200 OK",
                body,
                "application/json; charset=utf-8",
                head_only=head_only,
            )

        req = ScheduleRequest(
            courses=courses,
            level=raw_level,
            specialty=specialty,
            academic_year=academic_year,
        )
        try:
            conflicts = self.service.check_conflicts(req)
        except ValueError as exc:
            return self._json_error(environ, start_response, "400 Bad Request", str(exc))
        except Exception as exc:
            logger.error("Erreur détection /api/conflicts : %s", exc)
            return self._json_error(
                environ,
                start_response,
                "502 Bad Gateway",
                "Vérification des conflits temporairement indisponible.",
            )

        payload = json.dumps(
            {"conflict_count": len(conflicts), "conflicts": conflicts},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        return self._respond(
            environ,
            start_response,
            "200 OK",
            payload,
            "application/json; charset=utf-8",
            extra_headers=[("Cache-Control", "public, max-age=300")],
            head_only=head_only,
            enable_etag=True,
        )

    def _serve_static(
        self,
        environ: dict[str, Any],
        path: str,
        start_response: Callable[..., Any],
        head_only: bool,
    ) -> Iterable[bytes]:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        candidate = (self.docs_dir / rel).resolve()
        if not candidate.is_relative_to(self.docs_dir) or not candidate.is_file():
            return self._json_error(environ, start_response, "404 Not Found", "Ressource introuvable.")
        if any(part.startswith(".") for part in candidate.relative_to(self.docs_dir).parts):
            return self._json_error(environ, start_response, "404 Not Found", "Ressource introuvable.")

        mime, _ = mimetypes.guess_type(str(candidate))
        is_text = bool(
            mime
            and (
                mime.startswith("text/")
                or mime in ("application/json", "application/javascript")
            )
        )
        content_type = f"{mime}; charset=utf-8" if is_text else (mime or "application/octet-stream")
        extra_headers = [("Cache-Control", "no-cache")]
        if mime == "text/html":
            extra_headers.append(("Content-Security-Policy", HTML_CSP))
        return self._respond(
            environ,
            start_response,
            "200 OK",
            candidate.read_bytes(),
            content_type,
            extra_headers=extra_headers,
            head_only=head_only,
            enable_etag=True,
            include_cors=False,
        )

    def __call__(
        self, environ: dict[str, Any], start_response: Callable[..., Any]
    ) -> Iterable[bytes]:
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/")
        raw_query = environ.get("QUERY_STRING", "")
        if len(raw_query) > MAX_QUERY_STRING_BYTES:
            return self._json_error(
                environ, start_response, "400 Bad Request", "Requête trop longue."
            )
        query = parse_qs(raw_query, keep_blank_values=True)

        if method == "OPTIONS":
            return self._respond(
                environ, start_response, "204 No Content", b"", "text/plain; charset=utf-8"
            )
        if method not in ("GET", "HEAD"):
            return self._json_error(
                environ, start_response, "405 Method Not Allowed", "Méthode non autorisée."
            )

        head_only = method == "HEAD"

        if path == "/api/health":
            return self._respond(
                environ,
                start_response,
                "200 OK",
                b'{"status":"ok"}',
                "application/json; charset=utf-8",
                head_only=head_only,
            )
        if path == "/api/catalog":
            try:
                body = self._get_catalog_json_bytes()
            except Exception as exc:
                logger.error("Erreur génération /api/catalog : %s", exc)
                return self._json_error(
                    environ,
                    start_response,
                    "502 Bad Gateway",
                    "Catalogue temporairement indisponible.",
                )
            return self._respond(
                environ,
                start_response,
                "200 OK",
                body,
                "application/json; charset=utf-8",
                extra_headers=[("Cache-Control", "public, max-age=1800")],
                head_only=head_only,
                enable_etag=True,
            )
        if path in ("/api/ics", "/api/ics/"):
            return self._handle_ics(environ, query, start_response, head_only=head_only)
        if path in ("/api/conflicts", "/api/conflicts/"):
            return self._handle_conflicts(environ, query, start_response, head_only=head_only)

        return self._serve_static(environ, path, start_response, head_only=head_only)


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    allow_reuse_address = True


class _QuietRequestHandler(WSGIRequestHandler):
    server_version = "MasterCal"
    sys_version = ""

    def log_message(self, format: str, *args: Any) -> None:
        logger.info("%s %s", self.address_string(), format % args)


# Point d'entrée WSGI standard (ex. `gunicorn -w 2 server:application`)
application = MasterCalBackend()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    default_host = os.environ.get("HOST", "0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
    parser = argparse.ArgumentParser(description="Backend HTTP / WSGI MasterCal.")
    parser.add_argument("--host", default=default_host, help="Adresse d'écoute")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8000")), help="Port d'écoute")
    parser.add_argument("--local-dir", type=Path, default=None, help="Dossier local d'exports .ics (hors-ligne)")
    parser.add_argument("--build-catalog", type=Path, metavar="JSON_PATH", help="Met à jour docs/catalog.json puis quitte")
    args = parser.parse_args()

    if args.build_catalog:
        service = CalendarService(fetcher=CalDAVFetcher(local_dir=args.local_dir))
        catalog = service.build_catalog("auto")
        if not any(catalog["parcours"].values()):
            raise SystemExit("Erreur : aucune UE collectée, catalogue inchangé.")
        args.build_catalog.parent.mkdir(parents=True, exist_ok=True)
        args.build_catalog.write_text(
            json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return

    app = (
        MasterCalBackend(
            service=CalendarService(
                fetcher=CalDAVFetcher(local_dir=args.local_dir, cache_ttl_seconds=DEFAULT_FEED_CACHE_TTL),
                parsed_cache_ttl=DEFAULT_FEED_CACHE_TTL,
            ),
            persist_catalog=False,
        )
        if args.local_dir
        else MasterCalBackend(persist_catalog=True)
    )
    app.start_background_warmup()

    httpd = _ThreadingWSGIServer((args.host, args.port), _QuietRequestHandler)
    httpd.set_app(app)
    logger.info("Serveur démarré sur http://%s:%d (Ctrl+C pour arrêter)", args.host, args.port)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        logger.info("Arrêt du serveur.")
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
