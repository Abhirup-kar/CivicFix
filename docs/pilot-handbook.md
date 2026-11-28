# CivicFix Pilot Handbook & Launch Checklist

## 1. Scope & Local Coexistence
- **Pilot First**: Begin with one campus facilities team or a small residents association (10–30 consenting testers over 2–4 weeks) before considering municipal scale.
- **Non-Official Status**: CivicFix complements existing grievance channels (such as the Kolkata Municipal Corporation grievance portal); it does **not** submit official complaints automatically or dispatch emergency services.
- **Safety Rule**: Citizens are explicitly instructed to contact official emergency services (`112`) for immediate hazards and never to enter traffic, floodwater, or approach exposed wires.

## 2. Pilot Metrics to Compare
- Median time to moderator verification
- Median and 90th-percentile time to resolution (alongside cohort denominator and unresolved count)
- Duplicate suggestion acceptance & merge rate
- Reopened percentage and closure evidence quality
- Coverage across wards (highlighting unreported areas honestly)

## 3. 12-Week Implementation Roadmap Mapping
- **Weeks 1–2**: Repository, PostGIS schema/migrations, RBAC/OIDC auth (`backend/`).
- **Weeks 3–4**: Citizen reporting, EXIF stripping, private quarantine, moderation review gate, public map (`reporting.py`, `media.py`, `PublicMapView.tsx`).
- **Weeks 5–6**: Spatial duplicate candidates, follow, deterministic merge/unmerge, staff lifecycle & audit trail (`duplicates.py`, `workflow.py`).
- **Weeks 7–8**: Staff operations dashboard, KPI exports, offline IndexedDB drafts, outbox notifications, EN/BN/HI localization (`StaffDashboardView.tsx`, `offlineDrafts.ts`, `i18n/`).
- **Weeks 9–10**: Consented ML dataset manifest, YOLO training/evaluation/abstention (`ml/`).
- **Weeks 11–12**: Security/concurrency/accessibility verification (`backend/tests/`, `frontend/src/__tests__/`) and limited pilot launch.

## 4. Pre-Launch Checklist
- [ ] End-to-end reporting, verification, redaction, assignment, and resolution tested with zero private data exposed on `/api/v1/public/*`.
- [ ] Named owner agreed for every category (`roads`, `sanitation`, `lighting`, `drainage`) and escalation path documented.
- [ ] `AUTH_MODE=oidc`, strong `JWT_SECRET`/`MEDIA_SIGNING_SECRET`, PostgreSQL + PostGIS, and private S3 bucket configured.
- [ ] Database backup & restore drill verified.
- [ ] AI model confirmed optional and non-blocking (`manual_review_required` abstention active).
