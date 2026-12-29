"""Gate: adsb_state_vectors migration + persist_batch write path."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from adsb import config
from adsb.models import StateVector
from adsb.sink import persist_batch
from skywatcher.fr24 import database as db
from skywatcher.fr24 import database_migrations as migrations


def _state(**overrides) -> StateVector:
    base = dict(
        icao24="a1b2c3",
        callsign="N767PD",
        origin_country="United States",
        time_position=1700000000,
        last_contact=1700000005,
        longitude=-66.4,
        latitude=18.2,
        baro_altitude=1500.0,
        on_ground=False,
        velocity=120.5,
        true_track=270.0,
        vertical_rate=0.0,
        geo_altitude=1520.0,
        squawk="1200",
        position_source=0,
    )
    base.update(overrides)
    return StateVector(**base)


def test_migration_0002_creates_table(tmp_path):
    dbp = tmp_path / "s.db"
    result = migrations.initialize_database(dbp)
    assert 2 in result.applied
    assert result.schema_version == migrations.LATEST_VERSION
    conn = db.connect(dbp, readonly=True)
    try:
        assert "adsb_state_vectors" in db.list_tables(conn)
    finally:
        conn.close()


def test_persist_batch_writes_rows_and_batch_record(tmp_path):
    dbp = tmp_path / "s.db"
    result = persist_batch([_state(), _state(icao24="d4e5f6", callsign=None)], db_path=dbp)

    assert result["persisted"] is True
    assert result["n_written"] == 2
    assert result["errors"] == []

    conn = db.connect(dbp, readonly=True)
    try:
        rows = conn.execute("SELECT icao24, callsign, batch_id FROM adsb_state_vectors").fetchall()
        assert {r["icao24"] for r in rows} == {"a1b2c3", "d4e5f6"}
        assert all(r["batch_id"] == result["batch_id"] for r in rows)

        batch = conn.execute(
            "SELECT batch_kind, status, n_processed FROM ingestion_batches WHERE batch_id=?",
            (result["batch_id"],),
        ).fetchone()
        assert batch["batch_kind"] == "adsb_poll"
        assert batch["status"] == "completed"
        assert batch["n_processed"] == 2
    finally:
        conn.close()


def test_persist_batch_is_idempotent_on_migrations(tmp_path):
    dbp = tmp_path / "s.db"
    persist_batch([_state()], db_path=dbp)
    result = persist_batch([_state(icao24="d4e5f6")], db_path=dbp)
    assert result["persisted"] is True

    conn = db.connect(dbp, readonly=True)
    try:
        n = conn.execute("SELECT COUNT(*) AS n FROM adsb_state_vectors").fetchone()["n"]
        assert n == 2
    finally:
        conn.close()


def test_persist_batch_empty_list(tmp_path):
    dbp = tmp_path / "s.db"
    result = persist_batch([], db_path=dbp)
    assert result["persisted"] is True
    assert result["n_written"] == 0


def test_persist_batch_prunes_rows_past_retention(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RETENTION_DAYS", 1)
    dbp = tmp_path / "s.db"
    persist_batch([_state()], db_path=dbp)

    stale_polled_at = (datetime.now(timezone.utc) - timedelta(days=5)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    conn = db.connect(dbp)
    try:
        conn.execute(
            "UPDATE adsb_state_vectors SET polled_at = ? WHERE icao24 = ?",
            (stale_polled_at, "a1b2c3"),
        )
        conn.commit()
    finally:
        conn.close()

    # The next poll's pruning pass should remove the now-stale row and keep
    # only what the fresh batch just wrote.
    result = persist_batch([_state(icao24="d4e5f6")], db_path=dbp)
    assert result["persisted"] is True

    conn = db.connect(dbp, readonly=True)
    try:
        rows = conn.execute("SELECT icao24 FROM adsb_state_vectors").fetchall()
        assert {r["icao24"] for r in rows} == {"d4e5f6"}
    finally:
        conn.close()


def test_persist_batch_retention_disabled_keeps_old_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RETENTION_DAYS", 0)
    dbp = tmp_path / "s.db"
    persist_batch([_state()], db_path=dbp)

    stale_polled_at = (datetime.now(timezone.utc) - timedelta(days=365)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    conn = db.connect(dbp)
    try:
        conn.execute(
            "UPDATE adsb_state_vectors SET polled_at = ? WHERE icao24 = ?",
            (stale_polled_at, "a1b2c3"),
        )
        conn.commit()
    finally:
        conn.close()

    persist_batch([_state(icao24="d4e5f6")], db_path=dbp)

    conn = db.connect(dbp, readonly=True)
    try:
        n = conn.execute("SELECT COUNT(*) AS n FROM adsb_state_vectors").fetchone()["n"]
        assert n == 2
    finally:
        conn.close()


def test_migration_0005_upgrades_a_v4_database_without_losing_rows(tmp_path, monkeypatch):
    dbp = tmp_path / "v4.db"
    monkeypatch.setattr(migrations, "MIGRATIONS", [m for m in migrations.MIGRATIONS if m.version <= 4])
    monkeypatch.setattr(migrations, "LATEST_VERSION", 4)
    assert migrations.initialize_database(dbp).schema_version == 4
    with db.connect(dbp) as conn:
        conn.execute(
            "INSERT INTO adsb_state_vectors (provider, icao24, time_position, latitude, longitude, on_ground, polled_at) "
            "VALUES ('opensky', 'a1b2c3', 1700000000, 18.2, -66.4, 0, '2026-11-01T00:00:00Z')"
        )
    conn.close()
    monkeypatch.undo()

    upgraded = migrations.initialize_database(dbp)
    assert upgraded.applied == [5] and upgraded.schema_version == migrations.LATEST_VERSION
    conn = db.connect(dbp, readonly=True)
    try:
        row = conn.execute("SELECT * FROM adsb_state_vectors").fetchone()
        assert row["icao24"] == "a1b2c3" and row["sources"] is None and row["position_conflict"] == 0
        assert "adsb_collection_log" in db.list_tables(conn)
        indexes = {r["name"] for r in conn.execute("PRAGMA index_list(adsb_state_vectors)")}
        assert {"ix_adsb_track", "ix_adsb_time"} <= indexes and "ix_adsb_icao24" not in indexes
        # The track of one aircraft is read from the index in time order, without a sort.
        plan = " ".join(r["detail"] for r in conn.execute(
            "EXPLAIN QUERY PLAN SELECT latitude FROM adsb_state_vectors WHERE icao24 = 'x' ORDER BY time_position"
        ))
        assert "ix_adsb_track" in plan and "TEMP B-TREE" not in plan
    finally:
        conn.close()


def test_provenance_columns_round_trip(tmp_path):
    dbp = tmp_path / "s.db"
    persist_batch([_state(icao24="~a1b2c3", registration="N1", aircraft_type="C172", db_flags=1, source_type="mlat",
                          sources=["adsbfi", "opensky"], license="x", position_conflict=True)], db_path=dbp)
    conn = db.connect(dbp, readonly=True)
    try:
        row = dict(conn.execute("SELECT * FROM adsb_state_vectors").fetchone())
    finally:
        conn.close()
    assert row["icao24"] == "~a1b2c3" and row["sources"] == "adsbfi,opensky" and row["position_conflict"] == 1
    assert (row["registration"], row["aircraft_type"], row["db_flags"], row["source_type"]) == ("N1", "C172", 1, "mlat")
