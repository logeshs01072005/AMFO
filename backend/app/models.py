from typing import Literal

from pydantic import BaseModel, EmailStr, Field


Pronouns = Literal["", "He/Him", "She/Her", "They/Them", "Prefer not to say"]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=1024)
    captcha_challenge_id: str = Field(min_length=20, max_length=100)
    captcha_answer: str = Field(min_length=1, max_length=10)


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetOtpRequest(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")
    new_password: str = Field(min_length=8, max_length=128)


class PasswordResetOtpVerificationRequest(BaseModel):
    email: EmailStr
    otp: str = Field(min_length=6, max_length=6, pattern=r"^[0-9]{6}$")


class AccountRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    pronouns: Pronouns = ""
    organization: str = Field(default="", max_length=120)
    email: EmailStr
    phone: str = Field(default="", max_length=30)
    country: str = Field(default="", max_length=80)
    state: str = Field(default="", max_length=80)
    address: str = Field(default="", max_length=240)
    pincode: str = Field(default="", max_length=20)
    password: str = Field(min_length=12, max_length=128)
    captcha_challenge_id: str = Field(min_length=20, max_length=100)
    captcha_answer: str = Field(min_length=1, max_length=10)


class ProfileUpdateRequest(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=100)
    pronouns: Pronouns | None = None
    organization: str | None = Field(default=None, max_length=120)
    designation: str | None = Field(default=None, max_length=100)
    phone: str | None = Field(default=None, max_length=30)
    country: str | None = Field(default=None, max_length=80)
    state: str | None = Field(default=None, max_length=80)
    address: str | None = Field(default=None, max_length=240)
    pincode: str | None = Field(default=None, max_length=20)


class StakeholderFeedbackRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=1, max_length=2000)


class QuotationFeedbackRequest(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=1, max_length=2000)


class QuoteRequest(BaseModel):
    route_id: str = Field(min_length=1, max_length=20)
    cargo_type: str = Field(min_length=1, max_length=100)
    cargo_source: Literal["catalog", "manual"] = "catalog"
    cargo_verification_id: int | None = Field(default=None, gt=0)
    containers: int = Field(ge=1, le=500)
    hs_code: str | None = Field(
        default=None,
        min_length=6,
        max_length=10,
        pattern=r"^[0-9]{6,10}$",
    )
    customer_name: str | None = Field(default=None, max_length=120)
    customer_user_id: int | None = Field(default=None, gt=0)


class RouteRequest(BaseModel):
    origin: str
    destination: str
    cargo_type: str = Field(min_length=1, max_length=100)
    containers: int = Field(ge=1, le=500)


class QuotationRequest(BaseModel):
    origin: str
    destination: str
    cargo_type: str
    containers: int


class RouteInput(BaseModel):
    origin: str = Field(min_length=1, max_length=120)
    destination: str = Field(min_length=1, max_length=120)
    distance_nm: int = Field(ge=1, le=1_000_000)
    transit_days: int = Field(ge=1, le=1_000)
    transshipments: int = Field(ge=0, le=50)
    route_type: str = Field(min_length=1, max_length=80)
    base_freight_usd: float = Field(gt=0, le=1_000_000_000)


class CreateRouteRequest(RouteInput):
    route_id: str = Field(min_length=1, max_length=20)


class PricingInput(BaseModel):
    route_id: str = Field(
        min_length=1,
        max_length=20,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    fuel_surcharge_usd: float = Field(ge=0, le=1_000_000_000)
    port_charge_usd: float = Field(ge=0, le=1_000_000_000)
    demand_factor: float = Field(gt=0, le=100)
    risk_surcharge_usd: float = Field(ge=0, le=1_000_000_000)
    target_margin_percent: float = Field(ge=0, lt=100)


class CreatePricingRequest(PricingInput):
    pricing_id: str = Field(
        min_length=1,
        max_length=20,
        pattern=r"^[A-Za-z0-9_-]+$",
    )


class WeatherInput(BaseModel):
    route_id: str = Field(
        min_length=1,
        max_length=20,
        pattern=r"^[A-Za-z0-9_-]+$",
    )
    region: str = Field(min_length=1, max_length=120)
    wind_speed_knots: float = Field(ge=0, le=1_000_000)
    wave_height_m: float = Field(ge=0, le=1_000)
    visibility_km: float = Field(ge=0, le=1_000)
    storm_probability: float = Field(ge=0, le=100)
    weather_condition: str = Field(min_length=1, max_length=80)


class CreateWeatherRequest(WeatherInput):
    weather_id: str = Field(
        min_length=1,
        max_length=20,
        pattern=r"^[A-Za-z0-9_-]+$",
    )


class UpdateQuoteStatusRequest(BaseModel):
    status: str = Field(min_length=1, max_length=50)
    admin_comment: str | None = Field(default=None, max_length=1000)


class CustomsStatusUpdateRequest(BaseModel):
    status: Literal["VALID", "WARNING", "RESTRICTED"]
    comment: str = Field(default="", max_length=1000)


class RevisionOption(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    route_id: str | None = Field(default=None, max_length=20)
    date: str | None = Field(default=None, max_length=40)
    line_items: dict | None = None


class RequestRevisionRequest(BaseModel):
    change_reason: Literal["PRICE_UPDATE", "WEATHER_ALERT", "ROUTE_CHANGE", "OTHER"]
    admin_note: str = Field(min_length=1, max_length=2000)
    line_items: dict | None = None
    alternative_options: list[RevisionOption] = Field(default_factory=list)
    expires_hours: int = Field(default=24, ge=1, le=168)


class QuotationResponseRequest(BaseModel):
    action: Literal["ACCEPT", "SELECT_ALTERNATIVE", "CANCEL"]
    alternative_index: int | None = Field(default=None, ge=0)
    route_id: str | None = Field(default=None, min_length=1, max_length=20)
    cargo_type: str | None = Field(default=None, min_length=1, max_length=100)
    containers: int | None = Field(default=None, ge=1, le=500)


class UpdateShipmentStatusRequest(BaseModel):
    status: str = Field(min_length=1, max_length=60)


class CustomsDocumentReviewRequest(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    comment: str = Field(default="", max_length=1000)


class CargoVerificationCreateRequest(BaseModel):
    cargo_name: str = Field(min_length=1, max_length=100)
    details: str = Field(default="", max_length=2000)
    customer_user_id: int | None = Field(default=None, gt=0)


class CargoVerificationResubmissionRequest(BaseModel):
    cargo_name: str = Field(min_length=1, max_length=100)
    details: str = Field(min_length=1, max_length=2000)


class CargoVerificationReviewRequest(BaseModel):
    action: Literal["APPROVE", "REQUEST_MORE_INFORMATION", "REJECT"]
    classification_status: Literal["ALLOWED", "RESTRICTED"] | None = None
    restriction_type: str | None = Field(default=None, max_length=120)
    reason: str | None = Field(default=None, max_length=2000)
    comment: str = Field(default="", max_length=2000)
