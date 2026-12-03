"""Couche de service métier : cache parsé thread-safe, préchargement et génération du catalogue."""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from dataclasses import dataclass
from typing import Any

from .caldav_resolver import (
    SPECIALTIES,
    SPECIALTY_LABELS,
    CalDAVFetcher,
    build_collection_url,
    infer_parcours_from_ue_code,
    normalize_specialty,
)
from .ics_builder import VEvent, build_ics_calendar, deduplicate_events, parse_ics_events
from .jussieu import detect_schedule_conflicts, format_jussieu_location
from .parser_filter import (
    CourseFilterSpec,
    canonical_ue_key,
    compute_academic_year_cutoff,
    discover_ues_in_events,
    extract_event_ue_keys_and_acronym,
    filter_events_for_course,
    filter_general_parcours_events,
)

logger = logging.getLogger(__name__)
MAX_PARSED_CACHE_ENTRIES = 64


@dataclass(slots=True)
class ScheduleRequest:
    """Paramètres d'une requête de génération d'emploi du temps."""

    courses: list[CourseFilterSpec]
    level: str | None = None
    specialty: str | None = None
    include_general: bool = True
    include_week_numbers: bool = False
    cancelled_mode: str = "keep"
    clean_summaries: bool = False
    academic_year: str = "auto"
    calendar_name: str = "EDT Master Info — Sorbonne"
    anglais_room: str | None = None
    enrich_locations: bool = False


@dataclass(slots=True)
class ScheduleResult:
    ics_content: str
    event_count: int


class CalendarService:
    """Orchestre le téléchargement parallèle, le cache des flux parsés et le filtrage."""

    def __init__(
        self,
        fetcher: CalDAVFetcher | None = None,
        parsed_cache_ttl: float = 0.0,
    ) -> None:
        self.fetcher = fetcher or CalDAVFetcher(cache_ttl_seconds=parsed_cache_ttl)
        self.parsed_cache_ttl = parsed_cache_ttl
        self._lock = threading.Lock()
        self._parsed_cache: dict[tuple[str, str | None], tuple[float, list[VEvent], str | None]] = {}

    def get_parsed_feed(
        self, url: str, cutoff_yyyymmdd: str | None
    ) -> tuple[list[VEvent], str | None]:
        """Retourne les VEVENT déjà parsés et filtrés par année pour une collection CalDAV."""
        cache_key = (url, cutoff_yyyymmdd)
        with self._lock:
            entry = self._parsed_cache.get(cache_key)
            if entry is not None:
                ts, events, vtz = entry
                if self.parsed_cache_ttl <= 0 or (time.monotonic() - ts) < self.parsed_cache_ttl:
                    return events, vtz
                del self._parsed_cache[cache_key]

        raw_ics = self.fetcher.fetch_url(url)
        events, vtz = parse_ics_events(raw_ics, cutoff_yyyymmdd=cutoff_yyyymmdd)

        with self._lock:
            if len(self._parsed_cache) >= MAX_PARSED_CACHE_ENTRIES and cache_key not in self._parsed_cache:
                oldest_key = min(self._parsed_cache, key=lambda k: self._parsed_cache[k][0])
                del self._parsed_cache[oldest_key]
            self._parsed_cache[cache_key] = (time.monotonic(), events, vtz)
        return events, vtz

    def _candidate_urls_for_course(
        self,
        spec: CourseFilterSpec,
        default_level: str | None,
        default_specialty: str | None,
    ) -> list[str]:
        candidates = infer_parcours_from_ue_code(
            spec.code,
            default_level=default_level,
            default_specialty=default_specialty,
        )
        if not candidates:
            raise ValueError(
                f"Impossible de déduire le parcours pour '{spec.code}' sans parcours principal."
            )
        return [build_collection_url(lvl, sp) for lvl, sp in candidates]

    def generate_schedule(self, req: ScheduleRequest) -> ScheduleResult:
        """Génère le flux .ics filtré et échoue explicitement si une source est injoignable."""
        if req.cancelled_mode not in ("keep", "hide"):
            raise ValueError("cancelled_mode doit valoir 'keep' ou 'hide'.")

        cutoff = compute_academic_year_cutoff(req.academic_year)
        default_level = req.level.strip().upper() if req.level else None
        default_specialty = normalize_specialty(req.specialty) if req.specialty else None

        # 1. Préchargement parallèle des collections primaires nécessaires
        course_candidates: list[tuple[CourseFilterSpec, list[str]]] = []
        primary_urls: list[str] = []
        for spec in req.courses:
            urls = self._candidate_urls_for_course(spec, default_level, default_specialty)
            course_candidates.append((spec, urls))
            if urls:
                primary_urls.append(urls[0])

        general_urls: list[str] = []
        if req.include_general and default_level:
            general_urls.append(build_collection_url(default_level, "MasterInfo"))
            if default_specialty:
                general_urls.append(build_collection_url(default_level, default_specialty))
            primary_urls.extend(general_urls)

        self.fetcher.prefetch_urls(primary_urls)

        # 2. Filtrage par UE et par groupe
        collected: list[VEvent] = []
        chosen_vtz: str | None = None
        fetch_errors: list[str] = []

        for spec, candidate_urls in course_candidates:
            matched_events: list[VEvent] = []
            any_fetch_ok = False
            last_exc: Exception | None = None

            for url in candidate_urls:
                try:
                    events, vtz = self.get_parsed_feed(url, cutoff)
                    any_fetch_ok = True
                except Exception as exc:
                    last_exc = exc
                    logger.warning("Échec de récupération pour %s (%s) : %s", url, spec.code, exc)
                    continue

                if chosen_vtz is None and vtz is not None:
                    chosen_vtz = vtz

                room_override = (
                    req.anglais_room if canonical_ue_key(spec.code) == "ANGLAIS" else None
                )
                filtered = filter_events_for_course(
                    events,
                    spec,
                    cutoff_yyyymmdd=cutoff,
                    cancelled_mode=req.cancelled_mode,
                    clean_summaries=req.clean_summaries,
                    room_override=room_override,
                )
                if filtered:
                    matched_events = filtered
                    break

            if not any_fetch_ok and last_exc is not None:
                fetch_errors.append(f"{spec.code}: {last_exc}")
                continue
            collected.extend(matched_events)

        if fetch_errors:
            raise RuntimeError(
                f"{len(fetch_errors)} source(s) CalDAV injoignable(s) : {'; '.join(fetch_errors)}"
            )

        # 3. Événements généraux du parcours et de MasterInfo
        for g_url in general_urls:
            try:
                g_events, vtz = self.get_parsed_feed(g_url, cutoff)
                if chosen_vtz is None and vtz is not None:
                    chosen_vtz = vtz
                collected.extend(
                    filter_general_parcours_events(
                        g_events,
                        cutoff_yyyymmdd=cutoff,
                        include_week_numbers=req.include_week_numbers,
                        cancelled_mode=req.cancelled_mode,
                    )
                )
            except Exception as exc:
                logger.warning("Événements généraux ignorés (%s) : %s", g_url, exc)

        deduped = deduplicate_events(collected)
        if req.courses and not deduped:
            raise RuntimeError(
                f"0 événement trouvé malgré {len(req.courses)} cours configuré(s)."
            )

        if req.enrich_locations:
            for ev in deduped:
                loc = ev.get_text("LOCATION")
                if loc:
                    ev.set_text("LOCATION", format_jussieu_location(loc))

        ics_content = build_ics_calendar(
            deduped,
            calendar_name=req.calendar_name,
            vtimezone_block=chosen_vtz,
        )
        return ScheduleResult(ics_content=ics_content, event_count=len(deduped))

    def _collect_course_batches(
        self, req: ScheduleRequest
    ) -> list[tuple[str, str, list[VEvent]]]:
        """Récupère les événements actifs groupés par cours (code, nom lisible, événements)."""
        if not req.courses:
            return []

        cutoff = compute_academic_year_cutoff(req.academic_year)
        default_level = req.level.strip().upper() if req.level else None
        default_specialty = normalize_specialty(req.specialty) if req.specialty else None

        course_candidates: list[tuple[CourseFilterSpec, list[str]]] = []
        primary_urls: list[str] = []
        for spec in req.courses:
            urls = self._candidate_urls_for_course(spec, default_level, default_specialty)
            course_candidates.append((spec, urls))
            if urls:
                primary_urls.append(urls[0])

        self.fetcher.prefetch_urls(primary_urls)

        batches: list[tuple[str, str, list[VEvent]]] = []
        fetch_errors: list[str] = []

        for spec, candidate_urls in course_candidates:
            matched: list[VEvent] = []
            any_ok = False
            last_exc: Exception | None = None
            room_override = (
                req.anglais_room if canonical_ue_key(spec.code) == "ANGLAIS" else None
            )

            for url in candidate_urls:
                try:
                    events, _ = self.get_parsed_feed(url, cutoff)
                    any_ok = True
                except Exception as exc:
                    last_exc = exc
                    continue

                filtered = filter_events_for_course(
                    events,
                    spec,
                    cutoff_yyyymmdd=cutoff,
                    cancelled_mode="hide",
                    room_override=room_override,
                )
                if filtered:
                    matched = filtered
                    break

            if not any_ok and last_exc is not None:
                fetch_errors.append(f"{spec.code}: {last_exc}")
                continue
            if not matched:
                continue

            canon = canonical_ue_key(spec.code)
            if canon == "ANGLAIS":
                course_name = "Anglais"
            elif canon == "OIP":
                course_name = "OIP"
            else:
                acronyms = {
                    acr
                    for ev in matched
                    for acr in [extract_event_ue_keys_and_acronym(ev)[1]]
                    if acr
                }
                if acronyms:
                    course_name = sorted(
                        acronyms, key=lambda s: (s.isupper(), len(s), s.lower())
                    )[0]
                else:
                    course_name = spec.code

            batches.append((spec.code, course_name, matched))

        if fetch_errors:
            raise RuntimeError(f"{len(fetch_errors)} source(s) CalDAV injoignable(s).")
        return batches

    def check_conflicts(
        self,
        req: ScheduleRequest,
        reference_date: dt.date | None = None,
    ) -> list[dict[str, Any]]:
        """Retourne la liste des conflits d'horaires entre les cours sélectionnés."""
        if len(req.courses) < 2:
            return []
        batches = self._collect_course_batches(req)
        return detect_schedule_conflicts(batches, reference_date=reference_date)

    def build_catalog(self, academic_year: str = "auto") -> dict[str, Any]:
        """Construit le catalogue JSON complet des 20 parcours M1/M2 en parallèle."""
        cutoff = compute_academic_year_cutoff(academic_year)
        pairs = [(lvl, spec) for lvl in ("M1", "M2") for spec in SPECIALTIES]
        urls = [build_collection_url(lvl, spec) for lvl, spec in pairs]
        self.fetcher.prefetch_urls(urls, max_workers=10)

        parcours_map: dict[str, list[dict[str, Any]]] = {}
        for lvl, spec in pairs:
            key = f"{lvl}_{spec}"
            url = build_collection_url(lvl, spec)
            try:
                events, _ = self.get_parsed_feed(url, cutoff)
            except Exception as exc:
                logger.warning("Collection ignorée dans le catalogue (%s) : %s", key, exc)
                parcours_map[key] = []
                continue

            ues = discover_ues_in_events(events, cutoff)
            entries = [
                {
                    "code": ue.code,
                    "name": ue.display_name,
                    "groups": sorted(ue.groups),
                    "semester": ue.semester_label,
                }
                for ue in ues
            ]
            entries.sort(
                key=lambda item: (
                    item["code"] in ("ANGLAIS", "OIP") or item["name"] == "Soutenance",
                    item["name"].lower(),
                    item["code"],
                )
            )
            parcours_map[key] = entries

        return {
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "academic_year": academic_year,
            "levels": ["M1", "M2"],
            "specialties": [
                {"id": spec, "label": SPECIALTY_LABELS[spec]} for spec in SPECIALTIES
            ],
            "parcours": parcours_map,
        }
