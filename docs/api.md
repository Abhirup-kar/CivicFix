# CivicFix REST API Reference (`/api/v1`)

All endpoints under `/api/v1` use JSON except multipart uploads (`POST /issues`, `POST /staff/issues/{id}/evidence`, `POST /ai/suggest`).

## Standard Error Envelope

```json
{
  "error": {
    "code": "STALE_VERSION",
    "message": "Issue was updated by someone else; refresh and try again.",
    "details": { "current_version": 2 }
  }
}
```

### Status Codes
- `401`: Missing, expired, or invalid credentials.
- `403`: Role, MFA, or department boundary violation.
- `404`: Resource not found, private report accessed by non-owner, or cross-tenant lookup.
- `409`: Optimistic version conflict (`STALE_VERSION`), merge cycle, or incompatible `Idempotency-Key` reuse.
- `413`: Upload exceeds maximum allowed size (8 MB).
- `422`: Validation failure (invalid category, GPS out of bounds, invalid image, invalid state transition).
- `429`: Per-route sliding-window rate limit exceeded.

## Endpoints

| Method & Path | Purpose | Authorisation |
| :--- | :--- | :--- |
| `GET /health`, `GET /ready` | Liveness and DB/storage readiness | Public |
| `POST /api/v1/auth/dev-login` | Issue dev JWT (`dev_local` mode only) | Local dev only |
| `GET /api/v1/auth/me` | Current user profile & tenant | Authenticated |
| `POST /api/v1/issues` | Submit multipart report + `Idempotency-Key` | Authenticated citizen+ |
| `GET /api/v1/issues/{id}` | Owner, staff, or approved public projection | Context-dependent |
| `GET /api/v1/me/issues` | Caller's own report history | Authenticated |
| `GET /api/v1/public/issues` | Approved public pins (`public_lat`/`public_lon`, max 200) | Public |
| `GET /api/v1/public/heatmap` | Ward counts excluding duplicates/rejected (<3 suppressed) | Public |
| `POST /api/v1/duplicates/search` | Sanitized nearby candidate search | Authenticated |
| `POST /api/v1/issues/{id}/follow` | Idempotently follow approved issue | Authenticated |
| `POST /api/v1/issues/{id}/reopen-request` | Reporter requests reopening on resolved/closed issue | Owner |
| `POST /api/v1/ai/suggest` | Optional AI category suggestion (`manual_review_required` abstention) | Authenticated |
| `GET /api/v1/media/{id}` | Serve sanitized/approved/redacted image via signed token or auth | Owner / Staff / Public approved |
| `GET /api/v1/staff/issues` | Filterable staff work queue (tenant + department scoped) | Staff |
| `PATCH /api/v1/staff/issues/{id}/status` | Atomic transition with `expected_version` & audit log | Staff |
| `POST /api/v1/staff/issues/{id}/evidence` | Attach resolution evidence photo | Staff |
| `POST /api/v1/staff/issues/{id}/media/{mid}/review` | Approve, Gaussian blur-redact, or reject media | Moderator / Admin |
| `POST /api/v1/staff/issues/{id}/merge` | Merge duplicate into canonical issue with deterministic locks | Moderator / Admin |
| `POST /api/v1/staff/issues/{id}/unmerge` | Audited merge reversal | Moderator / Admin |
| `POST /api/v1/staff/issues/{id}/takedown` | Hide published issue with audit reason | Moderator / Admin |
| `GET /api/v1/staff/metrics` & `/export` | Operational KPIs & CSV/JSON ward export | Staff |
| `GET/POST /api/v1/admin/*` | Manage departments, wards, roles, and audit events | Admin |
