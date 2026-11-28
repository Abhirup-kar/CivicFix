"""Shared pytest fixtures for isolated DB, private storage, auth headers, and test images."""

from io import BytesIO
from pathlib import Path
import sys

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from PIL.TiffImagePlugin import IFDRational
import pytest
from sqlalchemy.orm import Session

# Ensure backend root is importable
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.security import rate_limiter  # noqa: E402
from app.db.seed import seed_database  # noqa: E402
from app.db.session import Base, configure_database, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models.entities import User  # noqa: E402
from app.services.auth import issue_dev_token  # noqa: E402


def make_test_jpeg(
    color: tuple[int, int, int] = (40, 110, 140),
    with_gps_exif: bool = False,
    stripe_color: tuple[int, int, int] | None = None,
) -> bytes:
    """Create a synthetic JPEG image, optionally embedding EXIF GPS tags."""
    img = Image.new("RGB", (240, 180), color)
    if stripe_color:
        draw = ImageDraw.Draw(img)
        draw.rectangle([20, 20, 120, 120], fill=stripe_color)
    out = BytesIO()
    if with_gps_exif:
        exif = Image.Exif()
        exif[0x010F] = "TestPhoneMaker"
        exif[0x8825] = {
            1: "N",
            2: (IFDRational(22, 1), IFDRational(30, 1), IFDRational(0, 1)),
            3: "E",
            4: (IFDRational(88, 1), IFDRational(22, 1), IFDRational(0, 1)),
        }
        img.save(out, format="JPEG", exif=exif.tobytes())
    else:
        img.save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture()
def test_env(tmp_path: Path):
    """Create isolated SQLite DB and storage dir per test function."""
    db_file = tmp_path / "test_civicfix.db"
    storage_dir = tmp_path / "storage"
    storage_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        database_url=f"sqlite:///{db_file}",
        storage_backend="local",
        local_storage_dir=str(storage_dir),
        auth_mode="dev_local",
        jwt_secret="test-jwt-secret-key-at-least-32-bytes-long",
        media_signing_secret="test-media-signing-secret-at-least-32-bytes",
        rate_limit_enabled=False,
        auto_seed_dev=False,
    )

    get_settings.cache_clear()
    engine = configure_database(settings.database_url)
    Base.metadata.create_all(bind=engine)

    from app.db import session as db_session_mod

    with db_session_mod.SessionLocal() as db:
        seed_database(db, include_sample_issues=True)

    app = create_app()

    def _override_settings() -> Settings:
        return settings

    def _override_db():
        with db_session_mod.SessionLocal() as db:
            yield db

    app.dependency_overrides[get_settings] = _override_settings
    app.dependency_overrides[get_db] = _override_db
    rate_limiter.reset()

    with TestClient(app) as client:
        yield {
            "client": client,
            "app": app,
            "settings": settings,
            "storage_dir": storage_dir,
            "session_factory": db_session_mod.SessionLocal,
        }

    app.dependency_overrides.clear()
    get_settings.cache_clear()
    engine.dispose()


@pytest.fixture()
def client(test_env) -> TestClient:
    return test_env["client"]


@pytest.fixture()
def db_session(test_env) -> Session:
    with test_env["session_factory"]() as db:
        yield db


@pytest.fixture()
def auth_headers(test_env):
    """Return helper building Authorization headers for any seeded auth_subject."""

    def _make(subject: str, mfa_override: bool | None = None) -> dict[str, str]:
        with test_env["session_factory"]() as db:
            user = db.query(User).filter(User.auth_subject == subject).one()
            if mfa_override is not None:
                user.mfa_verified = mfa_override
            token = issue_dev_token(user, test_env["settings"])
            return {"Authorization": f"Bearer {token}"}

    return _make
