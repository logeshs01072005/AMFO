import csv
from pathlib import Path

from app.auth import database_connection


CARGO_CATALOG_PATH = (
    Path(__file__).resolve().parent
    / "agents"
    / "data"
    / "restricted cargo.csv"
)
CARGO_CLASSIFICATION_STATUSES = {"ALLOWED", "PENDING", "RESTRICTED"}


class CargoVerificationConflict(Exception):
    pass


def _normalize_cargo_name(name: str) -> str:
    return " ".join(name.split()).casefold()


def get_cargo_catalog() -> list[dict]:
    with CARGO_CATALOG_PATH.open("r", encoding="utf-8-sig", newline="") as cargo_file:
        reader = csv.DictReader(cargo_file)
        expected_columns = {
            "cargo_name",
            "restriction_type",
            "status",
            "reason",
        }
        if not expected_columns.issubset(reader.fieldnames or []):
            raise RuntimeError(
                "The restricted cargo catalog must include cargo_name, "
                "restriction_type, status, and reason columns."
            )

        catalog = []
        seen_names = set()
        for line_number, row in enumerate(reader, start=2):
            cargo_name = (row["cargo_name"] or "").strip()
            restriction_type = (row["restriction_type"] or "").strip()
            status = (row["status"] or "").strip().upper()
            reason = (row["reason"] or "").strip()
            normalized_name = _normalize_cargo_name(cargo_name)
            if not cargo_name or not restriction_type or not reason:
                raise RuntimeError(
                    f"Cargo catalog row {line_number} has an empty required value."
                )
            if normalized_name in seen_names:
                raise RuntimeError(
                    f"Cargo catalog contains a duplicate cargo name on row {line_number}."
                )
            if status not in CARGO_CLASSIFICATION_STATUSES:
                raise RuntimeError(
                    f"Cargo catalog row {line_number} has an unsupported status."
                )
            seen_names.add(normalized_name)
            catalog.append({
                "cargo_name": cargo_name,
                "restriction_type": restriction_type,
                "status": status,
                "reason": reason,
            })
    return catalog


def classify_catalog_cargo(cargo_name: str) -> dict | None:
    normalized_name = _normalize_cargo_name(cargo_name)
    return next(
        (
            cargo
            for cargo in get_cargo_catalog()
            if _normalize_cargo_name(cargo["cargo_name"]) == normalized_name
        ),
        None,
    )


def initialize_manual_cargo_catalog():
    with database_connection() as connection:
        legacy_requests = connection.execute(
            """
            SELECT id, user_id, cargo_name, workflow_status,
                   classification_status, restriction_type, reason,
                   admin_comment, reviewed_at, reviewed_by
            FROM cargo_verification_requests
            WHERE manual_catalog_id IS NULL
            ORDER BY id
            """
        ).fetchall()
        for request in legacy_requests:
            normalized_name = _normalize_cargo_name(request["cargo_name"])
            catalog_entry = connection.execute(
                """
                SELECT id FROM manual_cargo_catalog
                WHERE normalized_name = ?
                """,
                (normalized_name,),
            ).fetchone()
            if catalog_entry is None:
                cursor = connection.execute(
                    """
                    INSERT INTO manual_cargo_catalog (
                        cargo_name, normalized_name, workflow_status,
                        classification_status, restriction_type, reason,
                        admin_comment, created_by, reviewed_at, reviewed_by
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        request["cargo_name"],
                        normalized_name,
                        request["workflow_status"],
                        request["classification_status"],
                        request["restriction_type"],
                        request["reason"],
                        request["admin_comment"],
                        request["user_id"],
                        request["reviewed_at"],
                        request["reviewed_by"],
                    ),
                )
                manual_catalog_id = cursor.lastrowid
            else:
                manual_catalog_id = catalog_entry["id"]
                connection.execute(
                    """
                    UPDATE manual_cargo_catalog
                    SET workflow_status = ?, classification_status = ?,
                        restriction_type = ?, reason = ?, admin_comment = ?,
                        reviewed_at = ?, reviewed_by = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (
                        request["workflow_status"],
                        request["classification_status"],
                        request["restriction_type"],
                        request["reason"],
                        request["admin_comment"],
                        request["reviewed_at"],
                        request["reviewed_by"],
                        manual_catalog_id,
                    ),
                )
            connection.execute(
                """
                UPDATE cargo_verification_requests
                SET manual_catalog_id = ?
                WHERE id = ?
                """,
                (manual_catalog_id, request["id"]),
            )
        connection.commit()


def get_manual_cargo_catalog() -> list[dict]:
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT m.*,
                   (
                       SELECT MIN(r.id)
                       FROM cargo_verification_requests r
                       WHERE r.manual_catalog_id = m.id
                   ) AS verification_id
            FROM manual_cargo_catalog m
            ORDER BY m.cargo_name COLLATE NOCASE
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_manual_cargo_entry(cargo_name: str) -> dict | None:
    normalized_name = _normalize_cargo_name(cargo_name)
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT m.*,
                   (
                       SELECT MIN(r.id)
                       FROM cargo_verification_requests r
                       WHERE r.manual_catalog_id = m.id
                   ) AS verification_id
            FROM manual_cargo_catalog m
            WHERE m.normalized_name = ?
            """,
            (normalized_name,),
        ).fetchone()
    return dict(row) if row else None


def _request_with_history(connection, row) -> dict:
    request = dict(row)
    request["history"] = [
        dict(history_row)
        for history_row in connection.execute(
            """
            SELECT id, actor_id, actor_role, action, cargo_name, details,
                   workflow_status, classification_status, restriction_type,
                   reason, comment, created_at
            FROM cargo_verification_history
            WHERE request_id = ?
            ORDER BY id
            """,
            (request["id"],),
        ).fetchall()
    ]
    return request


def _record_history(
    connection,
    *,
    request_id: int,
    actor_id: int | None,
    actor_role: str,
    action: str,
    cargo_name: str,
    details: str,
    workflow_status: str,
    classification_status: str,
    restriction_type: str | None,
    reason: str | None,
    comment: str = "",
):
    connection.execute(
        """
        INSERT INTO cargo_verification_history (
            request_id, actor_id, actor_role, action, cargo_name, details,
            workflow_status, classification_status, restriction_type, reason,
            comment
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            request_id,
            actor_id,
            actor_role,
            action,
            cargo_name,
            details,
            workflow_status,
            classification_status,
            restriction_type,
            reason,
            comment,
        ),
    )


def create_cargo_verification_request(
    *,
    user_id: int,
    submitted_by: int,
    cargo_name: str,
    details: str,
) -> dict:
    cargo_name = " ".join(cargo_name.split())
    details = details.strip()
    with database_connection() as connection:
        normalized_name = _normalize_cargo_name(cargo_name)
        existing_entry = connection.execute(
            """
            SELECT workflow_status FROM manual_cargo_catalog
            WHERE normalized_name = ?
            """,
            (normalized_name,),
        ).fetchone()
        if existing_entry is not None:
            raise CargoVerificationConflict(
                "This cargo already appears in the shared manual-cargo dropdown. "
                f"Current review status: {existing_entry['workflow_status']}."
            )

        catalog_cursor = connection.execute(
            """
            INSERT INTO manual_cargo_catalog (
                cargo_name, normalized_name, created_by
            )
            VALUES (?, ?, ?)
            """,
            (cargo_name, normalized_name, user_id),
        )
        manual_catalog_id = catalog_cursor.lastrowid
        cursor = connection.execute(
            """
            INSERT INTO cargo_verification_requests (
                user_id, submitted_by, manual_catalog_id, cargo_name, details
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            (user_id, submitted_by, manual_catalog_id, cargo_name, details),
        )
        request_id = cursor.lastrowid
        _record_history(
            connection,
            request_id=request_id,
            actor_id=submitted_by,
            actor_role="admin" if submitted_by != user_id else "user",
            action="SUBMITTED",
            cargo_name=cargo_name,
            details=details,
            workflow_status="AWAITING_ADMIN_REVIEW",
            classification_status="UNKNOWN",
            restriction_type=None,
            reason=None,
        )
        connection.commit()
        row = connection.execute(
            """
            SELECT r.*, u.email AS customer_email, u.full_name AS customer_name
            FROM cargo_verification_requests r
            JOIN users u ON u.id = r.user_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()
        return _request_with_history(connection, row)


def list_cargo_verification_requests(
    *,
    user_id: int | None = None,
) -> list[dict]:
    query = """
        SELECT r.*, u.email AS customer_email, u.full_name AS customer_name
        FROM cargo_verification_requests r
        JOIN users u ON u.id = r.user_id
    """
    parameters = ()
    if user_id is not None:
        query += " WHERE r.user_id = ?"
        parameters = (user_id,)
    query += " ORDER BY r.id DESC"

    with database_connection() as connection:
        return [
            _request_with_history(connection, row)
            for row in connection.execute(query, parameters).fetchall()
        ]


def get_cargo_verification_request(request_id: int) -> dict | None:
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT r.*, u.email AS customer_email, u.full_name AS customer_name
            FROM cargo_verification_requests r
            JOIN users u ON u.id = r.user_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()
        return _request_with_history(connection, row) if row else None


def get_approved_manual_cargo(
    *,
    request_id: int | None,
    cargo_name: str,
) -> dict | None:
    with database_connection() as connection:
        if request_id is None:
            row = connection.execute(
                """
                SELECT m.* FROM manual_cargo_catalog m
                WHERE m.normalized_name = ?
                  AND m.workflow_status = 'APPROVED'
                  AND m.classification_status = 'ALLOWED'
                """,
                (_normalize_cargo_name(cargo_name),),
            ).fetchone()
        else:
            row = connection.execute(
                """
                SELECT m.* FROM cargo_verification_requests r
                JOIN manual_cargo_catalog m ON m.id = r.manual_catalog_id
                WHERE r.id = ?
                  AND m.workflow_status = 'APPROVED'
                  AND m.classification_status = 'ALLOWED'
                """,
                (request_id,),
            ).fetchone()
    if row is None or _normalize_cargo_name(row["cargo_name"]) != _normalize_cargo_name(cargo_name):
        return None
    return dict(row)


def resubmit_cargo_verification_request(
    *,
    request_id: int,
    user_id: int,
    cargo_name: str,
    details: str,
) -> dict | None:
    cargo_name = " ".join(cargo_name.split())
    details = details.strip()
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM cargo_verification_requests
            WHERE id = ? AND user_id = ?
            """,
            (request_id, user_id),
        ).fetchone()
        if row is None or row["workflow_status"] != "MORE_INFORMATION_REQUIRED":
            return None
        existing_entry = connection.execute(
            """
            SELECT id, workflow_status
            FROM manual_cargo_catalog
            WHERE normalized_name = ? AND id != ?
            """,
            (_normalize_cargo_name(cargo_name), row["manual_catalog_id"]),
        ).fetchone()
        if existing_entry is not None:
            raise CargoVerificationConflict(
                "Another shared manual-cargo entry already uses this name."
            )

        connection.execute(
            """
            UPDATE manual_cargo_catalog
            SET cargo_name = ?, normalized_name = ?,
                workflow_status = 'AWAITING_ADMIN_REVIEW',
                classification_status = 'UNKNOWN', restriction_type = NULL,
                reason = NULL, admin_comment = NULL, reviewed_at = NULL,
                reviewed_by = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                cargo_name,
                _normalize_cargo_name(cargo_name),
                row["manual_catalog_id"],
            ),
        )
        connection.execute(
            """
            UPDATE cargo_verification_requests
            SET cargo_name = ?, details = ?, workflow_status = 'AWAITING_ADMIN_REVIEW',
                classification_status = 'UNKNOWN', restriction_type = NULL,
                reason = NULL, admin_comment = NULL, reviewed_at = NULL,
                reviewed_by = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (cargo_name, details, request_id),
        )
        _record_history(
            connection,
            request_id=request_id,
            actor_id=user_id,
            actor_role="user",
            action="RESUBMITTED",
            cargo_name=cargo_name,
            details=details,
            workflow_status="AWAITING_ADMIN_REVIEW",
            classification_status="UNKNOWN",
            restriction_type=None,
            reason=None,
        )
        connection.commit()
        updated = connection.execute(
            """
            SELECT r.*, u.email AS customer_email, u.full_name AS customer_name
            FROM cargo_verification_requests r
            JOIN users u ON u.id = r.user_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()
        return _request_with_history(connection, updated)


def review_cargo_verification_request(
    *,
    request_id: int,
    reviewer_id: int,
    action: str,
    classification_status: str | None,
    restriction_type: str | None,
    reason: str | None,
    comment: str,
) -> dict | None:
    if action == "APPROVE":
        if classification_status != "ALLOWED":
            raise ValueError("Approved cargo must be classified as ALLOWED.")
        if not restriction_type or not reason:
            raise ValueError(
                "Provide the restriction type and regulatory review reason before approval."
            )
        workflow_status = "APPROVED"
    elif action == "REQUEST_MORE_INFORMATION":
        if not comment:
            raise ValueError("Explain what additional information is required.")
        classification_status = "UNKNOWN"
        restriction_type = None
        reason = None
        workflow_status = "MORE_INFORMATION_REQUIRED"
    elif action == "REJECT":
        if not comment:
            raise ValueError("Provide a reason for rejecting the cargo request.")
        if classification_status not in {None, "RESTRICTED"}:
            raise ValueError("Rejected cargo may only be classified as RESTRICTED.")
        if classification_status == "RESTRICTED" and not (
            restriction_type and reason
        ):
            raise ValueError(
                "Provide the restriction type and regulatory reason for restricted cargo."
            )
        classification_status = classification_status or "UNKNOWN"
        workflow_status = "REJECTED"
    else:
        raise ValueError("Unsupported cargo verification action.")

    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT * FROM cargo_verification_requests
            WHERE id = ? AND workflow_status = 'AWAITING_ADMIN_REVIEW'
            """,
            (request_id,),
        ).fetchone()
        if row is None:
            return None

        catalog_update = connection.execute(
            """
            UPDATE manual_cargo_catalog
            SET workflow_status = ?, classification_status = ?,
                restriction_type = ?, reason = ?, admin_comment = ?,
                reviewed_at = CURRENT_TIMESTAMP, reviewed_by = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ? AND workflow_status = 'AWAITING_ADMIN_REVIEW'
            """,
            (
                workflow_status,
                classification_status,
                restriction_type,
                reason,
                comment.strip(),
                reviewer_id,
                row["manual_catalog_id"],
            ),
        )
        if catalog_update.rowcount != 1:
            return None

        connection.execute(
            """
            UPDATE cargo_verification_requests
            SET workflow_status = ?, classification_status = ?,
                restriction_type = ?, reason = ?, admin_comment = ?,
                reviewed_at = CURRENT_TIMESTAMP, reviewed_by = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (
                workflow_status,
                classification_status,
                restriction_type,
                reason,
                comment.strip(),
                reviewer_id,
                request_id,
            ),
        )
        _record_history(
            connection,
            request_id=request_id,
            actor_id=reviewer_id,
            actor_role="admin",
            action=action,
            cargo_name=row["cargo_name"],
            details=row["details"],
            workflow_status=workflow_status,
            classification_status=classification_status,
            restriction_type=restriction_type,
            reason=reason,
            comment=comment.strip(),
        )
        connection.commit()
        updated = connection.execute(
            """
            SELECT r.*, u.email AS customer_email, u.full_name AS customer_name
            FROM cargo_verification_requests r
            JOIN users u ON u.id = r.user_id
            WHERE r.id = ?
            """,
            (request_id,),
        ).fetchone()
        return _request_with_history(connection, updated)
