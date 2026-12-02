import argparse
import getpass
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from flask import Blueprint, g, jsonify, request

from .storage import connect, initialize, utc_now

ROOT = Path(__file__).resolve().parents[1]
IDENTITY = re.compile(r"[a-zA-Z0-9_.-]{1,80}")
ISSUER = "smart-parking-uinsa"
AUDIENCE = "smart-parking-api"
TOKEN_TTL = 900
HASHER = PasswordHasher()


def initialize_auth(path):
    with connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS credentials (
                role TEXT NOT NULL, identity TEXT NOT NULL, secret_hash TEXT NOT NULL,
                generation TEXT NOT NULL, enabled INTEGER NOT NULL,
                PRIMARY KEY (role, identity)
            );
            CREATE TABLE IF NOT EXISTS auth_attempts (
                role TEXT NOT NULL, identity TEXT NOT NULL, count INTEGER NOT NULL,
                locked_until INTEGER NOT NULL, PRIMARY KEY (role, identity)
            );
        """)


class Auth:
    def __init__(self, path, key):
        if len(key) < 32:
            raise ValueError("PARKING_JWT_SECRET minimal 32 karakter")
        self.path = path
        self.key = key
        self.dummy_hash = HASHER.hash(secrets.token_urlsafe(32))
        initialize_auth(path)

    def issue(self, role, identity, secret):
        now = utc_now()
        epoch = int(now.timestamp())
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            account = db.execute(
                "SELECT * FROM credentials WHERE role=? AND identity=?", (role, identity)
            ).fetchone()
            attempt_key = identity if account else "!" + (request.remote_addr or "unknown")
            attempts = db.execute(
                "SELECT * FROM auth_attempts WHERE role=? AND identity=?", (role, attempt_key)
            ).fetchone()
            if attempts and attempts["locked_until"] > epoch:
                return None, attempts["locked_until"] - epoch
            try:
                verified = HASHER.verify(account["secret_hash"] if account else self.dummy_hash,
                                          secret)
            except VerificationError:
                verified = False
            if not account or not account["enabled"] or not verified:
                count = 1 if not attempts or attempts["locked_until"] else attempts["count"] + 1
                db.execute(
                    """INSERT INTO auth_attempts VALUES (?, ?, ?, ?)
                       ON CONFLICT(role, identity) DO UPDATE
                       SET count=excluded.count, locked_until=excluded.locked_until""",
                    (role, attempt_key, count, epoch + 300 if count >= 5 else 0),
                )
                return None, 0
            db.execute("DELETE FROM auth_attempts WHERE role=? AND identity=?", (role, attempt_key))
        claims = {
            "sub": identity, "role": role, "ver": account["generation"],
            "iss": ISSUER, "aud": AUDIENCE, "iat": now,
            "exp": now + timedelta(seconds=TOKEN_TTL),
        }
        return jwt.encode(claims, self.key, algorithm="HS256"), 0

    def verify(self, header):
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer" or not token or len(token) > 2048:
            return None
        try:
            claims = jwt.decode(
                token, self.key, algorithms=["HS256"], audience=AUDIENCE, issuer=ISSUER,
                options={"require": ["sub", "role", "ver", "exp", "iat", "iss", "aud"]},
            )
        except jwt.InvalidTokenError:
            return None
        if (claims["role"] not in ("device", "admin") or not isinstance(claims["ver"], str)
                or type(claims["exp"]) is not int or type(claims["iat"]) is not int
                or not 0 < claims["exp"] - claims["iat"] <= 3600):
            return None
        with connect(self.path) as db:
            active = db.execute(
                """SELECT 1 FROM credentials
                   WHERE role=? AND identity=? AND generation=? AND enabled=1""",
                (claims["role"], claims["sub"], claims["ver"]),
            ).fetchone()
        return claims if active else None

    def routes(self):
        blueprint = Blueprint("auth", __name__)

        def login(role, identity_key, secret_key):
            data = request.get_json(silent=True)
            if not isinstance(data, dict) or set(data) != {identity_key, secret_key}:
                return jsonify(error={"code": "invalid_credentials_payload"}), 400
            identity, secret = data[identity_key], data[secret_key]
            if (not isinstance(identity, str) or not IDENTITY.fullmatch(identity)
                    or not isinstance(secret, str) or not 1 <= len(secret) <= 256):
                return jsonify(error={"code": "invalid_credentials_payload"}), 400
            token, retry = self.issue(role, identity, secret)
            if retry:
                return jsonify(error={"code": "temporarily_locked"}), 429, {"Retry-After": str(retry)}
            if token is None:
                return jsonify(error={"code": "invalid_credentials"}), 401
            return jsonify(access_token=token, token_type="Bearer", expires_in=TOKEN_TTL), 200, {
                "Cache-Control": "no-store",
            }

        @blueprint.post("/login")
        def user_login():
            return login("admin", "username", "password")

        @blueprint.post("/device/token")
        def device_login():
            return login("device", "device_id", "provisioning_secret")

        @blueprint.before_app_request
        def secure_transport():
            if request.endpoint == "hosting_readiness":
                return None
            if not request.is_secure:
                return jsonify(error={"code": "https_required"}), 403
            if request.method == "POST" and request.endpoint == "receive_event":
                claims = self.verify(request.headers.get("Authorization", ""))
                if claims is None:
                    return jsonify(error={"code": "invalid_token"}), 401, {
                        "WWW-Authenticate": "Bearer",
                    }
                if claims["role"] != "device":
                    return jsonify(error={"code": "forbidden"}), 403
                g.device_id = claims["sub"]
            return None

        return blueprint


def main():
    parser = argparse.ArgumentParser(description="Kelola kredensial Smart Parking pada server lokal")
    parser.add_argument("action", choices=("provision-device", "create-admin", "revoke-device"))
    parser.add_argument("identity")
    args = parser.parse_args()
    if not IDENTITY.fullmatch(args.identity):
        parser.error("Identitas tidak valid")
    path = Path(os.getenv("PARKING_DB") or ROOT / "instance/parking.sqlite3")
    initialize(path)
    initialize_auth(path)
    role = "admin" if args.action == "create-admin" else "device"
    if args.action == "revoke-device":
        with connect(path) as db:
            db.execute("UPDATE credentials SET enabled=0 WHERE role=? AND identity=?",
                       (role, args.identity))
        return
    if role == "device":
        secret = secrets.token_urlsafe(32)
    else:
        secret = getpass.getpass("Kata sandi admin: ")
        if not 12 <= len(secret) <= 256 or secret != getpass.getpass("Ulangi kata sandi: "):
            parser.error("Kata sandi harus cocok dan berisi 12–256 karakter")
    with connect(path) as db:
        db.execute(
            """INSERT INTO credentials VALUES (?, ?, ?, ?, 1)
               ON CONFLICT(role, identity) DO UPDATE SET secret_hash=excluded.secret_hash,
               generation=excluded.generation, enabled=1""",
            (role, args.identity, HASHER.hash(secret), secrets.token_hex(16)),
        )
        db.execute("DELETE FROM auth_attempts WHERE role=? AND identity=?", (role, args.identity))
    if role == "device":
        print(secret)


if __name__ == "__main__":
    main()
