"""Authentication (OIDC / local dev JWT) and server-side RBAC + tenant enforcement."""

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from typing import Callable
import uuid

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from jwt import PyJWKClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models.entities import Issue, User

STAFF_ROLES = {"moderator", "department_staff", "admin"}
_bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache(maxsize=4)
def _jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url)


def issue_dev_token(
    user: User, settings: Settings | None = None, ttl_minutes: int = 480
) -> str:
    """Mint an HS256 JWT for local pilot development (dev_local auth_mode only)."""
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user.auth_subject,
        "role": user.role,
        "tenant_id": str(user.tenant_id),
        "mfa": bool(user.mfa_verified),
        "iss": cfg.oidc_issuer,
        "aud": cfg.oidc_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=ttl_minutes)).timestamp()),
    }
    return jwt.encode(payload, cfg.jwt_secret, algorithm="HS256")


def decode_bearer_token(token: str, settings: Settings) -> dict:
    """Validate JWT signature, issuer, audience, and expiry according to auth_mode."""
    try:
        if settings.auth_mode == "dev_local":
            return jwt.decode(
                token,
                settings.jwt_secret,
                algorithms=["HS256"],
                audience=settings.oidc_audience,
                issuer=settings.oidc_issuer,
            )
        if settings.auth_mode == "oidc":
            if not settings.oidc_jwks_url:
                raise AppError(
                    500, "AUTH_MISCONFIGURED", "OIDC JWKS URL is not configured."
                )
            signing_key = _jwks_client(settings.oidc_jwks_url).get_signing_key_from_jwt(
                token
            )
            return jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256", "ES256"],
                audience=settings.oidc_audience,
                issuer=settings.oidc_issuer,
            )
        raise AppError(500, "AUTH_MISCONFIGURED", "Unsupported authentication mode.")
    except AppError:
        raise
    except jwt.ExpiredSignatureError as exc:
        raise AppError(401, "TOKEN_EXPIRED", "Authentication token has expired.") from exc
    except jwt.InvalidTokenError as exc:
        raise AppError(401, "INVALID_TOKEN", "Invalid authentication credentials.") from exc


def _resolve_user_from_claims(db: Session, claims: dict) -> User:
    subject = claims.get("sub")
    if not subject or not isinstance(subject, str):
        raise AppError(401, "INVALID_TOKEN", "Token subject is missing.")

    user = db.scalar(select(User).where(User.auth_subject == subject))
    if user is None or not user.active:
        raise AppError(401, "INVALID_USER", "Account not found or inactive.")

    token_tenant = claims.get("tenant_id")
    if token_tenant and str(user.tenant_id) != str(token_tenant):
        raise AppError(403, "TENANT_MISMATCH", "Token tenant mismatch.")

    if user.role in STAFF_ROLES:
        amr = claims.get("amr") or []
        token_mfa = bool(claims.get("mfa")) or (
            isinstance(amr, list) and "mfa" in amr
        )
        if not user.mfa_verified or not token_mfa:
            raise AppError(
                403,
                "MFA_REQUIRED",
                "Multi-factor authentication is required for staff operations.",
            )

    return user


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User:
    """Require valid Bearer JWT and return active authenticated User."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(401, "UNAUTHORIZED", "Authentication required.")
    claims = decode_bearer_token(credentials.credentials, settings)
    user = _resolve_user_from_claims(db, claims)
    request.state.auth_subject = user.auth_subject
    return user


def get_optional_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> User | None:
    """Return authenticated User when Bearer header is provided, else None."""
    if credentials is None:
        return None
    if credentials.scheme.lower() != "bearer":
        raise AppError(401, "UNAUTHORIZED", "Invalid authentication scheme.")
    claims = decode_bearer_token(credentials.credentials, settings)
    return _resolve_user_from_claims(db, claims)


def require_roles(*allowed_roles: str) -> Callable[[User], User]:
    """Dependency factory enforcing server-side RBAC roles."""

    def _checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed_roles:
            raise AppError(
                403,
                "FORBIDDEN",
                "You do not have permission to perform this action.",
            )
        return user

    return _checker


def assert_staff_issue_access(user: User, issue: Issue) -> None:
    """Enforce tenant and department boundaries for staff operations."""
    if issue.tenant_id != user.tenant_id:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    if user.role in {"moderator", "admin"}:
        return
    if user.role == "department_staff":
        if (
            issue.department_id == user.department_id
            or issue.assignee_id == user.id
        ):
            return
        raise AppError(
            403,
            "DEPARTMENT_FORBIDDEN",
            "Issue is outside your assigned department scope.",
        )
    raise AppError(403, "FORBIDDEN", "Staff role required.")


def assert_uuid(raw_id: str, label: str = "id") -> uuid.UUID:
    """Parse UUID safely, raising 422 on invalid format."""
    try:
        return uuid.UUID(str(raw_id))
    except ValueError as exc:
        raise AppError(422, "INVALID_UUID", f"Invalid {label} format.") from exc
