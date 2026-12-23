-- ============================================================================
-- SKYWATCHER IMPORTED TRACK FILES V1 (migration 0004)
-- ============================================================================
-- Purpose:
--   Geometry from uploaded flight-track exports (CSV, KML, KMZ, GPX), parsed
--   server-side by src/skywatcher/fpim/track_files.py and persisted by
--   src/skywatcher/fr24/track_imports.py.
--
--   Kept apart from the screenshot-reconstruction tables (flights /
--   track_points, whose coordinate_method values describe screenshot
--   georeferencing) and from adsb_state_vectors (automated OpenSky poll).
--
-- Invariants:
--   * one source row per distinct upload, content-addressed by SHA-256; the
--     original bytes are kept verbatim in imported_track_source_blobs
--   * raw values are stored as the source states them; a timestamp without an
--     explicit zone has timestamp_utc NULL, an unstated altitude unit is
--     'unknown'
--   * a track needs at least 2 points (flight-corpus v4 trajectory gate)
--   * links to the flight corpus are candidates or conflicts only: nothing
--     here binds identity, and no flight_corpus_* row is written
-- ============================================================================

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS imported_track_sources (
    import_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source_sha256      TEXT    NOT NULL UNIQUE,
    source_filename    TEXT    NOT NULL,
    source_size_bytes  INTEGER NOT NULL,
    format             TEXT    NOT NULL CHECK (format IN ('csv','kml','kmz','gpx')),
    manifestation      TEXT    NOT NULL,
    parser_version     TEXT    NOT NULL,
    crs                TEXT    NOT NULL,
    crs_basis          TEXT    NOT NULL
                       CHECK (crs_basis IN ('format_spec','assumed_decimal_degrees')),
    track_count        INTEGER NOT NULL,
    point_count        INTEGER NOT NULL,
    diagnostics_json   TEXT    NOT NULL,
    ingested_at        TEXT    NOT NULL
);

CREATE TABLE IF NOT EXISTS imported_track_source_blobs (
    source_sha256  TEXT PRIMARY KEY
                   REFERENCES imported_track_sources(source_sha256),
    bytes          BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS imported_tracks (
    track_id          INTEGER PRIMARY KEY AUTOINCREMENT,
    import_id         INTEGER NOT NULL REFERENCES imported_track_sources(import_id),
    track_index       INTEGER NOT NULL,
    label_raw         TEXT,
    callsign_raw      TEXT,
    registration_raw  TEXT,
    icao24_raw        TEXT,
    aircraft_type_raw TEXT,
    identity_status   TEXT    NOT NULL
                      CHECK (identity_status IN
                        ('SOURCE_IDENTITY_PRESENT','UNRESOLVED','UNRESOLVED_CONFLICT')),
    identity_json     TEXT    NOT NULL,
    time_basis        TEXT    NOT NULL CHECK (time_basis IN ('timestamped','partial','none')),
    first_time_utc    TEXT,
    last_time_utc     TEXT,
    point_count       INTEGER NOT NULL CHECK (point_count >= 2),
    min_lon REAL NOT NULL, min_lat REAL NOT NULL,
    max_lon REAL NOT NULL, max_lat REAL NOT NULL,
    UNIQUE(import_id, track_index)
);
CREATE INDEX IF NOT EXISTS ix_imported_tracks_import ON imported_tracks(import_id);
CREATE INDEX IF NOT EXISTS ix_imported_tracks_callsign ON imported_tracks(callsign_raw);

CREATE TABLE IF NOT EXISTS imported_track_points (
    track_id        INTEGER NOT NULL REFERENCES imported_tracks(track_id),
    seq             INTEGER NOT NULL,
    latitude        REAL    NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude       REAL    NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    altitude_raw    REAL,
    altitude_unit   TEXT    NOT NULL CHECK (altitude_unit IN ('m','ft','unknown')),
    timestamp_raw   TEXT,
    timestamp_utc   TEXT,
    speed_raw       REAL,
    heading_raw     REAL,
    PRIMARY KEY (track_id, seq)
);

CREATE TABLE IF NOT EXISTS imported_track_corpus_candidates (
    candidate_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id          INTEGER NOT NULL REFERENCES imported_tracks(track_id),
    corpus_record_id  INTEGER NOT NULL REFERENCES flight_corpus_records(corpus_record_id),
    basis             TEXT    NOT NULL
                      CHECK (basis IN ('source_sha256','source_filename','callsign_time_overlap')),
    binding_status    TEXT    NOT NULL CHECK (binding_status IN ('candidate','conflicting')),
    evidence_json     TEXT    NOT NULL,
    created_at        TEXT    NOT NULL,
    UNIQUE(track_id, corpus_record_id, basis)
);
CREATE INDEX IF NOT EXISTS ix_imported_track_candidates_track
    ON imported_track_corpus_candidates(track_id);
