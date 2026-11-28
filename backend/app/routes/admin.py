"""Administrator routes for departments, ward polygons, roles, and audit events."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.db.session import get_db
from app.models.entities import Department, Issue, IssueEvent, User, Ward
from app.schemas.contracts import DepartmentCreate, RoleUpdateRequest, WardCreate
from app.services.auth import assert_uuid, require_roles

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


@router.get("/departments")
def list_departments(
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.scalars(
        select(Department)
        .where(Department.tenant_id == user.tenant_id)
        .order_by(Department.name)
    ).all()
    return [
        {
            "id": str(d.id),
            "code": d.code,
            "name": d.name,
            "default_categories": d.default_categories,
            "active": d.active,
        }
        for d in rows
    ]


@router.post("/departments", status_code=201)
def create_department(
    body: DepartmentCreate,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    existing = db.scalar(
        select(Department).where(
            Department.tenant_id == user.tenant_id, Department.code == body.code.strip()
        )
    )
    if existing is not None:
        raise AppError(409, "DEPARTMENT_EXISTS", "Department code already exists.")
    dept = Department(
        tenant_id=user.tenant_id,
        code=body.code.strip(),
        name=body.name.strip(),
        default_categories=body.default_categories,
    )
    db.add(dept)
    db.commit()
    db.refresh(dept)
    return {
        "id": str(dept.id),
        "code": dept.code,
        "name": dept.name,
        "default_categories": dept.default_categories,
        "active": dept.active,
    }


@router.get("/wards")
def list_wards(
    user: User = Depends(require_roles("moderator", "department_staff", "admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.scalars(
        select(Ward).where(Ward.tenant_id == user.tenant_id).order_by(Ward.code)
    ).all()
    return [
        {
            "id": str(w.id),
            "code": w.code,
            "name": w.name,
            "geojson": w.geojson,
            "source": w.source,
            "version": w.version,
            "active": w.active,
        }
        for w in rows
    ]


@router.post("/wards", status_code=201)
def create_ward(
    body: WardCreate,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    coords = body.coordinates
    if coords[0] != coords[-1]:
        coords = [*coords, coords[0]]
    pts = ", ".join(f"{float(c[0])} {float(c[1])}" for c in coords)
    ward = Ward(
        tenant_id=user.tenant_id,
        code=body.code.strip(),
        name=body.name.strip(),
        geom=f"SRID=4326;POLYGON(({pts}))",
        geojson={"type": "Polygon", "coordinates": [coords]},
        source=body.source.strip(),
        version=body.version.strip(),
    )
    db.add(ward)
    db.commit()
    db.refresh(ward)
    return {
        "id": str(ward.id),
        "code": ward.code,
        "name": ward.name,
        "source": ward.source,
        "version": ward.version,
    }


@router.get("/users")
def list_tenant_users(
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = db.scalars(
        select(User).where(User.tenant_id == user.tenant_id).order_by(User.display_name)
    ).all()
    return [
        {
            "id": str(u.id),
            "auth_subject": u.auth_subject,
            "display_name": u.display_name,
            "role": u.role,
            "department_id": str(u.department_id) if u.department_id else None,
            "active": u.active,
            "mfa_verified": u.mfa_verified,
        }
        for u in rows
    ]


@router.patch("/users/{target_user_id}/role")
def update_user_role(
    target_user_id: str,
    body: RoleUpdateRequest,
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> dict:
    uid = assert_uuid(target_user_id, "user_id")
    target = db.scalar(
        select(User).where(User.id == uid, User.tenant_id == user.tenant_id)
    )
    if target is None:
        raise AppError(404, "USER_NOT_FOUND", "User not found.")
    target.role = body.role
    target.department_id = body.department_id
    target.active = body.active
    db.commit()
    return {
        "id": str(target.id),
        "role": target.role,
        "department_id": str(target.department_id) if target.department_id else None,
        "active": target.active,
    }


@router.get("/audit-events")
def list_audit_events(
    limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(require_roles("admin")),
    db: Session = Depends(get_db),
) -> list[dict]:
    stmt = (
        select(IssueEvent, Issue.reference_code)
        .join(Issue, Issue.id == IssueEvent.issue_id)
        .where(Issue.tenant_id == user.tenant_id)
        .order_by(IssueEvent.created_at.desc())
        .limit(limit)
    )
    rows = db.execute(stmt).all()
    return [
        {
            "id": str(ev.id),
            "issue_id": str(ev.issue_id),
            "reference_code": ref_code,
            "actor_role": ev.actor_role,
            "event_type": ev.event_type,
            "old_status": ev.old_status,
            "new_status": ev.new_status,
            "reason": ev.reason,
            "created_at": ev.created_at.isoformat()
            if isinstance(ev.created_at, datetime)
            else str(ev.created_at),
        }
        for ev, ref_code in rows
    ]
