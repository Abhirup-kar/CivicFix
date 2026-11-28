"""Idempotent seed data for local pilot development and testing."""

from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.entities import (
    Department,
    Follow,
    Issue,
    IssueEvent,
    NotificationPreference,
    Tenant,
    User,
    Ward,
)

# Deterministic UUIDs for reproducible pilot & test fixtures
TENANT_A_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")
TENANT_B_ID = uuid.UUID("22222222-2222-2222-2222-222222222222")

DEPT_ROADS_ID = uuid.UUID("aaaa1111-1111-1111-1111-111111111111")
DEPT_SANITATION_ID = uuid.UUID("aaaa2222-2222-2222-2222-222222222222")
DEPT_LIGHTING_ID = uuid.UUID("aaaa3333-3333-3333-3333-333333333333")
DEPT_DRAINAGE_ID = uuid.UUID("aaaa4444-4444-4444-4444-444444444444")
DEPT_OTHER_TENANT_ID = uuid.UUID("bbbb1111-1111-1111-1111-111111111111")

WARD_JADAVPUR_ID = uuid.UUID("cccc1111-1111-1111-1111-111111111111")
WARD_BALLYGUNGE_ID = uuid.UUID("cccc2222-2222-2222-2222-222222222222")
WARD_SALTLAKE_ID = uuid.UUID("cccc3333-3333-3333-3333-333333333333")
WARD_OTHER_TENANT_ID = uuid.UUID("dddd1111-1111-1111-1111-111111111111")


def _polygon_wkt(coords: list[list[float]]) -> str:
    pts = ", ".join(f"{lon} {lat}" for lon, lat in coords)
    return f"SRID=4326;POLYGON(({pts}))"


def _coarsen(lat: float, lon: float) -> tuple[float, float]:
    step = 0.0003
    return round(round(lat / step) * step, 6), round(round(lon / step) * step, 6)


def seed_database(db: Session, include_sample_issues: bool = True) -> dict[str, str]:
    """Populate tenants, departments, wards, demo accounts, and optional synthetic pilot issues."""
    existing_tenant = db.scalar(select(Tenant).where(Tenant.id == TENANT_A_ID))
    if existing_tenant is not None:
        return {"status": "already_seeded"}

    now = datetime.now(timezone.utc)

    tenant_a = Tenant(
        id=TENANT_A_ID,
        slug="kolkata-pilot",
        name="Campus & Ward Pilot (Kolkata)",
        active=True,
    )
    tenant_b = Tenant(
        id=TENANT_B_ID,
        slug="other-campus",
        name="Other Campus Tenant",
        active=True,
    )
    db.add_all([tenant_a, tenant_b])
    db.flush()

    depts = [
        Department(
            id=DEPT_ROADS_ID,
            tenant_id=TENANT_A_ID,
            code="roads",
            name="Road & Footpath Maintenance",
            default_categories=["pothole", "footpath", "other"],
        ),
        Department(
            id=DEPT_SANITATION_ID,
            tenant_id=TENANT_A_ID,
            code="sanitation",
            name="Solid Waste & Sanitation",
            default_categories=["garbage"],
        ),
        Department(
            id=DEPT_LIGHTING_ID,
            tenant_id=TENANT_A_ID,
            code="lighting",
            name="Street Lighting Team",
            default_categories=["streetlight"],
        ),
        Department(
            id=DEPT_DRAINAGE_ID,
            tenant_id=TENANT_A_ID,
            code="drainage",
            name="Stormwater & Drainage",
            default_categories=["waterlogging"],
        ),
        Department(
            id=DEPT_OTHER_TENANT_ID,
            tenant_id=TENANT_B_ID,
            code="campus-ops",
            name="Other Campus Operations",
            default_categories=["pothole", "garbage", "streetlight", "waterlogging", "footpath", "other"],
        ),
    ]
    db.add_all(depts)
    db.flush()

    jadavpur_coords = [
        [88.3600, 22.4900],
        [88.3850, 22.4900],
        [88.3850, 22.5100],
        [88.3600, 22.5100],
        [88.3600, 22.4900],
    ]
    ballygunge_coords = [
        [88.3550, 22.5100],
        [88.3850, 22.5100],
        [88.3850, 22.5320],
        [88.3550, 22.5320],
        [88.3550, 22.5100],
    ]
    saltlake_coords = [
        [88.4200, 22.5650],
        [88.4500, 22.5650],
        [88.4500, 22.5880],
        [88.4200, 22.5880],
        [88.4200, 22.5650],
    ]
    other_coords = [
        [77.5800, 12.9600],
        [77.6100, 12.9600],
        [77.6100, 12.9900],
        [77.5800, 12.9900],
        [77.5800, 12.9600],
    ]

    wards = [
        Ward(
            id=WARD_JADAVPUR_ID,
            tenant_id=TENANT_A_ID,
            code="W-96",
            name="Ward 96 — Jadavpur Pilot Zone",
            geom=_polygon_wkt(jadavpur_coords),
            geojson={"type": "Polygon", "coordinates": [jadavpur_coords]},
            source="pilot_geojson",
            version="2026.1",
        ),
        Ward(
            id=WARD_BALLYGUNGE_ID,
            tenant_id=TENANT_A_ID,
            code="W-68",
            name="Ward 68 — Ballygunge Pilot Zone",
            geom=_polygon_wkt(ballygunge_coords),
            geojson={"type": "Polygon", "coordinates": [ballygunge_coords]},
            source="pilot_geojson",
            version="2026.1",
        ),
        Ward(
            id=WARD_SALTLAKE_ID,
            tenant_id=TENANT_A_ID,
            code="SL-V",
            name="Sector V — Campus Annex",
            geom=_polygon_wkt(saltlake_coords),
            geojson={"type": "Polygon", "coordinates": [saltlake_coords]},
            source="pilot_geojson",
            version="2026.1",
        ),
        Ward(
            id=WARD_OTHER_TENANT_ID,
            tenant_id=TENANT_B_ID,
            code="OC-01",
            name="Other Campus Zone 1",
            geom=_polygon_wkt(other_coords),
            geojson={"type": "Polygon", "coordinates": [other_coords]},
            source="pilot_geojson",
            version="2026.1",
        ),
    ]
    db.add_all(wards)
    db.flush()

    users = [
        User(
            id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
            auth_subject="citizen@pilot.local",
            display_name="Aarav Sen (Citizen)",
            email="citizen@pilot.local",
            role="citizen",
            tenant_id=TENANT_A_ID,
            mfa_verified=False,
        ),
        User(
            id=uuid.UUID("11111111-1111-1111-1111-222222222222"),
            auth_subject="citizen2@pilot.local",
            display_name="Riya Das (Citizen 2)",
            email="citizen2@pilot.local",
            role="citizen",
            tenant_id=TENANT_A_ID,
            mfa_verified=False,
        ),
        User(
            id=uuid.UUID("11111111-1111-1111-1111-333333333333"),
            auth_subject="moderator@pilot.local",
            display_name="Ananya Roy (Moderator)",
            email="moderator@pilot.local",
            role="moderator",
            tenant_id=TENANT_A_ID,
            mfa_verified=True,
        ),
        User(
            id=uuid.UUID("11111111-1111-1111-1111-444444444444"),
            auth_subject="roads.staff@pilot.local",
            display_name="Subhajit Bose (Roads Staff)",
            email="roads.staff@pilot.local",
            role="department_staff",
            tenant_id=TENANT_A_ID,
            department_id=DEPT_ROADS_ID,
            mfa_verified=True,
        ),
        User(
            id=uuid.UUID("11111111-1111-1111-1111-555555555555"),
            auth_subject="lighting.staff@pilot.local",
            display_name="Meera Nair (Lighting Staff)",
            email="lighting.staff@pilot.local",
            role="department_staff",
            tenant_id=TENANT_A_ID,
            department_id=DEPT_LIGHTING_ID,
            mfa_verified=True,
        ),
        User(
            id=uuid.UUID("11111111-1111-1111-1111-666666666666"),
            auth_subject="admin@pilot.local",
            display_name="Vikram Dutta (Admin)",
            email="admin@pilot.local",
            role="admin",
            tenant_id=TENANT_A_ID,
            mfa_verified=True,
        ),
        User(
            id=uuid.UUID("22222222-2222-2222-2222-111111111111"),
            auth_subject="citizen@other.local",
            display_name="Other Tenant Citizen",
            email="citizen@other.local",
            role="citizen",
            tenant_id=TENANT_B_ID,
            mfa_verified=False,
        ),
        User(
            id=uuid.UUID("22222222-2222-2222-2222-333333333333"),
            auth_subject="mod@other.local",
            display_name="Other Tenant Moderator",
            email="mod@other.local",
            role="moderator",
            tenant_id=TENANT_B_ID,
            mfa_verified=True,
        ),
    ]
    db.add_all(users)
    db.flush()

    for u in users:
        db.add(NotificationPreference(user_id=u.id, in_app_enabled=True))

    if include_sample_issues:
        citizen1 = users[0]
        citizen2 = users[1]
        mod = users[2]
        roads_staff = users[3]
        lighting_staff = users[4]
        other_citizen = users[6]

        samples = [
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000001001"),
                "reference_code": "CF-1001",
                "tenant_id": TENANT_A_ID,
                "reporter_id": citizen1.id,
                "category": "pothole",
                "description": "Deep asphalt pothole near Gate 3 pedestrian crossing causing two-wheeler swerving.",
                "landmark": "Campus Gate 3 Northbound Lane",
                "lat": 22.4989,
                "lon": 88.3714,
                "status": "verified",
                "visibility": "public",
                "ward_id": WARD_JADAVPUR_ID,
                "department_id": DEPT_ROADS_ID,
                "assignee_id": None,
                "severity": 0.8,
                "exposure": 0.7,
                "corroboration_count": 2,
                "priority_score": 66.8,
                "created_at": now - timedelta(days=4),
                "verified_at": now - timedelta(days=3, hours=18),
            },
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000001002"),
                "reference_code": "CF-1002",
                "tenant_id": TENANT_A_ID,
                "reporter_id": citizen2.id,
                "category": "streetlight",
                "description": "LED streetlight lamp flickering and off after 7 PM near hostel lane junction.",
                "landmark": "Hostel Road Corner",
                "pole_number": "SL-JD-214",
                "lat": 22.5015,
                "lon": 88.3688,
                "status": "assigned",
                "visibility": "public",
                "ward_id": WARD_JADAVPUR_ID,
                "department_id": DEPT_LIGHTING_ID,
                "assignee_id": lighting_staff.id,
                "severity": 0.65,
                "exposure": 0.8,
                "corroboration_count": 1,
                "priority_score": 55.3,
                "created_at": now - timedelta(days=3),
                "verified_at": now - timedelta(days=2, hours=20),
            },
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000001003"),
                "reference_code": "CF-1003",
                "tenant_id": TENANT_A_ID,
                "reporter_id": citizen1.id,
                "category": "garbage",
                "description": "Overflowing waste bin outside market bus shelter; collection missed two days.",
                "landmark": "Gariahat Bus Shelter East",
                "lat": 22.5192,
                "lon": 88.3654,
                "status": "in_progress",
                "visibility": "public",
                "ward_id": WARD_BALLYGUNGE_ID,
                "department_id": DEPT_SANITATION_ID,
                "assignee_id": None,
                "severity": 0.6,
                "exposure": 0.75,
                "corroboration_count": 1,
                "priority_score": 49.6,
                "created_at": now - timedelta(days=2),
                "verified_at": now - timedelta(days=1, hours=18),
            },
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000001004"),
                "reference_code": "CF-1004",
                "tenant_id": TENANT_A_ID,
                "reporter_id": citizen2.id,
                "category": "waterlogging",
                "description": "Blocked stormwater grate causing standing water along kerb after morning rain.",
                "landmark": "Library Annex Culvert",
                "lat": 22.4962,
                "lon": 88.3745,
                "status": "resolved",
                "visibility": "public",
                "ward_id": WARD_JADAVPUR_ID,
                "department_id": DEPT_DRAINAGE_ID,
                "assignee_id": None,
                "severity": 0.7,
                "exposure": 0.6,
                "corroboration_count": 0,
                "priority_score": 50.1,
                "created_at": now - timedelta(days=5),
                "verified_at": now - timedelta(days=4, hours=12),
                "resolved_at": now - timedelta(days=1),
            },
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000001005"),
                "reference_code": "CF-1005",
                "tenant_id": TENANT_A_ID,
                "reporter_id": citizen1.id,
                "category": "footpath",
                "description": "Broken concrete slab creating trip hazard for wheelchair users near clinic entry.",
                "landmark": "Health Centre Footpath",
                "lat": 22.5034,
                "lon": 88.3731,
                "status": "submitted",
                "visibility": "private",
                "ward_id": WARD_JADAVPUR_ID,
                "department_id": DEPT_ROADS_ID,
                "assignee_id": None,
                "severity": 0.5,
                "exposure": 0.5,
                "corroboration_count": 0,
                "priority_score": 32.5,
                "created_at": now - timedelta(hours=3),
                "verified_at": None,
            },
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000001006"),
                "reference_code": "CF-1006",
                "tenant_id": TENANT_A_ID,
                "reporter_id": citizen2.id,
                "category": "pothole",
                "description": "Cracked trench patch settling across cycle track by eastern playground.",
                "landmark": "Playground East Gate",
                "lat": 22.5005,
                "lon": 88.3765,
                "status": "verified",
                "visibility": "public",
                "ward_id": WARD_JADAVPUR_ID,
                "department_id": DEPT_ROADS_ID,
                "assignee_id": roads_staff.id,
                "severity": 0.7,
                "exposure": 0.65,
                "corroboration_count": 0,
                "priority_score": 47.1,
                "created_at": now - timedelta(days=2),
                "verified_at": now - timedelta(days=1, hours=10),
            },
            {
                "id": uuid.UUID("90000000-0000-0000-0000-000000002001"),
                "reference_code": "CF-2001",
                "tenant_id": TENANT_B_ID,
                "reporter_id": other_citizen.id,
                "category": "garbage",
                "description": "Private report in separate tenant used to validate tenant isolation.",
                "landmark": "Other Campus Block A",
                "lat": 12.9716,
                "lon": 77.5946,
                "status": "submitted",
                "visibility": "private",
                "ward_id": WARD_OTHER_TENANT_ID,
                "department_id": DEPT_OTHER_TENANT_ID,
                "assignee_id": None,
                "severity": 0.5,
                "exposure": 0.5,
                "corroboration_count": 0,
                "priority_score": 32.5,
                "created_at": now - timedelta(hours=5),
                "verified_at": None,
            },
        ]

        for s in samples:
            p_lat, p_lon = (
                _coarsen(s["lat"], s["lon"]) if s["visibility"] == "public" else (None, None)
            )
            issue = Issue(
                id=s["id"],
                reference_code=s["reference_code"],
                tenant_id=s["tenant_id"],
                reporter_id=s["reporter_id"],
                category=s["category"],
                description=s["description"],
                original_language="en",
                landmark=s["landmark"],
                pole_number=s.get("pole_number"),
                observed_at=s["created_at"],
                lat=s["lat"],
                lon=s["lon"],
                location=f"SRID=4326;POINT({s['lon']} {s['lat']})",
                gps_accuracy_m=12.0,
                public_lat=p_lat,
                public_lon=p_lon,
                public_location=(
                    f"SRID=4326;POINT({p_lon} {p_lat})" if p_lat is not None else None
                ),
                public_consent=True,
                status=s["status"],
                visibility=s["visibility"],
                ward_id=s["ward_id"],
                ward_ambiguous=False,
                department_id=s["department_id"],
                assignee_id=s["assignee_id"],
                severity=s["severity"],
                exposure=s["exposure"],
                corroboration_count=s["corroboration_count"],
                priority_score=s["priority_score"],
                version=1,
                created_at=s["created_at"],
                updated_at=s["created_at"],
                verified_at=s["verified_at"],
                resolved_at=s.get("resolved_at"),
            )
            db.add(issue)
            db.flush()
            db.add(
                IssueEvent(
                    issue_id=issue.id,
                    actor_id=s["reporter_id"],
                    actor_role="citizen",
                    event_type="created",
                    old_status=None,
                    new_status="submitted",
                    reason="Initial pilot seed report",
                    created_at=s["created_at"],
                )
            )
            if s["status"] != "submitted":
                db.add(
                    IssueEvent(
                        issue_id=issue.id,
                        actor_id=mod.id,
                        actor_role="moderator",
                        event_type="status_changed",
                        old_status="submitted",
                        new_status=s["status"],
                        reason="Verified synthetic pilot issue",
                        created_at=s["verified_at"] or s["created_at"],
                    )
                )

        db.add(
            Follow(
                user_id=citizen2.id,
                issue_id=uuid.UUID("90000000-0000-0000-0000-000000001001"),
            )
        )

    db.commit()
    return {"status": "seeded"}
