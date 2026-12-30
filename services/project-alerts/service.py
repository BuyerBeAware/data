"""Private registration and verified status delivery for BuyerBeAware."""
import base64
import hashlib
import hmac
import logging
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID

from flask import Flask, abort, request


def project_id(value):
    return (
        isinstance(value, str) and 0 < len(value.encode()) <= 512
        and value == value.strip() and not any(ord(char) < 32 or 127 <= ord(char) < 160 for char in value)
    )


def status(value):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= 160


def normalized(value):
    return " ".join(value.casefold().split())


def create_app(database, apple, publisher_key):
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = 384 * 1024

    @contextmanager
    def db():
        conn = sqlite3.connect(database, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    with db() as conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                id TEXT PRIMARY KEY, token TEXT UNIQUE NOT NULL, original TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS watches (
                device TEXT REFERENCES devices(id) ON DELETE CASCADE,
                project TEXT, since INTEGER NOT NULL, PRIMARY KEY (device, project)
            );
            CREATE TABLE IF NOT EXISTS states (
                project TEXT PRIMARY KEY, verified_at INTEGER NOT NULL, status TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS deliveries (
                id INTEGER PRIMARY KEY AUTOINCREMENT, device TEXT, project TEXT, status TEXT,
                expires INTEGER NOT NULL, lease INTEGER NOT NULL DEFAULT 0,
                FOREIGN KEY (device, project) REFERENCES watches(device, project) ON DELETE CASCADE
            );
        """)

    @app.get("/health")
    def health():
        return "", 204

    @app.route("/v1/alerts/registration", methods=["PUT", "DELETE"])
    def registration():
        raw = request.headers.get("Authorization", "").removeprefix("Bearer ")
        try:
            identity = UUID(raw, version=4)
            if str(identity) != raw.lower():
                abort(401)
        except ValueError:
            abort(401)
        device = hashlib.sha256(identity.bytes).hexdigest()
        if request.method == "DELETE":
            with db() as conn:
                conn.execute("DELETE FROM devices WHERE id = ?", (device,))
            return "", 204

        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        token, ids, proof = (data.get(key) for key in ("token", "projectIDs", "transaction"))
        if not (
            isinstance(token, str) and re.fullmatch("[a-f0-9]{64,256}", token)
            and isinstance(ids, list) and len(ids) <= 2000 and all(project_id(pid) for pid in ids)
            and isinstance(proof, str) and 1 <= len(proof) <= 30000
        ):
            abort(400)
        original = apple.verify_registration(proof)
        if not original:
            abort(403)

        with db() as conn:
            conn.execute("DELETE FROM devices WHERE token = ? AND id <> ?", (token, device))
            conn.execute("""
                INSERT INTO devices VALUES (?, ?, ?)
                ON CONFLICT (id) DO UPDATE SET token=excluded.token, original=excluded.original
            """, (device, token, original))
            wanted = set(ids)
            existing = {row["project"] for row in conn.execute(
                "SELECT project FROM watches WHERE device = ?", (device,)
            )}
            conn.executemany("DELETE FROM watches WHERE device = ? AND project = ?", (
                (device, pid) for pid in existing - wanted
            ))
            now = time.time_ns() // 1_000_000
            conn.executemany("INSERT INTO watches VALUES (?, ?, ?)", (
                (device, pid, now) for pid in wanted - existing
            ))
        return "", 204

    def require_publisher():
        auth = request.headers.get("Authorization", "")
        if not hmac.compare_digest(auth.encode(), ("Bearer " + publisher_key).encode()):
            abort(401)

    @app.post("/internal/verified-status")
    def verified_status():
        require_publisher()
        data = request.get_json()
        if not isinstance(data, dict):
            abort(400)
        pid, before, after, verified_at, source = (
            data.get(key) for key in ("projectID", "previousStatus", "status", "verifiedAtMillis", "sourceURL")
        )
        now = time.time_ns() // 1_000_000
        if not (
            project_id(pid) and status(before) and status(after)
            and type(verified_at) is int and 0 < verified_at <= now
            and isinstance(source, str) and len(source) <= 2048
        ):
            abort(400)
        try:
            url = urlsplit(source)
            if url.scheme != "https" or not url.hostname or url.username is not None:
                abort(400)
        except ValueError:
            abort(400)
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            prior = conn.execute("SELECT * FROM states WHERE project = ?", (pid,)).fetchone()
            if prior and prior["verified_at"] >= verified_at:
                return "", 204
            prior_status = prior["status"] if prior else normalized(before)
            conn.execute("""
                INSERT INTO states VALUES (?, ?, ?)
                ON CONFLICT (project) DO UPDATE SET
                    verified_at=excluded.verified_at, status=excluded.status
            """, (pid, verified_at, normalized(after)))
            if prior_status != normalized(after):
                conn.execute("DELETE FROM deliveries WHERE project = ?", (pid,))
                conn.execute("""
                    INSERT INTO deliveries (device, project, status, expires)
                    SELECT device, project, ?, ? FROM watches WHERE project = ? AND since < ?
                """, (after.strip(), verified_at + 86_400_000, pid, verified_at))
        return "", 204

    @app.post("/internal/deliver")
    def deliver():
        require_publisher()
        now = time.time_ns() // 1_000_000
        with db() as conn:
            conn.execute("DELETE FROM deliveries WHERE expires <= ?", (now,))
            pending = conn.execute("""
                UPDATE deliveries SET lease = ? WHERE id IN
                (SELECT id FROM deliveries WHERE lease <= ? ORDER BY id LIMIT 20)
                RETURNING id
            """, (now + 300_000, now)).fetchall()
        sent = 0
        deferred = 0
        for item in pending:
            with db() as conn:
                row = conn.execute("""
                    SELECT deliveries.*, devices.token, devices.original FROM deliveries
                    JOIN devices ON deliveries.device = devices.id WHERE deliveries.id = ? AND lease = ?
                """, (item["id"], now + 300_000)).fetchone()
            if row is None:
                continue
            try:
                outcome = "inactive"
                if apple.has_active_subscription(row["original"]):
                    outcome = apple.send(row["token"], row["project"], row["status"])
            except apple.temporary_errors:
                deferred += 1
                continue
            with db() as conn:
                if outcome in {"sent", "inactive", "gone"}:
                    conn.execute("DELETE FROM deliveries WHERE id = ?", (row["id"],))
                if outcome == "gone":
                    conn.execute("DELETE FROM devices WHERE id = ? AND token = ?", (row["device"], row["token"]))
            sent += outcome == "sent"
            deferred += outcome == "retry"
        return {"sent": sent, "claimed": len(pending), "deferred": deferred}

    return app


def secret_key(name):
    encoded = os.environ.get(f"{name}_B64")
    if encoded:
        return base64.b64decode(encoded, validate=True)
    return Path(os.environ[f"{name}_FILE"]).read_bytes()


class AppleDelivery:
    """StoreKit verification and APNs using Apple's library and standard HTTP clients."""
    def __init__(self):
        import httpx
        import jwt
        from appstoreserverlibrary.api_client import APIException, AppStoreServerAPIClient
        from appstoreserverlibrary.models.Environment import Environment
        from appstoreserverlibrary.signed_data_verifier import SignedDataVerifier, VerificationException

        self.http = httpx.Client(http2=True, timeout=8)
        self.jwt = jwt
        self.invalid = VerificationException
        self.temporary_errors = (httpx.HTTPError, APIException, VerificationException)
        self.bundle = os.environ["BBA_BUNDLE_ID"]
        self.product = os.environ["BBA_PRO_PRODUCT_ID"]
        sandbox = os.environ["BBA_APPLE_ENVIRONMENT"] == "sandbox"
        if os.environ["BBA_APPLE_ENVIRONMENT"] not in {"sandbox", "production"}:
            raise ValueError("Set BBA_APPLE_ENVIRONMENT to sandbox or production")
        environment = Environment.SANDBOX if sandbox else Environment.PRODUCTION
        roots = [path.read_bytes() for path in Path(os.environ["BBA_APPLE_ROOTS"]).glob("*.cer")]
        if not roots:
            raise ValueError("Apple root certificates are required")
        app_id = None if sandbox else int(os.environ["BBA_APP_APPLE_ID"])
        self.verifier = SignedDataVerifier(roots, True, environment, self.bundle, app_id)
        self.sandbox_diagnostic_verifier = (
            None if sandbox else SignedDataVerifier(roots, True, Environment.SANDBOX, self.bundle, None)
        )
        self.server = AppStoreServerAPIClient(
            secret_key("BBA_STOREKIT_KEY"), os.environ["BBA_STOREKIT_KEY_ID"],
            os.environ["BBA_STOREKIT_ISSUER_ID"], self.bundle, environment
        )
        self.push_key = secret_key("BBA_APNS_KEY")
        self.push_key_id = os.environ["BBA_APNS_KEY_ID"]
        self.team = os.environ["BBA_APPLE_TEAM_ID"]
        self.host = "api.sandbox.push.apple.com" if sandbox else "api.push.apple.com"
        self.provider_token = None
        self.token_time = 0

    def eligible(self, txn):
        return (
            txn.productId == self.product and txn.type is not None
            and txn.type.value == "Auto-Renewable Subscription" and txn.revocationDate is None
            and not txn.isUpgraded and txn.expiresDate is not None and txn.expiresDate > time.time() * 1000
        )

    def verify_registration(self, proof):
        try:
            txn = self.verifier.verify_and_decode_signed_transaction(proof)
        except self.invalid as error:
            result = error.status.name
            if result == "INVALID_ENVIRONMENT" and self.sandbox_diagnostic_verifier is not None:
                try:
                    self.sandbox_diagnostic_verifier.verify_and_decode_signed_transaction(proof)
                except self.invalid:
                    pass
                else:
                    result = "SANDBOX_TRANSACTION"
            logging.getLogger(__name__).warning("StoreKit registration rejected: %s", result)
            return None
        if not self.eligible(txn):
            logging.getLogger(__name__).warning("StoreKit registration rejected: INELIGIBLE_SUBSCRIPTION")
            return None
        return txn.originalTransactionId

    def has_active_subscription(self, original):
        response = self.server.get_all_subscription_statuses(original)
        for group in response.data or []:
            for entry in group.lastTransactions or []:
                if entry.originalTransactionId != original or entry.status is None or entry.status.value != 1:
                    continue
                txn = self.verifier.verify_and_decode_signed_transaction(entry.signedTransactionInfo)
                if txn.originalTransactionId == original and self.eligible(txn):
                    return True
        return False

    def send(self, token, pid, change):
        now = int(time.time())
        if self.provider_token is None or now - self.token_time >= 2400:
            self.provider_token = self.jwt.encode(
                {"iss": self.team, "iat": now}, self.push_key,
                algorithm="ES256", headers={"kid": self.push_key_id}
            )
            self.token_time = now
        response = self.http.post(
            f"https://{self.host}/3/device/{token}",
            headers={
                "authorization": f"bearer {self.provider_token}", "apns-topic": self.bundle,
                "apns-push-type": "alert", "apns-expiration": "0",
                "apns-collapse-id": hashlib.sha256(pid.encode()).hexdigest(),
            },
            json={"aps": {"alert": {"title": "Saved project updated", "body": change}, "sound": "default"},
                  "bbaProjectID": pid},
        )
        if response.status_code == 200:
            return "sent"
        if response.status_code == 410:
            return "gone"
        return "retry"


def from_environment():
    key = os.environ["BBA_ALERT_PUBLISHER_KEY"]
    if len(key) < 32:
        raise ValueError("BBA_ALERT_PUBLISHER_KEY must have at least 32 characters")
    return create_app(os.environ["BBA_ALERT_DB"], AppleDelivery(), key)
