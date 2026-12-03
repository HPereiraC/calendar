"""Logique de filtrage des créneaux par année universitaire, UE et groupe TD/TME.

Règles métier :
1. Les événements transverses sans groupe (CM/Cours, Examens R1/R2/ER1/ER2,
   soutenances, TD/TME non numérotés) sont toujours conservés.
2. Le numéro de groupe est extrait du SUMMARY (ou en secours de DESCRIPTION) en
   évitant les faux positifs (ExamenR2, ER1, ANUM2, PC3R, ARCHI1, M1S1_Cours2).
3. Les séries récurrentes (RRULE / EXDATE / RECURRENCE-ID) restent cohérentes :
   une occurrence annulée masquée est convertie en EXDATE sur l'événement maître.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from .ics_builder import VEvent

# Marqueurs d'annulation (incluant les coquilles réelles observées : ANNNULE, annumé)
RE_CANCELLED = re.compile(r"\b(?:AN+UL[EÉ]\w*|ANNUM[EÉ]\w*)\b", re.IGNORECASE)
_RE_CANCEL_PREFIX = re.compile(r"^(?:AN+UL[EÉ]\w*[\s\-_:]+)+", re.IGNORECASE)
_RE_CANCEL_SUFFIX = re.compile(r"[\s\-_]+(?:AN+UL[EÉ]\w*|ANNUM[EÉ]\w*).*$", re.IGNORECASE)

# Bandeaux de numérotation de semaines dans MasterInfo ("M1S1_Cours2_TD/TME1")
RE_WEEK_BANNER = re.compile(
    r"^M[12]S[12]_(?:Cours\d+|TD/TME\d+|ExamenR[12]|Semaine\b)", re.IGNORECASE
)

# Codes UE Sorbonne (normalisés et coquilles connues : U4MIN900, UMIN803, UM4LANV2)
RE_UE_TOKEN = re.compile(
    r"(?<![A-Z0-9])("
    r"(?:MU|UM|U[45]M)[45]?(?:B|M)?[A-Z]{2}[A-Z0-9]{3}"
    r"|[45]I[0-9]{3}"
    r"|Anglais\s*[A-Z0-9]*"
    r")(?![A-Z0-9])",
    re.IGNORECASE,
)

# Extraction de l'acronyme suivant le code UE (ex. LRC, DEEP-L), sans capturer -TD1 / -Cours
_RE_ACRONYM = re.compile(
    r"^(?:MU|UM|U[45]M)[45]?[A-Z0-9]{4,6}[\s\-_]+"
    r"([A-Za-z0-9]+(?:-(?!(?:Cours\w*|CM|CS|TD\d*|TME\d*|TP\d*|Exam\w*|ER\d*|ERat\w*|Gr\w*|G\d|Oral\w*|Partiel\w*|Session\w*|Soutenances?)\b)[A-Za-z]+)?)",
    re.IGNORECASE,
)
_RE_SESSION_WORD = re.compile(
    r"^(?:COURS|CM|CS|TD\d*|TME\d*|TP\d*|EXAM\w*|ER[12]|GROUPE)$"
)

# Extraction stricte des groupes (ignore ExamenR1/ER2, TD/TME1, ARCHI1, ANUM2, IG3D)
RE_TD_GROUP = re.compile(
    r"(?:^|[\s\-_/(])TD\s*[-_.]?(\d+)(?=$|[\s\-_/(),]|_[A-Za-z])",
    re.IGNORECASE,
)
RE_TME_GROUP = re.compile(
    r"(?:^|[\s\-_/(])(?:TME|TP)(?<!TD/TME)(?<!TD/TP)\s*[-_.]?(\d+)(?=$|[\s\-_/(),]|_[A-Za-z])",
    re.IGNORECASE,
)
RE_GENERIC_GROUP = re.compile(
    r"(?:^|[\s\-_/(])(?:Gr(?:oupe)?\s*[-_.]?|G)(\d+)(?=$|[\s\-_/(),]|_[A-Za-z])",
    re.IGNORECASE,
)

# Types de séances
RE_EXAM = re.compile(
    r"(?:^|[\s\-_/(])(?:Exam\w*|ER[12]\b|Partiel\w*|Soutenance\w*|Oral\w*)",
    re.IGNORECASE,
)
RE_CM = re.compile(
    r"(?:^|[\s\-_/(])(?:Cours|CM|CS|Amphi)(?=$|[\s\-_/(),]|Anglais)",
    re.IGNORECASE,
)
RE_COMBINED_CLASS = re.compile(
    r"(?:^|[\s\-_(])(?:CM|CS|Cours)\s*/\s*(?:TD|TME|TP)\b",
    re.IGNORECASE,
)
RE_UNNUMBERED_TD = re.compile(r"(?:^|[\s\-_/(])TD(?=$|[\s\-_(),])", re.IGNORECASE)
RE_UNNUMBERED_TME = re.compile(r"(?:^|[\s\-_/(])(?:TME|TP)(?=$|[\s\-_(),])", re.IGNORECASE)

_RE_U4M = re.compile(r"^U([45])M")
_RE_BMIN = re.compile(r"^(?:MU|UM)([45])(?:B|M)IN")
_RE_BM = re.compile(r"^(?:MU|UM)([45])BM(\d{3})$")
_RE_MU_PREFIX = re.compile(r"^(?:MU|UM)")
_RE_RRULE_UNTIL = re.compile(r"UNTIL=(\d{8})")
_RE_NOTES = re.compile(r"\([^)]+\)")


@dataclass(slots=True)
class CourseFilterSpec:
    """Critère de filtrage pour un cours (code UE + groupe éventuel)."""

    code: str
    group: int | None = None


@dataclass(slots=True)
class SessionInfo:
    """Type et groupe extraits d'un créneau (CM, TD, TME, EXAM ou OTHER)."""

    session_type: str
    group: int | None = None
    is_cancelled: bool = False


def canonical_ue_key(code: str) -> str:
    """Normalise un code UE pour absorber MU/UM et les coquilles du secrétariat."""
    s = code.strip().upper()
    if not s:
        return ""
    if "ANGLAIS" in s or "LANV" in s or "LVAN" in s or s.startswith(("MU4LV", "UM4LV")):
        return "ANGLAIS"
    if "OIP" in s:
        return "OIP"

    s = _RE_U4M.sub(r"UM\1", s)        # U4MIN900 -> UM4IN900
    s = _RE_BMIN.sub(r"UM\1IN", s)     # UM4BIN704 / UM4MIN704 -> UM4IN704
    s = _RE_BM.sub(r"UM\1IN\2", s)     # UM4BM704 -> UM4IN704
    return _RE_MU_PREFIX.sub("", s)    # UM4IN500 / MU4IN500 -> 4IN500


def codes_match(configured_key: str, candidate_key: str) -> bool:
    """Compare deux clés UE canoniques (tolère l'absence du chiffre 4/5 ex. UMIN803)."""
    if not configured_key or not candidate_key:
        return False
    if configured_key == candidate_key:
        return True
    if len(configured_key) == 6 and configured_key[0] in ("4", "5") and candidate_key == configured_key[1:]:
        return True
    if len(candidate_key) == 6 and candidate_key[0] in ("4", "5") and configured_key == candidate_key[1:]:
        return True
    return False


def compute_academic_year_cutoff(
    academic_year: str = "auto", today: dt.date | None = None
) -> str | None:
    """Retourne la date plancher YYYYMMDD (15 août de début d'année) ou None ('all')."""
    val = str(academic_year).strip().lower()
    if val in ("all", "none", "false", ""):
        return None
    if val == "auto":
        ref = today or dt.date.today()
        start_year = ref.year if ref.month >= 8 else ref.year - 1
        return f"{start_year}0815"
    m = re.match(r"^(\d{4})(?:\s*[-/]\s*\d{4})?$", val)
    if m:
        return f"{m.group(1)}0815"
    raise ValueError(f"Format academic_year invalide : '{academic_year}'")


def is_event_in_academic_year(event: VEvent, cutoff_yyyymmdd: str | None) -> bool:
    """Indique si un VEVENT (ou sa récurrence RRULE) appartient à l'année universitaire."""
    if not cutoff_yyyymmdd:
        return True
    if event.dtstart_raw[:8] >= cutoff_yyyymmdd or event.dtend_raw[:8] >= cutoff_yyyymmdd:
        return True
    rrule = event.rrule_raw
    if rrule:
        m_until = _RE_RRULE_UNTIL.search(rrule)
        if m_until:
            return m_until.group(1) >= cutoff_yyyymmdd
        return "COUNT=" not in rrule
    return False


def extract_event_ue_keys_and_acronym(event: VEvent) -> tuple[set[str], str | None]:
    """Extrait les clés UE canoniques et l'acronyme (ex. 'LRC' dans 'UM4IN800-LRC-TD1')."""
    keys: set[str] = set()
    summary = event.summary.strip()
    description = event.description.strip()

    for text in (summary, description):
        if text:
            for m in RE_UE_TOKEN.finditer(text):
                keys.add(canonical_ue_key(m.group(1)))

    acronym: str | None = None
    clean_sum = _RE_CANCEL_PREFIX.sub("", summary).strip()
    m_acro = _RE_ACRONYM.match(clean_sum)
    if m_acro:
        raw_candidate = m_acro.group(1)
        if not _RE_SESSION_WORD.match(raw_candidate.upper()):
            acronym = raw_candidate

    return keys, acronym


def event_matches_course(
    event: VEvent,
    target_key: str,
) -> bool:
    """Vérifie si un VEVENT correspond à la clé UE canonique demandée."""
    ev_keys, _ = extract_event_ue_keys_and_acronym(event)
    return any(codes_match(target_key, ek) for ek in ev_keys)


def extract_session_info(summary: str, description: str = "") -> SessionInfo:
    """Extrait le type de séance et le numéro de groupe depuis SUMMARY (ou DESCRIPTION)."""
    clean_sum = summary.strip()
    is_cancelled = bool(RE_CANCELLED.search(clean_sum))

    # Ignore les bandeaux hebdomadaires de MasterInfo ("M1S1_Cours2_TD/TME1")
    if RE_WEEK_BANNER.match(clean_sum):
        return SessionInfo("OTHER", is_cancelled=is_cancelled)

    # Examens évalués en premier pour éviter toute confusion avec R1/R2/ER1/ER2
    if RE_EXAM.search(clean_sum):
        return SessionInfo("EXAM", is_cancelled=is_cancelled)

    if RE_COMBINED_CLASS.search(clean_sum):
        return SessionInfo("CM", is_cancelled=is_cancelled)

    td_m = RE_TD_GROUP.search(clean_sum)
    tme_m = RE_TME_GROUP.search(clean_sum)
    gen_m = RE_GENERIC_GROUP.search(clean_sum)

    if not (td_m or tme_m or gen_m) and description:
        clean_desc = description.strip()
        td_m = RE_TD_GROUP.search(clean_desc)
        tme_m = RE_TME_GROUP.search(clean_desc)
        gen_m = RE_GENERIC_GROUP.search(clean_desc)

    if td_m:
        return SessionInfo("TD", int(td_m.group(1)), is_cancelled)
    if tme_m:
        return SessionInfo("TME", int(tme_m.group(1)), is_cancelled)

    generic_group = int(gen_m.group(1)) if gen_m else None
    if RE_CM.search(clean_sum):
        return SessionInfo("CM", None, is_cancelled)
    if RE_UNNUMBERED_TME.search(clean_sum):
        return SessionInfo("TME", generic_group, is_cancelled)
    if RE_UNNUMBERED_TD.search(clean_sum):
        return SessionInfo("TD", generic_group, is_cancelled)
    return SessionInfo("OTHER", generic_group, is_cancelled)


def should_keep_session(info: SessionInfo, spec: CourseFilterSpec) -> bool:
    """Applique les 3 règles de filtrage par groupe."""
    if info.session_type in ("CM", "EXAM"):
        return True
    if info.group is None or spec.group is None:
        return True
    return info.group == spec.group


def format_clean_summary(event: VEvent, info: SessionInfo) -> str:
    """Reformate optionnellement 'UM4IN800-LRC-TD1' en '[TD1] LRC (UM4IN800)'."""
    raw = event.summary.strip()
    cancelled_prefix = "[ANNULÉ] " if info.is_cancelled else ""
    cleaned = _RE_CANCEL_SUFFIX.sub("", _RE_CANCEL_PREFIX.sub("", raw).strip()).strip()

    _, acronym = extract_event_ue_keys_and_acronym(event)
    m_code = RE_UE_TOKEN.search(cleaned)
    code_display = m_code.group(1).upper() if m_code else ""

    if info.group is not None and info.session_type in ("TD", "TME"):
        badge = f"[{info.session_type}{info.group}]"
    elif info.group is not None:
        badge = f"[Gr{info.group}]"
    elif info.session_type in ("CM", "TD", "TME", "EXAM"):
        badge = f"[{info.session_type}]"
    else:
        return f"{cancelled_prefix}{cleaned}" if cancelled_prefix else raw

    notes = _RE_NOTES.findall(cleaned)
    notes_str = f" {' '.join(notes)}" if notes else ""

    if acronym and code_display:
        return f"{cancelled_prefix}{badge} {acronym} ({code_display}){notes_str}"
    if code_display:
        return f"{cancelled_prefix}{badge} {code_display}{notes_str}"
    return f"{cancelled_prefix}{badge} {cleaned}"


def filter_events_for_course(
    events: list[VEvent],
    spec: CourseFilterSpec,
    cutoff_yyyymmdd: str | None,
    cancelled_mode: str = "keep",
    clean_summaries: bool = False,
    room_override: str | None = None,
) -> list[VEvent]:
    """Filtre les VEVENT pour une UE en préservant la cohérence UID / RECURRENCE-ID / EXDATE."""
    target_key = canonical_ue_key(spec.code)
    custom_room = room_override.strip() if room_override else ""

    masters: list[VEvent] = []
    overrides: list[VEvent] = []
    for ev in events:
        if not is_event_in_academic_year(ev, cutoff_yyyymmdd):
            continue
        (overrides if ev.recurrence_id else masters).append(ev)

    kept_masters_by_uid: dict[str, VEvent] = {}
    excluded_uids: set[str] = set()
    output: list[VEvent] = []

    # Passe 1 : événements maîtres (sans RECURRENCE-ID)
    for ev in masters:
        if not event_matches_course(ev, target_key):
            if ev.uid:
                excluded_uids.add(ev.uid)
            continue

        info = extract_session_info(ev.summary, ev.description)
        if not should_keep_session(info, spec) or (cancelled_mode == "hide" and info.is_cancelled):
            if ev.uid:
                excluded_uids.add(ev.uid)
            continue

        cloned = ev.clone()
        if clean_summaries:
            cloned.set_text("SUMMARY", format_clean_summary(cloned, info))
        if custom_room and info.session_type != "EXAM":
            cloned.set_text("LOCATION", custom_room)
        output.append(cloned)
        if cloned.uid:
            kept_masters_by_uid[cloned.uid] = cloned
            excluded_uids.discard(cloned.uid)

    # Passe 2 : occurrences modifiées (avec RECURRENCE-ID) rattachées à leur maître
    for ev in overrides:
        uid = ev.uid
        parent = kept_masters_by_uid.get(uid) if uid else None
        if parent is None:
            if uid in excluded_uids or not event_matches_course(ev, target_key):
                continue

        info = extract_session_info(ev.summary, ev.description)
        if not should_keep_session(info, spec):
            continue

        if cancelled_mode == "hide" and info.is_cancelled:
            # Convertit l'occurrence annulée en EXDATE sur la série parente
            if parent is not None:
                rec_prop = ev.get_prop("RECURRENCE-ID")
                if rec_prop is not None:
                    parent.add_exdate(rec_prop.params, rec_prop.value.strip())
            continue

        cloned = ev.clone()
        if clean_summaries:
            cloned.set_text("SUMMARY", format_clean_summary(cloned, info))
        if custom_room and info.session_type != "EXAM":
            cloned.set_text("LOCATION", custom_room)
        output.append(cloned)

    output.sort(
        key=lambda e: (
            kept_masters_by_uid[e.uid].dtstart_raw if e.uid in kept_masters_by_uid else e.dtstart_raw,
            e.uid,
            1 if e.recurrence_id else 0,
            e.dtstart_raw,
        )
    )
    return output


def filter_general_parcours_events(
    events: list[VEvent],
    cutoff_yyyymmdd: str | None,
    include_week_numbers: bool = False,
    cancelled_mode: str = "keep",
) -> list[VEvent]:
    """Conserve les événements généraux hors UE (réunions de rentrée, soutenances, conférences)."""
    kept: list[VEvent] = []
    for ev in events:
        if not is_event_in_academic_year(ev, cutoff_yyyymmdd):
            continue
        summary = ev.summary.strip()
        if not summary or summary.lower() == "nouvel évènement":
            continue
        if not include_week_numbers and RE_WEEK_BANNER.match(summary):
            continue
        ev_keys, _ = extract_event_ue_keys_and_acronym(ev)
        if ev_keys:
            continue
        if cancelled_mode == "hide" and RE_CANCELLED.search(summary):
            continue
        kept.append(ev.clone())
    return kept


@dataclass(slots=True)
class DiscoveredUE:
    """Résumé d'une UE découverte dans une collection CalDAV."""

    code: str
    acronyms: set[str] = field(default_factory=set)
    groups: set[int] = field(default_factory=set)
    semesters: set[str] = field(default_factory=set)
    event_count: int = 0

    @property
    def display_name(self) -> str:
        """Retourne le nom lisible du cours (privilégie la casse naturelle du calendrier)."""
        if self.code == "ANGLAIS":
            return "Anglais"
        if self.code == "OIP":
            return "OIP"
        if not self.acronyms:
            return self.code
        # Préfère une casse mixte (ex. FoSyMa, DeepLife) si elle existe, sinon ordre alphabétique
        candidates = sorted(self.acronyms, key=lambda s: (s.isupper(), len(s), s.lower()))
        best = candidates[0]
        if best.upper() == "SOUTENANCE":
            return "Soutenance"
        return best

    @property
    def semester_label(self) -> str:
        if "S1" in self.semesters and "S2" in self.semesters:
            return "S1/S2"
        if "S1" in self.semesters:
            return "S1"
        if "S2" in self.semesters:
            return "S2"
        return ""


def _infer_event_semester(event: VEvent, info: SessionInfo) -> str | None:
    """Déduit S1 ou S2 d'après le mois de début (les examens de janvier comptent en S1)."""
    dtstart = event.dtstart_raw
    if len(dtstart) < 6 or not dtstart[:6].isdigit():
        return None
    month = int(dtstart[4:6])
    day = int(dtstart[6:8]) if len(dtstart) >= 8 and dtstart[6:8].isdigit() else 15
    if month >= 9:
        return "S1"
    if month == 1 and (info.session_type == "EXAM" or day <= 14):
        return "S1"
    if 1 <= month <= 6:
        return "S2"
    return None


def discover_ues_in_events(
    events: list[VEvent], cutoff_yyyymmdd: str | None
) -> list[DiscoveredUE]:
    """Recense toutes les UEs, leurs noms, semestres et numéros de groupes actifs."""
    by_key: dict[str, DiscoveredUE] = {}
    for ev in events:
        if not is_event_in_academic_year(ev, cutoff_yyyymmdd):
            continue
        ev_keys, acronym = extract_event_ue_keys_and_acronym(ev)
        if not ev_keys:
            continue
        info = extract_session_info(ev.summary, ev.description)
        sem = _infer_event_semester(ev, info)
        for key in ev_keys:
            display_code = key if key in ("ANGLAIS", "OIP") else f"UM{key}"
            entry = by_key.setdefault(key, DiscoveredUE(code=display_code))
            entry.event_count += 1
            if acronym and key not in ("ANGLAIS", "OIP"):
                entry.acronyms.add(acronym)
            if info.group is not None:
                entry.groups.add(info.group)
            if sem is not None:
                entry.semesters.add(sem)

    return sorted(by_key.values(), key=lambda u: u.code)
