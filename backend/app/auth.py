import hashlib
import hmac
import logging
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException, Request, status


logger = logging.getLogger(__name__)
PBKDF2_ITERATIONS = 600_000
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS quotations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_by INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                customer_name TEXT NOT NULL,
                route_id TEXT NOT NULL,
                cargo_type TEXT NOT NULL,
                containers INTEGER NOT NULL CHECK (containers > 0),
                status TEXT NOT NULL DEFAULT 'Pending',
                shipment_status TEXT NOT NULL DEFAULT 'Not booked',
                shipment_status_updated_at TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS password_reset_tokens (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                token_hash TEXT NOT NULL UNIQUE,
                expires_at TEXT NOT NULL,
                used_at TEXT
            )
            """
        )
        reset_columns = {
            row["name"]
            for row in connection.execute(
                "PRAGMA table_info(password_reset_tokens)"
            ).fetchall()
        }
        if "otp_hash" not in reset_columns:
            connection.execute(
                "ALTER TABLE password_reset_tokens ADD COLUMN otp_hash TEXT"
            )
        if "otp_attempts" not in reset_columns:
            connection.execute(
                "ALTER TABLE password_reset_tokens "
                "ADD COLUMN otp_attempts INTEGER NOT NULL DEFAULT 0"
            )
        if "otp_expires_at" not in reset_columns:
            connection.execute(
                "ALTER TABLE password_reset_tokens ADD COLUMN otp_expires_at TEXT"
            )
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
                   designation, phone, country, state, address, pincode
            FROM users WHERE email = ?
            """,
            (_normalize_email(email),),
        ).fetchone()

    stored_hash = user["password_hash"] if user is not None else _DUMMY_PASSWORD_HASH
    password_matches = verify_password(password, stored_hash)
    if user is None or not password_matches:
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
    }


def get_user_by_email(email: str):
    with database_connection() as connection:
        user = connection.execute(
            """
            SELECT id, email, role, full_name, pronouns, organization, designation, phone,
                   country, state, address, pincode
            FROM users WHERE email = ?
            """,
            (_normalize_email(email),),
        ).fetchone()
    return dict(user) if user is not None else None


def change_password_by_email(email: str, new_password: str):
    with database_connection() as connection:
        user = connection.execute(
            "SELECT id FROM users WHERE email = ?",
            (_normalize_email(email),),
        ).fetchone()
        if user is None:
            return False
        connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (hash_password(new_password), user["id"]),
        )
        connection.commit()
    return True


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


def create_password_reset_token(email: str):
    with database_connection() as connection:
        user = connection.execute(
            "SELECT id, email FROM users WHERE email = ?",
            (_normalize_email(email),),
        ).fetchone()
        if user is None:
            return None

        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        otp = f"{secrets.randbelow(1_000_000):06d}"
        otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
        now = datetime.now(timezone.utc)
        expires_at = (now + timedelta(hours=1)).isoformat(timespec="seconds")
        otp_expires_at = (now + timedelta(minutes=10)).isoformat(timespec="seconds")
        connection.execute(
            "DELETE FROM password_reset_tokens WHERE user_id = ?",
            (user["id"],),
        )
        connection.execute(
            """
            INSERT INTO password_reset_tokens (
                user_id, token_hash, expires_at, otp_hash, otp_attempts, otp_expires_at
            )
            VALUES (?, ?, ?, ?, 0, ?)
            """,
            (user["id"], token_hash, expires_at, otp_hash, otp_expires_at),
        )
        connection.commit()

    return {"email": user["email"], "token": token, "otp": otp}


def verify_password_reset_otp(email: str, otp: str):
    otp_hash = hashlib.sha256(otp.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with database_connection() as connection:
        reset_token = connection.execute(
            """
            SELECT r.token_hash, r.otp_hash, r.otp_attempts
            FROM password_reset_tokens r
            JOIN users u ON u.id = r.user_id
            WHERE u.email = ? AND r.used_at IS NULL
              AND r.expires_at > ? AND r.otp_expires_at > ?
            """,
            (_normalize_email(email), now, now),
        ).fetchone()
        if reset_token is None:
            return None

        if reset_token["otp_attempts"] >= 5:
            return None

        if not hmac.compare_digest(reset_token["otp_hash"] or "", otp_hash):
            connection.execute(
                """
                UPDATE password_reset_tokens SET otp_attempts = otp_attempts + 1
                WHERE token_hash = ?
                """,
                (reset_token["token_hash"],),
            )
            connection.commit()
            return None

        verification_token = secrets.token_urlsafe(32)
        verification_token_hash = hashlib.sha256(
            verification_token.encode("utf-8")
        ).hexdigest()
        connection.execute(
            """
            UPDATE password_reset_tokens
            SET token_hash = ?, otp_attempts = 0, otp_hash = NULL
            WHERE token_hash = ?
            """,
            (verification_token_hash, reset_token["token_hash"]),
        )
        connection.commit()
    return verification_token


def reset_user_password(token: str, password: str):
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")

    with database_connection() as connection:
        reset_token = connection.execute(
            """
            SELECT user_id FROM password_reset_tokens
            WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?
            """,
            (token_hash, now),
        ).fetchone()
        if reset_token is None:
            return False

        password_hash = hash_password(password)
        updated = connection.execute(
            """
            UPDATE password_reset_tokens SET used_at = ?
            WHERE token_hash = ? AND used_at IS NULL AND expires_at > ?
            """,
            (now, token_hash, now),
        )
        if updated.rowcount != 1:
            return False

        connection.execute(
            "UPDATE users SET password_hash = ? WHERE id = ?",
            (password_hash, reset_token["user_id"]),
        )
        connection.execute(
            """
            UPDATE password_reset_tokens SET used_at = ?
            WHERE user_id = ? AND used_at IS NULL
            """,
            (now, reset_token["user_id"]),
        )
        connection.commit()
    return True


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
                   country, state, address, pincode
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
):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            INSERT INTO quotations (
                created_by, customer_name, route_id, cargo_type, containers
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, customer_name, route_id, cargo_type.strip(), containers),
        )
        connection.commit()
        return cursor.lastrowid


def update_quotation_status(quotation_id: int, status: str):
    with database_connection() as connection:
        cursor = connection.execute(
            "UPDATE quotations SET status = ? WHERE id = ?",
            (status, quotation_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def update_shipment_status(quotation_id: int, status: str):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE quotations
            SET shipment_status = ?, shipment_status_updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (status, quotation_id),
        )
        connection.commit()
        return cursor.rowcount > 0


def list_quotations(user_id: int | None = None):
    query = """
        SELECT q.id, q.created_by, q.customer_name, q.route_id, q.cargo_type,
               q.containers, q.status, q.shipment_status,
               q.shipment_status_updated_at, q.created_at,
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
    return [dict(row) for row in rows]


def list_users():
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT u.id, u.email, u.full_name, u.pronouns, u.organization, u.designation,
                   u.phone, u.country, u.state, u.address, u.pincode,
                   u.role, u.created_at,
                   COUNT(q.id) AS total_quotes
            FROM users u
            LEFT JOIN quotations q ON q.created_by = u.id
            GROUP BY u.id
            ORDER BY u.id DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def delete_user(user_id: int):
    with database_connection() as connection:
        cursor = connection.execute(
            "DELETE FROM users WHERE id = ?",
            (user_id,),
        )
        connection.commit()
        return cursor.rowcount > 0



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
                   country, state, address, pincode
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
    }


def get_current_admin(request: Request):
    user = get_current_user(request)
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator access required.",
        )
    return user
