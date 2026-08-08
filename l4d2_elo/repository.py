import csv
import json
from datetime import datetime
from typing import Any, Dict, List, Tuple

from .config import (
    CHAPTER_FIELDNAMES,
    CHAPTERS_FILE,
    DATA_DIR,
    DEFAULT_PLAYERS,
    DEFAULT_RULES,
    MATCH_FIELDNAMES,
    MATCHES_FILE,
    PLAYER_MATCH_FIELDNAMES,
    PLAYER_MATCH_FILE,
    PLAYERS_FILE,
    RESET_FIELDNAMES,
    RESET_FILE,
    RULES_FILE,
    SEASON_FIELDNAMES,
    SEASONS_FILE,
    SETTINGS_FIELDNAMES,
    SETTINGS_FILE,
    USERS_FILE,
    USER_FIELDNAMES,
    BOOSTERS_FILE,
    BOOSTER_FIELDNAMES,
    MAPS_FILE,
    MAP_FIELDNAMES,
    SANCTIONS_FILE,
    SANCTION_FIELDNAMES,
    SANCTION_TYPE_LABELS,
    SEASON_PLAYERS_FILE,
    SEASON_PLAYER_FIELDNAMES,
    AUDIT_FILE,
    AUDIT_FIELDNAMES,
    AUDIT_CHANGE_TYPES,
    INFO_DIR,
    UPLOADS_DIR,
    INFO_PAGES,
    MAX_BOOSTER_USES,
    MIN_STAFF_PASSWORD_LENGTH,
)
from werkzeug.security import generate_password_hash

from .models import Player
from .utils import (
    append_csv,
    create_csv_if_missing,
    fmt_delta,
    fmt_elo,
    read_csv,
    require_finite_integer,
    require_finite_number,
    split_players,
    to_float,
    write_csv,
)


def _players_snapshot() -> Dict[str, str]:
    snapshot: Dict[str, str] = {}
    for row in read_csv(PLAYERS_FILE):
        name = row.get("name", "").strip()
        if name:
            snapshot[name] = fmt_elo(to_float(row.get("elo")))
    return snapshot


def _initial_season_snapshot() -> Dict[str, str]:
    """Snapshot base para migrar proyectos viejos sin temporadas.

    Si players.csv ya tiene Elo actualizado por partidas existentes, restamos
    los deltas guardados para que Temporada 1 no duplique el historial.
    """
    totals: Dict[str, float] = {}
    for row in read_csv(PLAYER_MATCH_FILE):
        name = row.get("player", "").strip()
        if name:
            totals[name] = totals.get(name, 0.0) + to_float(row.get("total_delta"))
    snapshot: Dict[str, str] = {}
    for row in read_csv(PLAYERS_FILE):
        name = row.get("name", "").strip()
        if name:
            current = to_float(row.get("elo"))
            snapshot[name] = fmt_elo(current - totals.get(name, 0.0))
    return snapshot


def _ensure_columns(path, fieldnames: List[str], defaults: Dict[str, Any] | None = None) -> None:
    """Agrega columnas nuevas a CSV viejos sin perder datos."""
    defaults = defaults or {}
    if not path.exists():
        create_csv_if_missing(path, fieldnames)
        return
    rows = read_csv(path)
    with path.open("r", newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        try:
            current_header = next(reader)
        except StopIteration:
            current_header = []
    if current_header == fieldnames:
        return
    normalized_rows = []
    for row in rows:
        out = {}
        for field in fieldnames:
            value = row.get(field, defaults.get(field, ""))
            out[field] = value if value not in (None, "") else defaults.get(field, "")
        normalized_rows.append(out)
    write_csv(path, fieldnames, normalized_rows)



def _default_info_content(key: str, title: str) -> str:
    if key == "reglas":
        return f"""# {title}

## 1. Reglas generales

- 1.1. Cada partida debe registrarse con equipos del mismo tamaño.
- 1.2. El resultado final puede ser **Equipo A**, **Equipo B** o **Empate**.
- 1.3. Los puntajes por capítulo deben llenarse al terminar la campaña.

## 2. Ejemplo de tabla

| X | Columna 1 | Columna 2 | Columna 3 |
|---|---:|---:|---:|
| Caso A | +0.5 | -0.3 | Base |
| Caso B | +0.6 | -0.4 | Underdog |

> Edita este texto desde la sección Información con una cuenta Admin.
"""
    if key == "elo":
        return f"""# {title}

## 1. ¿Qué representa el ELO?

- 1.1. El ELO representa el rendimiento acumulado del jugador en la temporada.
- 1.2. Sube o baja según capítulos, roles especiales, ajustes manuales y potenciadores.
- 1.3. El sistema usa máximo un decimal en el Elo visible.
"""
    if key == "potenciadores":
        return f"""# {title}

## 1. Elo x2

- 1.1. Cada jugador tiene 5 usos por temporada.
- 1.2. El potenciador duplica el cambio total de Elo de la partida.
- 1.3. Si el cambio es negativo, también se duplica la pérdida.
- 1.4. No es acumulable entre temporadas.
"""
    if key == "sanciones":
        return f"""# {title}

## 1. Sanciones

- 1.1. Las sanciones pueden aplicarse con ajustes manuales de Elo.
- 1.2. Toda sanción debería quedar explicada para evitar confusiones.

| Motivo | Penalización sugerida | Observación |
|---|---:|---|
| Abandono | -0.3 | Revisar contexto |
| Toxicidad | -0.5 | Según gravedad |
"""
    return f"""# {title}

## 1. Otros

- 1.1. Espacio libre para agregar información adicional.
- 1.2. Puedes usar viñetas, tablas e imágenes.
"""


def _ensure_default_info_pages() -> None:
    for page in INFO_PAGES:
        path = INFO_DIR / f"{page['key']}.md"
        if not path.exists():
            path.write_text(_default_info_content(page['key'], page['title']), encoding="utf-8")


def _backfill_current_match_metadata() -> None:
    """Marca partidas V11 y conserva la copia de reglas para recálculos futuros."""
    current = next(
        (str(row.get("season_id")) for row in read_csv(SEASONS_FILE) if str(row.get("current", "0")) == "1"),
        "",
    )
    if not current:
        return
    rule_snapshot = {
        row.get("key", ""): to_float(row.get("value"), 0.0)
        for row in read_csv(RULES_FILE)
        if row.get("key")
    }
    rules_json = json.dumps(rule_snapshot, ensure_ascii=False, sort_keys=True)
    rows = read_csv(MATCHES_FILE)
    changed = False
    for row in rows:
        if str(row.get("season_id", "1")) != current:
            continue
        if str(row.get("calculation_version", "") or "legacy") == "legacy":
            row["calculation_version"] = "v11"
            changed = True
        if not str(row.get("rules_json", "")).strip():
            row["rules_json"] = rules_json
            changed = True
    if changed:
        write_csv(MATCHES_FILE, MATCH_FIELDNAMES, rows)


def _ensure_seed_memberships() -> None:
    """Crea las membresías básicas desde snapshots durante instalación/migración.

    Esta reparación ocurre únicamente al arrancar la aplicación. Los métodos de
    lectura nunca completan ni reescriben datos.
    """
    rows = read_csv(SEASON_PLAYERS_FILE)
    existing = {
        (str(row.get("season_id", "")), str(row.get("player", "")).strip().lower())
        for row in rows
        if str(row.get("season_id", "")).strip() and str(row.get("player", "")).strip()
    }
    changed = False
    for season in read_csv(SEASONS_FILE):
        season_id = str(season.get("season_id", "")).strip()
        if not season_id:
            continue
        try:
            snapshot = json.loads(season.get("start_elos_json") or "{}")
        except Exception:
            snapshot = {}
        if not isinstance(snapshot, dict):
            continue
        joined_at = str(season.get("created_at", "") or "")
        for player, elo in snapshot.items():
            name = str(player or "").strip()
            key = (season_id, name.lower())
            if not name or key in existing:
                continue
            rows.append({
                "season_id": season_id,
                "player": name,
                "initial_elo": fmt_elo(require_finite_number(
                    elo,
                    f"Elo inicial de {name}",
                    -100000,
                    100000,
                )),
                "joined_at": joined_at,
            })
            existing.add(key)
            changed = True
    if changed:
        rows.sort(key=lambda row: (
            int(row.get("season_id", 0) or 0),
            str(row.get("player", "")).lower(),
        ))
        write_csv(SEASON_PLAYERS_FILE, SEASON_PLAYER_FIELDNAMES, rows)


def ensure_data_files() -> None:
    DATA_DIR.mkdir(exist_ok=True)
    INFO_DIR.mkdir(parents=True, exist_ok=True)
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    _ensure_default_info_pages()
    if not PLAYERS_FILE.exists():
        with PLAYERS_FILE.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["name", "elo", "active"])
            writer.writeheader()
            for name, elo in DEFAULT_PLAYERS:
                writer.writerow({"name": name, "elo": fmt_elo(elo), "active": "1"})

    if not RULES_FILE.exists():
        with RULES_FILE.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["key", "value", "description"])
            writer.writeheader()
            for key, value, desc in DEFAULT_RULES:
                writer.writerow({"key": key, "value": value, "description": desc})

    # Temporadas. Las partidas antiguas pasan automáticamente a Temporada 1.
    if not SEASONS_FILE.exists():
        snapshot = _initial_season_snapshot()
        with SEASONS_FILE.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=SEASON_FIELDNAMES)
            writer.writeheader()
            writer.writerow({
                "season_id": "1",
                "name": "Temporada 1",
                "active": "1",
                "current": "1",
                "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "start_elos_json": json.dumps(snapshot, ensure_ascii=False),
                "end_elos_json": "",
            })

    if not SETTINGS_FILE.exists():
        write_csv(SETTINGS_FILE, SETTINGS_FIELDNAMES, [{"key": "selected_season_id", "value": "1"}])

    _ensure_columns(MATCHES_FILE, MATCH_FIELDNAMES, {
        "season_id": "1",
        "calculation_version": "legacy",
        "rules_json": "",
    })
    _ensure_columns(CHAPTERS_FILE, CHAPTER_FIELDNAMES, {"season_id": "1"})
    _ensure_columns(PLAYER_MATCH_FILE, PLAYER_MATCH_FIELDNAMES, {
        "season_id": "1",
        "sanction_no_elo_id": "",
    })
    _ensure_columns(RESET_FILE, RESET_FIELDNAMES, {"season_id": "1"})
    _ensure_columns(BOOSTERS_FILE, BOOSTER_FIELDNAMES, {"season_id": "1", "remaining_uses": str(MAX_BOOSTER_USES)})
    _ensure_columns(MAPS_FILE, MAP_FIELDNAMES, {"season_id": "1", "chapters": "5", "active": "1"})
    _ensure_columns(SANCTIONS_FILE, SANCTION_FIELDNAMES, {"season_id": "1", "matches_assigned": "0", "matches_remaining": "0", "elo_penalty": "0.00", "active": "1"})
    _ensure_columns(SEASONS_FILE, SEASON_FIELDNAMES, {"active": "1", "current": "0", "start_elos_json": "{}", "end_elos_json": ""})
    _ensure_columns(SEASON_PLAYERS_FILE, SEASON_PLAYER_FIELDNAMES)
    _ensure_columns(AUDIT_FILE, AUDIT_FIELDNAMES)
    _ensure_columns(SETTINGS_FILE, SETTINGS_FIELDNAMES)
    _ensure_seed_memberships()
    _backfill_current_match_metadata()

    # Usuarios del sistema. Los administradores se gestionan solo desde data/users.csv.
    if not USERS_FILE.exists():
        write_csv(USERS_FILE, USER_FIELDNAMES, [])
    else:
        _ensure_columns(USERS_FILE, USER_FIELDNAMES, {"active": "1", "role": "moderator"})


class EloRepository:
    """Capa de almacenamiento.

    Actualmente usa CSV para mantener el proyecto simple. Si luego quieres migrar a
    SQLite/PostgreSQL, esta clase es el lugar principal que se reemplaza.
    """

    def __init__(self):
        ensure_data_files()

    # Información editable
    def info_pages_meta(self) -> List[Dict[str, str]]:
        return [{"key": page["key"], "title": page["title"]} for page in INFO_PAGES]

    def _info_path(self, key: str):
        valid = {page["key"] for page in INFO_PAGES}
        if key not in valid:
            raise ValueError("La página de información no existe.")
        return INFO_DIR / f"{key}.md"

    def load_info_page(self, key: str) -> Dict[str, str]:
        path = self._info_path(str(key or ""))
        meta = next((p for p in INFO_PAGES if p["key"] == key), {"key": key, "title": key})
        return {"key": meta["key"], "title": meta["title"], "content": path.read_text(encoding="utf-8") if path.exists() else ""}

    def save_info_page(self, key: str, content: str) -> Dict[str, str]:
        path = self._info_path(str(key or ""))
        path.write_text(str(content or ""), encoding="utf-8")
        return self.load_info_page(str(key or ""))

    # Usuarios / login
    def load_users(self) -> List[Dict[str, str]]:
        return read_csv(USERS_FILE)

    def find_user(self, username: str) -> Dict[str, str] | None:
        username = str(username or "").strip().lower()
        return next((u for u in self.load_users() if str(u.get("username", "")).strip().lower() == username), None)

    def _validate_staff_credentials(self, username: str, password: str) -> Tuple[str, str]:
        username = str(username or "").strip()
        password = str(password or "")
        if not username:
            raise ValueError("Debes escribir el nombre de usuario.")
        if len(password) < MIN_STAFF_PASSWORD_LENGTH:
            raise ValueError(
                f"La contraseña debe tener al menos {MIN_STAFF_PASSWORD_LENGTH} caracteres."
            )
        return username, password

    def create_moderator(self, username: str, password: str) -> Dict[str, str]:
        username, password = self._validate_staff_credentials(username, password)
        users = self.load_users()
        if any(str(u.get("username", "")).strip().lower() == username.lower() for u in users):
            raise ValueError("Ya existe un usuario con ese nombre.")
        row = {
            "username": username,
            "password_hash": generate_password_hash(password),
            "role": "moderator",
            "active": "1",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        users.append(row)
        write_csv(USERS_FILE, USER_FIELDNAMES, users)
        return row

    def create_admin(self, username: str, password: str) -> Dict[str, str]:
        username, password = self._validate_staff_credentials(username, password)
        users = self.load_users()
        if any(str(u.get("username", "")).strip().lower() == username.lower() for u in users):
            raise ValueError("Ya existe un usuario con ese nombre.")
        row = {
            "username": username,
            "password_hash": generate_password_hash(password),
            "role": "admin",
            "active": "1",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        users.append(row)
        write_csv(USERS_FILE, USER_FIELDNAMES, users)
        return row

    def list_admins(self) -> List[Dict[str, str]]:
        return [
            {
                "username": row.get("username", ""),
                "active": "0" if str(row.get("active", "1")) == "0" else "1",
                "created_at": row.get("created_at", ""),
            }
            for row in self.load_users()
            if row.get("role") == "admin"
        ]

    def delete_admin_permanently(self, username: str) -> None:
        target = str(username or "").strip().lower()
        users = self.load_users()
        row = next(
            (item for item in users if str(item.get("username", "")).strip().lower() == target),
            None,
        )
        if not row or row.get("role") != "admin":
            raise ValueError("No se encontró el administrador.")
        active_admins = [
            item for item in users
            if item.get("role") == "admin" and str(item.get("active", "1")) != "0"
        ]
        if str(row.get("active", "1")) != "0" and len(active_admins) <= 1:
            raise ValueError(
                "No puedes eliminar el último administrador activo. Crea otro primero."
            )
        write_csv(USERS_FILE, USER_FIELDNAMES, [item for item in users if item is not row])

    def update_moderator(self, old_username: str, new_username: str, password: str | None = None) -> Dict[str, str]:
        old_key = str(old_username or "").strip().lower()
        new_username = str(new_username or "").strip()
        if not new_username:
            raise ValueError("Debes escribir el usuario del moderador.")
        users = self.load_users()
        target = None
        for row in users:
            if str(row.get("username", "")).strip().lower() == old_key:
                target = row
                break
        if not target or target.get("role") != "moderator":
            raise ValueError("No se encontró el moderador.")
        if new_username.lower() != old_key and any(str(u.get("username", "")).strip().lower() == new_username.lower() for u in users):
            raise ValueError("Ya existe un usuario con ese nombre.")
        target["username"] = new_username
        target["active"] = "1"
        if password is not None and str(password) != "":
            _, validated_password = self._validate_staff_credentials(new_username, str(password))
            target["password_hash"] = generate_password_hash(validated_password)
        write_csv(USERS_FILE, USER_FIELDNAMES, users)
        return target

    def delete_moderator_permanently(self, username: str) -> None:
        target = str(username or "").strip().lower()
        users = self.load_users()
        kept = []
        found = False
        for row in users:
            if str(row.get("username", "")).strip().lower() == target:
                if row.get("role") == "admin":
                    raise ValueError("Los administradores no se eliminan desde la interfaz.")
                if row.get("role") != "moderator":
                    raise ValueError("Solo se pueden eliminar moderadores desde esta sección.")
                found = True
                continue
            kept.append(row)
        if not found:
            raise ValueError("No se encontró el moderador.")
        write_csv(USERS_FILE, USER_FIELDNAMES, kept)

    # Auditoría append-only: no guarda objetivos, valores ni contraseñas.
    def append_audit(self, username: str, change_type: str) -> Dict[str, str]:
        username = str(username or "").strip()
        change_type = str(change_type or "").strip()
        if not username:
            raise ValueError("Usuario inválido para el registro de auditoría.")
        if change_type not in AUDIT_CHANGE_TYPES:
            raise ValueError("Tipo de cambio inválido para el registro de auditoría.")
        ids = [
            int(row.get("audit_id", 0))
            for row in read_csv(AUDIT_FILE)
            if str(row.get("audit_id", "")).isdigit()
        ]
        now = datetime.now().astimezone()
        row = {
            "audit_id": str(max(ids, default=0) + 1),
            "username": username,
            "date": now.strftime("%Y-%m-%d"),
            "time": now.strftime("%H:%M:%S%z"),
            "change_type": change_type,
        }
        append_csv(AUDIT_FILE, AUDIT_FIELDNAMES, [row])
        return row

    def load_audit_log(self, limit: Any | None = None) -> List[Dict[str, str]]:
        rows = read_csv(AUDIT_FILE)
        rows.sort(key=lambda row: int(row.get("audit_id", 0) or 0), reverse=True)
        if limit is None:
            return rows
        value = require_finite_integer(limit, "límite de auditoría", 1, 1000)
        return rows[:value]

    # Jugadores y reglas
    def load_players(self, active_only: bool = False) -> List[Player]:
        players: List[Player] = []
        for row in read_csv(PLAYERS_FILE):
            active = str(row.get("active", "1")).strip() != "0"
            if active_only and not active:
                continue
            name = row.get("name", "").strip()
            if name:
                players.append(Player(name, require_finite_number(row.get("elo"), f"Elo de {name}", -100000, 100000), active))
        return players

    def save_players(self, players: List[Player]) -> None:
        rows = [
            {
                "name": p.name,
                "elo": fmt_elo(require_finite_number(p.elo, f"Elo de {p.name}", -100000, 100000)),
                "active": "1" if p.active else "0",
            }
            for p in players
        ]
        write_csv(PLAYERS_FILE, ["name", "elo", "active"], rows)

    def delete_player_permanently(self, name: str) -> None:
        """Elimina al jugador de players.csv sin borrar sus registros históricos.

        El historial de partidas se conserva para no dañar temporadas pasadas.
        """
        target = str(name or "").strip().lower()
        players = self.load_players(active_only=False)
        kept = [p for p in players if p.name.strip().lower() != target]
        if len(kept) == len(players):
            raise ValueError("No se encontró el jugador.")
        self.save_players(kept)
        self.prune_orphan_boosters()

    # Membresías históricas por temporada
    def _normalize_season_player_rows(
        self,
        rows: List[Dict[str, Any]],
    ) -> List[Dict[str, str]]:
        normalized: List[Dict[str, str]] = []
        seen = set()
        for row in rows:
            season_id = str(row.get("season_id", "") or "").strip()
            player = str(row.get("player", "") or "").strip()
            if not season_id or not player:
                continue
            key = (season_id, player.lower())
            if key in seen:
                continue
            seen.add(key)
            normalized.append({
                "season_id": season_id,
                "player": player,
                "initial_elo": fmt_elo(require_finite_number(
                    row.get("initial_elo"),
                    f"Elo inicial de {player}",
                    -100000,
                    100000,
                )),
                "joined_at": str(row.get("joined_at", "") or ""),
            })
        normalized.sort(key=lambda row: (
            int(row.get("season_id", 0) or 0),
            str(row.get("player", "")).lower(),
        ))
        return normalized

    def load_season_players(
        self,
        season_id: Any | None = None,
    ) -> List[Dict[str, str]]:
        rows = self._normalize_season_player_rows(read_csv(SEASON_PLAYERS_FILE))
        if season_id is not None:
            target = str(season_id)
            rows = [row for row in rows if str(row.get("season_id")) == target]
        return rows

    def save_season_players(self, rows: List[Dict[str, Any]]) -> None:
        write_csv(
            SEASON_PLAYERS_FILE,
            SEASON_PLAYER_FIELDNAMES,
            self._normalize_season_player_rows(rows),
        )

    def season_player_names(
        self,
        season_id: Any,
        at_date: str | None = None,
    ) -> List[str]:
        rows = self.load_season_players(season_id)
        if at_date is not None:
            target_text = str(at_date).strip()
            try:
                target_date = datetime.fromisoformat(target_text)
                if len(target_text) == 10:
                    target_date = target_date.replace(
                        hour=23,
                        minute=59,
                        second=59,
                        microsecond=999999,
                    )
            except ValueError as exc:
                raise ValueError("Fecha de partida inválida.") from exc
            eligible = []
            for row in rows:
                joined_text = str(row.get("joined_at", "")).strip()
                if not joined_text:
                    eligible.append(row)
                    continue
                try:
                    joined_at = datetime.fromisoformat(joined_text)
                except ValueError as exc:
                    raise ValueError(
                        f"Fecha de membresía inválida para {row.get('player', '')}."
                    ) from exc
                if joined_at <= target_date:
                    eligible.append(row)
            rows = eligible
        return [row["player"] for row in rows]

    def add_season_player(
        self,
        season_id: Any,
        player: str,
        initial_elo: Any,
        joined_at: str | None = None,
    ) -> Dict[str, str]:
        season_id = str(season_id)
        player = str(player or "").strip()
        if not any(
            str(season.get("season_id")) == season_id
            for season in self.load_seasons()
        ):
            raise ValueError("No se encontró la temporada.")
        if not player:
            raise ValueError("Jugador inválido para la membresía de temporada.")
        rows = self.load_season_players()
        if any(
            str(row.get("season_id")) == season_id
            and str(row.get("player", "")).strip().lower() == player.lower()
            for row in rows
        ):
            raise ValueError("El jugador ya pertenece a esta temporada.")
        row = {
            "season_id": season_id,
            "player": player,
            "initial_elo": fmt_elo(require_finite_number(
                initial_elo,
                f"Elo inicial de {player}",
                -100000,
                100000,
            )),
            "joined_at": str(joined_at or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        }
        rows.append(row)
        self.save_season_players(rows)
        return row

    def rename_player_in_season_memberships(
        self,
        old_name: str,
        new_name: str,
    ) -> None:
        rows = self.load_season_players()
        changed = False
        target = str(old_name or "").strip().lower()
        for row in rows:
            if str(row.get("player", "")).strip().lower() == target:
                row["player"] = new_name
                changed = True
        if changed:
            self.save_season_players(rows)


    # Mapas por temporada
    def _normalize_map_rows(self, rows: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        normalized: List[Dict[str, str]] = []
        seen_ids = set()
        for row in rows:
            season_id = str(row.get("season_id", "1") or "1")
            map_id = str(row.get("map_id", "") or "").strip()
            name = str(row.get("name", "") or "").strip()
            if not map_id or not name:
                continue
            if map_id in seen_ids:
                continue
            seen_ids.add(map_id)
            chapters = require_finite_integer(row.get("chapters", 5), "cantidad de capítulos", 1, 20)
            active = "0" if str(row.get("active", "1")).strip() == "0" else "1"
            normalized.append({
                "season_id": season_id,
                "map_id": map_id,
                "name": name,
                "chapters": str(chapters),
                "active": active,
            })
        normalized.sort(key=lambda r: (int(r.get("season_id", 0) or 0), str(r.get("name", "")).lower()))
        return normalized

    def load_maps(self, season_id: Any | None = None, active_only: bool = False) -> List[Dict[str, str]]:
        rows = self._normalize_map_rows(read_csv(MAPS_FILE))
        if season_id is not None:
            sid = str(season_id)
            rows = [r for r in rows if str(r.get("season_id", "1")) == sid]
        if active_only:
            rows = [r for r in rows if str(r.get("active", "1")) != "0"]
        rows.sort(key=lambda r: str(r.get("name", "")).lower())
        return rows

    def next_map_id(self) -> int:
        ids = [int(r.get("map_id")) for r in read_csv(MAPS_FILE) if str(r.get("map_id", "")).isdigit()]
        return max(ids, default=0) + 1

    def find_map(self, map_id: Any, season_id: Any | None = None) -> Dict[str, str] | None:
        target = str(map_id or "").strip()
        return next(
            (r for r in self.load_maps(season_id) if str(r.get("map_id")) == target),
            None,
        )

    def create_map(self, season_id: Any, name: str, chapters: Any, active: bool = True) -> Dict[str, str]:
        season_id = str(season_id)
        if not isinstance(active, bool):
            raise ValueError("Valor inválido para el estado activo del mapa.")
        if not any(str(s.get("season_id")) == season_id for s in self.load_seasons()):
            raise ValueError("No existe la temporada seleccionada.")
        name = str(name or "").strip()
        if not name:
            raise ValueError("Debes escribir el nombre del mapa.")
        value = require_finite_integer(chapters, "cantidad de capítulos", 1, 20)
        rows = self.load_maps()
        if any(str(r.get("season_id")) == season_id and str(r.get("name", "")).strip().lower() == name.lower() for r in rows):
            raise ValueError("Ya existe un mapa con ese nombre en esta temporada.")
        row = {
            "season_id": season_id,
            "map_id": str(self.next_map_id()),
            "name": name,
            "chapters": str(value),
            "active": "1" if active else "0",
        }
        rows.append(row)
        write_csv(MAPS_FILE, MAP_FIELDNAMES, self._normalize_map_rows(rows))
        return row

    def update_map(
        self,
        map_id: Any,
        name: str,
        chapters: Any,
        active: bool = True,
        season_id: Any | None = None,
    ) -> Dict[str, str]:
        target = str(map_id or "").strip()
        if not isinstance(active, bool):
            raise ValueError("Valor inválido para el estado activo del mapa.")
        rows = self.load_maps()
        row = next((
            r for r in rows
            if str(r.get("map_id")) == target
            and (
                season_id is None
                or str(r.get("season_id")) == str(season_id)
            )
        ), None)
        if not row:
            raise ValueError("No se encontró el mapa en la temporada seleccionada.")
        name = str(name or "").strip()
        if not name:
            raise ValueError("El nombre del mapa no puede estar vacío.")
        value = require_finite_integer(chapters, "cantidad de capítulos", 1, 20)
        if any(str(r.get("map_id")) != target and str(r.get("season_id")) == str(row.get("season_id")) and str(r.get("name", "")).strip().lower() == name.lower() for r in rows):
            raise ValueError("Ya existe otro mapa con ese nombre en esta temporada.")
        row["name"] = name
        row["chapters"] = str(value)
        row["active"] = "1" if active else "0"
        write_csv(MAPS_FILE, MAP_FIELDNAMES, self._normalize_map_rows(rows))
        return row

    def delete_map_permanently(
        self,
        map_id: Any,
        season_id: Any | None = None,
    ) -> None:
        target = str(map_id or "").strip()
        rows = self.load_maps()
        kept = [
            row for row in rows
            if not (
                str(row.get("map_id")) == target
                and (
                    season_id is None
                    or str(row.get("season_id")) == str(season_id)
                )
            )
        ]
        if len(kept) == len(rows):
            raise ValueError("No se encontró el mapa en la temporada seleccionada.")
        write_csv(MAPS_FILE, MAP_FIELDNAMES, kept)


    # Sanciones
    def _normalize_sanction_rows(self, rows: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        normalized: List[Dict[str, str]] = []
        seen = set()
        for row in rows:
            sanction_id = str(row.get("sanction_id", "") or "").strip()
            player = str(row.get("player", "") or "").strip()
            if not sanction_id or not player:
                continue
            if sanction_id in seen:
                continue
            seen.add(sanction_id)
            stype = str(row.get("type", "") or "").strip()
            type_label = SANCTION_TYPE_LABELS.get(stype, str(row.get("type_label", stype) or stype))
            assigned = require_finite_integer(row.get("matches_assigned", 0), "partidas asignadas", 0, 1000)
            remaining = require_finite_integer(row.get("matches_remaining", 0), "partidas restantes", 0, 1000)
            elo_penalty = require_finite_number(row.get("elo_penalty", 0.0), "ajuste de Elo", -1000, 1000)
            active = "0" if str(row.get("active", "1")).strip() == "0" else "1"
            if stype == "no_elo_matches" and remaining <= 0:
                active = "0"
            normalized.append({
                "season_id": str(row.get("season_id", "1") or "1"),
                "sanction_id": sanction_id,
                "date": str(row.get("date", "") or ""),
                "player": player,
                "type": stype,
                "type_label": type_label,
                "matches_assigned": str(assigned),
                "matches_remaining": str(remaining),
                "elo_penalty": fmt_delta(elo_penalty),
                "reason": str(row.get("reason", "") or ""),
                "created_by": str(row.get("created_by", "") or ""),
                "active": active,
            })
        normalized.sort(key=lambda r: (int(r.get("season_id", 0) or 0), int(r.get("sanction_id", 0) or 0)))
        return normalized

    def load_sanctions(self, season_id: Any | None = None, player: str | None = None, active_only: bool = False) -> List[Dict[str, str]]:
        rows = self._normalize_sanction_rows(read_csv(SANCTIONS_FILE))
        if season_id is not None:
            sid = str(season_id)
            rows = [r for r in rows if str(r.get("season_id", "1")) == sid]
        if player:
            target = str(player).strip().lower()
            rows = [r for r in rows if str(r.get("player", "")).strip().lower() == target]
        if active_only:
            rows = [r for r in rows if str(r.get("active", "1")) != "0"]
        rows.sort(key=lambda r: int(r.get("sanction_id", 0) or 0), reverse=True)
        return rows

    def save_sanctions(self, rows: List[Dict[str, Any]]) -> None:
        write_csv(SANCTIONS_FILE, SANCTION_FIELDNAMES, self._normalize_sanction_rows(rows))

    def next_sanction_id(self) -> int:
        ids = [int(r.get("sanction_id")) for r in read_csv(SANCTIONS_FILE) if str(r.get("sanction_id", "")).isdigit()]
        return max(ids, default=0) + 1

    def create_sanction(self, season_id: Any, player: str, sanction_type: str, matches: Any = 0, elo_penalty: Any = 0, reason: str = "", created_by: str = "") -> Dict[str, str]:
        season_id = str(season_id)
        player = str(player or "").strip()
        sanction_type = str(sanction_type or "").strip()
        if not player:
            raise ValueError("Debes seleccionar un jugador.")
        if sanction_type not in SANCTION_TYPE_LABELS:
            raise ValueError("Tipo de sanción inválido.")
        active_names = {p.name for p in self.load_players(active_only=True)}
        if player not in active_names:
            raise ValueError("Solo puedes sancionar jugadores activos.")
        if player.lower() not in {
            name.lower() for name in self.season_player_names(season_id)
        }:
            raise ValueError("El jugador no pertenece a la temporada seleccionada.")
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("Debes escribir el motivo de la sanción.")
        matches_assigned = 0
        matches_remaining = 0
        elo_value = 0.0
        if sanction_type == "no_elo_matches":
            matches_assigned = require_finite_integer(matches, "cantidad de partidas", 1, 1000)
            matches_remaining = matches_assigned
        elif sanction_type in {"elo_penalty", "elo_bonus"}:
            elo_value = require_finite_number(elo_penalty, "ajuste de Elo", 0.01, 1000)
        row = {
            "season_id": season_id,
            "sanction_id": str(self.next_sanction_id()),
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
            "player": player,
            "type": sanction_type,
            "type_label": SANCTION_TYPE_LABELS[sanction_type],
            "matches_assigned": str(matches_assigned),
            "matches_remaining": str(matches_remaining),
            "elo_penalty": fmt_delta(-elo_value if sanction_type == "elo_penalty" else elo_value if sanction_type == "elo_bonus" else 0.0),
            "reason": reason,
            "created_by": created_by,
            "active": "1" if sanction_type == "no_elo_matches" else "0",
        }
        rows = self.load_sanctions()
        rows.append(row)
        write_csv(SANCTIONS_FILE, SANCTION_FIELDNAMES, self._normalize_sanction_rows(rows))
        return row

    def get_sanction(self, sanction_id: Any) -> Dict[str, str] | None:
        sid = str(sanction_id)
        for row in self.load_sanctions():
            if str(row.get("sanction_id", "")) == sid:
                return row
        return None

    def update_sanction(self, sanction_id: Any, player: str, sanction_type: str, matches: Any = 0, elo_penalty: Any = 0, reason: str = "") -> Tuple[Dict[str, str], Dict[str, str]]:
        """Edita una sanción existente.

        El motor de servicios recalcula desde la fecha original y redistribuye
        cronológicamente sus usos en las partidas posteriores.
        """
        sid = str(sanction_id)
        player = str(player or "").strip()
        sanction_type = str(sanction_type or "").strip()
        if not sid:
            raise ValueError("Sanción inválida.")
        if not player:
            raise ValueError("Debes seleccionar un jugador.")
        if sanction_type not in SANCTION_TYPE_LABELS:
            raise ValueError("Tipo de sanción inválido.")
        reason = str(reason or "").strip()
        if not reason:
            raise ValueError("Debes escribir el motivo de la sanción.")

        rows = self.load_sanctions()
        index = next((i for i, r in enumerate(rows) if str(r.get("sanction_id", "")) == sid), None)
        if index is None:
            raise ValueError("La sanción no existe.")
        old_row = dict(rows[index])
        if player not in self.season_player_names(old_row.get("season_id", "1")):
            raise ValueError("El jugador no pertenece a la temporada de la sanción.")

        matches_assigned = 0
        matches_remaining = 0
        elo_value = 0.0
        active = "0"
        if sanction_type == "no_elo_matches":
            matches_assigned = require_finite_integer(matches, "cantidad de partidas", 1, 1000)
            if old_row.get("type") == "no_elo_matches" and str(old_row.get("player", "")).strip().lower() == player.lower():
                old_assigned = int(round(to_float(old_row.get("matches_assigned"), 0)))
                old_remaining = int(round(to_float(old_row.get("matches_remaining"), 0)))
                already_used = max(0, old_assigned - old_remaining)
            else:
                already_used = 0
            matches_remaining = max(0, matches_assigned - already_used)
            active = "1" if matches_remaining > 0 else "0"
        elif sanction_type in {"elo_penalty", "elo_bonus"}:
            elo_value = require_finite_number(elo_penalty, "ajuste de Elo", 0.01, 1000)

        rows[index].update({
            "player": player,
            "type": sanction_type,
            "type_label": SANCTION_TYPE_LABELS[sanction_type],
            "matches_assigned": str(matches_assigned),
            "matches_remaining": str(matches_remaining),
            "elo_penalty": fmt_delta(-elo_value if sanction_type == "elo_penalty" else elo_value if sanction_type == "elo_bonus" else 0.0),
            "reason": reason,
            "active": active,
        })
        new_rows = self._normalize_sanction_rows(rows)
        write_csv(SANCTIONS_FILE, SANCTION_FIELDNAMES, new_rows)
        new_row = next((r for r in new_rows if str(r.get("sanction_id", "")) == sid), rows[index])
        return old_row, new_row

    def delete_sanction(self, sanction_id: Any) -> Dict[str, str]:
        sid = str(sanction_id)
        rows = self.load_sanctions()
        old_row = None
        kept = []
        for row in rows:
            if str(row.get("sanction_id", "")) == sid:
                old_row = row
            else:
                kept.append(row)
        if old_row is None:
            raise ValueError("La sanción no existe.")
        write_csv(SANCTIONS_FILE, SANCTION_FIELDNAMES, self._normalize_sanction_rows(kept))
        return old_row

    def active_no_elo_players(
        self,
        season_id: Any,
        sanctions: List[Dict[str, Any]] | None = None,
    ) -> Dict[str, int]:
        out: Dict[str, int] = {}
        selected = str(season_id)
        rows = sanctions if sanctions is not None else self.load_sanctions(season_id=selected)
        for row in rows:
            if str(row.get("season_id", "1")) != selected or str(row.get("active", "1")) == "0":
                continue
            if row.get("type") != "no_elo_matches":
                continue
            remaining = int(round(to_float(row.get("matches_remaining"), 0)))
            if remaining > 0:
                out[row.get("player", "")] = out.get(row.get("player", ""), 0) + remaining
        return {k: v for k, v in out.items() if k}

    def no_elo_usage_counts(self, season_id: Any | None = None) -> Dict[str, int]:
        counts: Dict[str, int] = {}
        for row in self.load_all_player_match_rows(season_id):
            applied = str(row.get("sanction_no_elo_applied", "0")) == "1"
            sanction_id = str(row.get("sanction_no_elo_id", "") or "").strip()
            if applied != bool(sanction_id):
                raise ValueError(
                    "Hay un uso de sanción sin ELO que no conserva un ID exacto."
                )
            if sanction_id:
                counts[sanction_id] = counts.get(sanction_id, 0) + 1
        return counts

    def sync_no_elo_sanction_balances(
        self,
        season_id: Any | None = None,
    ) -> Dict[str, int]:
        """Deriva saldo/estado desde los usos enlazados por sanction_id."""
        target_season = None if season_id is None else str(season_id)
        sanctions = self.load_sanctions()
        by_id = {str(row.get("sanction_id")): row for row in sanctions}
        usage_counts = self.no_elo_usage_counts(target_season)

        for adjustment in self.load_all_player_match_rows(target_season):
            sanction_id = str(
                adjustment.get("sanction_no_elo_id", "") or ""
            ).strip()
            if not sanction_id:
                continue
            sanction = by_id.get(sanction_id)
            if (
                not sanction
                or sanction.get("type") != "no_elo_matches"
                or str(sanction.get("season_id")) != str(adjustment.get("season_id"))
                or str(sanction.get("player", "")).strip().lower()
                != str(adjustment.get("player", "")).strip().lower()
            ):
                raise ValueError(
                    f"El uso de sanción {sanction_id} no coincide con su jugador o temporada."
                )

        balances: Dict[str, int] = {}
        changed = False
        for row in sanctions:
            if row.get("type") != "no_elo_matches":
                continue
            if target_season is not None and str(row.get("season_id")) != target_season:
                continue
            sanction_id = str(row.get("sanction_id"))
            assigned = require_finite_integer(
                row.get("matches_assigned", 0),
                "partidas asignadas",
                0,
                1000,
            )
            used = usage_counts.get(sanction_id, 0)
            if used > assigned:
                raise ValueError(
                    f"La sanción #{sanction_id} tiene {used} usos para una capacidad de {assigned}."
                )
            remaining = assigned - used
            active = "1" if remaining > 0 else "0"
            balances[sanction_id] = remaining
            if (
                str(row.get("matches_remaining", "")) != str(remaining)
                or str(row.get("active", "")) != active
            ):
                row["matches_remaining"] = str(remaining)
                row["active"] = active
                changed = True
        if changed:
            self.save_sanctions(sanctions)
        return balances

    def allocate_no_elo_assignments(
        self,
        season_id: Any,
        players: List[str],
        match_date: str,
    ) -> Dict[str, str]:
        """Reserva en memoria el uso FIFO elegible para una partida nueva."""
        season_id = str(season_id)
        self.sync_no_elo_sanction_balances(season_id)
        sanctions = [
            row for row in self.load_sanctions(season_id)
            if row.get("type") == "no_elo_matches"
            and str(row.get("date", "")) < str(match_date)
        ]
        sanctions.sort(key=lambda row: (
            str(row.get("date", "")),
            int(row.get("sanction_id", 0) or 0),
        ))
        remaining = {
            str(row.get("sanction_id")): int(row.get("matches_remaining", 0) or 0)
            for row in sanctions
        }
        assignments: Dict[str, str] = {}
        for player in players:
            candidates = [
                row for row in sanctions
                if str(row.get("player", "")).strip().lower() == str(player).strip().lower()
                and remaining.get(str(row.get("sanction_id")), 0) > 0
            ]
            if not candidates:
                continue
            sanction_id = str(candidates[0].get("sanction_id"))
            assignments[player] = sanction_id
            remaining[sanction_id] -= 1
        return assignments

    def sanction_elo_penalty_total(self, season_id: Any, player: str | None = None) -> Dict[str, float]:
        totals: Dict[str, float] = {}
        for row in self.load_sanctions(season_id=season_id, player=player):
            if row.get("type") in {"elo_penalty", "elo_bonus"}:
                name = row.get("player", "")
                totals[name] = totals.get(name, 0.0) + to_float(row.get("elo_penalty"), 0.0)
        return totals

    def rename_player_in_sanctions(self, old_name: str, new_name: str) -> None:
        rows = read_csv(SANCTIONS_FILE)
        changed = False
        for row in rows:
            if str(row.get("player", "")).strip().lower() == str(old_name or "").strip().lower():
                row["player"] = new_name
                changed = True
        if changed:
            write_csv(SANCTIONS_FILE, SANCTION_FIELDNAMES, self._normalize_sanction_rows(rows))

    # Potenciadores de Elo x2
    def _normalize_booster_rows(self, rows: List[Dict[str, Any]]) -> List[Dict[str, str]]:
        normalized = []
        seen = set()
        for row in rows:
            season_id = str(row.get("season_id", "1") or "1")
            player = str(row.get("player", "")).strip()
            if not player:
                continue
            key = (season_id, player.lower())
            if key in seen:
                continue
            seen.add(key)
            remaining = require_finite_integer(row.get("remaining_uses", MAX_BOOSTER_USES), "usos del potenciador", 0, MAX_BOOSTER_USES)
            normalized.append({"season_id": season_id, "player": player, "remaining_uses": str(remaining)})
        return normalized

    def ensure_boosters_for_season(self, season_id: Any) -> None:
        season_id = str(season_id)
        original_rows = read_csv(BOOSTERS_FILE)
        memberships = self.load_season_players()
        valid_keys = {
            (str(row.get("season_id")), str(row.get("player", "")).strip().lower())
            for row in memberships
        }
        rows = [
            row for row in self._normalize_booster_rows(original_rows)
            if (
                str(row.get("season_id")),
                str(row.get("player", "")).strip().lower(),
            ) in valid_keys
        ]
        existing = {(str(r.get("season_id")), str(r.get("player", "")).strip().lower()) for r in rows}
        changed = rows != original_rows
        for membership in self.load_season_players(season_id):
            player = str(membership.get("player", "")).strip()
            key = (season_id, player.lower())
            if key not in existing:
                rows.append({
                    "season_id": season_id,
                    "player": player,
                    "remaining_uses": str(MAX_BOOSTER_USES),
                })
                existing.add(key)
                changed = True
        if changed:
            write_csv(BOOSTERS_FILE, BOOSTER_FIELDNAMES, rows)

    def prune_orphan_boosters(self) -> int:
        original_rows = read_csv(BOOSTERS_FILE)
        valid_keys = {
            (str(row.get("season_id")), str(row.get("player", "")).strip().lower())
            for row in self.load_season_players()
        }
        rows = [
            row for row in self._normalize_booster_rows(original_rows)
            if (
                str(row.get("season_id")),
                str(row.get("player", "")).strip().lower(),
            ) in valid_keys
        ]
        if rows != original_rows:
            write_csv(BOOSTERS_FILE, BOOSTER_FIELDNAMES, rows)
        return len(original_rows) - len(rows)

    def load_boosters(self, season_id: Any) -> Dict[str, int]:
        season_id = str(season_id)
        out: Dict[str, int] = {
            row.get("player", ""): MAX_BOOSTER_USES
            for row in self.load_season_players(season_id)
            if row.get("player")
        }
        for row in self._normalize_booster_rows(read_csv(BOOSTERS_FILE)):
            if str(row.get("season_id", "1")) != season_id:
                continue
            player = str(row.get("player", "")).strip()
            if player:
                out[player] = int(max(0, min(MAX_BOOSTER_USES, round(to_float(row.get("remaining_uses"), MAX_BOOSTER_USES)))))
        return out

    def set_booster_remaining(self, season_id: Any, player: str, remaining: Any) -> None:
        season_id = str(season_id)
        player = str(player or "").strip()
        if not player:
            raise ValueError("Jugador inválido para potenciadores.")
        if player.lower() not in {
            name.lower() for name in self.season_player_names(season_id)
        }:
            raise ValueError("El jugador no pertenece a esta temporada.")
        value = require_finite_integer(remaining, "usos del potenciador", 0, MAX_BOOSTER_USES)
        self.ensure_boosters_for_season(season_id)
        rows = self._normalize_booster_rows(read_csv(BOOSTERS_FILE))
        found = False
        for row in rows:
            if str(row.get("season_id")) == season_id and str(row.get("player", "")).strip().lower() == player.lower():
                row["player"] = player
                row["remaining_uses"] = str(value)
                found = True
                break
        if not found:
            rows.append({"season_id": season_id, "player": player, "remaining_uses": str(value)})
        write_csv(BOOSTERS_FILE, BOOSTER_FIELDNAMES, rows)

    def apply_booster_usage_change(self, season_id: Any, old_used: List[str] | None = None, new_used: List[str] | None = None) -> None:
        """Reembolsa potenciadores viejos y cobra los nuevos de forma atómica."""
        season_id = str(season_id)
        old_used = list(dict.fromkeys([str(x).strip() for x in (old_used or []) if str(x).strip()]))
        new_used = list(dict.fromkeys([str(x).strip() for x in (new_used or []) if str(x).strip()]))
        member_names = {
            name.lower() for name in self.season_player_names(season_id)
        }
        invalid = [
            player for player in old_used + new_used
            if player.lower() not in member_names
        ]
        if invalid:
            raise ValueError(
                f"Hay jugadores sin membresía de temporada: {', '.join(dict.fromkeys(invalid))}"
            )
        self.ensure_boosters_for_season(season_id)
        rows = self._normalize_booster_rows(read_csv(BOOSTERS_FILE))
        index = {(str(r.get("season_id")), str(r.get("player", "")).strip().lower()): r for r in rows}
        for player in old_used + new_used:
            key = (season_id, player.lower())
            if key not in index:
                row = {"season_id": season_id, "player": player, "remaining_uses": str(MAX_BOOSTER_USES)}
                rows.append(row)
                index[key] = row
        # Reembolso por edición/borrado
        for player in old_used:
            row = index[(season_id, player.lower())]
            row["remaining_uses"] = str(min(MAX_BOOSTER_USES, int(row.get("remaining_uses", MAX_BOOSTER_USES)) + 1))
        # Validación y cobro de nuevos usos
        for player in new_used:
            row = index[(season_id, player.lower())]
            remaining = int(row.get("remaining_uses", MAX_BOOSTER_USES))
            if remaining <= 0:
                raise ValueError(f"{player} no tiene usos disponibles de Elo x2 en esta temporada.")
            row["remaining_uses"] = str(remaining - 1)
        write_csv(BOOSTERS_FILE, BOOSTER_FIELDNAMES, rows)

    def rename_player_in_boosters(self, old_name: str, new_name: str) -> None:
        rows = read_csv(BOOSTERS_FILE)
        changed = False
        for row in rows:
            if str(row.get("player", "")).strip().lower() == str(old_name or "").strip().lower():
                row["player"] = new_name
                changed = True
        if changed:
            write_csv(BOOSTERS_FILE, BOOSTER_FIELDNAMES, self._normalize_booster_rows(rows))

    def load_rules(self) -> Tuple[Dict[str, float], Dict[str, str]]:
        rules: Dict[str, float] = {}
        descriptions: Dict[str, str] = {}
        for row in read_csv(RULES_FILE):
            key = row.get("key", "")
            if key:
                minimum, maximum = (0, 100000) if key.startswith("rank_") else (-1000, 1000)
                rules[key] = require_finite_number(row.get("value"), f"regla {key}", minimum, maximum)
                descriptions[key] = row.get("description", "")
        for key, value, desc in DEFAULT_RULES:
            if key not in rules:
                rules[key] = float(value)
                descriptions[key] = desc
        return rules, descriptions

    def save_rules(self, rules: Dict[str, float], descriptions: Dict[str, str]) -> None:
        rows = []
        for key, default_value, default_desc in DEFAULT_RULES:
            minimum, maximum = (0, 100000) if key.startswith("rank_") else (-1000, 1000)
            value = require_finite_number(rules.get(key, default_value), f"regla {key}", minimum, maximum)
            rows.append({
                "key": key,
                "value": value,
                "description": descriptions.get(key, default_desc),
            })
        write_csv(RULES_FILE, ["key", "value", "description"], rows)

    # Temporadas
    def load_seasons(self) -> List[Dict[str, str]]:
        rows = read_csv(SEASONS_FILE)
        rows.sort(key=lambda r: int(r.get("season_id", 0) or 0), reverse=True)
        return rows

    def save_seasons(self, seasons: List[Dict[str, Any]]) -> None:
        seasons.sort(key=lambda r: int(r.get("season_id", 0) or 0))
        write_csv(SEASONS_FILE, SEASON_FIELDNAMES, seasons)

    def current_season_id(self) -> str:
        seasons = self.load_seasons()
        current = next((s for s in seasons if str(s.get("current", "0")) == "1"), None)
        return str(current.get("season_id", "1")) if current else "1"

    def selected_season_id(self) -> str:
        """Compatibilidad fuera de una petición: usa siempre la temporada actual."""
        return self.current_season_id()

    def set_selected_season_id(self, season_id: Any) -> None:
        season_id = str(season_id)
        if not any(str(s.get("season_id")) == season_id for s in self.load_seasons()):
            raise ValueError("No existe la temporada seleccionada.")

    def rename_season(self, season_id: Any, name: str) -> None:
        season_id = str(season_id)
        seasons = self.load_seasons()
        found = False
        for row in seasons:
            if str(row.get("season_id")) == season_id:
                row["name"] = name
                found = True
                break
        if not found:
            raise ValueError("No se encontró la temporada.")
        self.save_seasons(seasons)

    def create_new_season(self, name: str) -> Dict[str, str]:
        seasons = self.load_seasons()
        ids = [int(s.get("season_id", 0) or 0) for s in seasons]
        new_id = str(max(ids, default=0) + 1)
        closing_snapshot = _players_snapshot()
        current_snapshot = {
            player.name: fmt_elo(player.elo)
            for player in self.load_players(active_only=True)
        }
        for row in seasons:
            if str(row.get("current", "0")) == "1":
                row["active"] = "0"
                row["current"] = "0"
                row["end_elos_json"] = json.dumps(closing_snapshot, ensure_ascii=False)
        new_row = {
            "season_id": new_id,
            "name": name or f"Temporada {new_id}",
            "active": "1",
            "current": "1",
            "created_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "start_elos_json": json.dumps(current_snapshot, ensure_ascii=False),
            "end_elos_json": "",
        }
        seasons.append(new_row)
        self.save_seasons(seasons)
        memberships = self.load_season_players()
        memberships.extend({
            "season_id": new_id,
            "player": player,
            "initial_elo": elo,
            "joined_at": new_row["created_at"],
        } for player, elo in current_snapshot.items())
        self.save_season_players(memberships)
        self.ensure_boosters_for_season(new_id)
        return new_row

    def load_season_snapshot(self, season_id: Any, key: str = "start_elos_json") -> Dict[str, float]:
        season_id = str(season_id)
        row = next((s for s in self.load_seasons() if str(s.get("season_id")) == season_id), None)
        if not row:
            return {}
        try:
            raw = json.loads(row.get(key) or "{}")
            return {
                str(k): require_finite_number(v, f"snapshot de Elo de {k}", -100000, 100000)
                for k, v in raw.items()
            }
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("Valor inválido en el snapshot de temporada.") from exc

    def add_player_to_season_seed(self, season_id: Any, player: str, elo: Any) -> None:
        season_id = str(season_id)
        seasons = self.load_seasons()
        target = next((s for s in seasons if str(s.get("season_id")) == season_id), None)
        if not target:
            raise ValueError("No se encontró la temporada.")
        seed = self.load_season_snapshot(season_id, "start_elos_json")
        seed.setdefault(
            str(player),
            require_finite_number(elo, f"Elo inicial de {player}", -100000, 100000),
        )
        target["start_elos_json"] = json.dumps(
            {name: fmt_elo(value) for name, value in seed.items()},
            ensure_ascii=False,
        )
        self.save_seasons(seasons)
        if str(player).lower() not in {
            name.lower() for name in self.season_player_names(season_id)
        }:
            self.add_season_player(season_id, str(player), elo)

    # Partidas
    def next_match_id(self) -> int:
        rows = read_csv(MATCHES_FILE)
        ids = [int(r["match_id"]) for r in rows if str(r.get("match_id", "")).isdigit()]
        return max(ids, default=0) + 1

    def append_match(self, match_row: Dict[str, Any], chapter_rows: List[Dict[str, Any]], player_rows: List[Dict[str, Any]]) -> None:
        append_csv(MATCHES_FILE, MATCH_FIELDNAMES, [match_row])
        append_csv(CHAPTERS_FILE, CHAPTER_FIELDNAMES, chapter_rows)
        append_csv(PLAYER_MATCH_FILE, PLAYER_MATCH_FIELDNAMES, player_rows)

    def load_matches(self, season_id: Any | None = None) -> List[Dict[str, str]]:
        rows = read_csv(MATCHES_FILE)
        if season_id is not None:
            sid = str(season_id)
            rows = [r for r in rows if str(r.get("season_id", "1")) == sid]
        return sorted(rows, key=lambda r: int(r.get("match_id", 0) or 0), reverse=True)

    def load_all_chapters(self, season_id: Any | None = None) -> List[Dict[str, str]]:
        rows = read_csv(CHAPTERS_FILE)
        if season_id is not None:
            sid = str(season_id)
            rows = [r for r in rows if str(r.get("season_id", "1")) == sid]
        return rows

    def load_all_player_match_rows(self, season_id: Any | None = None) -> List[Dict[str, str]]:
        rows = read_csv(PLAYER_MATCH_FILE)
        if season_id is not None:
            sid = str(season_id)
            rows = [r for r in rows if str(r.get("season_id", "1")) == sid]
        return rows

    def load_match_bundle(self, match_id: Any) -> Tuple[Dict[str, str] | None, List[Dict[str, str]], List[Dict[str, str]]]:
        match_id = str(match_id)
        matches = read_csv(MATCHES_FILE)
        match = next((r for r in matches if str(r.get("match_id")) == match_id), None)
        if not match:
            return None, [], []
        sid = str(match.get("season_id", "1"))
        chapters = [r for r in read_csv(CHAPTERS_FILE) if str(r.get("match_id")) == match_id and str(r.get("season_id", "1")) == sid]
        chapters.sort(key=lambda r: int(r.get("chapter", 0) or 0))
        player_rows = [r for r in read_csv(PLAYER_MATCH_FILE) if str(r.get("match_id")) == match_id and str(r.get("season_id", "1")) == sid]
        return match, chapters, player_rows

    def replace_match_bundles(self, bundles: List[Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]]) -> None:
        """Reemplaza varias partidas relacionadas escribiendo cada CSV una sola vez."""
        if not bundles:
            return
        target_keys = {
            (str(match_row.get("season_id", "1")), str(match_row.get("match_id", "")))
            for match_row, _, _ in bundles
        }
        matches = [
            row for row in read_csv(MATCHES_FILE)
            if (str(row.get("season_id", "1")), str(row.get("match_id", ""))) not in target_keys
        ]
        chapters = [
            row for row in read_csv(CHAPTERS_FILE)
            if (str(row.get("season_id", "1")), str(row.get("match_id", ""))) not in target_keys
        ]
        player_rows = [
            row for row in read_csv(PLAYER_MATCH_FILE)
            if (str(row.get("season_id", "1")), str(row.get("match_id", ""))) not in target_keys
        ]
        for match_row, chapter_rows, adjustment_rows in bundles:
            matches.append(match_row)
            chapters.extend(chapter_rows)
            player_rows.extend(adjustment_rows)
        matches.sort(key=lambda row: int(row.get("match_id", 0) or 0))
        chapters.sort(key=lambda row: (
            int(row.get("season_id", 0) or 0),
            int(row.get("match_id", 0) or 0),
            int(row.get("chapter", 0) or 0),
        ))
        player_rows.sort(key=lambda row: (
            int(row.get("season_id", 0) or 0),
            int(row.get("match_id", 0) or 0),
            row.get("team", ""),
            row.get("player", "").lower(),
        ))
        write_csv(MATCHES_FILE, MATCH_FIELDNAMES, matches)
        write_csv(CHAPTERS_FILE, CHAPTER_FIELDNAMES, chapters)
        write_csv(PLAYER_MATCH_FILE, PLAYER_MATCH_FIELDNAMES, player_rows)

    def delete_match(self, match_id: Any) -> None:
        match_id = str(match_id)
        matches = [r for r in read_csv(MATCHES_FILE) if str(r.get("match_id")) != match_id]
        chapters = [r for r in read_csv(CHAPTERS_FILE) if str(r.get("match_id")) != match_id]
        player_rows = [r for r in read_csv(PLAYER_MATCH_FILE) if str(r.get("match_id")) != match_id]
        write_csv(MATCHES_FILE, MATCH_FIELDNAMES, matches)
        write_csv(CHAPTERS_FILE, CHAPTER_FIELDNAMES, chapters)
        write_csv(PLAYER_MATCH_FILE, PLAYER_MATCH_FIELDNAMES, player_rows)

    def rename_player_in_history(self, old_name: str, new_name: str) -> None:
        old_key = str(old_name or "").strip().lower()
        new_key = str(new_name or "").strip().lower()
        if old_key != new_key and any(
            str(row.get("player", "")).strip().lower() == new_key
            for row in self.load_season_players()
        ):
            raise ValueError(
                "Ya existe una identidad histórica con ese nombre."
            )
        matches = read_csv(MATCHES_FILE)
        for row in matches:
            for key in ["team_a_players", "team_b_players"]:
                players = split_players(row.get(key, ""))
                row[key] = "; ".join([new_name if p == old_name else p for p in players])
            if row.get("team_a_name", "").endswith(old_name):
                row["team_a_name"] = row["team_a_name"].replace(old_name, new_name)
            if row.get("team_b_name", "").endswith(old_name):
                row["team_b_name"] = row["team_b_name"].replace(old_name, new_name)
        write_csv(MATCHES_FILE, MATCH_FIELDNAMES, matches)

        rows = read_csv(PLAYER_MATCH_FILE)
        for row in rows:
            if row.get("player") == old_name:
                row["player"] = new_name
        write_csv(PLAYER_MATCH_FILE, PLAYER_MATCH_FIELDNAMES, rows)

        seasons = self.load_seasons()
        for row in seasons:
            for key in ["start_elos_json", "end_elos_json"]:
                try:
                    snap = json.loads(row.get(key) or "{}")
                except Exception:
                    snap = {}
                if old_name in snap:
                    snap[new_name] = snap.pop(old_name)
                    row[key] = json.dumps(snap, ensure_ascii=False)
        self.save_seasons(seasons)
        self.rename_player_in_season_memberships(old_name, new_name)
        self.rename_player_in_boosters(old_name, new_name)
        self.rename_player_in_sanctions(old_name, new_name)

        resets = self.load_resets()
        resets_changed = False
        for row in resets:
            try:
                items = json.loads(row.get("players_json") or "[]")
            except Exception:
                items = []
            row_changed = False
            for item in items:
                if str(item.get("name", "")).strip().lower() == str(old_name or "").strip().lower():
                    item["name"] = new_name
                    row_changed = True
            if row_changed:
                row["players_json"] = json.dumps(items, ensure_ascii=False)
                resets_changed = True
        if resets_changed:
            self.save_resets(resets)


    def load_resets(self, season_id: Any | None = None) -> List[Dict[str, str]]:
        rows = read_csv(RESET_FILE)
        if season_id is not None:
            sid = str(season_id)
            rows = [r for r in rows if str(r.get("season_id", "1")) == sid]
        return rows

    def save_resets(self, rows: List[Dict[str, Any]]) -> None:
        rows.sort(key=lambda row: (str(row.get("date", "")), int(row.get("season_id", 0) or 0)))
        write_csv(RESET_FILE, RESET_FIELDNAMES, rows)

    def log_reset(self, season_id: Any, factor: float, average: float, players_json: List[Dict[str, Any]]) -> None:
        append_csv(RESET_FILE, RESET_FIELDNAMES, [{
            "season_id": season_id,
            "date": datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
            "factor": factor,
            "average": fmt_elo(average),
            "players_json": json.dumps(players_json, ensure_ascii=False),
        }])
