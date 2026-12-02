"""Parseur et générateur iCalendar (RFC 5545) sans perte et orienté performance.

Particularités prises en charge pour les flux DAViCal de Sorbonne Université :
- Filtrage précoce par date lors du parsing pour ignorer les ~95 % d'événements
  historiques (2017–2025) sans allouer d'objets inutiles.
- Suppression des sous-composants VALARM parasites (ex. alarmes 1976 macOS).
- Conservation intacte des UID, RRULE, EXDATE, RECURRENCE-ID et VTIMEZONE.
- Repliage strict des lignes à 75 octets UTF-8 avec fins de ligne CRLF.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Iterable

DEFAULT_PARIS_VTIMEZONE = (
    "BEGIN:VTIMEZONE\n"
    "TZID:Europe/Paris\n"
    "BEGIN:DAYLIGHT\n"
    "TZOFFSETFROM:+0100\n"
    "RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=-1SU\n"
    "DTSTART:19810329T020000\n"
    "TZNAME:CEST\n"
    "TZOFFSETTO:+0200\n"
    "END:DAYLIGHT\n"
    "BEGIN:STANDARD\n"
    "TZOFFSETFROM:+0200\n"
    "RRULE:FREQ=YEARLY;BYMONTH=10;BYDAY=-1SU\n"
    "DTSTART:19961027T030000\n"
    "TZNAME:CET\n"
    "TZOFFSETTO:+0100\n"
    "END:STANDARD\n"
    "END:VTIMEZONE"
)

_RE_UNFOLD = re.compile(r"\n[ \t]")
_RE_UNESCAPE = re.compile(r"\\([nN\\;,])")
_RE_RRULE_UNTIL = re.compile(r"UNTIL=(\d{8})")
_RE_CTRL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_RE_LINE_BREAKS = re.compile(r"[\r\n]+")


def unfold_ics(raw_text: str) -> str:
    """Déplie les lignes RFC 5545 continuées par un espace ou une tabulation."""
    return _RE_UNFOLD.sub("", raw_text.replace("\r\n", "\n").replace("\r", "\n"))


def fold_ics_line(line: str, max_octets: int = 75) -> str:
    """Replie une ligne à <= 75 octets UTF-8 selon la RFC 5545 §3.1."""
    if len(line.encode("utf-8")) <= max_octets:
        return line

    chunks: list[str] = []
    current: list[str] = []
    used_bytes = 0

    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if used_bytes + ch_bytes > max_octets and current:
            chunks.append("".join(current))
            current = [ch]
            used_bytes = 1 + ch_bytes  # 1 octet réservé à l'espace de continuation
        else:
            current.append(ch)
            used_bytes += ch_bytes

    if current:
        chunks.append("".join(current))
    return "\r\n ".join(chunks)


def _unescape_match(match: re.Match[str]) -> str:
    token = match.group(1)
    return "\n" if token in ("n", "N") else token


def unescape_ics_text(value: str) -> str:
    """Déséchappe une valeur TEXT RFC 5545 en une seule passe regex."""
    if "\\" not in value:
        return value
    return _RE_UNESCAPE.sub(_unescape_match, value)


def escape_ics_text(value: str) -> str:
    """Échappe une chaîne pour une propriété TEXT RFC 5545 (neutralise CRLF et caractères de contrôle)."""
    cleaned = _RE_CTRL_CHARS.sub("", value)
    return (
        cleaned.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\r", "\\n")
        .replace("\n", "\\n")
    )


@dataclass(slots=True)
class ICSProperty:
    """Propriété RFC 5545 (ex. DTSTART;TZID=Europe/Paris:20260915T083000)."""

    name: str
    params: str  # Chaîne brute incluant le ';' initial si présent
    value: str   # Valeur brute (échappée RFC 5545)

    def to_line(self) -> str:
        safe_name = _RE_LINE_BREAKS.sub("", self.name)
        safe_params = _RE_LINE_BREAKS.sub("", self.params)
        safe_value = _RE_LINE_BREAKS.sub("", self.value)
        return f"{safe_name}{safe_params}:{safe_value}"


@dataclass(slots=True)
class VEvent:
    """Représentation légère d'un bloc VEVENT avec indexation paresseuse."""

    properties: list[ICSProperty] = field(default_factory=list)
    _first: dict[str, ICSProperty] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._rebuild_index()

    def _rebuild_index(self) -> None:
        index: dict[str, ICSProperty] = {}
        for prop in self.properties:
            if prop.name not in index:
                index[prop.name] = prop
        self._first = index

    def get_prop(self, name: str) -> ICSProperty | None:
        return self._first.get(name.upper())

    def get_props(self, name: str) -> list[ICSProperty]:
        upper = name.upper()
        return [p for p in self.properties if p.name == upper]

    def get_text(self, name: str) -> str:
        prop = self._first.get(name.upper())
        return unescape_ics_text(prop.value) if prop else ""

    def set_text(self, name: str, new_text: str) -> None:
        upper = name.upper()
        escaped = escape_ics_text(new_text)
        prop = self._first.get(upper)
        if prop is not None:
            prop.value = escaped
        else:
            created = ICSProperty(name=upper, params="", value=escaped)
            self.properties.append(created)
            self._first[upper] = created

    def add_exdate(self, params: str, value: str) -> None:
        """Ajoute une date EXDATE sans doublon (utile pour masquer une occurrence annulée)."""
        for prop in self.get_props("EXDATE"):
            if prop.params == params and value in prop.value.split(","):
                return
        created = ICSProperty(name="EXDATE", params=params, value=value)
        self.properties.append(created)
        self._first.setdefault("EXDATE", created)

    @property
    def uid(self) -> str:
        prop = self._first.get("UID")
        return prop.value.strip() if prop else ""

    @property
    def recurrence_id(self) -> str:
        prop = self._first.get("RECURRENCE-ID")
        return f"{prop.params}:{prop.value.strip()}" if prop else ""

    @property
    def summary(self) -> str:
        return self.get_text("SUMMARY")

    @property
    def description(self) -> str:
        return self.get_text("DESCRIPTION")

    @property
    def dtstart_raw(self) -> str:
        prop = self._first.get("DTSTART")
        return prop.value.strip() if prop else ""

    @property
    def dtend_raw(self) -> str:
        prop = self._first.get("DTEND")
        return prop.value.strip() if prop else ""

    @property
    def rrule_raw(self) -> str:
        prop = self._first.get("RRULE")
        return prop.value.strip() if prop else ""

    @property
    def sequence(self) -> int:
        prop = self._first.get("SEQUENCE")
        if prop and prop.value.strip().isdigit():
            return int(prop.value.strip())
        return 0

    @property
    def last_modified(self) -> str:
        prop = self._first.get("LAST-MODIFIED") or self._first.get("DTSTAMP")
        return prop.value.strip() if prop else ""

    def clone(self) -> VEvent:
        return VEvent(
            properties=[ICSProperty(p.name, p.params, p.value) for p in self.properties]
        )

    def to_lines(self) -> list[str]:
        lines = ["BEGIN:VEVENT"]
        lines.extend(fold_ics_line(prop.to_line()) for prop in self.properties)
        lines.append("END:VEVENT")
        return lines


def _parse_property_line(line: str) -> ICSProperty | None:
    """Découpe une ligne RFC 5545 dépliée en (nom, paramètres, valeur)."""
    if ":" not in line:
        return None

    # Le ':' séparateur peut apparaître dans une valeur de paramètre entre guillemets
    if '"' not in line:
        colon_idx = line.index(":")
    else:
        in_quotes = False
        colon_idx = -1
        for idx, ch in enumerate(line):
            if ch == '"':
                in_quotes = not in_quotes
            elif ch == ":" and not in_quotes:
                colon_idx = idx
                break
        if colon_idx == -1:
            return None

    head = line[:colon_idx]
    value = line[colon_idx + 1 :]
    if ";" in head:
        semi_idx = head.index(";")
        return ICSProperty(head[:semi_idx].strip().upper(), head[semi_idx:], value)
    return ICSProperty(head.strip().upper(), "", value)


def _passes_cutoff(dtstart: str, dtend: str, rrule: str, cutoff_yyyymmdd: str) -> bool:
    """Vérifie rapidement si un VEVENT tombe dans l'année universitaire ciblée."""
    if dtstart[:8] >= cutoff_yyyymmdd or dtend[:8] >= cutoff_yyyymmdd:
        return True
    if rrule:
        m_until = _RE_RRULE_UNTIL.search(rrule)
        if m_until:
            return m_until.group(1) >= cutoff_yyyymmdd
        return "COUNT=" not in rrule
    return False


def parse_ics_events(
    raw_ics: str,
    cutoff_yyyymmdd: str | None = None,
) -> tuple[list[VEvent], str | None]:
    """Parse les VEVENT (sans VALARM) et extrait le bloc VTIMEZONE Europe/Paris.

    Si `cutoff_yyyymmdd` est fourni (ex. '20260815'), les événements antérieurs sont
    écartés dès la lecture pour diviser le temps de parsing et l'empreinte mémoire.
    """
    lines = unfold_ics(raw_ics).split("\n")

    events: list[VEvent] = []
    vtimezone_lines: list[str] = []
    capturing_vtz = False
    found_vtz: str | None = None

    in_vevent = False
    subcomponent_depth = 0
    current_props: list[ICSProperty] = []
    dtstart_val = ""
    dtend_val = ""
    rrule_val = ""

    for raw_line in lines:
        line = raw_line.strip("\r")
        if not line:
            continue

        if not in_vevent:
            if line == "BEGIN:VEVENT" or line.upper() == "BEGIN:VEVENT":
                in_vevent = True
                subcomponent_depth = 0
                current_props = []
                dtstart_val = dtend_val = rrule_val = ""
            elif found_vtz is None and (line == "BEGIN:VTIMEZONE" or line.upper() == "BEGIN:VTIMEZONE"):
                capturing_vtz = True
                vtimezone_lines = [line]
            elif capturing_vtz:
                vtimezone_lines.append(line)
                if line == "END:VTIMEZONE" or line.upper() == "END:VTIMEZONE":
                    capturing_vtz = False
                    block = "\n".join(vtimezone_lines)
                    if "Europe/Paris" in block:
                        found_vtz = block
            continue

        if subcomponent_depth == 0 and (line == "END:VEVENT" or line.upper() == "END:VEVENT"):
            in_vevent = False
            if cutoff_yyyymmdd is None or _passes_cutoff(dtstart_val, dtend_val, rrule_val, cutoff_yyyymmdd):
                events.append(VEvent(properties=current_props))
            continue

        if line.startswith(("BEGIN:", "begin:")):
            # Ignore les sous-blocs imbriqués (VALARM)
            subcomponent_depth += 1
            continue
        if subcomponent_depth > 0:
            if line.startswith(("END:", "end:")):
                subcomponent_depth -= 1
            continue

        prop = _parse_property_line(line)
        if prop is not None:
            current_props.append(prop)
            if prop.name == "DTSTART":
                dtstart_val = prop.value.strip()
            elif prop.name == "DTEND":
                dtend_val = prop.value.strip()
            elif prop.name == "RRULE":
                rrule_val = prop.value.strip()

    return events, found_vtz


def deduplicate_events(events: Iterable[VEvent]) -> list[VEvent]:
    """Déduplique les VEVENT par (UID, RECURRENCE-ID) en gardant la révision la plus récente."""
    by_key: dict[tuple[str, str], VEvent] = {}
    anonymous: list[VEvent] = []

    for ev in events:
        if not ev.uid:
            anonymous.append(ev)
            continue
        key = (ev.uid, ev.recurrence_id)
        existing = by_key.get(key)
        if existing is None or (ev.sequence, ev.last_modified) > (existing.sequence, existing.last_modified):
            by_key[key] = ev

    merged = list(by_key.values()) + anonymous
    merged.sort(key=lambda e: (e.dtstart_raw, e.uid, 1 if e.recurrence_id else 0, e.recurrence_id))
    return merged


def build_ics_calendar(
    events: Iterable[VEvent],
    calendar_name: str = "EDT Master Info — Sorbonne",
    vtimezone_block: str | None = None,
) -> str:
    """Sérialise un VCALENDAR conforme RFC 5545 (VTIMEZONE Europe/Paris unique, CRLF)."""
    deduped = deduplicate_events(events)
    tz_block = (vtimezone_block or DEFAULT_PARIS_VTIMEZONE).replace("\r\n", "\n").strip()

    out_lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//MasterCal//Sorbonne UFR Info//FR",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        fold_ics_line(f"X-WR-CALNAME:{escape_ics_text(calendar_name)}"),
        "X-WR-TIMEZONE:Europe/Paris",
    ]

    for tz_line in tz_block.split("\n"):
        stripped = tz_line.strip()
        if stripped:
            out_lines.append(fold_ics_line(stripped))

    for ev in deduped:
        out_lines.extend(ev.to_lines())

    out_lines.append("END:VCALENDAR")
    return "\r\n".join(out_lines) + "\r\n"
