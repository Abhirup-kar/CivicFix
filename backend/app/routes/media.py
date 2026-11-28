"""Authorised private and approved public media delivery route."""

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.security import verify_media_token
from app.db.session import get_db
from app.models.entities import Issue, Media, User
from app.services.auth import STAFF_ROLES, assert_staff_issue_access, assert_uuid, get_optional_user
from app.services.storage import get_storage_adapter

router = APIRouter(prefix="/api/v1", tags=["media"])


@router.get("/media/{media_id}")
def get_media(
    media_id: str,
    variant: str = Query(default="full", pattern="^(full|thumb)$"),
    token: str | None = Query(default=None),
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Serve sanitized or approved/redacted media only when authorization checks pass."""
    mid = assert_uuid(media_id, "media_id")
    media = db.scalar(select(Media).where(Media.id == mid))
    if media is None:
        raise AppError(404, "MEDIA_NOT_FOUND", "Media not found.")

    issue = db.scalar(select(Issue).where(Issue.id == media.issue_id))
    if issue is None:
        raise AppError(404, "MEDIA_NOT_FOUND", "Media not found.")

    is_public_approved = (
        issue.visibility == "public"
        and media.review_state in {"approved", "redacted"}
    )

    authorized = False
    token_subject: str | None = None
    if token:
        claims = verify_media_token(token, settings.media_signing_secret)
        if claims is None or claims.get("mid") != str(media.id):
            raise AppError(401, "INVALID_MEDIA_TOKEN", "Invalid or expired media token.")
        if claims.get("var") != variant:
            raise AppError(403, "MEDIA_VARIANT_MISMATCH", "Media variant mismatch.")
        token_subject = str(claims.get("sub", ""))
        if token_subject == "public" and is_public_approved:
            authorized = True
        elif token_subject and token_subject != "public":
            token_user = db.scalar(
                select(User).where(User.auth_subject == token_subject, User.active.is_(True))
            )
            if token_user is not None:
                user = token_user

    if not authorized and user is not None:
        if user.tenant_id != issue.tenant_id:
            raise AppError(404, "MEDIA_NOT_FOUND", "Media not found.")
        if user.id == issue.reporter_id and media.review_state != "rejected":
            authorized = True
        elif user.role in STAFF_ROLES:
            assert_staff_issue_access(user, issue)
            authorized = True
        elif is_public_approved:
            authorized = True

    if not authorized and is_public_approved and token_subject == "public":
        authorized = True

    if not authorized:
        raise AppError(404, "MEDIA_NOT_FOUND", "Media not found.")

    if media.review_state == "rejected" and (user is None or user.role not in STAFF_ROLES):
        raise AppError(404, "MEDIA_NOT_FOUND", "Media not found.")

    key = media.thumb_key if (variant == "thumb" and media.thumb_key) else media.object_key
    storage = get_storage_adapter(settings)
    data = storage.get_bytes(key)

    cache_control = (
        "public, max-age=300" if is_public_approved else "private, no-store"
    )
    return Response(
        content=data,
        media_type=media.content_type,
        headers={
            "Cache-Control": cache_control,
            "X-Content-Type-Options": "nosniff",
        },
    )
