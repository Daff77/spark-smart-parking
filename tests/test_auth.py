import json
import secrets
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import jwt

from server.app import create_app
from server.auth import AUDIENCE, HASHER, ISSUER
from server.storage import connect, utc_now


class SecureApiTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.db = Path(directory.name) / "test.sqlite3"
        self.key = secrets.token_urlsafe(48)
        self.secret = secrets.token_urlsafe(32)
        self.capacity = json.loads(
            (Path(__file__).resolve().parents[1] / "config" / "parking.json").read_text()
        )["capacity"]
        with patch.dict("os.environ", PARKING_SECURE="1", PARKING_JWT_SECRET=self.key,
                        PARKING_MODEL=str(Path(directory.name) / "no-model.joblib")):
            self.client = create_app(self.db).test_client()
        with connect(self.db) as db:
            db.executemany("INSERT INTO credentials VALUES (?, ?, ?, ?, 1)", [
                ("device", "gate-01", HASHER.hash(self.secret), "test-device"),
                ("admin", "operator", HASHER.hash(self.secret), "test-admin"),
            ])
        self.heartbeat = {
            "type": "heartbeat", "device_id": "gate-01", "available": self.capacity,
            "gate": "Closed", "event_seq": 0, "occurred_at": None,
            "boot_seq": 1, "heartbeat_seq": 1, "journal_state": "ok",
        }

    def post(self, route, data, token=None):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return self.client.post(route, json=data, headers=headers, base_url="https://localhost")

    def device_token(self):
        response = self.post("/device/token", {
            "device_id": "gate-01", "provisioning_secret": self.secret,
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["expires_in"], 900)
        return response.json["access_token"]

    def test_secure_event_lifecycle(self):
        self.assertEqual(self.client.get("/status").status_code, 403)
        self.assertEqual(self.post("/event", self.heartbeat).status_code, 401)
        device = self.device_token()
        admin = self.post("/login", {"username": "operator", "password": self.secret})
        self.assertEqual(self.post("/event", self.heartbeat, admin.json["access_token"]).status_code,
                         403)
        other_device = {**self.heartbeat, "device_id": "gate-02"}
        self.assertEqual(self.post("/event", other_device, device).status_code, 403)
        self.assertEqual(self.post("/event", self.heartbeat, device).status_code, 200)
        event = {
            "type": "masuk", "device_id": "gate-01", "available": self.capacity - 1, "gate": "Closed",
            "event_seq": 1, "occurred_at": None, "event_id": "gate-01-1",
        }
        self.assertEqual(self.post("/event", event, device).status_code, 200)
        self.assertTrue(self.post("/event", event, self.device_token()).json["duplicate"])
        status = self.client.get("/status", base_url="https://localhost")
        self.assertEqual(status.json["available"], self.capacity - 1)
        departure = dict(event, type="keluar", available=self.capacity,
                         event_seq=2, event_id="gate-01-2")
        self.assertEqual(self.post("/event", departure, device).status_code, 200)
        self.assertEqual(self.client.get("/status", base_url="https://localhost").json["available"],
                         self.capacity)
        with connect(self.db) as db:
            db.execute("UPDATE credentials SET enabled=0 WHERE role='device'")
        self.assertEqual(self.post("/event", event, device).status_code, 401)

    def test_gate_direction_from_authenticated_heartbeats(self):
        token = self.device_token()
        cases = [
            ("Open", {}, {"masuk": None, "keluar": None}),
            ("Open", {"gate_direction": "masuk"}, {"masuk": "Open", "keluar": "Closed"}),
            ("Open", {"gate_direction": "keluar"}, {"masuk": "Closed", "keluar": "Open"}),
            ("Closed", {"gate_direction": None}, {"masuk": "Closed", "keluar": "Closed"}),
        ]
        for sequence, (gate, optional_fields, expected) in enumerate(cases, 1):
            with self.subTest(gate=gate, **optional_fields):
                heartbeat = dict(self.heartbeat, gate=gate, heartbeat_seq=sequence,
                                 **optional_fields)
                self.assertEqual(self.post("/event", heartbeat, token).status_code, 200)
                status = self.client.get("/status", base_url="https://localhost")
                self.assertEqual(status.json["gates"], expected)
        invalid = dict(self.heartbeat, gate="Closed", gate_direction="keluar", heartbeat_seq=5)
        self.assertEqual(self.post("/event", invalid, token).status_code, 400)

    def test_invalid_and_expired_tokens(self):
        now = utc_now()
        claims = {
            "sub": "gate-01", "role": "device", "ver": "test-device",
            "iss": ISSUER, "aud": AUDIENCE, "iat": now - timedelta(minutes=16),
            "exp": now - timedelta(minutes=1),
        }
        expired = jwt.encode(claims, self.key, algorithm="HS256")
        unsigned = jwt.encode(claims, "", algorithm="none")
        claims["exp"] = now + timedelta(minutes=5)
        wrong_key = jwt.encode(claims, secrets.token_urlsafe(48), algorithm="HS256")
        for token in (expired, unsigned, wrong_key):
            self.assertEqual(self.post("/event", self.heartbeat, token).status_code, 401)

    def test_five_attempt_lockout_and_recovery(self):
        start = utc_now()
        bad_login = {"username": "operator", "password": "wrong"}
        good_login = {"username": "operator", "password": self.secret}
        with patch("server.auth.utc_now", return_value=start):
            for _ in range(5):
                self.assertEqual(self.post("/login", bad_login).status_code, 401)
            locked = self.post("/login", good_login)
            self.assertEqual(locked.status_code, 429)
            self.assertEqual(locked.headers["Retry-After"], "300")
        with patch("server.auth.utc_now", return_value=start + timedelta(minutes=5)):
            self.assertEqual(self.post("/login", good_login).status_code, 200)
