from app.auth import database_connection


def create_customs_document(
    quotation_id,
    user_id,
    document_type,
    original_filename,
    storage_key,
    content_type,
    file_size,
):
    with database_connection() as connection:
        existing = connection.execute(
            """
            SELECT status
            FROM customs_documents
            WHERE quotation_id = ? AND document_type = ?
            ORDER BY id DESC LIMIT 1
            """,
            (quotation_id, document_type),
        ).fetchone()
        if existing and existing["status"] in {"PENDING", "APPROVED"}:
            return None

        cursor = connection.execute(
            """
            INSERT INTO customs_documents (
                quotation_id, user_id, document_type, original_filename,
                storage_key, content_type, file_size
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                quotation_id,
                user_id,
                document_type,
                original_filename,
                storage_key,
                content_type,
                file_size,
            ),
        )
        connection.execute(
            """
            UPDATE quotations
            SET customs_status = 'PENDING_VERIFICATION',
                customs_status_comment = NULL,
                customs_status_updated_at = NULL,
                customs_status_updated_by = NULL
            WHERE id = ?
            """,
            (quotation_id,),
        )
        connection.commit()
        return cursor.lastrowid


def list_customs_documents(quotation_id=None, user_id=None):
    query = """
        SELECT d.id, d.quotation_id, d.user_id, d.document_type,
               d.original_filename, d.content_type, d.file_size, d.status,
               d.admin_comment, d.uploaded_at, d.reviewed_at, d.reviewed_by,
               q.route_id, q.customer_name, u.email AS customer_email
        FROM customs_documents d
        JOIN quotations q ON q.id = d.quotation_id
        JOIN users u ON u.id = d.user_id
    """
    conditions = []
    parameters = []
    if quotation_id is not None:
        conditions.append("d.quotation_id = ?")
        parameters.append(quotation_id)
    if user_id is not None:
        conditions.append("d.user_id = ?")
        parameters.append(user_id)
    if conditions:
        query += " WHERE " + " AND ".join(conditions)
    query += " ORDER BY d.id DESC"

    with database_connection() as connection:
        rows = connection.execute(query, parameters).fetchall()
    return [dict(row) for row in rows]


def get_customs_document(document_id):
    with database_connection() as connection:
        row = connection.execute(
            """
            SELECT id, quotation_id, user_id, document_type,
                   original_filename, storage_key, content_type, file_size,
                   status, admin_comment, uploaded_at, reviewed_at, reviewed_by
            FROM customs_documents WHERE id = ?
            """,
            (document_id,),
        ).fetchone()
    return dict(row) if row else None


def list_customs_document_storage_keys(user_id):
    with database_connection() as connection:
        rows = connection.execute(
            "SELECT storage_key FROM customs_documents WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return [row["storage_key"] for row in rows]


def review_customs_document(document_id, reviewer_id, status, comment):
    with database_connection() as connection:
        cursor = connection.execute(
            """
            UPDATE customs_documents
            SET status = ?, admin_comment = ?, reviewed_at = CURRENT_TIMESTAMP,
                reviewed_by = ?
            WHERE id = ? AND status = 'PENDING'
            """,
            (status, comment, reviewer_id, document_id),
        )
        if cursor.rowcount != 1:
            return False
        connection.execute(
            """
            INSERT INTO customs_document_reviews (
                document_id, reviewer_id, status, comment
            )
            VALUES (?, ?, ?, ?)
            """,
            (document_id, reviewer_id, status, comment),
        )
        connection.commit()
        return True


def list_customs_document_reviews(document_id):
    with database_connection() as connection:
        rows = connection.execute(
            """
            SELECT id, reviewer_id, status, comment, reviewed_at
            FROM customs_document_reviews
            WHERE document_id = ?
            ORDER BY id
            """,
            (document_id,),
        ).fetchall()
    return [dict(row) for row in rows]
