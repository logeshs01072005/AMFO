from dataclasses import dataclass
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
from fastapi import HTTPException, Request, status


logger = logging.getLogger(__name__)
PBKDF2_ITERATIONS = 600_000
PASSWORD_RESET_OTP_TTL_SECONDS = 5 * 60
PASSWORD_RESET_RESEND_COOLDOWN_SECONDS = 60
PASSWORD_RESET_MAX_ATTEMPTS = 3
DATABASE_PATH = Path(
    os.environ.get(
        "AUTH_DB_PATH",
        Path(__file__).resolve().parents[1] / "data" / "users.sqlite3",
    )
)
SESSION_SECRET = os.environ.get("SESSION_SECRET")
if not SESSION_SECRET:
    SESSION_SECRET = secrets.token_urlsafe(32)
    logger.warning(
        "SESSION_SECRET is unset; sessions will be invalidated when the server restarts."
    )

@dataclass
class PasswordResetOtp:
    email: str
    user_id: int
    full_name: str | None
    code: str
    expires_at: float
    failed_attempts: int = 0


_password_reset_otps: dict[str, PasswordResetOtp] = {}
_password_reset_last_sent: dict[str, float] = {}
_password_reset_lock = threading.Lock()


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS
    )
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${salt.hex()}${digest.hex()}"


_DUMMY_PASSWORD_HASH = hash_password(secrets.token_urlsafe(32))


def verify_password(password: str, encoded_hash: str) -> bool:
    if encoded_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            return bcrypt.checkpw(
                password.encode("utf-8"),
                encoded_hash.encode("ascii"),
            )
        except (ValueError, TypeError, UnicodeEncodeError):
            return False

    try:
        algorithm, rounds, salt_hex, digest_hex = encoded_hash.split("$")
        if algorithm != "pbkdf2_sha256":
            return False
        expected_digest = bytes.fromhex(digest_hex)
        actual_digest = hashlib.pbkdf2_hmac(
            "sha256",
            password.encode("utf-8"),
            bytes.fromhex(salt_hex),
            int(rounds),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual_digest, expected_digest)


@contextmanager
def database_connection():
    connection = sqlite3.connect(DATABASE_PATH, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
    finally:
        connection.close()


def _create_users_table(connection):
    connection.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('admin', 'user')),
            full_name TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        """
    )


def initialize_auth_database():
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database_connection() as connection:
        users_table = connection.execute(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'"
        ).fetchone()
        if users_table is None:
            _create_users_table(connection)
        else:
            table_sql = "".join(users_table["sql"].lower().split())
            columns = {
                row["name"]
                for row in connection.execute("PRAGMA table_info(users)").fetchall()
            }
            if "check(role='admin')" in table_sql:
                connection.execute("ALTER TABLE users RENAME TO users_legacy")
                _create_users_table(connection)
                connection.execute(
                    """
                    INSERT INTO users (id, email, password_hash, role, created_at)
                    SELECT id, email, password_hash, role, created_at
                    FROM users_legacy
                    """
                )
                connection.execute("DROP TABLE users_legacy")
            elif "full_name" not in columns:
                connection.execute(
                    "ALTER TABLE users ADD COLUMN full_name TEXT NOT NULL DEFAULT ''"
                )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        for column in (
            "organization",
            "designation",
            "phone",
            "country",
            "state",
            "address",
            "pincode",
            "pronouns",
        ):
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE users ADD COLUMN {column} TEXT NOT NULL DEFAULT ''"
                )
        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(users)").fetchall()
        }
        for column, definition in (
            ("is_active", "INTEGER NOT NULL DEFAULT 1"),
            ("deactivated_at", "TEXT"),
            ("deactivated_by", "INTEGER REFERENCES users(id)"),
        ):
            if column not in columns:
                connection.execute(
                    f"ALTER TABLE users ADD COLUMN {column} {definition}"
                )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS users_deactivation_idx
            ON users(role, deactivated_at)
            """
        )
        if "phone_verified" in columns:
            connection.execute("ALTER TABLE users DROP COLUMN phone_verified")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS quotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                customer_name TEXT NOT NULL,
                route_id TEXT NOT NULL,
                cargo_type TEXT NOT NULL,
                hs_code TEXT,
                customs_status TEXT NOT NULL DEFAULT 'PENDING_VERIFICATION',
                customs_status_comment TEXT,
                customs_status_updated_at TEXT,
                customs_status_updated_by INTEGER REFERENCES users(id),
                containers INTEGER NOT NULL CHECK (containers > 0),
                status TEXT NOT NULL DEFAULT 'PENDING_APPROVAL',
                shipment_status TEXT NOT NULL DEFAULT 'Not booked',
                shipment_status_updated_at TEXT,
                pricing_snapshot_json TEXT,
                weather_snapshot_json TEXT,
                pricing_checked_at TEXT,
                admin_comment TEXT,
                version INTEGER NOT NULL DEFAULT 1,
                original_data_json TEXT,
                updated_data_json TEXT,
                change_reason TEXT,
                alternative_options_json TEXT,
                expires_at TEXT,
                approved_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS quotation_revisions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quotation_id INTEGER NOT NULL REFERENCES quotations(id) ON DELETE CASCADE,
                version INTEGER NOT NULL,
                status TEXT NOT NULL,
                change_reason TEXT,
                admin_note TEXT,
                original_data_json TEXT,
                updated_data_json TEXT,
                alternative_options_json TEXT,
                expires_at TEXT,
                created_by INTEGER REFERENCES users(id),
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS manual_cargo_catalog (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                cargo_name TEXT NOT NULL,
                normalized_name TEXT NOT NULL UNIQUE,
                workflow_status TEXT NOT NULL DEFAULT 'AWAITING_ADMIN_REVIEW'
                    CHECK (workflow_status IN (
                        'AWAITING_ADMIN_REVIEW',
                        'MORE_INFORMATION_REQUIRED',
                        'APPROVED',
                        'REJECTED'
                    )),
                classification_status TEXT NOT NULL DEFAULT 'UNKNOWN'
                    CHECK (classification_status IN (
                        'UNKNOWN', 'ALLOWED', 'PENDING', 'RESTRICTED'
                    )),
                restriction_type TEXT,
                reason TEXT,
                admin_comment TEXT,
                created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                reviewed_at TEXT,
                reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cargo_verification_requests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                submitted_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
                manual_catalog_id INTEGER
                    REFERENCES manual_cargo_catalog(id) ON DELETE CASCADE,
                cargo_name TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                workflow_status TEXT NOT NULL DEFAULT 'AWAITING_ADMIN_REVIEW'
                    CHECK (workflow_status IN (
                        'AWAITING_ADMIN_REVIEW',
                        'MORE_INFORMATION_REQUIRED',
                        'APPROVED',
                        'REJECTED'
                    )),
                classification_status TEXT NOT NULL DEFAULT 'UNKNOWN'
                    CHECK (classification_status IN (
                        'UNKNOWN', 'ALLOWED', 'PENDING', 'RESTRICTED'
                    )),
                restriction_type TEXT,
                reason TEXT,
                admin_comment TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TEXT,
                reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS cargo_verification_user_idx
            ON cargo_verification_requests(user_id, id DESC)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS cargo_verification_status_idx
            ON cargo_verification_requests(workflow_status, id DESC)
            """
        )
        request_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(cargo_verification_requests)"
            ).fetchall()
        }
        if "manual_catalog_id" not in request_columns:
            connection.execute(
                """
                ALTER TABLE cargo_verification_requests
                ADD COLUMN manual_catalog_id INTEGER
                    REFERENCES manual_cargo_catalog(id) ON DELETE CASCADE
                """
            )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS cargo_verification_catalog_idx
            ON cargo_verification_requests(manual_catalog_id, id)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS cargo_verification_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id INTEGER NOT NULL
                    REFERENCES cargo_verification_requests(id) ON DELETE CASCADE,
                actor_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                actor_role TEXT NOT NULL CHECK (actor_role IN ('admin', 'user')),
                action TEXT NOT NULL CHECK (action IN (
                    'SUBMITTED',
                    'RESUBMITTED',
                    'APPROVE',
                    'REQUEST_MORE_INFORMATION',
                    'REJECT'
                )),
                cargo_name TEXT NOT NULL,
                details TEXT NOT NULL DEFAULT '',
                workflow_status TEXT NOT NULL,
                classification_status TEXT NOT NULL,
                restriction_type TEXT,
                reason TEXT,
                comment TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS customs_documents (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quotation_id INTEGER NOT NULL REFERENCES quotations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                document_type TEXT NOT NULL,
                original_filename TEXT NOT NULL,
                storage_key TEXT NOT NULL UNIQUE,
                content_type TEXT NOT NULL,
                file_size INTEGER NOT NULL CHECK (file_size > 0),
                status TEXT NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED')),
                admin_comment TEXT,
                uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                reviewed_at TEXT,
                reviewed_by INTEGER REFERENCES users(id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS customs_documents_quote_idx
            ON customs_documents(quotation_id, document_type, id DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS customs_document_reviews (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                document_id INTEGER NOT NULL REFERENCES customs_documents(id) ON DELETE CASCADE,
                reviewer_id INTEGER NOT NULL REFERENCES users(id),
                status TEXT NOT NULL CHECK (status IN ('APPROVED', 'REJECTED')),
                comment TEXT NOT NULL DEFAULT '',
                reviewed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS notifications (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                kind TEXT NOT NULL,
                title TEXT NOT NULL,
                message TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                read_at TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS notifications_user_created_idx
            ON notifications(user_id, id DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS stakeholder_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS stakeholder_feedback_created_idx
            ON stakeholder_feedback(id DESC)
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS quotation_feedback (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                quotation_id INTEGER NOT NULL REFERENCES quotations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                rating INTEGER NOT NULL CHECK (rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (quotation_id, user_id)
            )
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS quotation_feedback_created_idx
            ON quotation_feedback(id DESC)
            """
        )
        quotation_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(quotations)").fetchall()
        }
        if "shipment_status" not in quotation_columns:
            connection.execute(
                """
                ALTER TABLE quotations
                ADD COLUMN shipment_status TEXT NOT NULL DEFAULT 'Not booked'
                """
            )
        if "shipment_status_updated_at" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN shipment_status_updated_at TEXT"
            )
        if "pricing_snapshot_json" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN pricing_snapshot_json TEXT"
            )
        if "weather_snapshot_json" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN weather_snapshot_json TEXT"
            )
        if "pricing_checked_at" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN pricing_checked_at TEXT"
            )
        if "admin_comment" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN admin_comment TEXT"
            )
        if "hs_code" not in quotation_columns:
            connection.execute("ALTER TABLE quotations ADD COLUMN hs_code TEXT")
        if "customs_status" not in quotation_columns:
            connection.execute(
                """
                ALTER TABLE quotations
                ADD COLUMN customs_status TEXT NOT NULL DEFAULT 'PENDING_VERIFICATION'
                """
            )
        if "customs_status_comment" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN customs_status_comment TEXT"
            )
        if "customs_status_updated_at" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN customs_status_updated_at TEXT"
            )
        if "customs_status_updated_by" not in quotation_columns:
            connection.execute(
                "ALTER TABLE quotations ADD COLUMN customs_status_updated_by INTEGER REFERENCES users(id)"
            )
        for column, definition in (
            ("cargo_source", "TEXT NOT NULL DEFAULT 'catalog'"),
            ("cargo_verification_id", "INTEGER REFERENCES cargo_verification_requests(id) ON DELETE SET NULL"),
            ("cargo_restriction_type", "TEXT"),
            ("cargo_classification_status", "TEXT NOT NULL DEFAULT 'UNKNOWN'"),
            ("cargo_reason", "TEXT"),
        ):
            if column not in quotation_columns:
                connection.execute(
                    f"ALTER TABLE quotations ADD COLUMN {column} {definition}"
                )
        revision_columns = {
            "version": "INTEGER NOT NULL DEFAULT 1",
            "original_data_json": "TEXT",
            "updated_data_json": "TEXT",
            "change_reason": "TEXT",
            "alternative_options_json": "TEXT",
            "expires_at": "TEXT",
            "approved_at": "TEXT",
        }
        quotation_columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(quotations)").fetchall()
        }
        for column, definition in revision_columns.items():
            if column not in quotation_columns:
                connection.execute(
                    f"ALTER TABLE quotations ADD COLUMN {column} {definition}"
                )
        connection.execute(
            """
            UPDATE quotations SET status = 'SUBMITTED'
            WHERE LOWER(status) IN ('pending', 'pending approval')
            """
        )
        connection.execute(
            """
            UPDATE quotations SET status = 'REVISION_REQUIRED'
            WHERE LOWER(status) IN ('in review', 'revision required')
            """
        )
        connection.execute(
            """
            UPDATE quotations SET status = 'RESUBMITTED'
            WHERE LOWER(status) IN ('verified', 'resubmitted')
            """
        )
        connection.execute(
            """
            UPDATE quotations SET status = 'APPROVED'
            WHERE LOWER(status) = 'approved'
            """
        )
        connection.execute(
            """
            UPDATE quotations SET status = 'CANCELLED'
            WHERE LOWER(status) IN ('rejected', 'cancelled')
            """
        )
        connection.execute(
            """
            UPDATE quotations
            SET approved_at = created_at
            WHERE status = 'APPROVED' AND approved_at IS NULL
            """
        )
        connection.execute("DROP TABLE IF EXISTS password_reset_tokens")
        connection.execute("DROP TABLE IF EXISTS phone_verification_challenges")
        connection.execute("DROP TABLE IF EXISTS sms_send_log")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS captcha_challenges (
                challenge_id TEXT PRIMARY KEY,
                answer_hash TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT
            )
            """
        )

        admin_email = os.environ.get("ADMIN_EMAIL", "").strip()
        admin_password = os.environ.get("ADMIN_PASSWORD", "")
        if bool(admin_email) != bool(admin_password):
            raise RuntimeError(
                "Set both ADMIN_EMAIL and ADMIN_PASSWORD to provision the initial admin."
            )
        if not admin_email:
            logger.warning(
                "No admin account is configured. Set ADMIN_EMAIL and ADMIN_PASSWORD "
                "before signing in."
            )
            connection.commit()
            return
        if len(admin_password) < 12:
            raise RuntimeError("ADMIN_PASSWORD must be at least 12 characters long.")

        existing_admin = connection.execute(
            "SELECT id, email, password_hash FROM users WHERE role = 'admin' LIMIT 1"
        ).fetchone()
        if existing_admin is None:
            connection.execute(
                """
                INSERT INTO users (email, password_hash, role)
                VALUES (?, ?, 'admin')
                """,
                (_normalize_email(admin_email), hash_password(admin_password)),
            )
        elif (
            existing_admin["email"] != _normalize_email(admin_email)
            or not verify_password(admin_password, existing_admin["password_hash"])
        ):
            connection.execute(
                """
                UPDATE users
                SET email = ?, password_hash = ?
                WHERE id = ?
                """,
                (
                    _normalize_email(admin_email),
                    hash_password(admin_password),
                    existing_admin["id"],
                ),
            )
        connection.commit()


def authenticate_user(email: str, password: str):
    with database_connection() as connection:
        user = connection.execute(
            """
            SELECT id, email, password_hash, role, full_name, pronouns, organization,
                   designation, phone, country, state, address, pincode, is_active
            FROM users WHERE email = ?
            """,
            (_normalize_email(email),),
        ).fetchone()

    stored_hash = user["password_hash"] if user is not None else _DUMMY_PASSWORD_HASH
    password_matches = verify_password(password, stored_hash)
    if user is None or not password_matches or not user["is_active"]:
        return None
    return {
        "id": user["id"],
        "email": user["email"],
        "role": user["role"],
        "full_name": user["full_name"],
        "pronouns": user["pronouns"],
        "organization": user["organization"],
        "designation": user["designation"],
        "phone": user["phone"],
        "country": user["country"],
        "state": user["state"],
        "address": user["address"],
        "pincode": user["pincode"],
        "is_active": bool(user["is_active"]),
    }


def get_user_by_email(email: str):
    with database_connection() as connection:
        user = connection.execute(
            """
            SELECT id, email, role, full_name, pronouns, organization, designation, phone,
                   country, state, address, pincode, is_active, deactivated_at,
                   deactivated_by
            FROM users WHERE email = ?
            """,
            (_normalize_email(email),),
        ).fetchone()
    return dict(user) if user is not None else None


def create_captcha_challenge():
    left = secrets.randbelow(8) + 2
    right = secrets.randbelow(8) + 2
    operator = secrets.choice(("+", "-"))
    if operator == "-" and right > left:
        left, right = right, left
    answer = str(left + right if operator == "+" else left - right)
    challenge_id = secrets.token_urlsafe(24)
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(
        timespec="seconds"
    )
    answer_hash = hashlib.sha256(answer.encode("ascii")).hexdigest()

    with database_connection() as connection:
        connection.execute(
            "DELETE FROM captcha_challenges WHERE expires_at <= ? OR used_at IS NOT NULL",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"),),
        )
        connection.execute(
            """
            INSERT INTO captcha_challenges (challenge_id, answer_hash, expires_at)
            VALUES (?, ?, ?)
            """,
            (challenge_id, answer_hash, expires_at),
        )
        connection.commit()

    return {
        "challenge_id": challenge_id,
        "question": f"What is {left} {operator} {right}?",
    }


def verify_captcha(challenge_id: str, answer: str):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    answer_hash = hashlib.sha256(answer.strip().encode("utf-8")).hexdigest()
    with database_connection() as connection:
        challenge = connection.execute(
            """
            SELECT answer_hash FROM captcha_challenges
            WHERE challenge_id = ? AND used_at IS NULL AND expires_at > ?
            """,
            (challenge_id, now),
        ).fetchone()
        if challenge is None:
            return False

        used = connection.execute(
            """
            UPDATE captcha_challenges SET used_at = ?
            WHERE challenge_id = ? AND used_at IS NULL AND expires_at > ?
            """,
            (now, challenge_id, now),
        )
        connection.commit()
        return used.rowcount == 1 and hmac.compare_digest(
            challenge["answer_hash"], answer_hash
        )


def hash_password_bcrypt(password: str) -> str:
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > 72:
        raise ValueError("Bcrypt passwords cannot exceed 72 UTF-8 bytes.")
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("ascii")


def _purge_password_reset_state(now: float):
    for email, challenge in list(_password_reset_otps.items()):
        if now >= challenge.expires_at:
            _password_reset_otps.pop(email, None)
    for email, sent_at in list(_password_reset_last_sent.items()):
        if now - sent_at >= PASSWORD_RESET_RESEND_COOLDOWN_SECONDS:
            _password_reset_last_sent.pop(email, None)
    while len(_password_reset_otps) > 5000:
        _password_reset_otps.pop(next(iter(_password_reset_otps)))
    while len(_password_reset_last_sent) > 5000:
        _password_reset_last_sent.pop(next(iter(_password_reset_last_sent)))


def create_password_reset_otp(email: str) -> tuple[str, PasswordResetOtp | None]:
    normalized_email = _normalize_email(email)
    with database_connection() as connection:
        user = connection.execute(
            "SELECT id, email, full_name FROM users WHERE email = ?",
            (normalized_email,),
        ).fetchone()

    now = time.monotonic()
    with _password_reset_lock:
        _purge_password_reset_state(now)
        last_sent = _password_reset_last_sent.get(normalized_email)
        if (
            last_sent is not None
            and now - last_sent < PASSWORD_RESET_RESEND_COOLDOWN_SECONDS
        ):
            return "rate_limited", None

        _password_reset_last_sent[normalized_email] = now
        if user is None:
            return "not_found", None

        challenge = PasswordResetOtp(
            email=user["email"],
            user_id=user["id"],
            full_name=user["full_name"],
            code=f"{secrets.randbelow(1_000_000):06d}",
            expires_at=now + PASSWORD_RESET_OTP_TTL_SECONDS,
        )
        _password_reset_otps[normalized_email] = challenge
        return "created", challenge


def _check_password_reset_otp(
    email: str,
    code: str,
    *,
    consume: bool,
) -> tuple[int, str] | None:
    normalized_email = _normalize_email(email)
    now = time.monotonic()
    with _password_reset_lock:
        _purge_password_reset_state(now)
        challenge = _password_reset_otps.get(normalized_email)
        if challenge is None:
            return None

        if not secrets.compare_digest(challenge.code, code):
            challenge.failed_attempts += 1
            if challenge.failed_attempts >= PASSWORD_RESET_MAX_ATTEMPTS:
                _password_reset_otps.pop(normalized_email, None)
            return None

        if consume:
            _password_reset_otps.pop(normalized_email, None)
        return challenge.user_id, challenge.email


def verify_password_reset_otp(email: str, code: str) -> tuple[int, str] | None:
    return _check_password_reset_otp(email, code, consume=False)


def consume_password_reset_otp(email: str, code: str) -> tuple[int, str] | None:
    return _check_password_reset_otp(email, code, consume=True)


def invalidate_password_reset_otp(email: str, code: str):
    normalized_email = _normalize_email(email)
    with _password_reset_lock:
        challenge = _password_reset_otps.get(normalized_email)
        if challenge is not None and secrets.compare_digest(challenge.code, code):
            _password_reset_otps.pop(normalized_email, None)


def update_user_password(user_id: int, password_hash: str) -> bool:
    with database_connection() as connection:
        cursor = connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, user_id),
        )
        connection.commit()
        return cursor.rowcount == 1


def create_user(email: str, password: str, full_name: str, profile: dict | None = None):
    normalized_email = _normalize_email(email)
    profile = profile or {}
    profile_values = {
        key: str(profile.get(key, "")).strip()
        for key in (
            "pronouns",
            "organization",
            "designation",
            "phone",
            "country",
            "state",
            "address",
            "pincode",
        )
    }
    try:
        with database_connection() as connection:
            cursor = connection.execute(
                """
                INSERT INTO users (
                    email, password_hash, role, full_name, pronouns, organization,
                    designation, phone, country, state, address, pincode
                )
                VALUES (?, ?, 'user', ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    normalized_email,
                    hash_password(password),
                    full_name.strip(),
                    *profile_values.values(),
                ),
            )
            connection.commit()
            user_id = cursor.lastrowid
    except sqlite3.IntegrityError as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from error

    return {
        "id": user_id,
        "email": normalized_email,
        "role": "user",
        "full_name": full_name.strip(),
        "is_active": True,
        **profile_values,
    }


def update_user_profile(user_id: int, updates: dict):
    allowed_fields = {
        "full_name",
        "pronouns",
        "organization",
        "designation",
        "phone",
        "country",
        "state",
        "address",
        "pincode",
    }
    values = {
        key: value.strip()
        for key, value in updates.items()
        if key in allowed_fields and value is not None
    }
    if "full_name" in values and len(values["full_name"]) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter your full name.",
        )
    if not values:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Update at least one profile field.",
        )

    with database_connection() as connection:
        assignments = ", ".join(f"{key} = ?" for key in values)
        cursor = connection.execute(
            f"UPDATE users SET {assignments} WHERE id = ?",
            (*values.values(), user_id),
        )
        if cursor.rowcount != 1:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found.",
            )
        connection.commit()
        user = connection.execute(
            """
            SELECT id, email, role, full_name, pronouns, organization, designation, phone,
                   country, state, address, pincode, is_active, deactivated_at,
                   deactivated_by
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()

    return dict(user)


def create_quotation(
    user_id: int,
    customer_name: str,
    route_id: str,
    cargo_type: str,
    containers: int,
    cargo_source: str = "catalog",
    cargo_verification_id: int | None = None,
    cargo_restriction_type: str | None = None,
    cargo_classification_status: str = "UNKNOWN",
    cargo_reason: str | None = None,
    hs_code: str | None = None,
    pricing_snapshot: dict | None = None,
    weather_snapshot: dict | None = None,
):
    with database_connection() as connection:
        original_data = {
            "route_id": route_id,
            "cargo_type": cargo_type,
            "cargo_source": cargo_source,
            "cargo_verification_id": cargo_verification_id,
            "cargo_restriction_type": cargo_restriction_type,
            "cargo_classification_status": cargo_classification_status,
            "cargo_reason": cargo_reason,
            "hs_code": hs_code,
            "containers": containers,
            "pricing": pricing_snapshot,
            "weather": weather_snapshot,
        }
        cursor = connection.execute(
            """
            INSERT INTO quotations (
                created_by, customer_name, route_id, cargo_type, containers,
                cargo_source, cargo_verification_id, cargo_restriction_type,
                cargo_classification_status, cargo_reason,
                hs_code, pricing_snapshot_json, weather_snapshot_json, pricing_checked_at,
                status, version, original_data_json, updated_data_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, CURRENT_TIMESTAMP, 'SUBMITTED', 1, ?, ?)
            """,
            (
                user_id,
                customer_name,
                route_id,
                cargo_type.strip(),
                containers,
                cargo_source,
                cargo_verification_id,
                cargo_restriction_type,
                cargo_classification_status,
                cargo_reason,
                hs_code,
                json.dumps(pricing_snapshot, sort_keys=True)
                if pricing_snapshot is not None
                else None,
                json.dumps(weather_snapshot, sort_keys=True)
                if weather_snapshot is not None
                else None,
                json.dumps(original_data, sort_keys=True),
                json.dumps(original_data, sort_keys=True),
            ),
        )
        connection.commit()
        return cursor.lastrowid


def update_quotation_status(
    quotation_id: int,
    status: str,
    admin_comment: str | None = None,
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE quotations
            SET status = ?,
                admin_comment = COALESCE(?, admin_comment),
                approved_at = CASE
                    WHEN ? = 'APPROVED' THEN CURRENT_TIMESTAMP
                    ELSE approved_at
                END
            WHERE id = ?
            """,
            (status, admin_comment, status, quotation_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def update_quotation_customs_status(
    quotation_id: int,
    status: str,
    comment: str,
    reviewer_id: int,
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE quotations
            SET customs_status = ?, customs_status_comment = ?,
                customs_status_updated_at = CURRENT_TIMESTAMP,
                customs_status_updated_by = ?
            WHERE id = ?
            """,
            (status, comment, reviewer_id, quotation_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def update_quotation_pricing_snapshot(
    quotation_id: int,
    pricing_snapshot: dict,
    weather_snapshot: dict,
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE quotations
            SET pricing_snapshot_json = ?, weather_snapshot_json = ?,
                pricing_checked_at = CURRENT_TIMESTAMP,
                status = 'REVISION_REQUIRED'
            WHERE id = ? AND shipment_status = 'Not booked'
            """,
            (
                json.dumps(pricing_snapshot, sort_keys=True),
                json.dumps(weather_snapshot, sort_keys=True),
                quotation_id,
            ),
        )
        connection.commit()
        return cursor.rowcount > 0


def request_quotation_revision(
    quotation_id: int,
    original_data: dict,
    updated_data: dict,
    change_reason: str,
    admin_note: str,
    alternative_options: list,
    expires_at: str,
    admin_user_id: int | None,
):
    with database_connection() as connection:
        row = connection.execute(
            "SELECT version, shipment_status FROM quotations WHERE id = ?",
            (quotation_id,),
        ).fetchone()
        if row is None or row["shipment_status"] != "Not booked":
            return False
        version = int(row["version"] or 1) + 1
        connection.execute(
            """
            INSERT INTO quotation_revisions (
                quotation_id, version, status, change_reason, admin_note,
                original_data_json, updated_data_json,
                alternative_options_json, expires_at, created_by
            )
            VALUES (?, ?, 'REVISION_REQUIRED', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quotation_id,
                version,
                change_reason,
                admin_note,
                json.dumps(original_data, sort_keys=True),
                json.dumps(updated_data, sort_keys=True),
                json.dumps(alternative_options, sort_keys=True),
                expires_at,
                admin_user_id,
            ),
        )
        cursor = connection.execute(
            """
            UPDATE quotations
            SET status = 'REVISION_REQUIRED',
                admin_comment = ?,
                version = ?,
                original_data_json = ?,
                updated_data_json = ?,
                change_reason = ?,
                alternative_options_json = ?,
                expires_at = ?,
                approved_at = NULL,
                pricing_snapshot_json = ?,
                weather_snapshot_json = ?,
                pricing_checked_at = CURRENT_TIMESTAMP
            WHERE id = ? AND shipment_status = 'Not booked'
            """,
            (
                admin_note,
                version,
                json.dumps(original_data, sort_keys=True),
                json.dumps(updated_data, sort_keys=True),
                change_reason,
                json.dumps(alternative_options, sort_keys=True),
                expires_at,
                json.dumps(updated_data.get("pricing"), sort_keys=True)
                if updated_data.get("pricing") is not None
                else None,
                json.dumps(updated_data.get("weather"), sort_keys=True)
                if updated_data.get("weather") is not None
                else None,
                quotation_id,
            ),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            return False
        connection.commit()
        return cursor.rowcount > 0


def respond_to_quotation_revision(
    quotation_id: int,
    route_id: str,
    cargo_type: str,
    containers: int,
    pricing_snapshot: dict,
    weather_snapshot: dict,
    updated_data: dict,
    selected_alternative: dict | None = None,
    cargo_source: str = "catalog",
    cargo_verification_id: int | None = None,
    cargo_restriction_type: str | None = None,
    cargo_classification_status: str = "UNKNOWN",
    cargo_reason: str | None = None,
):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT version, shipment_status, updated_data_json, original_data_json,
                   change_reason, admin_comment, alternative_options_json,
                   expires_at
            FROM quotations WHERE id = ?
            """,
            (quotation_id,),
        ).fetchone()
        if row is None or row["shipment_status"] != "Not booked":
            return False
        previous_data = {}
        if row and row["updated_data_json"]:
            try:
                previous_data = json.loads(row["updated_data_json"])
            except json.JSONDecodeError:
                previous_data = {}
        if selected_alternative is not None:
            updated_data["selected_alternative"] = selected_alternative
        version = int(row["version"] or 1) + 1
        revision_original = json.dumps(previous_data, sort_keys=True)
        revision_updated = json.dumps(updated_data, sort_keys=True)
        connection.execute(
            """
            INSERT INTO quotation_revisions (
                quotation_id, version, status, change_reason, admin_note,
                original_data_json, updated_data_json,
                alternative_options_json, expires_at
            )
            VALUES (?, ?, 'RESUBMITTED', ?, ?, ?, ?, ?, ?)
            """,
            (
                quotation_id,
                version,
                row["change_reason"],
                row["admin_comment"],
                revision_original,
                revision_updated,
                row["alternative_options_json"],
                row["expires_at"],
            ),
        )
        cursor = connection.execute(
            """
            UPDATE quotations
            SET status = 'RESUBMITTED', route_id = ?, cargo_type = ?,
                cargo_source = ?, cargo_verification_id = ?,
                cargo_restriction_type = ?, cargo_classification_status = ?,
                cargo_reason = ?,
                containers = ?, version = ?, updated_data_json = ?,
                approved_at = NULL,
                pricing_snapshot_json = ?, weather_snapshot_json = ?,
                pricing_checked_at = CURRENT_TIMESTAMP
            WHERE id = ? AND shipment_status = 'Not booked'
            """,
            (
                route_id,
                cargo_type.strip(),
                cargo_source,
                cargo_verification_id,
                cargo_restriction_type,
                cargo_classification_status,
                cargo_reason,
                containers,
                version,
                revision_updated,
                json.dumps(pricing_snapshot, sort_keys=True),
                json.dumps(weather_snapshot, sort_keys=True),
                quotation_id,
            ),
        )
        if cursor.rowcount != 1:
            connection.rollback()
            return False
        connection.commit()
        return cursor.rowcount > 0


def mark_quotation_resubmitted(quotation_id: int):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE quotations
            SET status = 'RESUBMITTED', approved_at = NULL
            WHERE id = ? AND shipment_status = 'Not booked'
            """,
            (quotation_id,),
        )
        connection.commit()
        return cursor.rowcount > 0


def update_shipment_status(
    quotation_id: int,
    status: str,
    expected_status: str,
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE quotations
            SET shipment_status = ?, shipment_status_updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND shipment_status = ?
            """,
            (status, quotation_id, expected_status),
        )
        connection.commit()
        return cursor.rowcount > 0


def list_quotations(user_id: int | None = None):
    query = """
        SELECT q.id, q.created_by, q.customer_name, q.route_id, q.cargo_type,
               q.cargo_source, q.cargo_verification_id, q.cargo_restriction_type,
               q.cargo_classification_status, q.cargo_reason,
               q.hs_code, q.customs_status, q.customs_status_comment,
               q.customs_status_updated_at, q.customs_status_updated_by,
               q.containers, q.status, q.shipment_status,
               q.shipment_status_updated_at, q.pricing_snapshot_json,
               q.weather_snapshot_json,
               q.pricing_checked_at, q.admin_comment, q.created_at,
               q.version, q.original_data_json, q.updated_data_json,
               q.change_reason, q.alternative_options_json, q.expires_at,
               q.approved_at,
               u.email AS customer_email
        FROM quotations q
        JOIN users u ON u.id = q.created_by
    """
    parameters = ()
    if user_id is not None:
        query += " WHERE q.created_by = ?"
        parameters = (user_id,)
    query += " ORDER BY q.id DESC"

    with database_connection() as connection:
        rows = connection.execute(query, parameters).fetchall()
    quotations = []
    for row in rows:
        quotation = dict(row)
        snapshot_json = quotation.pop("pricing_snapshot_json", None)
        weather_json = quotation.pop("weather_snapshot_json", None)
        try:
            quotation["pricing_snapshot"] = (
                json.loads(snapshot_json) if snapshot_json else None
            )
        except json.JSONDecodeError:
            quotation["pricing_snapshot"] = None
        try:
            quotation["weather_snapshot"] = (
                json.loads(weather_json) if weather_json else None
            )
        except json.JSONDecodeError:
            quotation["weather_snapshot"] = None
        for source_key, target_key in (
            ("original_data_json", "original_data"),
            ("updated_data_json", "updated_data"),
            ("alternative_options_json", "alternative_options"),
        ):
            raw = quotation.pop(source_key, None)
            try:
                quotation[target_key] = json.loads(raw) if raw else (
                    [] if target_key == "alternative_options" else None
                )
            except json.JSONDecodeError:
                quotation[target_key] = (
                    [] if target_key == "alternative_options" else None
                )
        quotations.append(quotation)
    return quotations


def list_users():
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT u.id, u.email, u.full_name, u.pronouns, u.organization, u.designation,
                   u.phone, u.country, u.state, u.address, u.pincode,
                   u.role, u.created_at, u.is_active, u.deactivated_at,
                   u.deactivated_by, actor.email AS deactivated_by_email,
                   COUNT(q.id) AS total_quotes
            FROM users u
            LEFT JOIN quotations q ON q.created_by = u.id
            LEFT JOIN users actor ON actor.id = u.deactivated_by
            GROUP BY u.id
            ORDER BY u.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def deactivate_customer(user_id: int, admin_id: int):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE users
            SET is_active = 0, deactivated_at = CURRENT_TIMESTAMP,
                deactivated_by = ?
            WHERE id = ? AND role = 'user' AND is_active = 1
            """,
            (admin_id, user_id),
        )
        connection.commit()
        return cursor.rowcount == 1


def reactivate_customer(user_id: int):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE users
            SET is_active = 1
            WHERE id = ? AND role = 'user' AND is_active = 0
            """,
            (user_id,),
        )
        connection.commit()
        return cursor.rowcount == 1


def delete_user(user_id: int):
    with database_connection() as connection:
        connection.execute(
            """
            DELETE FROM manual_cargo_catalog
            WHERE created_by = ?
              AND workflow_status IN (
                  'AWAITING_ADMIN_REVIEW',
                  'MORE_INFORMATION_REQUIRED'
              )
            """,
            (user_id,),
        )
        cursor = connection.execute(
            "DELETE FROM users WHERE id = ?",
            (user_id,),
        )
        connection.commit()
        return cursor.rowcount > 0


def create_notifications(user_ids: list[int], kind: str, title: str, message: str):
    unique_user_ids = sorted(set(user_ids))
    if not unique_user_ids:
        return
    with database_connection() as connection:
        connection.executemany(
            """
            INSERT INTO notifications (user_id, kind, title, message)
            VALUES (?, ?, ?, ?)
            """,
            [(user_id, kind, title, message) for user_id in unique_user_ids],
        )
        connection.commit()


def list_notifications(user_id: int):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, kind, title, message, created_at, read_at
            FROM notifications
            WHERE user_id = ?
            ORDER BY id DESC
            LIMIT 100
            """,
            (user_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def mark_notification_read(notification_id: int, user_id: int):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE notifications
            SET read_at = CURRENT_TIMESTAMP
            WHERE id = ? AND user_id = ? AND read_at IS NULL
            """,
            (notification_id, user_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def mark_all_notifications_read(user_id: int):
    with database_connection() as connection:
        connection.execute(
            """
            UPDATE notifications
            SET read_at = CURRENT_TIMESTAMP
            WHERE user_id = ? AND read_at IS NULL
            """,
            (user_id,),
        )
        connection.commit()


def create_stakeholder_feedback(user_id: int, rating: int, comment: str):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO stakeholder_feedback (user_id, rating, comment)
            VALUES (?, ?, ?)
            """,
            (user_id, rating, comment),
        )
        connection.commit()
        feedback_id = cursor.lastrowid
    feedback = get_stakeholder_feedback(feedback_id)
    if feedback is None:
        raise RuntimeError("New feedback could not be retrieved after saving.")
    return feedback


def get_stakeholder_feedback(feedback_id: int):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT f.id, f.user_id, u.full_name, u.email, u.role,
                   f.rating, f.comment, f.created_at
            FROM stakeholder_feedback f
            JOIN users u ON u.id = f.user_id
            WHERE f.id = ?
            """,
            (feedback_id,),
        ).fetchone()
    return dict(row) if row else None


def list_stakeholder_feedback(user_id: int | None = None):
    with database_connection() as connection:
        if user_id is None:
            rows = connection.execute(
                """
                SELECT f.id, f.user_id, u.full_name, u.email, u.role,
                       f.rating, f.comment, f.created_at
                FROM stakeholder_feedback f
                JOIN users u ON u.id = f.user_id
                ORDER BY f.id DESC
                """
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT f.id, f.user_id, u.full_name, u.email, u.role,
                       f.rating, f.comment, f.created_at
                FROM stakeholder_feedback f
                JOIN users u ON u.id = f.user_id
                WHERE f.user_id = ?
                ORDER BY f.id DESC
                """,
                (user_id,),
            ).fetchall()
    return [dict(row) for row in rows]


def create_quotation_feedback(
    quotation_id: int,
    user_id: int,
    rating: int,
    comment: str,
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO quotation_feedback (
                quotation_id, user_id, rating, comment
            )
            VALUES (?, ?, ?, ?)
            ON CONFLICT(quotation_id, user_id) DO NOTHING
            """,
            (quotation_id, user_id, rating, comment),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return None
    return get_quotation_feedback(quotation_id)


def get_quotation_feedback(quotation_id: int, user_id: int | None = None):
    query = """
        SELECT f.id, f.quotation_id, f.user_id, u.full_name,
               u.email, f.rating, f.comment, f.created_at
        FROM quotation_feedback f
        JOIN users u ON u.id = f.user_id
        WHERE f.quotation_id = ?
    """
    parameters = [quotation_id]
    if user_id is not None:
        query += " AND f.user_id = ?"
        parameters.append(user_id)
    query += " ORDER BY f.id DESC LIMIT 1"
    with database_connection() as connection:
        row = connection.execute(query, parameters).fetchone()
    return dict(row) if row else None



def get_current_user(request: Request):
    user_id = request.session.get("user_id")
    if not isinstance(user_id, int):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )

    with database_connection() as connection:
        user = connection.execute(
            """
            SELECT id, email, role, full_name, pronouns, organization, designation, phone,
                   country, state, address, pincode, is_active, deactivated_at,
                   deactivated_by
            FROM users WHERE id = ?
            """,
            (user_id,),
        ).fetchone()

    if user is None:
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    if not user["is_active"]:
        request.session.clear()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="This account has been deactivated.",
        )
    return {
        "id": user["id"],
        "email": user["email"],
        "role": user["role"],
        "full_name": user["full_name"],
        "pronouns": user["pronouns"],
        "organization": user["organization"],
        "designation": user["designation"],
        "phone": user["phone"],
        "country": user["country"],
        "state": user["state"],
        "address": user["address"],
        "pincode": user["pincode"],
        "is_active": bool(user["is_active"]),
        "deactivated_at": user["deactivated_at"],
        "deactivated_by": user["deactivated_by"],
    }


def get_current_admin(request: Request):
    user = get_current_user(request)
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return user
