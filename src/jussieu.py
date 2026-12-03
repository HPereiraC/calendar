"""Décodage des salles du campus Jussieu et détection de conflits d'horaires."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any
from zoneinfo import ZoneInfo

from .ics_builder import VEvent
from .parser_filter import extract_session_info

PARIS_TZ = ZoneInfo("Europe/Paris")

_DAYS_FR = ("Lundi", "Mardi", "Mercredi", "Jeudi", "Vendredi", "Samedi", "Dimanche")
_BYDAY_MAP = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}

# Suppression des mentions administratives de réservation ("(reservation n° 695241)")
_RE_RESA_NOISE = re.compile(
    r"\(?\b(?:r[eé]servation|r[eé]sa)\s*(?:n[°o]?\s*:?\s*|:)\s*\d+\)?",
    re.IGNORECASE,
)
_RE_ONLY_RESA_NUM = re.compile(r"^\d{5,8}$")

# Salles du Gril d'Albert : ex. "Salle 24.34.105", "14/15/406", "Salle SESI : 24.25.305 et 307"
_RE_TOWER_ROOM = re.compile(
    r"^(?:salle\s*(?:[A-Za-zÀ-ÿ0-9_-]+\s*)?:?\s*)?"
    r"([1-6][2-6])\s*[._/\-]\s*([1-6][2-6])"
    r"(?:\s*[._/\-]\s*([0-9][0-9A-Za-z]*(?:\s*(?:et|&|/)\s*\d+[A-Za-z]*)?)?)?"
    r"(?:\s*(\([^)]+\)))?\s*$",
    re.IGNORECASE,
)

# Amphithéâtres numérotés sur la dalle : ex. "AMPHI 25", "AMPHI.56A", "Salle: AMPHI.45B"
_RE_AMPHI_TOWER = re.compile(
    r"^(?:salle\s*:?\s*)?amphi(?:th[eé][aâ]tre)?[.\s\-]+([1-6][2-6][A-Za-z]?)\s*$",
    re.IGNORECASE,
)

# Amphithéâtres de la Barre Cassan : A1..A3, B1..B3
_RE_AMPHI_CASSAN = re.compile(
    r"^(?:salle\s*:?\s*)?amphi(?:th[eé][aâ]tre)?[.\s\-]+([AB][1-3])\s*$",
    re.IGNORECASE,
)

# Amphithéâtres nommés du bâtiment Esclangon : Astier, Durand, Herpin
_RE_AMPHI_ESCLANGON = re.compile(
    r"^(?:salle\s*:?\s*)?amphi(?:th[eé][aâ]tre)?[.\s\-]+(astier|durand|herpin)\s*$",
    re.IGNORECASE,
)

# Bâtiment Atrium : ex. "ATRIUM.251", "Atrium salle 104"
_RE_ATRIUM = re.compile(
    r"^atrium(?:[.\s,\-]+(?:salle\s*)?([0-9][0-9A-Za-z]*))?\s*$",
    re.IGNORECASE,
)

# Bâtiment Esclangon : ex. "Bâtiment Esclangon, salle 227"
_RE_ESCLANGON_ROOM = re.compile(
    r"^(?:b[aâ]t(?:iment)?\.?\s*)?esclangon[\s,.\-]+(?:salle\s*)?([0-9][0-9A-Za-z]*)\s*$",
    re.IGNORECASE,
)


def _format_floor_label(room_token: str) -> str:
    """Déduit l'étage Jussieu depuis le premier chiffre du numéro de salle."""
    if not room_token or not room_token[0].isdigit():
        return ""
    floor = int(room_token[0])
    if floor == 0:
        return "RDC"
    if floor == 1:
        return "1er ét."
    return f"{floor}e ét."


def format_jussieu_location(raw_location: str) -> str:
    """Rend une localisation brute de Jussieu immédiatement lisible (tours, étage, salle)."""
    if not raw_location:
        return ""

    raw = raw_location.strip()
    if raw.startswith(("http://", "https://")):
        return raw

    cleaned = _RE_RESA_NOISE.sub("", raw).strip(" ,;-:")
    cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

    if not cleaned or _RE_ONLY_RESA_NUM.match(cleaned) or cleaned.lower() in ("en attente", "salle en attente"):
        return "Salle en attente"

    if cleaned.upper() == "A DISTANCE":
        return "À distance (Visio)"

    m_tower = _RE_TOWER_ROOM.match(cleaned)
    if m_tower:
        t1, t2, room_raw, suffix = m_tower.groups()
        corridor = f"Tours {t1}-{t2}"
        if not room_raw:
            return corridor
        room_norm = re.sub(r"\s*(?:et|&|/)\s*", " & ", room_raw.strip(), flags=re.IGNORECASE).upper()
        first_num = re.match(r"\d+", room_norm)
        floor = _format_floor_label(first_num.group(0) if first_num else "")
        plural = "Salles" if "&" in room_norm else "Salle"
        extra = f" {suffix}" if suffix else ""
        if floor:
            return f"{corridor} · {floor} · {plural} {room_norm}{extra}"
        return f"{corridor} · {plural} {room_norm}{extra}"

    m_amphi_num = _RE_AMPHI_TOWER.match(cleaned)
    if m_amphi_num:
        code = m_amphi_num.group(1).upper()
        return f"Amphi {code} (accès Tour {code[:2]})"

    m_cassan = _RE_AMPHI_CASSAN.match(cleaned)
    if m_cassan:
        code = m_cassan.group(1).upper()
        return f"Amphi {code} (Barre Cassan)"

    m_esc_amphi = _RE_AMPHI_ESCLANGON.match(cleaned)
    if m_esc_amphi:
        name = m_esc_amphi.group(1).capitalize()
        return f"Amphi {name} (Bât. Esclangon)"

    m_atrium = _RE_ATRIUM.match(cleaned)
    if m_atrium:
        room = (m_atrium.group(1) or "").upper()
        if not room:
            return "Bât. Atrium"
        floor = _format_floor_label(room)
        return f"Bât. Atrium · {floor} · Salle {room}" if floor else f"Bât. Atrium · Salle {room}"

    m_esc_room = _RE_ESCLANGON_ROOM.match(cleaned)
    if m_esc_room:
        room = m_esc_room.group(1).upper()
        floor = _format_floor_label(room)
        return f"Bât. Esclangon · {floor} · Salle {room}" if floor else f"Bât. Esclangon · Salle {room}"

    return cleaned


@dataclass(slots=True)
class _Occurrence:
    start: dt.datetime
    end: dt.datetime
    code: str
    course_name: str
    session_label: str


def _parse_ics_local_dt(raw: str) -> dt.datetime | None:
    """Convertit une valeur DTSTART/DTEND/UNTIL en datetime naïf heure de Paris."""
    s = raw.strip()
    if len(s) < 8 or not s[:8].isdigit():
        return None
    try:
        year, month, day = int(s[0:4]), int(s[4:6]), int(s[6:8])
        if len(s) >= 15 and s[8] == "T" and s[9:15].isdigit():
            hour, minute, sec = int(s[9:11]), int(s[11:13]), int(s[13:15])
            if s.endswith("Z"):
                utc_dt = dt.datetime(year, month, day, hour, minute, sec, tzinfo=dt.timezone.utc)
                return utc_dt.astimezone(PARIS_TZ).replace(tzinfo=None)
            return dt.datetime(year, month, day, hour, minute, sec)
        return None  # Ignore les événements journée entière (bandeaux d'information)
    except ValueError:
        return None


def _session_badge(summary: str, description: str) -> str:
    info = extract_session_info(summary, description)
    if info.group is not None and info.session_type in ("TD", "TME"):
        return f"{info.session_type}{info.group}"
    if info.group is not None:
        return f"Gr{info.group}"
    if info.session_type in ("CM", "TD", "TME", "EXAM"):
        return info.session_type
    return "Cours"


def _parse_rrule_dict(rrule_raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in rrule_raw.split(";"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip().upper()] = v.strip().upper()
    return out


def _expand_course_occurrences(
    code: str,
    course_name: str,
    events: list[VEvent],
    horizon_end: dt.datetime,
) -> list[_Occurrence]:
    """Déplie les événements récurrents et ponctuels d'un cours en créneaux datés."""
    masters: list[VEvent] = []
    overrides: list[VEvent] = []
    overridden_keys: set[tuple[str, dt.datetime]] = set()

    for ev in events:
        if ev.recurrence_id:
            overrides.append(ev)
            rec_prop = ev.get_prop("RECURRENCE-ID")
            if rec_prop and ev.uid:
                rec_dt = _parse_ics_local_dt(rec_prop.value)
                if rec_dt is not None:
                    overridden_keys.add((ev.uid, rec_dt))
        else:
            masters.append(ev)

    occurrences: list[_Occurrence] = []

    for ev in masters:
        info = extract_session_info(ev.summary, ev.description)
        status = ev.get_text("STATUS").upper()
        start_dt = _parse_ics_local_dt(ev.dtstart_raw)
        end_dt = _parse_ics_local_dt(ev.dtend_raw)
        if start_dt is None or end_dt is None or end_dt <= start_dt:
            continue

        duration = end_dt - start_dt
        badge = _session_badge(ev.summary, ev.description)

        if not ev.rrule_raw:
            if not info.is_cancelled and status != "CANCELLED":
                occurrences.append(_Occurrence(start_dt, end_dt, code, course_name, badge))
            continue

        if info.is_cancelled or status == "CANCELLED":
            continue

        rules = _parse_rrule_dict(ev.rrule_raw)
        freq = rules.get("FREQ", "")
        if freq not in ("WEEKLY", "DAILY"):
            continue

        interval = int(rules["INTERVAL"]) if rules.get("INTERVAL", "").isdigit() else 1
        max_count = int(rules["COUNT"]) if rules.get("COUNT", "").isdigit() else 200
        until_dt = _parse_ics_local_dt(rules["UNTIL"]) if "UNTIL" in rules else horizon_end
        if until_dt is None:
            until_dt = horizon_end
        limit_dt = min(until_dt, horizon_end)

        exdates: set[dt.datetime] = set()
        exdate_days: set[dt.date] = set()
        for prop in ev.get_props("EXDATE"):
            for item in prop.value.split(","):
                ex_dt = _parse_ics_local_dt(item)
                if ex_dt is not None:
                    exdates.add(ex_dt)
                elif len(item.strip()) == 8 and item.strip().isdigit():
                    try:
                        s = item.strip()
                        exdate_days.add(dt.date(int(s[0:4]), int(s[4:6]), int(s[6:8])))
                    except ValueError:
                        pass

        bydays = [
            _BYDAY_MAP[tok[-2:]]
            for tok in rules.get("BYDAY", "").split(",")
            if len(tok) >= 2 and tok[-2:] in _BYDAY_MAP
        ]

        emitted = 0
        if freq == "WEEKLY" and bydays and len(bydays) > 1:
            week_monday = start_dt.date() - dt.timedelta(days=start_dt.weekday())
            steps = 0
            while steps < 80 and emitted < max_count:
                for wd in sorted(bydays):
                    cand_date = week_monday + dt.timedelta(days=wd)
                    cand_start = dt.datetime.combine(cand_date, start_dt.time())
                    if cand_start < start_dt:
                        continue
                    if cand_start > limit_dt or emitted >= max_count:
                        break
                    emitted += 1
                    if (
                        cand_start in exdates
                        or cand_date in exdate_days
                        or (ev.uid and (ev.uid, cand_start) in overridden_keys)
                    ):
                        continue
                    occurrences.append(
                        _Occurrence(cand_start, cand_start + duration, code, course_name, badge)
                    )
                if dt.datetime.combine(week_monday, start_dt.time()) > limit_dt:
                    break
                week_monday += dt.timedelta(days=7 * max(1, interval))
                steps += 1
        else:
            step_delta = dt.timedelta(days=(7 if freq == "WEEKLY" else 1) * max(1, interval))
            cur = start_dt
            steps = 0
            while cur <= limit_dt and emitted < max_count and steps < 200:
                emitted += 1
                steps += 1
                if (
                    cur not in exdates
                    and cur.date() not in exdate_days
                    and not (ev.uid and (ev.uid, cur) in overridden_keys)
                ):
                    occurrences.append(_Occurrence(cur, cur + duration, code, course_name, badge))
                cur += step_delta

    for ev in overrides:
        info = extract_session_info(ev.summary, ev.description)
        status = ev.get_text("STATUS").upper()
        if info.is_cancelled or status == "CANCELLED":
            continue
        start_dt = _parse_ics_local_dt(ev.dtstart_raw)
        end_dt = _parse_ics_local_dt(ev.dtend_raw)
        if start_dt is None or end_dt is None or end_dt <= start_dt or start_dt > horizon_end:
            continue
        badge = _session_badge(ev.summary, ev.description)
        occurrences.append(_Occurrence(start_dt, end_dt, code, course_name, badge))

    return occurrences


def detect_schedule_conflicts(
    course_batches: list[tuple[str, str, list[VEvent]]],
    reference_date: dt.date | None = None,
) -> list[dict[str, Any]]:
    """Détecte et regroupe les chevauchements d'horaires entre cours différents."""
    if len(course_batches) < 2:
        return []

    ref = reference_date or dt.date.today()
    start_year = ref.year if ref.month >= 8 else ref.year - 1
    horizon_end = dt.datetime(start_year + 1, 8, 31, 23, 59, 59)

    all_occ: list[_Occurrence] = []
    for code, name, events in course_batches:
        all_occ.extend(_expand_course_occurrences(code, name, events, horizon_end))

    if not all_occ:
        return []

    # Privilégie les créneaux à venir (avec repli sur l'année entière si tout est passé)
    upcoming = [o for o in all_occ if o.end.date() >= ref]
    pool = upcoming if upcoming else all_occ
    pool.sort(key=lambda o: (o.start, o.end, o.code))

    grouped: dict[tuple[str, ...], dict[str, Any]] = {}
    seen_instances: set[tuple[str, str, dt.datetime, dt.datetime]] = set()

    n = len(pool)
    for i in range(n):
        a = pool[i]
        for j in range(i + 1, n):
            b = pool[j]
            if b.start >= a.end:
                break
            if a.code == b.code:
                continue

            ov_start = max(a.start, b.start)
            ov_end = min(a.end, b.end)
            if ov_end <= ov_start:
                continue

            first, second = (a, b) if (a.course_name.lower(), a.code) <= (b.course_name.lower(), b.code) else (b, a)
            inst_key = (first.code, second.code, ov_start, ov_end)
            if inst_key in seen_instances:
                continue
            seen_instances.add(inst_key)

            slot_str = f"{ov_start.strftime('%Hh%M')}–{ov_end.strftime('%Hh%M')}"
            day_str = _DAYS_FR[ov_start.weekday()]
            group_key = (
                first.code,
                first.session_label,
                second.code,
                second.session_label,
                str(ov_start.weekday()),
                slot_str,
            )

            entry = grouped.get(group_key)
            if entry is None:
                grouped[group_key] = {
                    "code_a": first.code,
                    "course_a": first.course_name,
                    "session_a": first.session_label,
                    "code_b": second.code,
                    "course_b": second.course_name,
                    "session_b": second.session_label,
                    "day": day_str,
                    "weekday": ov_start.weekday(),
                    "slot": slot_str,
                    "first_date": ov_start.strftime("%d/%m/%Y"),
                    "_first_dt": ov_start,
                    "count": 1,
                }
            else:
                entry["count"] += 1
                if ov_start < entry["_first_dt"]:
                    entry["_first_dt"] = ov_start
                    entry["first_date"] = ov_start.strftime("%d/%m/%Y")

    results = sorted(
        grouped.values(),
        key=lambda item: (-item["count"], item["weekday"], item["slot"], item["course_a"]),
    )
    for item in results:
        item.pop("_first_dt", None)
        item.pop("weekday", None)
    return results

