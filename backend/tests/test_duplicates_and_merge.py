"""Tests for duplicate scoring, citizen candidate search, idempotent merge, concurrency, and reversal."""

import pytest

from app.services.duplicates import duplicate_score


def test_duplicate_score_matches_blueprint_spec():
    assert duplicate_score(0, 40, 1) == 1.0
    assert duplicate_score(50, 40, 1) == 0.0
    assert duplicate_score(8, 40, 0.7) == pytest.approx(0.765)
    assert duplicate_score(8, 0, 1.0) == 0.0
    assert duplicate_score(0, 40, 1.0, image_similarity=0.5) == pytest.approx(0.9)


def test_duplicate_search_follow_and_atomic_merge_and_unmerge(client, auth_headers):
    c1_hdr = auth_headers("citizen@pilot.local")
    c2_hdr = auth_headers("citizen2@pilot.local")
    mod_hdr = auth_headers("moderator@pilot.local")

    canonical_id = "90000000-0000-0000-0000-000000001001"  # CF-1001 pothole at 22.4989, 88.3714

    # Citizen searches nearby duplicates -> receives sanitized candidate with coarse band
    search_resp = client.post(
        "/api/v1/duplicates/search",
        headers=c2_hdr,
        json={
            "lat": 22.49895,
            "lon": 88.37145,
            "category": "pothole",
            "description": "Deep pothole near Gate 3 pedestrian crossing.",
            "radius_m": 40,
        },
    )
    assert search_resp.status_code == 200
    cands = search_resp.json()["candidates"]
    assert len(cands) >= 1
    assert cands[0]["reference_code"] == "CF-1001"
    assert cands[0]["distance_m"] is None  # Citizen must not get exact distance
    assert cands[0]["distance_band"] in {"< 10m", "10-25m", "25-40m"}
    assert len(cands[0]["why_shown"]) >= 3

    # User may follow existing issue idempotently
    f1 = client.post(f"/api/v1/issues/{canonical_id}/follow", headers=c1_hdr).json()
    f2 = client.post(f"/api/v1/issues/{canonical_id}/follow", headers=c1_hdr).json()
    assert f1["follower_count"] == f2["follower_count"]

    # User may still submit a separate report nearby
    r_dup = client.post(
        "/api/v1/issues",
        headers={**c2_hdr, "Idempotency-Key": "dup-submit-1"},
        data={
            "category": "pothole",
            "description": "Another photo of deep asphalt pothole near Gate 3 crossing.",
            "lat": "22.49892",
            "lon": "88.37142",
        },
    )
    assert r_dup.status_code == 201
    dup_id = r_dup.json()["id"]

    # Self-merge rejected (422)
    r_self = client.post(
        f"/api/v1/staff/issues/{dup_id}/merge",
        headers=mod_hdr,
        json={"canonical_id": dup_id, "expected_version": 1, "reason": "Self merge"},
    )
    assert r_self.status_code == 422

    # Stale version rejected with 409
    r_stale = client.post(
        f"/api/v1/staff/issues/{dup_id}/merge",
        headers=mod_hdr,
        json={"canonical_id": canonical_id, "expected_version": 99, "reason": "Stale"},
    )
    assert r_stale.status_code == 409

    # Valid merge transfers followers, boosts corroboration, keeps original ref linked
    r_merge = client.post(
        f"/api/v1/staff/issues/{dup_id}/merge",
        headers=mod_hdr,
        json={
            "canonical_id": canonical_id,
            "expected_version": 1,
            "reason": "Same pothole verified at Gate 3",
        },
    )
    assert r_merge.status_code == 200
    assert r_merge.json()["duplicate"]["status"] == "merged"
    assert r_merge.json()["canonical"]["corroboration_count"] == 3

    # Reporter of merged duplicate still sees their report linked to canonical CF-1001
    dup_owner_view = client.get(f"/api/v1/issues/{dup_id}", headers=c2_hdr).json()
    assert dup_owner_view["merged_into"]["canonical_reference_code"] == "CF-1001"

    # Concurrent second merge attempt fails because version incremented
    r_merge_again = client.post(
        f"/api/v1/staff/issues/{dup_id}/merge",
        headers=mod_hdr,
        json={
            "canonical_id": canonical_id,
            "expected_version": 1,
            "reason": "Duplicate concurrent attempt",
        },
    )
    assert r_merge_again.status_code in {409, 422}

    # Audited merge reversal restores issue and decrements corroboration
    r_unmerge = client.post(
        f"/api/v1/staff/issues/{dup_id}/unmerge",
        headers=mod_hdr,
        json={"reason": "Confirmed separate pothole 15m west"},
    )
    assert r_unmerge.status_code == 200
    assert r_unmerge.json()["status"] == "submitted"
    can_after = client.get(f"/api/v1/staff/issues/{canonical_id}", headers=mod_hdr).json()
    assert can_after["corroboration_count"] == 2
