import os
from pathlib import Path

APP_TITLE = "Lef 5 Lukas — Sistema Elo"

PACKAGE_DIR = Path(__file__).resolve().parent
BASE_DIR = PACKAGE_DIR.parent
DATA_DIR = Path(os.getenv("L4D2_DATA_DIR", str(BASE_DIR / "data"))).resolve()

DEFAULT_PLAYERS = [
    ("LCQ | ... Achal", 27.6),
    ("RGP | Choclo con Queso", 21.9),
    ("GG | YoiGuemu", 21.5),
    ("LCQ | Pablo Backyardigan", 21.4),
    ("Filosofo Aristollados", 17.4),
    ("Ramirez", 16.9),
    ("Balatro", 16.9),
    ("RGP |riot185", 16.6),
    ("Malvado Doctor Tocino", 15.9),
    ("OP-OSU", 14.8),
    ("Kellyar", 14.6),
    ("LCQ | Bafita", 12.6),
    ("Jarvis notifica que tu amo", 11.7),
    ("Gerardo", 11.7),
    ("King Adrian Nasir", 11.4),
    ("Pioner", 11.1),
]

DEFAULT_RULES = [
    ("diff_threshold", 3.9, "Si la diferencia de Elo total por equipo es <= este valor, se usa regla equilibrada"),
    ("balanced_win", 0.5, "Regla equilibrada: Elo que gana el equipo ganador del capítulo"),
    ("balanced_loss", -0.3, "Regla equilibrada: Elo que pierde el equipo perdedor del capítulo"),
    ("balanced_bonus150", 0.2, "Regla equilibrada: bono al ganador si la diferencia del capítulo es >= 150 puntos"),
    ("balanced_campaign_bonus", 0.2, "Regla equilibrada: bono de campaña en el capítulo final para el ganador"),
    ("underdog_win", 0.6, "Diferencia alta: Elo si gana el equipo con menos Elo"),
    ("underdog_loss", -0.4, "Diferencia alta: pérdida del rival si gana el equipo con menos Elo"),
    ("underdog_bonus150", 0.3, "Diferencia alta: bono 150 si gana el equipo con menos Elo"),
    ("underdog_campaign_bonus", 0.3, "Diferencia alta: bono campaña si gana el equipo con menos Elo"),
    ("favorite_win", 0.4, "Diferencia alta: Elo si gana el equipo con más Elo"),
    ("favorite_loss", -0.2, "Diferencia alta: pérdida del rival si gana el equipo con más Elo"),
    ("favorite_bonus150", 0.1, "Diferencia alta: bono 150 si gana el equipo con más Elo"),
    ("favorite_campaign_bonus", 0.1, "Diferencia alta: bono campaña si gana el equipo con más Elo"),
    ("mvp_bonus", 0.3, "Bono para MVP"),
    ("feder_penalty", -0.3, "Penalización para FEDER"),
    ("ag_bonus", 0.2, "Bono para AG / Ángel Guardián"),
    ("soft_reset_factor", 0.3, "Factor por defecto para soft reset"),
    ("rank_amateur_min", 25.0, "Elo mínimo para alcanzar el rango Amateur"),
    ("rank_pro_min", 50.0, "Elo mínimo para alcanzar el rango Pro"),
]

PLAYERS_FILE = DATA_DIR / "players.csv"
RULES_FILE = DATA_DIR / "rules.csv"
MATCHES_FILE = DATA_DIR / "matches.csv"
CHAPTERS_FILE = DATA_DIR / "chapters.csv"
PLAYER_MATCH_FILE = DATA_DIR / "player_match_adjustments.csv"
RESET_FILE = DATA_DIR / "season_resets.csv"
SEASONS_FILE = DATA_DIR / "seasons.csv"
SETTINGS_FILE = DATA_DIR / "settings.csv"
USERS_FILE = DATA_DIR / "users.csv"
BOOSTERS_FILE = DATA_DIR / "elo_boosters.csv"
MAPS_FILE = DATA_DIR / "season_maps.csv"
SANCTIONS_FILE = DATA_DIR / "sanctions.csv"
SEASON_PLAYERS_FILE = DATA_DIR / "season_players.csv"
AUDIT_FILE = DATA_DIR / "audit_log.csv"
INFO_DIR = DATA_DIR / "info"
UPLOADS_DIR = DATA_DIR / "uploads"

MAX_BOOSTER_USES = 5
MIN_STAFF_PASSWORD_LENGTH = 8

SEASON_FIELDNAMES = ["season_id", "name", "active", "current", "created_at", "start_elos_json", "end_elos_json"]
SEASON_PLAYER_FIELDNAMES = ["season_id", "player", "initial_elo", "joined_at"]
SETTINGS_FIELDNAMES = ["key", "value"]
USER_FIELDNAMES = ["username", "password_hash", "role", "active", "created_at"]
AUDIT_FIELDNAMES = ["audit_id", "username", "date", "time", "change_type"]

MATCH_FIELDNAMES = [
    "season_id", "match_id", "date", "map_name", "chapters", "winner", "team_a_name", "team_b_name",
    "team_a_players", "team_b_players", "team_a_elo", "team_b_elo", "total_score_a", "total_score_b",
    "calculation_version", "rules_json"
]
CHAPTER_FIELDNAMES = [
    "season_id", "match_id", "chapter", "score_a", "score_b", "winner", "diff", "bonus150", "rule_type", "delta_a", "delta_b"
]
PLAYER_MATCH_FIELDNAMES = [
    "season_id", "match_id", "player", "team", "chapters_delta", "special_role_delta", "manual_delta",
    "sanction_no_elo_applied", "sanction_no_elo_id", "sanction_removed_delta",
    "booster_used", "booster_delta", "total_delta", "roles"
]
BOOSTER_FIELDNAMES = ["season_id", "player", "remaining_uses"]
MAP_FIELDNAMES = ["season_id", "map_id", "name", "chapters", "active"]
SANCTION_FIELDNAMES = [
    "season_id", "sanction_id", "date", "player", "type", "type_label",
    "matches_assigned", "matches_remaining", "elo_penalty", "reason",
    "created_by", "active"
]
SANCTION_TYPE_LABELS = {
    "no_elo_matches": "Partidas sin elo",
    "elo_penalty": "Penalización de Elo",
    "elo_bonus": "Bonificación de Elo",
    "score_penalty": "Penalización de Puntaje",
}
AUDIT_CHANGE_TYPES = {
    "season.rename",
    "season.create",
    "info.update",
    "info.image_upload",
    "match.create",
    "match.update",
    "match.delete",
    "sanction.create",
    "sanction.update",
    "sanction.delete",
    "player.create",
    "player.update",
    "player.delete",
    "map.create",
    "map.update",
    "map.delete",
    "rules.update",
    "soft_reset.apply",
    "moderator.create",
    "moderator.update",
    "moderator.delete",
    "admin.create",
    "admin.delete",
    "system.migrate",
}
INFO_PAGES = [
    {"key": "reglas", "title": "Reglas"},
    {"key": "elo", "title": "Sobre el ELO"},
    {"key": "potenciadores", "title": "Potenciadores"},
    {"key": "sanciones", "title": "Sanciones"},
    {"key": "otros", "title": "Otros"},
]
ALLOWED_INFO_IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}
MAX_INFO_IMAGE_SIZE_MB = 2
RESET_FIELDNAMES = ["season_id", "date", "factor", "average", "players_json"]
