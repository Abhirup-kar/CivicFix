"""Tests for bounded upload, EXIF stripping, pixel blur redaction, and retention cleanup."""

from io import BytesIO

from PIL import Image

from tests.conftest import make_test_jpeg


def test_oversized_and_invalid_images_rejected_with_no_orphan_files(
    client, auth_headers, test_env
):
    before_files = [p for p in test_env["storage_dir"].rglob("*") if p.is_file()]

    # Oversized (> 8 MB) -> 413
    oversized = b"\xff\xd8\xff" + (b"0" * (8 * 1024 * 1024 + 512))
    r_big = client.post(
        "/api/v1/issues",
        headers={**auth_headers("citizen@pilot.local"), "Idempotency-Key": "big-img-1"},
        data={
            "category": "pothole",
            "description": "Oversized photo test",
            "lat": "22.50",
            "lon": "88.37",
        },
        files={"photo": ("huge.jpg", oversized, "image/jpeg")},
    )
    assert r_big.status_code == 413
    assert r_big.json()["error"]["code"] == "FILE_TOO_LARGE"

    # Spoofed extension / non-image bytes -> 422
    r_bad = client.post(
        "/api/v1/issues",
        headers={**auth_headers("citizen@pilot.local"), "Idempotency-Key": "bad-img-1"},
        data={
            "category": "pothole",
            "description": "Corrupted photo test",
            "lat": "22.50",
            "lon": "88.37",
        },
        files={"photo": ("evil.jpg", b"<html><script>alert(1)</script></html>", "image/jpeg")},
    )
    assert r_bad.status_code == 422

    after_files = [p for p in test_env["storage_dir"].rglob("*") if p.is_file()]
    assert len(after_files) == len(before_files)


def test_exif_gps_stripped_and_redaction_blur_and_rejection_cleanup(
    client, auth_headers, test_env
):
    citizen_hdr = auth_headers("citizen@pilot.local")
    mod_hdr = auth_headers("moderator@pilot.local")

    # Upload high-contrast image with embedded EXIF GPS
    raw_jpg = make_test_jpeg(
        color=(20, 20, 20), with_gps_exif=True, stripe_color=(240, 240, 240)
    )
    r_create = client.post(
        "/api/v1/issues",
        headers={**citizen_hdr, "Idempotency-Key": "exif-blur-1"},
        data={
            "category": "pothole",
            "description": "Pothole with visible face/plate in photo.",
            "lat": "22.5002",
            "lon": "88.3712",
        },
        files={"photo": ("gps.jpg", raw_jpg, "image/jpeg")},
    )
    assert r_create.status_code == 201
    issue_id = r_create.json()["id"]

    # Fetch as owner and verify EXIF GPS is completely stripped
    owner_detail = client.get(f"/api/v1/issues/{issue_id}", headers=citizen_hdr).json()
    media_id = owner_detail["media"][0]["id"]
    signed_url = owner_detail["media"][0]["url"]

    dl = client.get(signed_url)
    assert dl.status_code == 200
    with Image.open(BytesIO(dl.content)) as sanitized_im:
        exif = sanitized_im.getexif()
        assert 0x8825 not in exif
        assert len(exif) == 0
        before_pixel = sanitized_im.getpixel((20, 20))

    # Unapproved media cannot be fetched anonymously even if media_id is guessed
    anon_media = client.get(f"/api/v1/media/{media_id}")
    assert anon_media.status_code == 404

    # Moderator verifies issue and blurs the bright stripe region [0.05..0.55]
    r_verify = client.patch(
        f"/api/v1/staff/issues/{issue_id}/status",
        headers=mod_hdr,
        json={"new_status": "verified", "expected_version": 1, "reason": "Verified"},
    )
    assert r_verify.status_code == 200

    r_redact = client.post(
        f"/api/v1/staff/issues/{issue_id}/media/{media_id}/review",
        headers=mod_hdr,
        json={
            "decision": "redacted",
            "boxes": [{"x": 0.05, "y": 0.05, "width": 0.5, "height": 0.65}],
            "reason": "Blurred sensitive plate region",
        },
    )
    assert r_redact.status_code == 200
    assert r_redact.json()["media"][0]["review_state"] == "redacted"

    # Now public issue endpoint exposes the redacted image URL
    pub_detail = client.get(f"/api/v1/issues/{issue_id}").json()
    assert len(pub_detail["media"]) == 1
    pub_img_resp = client.get(pub_detail["media"][0]["url"])
    assert pub_img_resp.status_code == 200
    with Image.open(BytesIO(pub_img_resp.content)) as blurred_im:
        after_pixel = blurred_im.getpixel((20, 20))
        # Boundary pixel of the bright white square gets darkened by Gaussian blur
        assert after_pixel != before_pixel

    # If moderator later rejects the media, files on disk are deleted
    files_before_reject = len([p for p in test_env["storage_dir"].rglob("*") if p.is_file()])
    assert files_before_reject >= 3
    r_reject = client.post(
        f"/api/v1/staff/issues/{issue_id}/media/{media_id}/review",
        headers=mod_hdr,
        json={"decision": "rejected", "reason": "Personal identifier unredacted"},
    )
    assert r_reject.status_code == 200
    files_after_reject = len([p for p in test_env["storage_dir"].rglob("*") if p.is_file()])
    assert files_after_reject == 0
