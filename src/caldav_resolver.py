"""Résolution des URLs CalDAV de Sorbonne Université (UFR Info) et téléchargement mis en cache.

Sur cal.ufr-info-p6.jussieu.fr, les calendriers sont organisés par parcours et niveau
(ex. /caldav.php/STL/M1_STL/) plutôt que par UE individuelle. Ce module :
- associe automatiquement chaque code UE à sa collection CalDAV ;
- maintient un cache thread-safe avec TTL (adapté au CLI comme au serveur HTTP) ;
- précharge plusieurs collections en parallèle via un pool de threads.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterable
from urllib.parse import urljoin, urlparse

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

ALLOWED_CALDAV_HOST = "cal.ufr-info-p6.jussieu.fr"
CALDAV_BASE_URL = f"https://{ALLOWED_CALDAV_HOST}/caldav.php"
# Identifiants publics invités publiés par Sorbonne Université (cal.ufr-info-p6.jussieu.fr/master/config.js)
DEFAULT_CALDAV_USER = "student.master"
DEFAULT_CALDAV_PASS = "guest"
MAX_FEED_BYTES = 10 * 1024 * 1024  # 10 Mo max par collection
_RE_SAFE_COLLECTION = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_RE_SAFE_LOCAL_ICS = re.compile(r"^[A-Za-z0-9_.-]{1,64}\.ics$")

# Métadonnées canoniques des 10 parcours du Master Informatique
SPECIALTY_LABELS: dict[str, str] = {
    "ANDROIDE": "ANDROIDE (AI2D)",
    "BIM": "BIM",
    "DAC": "DAC (MIND)",
    "IMA": "IMA",
    "IQ": "IQ (QI)",
    "RES": "RES",
    "SAR": "SAR",
    "SESI": "SESI",
    "SFPN": "SFPN (CCA / HPC)",
    "STL": "STL",
}

SPECIALTIES: tuple[str, ...] = tuple(SPECIALTY_LABELS.keys())

SPECIALTY_ALIASES: dict[str, str] = {
    "MIND": "DAC",
    "AI2D": "ANDROIDE",
    "CCA": "SFPN",
    "HPC": "SFPN",
    "QI": "IQ",
    "MASTERINFO": "MasterInfo",
}

# Chiffre/lettre discriminant dans les codes [UM|MU][45]IN<cle>xx -> principal CalDAV
IN_DIGIT_TO_SPECIALTY: dict[str, str] = {
    "0": "RES",
    "1": "SESI",
    "2": "ANDROIDE",
    "4": "SAR",
    "5": "STL",
    "6": "IMA",
    "7": "BIM",
    "8": "DAC",
    "9": "SFPN",
    "Q": "IQ",
}

_RE_U4M = re.compile(r"^U([45])M")
_RE_LEVEL_DIGIT = re.compile(r"[45]")
_RE_LANG_CODE = re.compile(r"(?:LV|LANV)")
_RE_IN_PREFIX = re.compile(r"IN([012456789Q])[0-9A-Z]{2}")
_RE_INSO_PREFIX = re.compile(r"INSO([012456789])")
_RE_EE = re.compile(r"[45]EE")
_RE_BIM = re.compile(r"[45](?:BM|MA)")
_RE_IQ = re.compile(r"[45]PY")


def normalize_specialty(spec: str) -> str:
    """Normalise un nom ou alias de parcours (ex. 'MIND' -> 'DAC', 'RES-ITESCIA' -> 'RES')."""
    cleaned = spec.strip().upper()
    if cleaned in SPECIALTY_ALIASES:
        return SPECIALTY_ALIASES[cleaned]
    base = cleaned.split("-")[0]
    return SPECIALTY_ALIASES.get(base, base)


def build_collection_url(level: str, specialty: str, collection: str | None = None) -> str:
    """Construit l'URL DAViCal d'une collection (ex. M1 + STL -> .../STL/M1_STL/)."""
    lvl = level.strip().upper()
    if lvl not in ("M1", "M2"):
        raise ValueError("Niveau invalide (attendu : M1 ou M2).")

    if specialty.strip().upper() in ("MASTERINFO", "GENERAL", "COMMON"):
        return f"{CALDAV_BASE_URL}/MasterInfo/{lvl}/"

    principal = normalize_specialty(specialty)
    if principal not in SPECIALTIES:
        raise ValueError("Spécialité inconnue.")

    coll = collection.strip() if collection else f"{lvl}_{principal}"
    if not _RE_SAFE_COLLECTION.match(coll):
        raise ValueError("Nom de collection invalide.")
    return f"{CALDAV_BASE_URL}/{principal}/{coll}/"


def _is_allowed_caldav_url(url: str) -> bool:
    """Vérifie strictement le schéma HTTPS et l'hôte officiel Sorbonne (anti-SSRF)."""
    parsed = urlparse(url)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() == ALLOWED_CALDAV_HOST


def infer_parcours_from_ue_code(
    code: str,
    default_level: str | None = None,
    default_specialty: str | None = None,
) -> list[tuple[str, str]]:
    """Déduit la liste ordonnée des couples (niveau, parcours) candidats pour un code UE.

    Retourne d'abord le parcours déterministe, suivi du niveau frère en secours
    (certaines UEs M2 sont publiées dans un agenda M1 ou inversement).
    """
    raw = _RE_U4M.sub(r"UM\1", code.strip().upper())

    lvl_match = _RE_LEVEL_DIGIT.search(raw)
    primary_level = (
        ("M1" if lvl_match.group(0) == "4" else "M2")
        if lvl_match
        else (default_level or "M1").upper()
    )
    sibling_level = "M2" if primary_level == "M1" else "M1"

    # Anglais / OIP vivent dans l'agenda du parcours principal de l'étudiant
    if "ANGLAIS" in raw or "OIP" in raw or _RE_LANG_CODE.search(raw):
        if default_specialty:
            spec = normalize_specialty(default_specialty)
            return [(primary_level, spec), (sibling_level, spec)]
        return []

    m_in = _RE_IN_PREFIX.search(raw)
    if m_in:
        spec = IN_DIGIT_TO_SPECIALTY[m_in.group(1)]
        return [(primary_level, spec), (sibling_level, spec)]

    m_so = _RE_INSO_PREFIX.search(raw)
    if m_so:
        spec = IN_DIGIT_TO_SPECIALTY[m_so.group(1)]
        return [(primary_level, spec), (sibling_level, spec)]

    if _RE_EE.search(raw):
        return [(primary_level, "SESI"), (sibling_level, "SESI")]
    if _RE_BIM.search(raw):
        return [(primary_level, "BIM"), (sibling_level, "BIM")]
    if _RE_IQ.search(raw):
        return [(primary_level, "IQ"), (sibling_level, "IQ")]

    # Préfixe inconnu : tester le parcours par défaut puis l'ensemble des spécialités
    candidates: list[tuple[str, str]] = []
    if default_specialty:
        candidates.append((primary_level, normalize_specialty(default_specialty)))
    for spec in SPECIALTIES:
        pair = (primary_level, spec)
        if pair not in candidates:
            candidates.append(pair)
    return candidates


class CalDAVFetcher:
    """Client HTTP thread-safe avec cache TTL et préchargement parallèle."""

    def __init__(
        self,
        username: str | None = None,
        password: str | None = None,
        timeout: int | tuple[int, int] = (10, 25),
        local_dir: str | Path | None = None,
        cache_ttl_seconds: float = 0.0,
        failure_ttl_seconds: float = 60.0,
    ) -> None:
        self.username = username or os.environ.get("CALDAV_USER", DEFAULT_CALDAV_USER)
        self.password = password or os.environ.get("CALDAV_PASSWORD", DEFAULT_CALDAV_PASS)
        self.timeout = timeout
        self.local_dir = Path(local_dir) if local_dir else None
        self.cache_ttl_seconds = cache_ttl_seconds
        self.failure_ttl_seconds = failure_ttl_seconds

        self._lock = threading.Lock()
        # key -> (monotonic_ts, raw_text, etag, last_modified)
        self._cache: dict[str, tuple[float, str, str | None, str | None]] = {}
        self._failed_urls: dict[str, tuple[float, str]] = {}

        self._session = requests.Session()
        retry = Retry(
            total=2,
            connect=0,
            read=1,
            status=2,
            backoff_factor=0.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=("GET",),
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=24, pool_maxsize=24)
        self._session.mount("https://", adapter)
        self._session.headers.update({"User-Agent": "MasterCal/2.0"})

    def _get_cached_entry(
        self, key: str
    ) -> tuple[str | None, str | None, str | None, str | None]:
        """Retourne (fresh_data, stale_data, etag, last_modified)."""
        with self._lock:
            entry = self._cache.get(key)
            if entry is None:
                return None, None, None, None
            ts, data, etag, last_mod = entry
            if self.cache_ttl_seconds <= 0 or (time.monotonic() - ts) < self.cache_ttl_seconds:
                return data, data, etag, last_mod
            return None, data, etag, last_mod

    def _check_recent_failure(self, key: str) -> str | None:
        with self._lock:
            entry = self._failed_urls.get(key)
            if entry is None:
                return None
            ts, msg = entry
            if (time.monotonic() - ts) < self.failure_ttl_seconds:
                return msg
            del self._failed_urls[key]
            return None

    def fetch_url(self, url_or_path: str) -> str:
        """Récupère un flux .ics depuis le cache mémoire, local_dir (hors-ligne) ou CalDAV HTTPS."""
        fresh, stale_data, etag, last_mod = self._get_cached_entry(url_or_path)
        if fresh is not None:
            return fresh

        # Mode dossier hors-ligne (mappe .../DAC/M1_DAC/ -> <local_dir>/M1_DAC.ics)
        if self.local_dir is not None:
            parts = [p for p in url_or_path.rstrip("/").split("/") if p]
            if parts:
                filename = parts[-1] if parts[-1].endswith(".ics") else f"{parts[-1]}.ics"
                if _RE_SAFE_LOCAL_ICS.match(filename) and ".." not in filename:
                    base_dir = self.local_dir.resolve()
                    local_file = (base_dir / filename).resolve()
                    if local_file.is_relative_to(base_dir) and local_file.is_file():
                        logger.info("Chargement local : %s", local_file.name)
                        content = local_file.read_text(encoding="utf-8", errors="replace")
                        with self._lock:
                            self._cache[url_or_path] = (time.monotonic(), content, None, None)
                        return content

        if not _is_allowed_caldav_url(url_or_path):
            raise ValueError("URL CalDAV non autorisée.")

        recent_err = self._check_recent_failure(url_or_path)
        if recent_err is not None:
            if stale_data is not None:
                return stale_data
            raise RuntimeError(f"URL en échec récent : {recent_err}")

        logger.info("Téléchargement : %s", url_or_path)
        auth = (self.username, self.password)
        req_headers: dict[str, str] = {}
        if stale_data is not None:
            if etag:
                req_headers["If-None-Match"] = etag
            if last_mod:
                req_headers["If-Modified-Since"] = last_mod

        try:
            resp = self._session.get(
                url_or_path,
                auth=auth,
                headers=req_headers,
                timeout=self.timeout,
                allow_redirects=False,
            )
            if resp.is_redirect and resp.headers.get("Location"):
                target_url = urljoin(url_or_path, resp.headers["Location"])
                if not _is_allowed_caldav_url(target_url):
                    raise ValueError("Redirection hors hôte autorisé refusée.")
                resp = self._session.get(
                    target_url,
                    auth=auth,
                    headers=req_headers,
                    timeout=self.timeout,
                    allow_redirects=False,
                )
            if resp.status_code == 304 and stale_data is not None:
                with self._lock:
                    self._cache[url_or_path] = (time.monotonic(), stale_data, etag, last_mod)
                return stale_data
            resp.raise_for_status()
            if len(resp.content) > MAX_FEED_BYTES:
                raise ValueError("Flux CalDAV trop volumineux.")
        except Exception as exc:
            with self._lock:
                self._failed_urls[url_or_path] = (time.monotonic(), str(exc))
            if stale_data is not None:
                logger.warning("Repli sur cache périmé pour %s (%s)", url_or_path, exc)
                return stale_data
            raise

        content = resp.content.decode("utf-8", errors="replace")
        new_etag = resp.headers.get("ETag")
        new_last_mod = resp.headers.get("Last-Modified")
        with self._lock:
            self._cache[url_or_path] = (time.monotonic(), content, new_etag, new_last_mod)
        return content

    def prefetch_urls(self, urls: Iterable[str], max_workers: int = 10) -> None:
        """Précharge plusieurs collections CalDAV en parallèle pour réduire la latence."""
        unique_urls = [u for u in dict.fromkeys(urls) if self._get_cached_entry(u)[0] is None]
        if len(unique_urls) <= 1:
            return

        def _safe_fetch(url: str) -> None:
            try:
                self.fetch_url(url)
            except Exception as exc:
                logger.debug("Préchargement ignoré pour %s : %s", url, exc)

        with ThreadPoolExecutor(max_workers=min(max_workers, len(unique_urls))) as pool:
            list(pool.map(_safe_fetch, unique_urls))
