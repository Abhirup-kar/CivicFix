# Threat Model & Privacy Controls

| Threat | Controls Implemented |
| :--- | :--- |
| **Broken Object-Level Authorisation (BOLA)** | Every private operation enforces `tenant_id`, ownership (`reporter_id`), and `department_id` server-side. Cross-tenant IDs return `404` to avoid enumeration. |
| **Account Takeover** | `AUTH_MODE=oidc` verifies RS256/ES256 JWKS signatures, `iss`, `aud`, and `exp`. Staff roles (`moderator`, `department_staff`, `admin`) require verified MFA claims (`mfa`/`amr`). |
| **Malicious Upload** | Bounded chunked streaming rejects >8 MB with `413`; Pillow checks `MAX_IMAGE_PIXELS=20_000_000`, validates real image format (`JPEG`/`PNG`/`WEBP`) regardless of filename/MIME, strips EXIF/GPS, and re-encodes into private storage. |
| **Spam & Brigading** | Sliding-window rate limiter (`429`), deduplicated corroborations derived from verified merged reports (not raw likes), moderation gate before public visibility. |
| **Location & Identity Exposure** | Pending reports default to `visibility='private'`; exact `lat`/`lon` never leave owner/staff endpoints; public map uses ~30m coarsened `public_lat`/`public_lon`, omits reporter name/email, and requires explicit media review/blur redaction. |
| **Injection & XSS** | SQLAlchemy parameterized queries, React plain-text escaping, strict `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`. |
| **Insider Abuse** | Least-privilege department boundaries, staff MFA check, immutable `issue_events` append-only audit log, admin audit stream. |
| **Data Loss & Leaks** | Structured JSON logging scrubs coordinates, descriptions, emails, tokens, and storage object keys; exception handlers never emit stack traces or storage keys. |
