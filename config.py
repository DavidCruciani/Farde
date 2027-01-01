import os
from datetime import timedelta


def setting(name, default=None):
    """Prefer Farde settings while honoring existing Folio deployments."""
    return os.getenv(f"FARDE_{name}", os.getenv(f"FOLIO_{name}", default))


class Config:
    FLASK_URL = setting("HOST", "127.0.0.1")
    FLASK_PORT = int(setting("PORT", "7310"))
    PHOTO_HOST = setting("PHOTO_HOST")
    SECRET_KEY = setting("SECRET_KEY")
    SESSION_COOKIE_NAME = "farde_session"
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = setting("HTTPS") == "1"
    SQLALCHEMY_DATABASE_URI = "sqlite:///farde.sqlite"
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    WTF_CSRF_TIME_LIMIT = 12 * 60 * 60
    MAX_CONTENT_LENGTH = 9 * 1024 * 1024
    HEDGEDOC_ORIGINS = {
        origin.strip().rstrip("/").lower()
        for origin in setting("HEDGEDOC_ORIGINS", "").split(",")
        if origin.strip()
    }
