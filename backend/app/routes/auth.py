"""Authentication, demo persona login, and notification inbox routes."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models.entities import Department, Notification, NotificationPreference, Tenant, User
from app.schemas.contracts import (
    AuthUserOut,
    DemoAccountOut,
    DevLoginRequest,
    DevLoginResponse,
    NotificationOut,
    NotificationPreferenceIn,
)
from app.services.auth import assert_uuid, get_current_user, issue_dev_token

router = APIRouter(prefix="/api/v1", tags=["auth"])


def _user_out(db: Session, user: User) -> AuthUserOut:
    tenant = db.scalar(select(Tenant).where(Tenant.id == user.tenant_id))
    assert tenant is not None
    return AuthUserOut(
        id=user.id,
        auth_subject=user.auth_subject,
        display_name=user.display_name,
        role=user.role,
        tenant_id=user.tenant_id,
        tenant_slug=tenant.slug,
        tenant_name=tenant.name,
        department_id=user.department_id,
        mfa_verified=user.mfa_verified,
    )


@router.get("/auth/demo-accounts", response_model=list[DemoAccountOut])
def list_demo_accounts(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> list[DemoAccountOut]:
    """List seeded local pilot personas when AUTH_MODE=dev_local."""
    if settings.auth_mode != "dev_local":
        raise AppError(404, "NOT_FOUND", "Endpoint disabled outside dev_local mode.")
    users = db.scalars(select(User).where(User.active.is_(True)).order_by(User.email)).all()
    tenants = {t.id: t for t in db.scalars(select(Tenant)).all()}
    depts = {d.id: d for d in db.scalars(select(Department)).all()}
    return [
        DemoAccountOut(
            auth_subject=u.auth_subject,
            display_name=u.display_name,
            email=u.email,
            role=u.role,
            tenant_slug=tenants[u.tenant_id].slug if u.tenant_id in tenants else "unknown",
            department_code=depts[u.department_id].code if u.department_id in depts else None,
            mfa_verified=u.mfa_verified,
        )
        for u in users
    ]


@router.post("/auth/dev-login", response_model=DevLoginResponse)
def dev_login(
    body: DevLoginRequest,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> DevLoginResponse:
    """Issue short-lived dev JWT for a seeded persona in dev_local mode."""
    if settings.auth_mode != "dev_local":
        raise AppError(404, "NOT_FOUND", "Dev login is disabled in OIDC mode.")
    user = db.scalar(
        select(User).where(User.auth_subject == body.auth_subject, User.active.is_(True))
    )
    if user is None:
        raise AppError(401, "INVALID_CREDENTIALS", "Unknown or inactive account.")
    token = issue_dev_token(user, settings)
    return DevLoginResponse(access_token=token, user=_user_out(db, user))


@router.get("/auth/me", response_model=AuthUserOut)
def get_me(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> AuthUserOut:
    """Return currently authenticated user profile and tenant context."""
    return _user_out(db, user)


@router.get("/me/notifications", response_model=list[NotificationOut])
def get_my_notifications(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[NotificationOut]:
    """Return current user's privacy-safe in-app notification inbox."""
    rows = db.scalars(
        select(Notification)
        .where(
            Notification.user_id == user.id,
            Notification.tenant_id == user.tenant_id,
            Notification.channel == "in_app",
        )
        .order_by(Notification.created_at.desc())
        .limit(50)
    ).all()
    return [
        NotificationOut(
            id=n.id,
            issue_id=n.issue_id,
            title=n.title,
            body=n.body,
            channel=n.channel,
            read_at=n.read_at,
            created_at=n.created_at,
        )
        for n in rows
    ]


@router.post("/me/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    nid = assert_uuid(notification_id, "notification_id")
    notif = db.scalar(
        select(Notification).where(
            Notification.id == nid, Notification.user_id == user.id
        )
    )
    if notif is None:
        raise AppError(404, "NOTIFICATION_NOT_FOUND", "Notification not found.")
    if notif.read_at is None:
        notif.read_at = datetime.now(timezone.utc)
        db.commit()
    return {"status": "read"}


@router.get("/me/notification-preferences", response_model=NotificationPreferenceIn)
def get_notification_preferences(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationPreferenceIn:
    pref = db.scalar(
        select(NotificationPreference).where(NotificationPreference.user_id == user.id)
    )
    if pref is None:
        return NotificationPreferenceIn()
    return NotificationPreferenceIn(
        in_app_enabled=pref.in_app_enabled,
        push_enabled=pref.push_enabled,
        email_enabled=pref.email_enabled,
        push_token=pref.push_token,
    )


@router.put("/me/notification-preferences", response_model=NotificationPreferenceIn)
def update_notification_preferences(
    body: NotificationPreferenceIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationPreferenceIn:
    pref = db.scalar(
        select(NotificationPreference).where(NotificationPreference.user_id == user.id)
    )
    now = datetime.now(timezone.utc)
    if pref is None:
        pref = NotificationPreference(user_id=user.id, updated_at=now)
        db.add(pref)
    pref.in_app_enabled = body.in_app_enabled
    pref.push_enabled = body.push_enabled
    pref.email_enabled = body.email_enabled
    pref.push_token = body.push_token if body.push_enabled else None
    pref.updated_at = now
    db.commit()
    return body
