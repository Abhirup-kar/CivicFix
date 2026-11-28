"""Citizen issue creation service with validation, idempotency, ward routing, and private media."""

from datetime import datetime, timezone
import hashlib
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import AppError
from app.models.entities import (
    Department,
    IdempotencyKey,
    Issue,
    IssueEvent,
    Media,
    User,
)
from app.services.media import sanitize_image
from app.services.spatial import (
    match_ward_for_point,
    validate_category,
    validate_coordinates,
)
from app.services.storage import StorageAdapter


def _compute_request_hash(
    category: str,
    description: str,
    lat: float,
    lon: float,
    photo_sha256: str | None,
) -> str:
    canonical = f"{category}|{description.strip()}|{lat:.6f}|{lon:.6f}|{photo_sha256 or 'none'}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _next_reference_code(db: Session) -> str:
    count = db.scalar(select(func.count(Issue.id))) or 0
    candidate_num = 1001 + int(count)
    for offset in range(25):
        code = f"CF-{candidate_num + offset}"
        exists = db.scalar(select(Issue.id).where(Issue.reference_code == code))
        if exists is None:
            return code
    return f"CF-{uuid.uuid4().hex[:6].upper()}"


def _resolve_default_department(
    db: Session, tenant_id: uuid.UUID, category: str
) -> Department | None:
    depts = db.scalars(
        select(Department).where(
            Department.tenant_id == tenant_id, Department.active.is_(True)
        )
    ).all()
    for dept in depts:
        if category in (dept.default_categories or []):
            return dept
    return depts[0] if depts else None


def create_citizen_report(
    db: Session,
    storage: StorageAdapter,
    settings: Settings,
    user: User,
    idempotency_key: str,
    category: str,
    description: str,
    lat: float,
    lon: float,
    raw_photo_bytes: bytes | None = None,
    gps_accuracy_m: float | None = None,
    landmark: str | None = None,
    pole_number: str | None = None,
    observed_at: datetime | None = None,
    public_consent: bool = True,
    original_language: str = "en",
    ai_suggestion: dict | None = None,
) -> Issue:
    """Validate input & photo, enforce idempotency, route ward/department, and store private record."""
    if not idempotency_key or not idempotency_key.strip():
        raise AppError(422, "MISSING_IDEMPOTENCY_KEY", "Idempotency-Key header is required.")
    clean_key = idempotency_key.strip()[:128]

    clean_category = validate_category(category)
    clean_lat, clean_lon = validate_coordinates(lat, lon)
    clean_desc = description.strip()
    if not clean_desc:
        raise AppError(422, "INVALID_DESCRIPTION", "Description cannot be empty.")
    if len(clean_desc) > 1000:
        raise AppError(422, "INVALID_DESCRIPTION", "Description exceeds 1000 characters.")

    # Decode and strip EXIF/GPS BEFORE saving anything to storage or DB
    sanitized = None
    if raw_photo_bytes is not None:
        sanitized = sanitize_image(
            raw_photo_bytes,
            max_bytes=settings.max_upload_bytes,
            max_pixels=settings.max_image_pixels,
        )

    req_hash = _compute_request_hash(
        clean_category,
        clean_desc,
        clean_lat,
        clean_lon,
        sanitized.sha256 if sanitized else None,
    )

    existing_idem = db.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.actor_id == user.id, IdempotencyKey.key == clean_key
        )
    )
    if existing_idem is not None:
        if existing_idem.request_hash != req_hash:
            raise AppError(
                409,
                "IDEMPOTENCY_CONFLICT",
                "Idempotency-Key was already used with a different report payload.",
            )
        existing_issue = db.scalar(
            select(Issue).where(Issue.id == existing_idem.issue_id)
        )
        if existing_issue is None:
            raise AppError(409, "IDEMPOTENCY_CONFLICT", "Idempotent target no longer exists.")
        return existing_issue

    issue_id = uuid.uuid4()
    ward, ward_ambiguous = match_ward_for_point(db, user.tenant_id, clean_lat, clean_lon)
    dept = _resolve_default_department(db, user.tenant_id, clean_category)
    now = datetime.now(timezone.utc)

    saved_keys: list[str] = []
    try:
        media_row: Media | None = None
        if sanitized is not None and raw_photo_bytes is not None:
            media_id = uuid.uuid4()
            q_key = f"quarantine/{user.tenant_id}/{media_id}.bin"
            s_key = f"sanitized/{user.tenant_id}/{issue_id}/{media_id}.jpg"
            t_key = f"thumbs/{user.tenant_id}/{issue_id}/{media_id}.jpg"

            storage.put_bytes(q_key, raw_photo_bytes, "application/octet-stream")
            saved_keys.append(q_key)
            storage.put_bytes(s_key, sanitized.clean_bytes, "image/jpeg")
            saved_keys.append(s_key)
            storage.put_bytes(t_key, sanitized.thumb_bytes, "image/jpeg")
            saved_keys.append(t_key)

            media_row = Media(
                id=media_id,
                issue_id=issue_id,
                uploader_id=user.id,
                quarantine_key=q_key,
                object_key=s_key,
                thumb_key=t_key,
                sha256=sanitized.sha256,
                phash=sanitized.phash,
                content_type=sanitized.content_type,
                byte_size=len(sanitized.clean_bytes),
                width=sanitized.width,
                height=sanitized.height,
                review_state="sanitized",
                kind="report_photo",
                created_at=now,
            )

        issue = Issue(
            id=issue_id,
            reference_code=_next_reference_code(db),
            tenant_id=user.tenant_id,
            reporter_id=user.id,
            category=clean_category,
            description=clean_desc,
            original_language=(original_language or "en")[:16],
            landmark=landmark.strip()[:200] if landmark else None,
            pole_number=pole_number.strip()[:64] if pole_number else None,
            observed_at=observed_at or now,
            lat=clean_lat,
            lon=clean_lon,
            location=f"SRID=4326;POINT({clean_lon} {clean_lat})",
            gps_accuracy_m=gps_accuracy_m,
            public_lat=None,
            public_lon=None,
            public_location=None,
            public_consent=public_consent,
            status="submitted",
            visibility="private",
            ward_id=ward.id if ward else None,
            ward_ambiguous=ward_ambiguous,
            department_id=dept.id if dept else None,
            ai_suggestion=ai_suggestion,
            version=1,
            created_at=now,
            updated_at=now,
        )
        db.add(issue)
        db.flush()

        if media_row is not None:
            db.add(media_row)

        db.add(
            IssueEvent(
                issue_id=issue.id,
                actor_id=user.id,
                actor_role=user.role,
                event_type="created",
                old_status=None,
                new_status="submitted",
                reason="Citizen submitted report",
                metadata_json={
                    "ward_ambiguous": ward_ambiguous,
                    "has_photo": media_row is not None,
                },
                created_at=now,
            )
        )
        db.add(
            IdempotencyKey(
                actor_id=user.id,
                key=clean_key,
                request_hash=req_hash,
                issue_id=issue.id,
                created_at=now,
            )
        )
        db.commit()
        db.refresh(issue)
        return issue
    except Exception:
        db.rollback()
        for k in saved_keys:
            try:
                storage.delete(k)
            except Exception:
                pass
        raise
