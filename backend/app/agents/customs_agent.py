from app.auth import database_connection


class CustomsAgent:
    REQUIRED_DOCUMENT_TYPES = ("Commercial Invoice", "Packing List")
    OPTIONAL_DOCUMENT_TYPES = (
        "Certificate of Origin",
        "Other Supporting Document",
    )

    def validate_customs(self, quotation_id: int) -> dict:
        with database_connection() as connection:
            quotation = connection.execute(
                """
                SELECT id, created_by, route_id, cargo_type, hs_code,
                       cargo_source, cargo_verification_id,
                       cargo_restriction_type, cargo_classification_status,
                       cargo_reason, customs_status, customs_status_comment,
                       customs_status_updated_at
                FROM quotations
                WHERE id = ?
                """,
                (quotation_id,),
            ).fetchone()
            if quotation is None:
                return {
                    "status": "not_found",
                    "message": f"No quotation found for ID {quotation_id}.",
                }

            rows = connection.execute(
                """
                SELECT document_type, original_filename, status, admin_comment
                FROM customs_documents
                WHERE quotation_id = ? AND user_id = ?
                ORDER BY id DESC
                """,
                (quotation_id, quotation["created_by"]),
            ).fetchall()

        latest_by_type = {}
        for row in rows:
            latest_by_type.setdefault(row["document_type"], dict(row))

        document_types = tuple(
            dict.fromkeys(
                (
                    *self.REQUIRED_DOCUMENT_TYPES,
                    *self.OPTIONAL_DOCUMENT_TYPES,
                    *latest_by_type.keys(),
                )
            )
        )
        documents = []
        missing_documents = []
        pending_documents = []
        rejected_documents = []
        for document_type in document_types:
            latest = latest_by_type.get(document_type)
            document_status = latest["status"] if latest else "NOT_UPLOADED"
            is_required = document_type in self.REQUIRED_DOCUMENT_TYPES
            documents.append(
                {
                    "document_type": document_type,
                    "required": is_required,
                    "status": document_status,
                    "original_filename": (
                        latest["original_filename"] if latest else None
                    ),
                    "admin_comment": latest["admin_comment"] if latest else None,
                }
            )
            if is_required and document_status != "APPROVED":
                missing_documents.append(document_type)
            if document_status == "PENDING":
                pending_documents.append(document_type)
            if document_status == "REJECTED":
                rejected_documents.append(document_type)

        stored_status = quotation["customs_status"] or "PENDING_VERIFICATION"
        if stored_status == "RESTRICTED":
            customs_status = "RESTRICTED"
        elif pending_documents:
            customs_status = "PENDING_VERIFICATION"
        elif missing_documents or rejected_documents:
            customs_status = "WARNING"
        else:
            customs_status = stored_status

        if pending_documents:
            recommendation = (
                "Wait for administrator review of: "
                f"{', '.join(pending_documents)}."
            )
        elif missing_documents:
            recommendation = (
                "Upload or replace the required documents: "
                f"{', '.join(missing_documents)}."
            )
        elif rejected_documents:
            recommendation = (
                "Replace rejected supporting documents: "
                f"{', '.join(rejected_documents)}."
            )
        elif customs_status == "RESTRICTED":
            recommendation = (
                "Administrator marked this quotation Restricted; "
                "additional compliance review is required."
            )
        elif customs_status == "VALID":
            recommendation = "Required documents are approved."
        else:
            recommendation = (
                "Required documents are approved; administrator review "
                "is still required."
            )

        return {
            "status": "success",
            "quotation_id": quotation["id"],
            "route_id": quotation["route_id"],
            "cargo_type": quotation["cargo_type"],
            "cargo_source": quotation["cargo_source"],
            "cargo_verification_id": quotation["cargo_verification_id"],
            "cargo_restriction_type": quotation["cargo_restriction_type"],
            "cargo_classification_status": quotation[
                "cargo_classification_status"
            ],
            "cargo_reason": quotation["cargo_reason"],
            "hs_code": quotation["hs_code"],
            "admin_customs_status": stored_status,
            "customs_status_comment": quotation["customs_status_comment"],
            "customs_status_updated_at": quotation[
                "customs_status_updated_at"
            ],
            "hs_code_required": None,
            "hs_code_provided": bool(quotation["hs_code"]),
            "restriction_rules_configured": False,
            "customs_status": customs_status,
            "documents": documents,
            "missing_documents": missing_documents,
            "pending_documents": pending_documents,
            "rejected_documents": rejected_documents,
            "recommendation": recommendation,
        }
