"""Background durable job outbox processor for privacy-safe notifications and cleanup."""

from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.logging import get_logger
from app.models.entities import (
    Follow,
    Issue,
    Job,
    Notification,
    NotificationPreference,
)

logger = get_logger("civicfix.worker")


def _dispatch_notification_job(db: Session, job: Job) -> None:
    payload = job.payload or {}
    issue_id = uuid.UUID(payload["issue_id"])
    event_id = uuid.UUID(payload["event_id"])
    issue = db.scalar(select(Issue).where(Issue.id == issue_id))
    if issue is None:
        return

    follower_ids = list(
        db.scalars(select(Follow.user_id).where(Follow.issue_id == issue.id)).all()
    )
    recipient_ids = set(follower_ids) | {issue.reporter_id}

    # Privacy-safe lock-screen title/body: omit raw GPS, reporter contact, and raw description.
    title = f"CivicFix {issue.reference_code}"
    body = str(payload.get("summary_label") or f"Status updated to {issue.status}")

    for uid in recipient_ids:
        pref = db.scalar(
            select(NotificationPreference).where(NotificationPreference.user_id == uid)
        )
        channels = ["in_app"]
        if pref is not None:
            channels = []
            if pref.in_app_enabled:
                channels.append("in_app")
            if pref.push_enabled and pref.push_token:
                channels.append("push")
            if pref.email_enabled:
                channels.append("email")

        for ch in channels:
            existing = db.scalar(
                select(Notification).where(
                    Notification.event_id == event_id,
                    Notification.user_id == uid,
                    Notification.channel == ch,
                )
            )
            if existing is not None:
                continue
            db.add(
                Notification(
                    tenant_id=issue.tenant_id,
                    user_id=uid,
                    issue_id=issue.id,
                    event_id=event_id,
                    title=title,
                    body=body,
                    channel=ch,
                    delivery_state="delivered",
                )
            )


def process_pending_jobs(db: Session, limit: int = 50) -> int:
    """Process due pending jobs with deduplication and exponential retry backoff."""
    now = datetime.now(timezone.utc)
    jobs = db.scalars(
        select(Job)
        .where(Job.state == "pending", Job.run_after <= now)
        .order_by(Job.created_at.asc())
        .limit(limit)
    ).all()

    processed = 0
    for job in jobs:
        job.state = "processing"
        job.attempts += 1
        job.updated_at = now
        db.flush()

        try:
            if job.job_type == "notification_dispatch":
                _dispatch_notification_job(db, job)
            job.state = "completed"
            job.last_error = None
            processed += 1
        except Exception as exc:
            job.last_error = type(exc).__name__
            if job.attempts >= job.max_attempts:
                job.state = "failed"
            else:
                backoff_sec = min(300, 2 ** job.attempts)
                job.state = "pending"
                job.run_after = now + timedelta(seconds=backoff_sec)
            logger.warning(
                "Worker job retry scheduled",
                extra={"extra_fields": {"job_id": str(job.id), "attempts": job.attempts}},
            )
        job.updated_at = datetime.now(timezone.utc)

    db.commit()
    return processed
