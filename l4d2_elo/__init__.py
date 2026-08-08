import os
import secrets
from pathlib import Path


def _load_local_env() -> None:
    """Carga variables desde .env sin requerir dependencias extra."""
    env_path = Path(__file__).resolve().parent.parent / ".env"
    if not env_path.exists():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def _configured_secret_key() -> str:
    value = os.getenv("L4D2_SECRET_KEY", "").strip()
    weak_values = {
        "cambia_esto_por_una_clave_larga_y_privada",
        "change-me",
        "changeme",
        "secret",
    }
    if len(value) < 32 or value in weak_values:
        return ""
    return value


def create_app():
    """Crea la aplicación Flask.

    Flask se importa aquí para que los módulos de lógica puedan probarse aunque
    la dependencia todavía no esté instalada.
    """
    from flask import Flask

    _load_local_env()
    environment = os.getenv("L4D2_ENV", "development").strip().lower()
    is_production = environment == "production"
    secret_key = _configured_secret_key()
    if not secret_key and is_production:
        raise RuntimeError(
            "L4D2_SECRET_KEY es obligatorio en producción y debe tener al menos 32 caracteres."
        )

    from .repository import ensure_data_files
    from .routes import bp

    ensure_data_files()
    app = Flask(__name__, template_folder="templates", static_folder="static")
    if not secret_key:
        secret_key = secrets.token_urlsafe(48)
        app.logger.warning("L4D2_SECRET_KEY no esta definido o no es seguro; se usara una clave temporal para esta ejecucion.")
    cookie_secure_raw = os.getenv("L4D2_COOKIE_SECURE")
    cookie_secure = is_production or cookie_secure_raw == "1"
    app.config.update(
        SECRET_KEY=secret_key,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE=os.getenv("L4D2_COOKIE_SAMESITE", "Lax"),
        SESSION_COOKIE_SECURE=cookie_secure,
    )
    app.register_blueprint(bp)
    return app
