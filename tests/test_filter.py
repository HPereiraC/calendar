"""Tests unitaires : parseur ICS, filtrage UE/groupe/semestre, service et API HTTP."""

from __future__ import annotations

import datetime as dt
import gzip
import io
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

import server
from src.caldav_resolver import CalDAVFetcher, build_collection_url, infer_parcours_from_ue_code
from src.ics_builder import (
    ICSProperty,
    build_ics_calendar,
    escape_ics_text,
    parse_ics_events,
    unfold_ics,
)
from src.jussieu import detect_schedule_conflicts, format_jussieu_location
from src.parser_filter import (
    CourseFilterSpec,
    canonical_ue_key,
    codes_match,
    compute_academic_year_cutoff,
    discover_ues_in_events,
    extract_session_info,
    filter_events_for_course,
    should_keep_session,
)
from src.service import CalendarService, ScheduleRequest

SAMPLE_ICS = """BEGIN:VCALENDAR
PRODID:-//davical.org//NONSGML AWL Calendar//EN
VERSION:2.0
BEGIN:VTIMEZONE
TZID:Europe/Paris
BEGIN:STANDARD
TZOFFSETFROM:+0200
TZOFFSETTO:+0100
DTSTART:19961027T030000
END:STANDARD
END:VTIMEZONE
BEGIN:VEVENT
UID:OLD-2021-EVENT
DTSTART;TZID=Europe/Paris:20210413T160000
DTEND;TZID=Europe/Paris:20210413T180000
SUMMARY:MU4IN800-LRC-Cours
END:VEVENT
BEGIN:VEVENT
UID:LRC-CM-2026
DTSTART;TZID=Europe/Paris:20260915T083000
DTEND;TZID=Europe/Paris:20260915T103000
RRULE:FREQ=WEEKLY;UNTIL=20261215T225959Z
EXDATE;TZID=Europe/Paris:20261027T083000
SUMMARY:UM4IN800-LRC-Cours
LOCATION:AMPHI 25
BEGIN:VALARM
ACTION:NONE
TRIGGER;VALUE=DATE-TIME:19760401T005545Z
END:VALARM
END:VEVENT
BEGIN:VEVENT
UID:LRC-CM-2026
RECURRENCE-ID;TZID=Europe/Paris:20261006T083000
DTSTART;TZID=Europe/Paris:20261006T083000
DTEND;TZID=Europe/Paris:20261006T103000
SEQUENCE:2
SUMMARY:ANNULE-UM4IN800-LRC-Cours
END:VEVENT
BEGIN:VEVENT
UID:LRC-TD1-2026
DTSTART;TZID=Europe/Paris:20260916T104500
DTEND;TZID=Europe/Paris:20260916T124500
SUMMARY:UM4IN800-LRC-TD1
END:VEVENT
BEGIN:VEVENT
UID:LRC-TD2-2026
DTSTART;TZID=Europe/Paris:20260916T134500
DTEND;TZID=Europe/Paris:20260916T154500
RRULE:FREQ=WEEKLY;UNTIL=20261215T225959Z
SUMMARY:UM4IN800-LRC-TD2
END:VEVENT
BEGIN:VEVENT
UID:LRC-TD2-2026
RECURRENCE-ID;TZID=Europe/Paris:20261014T134500
DTSTART;TZID=Europe/Paris:20261014T134500
DTEND;TZID=Europe/Paris:20261014T154500
SUMMARY:Nouvel évènement
END:VEVENT
BEGIN:VEVENT
UID:LRC-TME2-2026
DTSTART;TZID=Europe/Paris:20260917T160000
DTEND;TZID=Europe/Paris:20260917T180000
SUMMARY:UM4IN800-LRC-TME2
END:VEVENT
BEGIN:VEVENT
UID:LRC-EXAM-2026
DTSTART;TZID=Europe/Paris:20270108T090000
DTEND;TZID=Europe/Paris:20270108T120000
SUMMARY:UM4IN800-LRC-ExamenR2
END:VEVENT
END:VCALENDAR
"""


def _wsgi_call(
    app: server.MasterCalBackend,
    path: str,
    query: str = "",
    method: str = "GET",
    extra_environ: dict[str, str] | None = None,
) -> tuple[str, dict[str, str], bytes]:
    captured: dict[str, object] = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        captured["status"] = status
        captured["headers"] = {k.lower(): v for k, v in headers}

    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "wsgi.input": io.BytesIO(),
    }
    if extra_environ:
        environ.update(extra_environ)
    body = b"".join(app(environ, start_response))
    return str(captured["status"]), dict(captured["headers"]), body  # type: ignore[arg-type]


class TestCalDAVResolver(unittest.TestCase):
    def test_ue_code_to_parcours(self) -> None:
        self.assertEqual(infer_parcours_from_ue_code("MU4IN800")[0], ("M1", "DAC"))
        self.assertEqual(infer_parcours_from_ue_code("UM4IN500")[0], ("M1", "STL"))
        self.assertEqual(infer_parcours_from_ue_code("UM5IN861")[0], ("M2", "DAC"))
        self.assertEqual(infer_parcours_from_ue_code("U4MIN900")[0], ("M1", "SFPN"))
        self.assertEqual(infer_parcours_from_ue_code("UM4INQ01")[0], ("M1", "IQ"))
        self.assertEqual(infer_parcours_from_ue_code("UM4EE101")[0], ("M1", "SESI"))
        self.assertEqual(infer_parcours_from_ue_code("UM4BM704")[0], ("M1", "BIM"))
        self.assertEqual(
            infer_parcours_from_ue_code("ANGLAIS", default_level="M1", default_specialty="MIND")[0],
            ("M1", "DAC"),
        )

    def test_collection_urls_and_aliases(self) -> None:
        self.assertEqual(
            build_collection_url("M1", "MIND"),
            "https://cal.ufr-info-p6.jussieu.fr/caldav.php/DAC/M1_DAC/",
        )
        self.assertEqual(
            build_collection_url("M1", "CCA"),
            "https://cal.ufr-info-p6.jussieu.fr/caldav.php/SFPN/M1_SFPN/",
        )
        self.assertEqual(
            build_collection_url("M1", "AI2D"),
            "https://cal.ufr-info-p6.jussieu.fr/caldav.php/ANDROIDE/M1_ANDROIDE/",
        )
        self.assertEqual(
            build_collection_url("M1", "MasterInfo"),
            "https://cal.ufr-info-p6.jussieu.fr/caldav.php/MasterInfo/M1/",
        )


class TestUECodeAndGroupExtraction(unittest.TestCase):
    def test_canonical_ue_matching_and_typos(self) -> None:
        self.assertTrue(codes_match(canonical_ue_key("MU4IN500"), canonical_ue_key("UM4IN500")))
        self.assertTrue(codes_match(canonical_ue_key("MU4IN900"), canonical_ue_key("U4MIN900")))
        self.assertTrue(codes_match(canonical_ue_key("UM4IN803"), canonical_ue_key("UMIN803")))
        self.assertTrue(codes_match(canonical_ue_key("UM4IN704"), canonical_ue_key("UM4BIN704")))
        self.assertTrue(codes_match(canonical_ue_key("UM4IN704"), canonical_ue_key("UM4BM704")))
        self.assertTrue(codes_match(canonical_ue_key("ANGLAIS"), canonical_ue_key("UM4LANV2")))
        self.assertTrue(codes_match(canonical_ue_key("ANGLAIS"), canonical_ue_key("UM4LVAN2")))

    def test_false_positive_group_immunity(self) -> None:
        for exam_title in (
            "UM4IN400-PSCR-ExamenR2",
            "UM4IN900-COMPLEX-ExamenR1",
            "UM5IN861-DEEP-L-ER2",
            "UM4IN011-ALGORES-EXAM ER1",
            "UM4IN500-ALGAV-Exam2ndeSession",
        ):
            info = extract_session_info(exam_title)
            self.assertEqual(info.session_type, "EXAM", exam_title)
            self.assertIsNone(info.group, exam_title)

        for unnumbered in (
            "UM4IN704 - SDED1 - TD",
            "UM4IN920-ANUM2-TME parcours HPC",
            "UM4IN507-PC3R-TD",
            "UM4IN602-IG3D-TME",
            "M1S1_Cours2_TD/TME1",
        ):
            info = extract_session_info(unnumbered)
            self.assertIsNone(info.group, unnumbered)

        arch = extract_session_info("UM4IN100-ARCHI1-TD2-ANNULÉ")
        self.assertEqual(arch.session_type, "TD")
        self.assertEqual(arch.group, 2)
        self.assertTrue(arch.is_cancelled)

    def test_real_group_variants(self) -> None:
        self.assertEqual(extract_session_info("UM4IN600-BIMA-TD1_English").group, 1)
        self.assertEqual(extract_session_info("UM4IN903-PPAR-TME1 (EN)").group, 1)
        self.assertEqual(extract_session_info("UM4IN001-ARES- TME4").group, 4)
        self.assertEqual(extract_session_info("UM4IN511-OUV-Groupe 2").group, 2)
        self.assertEqual(
            extract_session_info("UM4IN800-LRC", "Salle 104 - Gr 3\nRésa n° 697186").group,
            3,
        )
        self.assertIsNone(
            extract_session_info("UM4IN900-COMPLEX-Cours", "Résa n° 697186").group
        )

    def test_group_filtering_rules(self) -> None:
        spec = CourseFilterSpec(code="MU4IN800", group=1)
        self.assertTrue(should_keep_session(extract_session_info("UM4IN800-LRC-Cours"), spec))
        self.assertTrue(should_keep_session(extract_session_info("UM4IN800-LRC-TD"), spec))
        self.assertTrue(should_keep_session(extract_session_info("UM4IN800-LRC-TD1"), spec))
        self.assertFalse(should_keep_session(extract_session_info("UM4IN800-LRC-TD2"), spec))
        self.assertTrue(should_keep_session(extract_session_info("UM4IN800-LRC-TME1"), spec))
        self.assertFalse(should_keep_session(extract_session_info("UM4IN800-LRC-TME2"), spec))
        self.assertTrue(should_keep_session(extract_session_info("UM4IN800-LRC-ExamenR2"), spec))

    def test_acronym_discovery_strips_session_suffixes(self) -> None:
        raw_ics = """BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
UID:A1
DTSTART;TZID=Europe/Paris:20260915T083000
DTEND;TZID=Europe/Paris:20260915T103000
SUMMARY:UM4IN100-ARCHI-CoursAnglais
END:VEVENT
BEGIN:VEVENT
UID:A2
DTSTART;TZID=Europe/Paris:20260916T083000
DTEND;TZID=Europe/Paris:20260916T103000
SUMMARY:UM5IN050-CELL-ERat
END:VEVENT
BEGIN:VEVENT
UID:A3
DTSTART;TZID=Europe/Paris:20260917T083000
DTEND;TZID=Europe/Paris:20260917T103000
SUMMARY:UM5IN550-AAGA-Soutenances
END:VEVENT
BEGIN:VEVENT
UID:A4
DTSTART;TZID=Europe/Paris:20260918T083000
DTEND;TZID=Europe/Paris:20260918T103000
SUMMARY:UM5IN250-COCOMA-session
END:VEVENT
BEGIN:VEVENT
UID:A5
DTSTART;TZID=Europe/Paris:20260919T083000
DTEND;TZID=Europe/Paris:20260919T103000
SUMMARY:UM5IN861-DEEP-L-Cours
END:VEVENT
END:VCALENDAR
"""
        events, _ = parse_ics_events(raw_ics, cutoff_yyyymmdd="20260815")
        by_code = {u.code: u.display_name for u in discover_ues_in_events(events, "20260815")}
        self.assertEqual(by_code["UM4IN100"], "ARCHI")
        self.assertEqual(by_code["UM5IN050"], "CELL")
        self.assertEqual(by_code["UM5IN550"], "AAGA")
        self.assertEqual(by_code["UM5IN250"], "COCOMA")
        self.assertEqual(by_code["UM5IN861"], "DEEP-L")


class TestEndToEndCalendarFiltering(unittest.TestCase):
    def test_early_cutoff_during_parsing(self) -> None:
        all_events, _ = parse_ics_events(SAMPLE_ICS)
        recent_events, _ = parse_ics_events(SAMPLE_ICS, cutoff_yyyymmdd="20260815")
        self.assertEqual(len(all_events), len(recent_events) + 1)
        self.assertNotIn("OLD-2021-EVENT", [e.uid for e in recent_events])

    def test_recurrence_exdate_and_cancelled_modes(self) -> None:
        cutoff = compute_academic_year_cutoff("2026-2027", today=dt.date(2026, 12, 1))
        events, vtz = parse_ics_events(SAMPLE_ICS, cutoff_yyyymmdd=cutoff)
        spec = CourseFilterSpec(code="MU4IN800", group=1)

        kept = filter_events_for_course(
            events, spec, cutoff_yyyymmdd=cutoff, cancelled_mode="keep", clean_summaries=True
        )
        uids_and_recs = [(e.uid, bool(e.recurrence_id), e.summary) for e in kept]
        self.assertEqual(
            uids_and_recs,
            [
                ("LRC-CM-2026", False, "[CM] LRC (UM4IN800)"),
                ("LRC-CM-2026", True, "[ANNULÉ] [CM] LRC (UM4IN800)"),
                ("LRC-TD1-2026", False, "[TD1] LRC (UM4IN800)"),
                ("LRC-EXAM-2026", False, "[EXAM] LRC (UM4IN800)"),
            ],
        )

        hidden = filter_events_for_course(
            events, spec, cutoff_yyyymmdd=cutoff, cancelled_mode="hide", clean_summaries=False
        )
        self.assertEqual([e.uid for e in hidden], ["LRC-CM-2026", "LRC-TD1-2026", "LRC-EXAM-2026"])
        exdates = [p.value for p in hidden[0].get_props("EXDATE")]
        self.assertIn("20261027T083000", exdates)
        self.assertIn("20261006T083000", exdates)

        serialized = build_ics_calendar(hidden, vtimezone_block=vtz)
        self.assertIn("BEGIN:VTIMEZONE\r\nTZID:Europe/Paris", serialized)
        self.assertNotIn("VALARM", serialized)
        self.assertIn("UID:LRC-CM-2026", unfold_ics(serialized))

    def test_discover_ues_semester_and_display_name(self) -> None:
        events, _ = parse_ics_events(SAMPLE_ICS, cutoff_yyyymmdd="20260815")
        discovered = discover_ues_in_events(events, "20260815")
        self.assertEqual(len(discovered), 1)
        ue = discovered[0]
        self.assertEqual(ue.code, "UM4IN800")
        self.assertEqual(ue.display_name, "LRC")
        self.assertEqual(ue.semester_label, "S1")
        self.assertEqual(sorted(ue.groups), [1, 2])


class TestServiceFailSafe(unittest.TestCase):
    @patch("src.caldav_resolver.requests.Session.get", side_effect=TimeoutError("CalDAV unreachable"))
    def test_service_raises_explicit_error_when_caldav_unreachable(self, _mock_get: MagicMock) -> None:
        service = CalendarService(fetcher=CalDAVFetcher())
        req = ScheduleRequest(
            courses=[CourseFilterSpec(code="UM4IN500", group=1)],
            level="M1",
            specialty="STL",
        )
        with self.assertRaises(RuntimeError):
            service.generate_schedule(req)


class TestBackendAPI(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        (self.tmp_path / "M1_DAC.ics").write_text(SAMPLE_ICS, encoding="utf-8")
        (self.tmp_path / "M1.ics").write_text("BEGIN:VCALENDAR\nEND:VCALENDAR\n", encoding="utf-8")
        self.docs_dir = self.tmp_path / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / "index.html").write_text("<h1>Test</h1>", encoding="utf-8")
        (self.docs_dir / "catalog.json").write_text(
            json.dumps({"levels": ["M1"], "specialties": [], "parcours": {}}),
            encoding="utf-8",
        )
        service = CalendarService(
            fetcher=CalDAVFetcher(local_dir=self.tmp_path, cache_ttl_seconds=60),
            parsed_cache_ttl=60,
        )
        self.app = server.MasterCalBackend(
            service=service, docs_dir=self.docs_dir, enable_background_refresh=False
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_health_and_cors_options(self) -> None:
        status, headers, body = _wsgi_call(self.app, "/api/health")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["access-control-allow-origin"], "*")
        self.assertEqual(json.loads(body), {"status": "ok"})

        opt_status, opt_headers, _ = _wsgi_call(self.app, "/api/ics", method="OPTIONS")
        self.assertEqual(opt_status, "204 No Content")
        self.assertEqual(opt_headers["access-control-allow-origin"], "*")

    def test_ics_endpoint_filters_and_validates(self) -> None:
        status, headers, body = _wsgi_call(
            self.app,
            "/api/ics",
            "level=M1&parcours=DAC&ue=UM4IN800:1&cancelled=hide&clean=1&general=0",
        )
        self.assertEqual(status, "200 OK")
        self.assertIn("text/calendar", headers["content-type"])
        text = unfold_ics(body.decode("utf-8"))
        self.assertIn("[TD1] LRC (UM4IN800)", text)
        self.assertNotIn("TD2", text)
        self.assertNotIn("TME2", text)
        self.assertNotIn("ANNULE", text)

        bad_status, _, _ = _wsgi_call(self.app, "/api/ics", "level=M3&ue=UM4IN800:1")
        self.assertEqual(bad_status, "400 Bad Request")

        bad_grp, _, _ = _wsgi_call(self.app, "/api/ics", "level=M1&ue=UM4IN800:abc")
        self.assertEqual(bad_grp, "400 Bad Request")

    def test_static_serving_and_traversal_protection(self) -> None:
        status, headers, body = _wsgi_call(self.app, "/")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn(b"<h1>Test</h1>", body)

        trav_status, _, _ = _wsgi_call(self.app, "/../M1_DAC.ics")
        self.assertEqual(trav_status, "404 Not Found")

    def test_etag_304_and_gzip_compression(self) -> None:
        q = "level=M1&parcours=DAC&ue=UM4IN800:1&general=0"
        st1, h1, body1 = _wsgi_call(self.app, "/api/ics", q)
        self.assertEqual(st1, "200 OK")
        self.assertIn("etag", h1)

        st304, _, body304 = _wsgi_call(
            self.app, "/api/ics", q, extra_environ={"HTTP_IF_NONE_MATCH": h1["etag"]}
        )
        self.assertEqual(st304, "304 Not Modified")
        self.assertEqual(body304, b"")

        st_gz, h_gz, body_gz = _wsgi_call(
            self.app, "/api/ics", q, extra_environ={"HTTP_ACCEPT_ENCODING": "gzip, deflate"}
        )
        self.assertEqual(st_gz, "200 OK")
        self.assertEqual(h_gz.get("content-encoding"), "gzip")
        self.assertEqual(gzip.decompress(body_gz), body1)
        self.assertLess(len(body_gz), len(body1))

    def test_catalog_stale_while_revalidate_is_instant(self) -> None:
        slow_service = MagicMock()
        slow_service.build_catalog.side_effect = lambda *_a, **_kw: time.sleep(2.0)
        fast_app = server.MasterCalBackend(
            service=slow_service,
            docs_dir=self.docs_dir,
            catalog_ttl=60,
            enable_background_refresh=True,
        )

        t0 = time.perf_counter()
        status, _, body = _wsgi_call(fast_app, "/api/catalog")
        elapsed_ms = (time.perf_counter() - t0) * 1000

        self.assertEqual(status, "200 OK")
        self.assertIn(b'"levels"', body)
        self.assertLess(elapsed_ms, 100.0)


class TestSecurityHardening(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)
        self.docs_dir = self.tmp_path / "docs"
        self.docs_dir.mkdir()
        (self.docs_dir / "index.html").write_text("<h1>OK</h1>", encoding="utf-8")
        (self.docs_dir / ".nojekyll").write_text("", encoding="utf-8")
        (self.docs_dir / "catalog.json").write_text(
            json.dumps({"levels": ["M1"], "specialties": [], "parcours": {}}),
            encoding="utf-8",
        )
        self.app = server.MasterCalBackend(
            service=CalendarService(fetcher=CalDAVFetcher(local_dir=self.tmp_path)),
            docs_dir=self.docs_dir,
            enable_background_refresh=False,
        )

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_ssrf_and_arbitrary_local_file_blocked(self) -> None:
        fetcher = CalDAVFetcher(local_dir=self.tmp_path)
        for forbidden in (
            "http://169.254.169.254/latest/meta-data/",
            "http://cal.ufr-info-p6.jussieu.fr/caldav.php/STL/M1_STL/",
            "https://evil.example/?cal.ufr-info-p6.jussieu.fr",
            "/etc/passwd",
        ):
            with self.assertRaises(ValueError, msg=forbidden):
                fetcher.fetch_url(forbidden)

        with self.assertRaises(ValueError):
            build_collection_url("M1", "STL", "../../etc")
        with self.assertRaises(ValueError):
            build_collection_url("M1", "UNKNOWN")

    def test_ics_crlf_and_control_char_injection_neutralized(self) -> None:
        escaped = escape_ics_text("Cours\r\nBEGIN:VALARM\rTRIGGER:-PT0M\x00\x07")
        self.assertNotIn("\r", escaped)
        self.assertNotIn("\n", escaped)
        self.assertNotIn("\x00", escaped)
        self.assertNotIn("\x07", escaped)

        prop = ICSProperty("SUMMARY", ";X=1\r\nINJECTED:2", "Test\r\nEND:VEVENT")
        line = prop.to_line()
        self.assertNotIn("\r", line)
        self.assertNotIn("\n", line)

    def test_api_input_validation_and_generic_502(self) -> None:
        for bad_query in (
            "level=M1&ue=../../etc/passwd",
            "level=M1&ue=UM4IN500:0",
            "level=M1&ue=UM4IN500:100",
            "level=M1&ue=" + ("A" * 30),
            "level=M1&ue=UM4IN500:1&year=all",
            "level=M1&ue=UM4IN500:1&year=1900",
            "level=M1&ue=UM4IN500:1&pad=" + ("x" * 2100),
        ):
            status, _, _ = _wsgi_call(self.app, "/api/ics", bad_query)
            self.assertEqual(status, "400 Bad Request", bad_query)

        # Erreur 502 générique : ne révèle pas les détails d'exception internes
        broken_service = MagicMock()
        broken_service.generate_schedule.side_effect = RuntimeError("internal-secret-path /srv/private")
        broken_app = server.MasterCalBackend(
            service=broken_service, docs_dir=self.docs_dir, enable_background_refresh=False
        )
        st502, _, body502 = _wsgi_call(broken_app, "/api/ics", "level=M1&parcours=STL&ue=UM4IN500:1")
        self.assertEqual(st502, "502 Bad Gateway")
        self.assertNotIn(b"internal-secret-path", body502)

    def test_security_headers_and_dotfile_protection(self) -> None:
        status, headers, _ = _wsgi_call(self.app, "/")
        self.assertEqual(status, "200 OK")
        self.assertEqual(headers["x-frame-options"], "DENY")
        self.assertEqual(headers["x-content-type-options"], "nosniff")
        self.assertIn("content-security-policy", headers)
        self.assertIn("script-src 'self'", headers["content-security-policy"])
        self.assertNotIn("unsafe-inline", headers["content-security-policy"])

        dot_status, _, _ = _wsgi_call(self.app, "/.nojekyll")
        self.assertEqual(dot_status, "404 Not Found")

    def test_google_calendar_export_sanitization(self) -> None:
        dirty_ics = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            "BEGIN:VTIMEZONE\nTZID:Europe/Paris\nBEGIN:DAYLIGHT\nTZNAME:UTC+2\nEND:DAYLIGHT\nEND:VTIMEZONE\n"
            # 1. Événement non récurrent avec EXDATE orpheline + tags Apple
            "BEGIN:VEVENT\nUID:SINGLE-EXDATE\nDTSTART;TZID=Europe/Paris:20261217T134500\n"
            "DTEND;TZID=Europe/Paris:20261217T164500\nEXDATE;TZID=Europe/Paris:20261029T134500\n"
            "RELATED-TO;RELTYPE=X-CALENDARSERVER-RECURRENCE-SET:DEAD-BEEF\n"
            "X-APPLE-CREATOR-IDENTITY:com.apple.calendar\nSUMMARY:Anglais-Examen\nEND:VEVENT\n"
            # 2. Série hebdomadaire zombie (100 % des dates exclues par EXDATE)
            "BEGIN:VEVENT\nUID:ZOMBIE-SERIES\nDTSTART;TZID=Europe/Paris:20261106T134500\n"
            "DTEND;TZID=Europe/Paris:20261106T180000\nRRULE:FREQ=WEEKLY;UNTIL=20261113T225959Z\n"
            "EXDATE;TZID=Europe/Paris:20261106T134500\nEXDATE;TZID=Europe/Paris:20261113T134500\n"
            "SUMMARY:Zombie-TME\nEND:VEVENT\n"
            # 3. RECURRENCE-ID orphelin sans maître
            "BEGIN:VEVENT\nUID:ORPHAN-REC\nRECURRENCE-ID;TZID=Europe/Paris:20261001T083000\n"
            "DTSTART;TZID=Europe/Paris:20261001T083000\nDTEND;TZID=Europe/Paris:20261001T103000\n"
            "SUMMARY:Orphan-Override\nEND:VEVENT\n"
            "END:VCALENDAR\n"
        )
        events, vtz = parse_ics_events(dirty_ics)
        out = build_ics_calendar(events, vtimezone_block=vtz)
        self.assertNotIn("METHOD:PUBLISH", out)
        self.assertNotIn("TZNAME:UTC+2", out)
        self.assertIn("TZNAME:CEST", out)
        self.assertNotIn("X-APPLE-", out)
        self.assertNotIn("X-CALENDARSERVER-RECURRENCE-SET", out)
        self.assertNotIn("EXDATE;", out)
        self.assertNotIn("EXDATE:", out)
        self.assertNotIn("ZOMBIE-SERIES", out)
        self.assertNotIn("RECURRENCE-ID", out)
        self.assertIn("UID:SINGLE-EXDATE", out)
        self.assertIn("UID:ORPHAN-REC", out)

    def test_download_param_sets_attachment_disposition(self) -> None:
        (self.tmp_path / "M1_DAC.ics").write_text(SAMPLE_ICS, encoding="utf-8")
        st, hdrs, _ = _wsgi_call(
            self.app, "/api/ics", "level=M1&parcours=DAC&ue=UM4IN800:1&general=0&download=1"
        )
        self.assertEqual(st, "200 OK")
        self.assertTrue(hdrs["content-disposition"].startswith("attachment;"))

    def test_anglais_room_override_and_validation(self) -> None:
        anglais_ics = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            "BEGIN:VEVENT\nUID:ANG-CM\nDTSTART;TZID=Europe/Paris:20260917T134500\n"
            "DTEND;TZID=Europe/Paris:20260917T164500\nLOCATION:Voir Moodle\n"
            "SUMMARY:AnglaisSTL-Anglais-Cours\nEND:VEVENT\n"
            "BEGIN:VEVENT\nUID:ANG-EXAM\nDTSTART;TZID=Europe/Paris:20261217T134500\n"
            "DTEND;TZID=Europe/Paris:20261217T164500\nLOCATION:AMPHI 25\n"
            "SUMMARY:AnglaisSTL-Anglais-Examen\nEND:VEVENT\n"
            "END:VCALENDAR\n"
        )
        (self.tmp_path / "M1_STL.ics").write_text(anglais_ics, encoding="utf-8")
        st, _, body = _wsgi_call(
            self.app,
            "/api/ics",
            "level=M1&parcours=STL&ue=ANGLAIS&general=0&anglais_room=Gr.+2+-+Salle+24.34.105",
        )
        self.assertEqual(st, "200 OK")
        text = unfold_ics(body.decode("utf-8"))
        # Cours d'anglais -> salle personnalisée
        self.assertIn("LOCATION:Gr. 2 - Salle 24.34.105", text)
        # Examen -> conserve sa vraie salle d'examen
        self.assertIn("LOCATION:AMPHI 25", text)

        # Injection / dépassement refusés en 400
        for bad in (
            "level=M1&parcours=STL&ue=ANGLAIS&anglais_room=<script>",
            "level=M1&parcours=STL&ue=ANGLAIS&anglais_room=A%0D%0ABEGIN:VEVENT",
            "level=M1&parcours=STL&ue=ANGLAIS&anglais_room=" + ("X" * 90),
        ):
            bad_st, _, _ = _wsgi_call(self.app, "/api/ics", bad)
            self.assertEqual(bad_st, "400 Bad Request", bad)


class TestJussieuAndConflicts(unittest.TestCase):
    def test_format_jussieu_location_variants(self) -> None:
        cases = {
            "Salle: 24.34.112 (reservation n° 695246)": "Tours 24-34 · 1er ét. · Salle 112",
            "Salle 14/15/406": "Tours 14-15 · 4e ét. · Salle 406",
            "Salle 56.66.201BIS": "Tours 56-66 · 2e ét. · Salle 201BIS",
            "Salle SESI : 24.25.305 et 307": "Tours 24-25 · 3e ét. · Salles 305 & 307",
            "Salle: AMPHI.56A (reservation n° 710030)": "Amphi 56A (accès Tour 56)",
            "AMPHI 25": "Amphi 25 (accès Tour 25)",
            "AMPHI A1": "Amphi A1 (Barre Cassan)",
            "AMPHI.ASTIER": "Amphi Astier (Bât. Esclangon)",
            "ATRIUM.251": "Bât. Atrium · 2e ét. · Salle 251",
            "Bâtiment Esclangon, salle 227": "Bât. Esclangon · 2e ét. · Salle 227",
            "Résa n°715129": "Salle en attente",
            "A DISTANCE": "À distance (Visio)",
        }
        for raw, expected in cases.items():
            self.assertEqual(format_jussieu_location(raw), expected, raw)

    def test_conflict_detection_and_api_endpoints(self) -> None:
        ics_stl = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            "BEGIN:VEVENT\nUID:ALG-TD1\nDTSTART;TZID=Europe/Paris:20261207T134500\n"
            "DTEND;TZID=Europe/Paris:20261207T154500\nRRULE:FREQ=WEEKLY;UNTIL=20261222T225959Z\n"
            "EXDATE;TZID=Europe/Paris:20261214T134500\nLOCATION:Salle: 24.34.105 (reservation n° 700001)\n"
            "SUMMARY:UM4IN500-ALGAV-TD1\nEND:VEVENT\n"
            "BEGIN:VEVENT\nUID:ALG-TD2\nDTSTART;TZID=Europe/Paris:20261208T104500\n"
            "DTEND;TZID=Europe/Paris:20261208T124500\nSUMMARY:UM4IN500-ALGAV-TD2\nEND:VEVENT\n"
            "END:VCALENDAR\n"
        )
        ics_dac = (
            "BEGIN:VCALENDAR\nVERSION:2.0\n"
            "BEGIN:VEVENT\nUID:MLB-TME1\nDTSTART;TZID=Europe/Paris:20261207T140000\n"
            "DTEND;TZID=Europe/Paris:20261207T160000\nRRULE:FREQ=WEEKLY;UNTIL=20261222T225959Z\n"
            "SUMMARY:UM4IN801-MLBDA-TME1\nEND:VEVENT\n"
            "BEGIN:VEVENT\nUID:MLB-CANCEL\nDTSTART;TZID=Europe/Paris:20261208T104500\n"
            "DTEND;TZID=Europe/Paris:20261208T124500\nSUMMARY:ANNULE-UM4IN801-MLBDA-TME2\nEND:VEVENT\n"
            "END:VCALENDAR\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            (tmp_path / "M1_STL.ics").write_text(ics_stl, encoding="utf-8")
            (tmp_path / "M1_DAC.ics").write_text(ics_dac, encoding="utf-8")
            docs = tmp_path / "docs"
            docs.mkdir()
            service = CalendarService(fetcher=CalDAVFetcher(local_dir=tmp_path))
            app = server.MasterCalBackend(service=service, docs_dir=docs, enable_background_refresh=False)

            # Conflit entre ALGAV TD1 et MLBDA TME1 les lundis 07/12 et 21/12 (14/12 exclu par EXDATE)
            conflicts = service.check_conflicts(
                ScheduleRequest(
                    courses=[
                        CourseFilterSpec("UM4IN500", 1),
                        CourseFilterSpec("UM4IN801", 1),
                    ],
                    level="M1",
                    specialty="STL",
                    academic_year="2026-2027",
                ),
                reference_date=dt.date(2026, 12, 1),
            )
            self.assertEqual(len(conflicts), 1)
            self.assertEqual(conflicts[0]["course_a"], "ALGAV")
            self.assertEqual(conflicts[0]["course_b"], "MLBDA")
            self.assertEqual(conflicts[0]["slot"], "14h00–15h45")
            self.assertEqual(conflicts[0]["count"], 2)

            # En passant ALGAV en Groupe 2 (et MLBDA TME2 annulé) -> 0 conflit
            st_ok, _, body_ok = _wsgi_call(
                app,
                "/api/conflicts",
                "level=M1&parcours=STL&ue=UM4IN500:2,UM4IN801:2&year=2026-2027",
            )
            self.assertEqual(st_ok, "200 OK")
            self.assertEqual(json.loads(body_ok)["conflict_count"], 0)

            # rooms=1 enrichit LOCATION dans /api/ics
            st_ics, _, body_ics = _wsgi_call(
                app,
                "/api/ics",
                "level=M1&parcours=STL&ue=UM4IN500:1&general=0&rooms=1&year=2026-2027",
            )
            self.assertEqual(st_ics, "200 OK")
            self.assertIn("LOCATION:Tours 24-34 · 1er ét. · Salle 105", unfold_ics(body_ics.decode("utf-8")))


if __name__ == "__main__":
    unittest.main()
