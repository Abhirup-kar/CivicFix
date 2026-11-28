"""Priority scoring, optimistic state transitions, merge/unmerge transactions, and audit trail."""

from datetime import datetime, timezone
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.entities import Follow, Issue, IssueEvent, Job, MergeLink, User
from app.services.auth import assert_staff_issue_access
from app.services.spatial import coarsen_public_point

ALLOWED_TRANSITIONS: dict[str, dict[str, set[str]]] = {
    "submitted": {
        "verified": {"moderator", "admin"},
        "rejected": {"moderator", "admin"},
        "merged": {"moderator", "admin"},
    },
    "verified": {
        "assigned": {"moderator", "admin"},
        "merged": {"moderator", "admin"},
        "rejected": {"moderator", "admin"},
    },
    "assigned": {
        "in_progress": {"department_staff", "moderator", "admin"},
        "verified": {"department_staff", "moderator", "admin"},
    },
    "in_progress": {
        "resolved": {"department_staff", "moderator", "admin"},
        "assigned": {"department_staff", "moderator", "admin"},
    },
    "resolved": {
        "closed": {"moderator", "department_staff", "admin"},
        "reopened": {"moderator", "department_staff", "admin"},
    },
    "reopened": {
        "assigned": {"moderator", "department_staff", "admin"},
        "verified": {"moderator", "department_staff", "admin"},
    },
    "closed": {
        "reopened": {"moderator", "admin"},
    },
}


def calculate_priority_score(
    severity: float,
    exposure: float,
    created_at: datetime,
    corroboration_count: int,
    now: datetime | None = None,
) -> float:
    """Compute illustrative priority score in [0, 100] from normalized factors."""
    ref_now = now or datetime.now(timezone.utc)
    created = created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    age_days = max(0.0, (ref_now - created).total_seconds() / 86400.0)
    age_factor = min(age_days / 14.0, 1.0)
    corroboration_factor = min(max(corroboration_count, 0), 5) / 5.0
    sev = max(0.0, min(1.0, float(severity)))
    exp = max(0.0, min(1.0, float(exposure)))
    score = 40.0 * sev + 25.0 * exp + 20.0 * age_factor + 15.0 * corroboration_factor
    return round(score, 2)


def _enqueue_notification_job(
    db: Session, issue: Issue, event: IssueEvent, summary_label: str
) -> None:
    job = Job(
        tenant_id=issue.tenant_id,
        job_type="notification_dispatch",
        payload={
            "issue_id": str(issue.id),
            "event_id": str(event.id),
            "reference_code": issue.reference_code,
            "new_status": issue.status,
            "summary_label": summary_label,
        },
        dedupe_key=f"notify:{event.id}",
        state="pending",
    )
    db.add(job)


def transition_issue_status(
    db: Session,
    actor: User,
    issue_id: uuid.UUID,
    new_status: str,
    expected_version: int,
    reason: str | None = None,
    department_id: uuid.UUID | None = None,
    assignee_id: uuid.UUID | None = None,
    due_date: datetime | None = None,
    severity: float | None = None,
    exposure: float | None = None,
    priority_override: float | None = None,
    priority_override_reason: str | None = None,
    public_lat: float | None = None,
    public_lon: float | None = None,
    publish_public: bool = True,
) -> Issue:
    """Atomically validate permissions, check version, transition status, append audit event & outbox job."""
    issue = db.scalar(select(Issue).where(Issue.id == issue_id))
    if issue is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")

    assert_staff_issue_access(actor, issue)

    if new_status == "merged":
        raise AppError(
            422,
            "USE_MERGE_ENDPOINT",
            "Use the dedicated merge endpoint to link duplicate issues.",
        )

    allowed_next = ALLOWED_TRANSITIONS.get(issue.status, {})
    allowed_roles = allowed_next.get(new_status)
    if allowed_roles is None:
        raise AppError(
            422,
            "INVALID_TRANSITION",
            f"Transition from '{issue.status}' to '{new_status}' is not allowed.",
        )
    if actor.role not in allowed_roles:
        raise AppError(
            403,
            "TRANSITION_FORBIDDEN",
            f"Role '{actor.role}' cannot transition from '{issue.status}' to '{new_status}'.",
        )

    if new_status in {"rejected", "reopened"} and (not reason or not reason.strip()):
        raise AppError(
            422,
            "REASON_REQUIRED",
            f"A reason is required when transitioning to '{new_status}'.",
        )

    if priority_override is not None and (
        not priority_override_reason or not priority_override_reason.strip()
    ):
        raise AppError(
            422,
            "OVERRIDE_REASON_REQUIRED",
            "A logged reason is required when overriding priority score.",
        )

    if issue.version != expected_version:
        raise AppError(
            409,
            "STALE_VERSION",
            "Issue was updated by someone else; refresh and try again.",
            details={"current_version": issue.version},
        )

    now = datetime.now(timezone.utc)
    old_status = issue.status

    new_sev = issue.severity if severity is None else max(0.0, min(1.0, float(severity)))
    new_exp = issue.exposure if exposure is None else max(0.0, min(1.0, float(exposure)))
    computed_priority = calculate_priority_score(
        new_sev, new_exp, issue.created_at, issue.corroboration_count, now=now
    )
    final_priority = (
        round(max(0.0, min(100.0, float(priority_override))), 2)
        if priority_override is not None
        else computed_priority
    )

    new_visibility = issue.visibility
    p_lat = issue.public_lat
    p_lon = issue.public_lon
    p_loc = issue.public_location
    verified_at = issue.verified_at
    resolved_at = issue.resolved_at
    closed_at = issue.closed_at
    reopen_requested = issue.reopen_requested

    if new_status == "verified":
        if verified_at is None:
            verified_at = now
        if publish_public and issue.public_consent:
            new_visibility = "public"
            if public_lat is not None and public_lon is not None:
                p_lat, p_lon = float(public_lat), float(public_lon)
            elif p_lat is None or p_lon is None:
                p_lat, p_lon = coarsen_public_point(issue.lat, issue.lon)
            p_loc = f"SRID=4326;POINT({p_lon} {p_lat})"
    elif new_status == "rejected":
        new_visibility = "private"
    elif new_status == "resolved":
        resolved_at = now
    elif new_status == "closed":
        closed_at = now
    elif new_status == "reopened":
        reopen_requested = False

    if assignee_id is not None:
        assignee = db.scalar(
            select(User).where(User.id == assignee_id, User.tenant_id == issue.tenant_id)
        )
        if assignee is None or assignee.role not in {"department_staff", "moderator", "admin"}:
            raise AppError(422, "INVALID_ASSIGNEE", "Assignee must be active staff in the same tenant.")

    values = {
        "status": new_status,
        "visibility": new_visibility,
        "public_lat": p_lat,
        "public_lon": p_lon,
        "public_location": p_loc,
        "department_id": department_id if department_id is not None else issue.department_id,
        "assignee_id": assignee_id if assignee_id is not None else issue.assignee_id,
        "due_date": due_date if due_date is not None else issue.due_date,
        "severity": new_sev,
        "exposure": new_exp,
        "priority_score": final_priority,
        "priority_override": priority_override
        if priority_override is not None
        else issue.priority_override,
        "priority_override_reason": priority_override_reason.strip()
        if priority_override_reason
        else issue.priority_override_reason,
        "verified_at": verified_at,
        "resolved_at": resolved_at,
        "closed_at": closed_at,
        "reopen_requested": reopen_requested,
        "updated_at": now,
        "version": expected_version + 1,
    }

    res = db.execute(
        update(Issue)
        .where(Issue.id == issue.id, Issue.version == expected_version)
        .values(**values)
    )
    if res.rowcount != 1:
        db.rollback()
        raise AppError(
            409,
            "STALE_VERSION",
            "Concurrent update detected; refresh the issue and retry.",
        )

    event = IssueEvent(
        issue_id=issue.id,
        actor_id=actor.id,
        actor_role=actor.role,
        event_type="status_changed",
        old_status=old_status,
        new_status=new_status,
        reason=reason.strip() if reason else None,
        metadata_json={
            "priority_score": final_priority,
            "priority_overridden": priority_override is not None,
        },
        created_at=now,
    )
    db.add(event)
    db.flush()

    db.expire(issue)
    updated_issue = db.scalar(select(Issue).where(Issue.id == issue.id))
    assert updated_issue is not None
    _enqueue_notification_job(
        db,
        updated_issue,
        event,
        f"Status updated to {new_status.replace('_', ' ')}",
    )
    db.commit()
    db.refresh(updated_issue)
    return updated_issue


def _fetch_ordered_pair_locked(
    db: Session, id_a: uuid.UUID, id_b: uuid.UUID
) -> tuple[Issue | None, Issue | None]:
    """Load two issues in deterministic UUID string order to prevent deadlocks."""
    first_id, second_id = sorted([id_a, id_b], key=str)
    is_pg = db.bind is not None and db.bind.dialect.name == "postgresql"

    q1 = select(Issue).where(Issue.id == first_id)
    q2 = select(Issue).where(Issue.id == second_id)
    if is_pg:
        q1 = q1.with_for_update()
        q2 = q2.with_for_update()

    row1 = db.scalar(q1)
    row2 = db.scalar(q2)
    mapping = {}
    if row1:
        mapping[row1.id] = row1
    if row2:
        mapping[row2.id] = row2
    return mapping.get(id_a), mapping.get(id_b)


def _would_create_merge_cycle(
    db: Session, duplicate_id: uuid.UUID, canonical_id: uuid.UUID
) -> bool:
    """Walk active merge links from canonical_id to verify no cycle exists."""
    visited = {duplicate_id}
    cursor = canonical_id
    while cursor is not None:
        if cursor in visited:
            return True
        visited.add(cursor)
        link = db.scalar(
            select(MergeLink).where(
                MergeLink.duplicate_id == cursor, MergeLink.active.is_(True)
            )
        )
        cursor = link.canonical_id if link else None
    return False


def merge_issues(
    db: Session,
    actor: User,
    duplicate_id: uuid.UUID,
    canonical_id: uuid.UUID,
    expected_version: int,
    reason: str,
) -> tuple[Issue, Issue, MergeLink]:
    """Atomically merge duplicate_id into canonical_id, transferring followers idempotently."""
    if actor.role not in {"moderator", "admin"}:
        raise AppError(403, "FORBIDDEN", "Only moderators or admins can merge issues.")
    if duplicate_id == canonical_id:
        raise AppError(422, "SELF_MERGE", "Cannot merge an issue into itself.")
    if not reason or not reason.strip():
        raise AppError(422, "REASON_REQUIRED", "Merge reason is required.")

    dup, canonical = _fetch_ordered_pair_locked(db, duplicate_id, canonical_id)
    if dup is None or canonical is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")
    if dup.tenant_id != actor.tenant_id or canonical.tenant_id != actor.tenant_id:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")

    if dup.status not in {"submitted", "verified"}:
        raise AppError(
            422,
            "INVALID_MERGE_SOURCE",
            f"Cannot merge issue in status '{dup.status}'.",
        )
    if canonical.status in {"merged", "rejected"}:
        raise AppError(
            422,
            "INVALID_MERGE_TARGET",
            f"Canonical issue in status '{canonical.status}' cannot accept merges.",
        )
    if _would_create_merge_cycle(db, dup.id, canonical.id):
        raise AppError(409, "MERGE_CYCLE", "Merge would create a circular reference.")

    if dup.version != expected_version:
        raise AppError(
            409,
            "STALE_VERSION",
            "Duplicate issue was modified concurrently; refresh and retry.",
            details={"current_version": dup.version},
        )

    now = datetime.now(timezone.utc)
    old_dup_status = dup.status

    res_dup = db.execute(
        update(Issue)
        .where(Issue.id == dup.id, Issue.version == expected_version)
        .values(
            status="merged",
            visibility="private",
            updated_at=now,
            version=expected_version + 1,
        )
    )
    if res_dup.rowcount != 1:
        db.rollback()
        raise AppError(
            409,
            "STALE_VERSION",
            "Concurrent modification prevented merge; refresh and retry.",
        )

    # Idempotently transfer followers from duplicate to canonical + subscribe duplicate's reporter
    existing_canonical_followers = set(
        db.scalars(select(Follow.user_id).where(Follow.issue_id == canonical.id)).all()
    )
    dup_followers = list(
        db.scalars(select(Follow.user_id).where(Follow.issue_id == dup.id)).all()
    )
    candidate_followers = set(dup_followers) | {dup.reporter_id}
    transferred_count = 0
    for uid in candidate_followers:
        if uid not in existing_canonical_followers:
            db.add(Follow(user_id=uid, issue_id=canonical.id))
            existing_canonical_followers.add(uid)
            transferred_count += 1

    new_corroboration = canonical.corroboration_count + 1
    new_canonical_priority = calculate_priority_score(
        canonical.severity,
        canonical.exposure,
        canonical.created_at,
        new_corroboration,
        now=now,
    )
    if canonical.priority_override is not None:
        new_canonical_priority = canonical.priority_override

    canonical_version = canonical.version
    res_can = db.execute(
        update(Issue)
        .where(Issue.id == canonical.id, Issue.version == canonical_version)
        .values(
            corroboration_count=new_corroboration,
            priority_score=new_canonical_priority,
            updated_at=now,
            version=canonical_version + 1,
        )
    )
    if res_can.rowcount != 1:
        db.rollback()
        raise AppError(
            409,
            "STALE_VERSION",
            "Canonical issue was modified concurrently; retry merge.",
        )

    link = MergeLink(
        tenant_id=actor.tenant_id,
        duplicate_id=dup.id,
        canonical_id=canonical.id,
        merged_by=actor.id,
        reason=reason.strip(),
        active=True,
        created_at=now,
    )
    db.add(link)

    dup_event = IssueEvent(
        issue_id=dup.id,
        actor_id=actor.id,
        actor_role=actor.role,
        event_type="merged",
        old_status=old_dup_status,
        new_status="merged",
        reason=reason.strip(),
        metadata_json={
            "canonical_id": str(canonical.id),
            "canonical_reference": canonical.reference_code,
        },
        created_at=now,
    )
    can_event = IssueEvent(
        issue_id=canonical.id,
        actor_id=actor.id,
        actor_role=actor.role,
        event_type="duplicate_merged",
        old_status=canonical.status,
        new_status=canonical.status,
        reason=reason.strip(),
        metadata_json={
            "duplicate_id": str(dup.id),
            "duplicate_reference": dup.reference_code,
            "followers_transferred": transferred_count,
        },
        created_at=now,
    )
    db.add_all([dup_event, can_event])
    db.flush()

    db.expire(dup)
    db.expire(canonical)
    dup_refreshed = db.scalar(select(Issue).where(Issue.id == dup.id))
    can_refreshed = db.scalar(select(Issue).where(Issue.id == canonical.id))
    assert dup_refreshed is not None and can_refreshed is not None

    _enqueue_notification_job(
        db,
        dup_refreshed,
        dup_event,
        f"Linked to canonical report {can_refreshed.reference_code}",
    )
    db.commit()
    db.refresh(dup_refreshed)
    db.refresh(can_refreshed)
    db.refresh(link)
    return dup_refreshed, can_refreshed, link


def unmerge_issue(
    db: Session,
    actor: User,
    duplicate_id: uuid.UUID,
    reason: str,
) -> Issue:
    """Audited reversal of an active duplicate merge link."""
    if actor.role not in {"moderator", "admin"}:
        raise AppError(403, "FORBIDDEN", "Only moderators or admins can reverse merges.")
    if not reason or not reason.strip():
        raise AppError(422, "REASON_REQUIRED", "Reversal reason is required.")

    link = db.scalar(
        select(MergeLink).where(
            MergeLink.duplicate_id == duplicate_id,
            MergeLink.tenant_id == actor.tenant_id,
            MergeLink.active.is_(True),
        )
    )
    if link is None:
        raise AppError(404, "MERGE_LINK_NOT_FOUND", "No active merge link found for issue.")

    dup, canonical = _fetch_ordered_pair_locked(db, duplicate_id, link.canonical_id)
    if dup is None or canonical is None:
        raise AppError(404, "ISSUE_NOT_FOUND", "Issue not found.")

    now = datetime.now(timezone.utc)
    link.active = False
    link.reversed_by = actor.id
    link.reversed_at = now
    link.reversal_reason = reason.strip()

    restored_status = "verified" if dup.verified_at is not None else "submitted"
    dup.status = restored_status
    dup.version += 1
    dup.updated_at = now

    canonical.corroboration_count = max(0, canonical.corroboration_count - 1)
    if canonical.priority_override is None:
        canonical.priority_score = calculate_priority_score(
            canonical.severity,
            canonical.exposure,
            canonical.created_at,
            canonical.corroboration_count,
            now=now,
        )
    canonical.version += 1
    canonical.updated_at = now

    db.add_all(
        [
            IssueEvent(
                issue_id=dup.id,
                actor_id=actor.id,
                actor_role=actor.role,
                event_type="merge_reversed",
                old_status="merged",
                new_status=restored_status,
                reason=reason.strip(),
                metadata_json={"canonical_id": str(canonical.id)},
                created_at=now,
            ),
            IssueEvent(
                issue_id=canonical.id,
                actor_id=actor.id,
                actor_role=actor.role,
                event_type="duplicate_unmerged",
                old_status=canonical.status,
                new_status=canonical.status,
                reason=reason.strip(),
                metadata_json={"duplicate_id": str(dup.id)},
                created_at=now,
            ),
        ]
    )
    db.commit()
    db.refresh(dup)
    return dup
