"""Tests for citizen reporting, idempotency keys, validation, and ward routing."""

from sqlalchemy import func, select

from app.models.entities import Issue, IssueEvent, Media
from tests.conftest import make_test_jpeg


def test_valid_report_creates_private_record_audit_event_and_routes_ward(
    client, db_session, auth_headers
):
    headers = {**auth_headers("citizen@pilot.local"), "Idempotency-Key": "draft-valid-001"}
    jpeg_bytes = make_test_jpeg(with_gps_exif=True)

    resp = client.post(
        "/api/v1/issues",
        headers=headers,
        data={
            "category": "pothole",
            "description": "Large crater near Jadavpur Gate 2 crossing.",
            "lat": "22.4995",
            "lon": "88.3720",
            "landmark": "Gate 2 Crossing",
            "public_consent": "true",
        },
        files={"photo": ("road.jpg", jpeg_bytes, "image/jpeg")},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["status"] == "submitted"
    assert body["visibility"] == "private"
    assert body["category"] == "pothole"
    assert body["version"] == 1
    assert body["ward_ambiguous"] is False

    issue = db_session.scalar(select(Issue).where(Issue.reference_code == body["reference_code"]))
    assert issue is not None
    events = db_session.scalars(select(IssueEvent).where(IssueEvent.issue_id == issue.id)).all()
    assert len(events) == 1
    assert events[0].event_type == "created"
    assert events[0].new_status == "submitted"

    media = db_session.scalar(select(Media).where(Media.issue_id == issue.id))
    assert media is not None
    assert media.review_state == "sanitized"


def test_boundary_point_flags_ward_ambiguity(client, auth_headers):
    headers = {**auth_headers("citizen@pilot.local"), "Idempotency-Key": "draft-boundary-001"}
    # Exact boundary between Jadavpur (up to 22.5100) and Ballygunge (from 22.5100)
    resp = client.post(
        "/api/v1/issues",
        headers=headers,
        data={
            "category": "footpath",
            "description": "Broken curb on ward boundary road.",
            "lat": "22.5100",
            "lon": "88.3700",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["ward_ambiguous"] is True


def test_idempotency_replay_returns_same_id_and_conflict_returns_409(
    client, db_session, auth_headers, test_env
):
    headers = {**auth_headers("citizen@pilot.local"), "Idempotency-Key": "draft-idem-001"}
    payload = {
        "category": "garbage",
        "description": "Uncollected trash pile outside north gate.",
        "lat": "22.5020",
        "lon": "88.3710",
    }

    r1 = client.post("/api/v1/issues", headers=headers, data=payload)
    assert r1.status_code == 201
    first_id = r1.json()["id"]

    # Identical retry returns exact same report ID without creating duplicate rows
    r2 = client.post("/api/v1/issues", headers=headers, data=payload)
    assert r2.status_code == 201
    assert r2.json()["id"] == first_id

    count_matching = db_session.scalar(
        select(func.count(Issue.id)).where(Issue.description == payload["description"])
    )
    assert count_matching == 1

    # Reusing same Idempotency-Key with different payload returns 409 without orphan media
    before_files = len(list(test_env["storage_dir"].rglob("*")))
    r3 = client.post(
        "/api/v1/issues",
        headers=headers,
        data={**payload, "description": "Completely different defect description."},
        files={"photo": ("x.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert r3.status_code == 409
    assert r3.json()["error"]["code"] == "IDEMPOTENCY_CONFLICT"
    after_files = len(list(test_env["storage_dir"].rglob("*")))
    assert after_files == before_files


def test_invalid_gps_or_category_returns_422_and_no_orphan_media(
    client, db_session, auth_headers, test_env
):
    before_count = db_session.scalar(select(func.count(Issue.id)))
    before_files = [p for p in test_env["storage_dir"].rglob("*") if p.is_file()]

    # Invalid GPS (> 90)
    r1 = client.post(
        "/api/v1/issues",
        headers={**auth_headers("citizen@pilot.local"), "Idempotency-Key": "bad-gps-1"},
        data={
            "category": "pothole",
            "description": "Bad coordinates",
            "lat": "95.0",
            "lon": "88.37",
        },
        files={"photo": ("p.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert r1.status_code == 422

    # Invalid category
    r2 = client.post(
        "/api/v1/issues",
        headers={**auth_headers("citizen@pilot.local"), "Idempotency-Key": "bad-cat-1"},
        data={
            "category": "meteor_impact",
            "description": "Invalid category",
            "lat": "22.50",
            "lon": "88.37",
        },
        files={"photo": ("p.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert r2.status_code == 422

    after_count = db_session.scalar(select(func.count(Issue.id)))
    after_files = [p for p in test_env["storage_dir"].rglob("*") if p.is_file()]
    assert after_count == before_count
    assert len(after_files) == len(before_files)
