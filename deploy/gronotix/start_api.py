"""Bind the existing credentials to Compose DNS without editing the host file."""
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import dotenv_values
from sqlalchemy.engine import URL, make_url


def configure(path):
    config = {k.upper(): v for k, v in dotenv_values(path, interpolate=False).items() if v}
    for key in ("JWT_SECRET", "S3_ACCESS_KEY", "S3_SECRET_KEY", "S3_BUCKET"):
        if not config.get(key) or "${" in config[key]:
            raise SystemExit(f"Missing or unresolved {key} in backend env file")
    secret = config["JWT_SECRET"]
    if len(secret) < 32 or secret.upper().startswith(("CHANGE", "REPLACE", "EXAMPLE")):
        raise SystemExit("A private JWT_SECRET of at least 32 characters is required")
    if config.get("CONTROL_DATABASE_URL"):
        db = make_url(config["CONTROL_DATABASE_URL"])
    else:
        db = URL.create("postgresql+asyncpg", username=config.get("POSTGRES_USER"),
                        password=config.get("POSTGRES_PASSWORD"),
                        database=config.get("CONTROL_DATABASE_NAME"))
    if not all((db.username, db.password, db.database)) or db.database == "postgres":
        raise SystemExit("Supply the existing control database name and credentials")
    if db.host not in (None, "postgres", "localhost", "127.0.0.1", "host.docker.internal", "::1"):
        raise SystemExit("Unexpected external control database. Review the backend env file")
    db = db.set(drivername="postgresql+asyncpg", host="postgres", port=5432)
    admin = make_url(config["POSTGRES_ADMIN_URL"]) if config.get("POSTGRES_ADMIN_URL") else db.set(database="postgres")
    admin = admin.set(drivername="postgresql+asyncpg", host="postgres", port=5432)
    redis = urlsplit(config.get("REDIS_URL", "redis://redis:6379/0"))
    auth = redis.netloc.rpartition("@")[0]
    redis_url = urlunsplit(("redis", (auth+"@" if auth else "")+"redis:6379", redis.path or "/0", redis.query, ""))
    # Forward only application settings. Never import arbitrary shell or runtime flags.
    for key, value in config.items():
        if key.startswith(("S3_", "JWT_", "SMTP_", "GOOGLE_", "GITHUB_", "TENANT_DATABASE_", "REDIS_KEY_")) or key == "EMAIL_ENABLED":
            os.environ.setdefault(key, value)
    os.environ.update(
        POSTGRES_HOST="postgres", POSTGRES_PORT="5432", POSTGRES_USER=db.username,
        POSTGRES_PASSWORD=db.password, CONTROL_DATABASE_NAME=db.database,
        CONTROL_DATABASE_URL=db.render_as_string(hide_password=False),
        POSTGRES_ADMIN_URL=admin.render_as_string(hide_password=False),
        REDIS_HOST="redis", REDIS_PORT="6379", REDIS_URL=redis_url,
        S3_ENDPOINT="http://objectstore:8333", S3_USE_SSL="false",
    )


if __name__ == "__main__":
    try:
        configure(Path("/run/backend.env"))
    except Exception:
        raise SystemExit("Check backend env file permissions and URL formats") from None
    if sys.argv[1:] == ["--check"]:
        from app.main import app
        print("Application configuration loaded")
        sys.exit(0)
    os.execvp("python", ["python", "-m", "uvicorn", "app.main:app",
                         "--host", "0.0.0.0", "--port", "18001"])
