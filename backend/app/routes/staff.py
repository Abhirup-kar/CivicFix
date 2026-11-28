"""Staff operations queue, moderation, redaction, merge/unmerge, evidence, and KPI metrics."""

import csv
from datetime import datetime, timedelta, timezone
from io import StringIO
import math
import statistics
from typing import Annotated
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import SessionLocal, get_db
from app.models.entities import (
    Department,
    Issue,
    IssueEvent,
    Media,
    MergeLink,
    User,
    Ward,
)
from app.schemas.contracts import (
    MediaReviewRequest,
    MergeRequest,
    StaffStatusUpdateRequest,
    TakedownRequest,
    UnmergeRequest,
)
from app.services.auth import assert_staff_issue_access, assert_uuid, require_roles
from app.services.duplicates import search_duplicate_candidates
from app.services.media import apply_redaction_blur, read_upload_bounded, sanitize_image
from app.services.serializers import serialize_private_issue
from app.services.storage import get_storage_adapter
from app.services.worker import process_pending_jobs
from app.services.workflow import merge_issues, transition_issue_status, unmerge_issue

router = APIRouter(prefix="/api/v1/staff", tags=["staff"])


def _run_outbox_once() -> None:
    with SessionLocal() as db:
        process_pending_jobs(db)


def _percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = (len(ordered) - 1) * pct
    low = math.floor(idx)
    high = math.ceil(idx)
    if low == high:
        return round(ordered[low], 2)
    frac = idx - low
    return round(ordered[low] * (1 - frac) + ordered[high] * frac, 2)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _compute_metrics(db: Session, user: User) -> dict:
    now = datetime.now(timezone.utc)
    stmt = select(Issue).where(Issue.tenant_id == user.tenant_id)
    if user.role == "department_staff":
        stmt = stmt.where(
            or_(
                Issue.department_id == user.department_id,
                Issue.assignee_id == user.id,
            )
        )
    issues = list(db.scalars(stmt).all())

    open_statuses = {"submitted", "verified", "assigned", "in_progress", "reopened"}
    open_issues = [i for i in issues if i.status in open_statuses]
    awaiting_review = [i for i in issues if i.status == "submitted"]
    in_progress = [i for i in issues if i.status == "in_progress"]
    resolved_7d = [
        i
        for i in issues
        if i.status in {"resolved", "closed"}
        and i.resolved_at is not None
        and _ensure_utc(i.resolved_at) >= now - timedelta(days=7)
    ]

    verification_hours = [
        (_ensure_utc(i.verified_at) - _ensure_utc(i.created_at)).total_seconds() / 3600.0
        for i in issues
        if i.verified_at is not None and i.status != "merged"
    ]
    resolution_hours = [
        (_ensure_utc(i.resolved_at) - _ensure_utc(i.created_at)).total_seconds() / 3600.0
        for i in issues
        if i.resolved_at is not None and i.status in {"resolved", "closed"}
    ]
    backlog_ages = [
        (now - _ensure_utc(i.created_at)).total_seconds() / 3600.0 for i in open_issues
    ]

    issue_ids = [i.id for i in issues]
    reopened_ids = set()
    if issue_ids:
        reopened_ids = set(
            db.scalars(
                select(IssueEvent.issue_id).where(
                    IssueEvent.issue_id.in_(issue_ids),
                    IssueEvent.new_status == "reopened",
                )
            ).all()
        )
    resolved_or_closed_count = len(
        [i for i in issues if i.resolved_at is not None or i.status in {"resolved", "closed"}]
    )

    merges_count = len(
        db.scalars(
            select(MergeLink.id).where(
                MergeLink.tenant_id == user.tenant_id, MergeLink.active.is_(True)
            )
        ).all()
    )

    wards = db.scalars(
        select(Ward).where(Ward.tenant_id == user.tenant_id, Ward.active.is_(True))
    ).all()
    ward_coverage = []
    for w in wards:
        w_issues = [
            i
            for i in issues
            if i.ward_id == w.id and i.status not in {"merged", "rejected"}
        ]
        ward_coverage.append(
            {
                "ward_id": str(w.id),
                "ward_code": w.code,
                "ward_name": w.name,
                "total_unique": len(w_issues),
                "open_count": len([i for i in w_issues if i.status in open_statuses]),
                "resolved_count": len(
                    [i for i in w_issues if i.status in {"resolved", "closed"}]
                ),
            }
        )

    return {
        "open_count": len(open_issues),
        "awaiting_review_count": len(awaiting_review),
        "in_progress_count": len(in_progress),
        "resolved_7d_count": len(resolved_7d),
        "unresolved_count": len(open_issues),
        "total_unique_count": len(
            [i for i in issues if i.status not in {"merged", "rejected"}]
        ),
        "closed_cohort_denominator": resolved_or_closed_count,
        "verification_denominator": len(verification_hours),
        "median_verification_hours": round(statistics.median(verification_hours), 2)
        if verification_hours
        else None,
        "median_resolution_hours": round(statistics.median(resolution_hours), 2)
        if resolution_hours
        else None,
        "p90_resolution_hours": _percentile(resolution_hours, 0.90),
        "reopened_percentage": round(
            (len(reopened_ids) / resolved_or_closed_count) * 100.0, 2
        )
        if resolved_or_closed_count > 0
        else 0.0,
        "duplicate_merges_count": merges_count,
        "median_backlog_age_hours": round(statistics.median(backlog_ages), 2)
        if backlog_ages
        else None,
        "ward_coverage": ward_coverage,
    }


@router.get("/assignees")
def list_assignees(
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    """List assignable staff members within the same tenant without exposing personal contacts."""
    rows = db.scalars(
        select(User)
        .where(
            User.tenant_id == user.tenant_id,
            User.active.is_(True),
            User.role.in_(["moderator", "department_staff", "admin"]),
        )
        .order_by(User.display_name)
    ).all()
    return [
        {
            "id": str(u.id),
            "display_name": u.display_name,
            "role": u.role,
            "department_id": str(u.department_id) if u.department_id else None,
        }
        for u in rows
    ]


@router.get("/issues")
def list_staff_queue(
    status: str | None = Query(default=None),
    category: str | None = Query(default=None),
    ward_id: str | None = Query(default=None),
    department_id: str | None = Query(default=None),
    assignee_id: str | None = Query(default=None),
    min_age_days: float | None = Query(default=None, ge=0.0),
    sort_by: str = Query(default="priority", pattern="^(priority|age|created_at)$"),
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Filterable staff work queue restricted by tenant and department boundary."""
    stmt = select(Issue).where(Issue.tenant_id == user.tenant_id)
    if user.role == "department_staff":
        stmt = stmt.where(
            or_(
                Issue.department_id == user.department_id,
                Issue.assignee_id == user.id,
            )
        )
    if status:
        stmt = stmt.where(Issue.status == status)
    if category:
        stmt = stmt.where(Issue.category == category)
    if ward_id:
        stmt = stmt.where(Issue.ward_id == assert_uuid(ward_id, "ward_id"))
    if department_id:
        stmt = stmt.where(
            Issue.department_id == assert_uuid(department_id, "department_id")
        )
    if assignee_id:
        stmt = stmt.where(Issue.assignee_id == assert_uuid(assignee_id, "assignee_id"))
    if min_age_days is not None:
        cutoff = datetime.now(timezone.utc) - timedelta(days=min_age_days)
        stmt = stmt.where(Issue.created_at <= cutoff)

    if sort_by == "priority":
        stmt = stmt.order_by(Issue.priority_score.desc(), Issue.created_at.asc())
    elif sort_by == "age":
        stmt = stmt.order_by(Issue.created_at.asc())
    else:
        stmt = stmt.order_by(Issue.created_at.desc())

    issues = list(db.scalars(stmt).all())
    items = [
        serialize_private_issue(db, i, user, settings, include_staff_fields=True)
        for i in issues
    ]
    return {"items": items, "count": len(items)}


@router.get("/issues/{issue_id}")
def get_staff_issue_detail(
    issue_id: str,
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Detailed staff review payload including exact coordinates and nearby duplicate candidates."""
    iid = assert_uuid(issue_id, "issue_id")
    issue = db.scalar(select(Issue).where(Issue.id == iid))
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    assert_staff_issue_access(user, issue)

    data = serialize_private_issue(db, issue, user, settings, include_staff_fields=True)
    first_phash = next((m.phash for m in issue.media_items if m.phash), None)
    data["duplicate_candidates"] = search_duplicate_candidates(
        db=db,
        user=user,
        lat=issue.lat,
        lon=issue.lon,
        category=issue.category,
        description=issue.description,
        radius_m=40.0,
        query_phash=first_phash,
        staff_exact=True,
        exclude_issue_id=issue.id,
    )
    return data


@router.patch("/issues/{issue_id}/status")
def update_issue_status(
    issue_id: str,
    body: StaffStatusUpdateRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Atomically transition issue state with optimistic version check and audit logging."""
    iid = assert_uuid(issue_id, "issue_id")
    updated = transition_issue_status(
        db=db,
        actor=user,
        issue_id=iid,
        new_status=body.new_status,
        expected_version=body.expected_version,
        reason=body.reason,
        department_id=body.department_id,
        assignee_id=body.assignee_id,
        due_date=body.due_date,
        severity=body.severity,
        exposure=body.exposure,
        priority_override=body.priority_override,
        priority_override_reason=body.priority_override_reason,
        public_lat=body.public_lat,
        public_lon=body.public_lon,
        publish_public=body.publish_public,
    )
    background_tasks.add_task(_run_outbox_once)
    return serialize_private_issue(db, updated, user, settings, include_staff_fields=True)


@router.post("/issues/{issue_id}/evidence", status_code=201)
async def upload_resolution_evidence(
    issue_id: str,
    photo: UploadFile = File(...),
    note: Annotated[str | None, Form(max_length=400)] = None,
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Attach resolution evidence photo (sanitised and queued for moderation approval before public display)."""
    iid = assert_uuid(issue_id, "issue_id")
    issue = db.scalar(select(Issue).where(Issue.id == iid))
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    assert_staff_issue_access(user, issue)

    raw_bytes = await read_upload_bounded(photo, settings.max_upload_bytes)
    sanitized = sanitize_image(
        raw_bytes, max_bytes=settings.max_upload_bytes, max_pixels=settings.max_image_pixels
    )

    storage = get_storage_adapter(settings)
    media_id = uuid.uuid4()
    q_key = f"quarantine/{issue.tenant_id}/{media_id}.bin"
    s_key = f"sanitized/{issue.tenant_id}/{issue.id}/{media_id}.jpg"
    t_key = f"thumbs/{issue.tenant_id}/{issue.id}/{media_id}.jpg"

    storage.put_bytes(q_key, raw_bytes, "application/octet-stream")
    storage.put_bytes(s_key, sanitized.clean_bytes, "image/jpeg")
    storage.put_bytes(t_key, sanitized.thumb_bytes, "image/jpeg")

    now = datetime.now(timezone.utc)
    media = Media(
        id=media_id,
        issue_id=issue.id,
        uploader_id=user.id,
        quarantine_key=q_key,
        object_key=s_key,
        thumb_key=t_key,
        sha256=sanitized.sha256,
        phash=sanitized.phash,
        content_type="image/jpeg",
        byte_size=len(sanitized.clean_bytes),
        width=sanitized.width,
        height=sanitized.height,
        review_state="sanitized",
        kind="resolution_evidence",
        created_at=now,
    )
    db.add(media)
    db.add(
        IssueEvent(
            issue_id=issue.id,
            actor_id=user.id,
            actor_role=user.role,
            event_type="evidence_attached",
            old_status=issue.status,
            new_status=issue.status,
            reason=note.strip() if note else "Resolution evidence photo attached",
            metadata_json={"media_id": str(media.id)},
            created_at=now,
        )
    )
    db.commit()
    db.refresh(issue)
    return serialize_private_issue(db, issue, user, settings, include_staff_fields=True)


@router.post("/issues/{issue_id}/media/{media_id}/review")
def review_media(
    issue_id: str,
    media_id: str,
    body: MediaReviewRequest,
    user: User = Depends(require_roles("moderator", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Approve, blur-redact, or reject media before public exposure."""
    iid = assert_uuid(issue_id, "issue_id")
    mid = assert_uuid(media_id, "media_id")
    issue = db.scalar(
        select(Issue).where(Issue.id == iid, Issue.tenant_id == user.tenant_id)
    )
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    media = db.scalar(select(Media).where(Media.id == mid, Media.issue_id == issue.id))
    if media is None:
        raise AppError(404, "MEDIA_NOT_FOUND", "Media not found.")

    storage = get_storage_adapter(settings)
    now = datetime.now(timezone.utc)

    if body.decision == "redacted":
        if not body.boxes:
            raise AppError(
                422,
                "REDACTION_BOXES_REQUIRED",
                "At least one normalized blur box is required when redacting media.",
            )
        current_bytes = storage.get_bytes(media.object_key)
        redacted_bytes, thumb_bytes, clean_boxes = apply_redaction_blur(
            current_bytes, [b.model_dump() for b in body.boxes]
        )
        storage.put_bytes(media.object_key, redacted_bytes, "image/jpeg")
        if media.thumb_key:
            storage.put_bytes(media.thumb_key, thumb_bytes, "image/jpeg")
        media.redaction_boxes = clean_boxes
        media.byte_size = len(redacted_bytes)
        media.review_state = "redacted"
    elif body.decision == "approved":
        media.review_state = "approved"
    elif body.decision == "rejected":
        media.review_state = "rejected"
        # Enforce retention/privacy cleanup for rejected uploads
        for key in (media.quarantine_key, media.object_key, media.thumb_key):
            if key:
                storage.delete(key)
        media.quarantine_key = None

    media.reviewed_by = user.id
    media.reviewed_at = now
    db.add(
        IssueEvent(
            issue_id=issue.id,
            actor_id=user.id,
            actor_role=user.role,
            event_type="media_reviewed",
            old_status=issue.status,
            new_status=issue.status,
            reason=body.reason or f"Media marked {media.review_state}",
            metadata_json={"media_id": str(media.id), "review_state": media.review_state},
            created_at=now,
        )
    )
    db.commit()
    db.refresh(issue)
    return serialize_private_issue(db, issue, user, settings, include_staff_fields=True)


@router.post("/issues/{issue_id}/merge")
def merge_duplicate_issue(
    issue_id: str,
    body: MergeRequest,
    background_tasks: BackgroundTasks,
    user: User = Depends(require_roles("moderator", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Link a verified/submitted duplicate issue to a canonical active issue."""
    dup_id = assert_uuid(issue_id, "issue_id")
    dup, canonical, link = merge_issues(
        db=db,
        actor=user,
        duplicate_id=dup_id,
        canonical_id=body.canonical_id,
        expected_version=body.expected_version,
        reason=body.reason,
    )
    background_tasks.add_task(_run_outbox_once)
    return {
        "merge_link_id": str(link.id),
        "duplicate": serialize_private_issue(
            db, dup, user, settings, include_staff_fields=True
        ),
        "canonical": serialize_private_issue(
            db, canonical, user, settings, include_staff_fields=True
        ),
    }


@router.post("/issues/{issue_id}/unmerge")
def reverse_issue_merge(
    issue_id: str,
    body: UnmergeRequest,
    user: User = Depends(require_roles("moderator", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Reverse an active duplicate merge with full audit event logging."""
    dup_id = assert_uuid(issue_id, "issue_id")
    restored = unmerge_issue(db=db, actor=user, duplicate_id=dup_id, reason=body.reason)
    return serialize_private_issue(db, restored, user, settings, include_staff_fields=True)


@router.post("/issues/{issue_id}/takedown")
def takedown_public_issue(
    issue_id: str,
    body: TakedownRequest,
    user: User = Depends(require_roles("moderator", "admin")),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Hide published content from public map & views with mandatory audit reason."""
    iid = assert_uuid(issue_id, "issue_id")
    issue = db.scalar(
        select(Issue).where(Issue.id == iid, Issue.tenant_id == user.tenant_id)
    )
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    now = datetime.now(timezone.utc)
    issue.visibility = "hidden"
    issue.version += 1
    issue.updated_at = now
    db.add(
        IssueEvent(
            issue_id=issue.id,
            actor_id=user.id,
            actor_role=user.role,
            event_type="takedown",
            old_status=issue.status,
            new_status=issue.status,
            reason=body.reason.strip(),
            created_at=now,
        )
    )
    db.commit()
    db.refresh(issue)
    return serialize_private_issue(db, issue, user, settings, include_staff_fields=True)


@router.get("/metrics")
def get_staff_metrics(
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
) -> dict:
    """Return aggregate operational KPIs including unresolved counts and denominators."""
    return _compute_metrics(db, user)


@router.get("/metrics/export")
def export_staff_metrics(
    format: str = Query(default="csv", pattern="^(csv|json)$"),
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
) -> Response:
    """Export aggregate ward coverage metrics without private reports, raw GPS, or staff contacts."""
    metrics = _compute_metrics(db, user)
    if format == "json":
        import json

        return Response(
            content=json.dumps(metrics, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": 'attachment; filename="civicfix-aggregate-metrics.json"'
            },
        )

    buf = StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "ward_code",
            "ward_name",
            "total_unique",
            "open_count",
            "resolved_count",
        ]
    )
    for row in metrics["ward_coverage"]:
        writer.writerow(
            [
                row["ward_code"],
                row["ward_name"],
                row["total_unique"],
                row["open_count"],
                row["resolved_count"],
            ]
        )
    return Response(
        content=buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="civicfix-ward-coverage.csv"'
        },
    )
