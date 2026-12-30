-- ===========================================================================
-- ADS-B RECORDER  (migration 0005 — adsb/collector.py)
-- ===========================================================================
-- Applied by src/skywatcher/fr24/database_migrations.py on top of 0002. The new
-- adsb_state_vectors columns are added there (SQLite has no ADD COLUMN IF NOT
-- EXISTS); this file holds the parts that are idempotent on their own.
--
-- adsb_collection_log says when each feed was answering and when the recorder
-- was writing. Without it, "no aircraft" and "nobody was watching" look the same.
-- One row is one unbroken stretch in one state; ended_at moves forward while the
-- stretch lasts, so a crash leaves the row ending at the last sign of life.
-- ===========================================================================

CREATE TABLE IF NOT EXISTS adsb_collection_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    source     TEXT    NOT NULL,              -- feed name, or 'recorder'
    state      TEXT    NOT NULL CHECK (state IN ('up', 'down')),
    started_at INTEGER NOT NULL,              -- Unix epoch seconds
    ended_at   INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_adsb_log_source ON adsb_collection_log(source, started_at);

-- One aircraft's track in time order, and "the last 24 hours" across all of them.
CREATE INDEX IF NOT EXISTS ix_adsb_track ON adsb_state_vectors(icao24, time_position);
CREATE INDEX IF NOT EXISTS ix_adsb_time  ON adsb_state_vectors(time_position);
-- Covered by ix_adsb_track, and unused: every index is written for every row.
DROP INDEX IF EXISTS ix_adsb_icao24;
DROP INDEX IF EXISTS ix_adsb_batch;
