import json
import logging
import os
import re
import sqlite3
from datetime import datetime
from pathlib import Path
from threading import RLock, Thread
from time import sleep

from flask import Flask, g, jsonify, render_template, request

from .auth import Auth
from .prediction import OccupancyPrediction
from .storage import EventConflict, connect, ingest, initialize, read_state, utc_now

ROOT = Path(__file__).resolve().parents[1]
IDENTIFIER = re.compile(r"[a-zA-Z0-9_-]{1,80}")


def validate(data, settings):
    if not isinstance(data, dict):
        raise ValueError("Isi permintaan harus berupa objek JSON")
    kind = data.get("type")
    if kind not in ("masuk", "keluar", "heartbeat"):
        raise ValueError("Jenis event tidak dikenal")
    fields = {"type", "device_id", "event_seq", "available", "gate", "occurred_at"}
    if kind == "heartbeat":
        fields |= {"boot_seq", "heartbeat_seq", "journal_state"}
        if "gate_direction" in data:
            fields.add("gate_direction")
            allowed = ("masuk", "keluar") if data.get("gate") == "Open" else (None,)
            if data["gate_direction"] not in allowed:
                raise ValueError("Arah palang tidak sesuai status")
    else:
        fields.add("event_id")
    if data.keys() != fields:
        raise ValueError("Field permintaan tidak sesuai kontrak")
    if data["device_id"] != settings["device_id"]:
        raise ValueError("Perangkat tidak dikenal")
    if data["gate"] not in ("Open", "Closed"):
        raise ValueError("Status palang harus Open atau Closed")
    integers = {"available": (0, settings["capacity"]),
                "event_seq": (int(kind != "heartbeat"), 2**53 - 1)}
    if kind == "heartbeat":
        integers.update(boot_seq=(1, 2**53 - 1), heartbeat_seq=(1, 2**53 - 1))
        if data["journal_state"] not in ("ok", "fault"):
            raise ValueError("Kondisi jurnal tidak valid")
    elif not isinstance(data["event_id"], str) or not IDENTIFIER.fullmatch(data["event_id"]):
        raise ValueError("ID event tidak valid")
    for key, (low, high) in integers.items():
        if type(data[key]) is not int or not low <= data[key] <= high:
            raise ValueError(f"Nilai {key} di luar batas")
    timestamp = data["occurred_at"]
    if timestamp is not None:
        if not isinstance(timestamp, str) or not timestamp.endswith("Z"):
            raise ValueError("Waktu kejadian harus UTC atau null")
        datetime.fromisoformat(timestamp[:-1] + "+00:00")
    return data


def create_app(database=None):
    app = Flask(__name__, template_folder=str(ROOT / "dashboard"),
                static_folder=str(ROOT / "dashboard" / "static"))
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    settings = json.loads((ROOT / "config" / "parking.json").read_text(encoding="utf-8"))
    db_path = Path(database or os.getenv("PARKING_DB") or ROOT / "instance" / "parking.sqlite3")
    initialize(db_path)
    secure = os.getenv("PARKING_SECURE") == "1"
    app.config["PARKING_SECURE"] = secure
    if secure:
        app.register_blueprint(Auth(db_path, os.getenv("PARKING_JWT_SECRET", "")).routes())
    app.config["MAX_CONTENT_LENGTH"] = 4096
    model_path = Path(os.getenv("PARKING_MODEL") or ROOT / "instance/model/occupancy.joblib")
    predictor = OccupancyPrediction(
        model_path, settings, app.logger, demo=os.getenv("PARKING_SIMULATION_DEMO") == "1"
    )
    lock = RLock()

    def snapshot():
        with lock, connect(db_path) as db:
            return read_snapshot(db)

    def read_snapshot(db):
        state = read_state(db, settings["device_id"])
        gate_events = {}
        for direction in ("masuk", "keluar"):
            row = db.execute(
                """SELECT COUNT(*) AS total, MAX(event_seq) AS last_seq
                   FROM vehicle_events WHERE device_id=? AND type=?""",
                (settings["device_id"], direction),
            ).fetchone()
            last = db.execute(
                """SELECT received_at FROM vehicle_events
                   WHERE device_id=? AND event_seq=?""",
                (settings["device_id"], row["last_seq"]),
            ).fetchone() if row["last_seq"] is not None else None
            gate_events[direction] = {
                "total": row["total"], "last_event_seq": row["last_seq"],
                "last_received_at": last["received_at"] if last else None,
            }
        now = utc_now()
        capacity = settings["capacity"]
        device = "awaiting_device"
        available = occupied = gate = sequence = last_seen = None
        if state is not None:
            available = state["available"]
            occupied = capacity - available
            gate, sequence, last_seen = state["gate"], state["event_seq"], state["seen_at"]
            age = (now - datetime.fromisoformat(last_seen)).total_seconds()
            device = "online"
            if age > settings["stale_seconds"]:
                device = "stale"
            elif (state["journal_state"] == "fault" or state["reported_seq"] > sequence
                  or (state["reported_seq"] == sequence
                      and state["reported_available"] != available)):
                device = "out_of_sync"
        for direction, details in gate_events.items():
            details["status"] = None
            if device == "online":
                if gate == "Closed":
                    details["status"] = "Closed"
                elif state["gate_direction"] is not None:
                    details["status"] = "Open" if state["gate_direction"] == direction else "Closed"
        return {
            "capacity": capacity, "available": available, "occupied": occupied,
            "gate": gate, "last_event_seq": sequence,
            "gate_events": gate_events,
            "device": {"state": device, "last_seen_at": last_seen,
                       "id": settings["device_id"]},
            "prediction": predictor.result(db, state, device, occupied, now),
        }

    app.extensions["parking_snapshot"] = snapshot

    def error(code, message, status):
        return jsonify(error={"code": code, "message": message}), status

    @app.get("/")
    def dashboard():
        return render_template("index.html", poll=settings["poll_seconds"])

    @app.get("/status")
    def status():
        response = jsonify(snapshot())
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/health")
    def health():
        status = snapshot()
        device = status["device"]["state"]
        ready = device == "online"
        prediction = status["prediction"]
        model = prediction["state"] if prediction["state"] == "ready" else (
            prediction["reason"] if device == "online" else predictor.load_state
        )
        return jsonify(status="ok" if ready else "degraded", storage="ok",
                       device=device, model=model, profile="secure" if secure else "local"
                       ), 200 if ready else 503

    @app.post("/event")
    def receive_event():
        if not request.is_json:
            return error("unsupported_media_type", "Gunakan application/json", 415)
        try:
            payload = request.get_json(silent=True)
            if secure and isinstance(payload, dict) and payload.get("device_id") != g.device_id:
                return error("forbidden", "Identitas perangkat tidak cocok dengan token", 403)
            event = validate(payload, settings)
            with lock:
                snapshot()
                event_id, duplicate = ingest(db_path, event, settings["capacity"])
                if event_id is not None and not duplicate and event["occurred_at"] is None:
                    predictor.invalidate()
                snapshot()
        except ValueError as exc:
            app.logger.warning("Event tidak valid: %s", exc)
            return error("invalid_event", str(exc), 400)
        except EventConflict as exc:
            app.logger.warning("Konflik event: %s", exc)
            return error("event_conflict", str(exc), 409)
        if event_id is not None and not duplicate:
            app.logger.info("Event diterima id=%s type=%s", event_id, event["type"])
        return jsonify(accepted=True, event_id=event_id, duplicate=duplicate)

    @app.errorhandler(sqlite3.Error)
    def storage_error(exc):
        app.logger.error("Penyimpanan gagal: %s", exc)
        return error("storage_unavailable", "Penyimpanan tidak tersedia", 503)

    @app.errorhandler(413)
    def oversized(_exc):
        return error("payload_too_large", "Ukuran event melebihi batas", 413)

    return app


if __name__ == "__main__":
    from waitress import serve

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    application = create_app()

    def refresh_predictions():
        while True:
            sleep(1)
            try:
                application.extensions["parking_snapshot"]()
            except sqlite3.Error:
                application.logger.exception("Pembaruan prediksi berkala gagal")

    Thread(target=refresh_predictions, daemon=True).start()
    if application.config["PARKING_SECURE"]:
        serve(application, host="127.0.0.1", port=int(os.getenv("PARKING_PORT", "5000")),
              trusted_proxy="127.0.0.1",
              trusted_proxy_headers={"x-forwarded-proto", "x-forwarded-for"})
    else:
        serve(application, host=os.getenv("PARKING_HOST", "127.0.0.1"),
              port=int(os.getenv("PARKING_PORT", "5000")))
