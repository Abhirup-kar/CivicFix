# CivicFix

**Report locally. Resolve together.**

CivicFix is a mobile-first smart city problem-reporting platform (PWA) and staff operations portal built as a modular monolith with FastAPI, PostgreSQL/PostGIS (with a local SQLite + Shapely fallback), React/TypeScript + Leaflet, a privacy-first media sanitization & redaction pipeline, and optional computer-vision category assistance.

> **Important Scope & Safety Notice**
> - **Not an emergency or official municipal dispatch service**: For immediate dangers (traffic hazards, deep floodwater, exposed electrical wires, medical/fire emergencies), contact official emergency services (`112` in India).
> - **Complements existing channels**: Designed for a campus facilities or neighbourhood residents association pilot. In Kolkata, it complements rather than replaces the official [Kolkata Municipal Corporation grievance portal](https://www.kmcgov.in/KMCPortal/jsp/ComplaintProcedure.jsp).
> - **Human verification mandatory**: Pending citizen reports and uploaded images remain **private by default**. AI suggestions never replace manual review or verify safety/completion.

---

## Architecture Overview

```text
Citizen PWA (React + Leaflet + IndexedDB + i18n)
       │  HTTPS / REST (/api/v1)
       ▼
FastAPI Modular Monolith (Auth, RBAC, Dedupe, Workflow, Audit)
       ├── PostgreSQL + PostGIS (SRID 4326 spatial queries, wards, outbox)
       ├── Private Object Storage (Quarantine -> EXIF-stripped -> Moderated/Redacted)
       └── Background Worker (Notifications outbox, optional AI inference, retention)
```

### Repository Layout

```text
civicfix/
├── frontend/       # Mobile-first React + TypeScript PWA + Staff Dashboard
├── backend/        # FastAPI modular monolith, Alembic migrations, pytest suite
├── ml/             # Dataset manifest, Ultralytics YOLO training/eval/inference scripts
├── infra/          # Docker Compose (PostGIS, MinIO, Nginx), Dockerfiles
├── docs/           # API reference, threat model, privacy policy, pilot handbook
└── .env.example    # Environment variable template (no secrets)
```

---

## Quickstart (Local Development without Docker)

### Prerequisites
- Python 3.12+ (or `uv`)
- Node.js LTS (20+) & npm

### 1. Backend Setup

```bash
cd backend
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

By default (`AUTH_MODE=dev_local` and `AUTO_SEED_DEV=true`), the backend uses a local SQLite + Shapely spatial fallback (`civicfix_dev.db`), stores sanitized media in `backend/storage_data/`, and seeds two isolated tenants (`kolkata-pilot` and `other-campus`) with demo accounts.

### 2. Frontend PWA Setup

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api` and `/health` to `http://127.0.0.1:8000`.

### 3. Background Worker (Optional Standalone Run)

In-process background tasks dispatch notification jobs automatically on state transitions, or you can run the standalone worker loop:

```bash
cd backend
.venv/bin/python -m app.worker --once
```

---

## Docker Compose Deployment (PostgreSQL + PostGIS + MinIO + Nginx)

```bash
cp .env.example .env
# Edit .env with PostgreSQL and strong secret values
docker compose -f infra/docker-compose.yml up --build -d
docker compose -f infra/docker-compose.yml exec backend alembic upgrade head
```

Local PostgreSQL and MinIO ports are bound strictly to `127.0.0.1` (`infra/docker-compose.yml`).

---

## Seeded Demo Accounts (`dev_local` Mode)

| Persona | Email | Role | Tenant / Department |
| :--- | :--- | :--- | :--- |
| Citizen 1 | `citizen@pilot.local` | `citizen` | `kolkata-pilot` |
| Citizen 2 | `citizen2@pilot.local` | `citizen` | `kolkata-pilot` |
| Moderator | `moderator@pilot.local` | `moderator` (MFA) | `kolkata-pilot` |
| Roads Staff | `roads.staff@pilot.local` | `department_staff` (MFA) | `kolkata-pilot` / Roads |
| Lighting Staff | `lighting.staff@pilot.local` | `department_staff` (MFA) | `kolkata-pilot` / Lighting |
| Admin | `admin@pilot.local` | `admin` (MFA) | `kolkata-pilot` |
| Other Tenant | `citizen@other.local` | `citizen` | `other-campus` |

---

## Running Tests & Verification

### Backend (`pytest`)
```bash
cd backend
.venv/bin/alembic upgrade head
.venv/bin/pytest -v
```

### Frontend (TypeScript, Vitest, Production Build)
```bash
cd frontend
npx tsc --noEmit
npm test -- --run
npm run build
```

---

## Known Limitations & Non-Goals

1. **SQLite Local Fallback**: When running locally without PostgreSQL/PostGIS, spatial distance and polygon containment run via Haversine + Shapely in Python; production deployments must use PostgreSQL + PostGIS (`alembic upgrade head` automatically creates `postgis` extension and GiST indexes on `postgresql`).
2. **ML Model Not Pre-Trained**: `ml/` provides the manifest, training, evaluation, and inference abstention scaffolding. No trained weights are bundled; the platform abstains gracefully (`manual_review_required`) until a locally evaluated, appropriately licensed model is configured via `AI_MODEL_PATH`.
3. **Public Map Tiles**: OpenStreetMap tiles are used for pilot demonstration with attribution; high-traffic deployments must configure a tile provider whose usage policy matches expected volume.
4. **No Automated Municipal Submission**: CivicFix does not scrape or automate submissions to KMC or municipal portals.

---

## Documentation

- [API Contract](docs/api.md)
- [Threat Model & Security Controls](docs/threat-model.md)
- [Privacy Policy & Retention Design](docs/privacy-policy.md)
- [Pilot Handbook & 12-Week Checklist](docs/pilot-handbook.md)
- [ML Dataset & Training Guide](ml/README.md)
