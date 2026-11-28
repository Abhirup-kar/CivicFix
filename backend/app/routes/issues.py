"""Citizen reporting, public map, duplicate candidate search, follow, and AI assist routes."""

from datetime import datetime, timezone
import json
import statistics
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, Query, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.models.entities import Follow, Issue, IssueEvent, Tenant, User, Ward
from app.schemas.contracts import (
    DuplicateCandidateOut,
    DuplicateSearchRequest,
    IssueCreateResponse,
    ReopenRequest,
)
from app.services.ai_assist import suggest_category
from app.services.auth import (
    STAFF_ROLES,
    assert_staff_issue_access,
    assert_uuid,
    get_current_user,
    get_optional_user,
)
from app.services.duplicates import search_duplicate_candidates
from app.services.media import read_upload_bounded, sanitize_image
from app.services.reporting import create_citizen_report
from app.services.serializers import serialize_private_issue, serialize_public_issue
from app.services.spatial import (
    PUBLIC_VISIBLE_STATUSES,
    query_public_bbox,
    validate_category,
)
from app.services.storage import get_storage_adapter

router = APIRouter(prefix="/api/v1", tags=["issues"])


def _parse_observed_at(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    try:
        dt = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError as exc:
        raise AppError(422, "INVALID_TIMESTAMP", "Invalid observed_at ISO timestamp.") from exc


@router.post("/issues", status_code=201, response_model=IssueCreateResponse)
async def create_issue(
    category: Annotated[str, Form()],
    description: Annotated[str, Form(min_length=1, max_length=1000)],
    lat: Annotated[float, Form(ge=-90.0, le=90.0)],
    lon: Annotated[float, Form(ge=-180.0, le=180.0)],
    idempotency_key: Annotated[str, Header(alias="Idempotency-Key")],
    gps_accuracy_m: Annotated[float | None, Form()] = None,
    landmark: Annotated[str | None, Form(max_length=200)] = None,
    pole_number: Annotated[str | None, Form(max_length=64)] = None,
    observed_at: Annotated[str | None, Form()] = None,
    public_consent: Annotated[bool, Form()] = True,
    original_language: Annotated[str, Form(max_length=16)] = "en",
    ai_suggestion_json: Annotated[str | None, Form()] = None,
    photo: UploadFile | None = File(default=None),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> IssueCreateResponse:
    """Submit a new infrastructure defect report (private by default, idempotent)."""
    raw_bytes: bytes | None = None
    if photo is not None and (photo.filename or photo.content_type):
        raw_bytes = await read_upload_bounded(photo, settings.max_upload_bytes)

    parsed_ai = None
    if ai_suggestion_json:
        try:
            parsed_ai = json.loads(ai_suggestion_json)
        except json.JSONDecodeError:
            parsed_ai = None

    issue = create_citizen_report(
        db=db,
        storage=get_storage_adapter(settings),
        settings=settings,
        user=user,
        idempotency_key=idempotency_key,
        category=category,
        description=description,
        lat=lat,
        lon=lon,
        raw_photo_bytes=raw_bytes,
        gps_accuracy_m=gps_accuracy_m,
        landmark=landmark,
        pole_number=pole_number,
        observed_at=_parse_observed_at(observed_at),
        public_consent=public_consent,
        original_language=original_language,
        ai_suggestion=parsed_ai,
    )
    return IssueCreateResponse(
        id=issue.id,
        reference_code=issue.reference_code,
        status=issue.status,
        visibility=issue.visibility,
        category=issue.category,
        version=issue.version,
        ward_ambiguous=issue.ward_ambiguous,
        created_at=issue.created_at,
    )


@router.get("/me/issues")
def list_my_issues(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return authenticated citizen's own submitted reports and timelines."""
    issues = db.scalars(
        select(Issue)
        .where(Issue.tenant_id == user.tenant_id, Issue.reporter_id == user.id)
        .order_by(Issue.created_at.desc())
    ).all()
    followed_ids = set(
        db.scalars(select(Follow.issue_id).where(Follow.user_id == user.id)).all()
    )
    items = []
    for issue in issues:
        item = serialize_private_issue(db, issue, user, settings, include_staff_fields=False)
        item["is_following"] = issue.id in followed_ids
        items.append(item)
    return {"items": items, "count": len(items)}


@router.get("/public/issues")
def list_public_issues(
    bbox: str | None = Query(default=None),
    category: str | None = Query(default=None),
    status: str | None = Query(default=None),
    tenant_slug: str = Query(default="kolkata-pilot"),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return approved public issues (coarsened pins, no raw GPS, no reporter PII)."""
    tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug, Tenant.active.is_(True)))
    if tenant is None:
        raise AppError(404, "TENANT_NOT_FOUND", "Tenant not found.")

    min_lon, min_lat, max_lon, max_lat = -180.0, -90.0, 180.0, 90.0
    if bbox:
        parts = bbox.split(",")
        if len(parts) != 4:
            raise AppError(422, "INVALID_BBOX", "bbox must be min_lon,min_lat,max_lon,max_lat.")
        try:
            min_lon, min_lat, max_lon, max_lat = [float(p) for p in parts]
        except ValueError as exc:
            raise AppError(422, "INVALID_BBOX", "bbox coordinates must be numeric.") from exc

    if status and status not in PUBLIC_VISIBLE_STATUSES:
        raise AppError(422, "INVALID_STATUS", "Invalid public status filter.")

    issues = query_public_bbox(
        db=db,
        tenant_id=tenant.id,
        min_lon=min_lon,
        min_lat=min_lat,
        max_lon=max_lon,
        max_lat=max_lat,
        category=category,
        status=status,
        limit=min(limit, settings.public_map_max_results),
    )

    serialized = [serialize_public_issue(db, issue, settings, subject="public") for issue in issues]
    features = [
        {
            "type": "Feature",
            "id": item["id"],
            "geometry": {
                "type": "Point",
                "coordinates": [item["public_lon"], item["public_lat"]],
            },
            "properties": {
                "reference_code": item["reference_code"],
                "category": item["category"],
                "status": item["status"],
                "ward_name": item["ward_name"],
                "corroboration_count": item["corroboration_count"],
                "follower_count": item["follower_count"],
            },
        }
        for item in serialized
        if item["public_lat"] is not None and item["public_lon"] is not None
    ]
    return {
        "items": serialized,
        "count": len(serialized),
        "geojson": {"type": "FeatureCollection", "features": features},
    }


@router.get("/public/heatmap")
def public_heatmap(
    tenant_slug: str = Query(default="kolkata-pilot"),
    category: str | None = Query(default=None),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return ward-level aggregated verified issue counts with small-cell disclosure suppression."""
    tenant = db.scalar(select(Tenant).where(Tenant.slug == tenant_slug, Tenant.active.is_(True)))
    if tenant is None:
        raise AppError(404, "TENANT_NOT_FOUND", "Tenant not found.")

    clean_cat = validate_category(category) if category else None
    wards = db.scalars(
        select(Ward).where(Ward.tenant_id == tenant.id, Ward.active.is_(True))
    ).all()

    stmt = select(Issue).where(
        Issue.tenant_id == tenant.id,
        Issue.visibility == "public",
        Issue.status.in_(PUBLIC_VISIBLE_STATUSES),
    )
    if clean_cat:
        stmt = stmt.where(Issue.category == clean_cat)
    issues = db.scalars(stmt).all()

    counts_by_ward: dict[str, int] = {}
    for issue in issues:
        if issue.ward_id:
            key = str(issue.ward_id)
            counts_by_ward[key] = counts_by_ward.get(key, 0) + 1

    threshold = settings.heatmap_suppression_threshold
    cells = []
    for ward in wards:
        raw_count = counts_by_ward.get(str(ward.id), 0)
        suppressed = 0 < raw_count < threshold
        cells.append(
            {
                "ward_id": str(ward.id),
                "ward_code": ward.code,
                "ward_name": ward.name,
                "geojson": ward.geojson,
                "count": None if suppressed else raw_count,
                "suppressed": suppressed,
            }
        )

    return {
        "tenant_slug": tenant.slug,
        "suppression_threshold": threshold,
        "cells": cells,
        "note": "Counts reflect approved reporting coverage, not true prevalence of defects; merged and rejected reports excluded.",
    }


@router.get("/issues/{issue_id}")
def get_issue_detail(
    issue_id: str,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return owner, authorized staff, or approved public projection of an issue."""
    iid = assert_uuid(issue_id, "issue_id")
    issue = db.scalar(select(Issue).where(Issue.id == iid))
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")

    if user is not None:
        if user.tenant_id != issue.tenant_id:
            raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
        if user.id == issue.reporter_id:
            return serialize_private_issue(db, issue, user, settings, include_staff_fields=False)
        if user.role in STAFF_ROLES:
            assert_staff_issue_access(user, issue)
            return serialize_private_issue(db, issue, user, settings, include_staff_fields=True)

    if issue.visibility != "public" or issue.status not in PUBLIC_VISIBLE_STATUSES:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")

    data = serialize_public_issue(db, issue, settings, subject="public")
    if user is not None:
        is_following = (
            db.scalar(
                select(Follow).where(
                    Follow.user_id == user.id, Follow.issue_id == issue.id
                )
            )
            is not None
        )
        data["is_following"] = is_following
    return data


@router.post("/duplicates/search")
def search_duplicates(
    body: DuplicateSearchRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Search nearby approved public issues for citizen duplicate awareness."""
    candidates = search_duplicate_candidates(
        db=db,
        user=user,
        lat=body.lat,
        lon=body.lon,
        category=body.category,
        description=body.description,
        radius_m=body.radius_m,
        staff_exact=False,
    )
    return {
        "candidates": [DuplicateCandidateOut(**c).model_dump() for c in candidates],
        "suggestion_threshold": 0.65,
    }


@router.post("/issues/{issue_id}/follow")
def follow_issue(
    issue_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Idempotently follow an approved public issue in the same tenant."""
    iid = assert_uuid(issue_id, "issue_id")
    issue = db.scalar(
        select(Issue).where(
            Issue.id == iid,
            Issue.tenant_id == user.tenant_id,
            Issue.visibility == "public",
            Issue.status.in_(PUBLIC_VISIBLE_STATUSES),
        )
    )
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Approved issue not found.")

    existing = db.scalar(
        select(Follow).where(Follow.user_id == user.id, Follow.issue_id == issue.id)
    )
    if existing is None:
        db.add(Follow(user_id=user.id, issue_id=issue.id))
        db.commit()

    follows = db.scalars(select(Follow).where(Follow.issue_id == issue.id)).all()
    return {"issue_id": str(issue.id), "following": True, "follower_count": len(follows)}


@router.delete("/issues/{issue_id}/follow")
def unfollow_issue(
    issue_id: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    iid = assert_uuid(issue_id, "issue_id")
    existing = db.scalar(
        select(Follow).where(Follow.user_id == user.id, Follow.issue_id == iid)
    )
    if existing is not None:
        db.delete(existing)
        db.commit()
    follows = db.scalars(select(Follow).where(Follow.issue_id == iid)).all()
    return {"issue_id": str(iid), "following": False, "follower_count": len(follows)}


@router.post("/issues/{issue_id}/reopen-request")
def request_reopen(
    issue_id: str,
    body: ReopenRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Allow original reporter to request reopening on a resolved/closed issue."""
    iid = assert_uuid(issue_id, "issue_id")
    issue = db.scalar(
        select(Issue).where(
            Issue.id == iid,
            Issue.tenant_id == user.tenant_id,
            Issue.reporter_id == user.id,
        )
    )
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    if issue.status not in {"resolved", "closed"}:
        raise AppError(
            422,
            "REOPEN_NOT_APPLICABLE",
            "Reopening can only be requested for resolved or closed reports.",
        )

    now = datetime.now(timezone.utc)
    issue.reopen_requested = True
    issue.reopen_request_reason = body.reason.strip()
    issue.updated_at = now
    db.add(
        IssueEvent(
            issue_id=issue.id,
            actor_id=user.id,
            actor_role=user.role,
            event_type="reopen_requested",
            old_status=issue.status,
            new_status=issue.status,
            reason=body.reason.strip(),
            created_at=now,
        )
    )
    db.commit()
    return {"issue_id": str(issue.id), "reopen_requested": True}


@router.post("/ai/suggest")
async def ai_category_suggest(
    photo: UploadFile = File(...),
    _user: User = Depends(get_current_user),
    settings: Settings = Depends(get_settings),
) -> dict:
    """Optional AI category suggestion; safely abstains when unavailable or low confidence."""
    raw = await read_upload_bounded(photo, settings.max_upload_bytes)
    sanitized = sanitize_image(
        raw, max_bytes=settings.max_upload_bytes, max_pixels=settings.max_image_pixels
    )
    result = await suggest_category(sanitized.clean_bytes, settings)
    return result.to_dict()
