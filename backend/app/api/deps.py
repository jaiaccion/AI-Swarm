"""Auth helpers: JWT issue/verify, current-user dependency, error mapping."""
import hmac
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings

ROLES = ["admin", "interviewer", "approver"]
bearer = HTTPBearer(auto_error=False)


def make_token(username: str) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.jwt_expire_minutes)
    return jwt.encode({"sub": username, "exp": exp}, settings.jwt_secret, algorithm="HS256")


def decode_token(token: str) -> dict | None:
    try:
        sub = jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])["sub"]
    except Exception:  # noqa: BLE001
        return None
    return {"username": sub, "roles": ROLES}


def check_credentials(username: str, password: str) -> bool:
    return hmac.compare_digest(username.encode(), settings.admin_username.encode()) and \
        hmac.compare_digest(password.encode(), settings.admin_password.encode())


async def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> dict:
    user = decode_token(creds.credentials) if creds else None
    if not user:
        raise HTTPException(401, "Not authenticated")
    return user


def ws_user(token: str | None) -> dict | None:
    return decode_token(token) if token else None


def http_error(exc: Exception) -> HTTPException:
    """Map domain exceptions to HTTP errors."""
    if isinstance(exc, LookupError):
        return HTTPException(404, str(exc).strip("'\""))
    code = getattr(exc, "status_code", 400 if isinstance(exc, ValueError) else 500)
    return HTTPException(code, str(exc))
