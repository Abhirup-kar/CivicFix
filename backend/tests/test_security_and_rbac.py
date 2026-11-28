"""Security, BOLA, cross-tenant, RBAC, MFA, public leak, and rate-limit tests."""

from app.core.security import rate_limiter
from app.services.auth import issue_dev_token
from app.models.entities import User
from tests.conftest import make_test_jpeg


def test_unauthenticated_and_cross_user_and_cross_tenant_isolation(
    client, db_session, auth_headers
):
    # Unauthenticated private endpoints return 401
    assert client.get("/api/v1/me/issues").status_code == 401
    assert client.get("/api/v1/staff/issues").status_code == 401

    # Citizen 1 submits a private report with photo in Tenant A
    c1_hdr = auth_headers("citizen@pilot.local")
    r_create = client.post(
        "/api/v1/issues",
        headers={**c1_hdr, "Idempotency-Key": "priv-test-1"},
        data={
            "category": "pothole",
            "description": "Private unreviewed defect at exact doorstep.",
            "lat": "22.5011",
            "lon": "88.3711",
        },
        files={"photo": ("p.jpg", make_test_jpeg(), "image/jpeg")},
    )
    assert r_create.status_code == 201
    private_id = r_create.json()["id"]

    # Owner can view issue and download photo
    c1_detail = client.get(f"/api/v1/issues/{private_id}", headers=c1_hdr)
    assert c1_detail.status_code == 200
    media_id = c1_detail.json()["media"][0]["id"]
    assert client.get(c1_detail.json()["media"][0]["url"]).status_code == 200

    # Citizen 2 in SAME tenant CANNOT access Citizen 1's private issue or media
    c2_hdr = auth_headers("citizen2@pilot.local")
    assert client.get(f"/api/v1/issues/{private_id}", headers=c2_hdr).status_code == 404
    assert client.get(f"/api/v1/media/{media_id}", headers=c2_hdr).status_code == 404

    # Other tenant citizen & moderator CANNOT access Tenant A private issue, media, or staff queue
    other_cit_hdr = auth_headers("citizen@other.local")
    other_mod_hdr = auth_headers("mod@other.local")
    assert client.get(f"/api/v1/issues/{private_id}", headers=other_cit_hdr).status_code == 404
    assert client.get(f"/api/v1/issues/{private_id}", headers=other_mod_hdr).status_code == 404
    assert client.get(f"/api/v1/staff/issues/{private_id}", headers=other_mod_hdr).status_code == 404
    assert client.get(f"/api/v1/media/{media_id}", headers=other_mod_hdr).status_code == 404

    # Tenant B moderator queue only contains Tenant B records
    other_queue = client.get("/api/v1/staff/issues", headers=other_mod_hdr).json()
    assert all(item["reference_code"] == "CF-2001" for item in other_queue["items"])


def test_department_boundary_rbac_and_mfa_requirement(client, test_env, auth_headers):
    # Citizen blocked from staff/admin endpoints
    c_hdr = auth_headers("citizen@pilot.local")
    assert client.get("/api/v1/staff/issues", headers=c_hdr).status_code == 403
    assert client.get("/api/v1/admin/users", headers=c_hdr).status_code == 403

    # Lighting staff cannot access Roads issue (CF-1001)
    lighting_hdr = auth_headers("lighting.staff@pilot.local")
    roads_issue_id = "90000000-0000-0000-0000-000000001001"
    assert (
        client.get(f"/api/v1/staff/issues/{roads_issue_id}", headers=lighting_hdr).status_code
        == 403
    )

    # Staff token without MFA claim is rejected with 403 MFA_REQUIRED
    with test_env["session_factory"]() as db:
        mod = db.query(User).filter(User.auth_subject == "moderator@pilot.local").one()
        mod.mfa_verified = False
        token_no_mfa = issue_dev_token(mod, test_env["settings"])
    r_no_mfa = client.get(
        "/api/v1/staff/issues",
        headers={"Authorization": f"Bearer {token_no_mfa}"},
    )
    assert r_no_mfa.status_code == 403
    assert r_no_mfa.json()["error"]["code"] == "MFA_REQUIRED"


def test_public_map_heatmap_suppression_and_export_leak_checks(client, auth_headers):
    pub = client.get("/api/v1/public/issues").json()
    for item in pub["items"]:
        assert item["visibility"] == "public"
        assert item["reference_code"] != "CF-1005"  # Private pending issue must not appear
        assert item["reference_code"] != "CF-2001"  # Other tenant must not appear
        assert "lat" not in item
        assert "lon" not in item
        assert "reporter_id" not in item
        assert "email" not in item

    # Ballygunge ward has only 1 verified public issue (CF-1003) -> must be suppressed (< 3)
    heat = client.get("/api/v1/public/heatmap").json()
    by_code = {c["ward_code"]: c for c in heat["cells"]}
    assert by_code["W-68"]["suppressed"] is True
    assert by_code["W-68"]["count"] is None
    # Jadavpur has >= 3 verified/public issues -> count visible
    assert by_code["W-96"]["suppressed"] is False
    assert by_code["W-96"]["count"] >= 3

    # Staff export CSV has aggregate ward counts only, zero PII or raw coordinates
    mod_hdr = auth_headers("moderator@pilot.local")
    csv_resp = client.get("/api/v1/staff/metrics/export?format=csv", headers=mod_hdr)
    assert csv_resp.status_code == 200
    assert "ward_code,ward_name" in csv_resp.text
    assert "@pilot.local" not in csv_resp.text
    assert "22.4989" not in csv_resp.text


def test_security_headers_and_rate_limiter(client, test_env):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in resp.headers["Content-Security-Policy"]

    rate_limiter.reset()
    test_env["settings"].rate_limit_enabled = True
    test_env["settings"].rate_limit_per_minute = 3
    try:
        for _ in range(3):
            assert client.get("/api/v1/public/issues").status_code == 200
        blocked = client.get("/api/v1/public/issues")
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "RATE_LIMIT_EXCEEDED"
    finally:
        test_env["settings"].rate_limit_enabled = False
        rate_limiter.reset()
