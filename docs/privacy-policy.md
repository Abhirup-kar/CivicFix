# CivicFix Privacy Policy & Retention Design

## 1. Data Minimization
CivicFix collects only the information necessary to route and resolve infrastructure defects:
- Issue category, text description, optional landmark/pole identifier, and observation timestamp.
- Confirmed WGS84 pin location (stored privately) and optional photograph.
- Separate **public visibility consent** independent of report submission.

## 2. Automatic Privacy Protections
- **Private by Default**: Every newly submitted report (`status = 'submitted'`) has `visibility = 'private'`. Unreviewed reports and unreviewed photos are never visible to other citizens or public endpoints.
- **Metadata Stripping**: Uploaded images are decoded server-side and re-encoded onto a fresh RGB canvas, stripping EXIF, GPS coordinates, device identifiers, and XMP tags.
- **Pixel Redaction**: Moderators inspect photos using the blur-redaction canvas to blur faces, license plates, or private property details before setting `review_state = 'approved'` or `'redacted'`.
- **Coarsened Public Coordinates**: Approved public pins are snapped to an approximate ~30m grid (`public_lat`, `public_lon`).
- **Small-Cell Suppression**: Public ward heatmaps suppress counts below 3 (`suppressed: true`, `count: null`).

## 3. Retention & Takedown
- **Rejected Media**: When a moderator marks uploaded media `rejected`, both the quarantined original and sanitized copies are immediately deleted from storage.
- **Takedown & Correction**: Published issues containing personal accusations, doxxing, or sensitive media can be hidden immediately via `POST /api/v1/staff/issues/{id}/takedown`, recording an immutable audit event with the reason.
- **Regulatory Note**: Review applicable Indian data protection requirements (e.g., DPDP Act) and institutional pilot policies with legal/institutional advisors before deploying with real public citizen data.
