"""Gate: FPIM track-file parsing (CSV, KML, KMZ, GPX) is faithful and fails closed.

Cases mirror frontend/src/lib/flightIngestion.test.js and
tools/satim_engine/tests/test_tracks_robust.py so the browser, the standalone
CLI and the server agree on the same inputs.
"""

from __future__ import annotations

import io
import zipfile

import pytest

from skywatcher.fpim import track_files as tf

FR24_HEADER = "Timestamp,UTC,Callsign,Position,Altitude,Speed,Direction"


def _csv(*lines: str) -> bytes:
    return "\n".join(lines).encode("utf-8")


def _kmz(members: dict[str, bytes], compression: int = zipfile.ZIP_DEFLATED) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return buffer.getvalue()


GX_TRACK_KML = (
    b'<?xml version="1.0" encoding="UTF-8"?>'
    b'<kml xmlns="http://www.opengis.net/kml/2.2" xmlns:gx="http://www.google.com/kml/ext/2.2">'
    b"<Document><name>N400AH/ABC123</name><Placemark><name>trail</name><gx:Track>"
    b"<when>2026-01-01T00:00:00Z</when><gx:coord>-66.1 18.1 100</gx:coord>"
    b"<when>2026-01-01T00:01:00Z</when><gx:coord>-66.2 18.2 200</gx:coord>"
    b"</gx:Track></Placemark></Document></kml>"
)


# ---------------------------------------------------------------- formats ---


def test_track_file_format_by_extension():
    assert tf.track_file_format("a.CSV") == "csv"
    assert tf.track_file_format("dir/a.kml") == "kml"
    assert tf.track_file_format("a.kmz") == "kmz"
    assert tf.track_file_format("a.gpx") == "gpx"
    assert tf.track_file_format("a.html") is None


def test_unsupported_extension_is_unsupported_geometry():
    result = tf.parse_track_file(b"x", "capture.png")
    assert result.status == tf.UNSUPPORTED_GEOMETRY
    assert result.segments == ()


def test_oversized_source_is_limit_exceeded(monkeypatch):
    monkeypatch.setattr(tf, "MAX_SOURCE_BYTES", 10)
    assert tf.parse_track_file(b"x" * 11, "a.csv").status == tf.LIMIT_EXCEEDED


def test_point_budget_is_limit_exceeded(monkeypatch):
    monkeypatch.setattr(tf, "MAX_POINTS", 2)
    data = _csv("lat,lon", "18.1,-66.1", "18.2,-66.2", "18.3,-66.3")
    assert tf.parse_track_file(data, "a.csv").status == tf.LIMIT_EXCEEDED


# -------------------------------------------------------------------- CSV ---


def test_fr24_position_is_latitude_longitude_with_feet_and_utc():
    result = tf.parse_track_file(
        _csv(
            FR24_HEADER,
            '1766761782,2025-12-26T15:09:42Z,N540DB,"18.338324,-65.651604",250,35,333',
            '1766761792,2025-12-26T15:09:52Z,N540DB,"18.339,-65.652",300,36,334',
        ),
        "fr24.csv",
    )
    assert result.status == tf.READY
    assert result.manifestation == "FR24_POSITION"
    assert result.crs == "EPSG:4326"
    assert result.crs_basis == "assumed_decimal_degrees"
    segment = result.segments[0]
    first = segment.points[0]
    assert (first.lat, first.lon) == (18.338324, -65.651604)
    assert first.altitude_raw == 250 and first.altitude_unit == "ft"
    assert first.speed_raw == 35 and first.heading_raw == 333
    assert first.timestamp_raw == "1766761782"
    assert first.timestamp_utc == "2025-12-26T15:09:42.000Z"
    assert segment.callsign == "N540DB"
    assert segment.identity_status == "SOURCE_IDENTITY_PRESENT"
    assert segment.time_basis == "timestamped"
    assert segment.first_time_utc == "2025-12-26T15:09:42.000Z"
    assert segment.last_time_utc == "2025-12-26T15:09:52.000Z"


def test_identity_fields_are_kept_independently():
    result = tf.parse_track_file(
        _csv(
            "Timestamp,UTC,Callsign,Registration,Hex,Aircraft_Type,Position,Altitude,Speed,Direction",
            '1766761782,2025-12-26T15:09:42Z,C6062,N600UH,A7C001,C172,"18.3,-65.6",250,35,333',
            '1766761792,2025-12-26T15:09:52Z,C6062,N600UH,A7C001,C172,"18.4,-65.7",250,35,333',
        ),
        "identity.csv",
    )
    segment = result.segments[0]
    assert (segment.callsign, segment.registration, segment.icao24, segment.aircraft_type) == (
        "C6062",
        "N600UH",
        "A7C001",
        "C172",
    )


def test_conflicting_identity_is_preserved_without_a_winner():
    result = tf.parse_track_file(
        _csv("UTC,Registration,Position", '2026-01-01T00:00:00Z,N600UH,"18.1,-66.1"',
             '2026-01-01T00:01:00Z,N407PR,"18.2,-66.2"'),
        "conflict.csv",
    )
    segment = result.segments[0]
    assert segment.identity_status == "UNRESOLVED_CONFLICT"
    assert segment.identity_values["registration"] == ("N407PR", "N600UH")
    assert segment.registration is None


def test_header_found_after_long_preamble():
    preamble = [f"metadata row {i}" for i in range(75)]
    result = tf.parse_track_file(
        _csv(*preamble, FR24_HEADER, '1,2026-01-01T00:00:00Z,N1,"18.1,-66.1",100,20,90',
             '2,2026-01-01T00:00:05Z,N1,"18.2,-66.2",100,20,90'),
        "preamble.csv",
    )
    assert result.status == tf.READY
    assert result.diagnostics["header_index"] == 75


def test_header_beyond_scan_window_is_schema_unresolved():
    preamble = [f"metadata row {i}" for i in range(tf.HEADER_SCAN_ROWS)]
    result = tf.parse_track_file(_csv(*preamble, "lat,lon", "18.1,-66.1", "18.2,-66.2"), "late.csv")
    assert result.status == tf.SCHEMA_UNRESOLVED


def test_semicolon_split_coordinates_and_cp1252_text():
    data = "time;latitude;longitude;callsign\n2026-01-01T00:00:00Z;18.1;-66.1;CAFÉ\n2026-01-01T00:00:10Z;18.2;-66.2;CAFÉ\n"
    result = tf.parse_track_file(data.encode("cp1252"), "semi.csv")
    assert result.status == tf.READY
    assert result.manifestation == "SPLIT_COORDINATES"
    assert result.diagnostics["delimiter"] == ";"
    assert result.diagnostics["encoding"] == "cp1252"
    assert result.segments[0].callsign == "CAFÉ"
    assert result.segments[0].points[0].altitude_unit == "unknown"


def test_bom_utf8_is_read():
    data = "\ufefflat,lon\n18.1,-66.1\n18.2,-66.2\n".encode("utf-8")
    result = tf.parse_track_file(data, "bom.csv")
    assert result.status == tf.READY
    assert result.diagnostics["encoding"] == "utf-8-sig"


def test_altitude_unit_follows_the_column_name():
    meters = tf.parse_track_file(_csv("lat,lon,baro_altitude", "18.1,-66.1,500", "18.2,-66.2,510"), "m.csv")
    feet = tf.parse_track_file(_csv("lat,lon,altitude_ft", "18.1,-66.1,500", "18.2,-66.2,510"), "f.csv")
    generic = tf.parse_track_file(_csv("lat,lon,altitude", "18.1,-66.1,500", "18.2,-66.2,510"), "g.csv")
    assert meters.segments[0].points[0].altitude_unit == "m"
    assert feet.segments[0].points[0].altitude_unit == "ft"
    assert generic.segments[0].points[0].altitude_unit == "unknown"


def test_zone_less_and_compact_times_are_not_promoted_to_utc():
    result = tf.parse_track_file(
        _csv("time,lat,lon", "2026-01-01 00:00:00,18.1,-66.1", "20260101,18.2,-66.2"), "naive.csv"
    )
    points = result.segments[0].points
    assert [p.timestamp_raw for p in points] == ["2026-01-01 00:00:00", "20260101"]
    assert [p.timestamp_utc for p in points] == [None, None]
    assert result.segments[0].time_basis == "none"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2026-01-01T00:00:00Z", "2026-01-01T00:00:00.000Z"),
        ("2026-01-01T04:00:00+04:00", "2026-01-01T00:00:00.000Z"),
        ("2026-01-01T00:00:00.5Z", "2026-01-01T00:00:00.500Z"),
        ("1766761782", "2025-12-26T15:09:42.000Z"),
        ("1766761782000", "2025-12-26T15:09:42.000Z"),
        ("2026-01-01T00:00:00", None),
        ("20260101", None),
        ("not a time", None),
        ("", None),
    ],
)
def test_normalize_timestamp(raw, expected):
    assert tf.normalize_timestamp(raw) == expected


def test_derived_segment_table_chains_only_connected_rows():
    result = tf.parse_track_file(
        _csv(
            "Seg_ID,Start_Lat,Start_Lon,End_Lat,End_Lon",
            "S1,18.1,-66.1,18.2,-66.2",
            "S2,18.2,-66.2,18.3,-66.3",
            "S3,17.9,-65.9,17.8,-65.8",
        ),
        "segments.csv",
    )
    assert result.status == tf.READY
    assert result.manifestation == "DERIVED_SEGMENT_TABLE"
    assert [len(s.points) for s in result.segments] == [3, 2]
    assert [(p.lat, p.lon) for p in result.segments[0].points] == [(18.1, -66.1), (18.2, -66.2), (18.3, -66.3)]


def test_header_only_csv_is_empty_track():
    assert tf.parse_track_file(_csv(FR24_HEADER), "empty.csv").status == tf.EMPTY_TRACK


def test_out_of_range_positions_fail_closed():
    result = tf.parse_track_file(_csv(FR24_HEADER, '1,2026-01-01T00:00:00Z,N1,"181,-200",100,10,90'), "bad.csv")
    assert result.status == tf.COORDINATE_BINDING_UNRESOLVED
    assert result.segments == ()


def test_single_valid_point_fails_the_trajectory_gate():
    result = tf.parse_track_file(_csv("lat,lon", "18.1,-66.1", "999,-66.2"), "one.csv")
    assert result.status == tf.EMPTY_TRACK
    assert result.diagnostics["rejected_segments"][0]["reason"] == "fewer_than_2_points"
    assert result.diagnostics["invalid_rows"] == 1


def test_non_track_csv_is_schema_unresolved():
    assert tf.parse_track_file(_csv("name,value", "a,1"), "other.csv").status == tf.SCHEMA_UNRESOLVED


def test_unterminated_quote_is_malformed_csv():
    result = tf.parse_track_file(_csv("lat,lon,note", '18.1,-66.1,"open', "18.2,-66.2,x"), "q.csv")
    assert result.status == tf.MALFORMED_CSV


# -------------------------------------------------------------------- KML ---


def test_kml_gx_track_pairs_when_and_coord():
    result = tf.parse_track_file(GX_TRACK_KML, "gx.kml")
    assert result.status == tf.READY
    assert result.manifestation == "KML_GX_TRACK"
    assert result.crs_basis == "format_spec"
    segment = result.segments[0]
    assert segment.label == "trail"
    assert segment.callsign == "ABC123"
    assert segment.time_basis == "timestamped"
    assert (segment.points[1].lat, segment.points[1].lon, segment.points[1].altitude_raw) == (18.2, -66.2, 200)
    assert segment.points[1].altitude_unit == "m"


def test_kml_linestring_is_untimed_path():
    kml = (
        b'<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><LineString>'
        b"<coordinates>-66.1,18.1,100 -66.2, 18.2,200\n-66.3,18.3</coordinates>"
        b"</LineString></Placemark></kml>"
    )
    result = tf.parse_track_file(kml, "line.kml")
    assert result.manifestation == "KML_LINESTRING"
    assert [(p.lat, p.lon) for p in result.segments[0].points] == [(18.1, -66.1), (18.2, -66.2), (18.3, -66.3)]
    assert result.segments[0].time_basis == "none"


def _reg(registration: str) -> str:
    return f"<description>https://www.flightradar24.com/reg/{registration} Aircraft (C208)</description>"


def _line(name: str, description: str, lon: float) -> str:
    return (
        f"<Placemark><name>{name}</name>{description}"
        f"<LineString><coordinates>{lon},18.1 {lon + 0.1},18.2</coordinates></LineString></Placemark>"
    )


def test_each_placemark_keeps_its_own_aircraft():
    kml = (
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>two aircraft</name>'
        + _line("a", _reg("n111aa"), -66.1)
        + _line("b", _reg("n222bb"), -66.5)
        + "</Document></kml>"
    ).encode()
    result = tf.parse_track_file(kml, "two.kml")
    assert result.ready
    assert [(s.label, s.registration, s.identity_status) for s in result.segments] == [
        ("a", "N111AA", "SOURCE_IDENTITY_PRESENT"),
        ("b", "N222BB", "SOURCE_IDENTITY_PRESENT"),
    ]


def test_document_and_placemark_aircraft_that_disagree_are_a_conflict():
    kml = (
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>N1/XYZ1</name>' + _reg("n111aa")
        + _line("a", "", -66.1) + _line("b", _reg("n222bb"), -66.5) + "</Document></kml>"
    ).encode()
    a, b = tf.parse_track_file(kml, "mixed.kml").segments
    assert (a.registration, a.callsign, a.identity_status) == ("N111AA", "XYZ1", "SOURCE_IDENTITY_PRESENT")
    assert b.identity_status == "UNRESOLVED_CONFLICT"
    assert b.identity_values["registration"] == ("N111AA", "N222BB")
    assert b.registration is None


def test_a_folder_description_applies_only_inside_its_folder():
    kml = (
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>folders</name>'
        "<Folder>" + _reg("n111aa") + _line("a", "", -66.1) + "</Folder>"
        "<Folder>" + _line("b", "", -66.5) + "</Folder>"
        "</Document></kml>"
    ).encode()
    a, b = tf.parse_track_file(kml, "folders.kml").segments
    assert a.registration == "N111AA"
    assert b.registration is None and b.identity_status == "UNRESOLVED"


def test_a_point_track_from_two_aircraft_is_a_conflict():
    def point(second: int, registration: str) -> str:
        return (
            f"<Placemark>{_reg(registration)}<TimeStamp><when>2026-01-01T00:00:{second:02d}Z</when></TimeStamp>"
            f"<Point><coordinates>-66.{second},18.{second},10</coordinates></Point></Placemark>"
        )

    kml = (
        '<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>trail</name>'
        + point(10, "n111aa") + point(20, "n222bb") + "</Document></kml>"
    ).encode()
    (segment,) = tf.parse_track_file(kml, "trail.kml").segments
    assert segment.identity_status == "UNRESOLVED_CONFLICT"
    assert segment.identity_values["registration"] == ("N111AA", "N222BB")


def test_timestamped_points_win_over_a_route_line_for_the_same_flight():
    kml = (
        b'<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
        b"<name>N1/XYZ1</name>"
        b"<description>https://www.flightradar24.com/reg/n400ah Aircraft (C208)</description>"
        b"<Placemark><TimeStamp><when>2026-01-01T00:00:00Z</when></TimeStamp>"
        b"<Point><coordinates>-66.1,18.1,10</coordinates></Point></Placemark>"
        b"<Placemark><TimeStamp><when>2026-01-01T00:00:30Z</when></TimeStamp>"
        b"<Point><coordinates>-66.2,18.2,20</coordinates></Point></Placemark>"
        b"<Placemark><name>Route</name><LineString><coordinates>-66.1,18.1 -66.2,18.2</coordinates>"
        b"</LineString></Placemark></Document></kml>"
    )
    result = tf.parse_track_file(kml, "fr24.kml")
    assert result.manifestation == "KML_TIMESTAMPED_POINTS"
    assert len(result.segments) == 1
    assert result.point_count == 2
    assert result.diagnostics["linestrings"] == 1
    segment = result.segments[0]
    assert (segment.callsign, segment.registration, segment.aircraft_type) == ("XYZ1", "N400AH", "C208")


def test_single_kml_point_is_empty_track():
    kml = (
        b'<kml xmlns="http://www.opengis.net/kml/2.2"><Placemark><Point>'
        b"<coordinates>-66.100891,18.456472,250</coordinates></Point></Placemark></kml>"
    )
    assert tf.parse_track_file(kml, "point.kml").status == tf.EMPTY_TRACK


def test_metadata_only_kml_is_empty_track():
    kml = b'<kml xmlns="http://www.opengis.net/kml/2.2"><Document><name>metadata only</name></Document></kml>'
    result = tf.parse_track_file(kml, "empty.kml")
    assert result.status == tf.EMPTY_TRACK
    assert result.manifestation == "KML_METADATA_ONLY"


@pytest.mark.parametrize(
    "payload",
    [
        (
            b'<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
            + b"<kml>&lol2;</kml>"
        ),
        b'<?xml version="1.0"?><!DOCTYPE kml SYSTEM "file:///etc/passwd"><kml/>',
        '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE x [<!ENTITY a "b">]><kml/>'.encode("utf-16"),
    ],
)
def test_dtd_and_entities_are_refused(payload):
    result = tf.parse_track_file(payload, "hostile.kml")
    assert result.status == tf.MALFORMED_XML
    assert result.diagnostics["reason"] == "dtd_or_entity_declaration_refused"


def test_gpx_with_a_dtd_is_refused():
    gpx = b'<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY a "b">]><gpx><wpt lat="18.4" lon="-66.1"/></gpx>'
    result = tf.parse_track_file(gpx, "hostile.gpx")
    assert result.status == tf.MALFORMED_XML
    assert result.diagnostics["reason"] == "dtd_or_entity_declaration_refused"


def test_utf32_is_unreadable_and_fails_closed():
    # expat reads no UTF-32, so such a file, with or without a DTD, is malformed.
    for body in ('<!DOCTYPE x [<!ENTITY a "b">]><kml/>', "<kml><name>x</name></kml>"):
        data = f'<?xml version="1.0" encoding="UTF-32"?>{body}'.encode("utf-32")
        result = tf.parse_track_file(data, "wide.kml")
        assert result.status == tf.MALFORMED_XML
        assert result.segments == ()


@pytest.mark.parametrize("encoding", ["shift_jis", "big5", "gb2312", "euc_jp"])
def test_multibyte_encoding_is_reported_not_raised(encoding):
    kml = f'<?xml version="1.0" encoding="{encoding}"?><kml><name>x</name></kml>'.encode(encoding)
    result = tf.parse_track_file(kml, "legacy.kml")
    assert result.status == tf.MALFORMED_XML
    assert result.diagnostics["reason"] == "unsupported_encoding"


def test_broken_xml_is_malformed():
    assert tf.parse_track_file(b"<kml><Placemark>", "broken.kml").status == tf.MALFORMED_XML


# -------------------------------------------------------------------- KMZ ---


def test_kmz_reads_doc_kml():
    result = tf.parse_track_file(_kmz({"other.kml": b"<kml/>", "doc.kml": GX_TRACK_KML}), "a.kmz")
    assert result.status == tf.READY
    assert result.format == "kmz"
    assert result.diagnostics["kmz_member"] == "doc.kml"


def test_kmz_falls_back_to_first_root_kml():
    result = tf.parse_track_file(_kmz({"files/x.kml": b"<kml/>", "flight.kml": GX_TRACK_KML}), "a.kmz")
    assert result.status == tf.READY
    assert result.diagnostics["kmz_member"] == "flight.kml"


def test_kmz_without_root_kml_is_unsupported():
    result = tf.parse_track_file(_kmz({"files/x.kml": GX_TRACK_KML}), "a.kmz")
    assert result.status == tf.UNSUPPORTED_GEOMETRY


@pytest.mark.parametrize("name", ["../evil.kml", "/abs.kml", "C:/win.kml", "a/../../b.kml"])
def test_kmz_unsafe_member_paths_are_refused(name):
    result = tf.parse_track_file(_kmz({name: GX_TRACK_KML}), "a.kmz")
    assert result.status == tf.MALFORMED_ARCHIVE
    assert result.diagnostics["reason"] == "unsafe_member_path"


def test_kmz_compression_bomb_is_refused():
    bomb = b"<kml>" + b" " * 5_000_000 + b"</kml>"
    result = tf.parse_track_file(_kmz({"doc.kml": bomb}), "bomb.kmz")
    assert result.status == tf.MALFORMED_ARCHIVE
    assert result.diagnostics["reason"] == "compression_ratio_exceeded"


def test_kmz_too_many_entries_is_refused():
    members = {f"f{i}.txt": b"x" for i in range(tf.KMZ_MAX_ENTRIES + 1)}
    assert tf.parse_track_file(_kmz(members), "many.kmz").status == tf.MALFORMED_ARCHIVE


def test_kmz_uncompressed_total_limit(monkeypatch):
    monkeypatch.setattr(tf, "KMZ_MAX_UNCOMPRESSED_BYTES", 100)
    result = tf.parse_track_file(_kmz({"doc.kml": GX_TRACK_KML}, zipfile.ZIP_STORED), "big.kmz")
    assert result.status == tf.LIMIT_EXCEEDED


def test_not_a_zip_is_malformed_archive():
    assert tf.parse_track_file(b"not a zip", "a.kmz").status == tf.MALFORMED_ARCHIVE


# -------------------------------------------------------------------- GPX ---


GPX = (
    b'<gpx xmlns="http://www.topografix.com/GPX/1/1" version="1.1">'
    b'<wpt lat="18.0" lon="-66.0"/>'
    b"<rte><name>R</name><rtept lat=\"18.5\" lon=\"-66.5\"/><rtept lat=\"18.6\" lon=\"-66.6\"/></rte>"
    b"<trk><name>T1</name>"
    b'<trkseg><trkpt lat="18.1" lon="-66.1"><ele>10</ele><time>2026-01-01T00:00:00Z</time></trkpt>'
    b'<trkpt lat="18.2" lon="-66.2"><ele>20</ele><time>2026-01-01T00:00:10Z</time></trkpt></trkseg>'
    b'<trkseg><trkpt lat="18.3" lon="-66.3"/><trkpt lat="18.4" lon="-66.4"/></trkseg>'
    b"</trk></gpx>"
)


def test_gpx_track_segments_win_and_stay_separate():
    result = tf.parse_track_file(GPX, "a.gpx")
    assert result.status == tf.READY
    assert result.manifestation == "GPX_TRACK"
    assert [len(s.points) for s in result.segments] == [2, 2]
    assert [s.time_basis for s in result.segments] == ["timestamped", "none"]
    assert result.segments[0].label == "T1"
    assert result.segments[0].points[0].altitude_unit == "m"
    assert result.segments[0].identity_status == "UNRESOLVED"


def test_gpx_routes_then_waypoints():
    routes_only = GPX.split(b"<trk>")[0] + b"</gpx>"
    assert tf.parse_track_file(routes_only, "r.gpx").manifestation == "GPX_ROUTE"
    waypoints = (
        b'<gpx xmlns="http://www.topografix.com/GPX/1/1"><wpt lat="18.0" lon="-66.0"/>'
        b'<wpt lat="18.1" lon="-66.1"/></gpx>'
    )
    result = tf.parse_track_file(waypoints, "w.gpx")
    assert result.manifestation == "GPX_WAYPOINTS"
    assert result.point_count == 2


def test_gpx_with_dtd_is_refused():
    payload = b'<?xml version="1.0"?><!DOCTYPE gpx [<!ENTITY x "y">]><gpx/>'
    assert tf.parse_track_file(payload, "a.gpx").status == tf.MALFORMED_XML


# --------------------------------------------------------- module bounds ---


def test_module_imports_stdlib_and_defusedxml_only():
    import ast
    from pathlib import Path

    tree = ast.parse(Path(tf.__file__).read_text(encoding="utf-8"))
    imported = {
        alias.name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {node.module.split(".")[0] for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module}
    assert imported <= {
        "__future__", "csv", "io", "math", "re", "xml", "zipfile", "dataclasses", "datetime", "pathlib", "typing",
        "defusedxml",
    }
    # Every XML parse goes through defusedxml: the stdlib parser is used for types only.
    stdlib_parses = [
        node.attr
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and node.value.id == "ET"
        and node.attr in {"fromstring", "XML", "parse", "iterparse", "XMLParser", "XMLPullParser"}
    ]
    assert stdlib_parses == []
