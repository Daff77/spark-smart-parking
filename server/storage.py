import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone


def utc_now():
    return datetime.now(timezone.utc)


@contextmanager
def connect(path):
    connection = sqlite3.connect(path, timeout=3)
    connection.row_factory = sqlite3.Row
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def initialize(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS gate_state (
                device_id TEXT PRIMARY KEY,
                available INTEGER NOT NULL,
                event_seq INTEGER NOT NULL,
                seen_at TEXT NOT NULL,
                gate TEXT NOT NULL,
                boot_seq INTEGER NOT NULL,
                heartbeat_seq INTEGER NOT NULL,
                reported_seq INTEGER NOT NULL,
                reported_available INTEGER NOT NULL,
                journal_state TEXT NOT NULL,
                gate_direction TEXT
            );
            CREATE TABLE IF NOT EXISTS vehicle_events (
                device_id TEXT NOT NULL,
                event_id TEXT NOT NULL,
                event_seq INTEGER NOT NULL,
                type TEXT NOT NULL,
                occurred_at TEXT,
                received_at TEXT NOT NULL,
                occupied_after INTEGER NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (device_id, event_id),
                UNIQUE (device_id, event_seq)
            );
            CREATE INDEX IF NOT EXISTS event_time
            ON vehicle_events (occurred_at);
        """)
        db.execute("BEGIN IMMEDIATE")
        columns = db.execute("PRAGMA table_info(gate_state)")
        if not any(column["name"] == "gate_direction" for column in columns):
            db.execute("ALTER TABLE gate_state ADD COLUMN gate_direction TEXT")


def read_state(db, device_id):
    return db.execute(
        "SELECT * FROM gate_state WHERE device_id = ?", (device_id,)
    ).fetchone()


class EventConflict(Exception):
    pass


def ingest(path, event, capacity):
    device = event["device_id"]
    sequence = event["event_seq"]
    available = event["available"]
    now = utc_now().isoformat()
    with connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        state = read_state(db, device)
        if event["type"] == "heartbeat":
            if state is None:
                if sequence != 0 or event["journal_state"] != "ok":
                    raise EventConflict("Baseline menunggu pengaturan awal")
                db.execute(
                    """INSERT INTO gate_state (
                           device_id, available, event_seq, seen_at, gate, boot_seq, heartbeat_seq,
                           reported_seq, reported_available, journal_state, gate_direction
                       ) VALUES (?, ?, 0, ?, ?, ?, ?, 0, ?, ?, ?)""",
                    (device, available, now, event["gate"], event["boot_seq"],
                     event["heartbeat_seq"], available, event["journal_state"],
                     event.get("gate_direction")),
                )
            elif (event["boot_seq"], event["heartbeat_seq"]) > (
                state["boot_seq"], state["heartbeat_seq"]
            ):
                db.execute(
                    """UPDATE gate_state SET seen_at=?, gate=?, boot_seq=?,
                       heartbeat_seq=?, reported_seq=?, reported_available=?,
                       journal_state=?, gate_direction=? WHERE device_id=?""",
                    (now, event["gate"], event["boot_seq"], event["heartbeat_seq"],
                     sequence, available, event["journal_state"], event.get("gate_direction"), device),
                )
            return None, False

        event_id = event["event_id"]
        payload = json.dumps(event, sort_keys=True)
        previous = db.execute(
            "SELECT payload FROM vehicle_events WHERE device_id=? AND event_id=?",
            (device, event_id),
        ).fetchone()
        if previous:
            if previous["payload"] != payload:
                raise EventConflict("ID event sudah dipakai dengan isi berbeda")
            return event_id, True
        if state is None or sequence != state["event_seq"] + 1:
            raise EventConflict("Nomor urut event tidak sesuai baseline")
        delta = -1 if event["type"] == "masuk" else 1
        if available != state["available"] + delta:
            raise EventConflict("Kuota tidak sesuai dengan arah event")
        db.execute(
            "INSERT INTO vehicle_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (device, event_id, sequence, event["type"], event["occurred_at"],
             now, capacity - available, payload),
        )
        db.execute(
            "UPDATE gate_state SET available=?, event_seq=?, seen_at=? WHERE device_id=?",
            (available, sequence, now, device),
        )
        return event_id, False
