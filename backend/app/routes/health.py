"""Liveness and readiness probes."""

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.db.session import get_db
from app.services.storage import get_storage_adapter

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Basic process liveness check."""
    return {"status": "ok"}


@router.get("/ready")
def readiness(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, str]:
    """Verify database connectivity and storage writability."""
    try:
        db.execute(text("SELECT 1"))
        storage = get_storage_adapter(settings)
        storage.health_check()
    except Exception as exc:
        raise AppError(503, "NOT_READY", "Dependencies unavailable.") from exc
    return {"status": "ready"}
