import logging
import os
import smtplib
import ssl
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

load_dotenv(Path(__file__).resolve().parent / ".env")

from app.agents.pricing_agent import PricingAgent
from app.agents.route_agents import RouteAgent
from app.agents.weather_agent import WeatherAgent
from app.agents.customs_agent import CustomsAgent
from app.customs_documents import (
    create_customs_document,
    get_customs_document,
    list_customs_document_reviews,
    list_customs_documents,
    list_customs_document_storage_keys,
    review_customs_document,
)
from app.cargo_verification import (
    CargoVerificationConflict,
    classify_catalog_cargo,
    create_cargo_verification_request,
    get_approved_manual_cargo,
    get_cargo_catalog,
    get_manual_cargo_catalog,
    get_manual_cargo_entry,
    initialize_manual_cargo_catalog,
    get_cargo_verification_request,
    list_cargo_verification_requests,
    resubmit_cargo_verification_request,
    review_cargo_verification_request,
)
from app.services.quotation_services import QuotationService
from app.auth import (
    SESSION_SECRET,
    authenticate_user,
    create_captcha_challenge,
    create_notifications,
    create_stakeholder_feedback,
    create_quotation_feedback,
    create_password_reset_otp,
    create_quotation,
    create_user,
    consume_password_reset_otp,
    get_current_admin,
    get_current_user,
    get_quotation_feedback,
    get_user_by_email,
    initialize_auth_database,
    deactivate_customer,
    list_quotations,
    list_notifications,
    list_stakeholder_feedback,
    list_users,
    hash_password_bcrypt,
    invalidate_password_reset_otp,
    mark_all_notifications_read,
    mark_notification_read,
    reactivate_customer,
    update_user_profile,
    update_user_password,
    update_quotation_status,
    update_quotation_customs_status,
    mark_quotation_resubmitted,
    request_quotation_revision,
    respond_to_quotation_revision,
    update_shipment_status,
    delete_user,
    verify_captcha,
    verify_password_reset_otp,
)
from app import supabase_auth
from app.models import (
    AccountRequest,
    CargoVerificationCreateRequest,
    CargoVerificationResubmissionRequest,
    CargoVerificationReviewRequest,
    CreateRouteRequest,
    CreatePricingRequest,
    CreateWeatherRequest,
    CustomsDocumentReviewRequest,
    CustomsStatusUpdateRequest,
    LoginRequest,
    PasswordResetOtpRequest,
    PasswordResetRequest,
    PasswordResetOtpVerificationRequest,
    ProfileUpdateRequest,
    StakeholderFeedbackRequest,
    QuotationFeedbackRequest,
    PricingInput,
    QuotationRequest,
    QuoteRequest,
    RouteRequest,
    RouteInput,
    RequestRevisionRequest,
    QuotationResponseRequest,
    UpdateQuoteStatusRequest,
    UpdateShipmentStatusRequest,
    WeatherInput,
)


logger = logging.getLogger(__name__)

PASSWORD_RESET_MESSAGE = (
    "If an account exists for that email, a password reset code has been sent."
)


class PasswordResetEmailConfigurationError(RuntimeError):
    pass


def _is_prebooking_quote(quote: dict) -> bool:
    return str(quote.get("shipment_status") or "Not booked").casefold() == "not booked"


def _revise_quote_for_live_change(
    quote: dict,
    current_pricing: dict,
    current_weather: dict,
    *,
    notify_customer: bool = True,
):
    previous_pricing = quote.get("pricing_snapshot")
    price_changed = (
        previous_pricing is None
        or previous_pricing.get("pricing") != current_pricing.get("pricing")
        or previous_pricing.get("quotation") != current_pricing.get("quotation")
    )
    margin_changed = (
        previous_pricing is None
        or previous_pricing.get("margin") != current_pricing.get("margin")
    )
    weather_changed = quote.get("weather_snapshot") != current_weather
    changes = {
        "price_changed": price_changed,
        "margin_changed": margin_changed,
        "weather_changed": weather_changed,
    }
    if not any(changes.values()):
        return changes

    original_data = {
        "route_id": quote["route_id"],
        "cargo_type": quote["cargo_type"],
        "cargo_source": quote.get("cargo_source", "catalog"),
        "cargo_verification_id": quote.get("cargo_verification_id"),
        "cargo_restriction_type": quote.get("cargo_restriction_type"),
        "cargo_classification_status": quote.get(
            "cargo_classification_status", "UNKNOWN"
        ),
        "cargo_reason": quote.get("cargo_reason"),
        "containers": quote["containers"],
        "pricing": previous_pricing,
        "weather": quote.get("weather_snapshot"),
    }
    updated_data = {
        **original_data,
        "pricing": current_pricing,
        "weather": current_weather,
    }
    change_reason = (
        "OTHER"
        if weather_changed and (price_changed or margin_changed)
        else "WEATHER_ALERT"
        if weather_changed
        else "PRICE_UPDATE"
    )
    admin_note = (
        "Current pricing or weather conditions changed. Review and resubmit "
        "the updated quotation before booking."
    )
    success = request_quotation_revision(
        quotation_id=quote["id"],
        original_data=original_data,
        updated_data=updated_data,
        change_reason=change_reason,
        admin_note=admin_note,
        alternative_options=[],
        expires_at=(
            datetime.now(timezone.utc) + timedelta(hours=24)
        ).isoformat(),
        admin_user_id=None,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This quotation is already booked and cannot be repriced.",
        )
    if notify_customer:
        _notify_users(
            [quote["created_by"]],
            "quotation_revision",
            f"Quotation update required · Q-{quote['id']:04d}",
            admin_note,
        )
    return changes


@asynccontextmanager
async def lifespan(_app: FastAPI):
    initialize_auth_database()
    initialize_manual_cargo_catalog()
    yield


app = FastAPI(
    title="Agentic Maritime Brokerage Platform",
    description="AI-powered maritime freight quotation platform",
    version="1.0.0",
    lifespan=lifespan,
)

session_secure = os.environ.get("COOKIE_SECURE", "false").strip().lower() in {
    "1",
    "true",
    "yes",
}
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    session_cookie="amfo_session",
    max_age=12 * 60 * 60,
    same_site="lax",
    https_only=session_secure,
)

allowed_origins = [
    origin.strip()
    for origin in os.environ.get(
        "CORS_ORIGINS",
        "http://localhost:5173,http://localhost:3000,http://127.0.0.1:5173",
    ).split(",")
    if origin.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

route_agent = RouteAgent()
pricing_agent = PricingAgent()
weather_agent = WeatherAgent()
customs_agent = CustomsAgent()
quotation_service = QuotationService(route_agent, pricing_agent)
CUSTOMS_DOCUMENT_STORAGE = Path(__file__).resolve().parent / "app" / "data" / "customs_uploads"
CUSTOMS_DOCUMENT_MAX_BYTES = 10 * 1024 * 1024
CUSTOMS_DOCUMENT_TYPES = {
    "Commercial Invoice",
    "Packing List",
    "Certificate of Origin",
    "Other Supporting Document",
}
CUSTOMS_DOCUMENT_FORMATS = {
    ".pdf": ("application/pdf", lambda data: data.startswith(b"%PDF-")),
    ".png": ("image/png", lambda data: data.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda data: data.startswith(b"\xff\xd8\xff")),
}


def _start_session(request: Request, user: dict):
    request.session.clear()
    request.session.update(
        {"user_id": user["id"], "email": user["email"], "role": user["role"]}
    )


def _validate_captcha(challenge_id: str, answer: str):
    if not verify_captcha(challenge_id, answer):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="CAPTCHA answer is incorrect or expired. Try a new challenge.",
        )


def _validate_supabase_password(password: str):
    if len(password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Passwords must be no longer than 72 bytes when using Supabase.",
        )


def _send_password_reset_email(email: str, otp: str, full_name: str | None):
    gmail_user = os.environ.get("GMAIL_USER", "").strip()
    gmail_app_password = "".join(
        os.environ.get("GMAIL_APP_PASSWORD", "").split()
    )
    if not gmail_user or not gmail_app_password:
        raise PasswordResetEmailConfigurationError(
            "Set GMAIL_USER and GMAIL_APP_PASSWORD in backend/.env."
        )

    greeting_name = " ".join((full_name or "").split()) or "there"
    message = EmailMessage()
    message["Subject"] = "AMFO password reset code"
    message["From"] = gmail_user
    message["To"] = email
    message.set_content(
        f"Hello {greeting_name},\n\n"
        "We received a request to reset the password for your AMFO account.\n\n"
        "Your six-digit password reset code is:\n"
        f"{otp}\n\n"
        "Enter this code on the password reset page within five minutes. For "
        "your security, do not share it with anyone.\n\n"
        "If you did not request this change, you can ignore this email. "
        "Your password will remain unchanged.\n\n"
        "AMFO Support"
    )
    with smtplib.SMTP_SSL(
        "smtp.gmail.com",
        465,
        context=ssl.create_default_context(),
        timeout=15,
    ) as server:
        server.login(gmail_user, gmail_app_password)
        server.send_message(message)


def _supabase_http_error(error: Exception):
    if isinstance(error, supabase_auth.SupabaseAuthError):
        if error.status_code == 429:
            return HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many requests. Please wait a minute before trying again.",
            )
        if error.status_code in {400, 401, 403, 404, 422}:
            return HTTPException(
                status_code=error.status_code,
                detail="Supabase authentication request failed.",
            )
    return HTTPException(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        detail="Authentication service is unavailable. Try again later.",
    )


def _create_supabase_user_with_profile(
    email: str,
    password: str,
    full_name: str,
    profile: dict | None = None,
):
    supabase_user = supabase_auth.create_user(email, password, full_name)
    try:
        user = create_user(email, password, full_name, profile)
    except Exception:
        try:
            supabase_auth.delete_user(supabase_user["id"])
        except (supabase_auth.SupabaseAuthError, supabase_auth.SupabaseUnavailableError):
            logger.exception("Could not roll back Supabase user after profile creation failed.")
        raise
    return user


def _quote_response(
    quote: dict,
    pricing_result: dict | None = None,
    include_pricing_details: bool = False,
):
    route = route_agent.get_route(quote["route_id"])
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Route {quote['route_id']} is no longer available.",
        )

    if pricing_result is None:
        pricing_result = quotation_service.price_route(
            route_id=route["route_id"],
            base_freight=route["base_freight_usd"],
            containers=quote["containers"],
        )

    snapshot = quote.get("pricing_snapshot")
    weather_snapshot = quote.get("weather_snapshot")
    selected_pricing = snapshot if snapshot is not None else pricing_result
    live_weather = weather_agent.assess_weather(route["route_id"])
    selected_weather = (
        weather_snapshot if weather_snapshot is not None else live_weather
    )
    saved_base_freight = (
        selected_pricing.get("pricing", {}).get("base_freight_usd")
        if selected_pricing.get("status") == "success"
        else None
    )
    base_freight = (
        saved_base_freight
        if saved_base_freight is not None
        else route["base_freight_usd"]
    )
    status_aliases = {
        "PENDING_APPROVAL": "Pending",
        "DRAFT": "Draft",
        "SUBMITTED": "Submitted",
        "UNDER_REVIEW": "Under Review",
        "CHANGES_REQUESTED": "Changes Requested",
        "REVISION_REQUIRED": "In Review",
        "RESUBMITTED": "Resubmitted",
        "APPROVED": "Approved",
        "CANCELLED": "Rejected",
        "REJECTED": "Rejected",
    }
    canonical_status = quote["status"].upper() if quote["status"] else "PENDING_APPROVAL"
    canonical_status = {
        "PENDING": "PENDING_APPROVAL",
        "IN REVIEW": "REVISION_REQUIRED",
        "DRAFT": "DRAFT",
        "SUBMITTED": "SUBMITTED",
        "UNDER REVIEW": "UNDER_REVIEW",
        "CHANGES REQUESTED": "CHANGES_REQUESTED",
        "VERIFIED": "RESUBMITTED",
        "REJECTED": "CANCELLED",
    }.get(canonical_status, canonical_status)
    response = {
        "id": quote["id"],
        "quote_number": f"Q-{quote['id']:04d}",
        "customer_name": quote["customer_name"],
        "customer_email": quote["customer_email"],
        "route_id": route["route_id"],
        "origin": route["origin"],
        "destination": route["destination"],
        "origin_port": route["origin_port"],
        "destination_port": route["destination_port"],
        "cargo_type": quote["cargo_type"],
        "cargo_source": quote.get("cargo_source", "catalog"),
        "cargo_verification_id": quote.get("cargo_verification_id"),
        "cargo_restriction_type": quote.get("cargo_restriction_type"),
        "cargo_classification_status": quote.get(
            "cargo_classification_status", "UNKNOWN"
        ),
        "cargo_reason": quote.get("cargo_reason"),
        "hs_code": quote.get("hs_code"),
        "customs_status": quote.get("customs_status") or "PENDING_VERIFICATION",
        "customs_status_comment": quote.get("customs_status_comment"),
        "customs_status_updated_at": quote.get("customs_status_updated_at"),
        "containers": quote["containers"],
        "status": status_aliases.get(canonical_status, canonical_status),
        "status_label": status_aliases.get(canonical_status, canonical_status),
        "canonical_status": canonical_status,
        "version": quote.get("version", 1),
        "change_reason": quote.get("change_reason"),
        "alternative_options": quote.get("alternative_options") or [],
        "expires_at": quote.get("expires_at"),
        "review_url": f"/quotations/{quote['id']}/review",
        "shipment_status": quote["shipment_status"],
        "shipment_status_updated_at": quote["shipment_status_updated_at"],
        "pricing_checked_at": quote.get("pricing_checked_at"),
        "admin_comment": quote.get("admin_comment"),
        "created_at": quote["created_at"],
        "approved_at": quote.get("approved_at"),
        "base_freight_usd_per_container": base_freight,
        "estimated_total_freight_usd": round(
            base_freight * quote["containers"], 2
        ),
        "transit_days": route["transit_days"],
        "distance_nm": route["distance_nm"],
        "carrier": route["carrier"],
        "transshipments": route["transshipments"],
        "via_ports": route["via_ports"],
        "service_frequency": route["service_frequency"],
        "schedule_reliability_pct": route["schedule_reliability_pct"],
        "estimated_co2_kg_per_container": route["estimated_co2_kg_per_container"],
        "price_basis": route["price_basis"],
        "data_status": route["data_status"],
    }
    response["original_data"] = quote.get("original_data")
    response["updated_data"] = quote.get("updated_data")
    response["weather"] = selected_weather
    is_prebooking = _is_prebooking_quote(quote)
    response["weather_changed"] = (
        is_prebooking and weather_snapshot != live_weather
    )
    response["price_changed"] = (
        is_prebooking
        and snapshot is not None
        and snapshot.get("pricing") != pricing_result.get("pricing")
    )
    response["margin_changed"] = (
        is_prebooking
        and snapshot is not None
        and snapshot.get("margin") != pricing_result.get("margin")
    )
    response["pricing_status"] = selected_pricing["status"]
    if selected_pricing["status"] != "success":
        response["pricing_error"] = (
            selected_pricing.get(
                "message",
                "Pricing is unavailable for this route.",
            )
            if include_pricing_details
            else "A final price is not available for this route."
        )
        return response

    pricing = dict(selected_pricing["pricing"])
    if "additional_charges_usd" not in pricing:
        pricing["additional_charges_usd"] = (
            pricing_agent.sum_additional_charges(pricing)
        )

    response.update(
        {
            "pricing": pricing,
            "margin": dict(selected_pricing["margin"]),
            "total_cost_usd": selected_pricing["quotation"]["total_cost_usd"],
            "total_additional_charges_usd": selected_pricing["quotation"].get(
                "total_additional_charges_usd",
                round(
                    (
                        pricing["demand_adjusted_cost_usd"]
                        - pricing["base_freight_usd"]
                    )
                    * quote["containers"],
                    2,
                ),
            ),
            "selling_price_per_container_usd": (
                selected_pricing["margin"]["selling_price_per_container_usd"]
            ),
            "total_quotation_usd": (
                selected_pricing["quotation"]["total_quotation_usd"]
            ),
        }
    )
    response["margin"].pop("profit_per_container_usd", None)
    if include_pricing_details:
        response["total_profit_usd"] = (
            selected_pricing["quotation"]["total_profit_usd"]
        )
        response["original_pricing"] = snapshot
        response["live_pricing"] = pricing_result
    return response


def _customer_pricing_summary(pricing_result):
    if pricing_result is None:
        return None
    return {
        "base_freight_usd": pricing_result["pricing"]["base_freight_usd"],
        "fuel_surcharge_usd": pricing_result["pricing"]["fuel_surcharge_usd"],
        "port_charge_usd": pricing_result["pricing"]["port_charge_usd"],
        "risk_surcharge_usd": pricing_result["pricing"]["risk_surcharge_usd"],
        "demand_adjusted_cost_usd": (
            pricing_result["pricing"]["demand_adjusted_cost_usd"]
        ),
        "target_margin_percent": (
            pricing_result["margin"]["target_margin_percent"]
        ),
        "selling_price_per_container_usd": (
            pricing_result["margin"]["selling_price_per_container_usd"]
        ),
        "total_quotation_usd": (
            pricing_result["quotation"]["total_quotation_usd"]
        ),
    }


def _notify_users(user_ids: list[int], kind: str, title: str, message: str):
    create_notifications(user_ids, kind, title, message)


def _notify_admins(kind: str, title: str, message: str):
    admin_ids = [
        account["id"] for account in list_users()
        if account["role"] == "admin" and account["is_active"]
    ]
    _notify_users(admin_ids, kind, title, message)


def _notify_customers(kind: str, title: str, message: str):
    customer_ids = [
        account["id"] for account in list_users()
        if account["role"] == "user" and account["is_active"]
    ]
    _notify_users(customer_ids, kind, title, message)


def _notify_route_pricing_change(route_id: str, change: str):
    route = route_agent.get_route(route_id)
    if route is None:
        route_label = route_id
    else:
        route_label = f"{route['origin']} → {route['destination']}"

    details = change
    pricing_result = None
    if route is not None:
        pricing_result = quotation_service.price_route(
            route_id=route_id,
            base_freight=route["base_freight_usd"],
            containers=1,
        )
    if pricing_result and pricing_result["status"] == "success":
        pricing = pricing_result["pricing"]
        margin = pricing_result["margin"]
        details += (
            f" · Estimate ${margin['selling_price_per_container_usd']:,.2f}/container"
            f" · margin {margin['target_margin_percent']:g}%"
            f" · base ${pricing['base_freight_usd']:,.2f}"
            f" · fuel ${pricing['fuel_surcharge_usd']:,.2f}"
            f" · port ${pricing['port_charge_usd']:,.2f}"
            f" · risk ${pricing['risk_surcharge_usd']:,.2f}"
            f" · demand ×{pricing['demand_factor']:g}."
        )
    elif route is not None and pricing_result and "unavailable" not in change.lower():
        details += " · Price unavailable."

    _notify_customers(
        "pricing",
        f"Price updated · {route_label}",
        details,
    )


@app.get("/")
def home():
    return {
        "message": "Agentic Maritime Brokerage API is running",
        "project": "Maritime Freight Quotation Platform",
        "milestone": "Milestone 1 - Route Intelligence",
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest, request: Request):
    _validate_captcha(payload.captcha_challenge_id, payload.captcha_answer)
    if supabase_auth.is_configured():
        try:
            supabase_auth.sign_in(str(payload.email), payload.password)
            user = get_user_by_email(str(payload.email))
        except supabase_auth.SupabaseAuthError as error:
            if error.status_code not in {400, 401}:
                raise _supabase_http_error(error) from error
            user = authenticate_user(str(payload.email), payload.password)
            if user is not None:
                _validate_supabase_password(payload.password)
                try:
                    supabase_user, created = supabase_auth.ensure_user(
                        str(payload.email),
                        password=payload.password,
                        full_name=user["full_name"],
                    )
                    if not created:
                        supabase_auth.set_user_password(
                            supabase_user["id"],
                            payload.password,
                        )
                    supabase_auth.sign_in(str(payload.email), payload.password)
                except (supabase_auth.SupabaseAuthError, supabase_auth.SupabaseUnavailableError) as migration_error:
                    raise _supabase_http_error(migration_error) from migration_error
        except supabase_auth.SupabaseUnavailableError as error:
            raise _supabase_http_error(error) from error
    else:
        user = authenticate_user(str(payload.email), payload.password)

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    if not user.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated.",
        )

    _start_session(request, user)
    return {"user": user}


@app.get("/api/auth/captcha")
def issue_captcha():
    return create_captcha_challenge()


@app.post("/api/auth/forgot-password")
def request_password_reset(payload: PasswordResetRequest):
    gmail_user = os.environ.get("GMAIL_USER", "").strip()
    gmail_app_password = "".join(
        os.environ.get("GMAIL_APP_PASSWORD", "").split()
    )
    if not (
        gmail_user
        and gmail_app_password
    ):
        logger.error("Gmail SMTP credentials are not configured for password recovery.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Password recovery email is not configured. Set GMAIL_USER and GMAIL_APP_PASSWORD in backend/.env.",
        )

    result, challenge = create_password_reset_otp(str(payload.email))
    if result == "rate_limited":
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Please wait 60 seconds before requesting another code.",
        )
    if result == "not_found":
        return {"message": PASSWORD_RESET_MESSAGE}
    if challenge is None:
        raise RuntimeError("Password reset challenge creation returned no challenge.")

    try:
        _send_password_reset_email(
            challenge.email,
            challenge.code,
            challenge.full_name,
        )
    except (PasswordResetEmailConfigurationError, smtplib.SMTPException, OSError) as error:
        invalidate_password_reset_otp(challenge.email, challenge.code)
        logger.exception("Could not send a password reset email.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Could not send the password reset email. Check Gmail settings and try again later.",
        ) from error
    return {"message": PASSWORD_RESET_MESSAGE}


@app.post("/api/auth/verify-password-reset-otp")
def verify_password_reset_code(payload: PasswordResetOtpVerificationRequest):
    if verify_password_reset_otp(str(payload.email), payload.otp) is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The code is incorrect, expired, or has been used.",
        )
    return {"message": "Code verified. You can now choose a new password."}


@app.post("/api/auth/reset-password")
def reset_password(payload: PasswordResetOtpRequest):
    if len(payload.new_password.encode("utf-8")) > 72:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Password must be no longer than 72 UTF-8 bytes.",
        )

    reset_identity = consume_password_reset_otp(
        str(payload.email),
        payload.otp,
    )
    if reset_identity is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The code is incorrect, expired, or has been used.",
        )

    user_id, email = reset_identity
    user = get_user_by_email(email)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="The code is incorrect, expired, or has been used.",
        )

    password_hash = hash_password_bcrypt(payload.new_password)
    if supabase_auth.is_configured():
        _validate_supabase_password(payload.new_password)
        try:
            supabase_user, created = supabase_auth.ensure_user(
                email,
                password=payload.new_password,
                full_name=user["full_name"],
            )
            if not created:
                supabase_auth.set_user_password(
                    supabase_user["id"],
                    payload.new_password,
                )
        except (supabase_auth.SupabaseAuthError, supabase_auth.SupabaseUnavailableError) as error:
            raise _supabase_http_error(error) from error

    if not update_user_password(user_id, password_hash):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The account could not be found.",
        )
    return {"message": "Password updated. You can now sign in."}


@app.post("/api/auth/register", status_code=status.HTTP_201_CREATED)
def register(payload: AccountRequest, request: Request):
    _validate_captcha(payload.captcha_challenge_id, payload.captcha_answer)
    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter your full name.",
        )
    if supabase_auth.is_configured():
        _validate_supabase_password(payload.password)
        if get_user_by_email(str(payload.email)) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )
        try:
            user = _create_supabase_user_with_profile(
                str(payload.email),
                payload.password,
                full_name,
                payload.model_dump(
                    exclude={"full_name", "email", "password", "captcha_challenge_id", "captcha_answer"}
                ),
            )
        except supabase_auth.SupabaseAuthError as error:
            if error.status_code in {400, 422}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists.",
                ) from error
            raise _supabase_http_error(error) from error
        except supabase_auth.SupabaseUnavailableError as error:
            raise _supabase_http_error(error) from error
    else:
        user = create_user(
            str(payload.email),
            payload.password,
            full_name,
            payload.model_dump(
                exclude={
                    "full_name",
                    "email",
                    "password",
                    "captcha_challenge_id",
                    "captcha_answer",
                }
            ),
        )
    _start_session(request, user)
    return {"user": user}


@app.get("/api/auth/me")
def current_user_endpoint(user: dict = Depends(get_current_user)):
    return {"user": user}


@app.get("/api/notifications")
def user_notifications(user: dict = Depends(get_current_user)):
    notifications = list_notifications(user["id"])
    return {
        "notifications": notifications,
        "unread_count": sum(
            notification["read_at"] is None for notification in notifications
        ),
    }


@app.patch("/api/notifications/read-all")
def read_all_notifications(user: dict = Depends(get_current_user)):
    mark_all_notifications_read(user["id"])
    return {"message": "All notifications marked as read."}


@app.patch("/api/notifications/{notification_id}/read")
def read_notification(
    notification_id: int,
    user: dict = Depends(get_current_user),
):
    if not mark_notification_read(notification_id, user["id"]):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found or already read.",
        )
    return {"message": "Notification marked as read."}


@app.post("/api/feedback", status_code=status.HTTP_201_CREATED)
def submit_stakeholder_feedback(
    payload: StakeholderFeedbackRequest,
    user: dict = Depends(get_current_user),
):
    comment = payload.comment.strip()
    if not comment:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Feedback comment cannot be blank.",
        )
    feedback = create_stakeholder_feedback(
        user_id=user["id"],
        rating=payload.rating,
        comment=comment,
    )
    return {"feedback": feedback}


@app.get("/api/feedback/me")
def my_stakeholder_feedback(user: dict = Depends(get_current_user)):
    return {"feedback": list_stakeholder_feedback(user_id=user["id"])}


@app.get("/api/admin/feedback")
def admin_stakeholder_feedback(_user: dict = Depends(get_current_admin)):
    return {"feedback": list_stakeholder_feedback()}


def _get_customer_quotation(quote_id: int, user_id: int):
    return next(
        (quote for quote in list_quotations(user_id) if quote["id"] == quote_id),
        None,
    )


@app.get("/api/quotations/{quote_id}/feedback")
def customer_quotation_feedback(
    quote_id: int,
    user: dict = Depends(get_current_user),
):
    quote = _get_customer_quotation(quote_id, user["id"])
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    can_submit = quote["status"] in {"APPROVED", "RESUBMITTED"}
    return {
        "feedback": get_quotation_feedback(quote_id, user_id=user["id"]),
        "can_submit": can_submit,
    }


@app.post(
    "/api/quotations/{quote_id}/feedback",
    status_code=status.HTTP_201_CREATED,
)
def submit_quotation_feedback(
    quote_id: int,
    payload: QuotationFeedbackRequest,
    user: dict = Depends(get_current_user),
):
    quote = _get_customer_quotation(quote_id, user["id"])
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    if quote["status"] not in {"APPROVED", "RESUBMITTED"}:
        raise HTTPException(
            status_code=409,
            detail="Feedback is available after an administrator verifies the quotation.",
        )
    comment = payload.comment.strip()
    if not comment:
        raise HTTPException(
            status_code=422,
            detail="Feedback comment cannot be blank.",
        )
    feedback = create_quotation_feedback(
        quotation_id=quote_id,
        user_id=user["id"],
        rating=payload.rating,
        comment=comment,
    )
    if feedback is None:
        raise HTTPException(
            status_code=409,
            detail="Feedback has already been submitted for this quotation.",
        )
    return {"feedback": feedback}


@app.get("/api/admin/quotations/{quote_id}/feedback")
def admin_quotation_feedback(
    quote_id: int,
    _user: dict = Depends(get_current_admin),
):
    if not any(quote["id"] == quote_id for quote in list_quotations()):
        raise HTTPException(status_code=404, detail="Quotation not found.")
    return {"feedback": get_quotation_feedback(quote_id)}


@app.patch("/api/auth/profile")
def edit_profile(
    payload: ProfileUpdateRequest,
    user: dict = Depends(get_current_user),
):
    updates = payload.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Update at least one profile field.",
        )
    return {"user": update_user_profile(user["id"], updates)}


@app.post("/api/auth/logout")
def logout(request: Request, _user: dict = Depends(get_current_user)):
    request.session.clear()
    return {"status": "signed_out"}


@app.get("/api/routes")
def list_routes(user: dict = Depends(get_current_user)):
    routes = []
    recommendation_by_pair = {}
    for route in route_agent.list_routes():
        pair_key = (
            route["origin"].strip().lower(),
            route["destination"].strip().lower(),
        )
        if pair_key not in recommendation_by_pair:
            recommendation_by_pair[pair_key] = route_agent.analyze_route(
                origin=route["origin"],
                destination=route["destination"],
                cargo_type="General",
                containers=1,
            )
        route_analysis = recommendation_by_pair[pair_key]
        recommendation = {
            "recommendation_type": "Alternative",
            "recommendation_rank": None,
            "route_score": None,
            "score_breakdown": None,
        }
        if route_analysis["status"] == "success":
            if route["route_id"] == route_analysis["recommended_route"]:
                recommendation.update(
                    {
                        "recommendation_type": "Recommended",
                        "recommendation_rank": 1,
                        "route_score": route_analysis["route_score"],
                        "score_breakdown": route_analysis["score_breakdown"],
                    }
                )
            else:
                alternative = next(
                    (
                        item
                        for item in route_analysis["alternatives"]
                        if item["route_id"] == route["route_id"]
                    ),
                    None,
                )
                if alternative is not None:
                    recommendation.update(
                        {
                            "recommendation_rank": alternative["rank"],
                            "route_score": alternative["route_score"],
                            "score_breakdown": alternative["score_breakdown"],
                        }
                    )

        pricing_result = quotation_service.price_route(
            route_id=route["route_id"],
            base_freight=route["base_freight_usd"],
            containers=1,
        )
        priced_route = {
            **route,
            "pricing_status": pricing_result["status"],
            **recommendation,
        }
        if pricing_result["status"] == "success":
            priced_route.update(
                {
                    "pricing": pricing_result["pricing"],
                    "margin": pricing_result["margin"],
                    "selling_price_per_container_usd": (
                        pricing_result["margin"][
                            "selling_price_per_container_usd"
                        ]
                    ),
                    "total_cost_usd": (
                        pricing_result["quotation"]["total_cost_usd"]
                    ),
                    "total_profit_usd": (
                        pricing_result["quotation"]["total_profit_usd"]
                    ),
                    "total_quotation_usd": (
                        pricing_result["quotation"]["total_quotation_usd"]
                    ),
                }
            )
        else:
            priced_route["pricing_error"] = pricing_result.get(
                "message",
                "Pricing is unavailable for this route.",
            )
        priced_route["weather"] = weather_agent.assess_weather(route["route_id"])
        if user["role"] != "admin":
            if pricing_result["status"] == "success":
                priced_route["margin"] = dict(priced_route["margin"])
                priced_route["margin"].pop("profit_per_container_usd", None)
            priced_route.pop("total_profit_usd", None)
            if pricing_result["status"] != "success":
                priced_route["pricing_error"] = (
                    "A final price is not available for this route."
                )
        routes.append(priced_route)
    return {"routes": routes}


@app.post("/api/admin/routes", status_code=status.HTTP_201_CREATED)
def admin_create_route(
    payload: CreateRouteRequest,
    _user: dict = Depends(get_current_admin),
):
    try:
        route = route_agent.add_route(payload.model_dump())
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return {"route": route}


@app.put("/api/admin/routes/{route_id}")
def admin_update_route(
    route_id: str,
    payload: RouteInput,
    _user: dict = Depends(get_current_admin),
):
    previous_route = route_agent.get_route(route_id)
    try:
        route = route_agent.update_route(route_id, payload.model_dump())
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Route not found.",
        )
    if previous_route and previous_route["base_freight_usd"] != route["base_freight_usd"]:
        _notify_route_pricing_change(
            route_id,
            "Base freight updated.",
        )
    return {"route": route}


@app.delete("/api/admin/routes/{route_id}")
def admin_delete_route(
    route_id: str,
    _user: dict = Depends(get_current_admin),
):
    if any(quote["route_id"] == route_id for quote in list_quotations()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This route is used by existing quotations and cannot be deleted.",
        )
    if not route_agent.delete_route(route_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Route not found.",
        )
    return {"message": "Route deleted successfully."}


@app.get("/api/admin/pricing")
def admin_list_pricing(_user: dict = Depends(get_current_admin)):
    return {"pricing": pricing_agent.list_pricing()}


@app.post("/api/admin/pricing", status_code=status.HTTP_201_CREATED)
def admin_create_pricing(
    payload: CreatePricingRequest,
    _user: dict = Depends(get_current_admin),
):
    if route_agent.get_route(payload.route_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected route does not exist.",
        )
    try:
        pricing = pricing_agent.add_pricing(payload.model_dump())
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    _notify_route_pricing_change(
        pricing["route_id"],
        "Pricing added.",
    )
    return {"pricing": pricing}


@app.put("/api/admin/pricing/{pricing_id}")
def admin_update_pricing(
    pricing_id: str,
    payload: PricingInput,
    _user: dict = Depends(get_current_admin),
):
    previous_pricing = pricing_agent.get_pricing(pricing_id)
    if route_agent.get_route(payload.route_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected route does not exist.",
        )
    try:
        pricing = pricing_agent.update_pricing(
            pricing_id,
            payload.model_dump(),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    if pricing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pricing record not found.",
        )
    if previous_pricing and previous_pricing["route_id"] != pricing["route_id"]:
        _notify_route_pricing_change(
            previous_pricing["route_id"],
            "Pricing moved; quotes unavailable on this route.",
        )
    _notify_route_pricing_change(
        pricing["route_id"],
        "Pricing updated.",
    )
    return {"pricing": pricing}


@app.delete("/api/admin/pricing/{pricing_id}")
def admin_delete_pricing(
    pricing_id: str,
    _user: dict = Depends(get_current_admin),
):
    pricing = pricing_agent.get_pricing(pricing_id)
    if not pricing_agent.delete_pricing(pricing_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pricing record not found.",
        )
    if pricing is not None:
        _notify_route_pricing_change(
            pricing["route_id"],
            "Pricing removed; quotes unavailable.",
        )
    return {"message": "Pricing record deleted successfully."}


@app.get("/api/admin/weather")
def admin_list_weather(_user: dict = Depends(get_current_admin)):
    return {"weather": weather_agent.list_weather()}


@app.post("/api/admin/weather", status_code=status.HTTP_201_CREATED)
def admin_create_weather(
    payload: CreateWeatherRequest,
    _user: dict = Depends(get_current_admin),
):
    if route_agent.get_route(payload.route_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected route does not exist.",
        )
    try:
        weather = weather_agent.add_weather(payload.model_dump())
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    return {"weather": weather}


@app.put("/api/admin/weather/{weather_id}")
def admin_update_weather(
    weather_id: str,
    payload: WeatherInput,
    _user: dict = Depends(get_current_admin),
):
    if route_agent.get_route(payload.route_id) is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected route does not exist.",
        )
    try:
        weather = weather_agent.update_weather(
            weather_id,
            payload.model_dump(),
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    if weather is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Weather record not found.",
        )
    return {"weather": weather}


@app.delete("/api/admin/weather/{weather_id}")
def admin_delete_weather(
    weather_id: str,
    _user: dict = Depends(get_current_admin),
):
    if not weather_agent.delete_weather(weather_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Weather record not found.",
        )
    return {"message": "Weather record deleted successfully."}


@app.post("/api/routes/analyze")
def analyze_route(
    request: RouteRequest,
    user: dict = Depends(get_current_user),
):
    route_result = route_agent.analyze_route(
        origin=request.origin,
        destination=request.destination,
        cargo_type=request.cargo_type,
        containers=request.containers,
    )
    if user["role"] == "admin" or route_result["status"] != "success":
        return route_result

    pricing_result = quotation_service.price_route(
        route_id=route_result["recommended_route"],
        base_freight=route_result["base_freight_usd"],
        containers=request.containers,
    )
    route_result["pricing_status"] = pricing_result["status"]
    route_result["weather"] = weather_agent.assess_weather(
        route_result["recommended_route"]
    )
    if pricing_result["status"] == "success":
        route_result["pricing"] = pricing_result["pricing"]
        route_result["margin"] = dict(pricing_result["margin"])
        route_result["margin"].pop("profit_per_container_usd", None)
        route_result["total_cost_usd"] = (
            pricing_result["quotation"]["total_cost_usd"]
        )
        route_result["selling_price_per_container_usd"] = (
            pricing_result["margin"]["selling_price_per_container_usd"]
        )
        route_result["total_quotation_usd"] = (
            pricing_result["quotation"]["total_quotation_usd"]
        )
    else:
        route_result["pricing_error"] = (
            "A final price is not available for this route."
        )
    return route_result


@app.get("/api/quotations/{quote_id}/review")
def get_quotation_review(
    quote_id: int,
    user: dict = Depends(get_current_user),
):
    quote = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    return {"quotation": _quote_response(quote)}


@app.get("/api/quotations")
def customer_quotations(user: dict = Depends(get_current_user)):
    return {
        "quotations": [
            _quote_response(quote)
            for quote in list_quotations(user["id"])
        ]
    }


def _resolve_quote_cargo(payload: QuoteRequest) -> dict:
    if payload.cargo_source == "catalog":
        classification = classify_catalog_cargo(payload.cargo_type)
        if classification is None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Choose a cargo type from the predefined catalog or submit a manual verification request.",
            )
        if classification["status"] == "RESTRICTED":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"{classification['cargo_name']} is restricted and cannot be quoted.",
            )
        if payload.cargo_verification_id is not None:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="Predefined cargo does not use a manual verification request.",
            )
        return {
            "cargo_type": classification["cargo_name"],
            "cargo_source": "catalog",
            "cargo_verification_id": None,
            "cargo_restriction_type": classification["restriction_type"],
            "cargo_classification_status": classification["status"],
            "cargo_reason": classification["reason"],
        }

    manual_entry = get_manual_cargo_entry(payload.cargo_type)
    if manual_entry is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Submit a manual cargo verification request and wait for approval before requesting a quotation.",
        )
    approved_cargo = get_approved_manual_cargo(
        request_id=payload.cargo_verification_id,
        cargo_name=payload.cargo_type,
    )
    if approved_cargo is None:
        if (
            manual_entry["workflow_status"] == "REJECTED"
            or manual_entry["classification_status"] == "RESTRICTED"
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="This cargo request was rejected or classified as restricted.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Manual cargo must be approved before quotation submission. "
                f"Current review status: {manual_entry['workflow_status']}."
            ),
        )
    if (
        payload.cargo_verification_id is not None
        and approved_cargo["id"] != manual_entry["id"]
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The selected cargo verification does not match this cargo name.",
        )
    return {
        "cargo_type": manual_entry["cargo_name"],
        "cargo_source": "manual",
        "cargo_verification_id": (
            payload.cargo_verification_id or manual_entry["verification_id"]
        ),
        "cargo_restriction_type": approved_cargo["restriction_type"],
        "cargo_classification_status": approved_cargo["classification_status"],
        "cargo_reason": approved_cargo["reason"],
    }


@app.get("/api/cargo-types")
def cargo_types(_user: dict = Depends(get_current_user)):
    return {
        "cargo_types": get_cargo_catalog(),
        "manual_cargo_types": get_manual_cargo_catalog(),
    }


@app.get("/api/cargo-verifications")
def cargo_verifications(
    customer_user_id: int | None = None,
    user: dict = Depends(get_current_user),
):
    target_user_id = user["id"]
    if customer_user_id is not None:
        if user["role"] != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators can view another account's cargo requests.",
            )
        customer = next(
            (
                account
                for account in list_users()
                if account["id"] == customer_user_id and account["is_active"]
            ),
            None,
        )
        if customer is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The selected customer account was not found.",
            )
        target_user_id = customer_user_id
    return {
        "verification_requests": list_cargo_verification_requests(
            user_id=target_user_id
        )
    }


@app.post("/api/cargo-verifications", status_code=status.HTTP_201_CREATED)
def submit_cargo_verification(
    payload: CargoVerificationCreateRequest,
    user: dict = Depends(get_current_user),
):
    target_user_id = user["id"]
    if payload.customer_user_id is not None:
        if user["role"] != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators can submit cargo requests for customers.",
            )
        customer = next(
            (
                account
                for account in list_users()
                if account["id"] == payload.customer_user_id and account["is_active"]
            ),
            None,
        )
        if customer is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The selected customer account was not found.",
            )
        target_user_id = payload.customer_user_id

    cargo_name = " ".join(payload.cargo_name.split())
    if not cargo_name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter the cargo name to request verification.",
        )
    try:
        verification = create_cargo_verification_request(
            user_id=target_user_id,
            submitted_by=user["id"],
            cargo_name=cargo_name,
            details=payload.details,
        )
    except CargoVerificationConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error

    _notify_admins(
        "cargo_verification",
        f"Cargo review requested · {cargo_name}",
        f"{verification['customer_name'] or verification['customer_email']} "
        f"submitted {cargo_name} for cargo verification.",
    )
    return {"verification_request": verification}


@app.put("/api/cargo-verifications/{request_id}/resubmit")
def resubmit_cargo_verification(
    request_id: int,
    payload: CargoVerificationResubmissionRequest,
    user: dict = Depends(get_current_user),
):
    if not " ".join(payload.cargo_name.split()):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter the cargo name.",
        )
    if not payload.details.strip():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide the additional information requested by the administrator.",
        )
    try:
        verification = resubmit_cargo_verification_request(
            request_id=request_id,
            user_id=user["id"],
            cargo_name=payload.cargo_name,
            details=payload.details,
        )
    except CargoVerificationConflict as error:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(error),
        ) from error
    if verification is None:
        existing = get_cargo_verification_request(request_id)
        if existing is None or existing["user_id"] != user["id"]:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cargo verification request not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only requests awaiting more information can be resubmitted.",
        )
    _notify_admins(
        "cargo_verification",
        f"Cargo details resubmitted · {verification['cargo_name']}",
        f"{verification['customer_name'] or verification['customer_email']} "
        f"resubmitted details for cargo verification request {request_id}.",
    )
    return {"verification_request": verification}


@app.get("/api/admin/cargo-verifications")
def admin_cargo_verifications(_user: dict = Depends(get_current_admin)):
    return {
        "verification_requests": list_cargo_verification_requests()
    }


@app.patch("/api/admin/cargo-verifications/{request_id}")
def admin_review_cargo_verification(
    request_id: int,
    payload: CargoVerificationReviewRequest,
    admin: dict = Depends(get_current_admin),
):
    comment = payload.comment.strip()
    reason = (payload.reason or "").strip()
    restriction_type = (payload.restriction_type or "").strip()
    if payload.action == "APPROVE" and not (reason and restriction_type):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide the restriction type and regulatory review reason before approval.",
        )
    if payload.action in {"REJECT", "REQUEST_MORE_INFORMATION"} and not comment:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide a comment for this review action.",
        )
    try:
        verification = review_cargo_verification_request(
            request_id=request_id,
            reviewer_id=admin["id"],
            action=payload.action,
            classification_status=payload.classification_status,
            restriction_type=restriction_type or None,
            reason=reason or None,
            comment=comment,
        )
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(error),
        ) from error
    if verification is None:
        existing = get_cargo_verification_request(request_id)
        if existing is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Cargo verification request not found.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This cargo request is no longer awaiting administrator review.",
        )

    outcome = {
        "APPROVE": "approved",
        "REQUEST_MORE_INFORMATION": "needs more information",
        "REJECT": "rejected",
    }[payload.action]
    _notify_users(
        [verification["user_id"]],
        "cargo_verification",
        f"Cargo review update · {verification['cargo_name']}",
        f"Your cargo verification request was {outcome}. "
        f"{comment or verification['reason'] or ''}".strip(),
    )
    return {"verification_request": verification}


@app.post("/api/quotations", status_code=status.HTTP_201_CREATED)
def request_quotation(
    payload: QuoteRequest,
    user: dict = Depends(get_current_user),
):
    quotation_user_id = user["id"]
    customer_name = user["full_name"] or user["email"]
    if payload.customer_user_id is not None:
        if user["role"] != "admin":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only administrators can create quotations for customers.",
            )
        customer = next(
            (
                account
                for account in list_users()
                if account["id"] == payload.customer_user_id
                and account["is_active"]
            ),
            None,
        )
        if customer is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="The selected customer account was not found.",
            )
        quotation_user_id = customer["id"]
        customer_name = customer["full_name"] or customer["email"]

    route = route_agent.get_route(payload.route_id)
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The selected route was not found.",
        )
    cargo_classification = _resolve_quote_cargo(payload)

    pricing_result = quotation_service.price_route(
        route_id=route["route_id"],
        base_freight=route["base_freight_usd"],
        containers=payload.containers,
    )
    if pricing_result["status"] != "success":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=pricing_result.get(
                "message",
                "Pricing is unavailable for the selected route.",
            ),
        )

    if user["role"] == "admin" and payload.customer_name:
        if payload.customer_user_id is None:
            customer_name = payload.customer_name.strip() or customer_name
    quote_id = create_quotation(
        user_id=quotation_user_id,
        customer_name=customer_name,
        route_id=route["route_id"],
        **cargo_classification,
        containers=payload.containers,
        hs_code=payload.hs_code,
        pricing_snapshot=pricing_result,
        weather_snapshot=weather_agent.assess_weather(route["route_id"]),
    )
    quote = next(
        quote
        for quote in list_quotations(quotation_user_id)
        if quote["id"] == quote_id
    )
    quote_label = f"Q-{quote_id:04d}"
    container_count = (
        f"{payload.containers} "
        f"{'container' if payload.containers == 1 else 'containers'}"
    )
    quote_summary = (
        f"{route['origin']} → {route['destination']} · "
        f"{cargo_classification['cargo_type']} · "
        f"{container_count}."
    )
    if cargo_classification["cargo_classification_status"] == "PENDING":
        quote_summary += (
            " Cargo classification requires administrator verification: "
            f"{cargo_classification['cargo_reason']}"
        )
    if user["role"] == "admin" and payload.customer_user_id is not None:
        _notify_users(
            [quotation_user_id],
            "quotation",
            f"Quote created · {quote_label}",
            quote_summary,
        )
    elif user["role"] != "admin":
        _notify_users(
            [quotation_user_id],
            "quotation",
            f"Quote submitted · {quote_label}",
            quote_summary,
        )
        _notify_admins(
            "quotation",
            f"New quote · {quote_label}",
            f"{customer_name} ({user['email']}) · {quote_summary}",
        )
    return _quote_response(
        quote,
        pricing_result,
        include_pricing_details=user["role"] == "admin",
    )


@app.get("/api/admin/quotations")
def admin_quotations(_user: dict = Depends(get_current_admin)):
    return {
        "quotations": [
            _quote_response(quote, include_pricing_details=True)
            for quote in list_quotations()
        ]
    }


@app.get("/api/admin/users")
def admin_users(_user: dict = Depends(get_current_admin)):
    return {"users": list_users()}


@app.get("/api/admin/users/deactivated")
def admin_deactivated_users(_user: dict = Depends(get_current_admin)):
    return {
        "users": [
            account
            for account in list_users()
            if account["role"] == "user" and account["deactivated_at"] is not None
        ]
    }


@app.patch("/api/admin/users/{user_id}/deactivate")
def admin_deactivate_customer(
    user_id: int,
    current_admin: dict = Depends(get_current_admin),
):
    customer = next(
        (
            account for account in list_users()
            if account["id"] == user_id and account["role"] == "user"
        ),
        None,
    )
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found.",
        )
    if not customer["is_active"] or not deactivate_customer(user_id, current_admin["id"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Customer account is already deactivated.",
        )
    updated_customer = next(
        account for account in list_users() if account["id"] == user_id
    )
    return {
        "message": "Customer deactivated. Account and quotations were kept.",
        "user": updated_customer,
    }


@app.patch("/api/admin/users/{user_id}/reactivate")
def admin_reactivate_customer(
    user_id: int,
    _user: dict = Depends(get_current_admin),
):
    customer = next(
        (
            account for account in list_users()
            if account["id"] == user_id and account["role"] == "user"
        ),
        None,
    )
    if customer is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Customer account not found.",
        )
    if customer["is_active"] or not reactivate_customer(user_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Customer account is already active.",
        )
    updated_customer = next(
        account for account in list_users() if account["id"] == user_id
    )
    return {
        "message": "Customer reactivated. They can sign in again.",
        "user": updated_customer,
    }


@app.get("/api/admin/users/{user_id}/quotations")
def admin_user_quotations(user_id: int, _user: dict = Depends(get_current_admin)):
    return {
        "quotations": [
            _quote_response(quote, include_pricing_details=True)
            for quote in list_quotations(user_id)
        ]
    }


@app.delete("/api/admin/users/{user_id}")
def admin_delete_user(
    user_id: int,
    current_admin: dict = Depends(get_current_admin),
):
    if user_id == current_admin["id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot delete your own administrator account.",
        )
    document_storage_keys = list_customs_document_storage_keys(user_id)
    if supabase_auth.is_configured():
        local_user = next(
            (user for user in list_users() if user["id"] == user_id),
            None,
        )
        if local_user is not None:
            try:
                supabase_user = supabase_auth.find_user(local_user["email"])
                if supabase_user is not None:
                    supabase_auth.delete_user(supabase_user["id"])
            except (supabase_auth.SupabaseAuthError, supabase_auth.SupabaseUnavailableError) as error:
                raise _supabase_http_error(error) from error
    success = delete_user(user_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found.",
        )
    for storage_key in document_storage_keys:
        stored_file = (CUSTOMS_DOCUMENT_STORAGE / storage_key).resolve()
        if stored_file.parent == CUSTOMS_DOCUMENT_STORAGE.resolve():
            try:
                stored_file.unlink(missing_ok=True)
            except OSError:
                logger.exception(
                    "Could not remove private customs document after account deletion."
                )
    return {"message": "User deleted successfully."}


@app.post("/api/admin/users", status_code=status.HTTP_201_CREATED)
def create_customer_account(
    payload: AccountRequest,
    _user: dict = Depends(get_current_admin),
):
    _validate_captcha(payload.captcha_challenge_id, payload.captcha_answer)
    full_name = payload.full_name.strip()
    if len(full_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Enter the customer's full name.",
        )
    profile = payload.model_dump(
        exclude={"full_name", "email", "password", "captcha_challenge_id", "captcha_answer"}
    )
    if supabase_auth.is_configured():
        _validate_supabase_password(payload.password)
        if get_user_by_email(str(payload.email)) is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists.",
            )
        try:
            user = _create_supabase_user_with_profile(
                str(payload.email),
                payload.password,
                full_name,
                profile,
            )
        except supabase_auth.SupabaseAuthError as error:
            if error.status_code in {400, 422}:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="An account with this email already exists.",
                ) from error
            raise _supabase_http_error(error) from error
        except supabase_auth.SupabaseUnavailableError as error:
            raise _supabase_http_error(error) from error
    else:
        user = create_user(
            str(payload.email),
            payload.password,
            full_name,
            profile,
        )
    return {"user": user}


@app.patch("/api/admin/quotations/{quote_id}/status")
def admin_update_quotation_status(
    quote_id: int,
    payload: UpdateQuoteStatusRequest,
    _user: dict = Depends(get_current_admin),
):
    valid_statuses = {
        "PENDING_APPROVAL",
        "REVISION_REQUIRED",
        "DRAFT",
        "SUBMITTED",
        "UNDER_REVIEW",
        "CHANGES_REQUESTED",
        "APPROVED",
        "CANCELLED",
        "REJECTED",
    }
    display_statuses = {
        "PENDING_APPROVAL": "Pending",
        "REVISION_REQUIRED": "In Review",
        "CHANGES_REQUESTED": "Changes Requested",
        "APPROVED": "Approved",
        "CANCELLED": "Rejected",
        "REJECTED": "Rejected",
        "SUBMITTED": "Submitted",
        "UNDER_REVIEW": "Under Review",
        "DRAFT": "Draft",
    }
    alias_statuses = {
        "pending": "PENDING_APPROVAL",
        "draft": "DRAFT",
        "submitted": "SUBMITTED",
        "under review": "UNDER_REVIEW",
        "changes requested": "CHANGES_REQUESTED",
        "in review": "REVISION_REQUIRED",
        "approved": "APPROVED",
        "rejected": "CANCELLED",
        "cancelled": "CANCELLED",
    }
    raw_status = payload.status.strip()
    match = raw_status.upper() if raw_status.upper() in valid_statuses else alias_statuses.get(raw_status.lower())
    if not match:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Status must be one of: {', '.join(sorted(valid_statuses))}",
        )

    previous_quote = next(
        (quote for quote in list_quotations() if quote["id"] == quote_id),
        None,
    )
    if previous_quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )

    if match == "APPROVED" and _is_prebooking_quote(previous_quote):
        route = route_agent.get_route(previous_quote["route_id"])
        if route is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Route {previous_quote['route_id']} is no longer available.",
            )
        current_pricing = quotation_service.price_route(
            route_id=route["route_id"],
            base_freight=route["base_freight_usd"],
            containers=previous_quote["containers"],
        )
        if current_pricing["status"] != "success":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=current_pricing.get(
                    "message",
                    "Pricing is unavailable for this route.",
                )
            )
        current_weather = weather_agent.assess_weather(route["route_id"])
        changes = _revise_quote_for_live_change(
            previous_quote,
            current_pricing,
            current_weather,
        )
        if any(changes.values()):
            updated_quote = next(
                (q for q in list_quotations() if q["id"] == quote_id),
                None,
            )
            if updated_quote is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Quotation price changed but could not be reloaded.",
                )
            return {
                "message": (
                    "Price or weather changed since submission. The quotation "
                    "needs customer review and resubmission before booking."
                ),
                **changes,
                "quotation": {
                    **_quote_response(
                        updated_quote,
                        current_pricing,
                        include_pricing_details=True,
                    ),
                    **changes,
                },
            }

    success = update_quotation_status(
        quote_id,
        match,
        payload.admin_comment,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )

    updated_quote = next((q for q in list_quotations() if q["id"] == quote_id), None)
    if updated_quote is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Quotation was updated but could not be reloaded.",
        )
    if previous_quote and previous_quote["status"] != match:
        _notify_users(
            [previous_quote["created_by"]],
            "quotation",
            f"Quote status · Q-{quote_id:04d}",
            f"New status: {display_statuses.get(match, match)}.",
        )
    if (
        payload.admin_comment
        and previous_quote.get("admin_comment") != payload.admin_comment
    ):
        _notify_users(
            [previous_quote["created_by"]],
            "quotation",
            f"Admin review message · Q-{quote_id:04d}",
            payload.admin_comment,
        )
    return {
        "message": f"Quotation status updated to {match}",
        "price_changed": False,
        "quotation": _quote_response(
            updated_quote,
            None,
            include_pricing_details=True,
        ),
    }


@app.get("/api/admin/quotations/{quote_id}/customs-assessment")
def admin_customs_assessment(
    quote_id: int,
    _admin: dict = Depends(get_current_admin),
):
    assessment = customs_agent.validate_customs(quote_id)
    if assessment["status"] == "not_found":
        raise HTTPException(status_code=404, detail="Quotation not found.")
    return {"assessment": assessment}


@app.get("/api/quotations/{quote_id}/customs-assessment")
def customer_customs_assessment(
    quote_id: int,
    user: dict = Depends(get_current_user),
):
    quote = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    assessment = customs_agent.validate_customs(quote_id)
    if assessment["status"] == "not_found":
        raise HTTPException(status_code=404, detail="Quotation not found.")
    return {"assessment": assessment}


@app.patch("/api/admin/quotations/{quote_id}/customs-status")
def admin_update_customs_status(
    quote_id: int,
    payload: CustomsStatusUpdateRequest,
    admin: dict = Depends(get_current_admin),
):
    quote = next(
        (item for item in list_quotations() if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")

    assessment = customs_agent.validate_customs(quote_id)
    if assessment["pending_documents"]:
        raise HTTPException(
            status_code=409,
            detail="Review all uploaded documents before setting the customs status.",
        )
    if assessment["missing_documents"]:
        raise HTTPException(
            status_code=409,
            detail=(
                "Upload and approve the required Commercial Invoice and "
                "Packing List before setting the customs status. Missing: "
                f"{', '.join(assessment['missing_documents'])}."
            ),
        )
    comment = payload.comment.strip()
    if payload.status in {"WARNING", "RESTRICTED"} and not comment:
        raise HTTPException(
            status_code=422,
            detail="Add an explanation for Warning or Restricted customs status.",
        )

    if not update_quotation_customs_status(
        quote_id,
        payload.status,
        comment,
        admin["id"],
    ):
        raise HTTPException(status_code=404, detail="Quotation not found.")
    updated_quote = next(
        (item for item in list_quotations() if item["id"] == quote_id),
        None,
    )
    if updated_quote is None:
        raise HTTPException(
            status_code=500,
            detail="Customs status was updated but the quotation could not be reloaded.",
        )

    label = payload.status.title()
    notification_message = f"Customs status: {label}."
    if comment:
        notification_message = f"{notification_message} {comment}"
    _notify_users(
        [quote["created_by"]],
        "quotation",
        f"Customs status · Q-{quote_id:04d}",
        notification_message,
    )
    return {
        "message": f"Customs status updated to {label}.",
        "quotation": _quote_response(
            updated_quote,
            include_pricing_details=True,
        ),
        "customs_assessment": customs_agent.validate_customs(quote_id),
    }


@app.post("/api/admin/quotations/{quote_id}/revision")
def admin_request_quotation_revision(
    quote_id: int,
    payload: RequestRevisionRequest,
    admin: dict = Depends(get_current_admin),
):
    quote = next(
        (item for item in list_quotations() if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    if not _is_prebooking_quote(quote):
        raise HTTPException(
            status_code=409,
            detail="Booked or past quotations cannot be revised.",
        )

    route = route_agent.get_route(quote["route_id"])
    if route is None:
        raise HTTPException(status_code=409, detail="Route is no longer available.")

    updated_pricing = quotation_service.price_route(
        route_id=route["route_id"],
        base_freight=route["base_freight_usd"],
        containers=quote["containers"],
    )
    if updated_pricing["status"] != "success":
        raise HTTPException(
            status_code=422,
            detail=updated_pricing.get("message", "Pricing is unavailable."),
        )
    if payload.line_items:
        for key, value in payload.line_items.items():
            if key in updated_pricing["pricing"] and isinstance(value, (int, float)):
                updated_pricing["pricing"][key] = float(value)
        updated_pricing["quotation"]["total_quotation_usd"] = (
            updated_pricing["margin"]["selling_price_per_container_usd"]
            * quote["containers"]
        )

    updated_weather = weather_agent.assess_weather(route["route_id"])
    original_data = {
        "route_id": quote["route_id"],
        "cargo_type": quote["cargo_type"],
        "cargo_source": quote.get("cargo_source", "catalog"),
        "cargo_verification_id": quote.get("cargo_verification_id"),
        "cargo_restriction_type": quote.get("cargo_restriction_type"),
        "cargo_classification_status": quote.get(
            "cargo_classification_status", "UNKNOWN"
        ),
        "cargo_reason": quote.get("cargo_reason"),
        "containers": quote["containers"],
        "pricing": quote.get("pricing_snapshot"),
        "weather": quote.get("weather_snapshot"),
    }
    updated_data = {
        "route_id": quote["route_id"],
        "cargo_type": quote["cargo_type"],
        "cargo_source": quote.get("cargo_source", "catalog"),
        "cargo_verification_id": quote.get("cargo_verification_id"),
        "cargo_restriction_type": quote.get("cargo_restriction_type"),
        "cargo_classification_status": quote.get(
            "cargo_classification_status", "UNKNOWN"
        ),
        "cargo_reason": quote.get("cargo_reason"),
        "containers": quote["containers"],
        "pricing": updated_pricing,
        "weather": updated_weather,
    }
    alternatives = [option.model_dump(exclude_none=True) for option in payload.alternative_options]
    expires_at = (
        datetime.now(timezone.utc) + timedelta(hours=payload.expires_hours)
    ).isoformat()
    success = request_quotation_revision(
        quotation_id=quote_id,
        original_data=original_data,
        updated_data=updated_data,
        change_reason=payload.change_reason,
        admin_note=payload.admin_note,
        alternative_options=alternatives,
        expires_at=expires_at,
        admin_user_id=admin["id"],
    )
    if not success:
        raise HTTPException(status_code=404, detail="Quotation not found.")

    updated_quote = next(
        (item for item in list_quotations() if item["id"] == quote_id),
        None,
    )
    _notify_users(
        [quote["created_by"]],
        "quotation_revision",
        f"Quotation revision required · Q-{quote_id:04d}",
        f"{payload.change_reason}: {payload.admin_note} Review: /quotations/{quote_id}/review",
    )
    return {
        "message": "Revision sent to the customer.",
        "quotation": _quote_response(
            updated_quote,
            updated_pricing,
            include_pricing_details=True,
        ),
    }


@app.post("/api/quotations/{quote_id}/respond")
def customer_respond_to_revision(
    quote_id: int,
    payload: QuotationResponseRequest,
    user: dict = Depends(get_current_user),
):
    quote = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    if not _is_prebooking_quote(quote):
        raise HTTPException(
            status_code=409,
            detail="Booked or past quotations cannot be resubmitted.",
        )
    canonical = quote["status"].upper()
    if canonical not in {
        "REVISION_REQUIRED",
        "CHANGES_REQUESTED",
        "IN REVIEW",
        "CHANGES REQUESTED",
    }:
        raise HTTPException(status_code=409, detail="This quotation is not awaiting revision.")
    if quote.get("expires_at"):
        try:
            expires = datetime.fromisoformat(str(quote["expires_at"]).replace("Z", "+00:00"))
            if expires <= datetime.now(timezone.utc):
                raise HTTPException(status_code=410, detail="The revision window has expired.")
        except HTTPException:
            raise
        except ValueError:
            pass

    if payload.action == "CANCEL":
        success = update_quotation_status(quote_id, "CANCELLED", "Cancelled by customer")
        message = "Quotation cancelled."
    else:
        selected = None
        if payload.action == "SELECT_ALTERNATIVE":
            options = quote.get("alternative_options") or []
            if payload.alternative_index is None or payload.alternative_index >= len(options):
                raise HTTPException(status_code=422, detail="A valid alternative option is required.")
            selected = options[payload.alternative_index]
        route_id = (
            payload.route_id
            or (selected or {}).get("route_id")
            or quote["route_id"]
        )
        cargo_type = payload.cargo_type or quote["cargo_type"]
        containers = payload.containers or quote["containers"]
        cargo_classification = _resolve_quote_cargo(
            QuoteRequest(
                route_id=route_id,
                cargo_type=cargo_type,
                cargo_source=quote.get("cargo_source", "catalog"),
                cargo_verification_id=quote.get("cargo_verification_id"),
                containers=containers,
            ),
        )
        cargo_type = cargo_classification["cargo_type"]
        route = route_agent.get_route(route_id)
        if route is None:
            raise HTTPException(status_code=422, detail="The selected route is not available.")
        pricing = quotation_service.price_route(
            route_id=route_id,
            base_freight=route["base_freight_usd"],
            containers=containers,
        )
        if pricing["status"] != "success":
            raise HTTPException(
                status_code=422,
                detail=pricing.get("message", "Pricing is unavailable for the selected route."),
            )
        weather = weather_agent.assess_weather(route_id)
        updated_data = {
            "route_id": route_id,
            **cargo_classification,
            "containers": containers,
            "pricing": pricing,
            "weather": weather,
        }
        if selected is not None:
            updated_data["selected_alternative"] = selected
        success = respond_to_quotation_revision(
            quotation_id=quote_id,
            route_id=route_id,
            cargo_type=cargo_type,
            containers=containers,
            pricing_snapshot=pricing,
            weather_snapshot=weather,
            updated_data=updated_data,
            selected_alternative=selected,
            cargo_source=cargo_classification["cargo_source"],
            cargo_verification_id=cargo_classification["cargo_verification_id"],
            cargo_restriction_type=cargo_classification["cargo_restriction_type"],
            cargo_classification_status=cargo_classification[
                "cargo_classification_status"
            ],
            cargo_reason=cargo_classification["cargo_reason"],
        )
        message = "Your revised quotation was submitted for final approval."
    if not success:
        raise HTTPException(status_code=404, detail="Quotation not found.")

    updated = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    _notify_admins(
        "quotation",
        f"Quotation response · Q-{quote_id:04d}",
        f"{quote['customer_name']} · {message}",
    )
    return {
        "message": message,
        "quotation": _quote_response(updated),
    }


@app.post("/api/admin/quotations/{quote_id}/recheck")
def admin_recheck_quotation(
    quote_id: int,
    _user: dict = Depends(get_current_admin),
):
    quote = next(
        (item for item in list_quotations() if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    if not _is_prebooking_quote(quote):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Booked or past quotations keep their original price and weather.",
        )

    route = route_agent.get_route(quote["route_id"])
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Route {quote['route_id']} is no longer available.",
        )
    current_pricing = quotation_service.price_route(
        route_id=route["route_id"],
        base_freight=route["base_freight_usd"],
        containers=quote["containers"],
    )
    if current_pricing["status"] != "success":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=current_pricing.get(
                "message",
                "Pricing is unavailable for this route.",
            ),
        )

    current_weather = weather_agent.assess_weather(route["route_id"])
    changes = _revise_quote_for_live_change(
        quote,
        current_pricing,
        current_weather,
    )
    updated_quote = quote
    if any(changes.values()):
        updated_quote = next(
            (item for item in list_quotations() if item["id"] == quote_id),
            None,
        )
        if updated_quote is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Quotation was rechecked but could not be reloaded.",
            )
    quotation_response = _quote_response(
        updated_quote,
        current_pricing,
        include_pricing_details=True,
    )
    quotation_response.update(changes)
    return {
        "message": (
            "Current changes require customer review and resubmission before booking."
            if any(changes.values())
            else "Price and weather are unchanged. Ready for review."
        ),
        **changes,
        "quotation": quotation_response,
    }


@app.post("/api/quotations/{quote_id}/recheck")
def customer_recheck_quotation(
    quote_id: int,
    user: dict = Depends(get_current_user),
):
    quote = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    if not _is_prebooking_quote(quote):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Booked or past quotations keep their original price and weather.",
        )

    route = route_agent.get_route(quote["route_id"])
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Route {quote['route_id']} is no longer available.",
        )
    current_pricing = quotation_service.price_route(
        route_id=route["route_id"],
        base_freight=route["base_freight_usd"],
        containers=quote["containers"],
    )
    if current_pricing["status"] != "success":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=current_pricing.get(
                "message",
                "Pricing is unavailable for this route.",
            ),
        )
    current_weather = weather_agent.assess_weather(route["route_id"])
    original = quote.get("pricing_snapshot")
    changes = _revise_quote_for_live_change(
        quote,
        current_pricing,
        current_weather,
        notify_customer=False,
    )
    updated_quote = quote
    if any(changes.values()):
        updated_quote = next(
            (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
            None,
        )
        if updated_quote is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Quotation was rechecked but could not be reloaded.",
            )
    response = _quote_response(
        updated_quote,
        current_pricing,
        include_pricing_details=False,
    )
    response.update(changes)
    response["live_pricing_summary"] = _customer_pricing_summary(current_pricing)
    response["original_pricing_summary"] = _customer_pricing_summary(original)
    response["live_weather"] = current_weather
    return {
        "message": (
            "Changes found. Review and resubmit the updated quotation before booking."
            if any(changes.values())
            else "Latest price and weather checked. No changes were found."
        ),
        "quotation": response,
    }


@app.post("/api/quotations/recheck-all")
def customer_recheck_all_quotations(
    user: dict = Depends(get_current_user),
):
    quotations = list_quotations(user["id"])
    changed = []
    unchanged = []
    skipped = 0
    for quote in quotations:
        if not _is_prebooking_quote(quote):
            skipped += 1
            continue
        route = route_agent.get_route(quote["route_id"])
        if route is None:
            continue
        current_pricing = quotation_service.price_route(
            route_id=route["route_id"],
            base_freight=route["base_freight_usd"],
            containers=quote["containers"],
        )
        if current_pricing["status"] != "success":
            continue
        current_weather = weather_agent.assess_weather(route["route_id"])
        original_pricing = quote.get("pricing_snapshot")
        changes = _revise_quote_for_live_change(
            quote,
            current_pricing,
            current_weather,
            notify_customer=False,
        )
        updated_quote = quote
        if any(changes.values()):
            updated_quote = next(
                (item for item in list_quotations(user["id"]) if item["id"] == quote["id"]),
                None,
            )
            if updated_quote is None:
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="A quotation was rechecked but could not be reloaded.",
                )
        response = _quote_response(
            updated_quote,
            current_pricing,
            include_pricing_details=False,
        )
        response.update(changes)
        response["live_pricing_summary"] = _customer_pricing_summary(current_pricing)
        response["original_pricing_summary"] = _customer_pricing_summary(
            original_pricing
        )
        response["live_weather"] = current_weather
        if any(changes.values()):
            changed.append(response)
        else:
            unchanged.append(response)

    return {
        "changed_count": len(changed),
        "unchanged_count": len(unchanged),
        "skipped_count": skipped,
        "changed_quotations": changed,
        "unchanged_quotations": unchanged,
    }


@app.post("/api/quotations/{quote_id}/resubmit")
def customer_resubmit_quotation(
    quote_id: int,
    user: dict = Depends(get_current_user),
):
    quote = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    if not _is_prebooking_quote(quote):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Booked or past quotations cannot be resubmitted.",
        )

    route = route_agent.get_route(quote["route_id"])
    if route is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Route {quote['route_id']} is no longer available.",
        )
    cargo_classification = _resolve_quote_cargo(
        QuoteRequest(
            route_id=quote["route_id"],
            cargo_type=quote["cargo_type"],
            cargo_source=quote.get("cargo_source", "catalog"),
            cargo_verification_id=quote.get("cargo_verification_id"),
            containers=quote["containers"],
        ),
    )
    current_pricing = quotation_service.price_route(
        route_id=route["route_id"],
        base_freight=route["base_freight_usd"],
        containers=quote["containers"],
    )
    if current_pricing["status"] != "success":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=current_pricing.get(
                "message",
                "Pricing is unavailable for this route.",
            ),
        )
    current_weather = weather_agent.assess_weather(route["route_id"])
    new_quote_id = create_quotation(
        user_id=user["id"],
        customer_name=quote["customer_name"],
        route_id=route["route_id"],
        **cargo_classification,
        containers=quote["containers"],
        hs_code=quote.get("hs_code"),
        pricing_snapshot=current_pricing,
        weather_snapshot=current_weather,
    )
    mark_quotation_resubmitted(quote_id)
    new_quote = next(
        item
        for item in list_quotations(user["id"])
        if item["id"] == new_quote_id
    )
    old_quote = next(
        item
        for item in list_quotations(user["id"])
        if item["id"] == quote_id
    )
    _notify_admins(
        "quotation",
        f"Quotation resubmitted · Q-{new_quote_id:04d}",
        f"{route['origin']} → {route['destination']} · "
        f"{quote['cargo_type']} · {quote['containers']} containers.",
    )
    return {
        "message": "Quotation resubmitted with the latest price and weather.",
        "old_quotation": _quote_response(
            old_quote,
            current_pricing,
            include_pricing_details=False,
        ),
        "quotation": _quote_response(
            new_quote,
            current_pricing,
            include_pricing_details=False,
        ),
    }


@app.patch("/api/admin/quotations/{quote_id}/shipment-status")
def admin_update_shipment_status(
    quote_id: int,
    payload: UpdateShipmentStatusRequest,
    _user: dict = Depends(get_current_admin),
):
    valid_statuses = (
        "Not booked",
        "Booked",
        "Departed origin",
        "In transit",
        "Arrived at destination port",
        "Delivered",
    )
    raw_status = payload.status.strip()
    match = next(
        (value for value in valid_statuses if value.lower() == raw_status.lower()),
        None,
    )
    if match is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Shipment status must be one of: {', '.join(valid_statuses)}",
        )

    previous_quote = next(
        (quote for quote in list_quotations() if quote["id"] == quote_id),
        None,
    )
    if previous_quote is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Quotation not found.",
        )
    if match == "Booked" and previous_quote["status"].upper() != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Approve and confirm the latest quotation before booking.",
        )

    status_order = {value: index for index, value in enumerate(valid_statuses)}
    previous_shipment_status = previous_quote["shipment_status"]
    if status_order[match] < status_order.get(previous_shipment_status, 0):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Shipment status cannot move backwards; booked quotations stay locked.",
        )
    if match == "Booked" and _is_prebooking_quote(previous_quote):
        route = route_agent.get_route(previous_quote["route_id"])
        if route is None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Route {previous_quote['route_id']} is no longer available.",
            )
        current_pricing = quotation_service.price_route(
            route_id=route["route_id"],
            base_freight=route["base_freight_usd"],
            containers=previous_quote["containers"],
        )
        if current_pricing["status"] != "success":
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=current_pricing.get(
                    "message",
                    "Pricing is unavailable for this route.",
                ),
            )
        changes = _revise_quote_for_live_change(
            previous_quote,
            current_pricing,
            weather_agent.assess_weather(route["route_id"]),
        )
        if any(changes.values()):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=(
                    "Price or weather changed. The customer must review and "
                    "resubmit the updated quotation before booking."
                ),
            )

    success = update_shipment_status(
        quote_id,
        match,
        previous_shipment_status,
    )
    if not success:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Shipment status changed concurrently. Refresh and try again.",
        )

    updated_quote = next((q for q in list_quotations() if q["id"] == quote_id), None)
    if updated_quote is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Quotation was updated but could not be reloaded.",
        )
    if previous_quote and previous_quote["shipment_status"] != match:
        _notify_users(
            [previous_quote["created_by"]],
            "shipment",
            f"Shipment update · Q-{quote_id:04d}",
            f"New status: {match}.",
        )
    return {
        "message": f"Shipment status updated to {match}",
        "quotation": _quote_response(
            updated_quote,
            None,
            include_pricing_details=True,
        ),
    }


@app.post("/api/quotations/generate")
def generate_quotation(
    request: QuotationRequest,
    user: dict = Depends(get_current_user),
):
    result = quotation_service.generate_quotation(
        origin=request.origin,
        destination=request.destination,
        cargo_type=request.cargo_type,
        containers=request.containers,
    )
    if user["role"] == "admin" or result["status"] != "success":
        if result["status"] == "success":
            result["weather"] = weather_agent.assess_weather(
                result["route"]["recommended_route"]
            )
        return result

    margin = dict(result["margin"])
    margin.pop("profit_per_container_usd", None)
    quotation = dict(result["quotation"])
    quotation.pop("total_profit_usd", None)

    return {
        "status": "success",
        "shipment": result["shipment"],
        "route": result["route"],
        "weather": weather_agent.assess_weather(
            result["route"]["recommended_route"]
        ),
        "pricing": result["pricing"],
        "margin": margin,
        "quotation": quotation,
        "selling_price_per_container_usd": (
            result["margin"]["selling_price_per_container_usd"]
        ),
        "total_quotation_usd": result["quotation"]["total_quotation_usd"],
        "alternatives": result["alternatives"],
        "message": result["message"],
    }


@app.get("/api/weather/{route_id}")
def assess_weather(route_id: str):
    return weather_agent.assess_weather(route_id=route_id)

@app.get("/api/quotations/{quote_id}/customs-documents")
def customer_customs_documents(
    quote_id: int,
    user: dict = Depends(get_current_user),
):
    quote = next(
        (item for item in list_quotations(user["id"]) if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")
    return {
        "documents": list_customs_documents(
            quotation_id=quote_id,
            user_id=user["id"],
        )
    }


@app.post("/api/quotations/{quote_id}/customs-documents", status_code=201)
async def upload_customs_document(
    quote_id: int,
    request: Request,
    user: dict = Depends(get_current_user),
):
    if user["role"] not in {"user", "admin"}:
        raise HTTPException(
            status_code=403,
            detail="Only customers and administrators can upload customs documents.",
        )
    quotation_list = (
        list_quotations()
        if user["role"] == "admin"
        else list_quotations(user["id"])
    )
    quote = next(
        (item for item in quotation_list if item["id"] == quote_id),
        None,
    )
    if quote is None:
        raise HTTPException(status_code=404, detail="Quotation not found.")

    document_type = request.headers.get("x-document-type", "").strip()
    if document_type not in CUSTOMS_DOCUMENT_TYPES:
        raise HTTPException(
            status_code=422,
            detail="Select a valid customs document type.",
        )
    raw_filename = unquote(request.headers.get("x-file-name", "").strip())
    filename = raw_filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    if not filename or len(filename) > 180 or "\x00" in filename:
        raise HTTPException(status_code=422, detail="Provide a valid file name.")
    extension = Path(filename).suffix.lower()
    allowed_format = CUSTOMS_DOCUMENT_FORMATS.get(extension)
    if allowed_format is None:
        raise HTTPException(
            status_code=415,
            detail="Upload a PDF, PNG, or JPEG document.",
        )
    expected_content_type, signature_check = allowed_format
    content_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
    if content_type != expected_content_type:
        raise HTTPException(
            status_code=415,
            detail="The file extension and content type do not match.",
        )

    declared_size = request.headers.get("content-length")
    if declared_size:
        try:
            if int(declared_size) > CUSTOMS_DOCUMENT_MAX_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Documents must be 10 MB or smaller.",
                )
        except ValueError as error:
            raise HTTPException(
                status_code=400,
                detail="Invalid content length.",
            ) from error

    CUSTOMS_DOCUMENT_STORAGE.mkdir(parents=True, exist_ok=True)
    storage_key = f"{uuid4().hex}{extension}"
    temporary_path = CUSTOMS_DOCUMENT_STORAGE / f".{storage_key}.part"
    stored_path = CUSTOMS_DOCUMENT_STORAGE / storage_key
    total_size = 0
    signature = bytearray()
    try:
        with temporary_path.open("xb") as document_file:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total_size += len(chunk)
                if total_size > CUSTOMS_DOCUMENT_MAX_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail="Documents must be 10 MB or smaller.",
                    )
                if len(signature) < 16:
                    signature.extend(chunk[: 16 - len(signature)])
                document_file.write(chunk)
        if total_size == 0:
            raise HTTPException(status_code=400, detail="The uploaded file is empty.")
        if not signature_check(bytes(signature)):
            raise HTTPException(
                status_code=415,
                detail="The file content does not match a supported document format.",
            )
        os.replace(temporary_path, stored_path)
        document_id = create_customs_document(
            quote_id,
            quote["created_by"],
            document_type,
            filename,
            storage_key,
            expected_content_type,
            total_size,
        )
        if document_id is None:
            stored_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=409,
                detail="This document is already awaiting review or has been approved.",
            )
    except Exception:
        temporary_path.unlink(missing_ok=True)
        stored_path.unlink(missing_ok=True)
        raise

    if user["role"] == "admin":
        _notify_users(
            [quote["created_by"]],
            "customs_document",
            f"Document added · Q-{quote_id:04d}",
            f"Your administrator added {document_type} to your quotation.",
        )
    else:
        _notify_admins(
            "customs_document",
            f"Customs document uploaded · Q-{quote_id:04d}",
            f"{quote['customer_name']} uploaded {document_type} for administrator review.",
        )
    documents = list_customs_documents(
        quotation_id=quote_id,
        user_id=quote["created_by"],
    )
    uploaded = next(item for item in documents if item["id"] == document_id)
    return {"document": uploaded}


@app.get("/api/admin/customs-documents")
def admin_customs_documents(
    quotation_id: int | None = None,
    _user: dict = Depends(get_current_admin),
):
    return {"documents": list_customs_documents(quotation_id=quotation_id)}


@app.get("/api/customs-documents/{document_id}/download")
def download_customs_document(
    document_id: int,
    user: dict = Depends(get_current_user),
):
    document = get_customs_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    if user["role"] != "admin" and document["user_id"] != user["id"]:
        raise HTTPException(status_code=404, detail="Document not found.")

    file_path = (CUSTOMS_DOCUMENT_STORAGE / document["storage_key"]).resolve()
    if file_path.parent != CUSTOMS_DOCUMENT_STORAGE.resolve() or not file_path.is_file():
        raise HTTPException(status_code=404, detail="Document file not found.")
    return FileResponse(
        file_path,
        media_type=document["content_type"],
        filename=document["original_filename"],
        headers={
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.patch("/api/admin/customs-documents/{document_id}/review")
def admin_review_customs_document(
    document_id: int,
    payload: CustomsDocumentReviewRequest,
    admin: dict = Depends(get_current_admin),
):
    document = get_customs_document(document_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Document not found.")
    if payload.status == "REJECTED" and not payload.comment.strip():
        raise HTTPException(
            status_code=422,
            detail="Add a reason when rejecting a document.",
        )
    success = review_customs_document(
        document_id,
        admin["id"],
        payload.status,
        payload.comment.strip(),
    )
    if not success:
        raise HTTPException(
            status_code=409,
            detail="This document has already been reviewed.",
        )

    status_label = "approved" if payload.status == "APPROVED" else "rejected"
    _notify_users(
        [document["user_id"]],
        "customs_document",
        f"Customs document {status_label} · Q-{document['quotation_id']:04d}",
        (
            f"{document['document_type']} was {status_label}."
            + (f" Admin note: {payload.comment.strip()}" if payload.comment.strip() else "")
        ),
    )
    return {
        "message": f"Document {status_label}.",
        "document": next(
            item
            for item in list_customs_documents(
                quotation_id=document["quotation_id"],
                user_id=document["user_id"],
            )
            if item["id"] == document_id
        ),
        "history": list_customs_document_reviews(document_id),
    }
