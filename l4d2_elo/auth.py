import hashlib
from functools import wraps
from typing import Any, Dict

from flask import g, has_request_context, jsonify, session
from werkzeug.security import check_password_hash

from .config import USERS_FILE
from .utils import read_csv

ROLE_ORDER = {"user": 1, "moderator": 2, "admin": 3}
ROLE_LABELS = {"user": "Usuario", "moderator": "Moderador", "admin": "Administrador"}


def _cache_current_user(user: Dict[str, Any] | None) -> Dict[str, Any] | None:
    """Evita releer users.csv varias veces dentro de una misma solicitud."""
    if has_request_context():
        g._l5l_current_user = user
        g._l5l_current_user_resolved = True
    return user


def normalize_role(role: str | None) -> str:
    role = str(role or "user").strip().lower()
    return role if role in ROLE_ORDER else "user"


def role_level(role: str | None) -> int:
    return ROLE_ORDER.get(normalize_role(role), 0)


def public_user() -> Dict[str, Any]:
    return {
        "username": "Usuario",
        "role": "user",
        "role_label": ROLE_LABELS["user"],
        "authenticated": False,
    }


def _credential_version(password_hash: str) -> str:
    return hashlib.sha256(str(password_hash or "").encode("utf-8")).hexdigest()


def _stored_user(username: str) -> Dict[str, str] | None:
    target = str(username or "").strip().lower()
    return next(
        (row for row in read_csv(USERS_FILE) if str(row.get("username", "")).strip().lower() == target),
        None,
    )


def current_user() -> Dict[str, Any] | None:
    if has_request_context() and getattr(g, "_l5l_current_user_resolved", False):
        return getattr(g, "_l5l_current_user", None)
    user = session.get("user")
    if not user:
        return _cache_current_user(None)
    role = normalize_role(user.get("role"))
    if role == "user" and not bool(user.get("authenticated", False)):
        return _cache_current_user(public_user())
    stored = _stored_user(user.get("username", ""))
    valid = (
        stored is not None
        and str(stored.get("active", "1")) != "0"
        and normalize_role(stored.get("role")) == role
        and role in {"moderator", "admin"}
        and user.get("credential_version") == _credential_version(stored.get("password_hash", ""))
    )
    if not valid:
        session.pop("user", None)
        return _cache_current_user(None)
    return _cache_current_user({
        "username": stored.get("username", "Usuario"),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role.title()),
        "authenticated": True,
    })


def login_as_guest() -> None:
    # La temporada elegida pertenece a la identidad anterior del navegador.
    # Un usuario de solo lectura siempre comienza viendo la temporada actual.
    session.pop("selected_season_id", None)
    user = public_user()
    session["user"] = user
    _cache_current_user(user)


def login_as_staff(user_row: Dict[str, str], password: str) -> bool:
    if str(user_row.get("active", "1")) == "0":
        return False
    if not check_password_hash(user_row.get("password_hash", ""), password):
        return False
    role = normalize_role(user_row.get("role"))
    if role == "user":
        return False
    # Evita que una selección hecha como invitado (o por otra cuenta) se
    # transfiera al Moderador/Admin que acaba de iniciar sesión.
    session.pop("selected_season_id", None)
    session["user"] = {
        "username": user_row.get("username", ""),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role.title()),
        "authenticated": True,
        "credential_version": _credential_version(user_row.get("password_hash", "")),
    }
    _cache_current_user({
        "username": user_row.get("username", "Usuario"),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role.title()),
        "authenticated": True,
    })
    return True


def logout_user() -> None:
    session.pop("user", None)
    session.pop("selected_season_id", None)
    _cache_current_user(None)


def has_role(required_role: str) -> bool:
    user = current_user()
    if not user:
        return False
    return role_level(user.get("role")) >= role_level(required_role)


def fail_auth(message: str, status: int):
    return jsonify({"ok": False, "error": message}), status


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not current_user():
            return fail_auth("Debes ingresar como Usuario o iniciar sesión como Moderador/Admin.", 401)
        return fn(*args, **kwargs)
    return wrapper


def require_role(required_role: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user():
                return fail_auth("Debes iniciar sesión.", 401)
            if not has_role(required_role):
                return fail_auth("No tienes permisos para realizar esta acción.", 403)
            return fn(*args, **kwargs)
        return wrapper
    return decorator
