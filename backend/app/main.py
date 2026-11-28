"""FastAPI modular monolith entrypoint for CivicFix."""

from contextlib import asynccontextmanager
import time

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import inspect

from app.core.config import get_settings
from app.core.errors import error_payload, register_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.security import SecurityHeadersMiddleware, rate_limiter
from app.db.seed import seed_database
from app.db.session import Base, SessionLocal, engine
from app.routes import admin, auth, health, issues, media, staff

logger = get_logger("civicfix.api")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging()
    inspector = inspect(engine)
    if not inspector.has_table("tenants"):
        Base.metadata.create_all(bind=engine)
    if settings.auto_seed_dev and settings.auth_mode == "dev_local":
        with SessionLocal() as db:
            seed_database(db, include_sample_issues=True)
    yield


def create_app() -> FastAPI:
    """Construct and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.1.0",
        lifespan=lifespan,
    )

    register_exception_handlers(app)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
    )
    app.add_middleware(SecurityHeadersMiddleware)

    @app.middleware("http")
    async def rate_limit_and_observability(request: Request, call_next):
        cfg_fn = request.app.dependency_overrides.get(get_settings, get_settings)
        cfg = cfg_fn()
        if cfg.rate_limit_enabled and request.url.path.startswith("/api/v1/"):
            client_ip = request.client.host if request.client else "unknown"
            bucket = f"{client_ip}:{request.method}:{request.url.path.split('/')[3] if len(request.url.path.split('/')) > 3 else 'root'}"
            if not rate_limiter.allow(bucket, cfg.rate_limit_per_minute, window_seconds=60):
                return JSONResponse(
                    status_code=429,
                    content=error_payload(
                        "RATE_LIMIT_EXCEEDED",
                        "Too many requests; please wait before retrying.",
                    ),
                )

        started = time.perf_counter()
        response = await call_next(request)
        latency_ms = round((time.perf_counter() - started) * 1000.0, 2)
        logger.info(
            "http_request",
            extra={
                "extra_fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status_code": response.status_code,
                    "latency_ms": latency_ms,
                }
            },
        )
        return response

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(issues.router)
    app.include_router(media.router)
    app.include_router(staff.router)
    app.include_router(admin.router)

    return app


app = create_app()
