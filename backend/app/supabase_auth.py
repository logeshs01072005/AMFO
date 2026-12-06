import json
import os
import secrets
from urllib import error as urllib_error
from urllib import parse, request


class SupabaseAuthError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class SupabaseUnavailableError(Exception):
    pass


def is_configured() -> bool:
    return all(
        os.environ.get(key, "").strip()
        for key in (
            "SUPABASE_URL",
            "SUPABASE_ANON_KEY",
            "SUPABASE_SERVICE_ROLE_KEY",
        )
    )


def _request(path: str, method: str, payload: dict | None = None, token: str | None = None, admin: bool = False):
    base_url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    anon_key = os.environ.get("SUPABASE_ANON_KEY", "").strip()
    service_key = os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not base_url or not anon_key or (admin and not service_key):
        raise SupabaseUnavailableError("Supabase authentication is not configured.")

    api_key = service_key if admin else anon_key
    headers = {
        "apikey": api_key,
        "Authorization": f"Bearer {token or api_key}",
        "Content-Type": "application/json",
    }
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    http_request = request.Request(
        f"{base_url}/auth/v1/{path.lstrip('/')}",
        data=data,
        headers=headers,
        method=method,
    )
    try:
        with request.urlopen(http_request, timeout=15) as response:
            response_body = response.read()
    except urllib_error.HTTPError as error:
        try:
            error_body = json.loads(error.read().decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            error_body = {}
        message = (
            error_body.get("msg")
            or error_body.get("message")
            or error_body.get("error_description")
            or error_body.get("error")
            or "Supabase authentication request failed."
        )
        raise SupabaseAuthError(error.code, str(message)) from error
    except urllib_error.URLError as error:
        raise SupabaseUnavailableError(
            f"Could not connect to Supabase: {error.reason}"
        ) from error

    if not response_body:
        return {}
    try:
        return json.loads(response_body.decode("utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise SupabaseUnavailableError(
            "Supabase returned an invalid response."
        ) from error


def sign_in(email: str, password: str):
    return _request(
        "token?grant_type=password",
        "POST",
        {"email": email.strip().lower(), "password": password},
    )


def find_user(email: str):
    normalized_email = email.strip().lower()
    page = 1
    while True:
        result = _request(
            f"admin/users?page={page}&per_page=1000",
            "GET",
            admin=True,
        )
        users = result.get("users", [])
        for user in users:
            if user.get("email", "").strip().lower() == normalized_email:
                return user
        if len(users) < 1000:
            return None
        page += 1


def create_user(email: str, password: str, full_name: str = ""):
    return _request(
        "admin/users",
        "POST",
        {
            "email": email.strip().lower(),
            "password": password,
            "email_confirm": True,
            "user_metadata": {"full_name": full_name},
        },
        admin=True,
    )


def ensure_user(email: str, password: str | None = None, full_name: str = ""):
    user = find_user(email)
    if user is not None:
        return user, False
    return create_user(
        email,
        password or secrets.token_urlsafe(32),
        full_name,
    ), True


def delete_user(user_id: str):
    return _request(f"admin/users/{parse.quote(user_id, safe='')}", "DELETE", admin=True)


def set_user_password(user_id: str, password: str):
    return _request(
        f"admin/users/{parse.quote(user_id, safe='')}",
        "PUT",
        {"password": password},
        admin=True,
    )


def send_recovery_email(email: str):
    return _request("recover", "POST", {"email": email.strip().lower()})


def verify_recovery_otp(email: str, otp: str):
    return _request(
        "verify",
        "POST",
        {
            "email": email.strip().lower(),
            "token": otp,
            "type": "recovery",
        },
    )


def update_password(access_token: str, password: str):
    return _request(
        "user",
        "PUT",
        {"password": password},
        token=access_token,
    )
