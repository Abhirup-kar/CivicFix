"""Privacy-aware serializers separating public, owner, and staff projections."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.entities import Follow, Issue, Media, MergeLink, User
from app.services.media import build_signed_media_url


def _serialize_media(
    media: Media, subject: str, settings: Settings
) -> dict[str, Any]:
    return {
        "id": str(media.id),
        "kind": media.kind,
        "review_state": media.review_state,
        "width": media.width,
        "height": media.height,
        "url": build_signed_media_url(media, subject, settings, variant="full"),
        "thumb_url": (
            build_signed_media_url(media, subject, settings, variant="thumb")
            if media.thumb_key
            else None
        ),
        "redaction_boxes": media.redaction_boxes,
        "created_at": media.created_at.isoformat(),
    }


def _serialize_event(ev) -> dict[str, Any]:
    return {
        "id": str(ev.id),
        "actor_role": ev.actor_role,
        "event_type": ev.event_type,
        "old_status": ev.old_status,
        "new_status": ev.new_status,
        "reason": ev.reason,
        "metadata_json": ev.metadata_json,
        "created_at": ev.created_at.isoformat(),
    }


def _canonical_summary(db: Session, issue: Issue) -> dict[str, Any] | None:
    if issue.status != "merged":
        return None
    link = db.scalar(
        select(MergeLink).where(
            MergeLink.duplicate_id == issue.id, MergeLink.active.is_(True)
        )
    )
    if link is None:
        return None
    can = db.scalar(select(Issue).where(Issue.id == link.canonical_id))
    if can is None:
        return None
    return {
        "canonical_id": str(can.id),
        "canonical_reference_code": can.reference_code,
        "canonical_status": can.status,
        "canonical_visibility": can.visibility,
    }


def serialize_public_issue(
    db: Session,
    issue: Issue,
    settings: Settings,
    subject: str = "public",
) -> dict[str, Any]:
    """Serialize approved public issue projection without raw GPS or reporter PII."""
    follower_count = (
        db.scalar(select(func.count(Follow.id)).where(Follow.issue_id == issue.id)) or 0
    )
    approved_media = [
        _serialize_media(m, subject, settings)
        for m in issue.media_items
        if m.review_state in {"approved", "redacted"}
    ]
    return {
        "id": str(issue.id),
        "reference_code": issue.reference_code,
        "category": issue.category,
        "status": issue.status,
        "visibility": issue.visibility,
        "description": issue.description,
        "original_language": issue.original_language,
        "landmark": issue.landmark,
        "pole_number": issue.pole_number,
        "observed_at": issue.observed_at.isoformat(),
        "public_lat": issue.public_lat,
        "public_lon": issue.public_lon,
        "ward_id": str(issue.ward_id) if issue.ward_id else None,
        "ward_name": issue.ward.name if issue.ward else None,
        "department_id": str(issue.department_id) if issue.department_id else None,
        "department_name": issue.department.name if issue.department else None,
        "corroboration_count": issue.corroboration_count,
        "follower_count": int(follower_count),
        "priority_score": issue.priority_score,
        "media": approved_media,
        "events": [_serialize_event(ev) for ev in issue.events],
        "created_at": issue.created_at.isoformat(),
        "updated_at": issue.updated_at.isoformat(),
        "verified_at": issue.verified_at.isoformat() if issue.verified_at else None,
        "resolved_at": issue.resolved_at.isoformat() if issue.resolved_at else None,
        "closed_at": issue.closed_at.isoformat() if issue.closed_at else None,
    }


def serialize_private_issue(
    db: Session,
    issue: Issue,
    viewer: User,
    settings: Settings,
    include_staff_fields: bool = False,
) -> dict[str, Any]:
    """Serialize owner or staff issue projection including exact coords and authorized media."""
    follower_count = (
        db.scalar(select(func.count(Follow.id)).where(Follow.issue_id == issue.id)) or 0
    )
    if include_staff_fields:
        visible_media = [
            _serialize_media(m, viewer.auth_subject, settings) for m in issue.media_items
        ]
    else:
        visible_media = [
            _serialize_media(m, viewer.auth_subject, settings)
            for m in issue.media_items
            if m.review_state != "rejected"
        ]

    payload: dict[str, Any] = {
        "id": str(issue.id),
        "reference_code": issue.reference_code,
        "category": issue.category,
        "status": issue.status,
        "visibility": issue.visibility,
        "description": issue.description,
        "original_language": issue.original_language,
        "landmark": issue.landmark,
        "pole_number": issue.pole_number,
        "observed_at": issue.observed_at.isoformat(),
        "lat": issue.lat,
        "lon": issue.lon,
        "gps_accuracy_m": issue.gps_accuracy_m,
        "public_lat": issue.public_lat,
        "public_lon": issue.public_lon,
        "public_consent": issue.public_consent,
        "ward_id": str(issue.ward_id) if issue.ward_id else None,
        "ward_name": issue.ward.name if issue.ward else None,
        "ward_ambiguous": issue.ward_ambiguous,
        "department_id": str(issue.department_id) if issue.department_id else None,
        "department_name": issue.department.name if issue.department else None,
        "assignee_id": str(issue.assignee_id) if issue.assignee_id else None,
        "assignee_name": issue.assignee.display_name if issue.assignee else None,
        "due_date": issue.due_date.isoformat() if issue.due_date else None,
        "corroboration_count": issue.corroboration_count,
        "follower_count": int(follower_count),
        "priority_score": issue.priority_score,
        "ai_suggestion": issue.ai_suggestion,
        "reopen_requested": issue.reopen_requested,
        "reopen_request_reason": issue.reopen_request_reason,
        "merged_into": _canonical_summary(db, issue),
        "version": issue.version,
        "media": visible_media,
        "events": [_serialize_event(ev) for ev in issue.events],
        "created_at": issue.created_at.isoformat(),
        "updated_at": issue.updated_at.isoformat(),
        "verified_at": issue.verified_at.isoformat() if issue.verified_at else None,
        "resolved_at": issue.resolved_at.isoformat() if issue.resolved_at else None,
        "closed_at": issue.closed_at.isoformat() if issue.closed_at else None,
    }
    if include_staff_fields:
        payload.update(
            {
                "severity": issue.severity,
                "exposure": issue.exposure,
                "priority_override": issue.priority_override,
                "priority_override_reason": issue.priority_override_reason,
            }
        )
    return payload
