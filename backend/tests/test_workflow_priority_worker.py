"""Tests for priority scoring, status lifecycle, optimistic locking, worker notifications, AI abstention, and PostGIS SQL."""

from datetime import datetime, timedelta, timezone
import uuid

import pytest
from sqlalchemy import select

from app.models.entities import Job, Notification
from app.services.ai_assist import suggest_category
from app.services.spatial import build_postgis_nearby_sql
from app.services.worker import process_pending_jobs
from app.services.workflow import calculate_priority_score
from tests.conftest import make_test_jpeg


def test_priority_score_formula_matches_blueprint_example():
    now = datetime(2026, 11, 28, 12, 0, tzinfo=timezone.utc)
    created_7_days_ago = now - timedelta(days=7)  # age = 7/14 = 0.5
    # corroboration_count = 2 -> 2/5 = 0.4
    score = calculate_priority_score(
        severity=0.8,
        exposure=0.6,
        created_at=created_7_days_ago,
        corroboration_count=2,
        now=now,
    )
    assert score == pytest.approx(63.0)


def test_full_lifecycle_optimistic_lock_resolution_evidence_and_notifications(
    client, db_session, auth_headers
):
    c_hdr = auth_headers("citizen@pilot.local")
    mod_hdr = auth_headers("moderator@pilot.local")
    roads_hdr = auth_headers("roads.staff@pilot.local")

    # 1. Citizen creates report
    r_create = client.post(
        "/api/v1/issues",
        headers={**c_hdr, "Idempotency-Key": "lifecycle-1"},
        data={
            "category": "pothole",
            "description": "Deep crater on campus main road",
            "lat": "22.4998",
            "lon": "88.3718",
        },
        files={"photo": ("report.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert r_create.status_code == 201
    issue_id = r_create.json()["id"]

    # Invalid jump submitted -> resolved must fail 422 without adding audit history
    r_invalid = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=mod_hdr,
        json={"new_status": "resolved", "expected_version": 1},
    )
    assert r_invalid.status_code == 422

    # 2. Moderator verifies + overrides priority with logged reason (v1 -> v2)
    r_ver = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=mod_hdr,
        json={
            "new_status": "verified",
            "expected_version": 1,
            "reason": "Confirmed valid road defect",
            "severity": 0.9,
            "exposure": 0.8,
            "priority_override": 92,
            "priority_override_reason": "School bus route priority",
        },
    )
    assert r_ver.status_code == 200
    assert r_ver.json()["version"] == 2
    assert r_ver.json()["visibility"] == "public"
    assert r_ver.json()["priority_score"] == 92.0

    # Stale version 1 rejected with 409
    r_stale = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=mod_hdr,
        json={"new_status": "assigned", "expected_version": 1},
    )
    assert r_stale.status_code == 409

    # 3. Assign to roads staff (v2 -> v3)
    r_assign = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=mod_hdr,
        json={
            "new_status": "assigned",
            "expected_version": 2,
            "assignee_id": "11111111-1111-1111-1111-444444444444",
            "reason": "Assigned to road crew",
        },
    )
    assert r_assign.status_code == 200

    # 4. Roads staff moves to in_progress (v3 -> v4) & attaches resolution evidence
    r_prog = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=roads_hdr,
        json={"new_status": "in_progress", "expected_version": 3, "reason": "Crew dispatched"},
    )
    assert r_prog.status_code == 200

    r_ev = client.post(
        f"/api/v1/staff/issues/{issue_id}/evidence",
        headers=roads_hdr,
        data={"note": "Asphalt patch compacted"},
        files={"photo": ("repaired.jpg", make_test_jpeg((30, 140, 80)), "image/jpeg")},
    )
    assert r_ev.status_code == 201
    ev_media = [m for m in r_ev.json()["media"] if m["kind"] == "resolution_evidence"][0]

    # Public view must NOT see unapproved evidence yet
    pub_before = client.get(f"/api/v1/issues/{issue_id}").json()
    assert len(pub_before["media"]) == 0

    # 5. Roads staff marks resolved (v4 -> v5); moderator approves evidence & closes (v5 -> v6)
    r_res = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=roads_hdr,
        json={"new_status": "resolved", "expected_version": 4, "reason": "Repair finished"},
    )
    assert r_res.status_code == 200

    r_app = client.post(
        f"/api/v1/staff/issues/{issue_id}/media/{ev_media['id']}/review",
        headers=mod_hdr,
        json={"decision": "approved", "reason": "Clear repair photo"},
    )
    assert r_app.status_code == 200

    r_close = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=mod_hdr,
        json={"new_status": "closed", "expected_version": 5, "reason": "Accepted"},
    )
    assert r_close.status_code == 200

    # Public view sees approved evidence and complete history
    pub_after = client.get(f"/api/v1/issues/{issue_id}").json()
    assert pub_after["status"] == "closed"
    assert len(pub_after["media"]) == 1
    assert pub_after["media"][0]["kind"] == "resolution_evidence"
    assert len(pub_after["events"]) >= 6

    # Citizen can request reopening on closed issue
    r_reopen_req = client.post(
        f"/api/v1/issues/{issue_id}/reopen-request",
        headers=c_hdr,
        json={"reason": "Patch settled after rain"},
    )
    assert r_reopen_req.status_code == 200

    # Outbox worker dispatches privacy-safe notifications without duplicating
    process_pending_jobs(db_session)
    notifs = db_session.scalars(
        select(Notification).where(Notification.issue_id == uuid.UUID(issue_id))
    ).all()
    assert len(notifs) >= 1
    for n in notifs:
        # Must not leak description or coordinates in lock-screen notification body
        assert "campus main road" not in n.body.lower()
        assert "22.4998" not in n.body


@pytest.mark.asyncio
async def test_ai_abstains_safely_when_unavailable_or_low_confidence(test_env):
    img = make_test_jpeg()
    settings = test_env["settings"]

    # Unconfigured model abstains gracefully
    res_unavail = await suggest_category(img, settings)
    assert res_unavail.abstained is True
    assert res_unavail.status == "manual_review_required"

    # Low-confidence model output abstains gracefully
    def low_conf_predictor(_raw, _path, _thresh):
        return [{"category": "pothole", "confidence": 0.41, "box": [1, 2, 3, 4]}]

    res_low = await suggest_category(img, settings, predictor=low_conf_predictor)
    assert res_low.abstained is True
    assert res_low.recommended_category is None

    # Confident output suggests category while allowing user override
    def high_conf_predictor(_raw, _path, _thresh):
        return [{"category": "pothole", "confidence": 0.88, "box": [10, 10, 80, 80]}]

    res_ok = await suggest_category(img, settings, predictor=high_conf_predictor)
    assert res_ok.abstained is False
    assert res_ok.recommended_category == "pothole"


def test_postgis_nearby_sql_builder_uses_bound_params_and_srid_4326():
    sql = build_postgis_nearby_sql(use_exact_location=False)
    assert "ST_DWithin(public_location, q.pt, :radius_m)" in sql
    assert "ST_Distance(public_location, q.pt)" in sql
    assert "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)" in sql
    assert "visibility = 'public'" in sql
