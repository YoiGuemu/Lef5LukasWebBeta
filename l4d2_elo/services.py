import itertools
import json
import math
from datetime import datetime
from typing import Any, Dict, List, Tuple

from flask import has_request_context, session

from .auth import current_user, has_role
from .config import DEFAULT_RULES
from .models import Player
from .repository import EloRepository
from .utils import (
    clean_round,
    elo_round,
    fmt_delta,
    fmt_elo,
    require_finite_integer,
    require_finite_number,
    split_players,
    to_float,
)

repo = EloRepository()
CALCULATION_VERSION = "v12_cascade"


def selected_season_id() -> str:
    current = str(repo.current_season_id())
    if not has_request_context():
        return current
    candidate = str(session.get("selected_season_id") or current)
    season_ids = {str(s.get("season_id")) for s in repo.load_seasons()}
    if candidate not in season_ids:
        candidate = current
        session["selected_season_id"] = candidate
    return candidate


def set_selected_season_id(season_id: Any) -> str:
    candidate = str(season_id)
    if not any(str(s.get("season_id")) == candidate for s in repo.load_seasons()):
        raise ValueError("No existe la temporada seleccionada.")
    if has_request_context():
        session["selected_season_id"] = candidate
    return candidate


def resolve_read_season_id(season_id: Any | None = None) -> str:
    selected = selected_season_id()
    if season_id in (None, ""):
        return selected
    candidate = str(season_id)
    season_ids = {str(s.get("season_id")) for s in repo.load_seasons()}
    return candidate if candidate in season_ids else selected


def load_context() -> Tuple[List[Player], List[Player], Dict[str, float], Dict[str, str]]:
    players = repo.load_players(active_only=False)
    active = [p for p in players if p.active]
    rules, descriptions = repo.load_rules()
    return players, active, rules, descriptions


def player_by_name(players: List[Player], name: str) -> Player | None:
    return next((p for p in players if p.name == name), None)


def make_team_name(team_names: List[str], elo_map: Dict[str, float]) -> str:
    if not team_names:
        return ""
    top_player = max(team_names, key=lambda name: elo_map.get(name, 0.0))
    return f"EQUIPO {top_player}"


def validate_team_data(
    team_a: List[str],
    team_b: List[str],
    players: List[Player],
    allowed_names: List[str] | set[str] | None = None,
) -> None:
    eligible_names = (
        {str(name) for name in allowed_names}
        if allowed_names is not None
        else {p.name for p in players if p.active}
    )
    all_names = team_a + team_b
    if not team_a or not team_b:
        raise ValueError("Debes seleccionar integrantes para ambos equipos.")
    if len(team_a) != len(team_b):
        raise ValueError("Ambos equipos deben tener la misma cantidad de jugadores.")
    if len(team_a) > 4 or len(team_b) > 4:
        raise ValueError("Cada equipo puede tener máximo 4 jugadores.")
    if len(all_names) != len(set(all_names)):
        raise ValueError("Un jugador no puede estar repetido en la misma partida.")
    missing = [n for n in all_names if n not in eligible_names]
    if missing:
        raise ValueError(f"Hay jugadores no disponibles o inexistentes: {', '.join(missing)}")


def validate_roles(roles: Dict[str, str], participants: List[str], winner: str, team_a: List[str], team_b: List[str]) -> Dict[str, str]:
    output = {
        "MVP": roles.get("MVP", "") or "",
        "FEDER 1": roles.get("FEDER 1", "") or "",
        "FEDER 2": roles.get("FEDER 2", "") or "",
        "AG": roles.get("AG", "") or "",
    }
    selected = [v for v in output.values() if v]
    if len(selected) != len(set(selected)):
        raise ValueError("Un jugador no puede repetir rol especial en la misma partida.")
    for label, name in output.items():
        if name and name not in participants:
            raise ValueError(f"{label} debe pertenecer a un jugador de la partida.")
    if output["MVP"]:
        if winner == "Equipo A":
            allowed_mvp = team_a
        elif winner == "Equipo B":
            allowed_mvp = team_b
        else:
            allowed_mvp = []
        if output["MVP"] not in allowed_mvp:
            raise ValueError("El MVP debe pertenecer al equipo ganador. No se puede asignar MVP en un empate.")
    if output["FEDER 1"] and output["FEDER 1"] == output["FEDER 2"]:
        raise ValueError("Los dos FEDER deben ser jugadores distintos.")
    if output["AG"]:
        if winner == "Equipo A":
            allowed = team_b
        elif winner == "Equipo B":
            allowed = team_a
        else:
            # Con empate no existe perdedor, así que se permite elegir a quien se considere AG.
            allowed = participants
        if output["AG"] not in allowed:
            raise ValueError("El AG debe ser del equipo perdedor. Si fue empate, puede ser cualquier jugador de la partida.")
    return output


def parse_match_payload(
    data: Dict[str, Any],
    players: List[Player],
    season_id: Any | None = None,
    allowed_names: List[str] | set[str] | None = None,
) -> Dict[str, Any]:
    team_a = [str(x).strip() for x in data.get("team_a", []) if str(x).strip()]
    team_b = [str(x).strip() for x in data.get("team_b", []) if str(x).strip()]
    validate_team_data(team_a, team_b, players, allowed_names)

    map_id = str(data.get("map_id", "") or "").strip()
    map_name = ""
    chapters = 0
    if map_id:
        selected_map = repo.find_map(map_id, season_id)
        if not selected_map:
            raise ValueError("El mapa seleccionado no existe.")
        if season_id is not None and str(selected_map.get("season_id", "1")) != str(season_id):
            raise ValueError("El mapa seleccionado no pertenece a la temporada actual.")
        if str(selected_map.get("active", "1")) == "0":
            raise ValueError("El mapa seleccionado está desactivado para esta temporada.")
        map_name = str(selected_map.get("name", "")).strip()
        chapters = require_finite_integer(selected_map.get("chapters"), "cantidad de capítulos", 1, 20)
    else:
        # Compatibilidad con partidas antiguas o ediciones de registros previos.
        map_name = str(data.get("map_name", "")).strip()
        chapters = require_finite_integer(data.get("chapters", 0), "cantidad de capítulos", 1, 20)
    if not map_name:
        raise ValueError("Debes seleccionar un mapa.")
    if chapters < 1 or chapters > 20:
        raise ValueError("La cantidad de capítulos debe estar entre 1 y 20.")

    winner = str(data.get("winner", "Equipo A"))
    if winner not in ["Equipo A", "Equipo B", "Empate"]:
        raise ValueError("Debes seleccionar ganador de campaña o empate.")

    scores = []
    for i, row in enumerate(data.get("scores", []), start=1):
        chapter_value = to_float(row.get("chapter", i), float("nan"))
        score_a_value = to_float(row.get("score_a", 0), float("nan"))
        score_b_value = to_float(row.get("score_b", 0), float("nan"))
        if not all(math.isfinite(value) and value.is_integer() for value in (chapter_value, score_a_value, score_b_value)):
            raise ValueError("Los números de capítulo y puntajes deben ser enteros válidos.")
        chapter = int(chapter_value)
        score_a = int(score_a_value)
        score_b = int(score_b_value)
        if score_a < 0 or score_b < 0 or score_a > 1_000_000_000 or score_b > 1_000_000_000:
            raise ValueError(f"Valor inválido para el puntaje del capítulo {chapter}.")
        scores.append((chapter, score_a, score_b))
    if len(scores) != chapters:
        raise ValueError("La cantidad de puntajes no coincide con la cantidad de capítulos.")
    if [row[0] for row in scores] != list(range(1, chapters + 1)):
        raise ValueError("Los capítulos deben estar numerados una sola vez y en orden desde 1.")

    total_score_a = sum(row[1] for row in scores)
    total_score_b = sum(row[2] for row in scores)
    score_winner = "Equipo A" if total_score_a > total_score_b else "Equipo B" if total_score_b > total_score_a else "Empate"
    if winner != score_winner:
        raise ValueError(
            f"El ganador seleccionado ({winner}) no coincide con el puntaje total "
            f"{total_score_a}-{total_score_b} ({score_winner})."
        )

    roles = validate_roles(data.get("roles", {}), team_a + team_b, winner, team_a, team_b)

    manual_deltas = {}
    for name in team_a + team_b:
        manual_deltas[name] = clean_round(require_finite_number(
            (data.get("manual_deltas", {}) or {}).get(name, 0),
            f"ajuste manual de {name}",
            -1000,
            1000,
        ))

    participants = team_a + team_b
    raw_boosters = data.get("boosters", {}) or {}
    booster_players = []
    if isinstance(raw_boosters, dict):
        booster_players = [str(name).strip() for name, enabled in raw_boosters.items() if enabled and str(name).strip()]
    elif isinstance(raw_boosters, list):
        booster_players = [str(name).strip() for name in raw_boosters if str(name).strip()]
    booster_players = list(dict.fromkeys(booster_players))
    invalid_boosters = [name for name in booster_players if name not in participants]
    if invalid_boosters:
        raise ValueError(f"Hay potenciadores seleccionados para jugadores que no están en la partida: {', '.join(invalid_boosters)}")

    return {
        "team_a": team_a,
        "team_b": team_b,
        "map_id": map_id,
        "map_name": map_name,
        "chapters": chapters,
        "winner": winner,
        "scores": scores,
        "roles": roles,
        "manual_deltas": manual_deltas,
        "booster_players": booster_players,
    }


def calculate_chapter_deltas(scores: List[Tuple[int, int, int]], team_a_elo: float, team_b_elo: float, campaign_winner: str, rules: Dict[str, float]) -> Tuple[List[Dict[str, Any]], Dict[str, float]]:
    threshold = rules.get("diff_threshold", 3.9)
    diff_elo = abs(team_a_elo - team_b_elo)
    lower_team = "A" if team_a_elo < team_b_elo else "B"
    chapter_rows = []
    team_deltas = {"A": 0.0, "B": 0.0}
    campaign_team = "A" if campaign_winner == "Equipo A" else "B" if campaign_winner == "Equipo B" else "Empate"

    for cap, score_a, score_b in scores:
        diff_score = abs(score_a - score_b)
        if score_a > score_b:
            cap_winner = "A"
        elif score_b > score_a:
            cap_winner = "B"
        else:
            cap_winner = "Empate"

        delta_a = 0.0
        delta_b = 0.0
        bonus150 = 0.0
        rule_type = "empate_capitulo"

        if cap_winner != "Empate":
            if diff_elo <= threshold:
                win_value = rules.get("balanced_win", 0.5)
                loss_value = rules.get("balanced_loss", -0.3)
                bonus_value = rules.get("balanced_bonus150", 0.2)
                rule_type = "equilibrado"
            else:
                if cap_winner == lower_team:
                    win_value = rules.get("underdog_win", 0.6)
                    loss_value = rules.get("underdog_loss", -0.4)
                    bonus_value = rules.get("underdog_bonus150", 0.3)
                    rule_type = "gana_menos_elo"
                else:
                    win_value = rules.get("favorite_win", 0.4)
                    loss_value = rules.get("favorite_loss", -0.2)
                    bonus_value = rules.get("favorite_bonus150", 0.1)
                    rule_type = "gana_mas_elo"
            if diff_score >= 150:
                bonus150 = bonus_value
            if cap_winner == "A":
                delta_a += win_value + bonus150
                delta_b += loss_value
            else:
                delta_b += win_value + bonus150
                delta_a += loss_value

        # Si la campaña termina en Empate, no se aplica bono ni castigo de campaña.
        if cap == scores[-1][0] and campaign_team in ("A", "B"):
            if diff_elo <= threshold:
                campaign_bonus = rules.get("balanced_campaign_bonus", 0.2)
                campaign_rule = "campaña_equilibrada"
            else:
                if campaign_team == lower_team:
                    campaign_bonus = rules.get("underdog_campaign_bonus", 0.3)
                    campaign_rule = "campaña_gana_menos_elo"
                else:
                    campaign_bonus = rules.get("favorite_campaign_bonus", 0.1)
                    campaign_rule = "campaña_gana_mas_elo"
            if campaign_team == "A":
                delta_a += campaign_bonus
                delta_b -= campaign_bonus
            else:
                delta_b += campaign_bonus
                delta_a -= campaign_bonus
            rule_type = f"{rule_type}+{campaign_rule}"
        elif cap == scores[-1][0] and campaign_team == "Empate":
            rule_type = f"{rule_type}+campaña_empate_sin_bono"

        delta_a = clean_round(delta_a)
        delta_b = clean_round(delta_b)
        team_deltas["A"] += delta_a
        team_deltas["B"] += delta_b
        chapter_rows.append({
            "chapter": cap,
            "score_a": score_a,
            "score_b": score_b,
            "winner": cap_winner,
            "diff": diff_score,
            "bonus150": fmt_delta(bonus150),
            "rule_type": rule_type,
            "delta_a": fmt_delta(delta_a),
            "delta_b": fmt_delta(delta_b),
        })

    team_deltas["A"] = clean_round(team_deltas["A"])
    team_deltas["B"] = clean_round(team_deltas["B"])
    return chapter_rows, team_deltas


def build_match_rows(
    match_id: Any,
    season_id: Any,
    date_text: str,
    payload: Dict[str, Any],
    team_a_elo: float,
    team_b_elo: float,
    elo_map: Dict[str, float],
    rules: Dict[str, float],
    no_elo_assignments: Dict[str, str] | List[str] | None = None,
    calculation_version: str = CALCULATION_VERSION,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]], List[Dict[str, Any]]]:
    team_a = payload["team_a"]
    team_b = payload["team_b"]
    scores = payload["scores"]
    roles = payload["roles"]
    manual_deltas = payload["manual_deltas"]
    booster_players = set(payload.get("booster_players", []) or [])
    if isinstance(no_elo_assignments, dict):
        no_elo_by_player = {}
        participants = set(team_a + team_b)
        for player, sanction_id in no_elo_assignments.items():
            player_name = str(player)
            exact_id = str(sanction_id or "").strip()
            if (
                not player_name
                or player_name not in participants
                or not exact_id.isdigit()
            ):
                raise ValueError("Asignación de sanción sin ELO inválida.")
            no_elo_by_player[player_name] = exact_id
    else:
        if no_elo_assignments:
            raise ValueError(
                "Las sanciones sin ELO deben incluir su sanction_id exacto."
            )
        no_elo_by_player = {}
    season_id = str(season_id)
    chapter_rows, team_deltas = calculate_chapter_deltas(scores, team_a_elo, team_b_elo, payload["winner"], rules)
    negative_team_deltas = {"A": 0.0, "B": 0.0}
    for ch_row in chapter_rows:
        da = to_float(ch_row.get("delta_a"), 0.0)
        db = to_float(ch_row.get("delta_b"), 0.0)
        if da < 0:
            negative_team_deltas["A"] += da
        if db < 0:
            negative_team_deltas["B"] += db
    negative_team_deltas["A"] = clean_round(negative_team_deltas["A"])
    negative_team_deltas["B"] = clean_round(negative_team_deltas["B"])

    special_deltas = {name: 0.0 for name in team_a + team_b}
    role_labels = {name: [] for name in team_a + team_b}
    if roles.get("MVP"):
        special_deltas[roles["MVP"]] += rules.get("mvp_bonus", 0.3)
        role_labels[roles["MVP"]].append("MVP")
    for feder_key in ["FEDER 1", "FEDER 2"]:
        if roles.get(feder_key):
            special_deltas[roles[feder_key]] += rules.get("feder_penalty", -0.3)
            role_labels[roles[feder_key]].append("FEDER")
    if roles.get("AG"):
        special_deltas[roles["AG"]] += rules.get("ag_bonus", 0.2)
        role_labels[roles["AG"]].append("AG")

    total_score_a = sum(s[1] for s in scores)
    total_score_b = sum(s[2] for s in scores)
    match_row = {
        "season_id": season_id,
        "match_id": match_id,
        "date": date_text,
        "map_name": payload["map_name"],
        "chapters": payload["chapters"],
        "winner": payload["winner"],
        "team_a_name": make_team_name(team_a, elo_map),
        "team_b_name": make_team_name(team_b, elo_map),
        "team_a_players": "; ".join(team_a),
        "team_b_players": "; ".join(team_b),
        "team_a_elo": fmt_elo(team_a_elo),
        "team_b_elo": fmt_elo(team_b_elo),
        "total_score_a": total_score_a,
        "total_score_b": total_score_b,
        "calculation_version": calculation_version,
        "rules_json": json.dumps({key: float(value) for key, value in rules.items()}, ensure_ascii=False, sort_keys=True),
    }

    chapter_rows_to_save = []
    for row in chapter_rows:
        out = {"season_id": season_id, "match_id": match_id}
        out.update(row)
        chapter_rows_to_save.append(out)

    player_rows = []
    for name in team_a + team_b:
        team = "A" if name in team_a else "B"
        regular_chapters_delta = clean_round(team_deltas[team])
        regular_special_delta = clean_round(special_deltas.get(name, 0.0))
        chapters_delta = regular_chapters_delta
        special_delta = regular_special_delta
        sanction_applied = name in no_elo_by_player
        sanction_id = no_elo_by_player.get(name, "")
        if sanction_applied:
            chapters_delta = clean_round(negative_team_deltas[team])
            special_delta = clean_round(min(regular_special_delta, 0.0))
        sanction_removed_delta = clean_round((chapters_delta + special_delta) - (regular_chapters_delta + regular_special_delta)) if sanction_applied else 0.0
        manual_delta = clean_round(manual_deltas.get(name, 0.0))
        base_total_delta = clean_round(chapters_delta + special_delta + manual_delta)
        booster_used = name in booster_players
        booster_delta = clean_round(base_total_delta if booster_used else 0.0)
        total_delta = clean_round(base_total_delta + booster_delta)
        player_rows.append({
            "season_id": season_id,
            "match_id": match_id,
            "player": name,
            "team": team,
            "chapters_delta": fmt_delta(chapters_delta),
            "special_role_delta": fmt_delta(special_delta),
            "manual_delta": fmt_delta(manual_delta),
            "sanction_no_elo_applied": "1" if sanction_applied else "0",
            "sanction_no_elo_id": sanction_id,
            "sanction_removed_delta": fmt_delta(sanction_removed_delta),
            "booster_used": "1" if booster_used else "0",
            "booster_delta": fmt_delta(booster_delta),
            "total_delta": fmt_delta(total_delta),
            "roles": ",".join(role_labels.get(name, [])),
        })
    return match_row, chapter_rows_to_save, player_rows


def rules_for_match(match: Dict[str, Any], fallback_rules: Dict[str, float]) -> Dict[str, float]:
    """Devuelve la copia de reglas usada por una partida, con fallback para V11."""
    try:
        stored = json.loads(match.get("rules_json") or "{}")
    except Exception:
        stored = {}
    rules = dict(fallback_rules)
    if isinstance(stored, dict):
        for key, value in stored.items():
            parsed = to_float(value, float("nan"))
            if math.isfinite(parsed):
                rules[str(key)] = parsed
    return rules


def payload_from_match_bundle(match: Dict[str, str], chapter_rows: List[Dict[str, str]], player_rows: List[Dict[str, str]]) -> Dict[str, Any]:
    """Reconstruye la entrada original necesaria para volver a calcular una partida."""
    roles = {"MVP": "", "FEDER 1": "", "FEDER 2": "", "AG": ""}
    feders = []
    manual_deltas: Dict[str, float] = {}
    booster_players = []
    no_elo_players = []
    no_elo_assignments: Dict[str, str] = {}
    for row in player_rows:
        name = row.get("player", "")
        manual_deltas[name] = to_float(row.get("manual_delta"), 0.0)
        if str(row.get("booster_used", "0")) == "1":
            booster_players.append(name)
        if str(row.get("sanction_no_elo_applied", "0")) == "1":
            no_elo_players.append(name)
            no_elo_assignments[name] = str(
                row.get("sanction_no_elo_id", "") or ""
            )
        labels = [value.strip() for value in str(row.get("roles", "")).split(",") if value.strip()]
        if "MVP" in labels:
            roles["MVP"] = name
        if "FEDER" in labels:
            feders.append(name)
        if "AG" in labels:
            roles["AG"] = name
    roles["FEDER 1"] = feders[0] if feders else ""
    roles["FEDER 2"] = feders[1] if len(feders) > 1 else ""
    scores = [
        (int(row.get("chapter", 0) or 0), int(to_float(row.get("score_a"), 0)), int(to_float(row.get("score_b"), 0)))
        for row in sorted(chapter_rows, key=lambda item: int(item.get("chapter", 0) or 0))
    ]
    return {
        "team_a": split_players(match.get("team_a_players", "")),
        "team_b": split_players(match.get("team_b_players", "")),
        "map_id": "",
        "map_name": match.get("map_name", ""),
        "chapters": int(match.get("chapters", 0) or 0),
        "winner": match.get("winner", "Empate"),
        "scores": scores,
        "roles": roles,
        "manual_deltas": manual_deltas,
        "booster_players": booster_players,
        "no_elo_players": no_elo_players,
        "no_elo_assignments": no_elo_assignments,
    }


def _apply_player_deltas(elo_map: Dict[str, float], player_rows: List[Dict[str, Any]], reverse: bool = False) -> None:
    direction = -1.0 if reverse else 1.0
    for row in player_rows:
        name = row.get("player", "")
        if name:
            delta = require_finite_number(row.get("total_delta", 0.0), f"delta histórico de {name}", -1000, 1000)
            elo_map[name] = elo_round(elo_map.get(name, 0.0) + direction * delta)


def _season_seed_elos(players: List[Player], season_id: Any) -> Dict[str, float]:
    """Obtiene el inicio e infiere el Elo inicial de jugadores agregados durante la temporada."""
    season_id = str(season_id)
    seed = {
        row.get("player", ""): require_finite_number(
            row.get("initial_elo"),
            f"Elo inicial de {row.get('player', '')}",
            -100000,
            100000,
        )
        for row in repo.load_season_players(season_id)
        if row.get("player")
    }
    snapshot_seed = repo.load_season_snapshot(season_id, "start_elos_json")
    for name, value in snapshot_seed.items():
        seed.setdefault(name, value)
    current = str(repo.current_season_id())
    anchor = {p.name: p.elo for p in players} if season_id == current else repo.load_season_snapshot(season_id, "end_elos_json")
    if not anchor:
        return dict(seed)

    reverse_values = dict(anchor)
    events = []
    for match in repo.load_matches(season_id):
        _, _, player_rows = repo.load_match_bundle(match.get("match_id"))
        events.append((str(match.get("date", "")), 0, int(match.get("match_id", 0) or 0), "match", player_rows))
    for sanction in repo.load_sanctions(season_id=season_id):
        if sanction.get("type") in {"elo_penalty", "elo_bonus"}:
            events.append((str(sanction.get("date", "")), 1, int(sanction.get("sanction_id", 0) or 0), "sanction", sanction))
    for reset in repo.load_resets(season_id):
        events.append((str(reset.get("date", "")), 2, 0, "reset", reset))

    for _, _, _, event_type, data in sorted(events, reverse=True):
        if event_type == "match":
            _apply_player_deltas(reverse_values, data, reverse=True)
        elif event_type == "sanction":
            name = data.get("player", "")
            reverse_values[name] = elo_round(reverse_values.get(name, 0.0) - to_float(data.get("elo_penalty"), 0.0))
        else:
            try:
                reset_players = json.loads(data.get("players_json") or "[]")
            except Exception:
                reset_players = []
            for item in reset_players:
                name = str(item.get("name", ""))
                if name:
                    reverse_values[name] = to_float(item.get("before"), reverse_values.get(name, 0.0))
    for name, value in reverse_values.items():
        seed.setdefault(name, elo_round(value))
    return seed


def sanction_timeline_key(row: Dict[str, Any]) -> Tuple[str, int, int]:
    return (
        str(row.get("date", "")),
        1,
        int(row.get("sanction_id", 0) or 0),
    )


def recalculate_season_from_event(
    season_id: Any,
    players: List[Player],
    fallback_rules: Dict[str, float],
    start_key: Tuple[str, int, int] | None = None,
    match_overrides: Dict[str, Dict[str, Any]] | None = None,
    allow_legacy: bool = False,
) -> int:
    """Reproduce una temporada y asigna sanciones según su cronología real."""
    season_id = str(season_id)
    start_key = start_key or ("", -1, -1)
    match_overrides = match_overrides or {}
    elo_map = _season_seed_elos(players, season_id)
    matches = sorted(
        repo.load_matches(season_id),
        key=lambda row: (str(row.get("date", "")), int(row.get("match_id", 0) or 0)),
    )
    match_data = {}
    events = []
    for match in matches:
        match_id = str(match.get("match_id"))
        loaded_match, chapters, player_rows = repo.load_match_bundle(match_id)
        match_data[match_id] = (loaded_match or match, chapters, player_rows)
        events.append((str(match.get("date", "")), 0, int(match_id or 0), "match", match_id))

    sanctions = repo.load_sanctions(season_id=season_id)
    sanctions_by_id = {
        str(sanction.get("sanction_id")): sanction
        for sanction in sanctions
    }
    for sanction in sanctions:
        if sanction.get("type") in {
            "elo_penalty",
            "elo_bonus",
            "no_elo_matches",
        }:
            events.append((*sanction_timeline_key(sanction), "sanction", sanction))

    resets_all = repo.load_resets()
    for index, reset in enumerate(resets_all):
        if str(reset.get("season_id", "1")) == season_id:
            events.append((str(reset.get("date", "")), 2, index, "reset", index))
    events.sort(key=lambda item: (item[0], item[1], item[2]))

    updated_bundles = []
    reset_changed = False
    available_no_elo: List[Dict[str, Any]] = []
    no_elo_remaining: Dict[str, int] = {}

    def allocate_no_elo(player: str) -> str:
        target = str(player or "").strip().lower()
        for sanction in available_no_elo:
            sanction_id = str(sanction.get("sanction_id"))
            if (
                str(sanction.get("player", "")).strip().lower() == target
                and no_elo_remaining.get(sanction_id, 0) > 0
            ):
                no_elo_remaining[sanction_id] -= 1
                return sanction_id
        return ""

    def consume_stored_no_elo(player_rows: List[Dict[str, Any]]) -> None:
        activated_ids = {
            str(sanction.get("sanction_id"))
            for sanction in available_no_elo
        }
        for row in player_rows:
            applied = str(row.get("sanction_no_elo_applied", "0")) == "1"
            sanction_id = str(row.get("sanction_no_elo_id", "") or "").strip()
            if applied != bool(sanction_id):
                raise ValueError(
                    "Una partida histórica no conserva el ID exacto de su sanción sin ELO."
                )
            if not sanction_id:
                continue
            sanction = sanctions_by_id.get(sanction_id)
            if (
                sanction_id not in activated_ids
                or not sanction
                or sanction.get("type") != "no_elo_matches"
                or str(sanction.get("season_id")) != season_id
                or str(sanction.get("player", "")).strip().lower()
                != str(row.get("player", "")).strip().lower()
                or no_elo_remaining.get(sanction_id, 0) <= 0
            ):
                raise ValueError(
                    f"El uso histórico de la sanción #{sanction_id} no es válido en su fecha."
                )
            no_elo_remaining[sanction_id] -= 1

    for date_text, event_order, event_id, event_type, data in events:
        event_key = (date_text, event_order, event_id)
        rebuild = event_key >= start_key
        if event_type == "match":
            old_match, old_chapters, old_player_rows = match_data[data]
            if not rebuild:
                consume_stored_no_elo(old_player_rows)
                _apply_player_deltas(elo_map, old_player_rows)
                continue
            version = str(old_match.get("calculation_version", "legacy") or "legacy")
            if version == "legacy" and not allow_legacy:
                raise ValueError(
                    "La corrección alcanzaría una partida legacy sin snapshot de reglas. "
                    "Debe migrarse primero con una fórmula histórica verificada."
                )
            if data in match_overrides:
                payload = match_overrides[data]
            else:
                payload = payload_from_match_bundle(
                    old_match,
                    old_chapters,
                    old_player_rows,
                )
            payload.pop("no_elo_players", None)
            payload.pop("no_elo_assignments", None)
            no_elo_assignments = {}
            for player in payload["team_a"] + payload["team_b"]:
                sanction_id = allocate_no_elo(player)
                if sanction_id:
                    no_elo_assignments[player] = sanction_id
            match_rules = rules_for_match(old_match, fallback_rules)
            team_a_elo = clean_round(sum(elo_map.get(name, 0.0) for name in payload["team_a"]))
            team_b_elo = clean_round(sum(elo_map.get(name, 0.0) for name in payload["team_b"]))
            rebuilt = build_match_rows(
                old_match.get("match_id"),
                season_id,
                old_match.get("date") or datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f"),
                payload,
                team_a_elo,
                team_b_elo,
                elo_map,
                match_rules,
                no_elo_assignments,
                CALCULATION_VERSION,
            )
            updated_bundles.append(rebuilt)
            _apply_player_deltas(elo_map, rebuilt[2])
        elif event_type == "sanction":
            if data.get("type") == "no_elo_matches":
                sanction_id = str(data.get("sanction_id"))
                no_elo_remaining[sanction_id] = require_finite_integer(
                    data.get("matches_assigned", 0),
                    "partidas asignadas",
                    0,
                    1000,
                )
                available_no_elo.append(data)
                available_no_elo.sort(key=lambda row: (
                    str(row.get("date", "")),
                    int(row.get("sanction_id", 0) or 0),
                ))
            else:
                name = str(data.get("player", ""))
                delta = require_finite_number(
                    data.get("elo_penalty", 0.0),
                    f"ajuste de Elo de {name}",
                    -1000,
                    1000,
                )
                elo_map[name] = elo_round(elo_map.get(name, 0.0) + delta)
        else:
            reset = resets_all[data]
            try:
                original_players = json.loads(reset.get("players_json") or "[]")
            except Exception as exc:
                raise ValueError("Valor inválido en el historial de soft reset.") from exc
            if not rebuild:
                for item in original_players:
                    name = str(item.get("name", ""))
                    if name:
                        elo_map[name] = require_finite_number(item.get("after"), f"Elo restaurado de {name}", -100000, 100000)
                continue
            names = [str(item.get("name", "")) for item in original_players if str(item.get("name", ""))]
            if names:
                factor = require_finite_number(reset.get("factor", 0.3), "factor de soft reset", 0, 1)
                average = sum(elo_map.get(name, 0.0) for name in names) / len(names)
                recalculated = []
                for name in names:
                    before = elo_map.get(name, 0.0)
                    after = elo_round(average + (before - average) * factor)
                    elo_map[name] = after
                    recalculated.append({"name": name, "before": fmt_elo(before), "after": fmt_elo(after)})
                reset["average"] = fmt_elo(average)
                reset["players_json"] = json.dumps(recalculated, ensure_ascii=False)
                reset_changed = True

    repo.replace_match_bundles(updated_bundles)
    repo.sync_no_elo_sanction_balances(season_id)
    if reset_changed:
        repo.save_resets(resets_all)
    if season_id == str(repo.current_season_id()):
        for player in players:
            if player.name in elo_map:
                player.elo = elo_round(require_finite_number(elo_map[player.name], f"Elo final de {player.name}", -100000, 100000))
        repo.save_players(players)
    else:
        seasons = repo.load_seasons()
        for season in seasons:
            if str(season.get("season_id")) == season_id:
                season["end_elos_json"] = json.dumps(
                    {name: fmt_elo(require_finite_number(value, f"Elo final de {name}", -100000, 100000)) for name, value in elo_map.items()},
                    ensure_ascii=False,
                )
                break
        repo.save_seasons(seasons)
    return len(updated_bundles)


def recalculate_matches_from(
    match_id: Any,
    edited_payload: Dict[str, Any],
    players: List[Player],
    fallback_rules: Dict[str, float],
) -> int:
    """Recalcula una partida y todas las posteriores de su temporada en orden real."""
    target_match, _, _ = repo.load_match_bundle(match_id)
    if not target_match:
        raise ValueError("No se encontró la partida.")
    if str(target_match.get("calculation_version", "legacy") or "legacy") == "legacy":
        raise ValueError(
            "Esta partida pertenece a una versión histórica sin copia de reglas. "
            "No se puede recalcular automáticamente sin alterar su fórmula original."
        )
    season_id = str(target_match.get("season_id", "1"))
    start_key = (
        str(target_match.get("date", "")),
        0,
        int(target_match.get("match_id", 0) or 0),
    )
    return recalculate_season_from_event(
        season_id,
        players,
        fallback_rules,
        start_key=start_key,
        match_overrides={str(match_id): edited_payload},
    )


def compute_base_elos_from_current_history(players: List[Player], season_id: Any | None = None) -> Dict[str, float]:
    totals: Dict[str, float] = {}
    for row in repo.load_all_player_match_rows(season_id):
        name = row.get("player", "")
        totals[name] = totals.get(name, 0.0) + to_float(row.get("total_delta"))
    for name, delta in repo.sanction_elo_penalty_total(season_id).items():
        totals[name] = totals.get(name, 0.0) + delta
    return {p.name: elo_round(p.elo - totals.get(p.name, 0.0)) for p in players}


def season_standings(players: List[Player], season_id: Any) -> List[Dict[str, Any]]:
    """Devuelve ranking del dataset seleccionado.

    Temporada actual: se usa players.csv como Elo vivo.
    Temporadas pasadas: se reconstruye desde snapshot inicial + deltas guardados.
    """
    selected = str(season_id)
    current = repo.current_season_id()
    player_map = {p.name: p for p in players}
    if selected == current:
        rows = [p.to_dict() for p in players if p.active]
    else:
        end = repo.load_season_snapshot(selected, "end_elos_json")
        values = dict(end)
        if not values:
            values = dict(repo.load_season_snapshot(selected, "start_elos_json"))
            for row in repo.load_all_player_match_rows(selected):
                name = row.get("player", "")
                if name:
                    values[name] = values.get(name, 0.0) + to_float(row.get("total_delta"))
            for name, delta in repo.sanction_elo_penalty_total(selected).items():
                if name:
                    values[name] = values.get(name, 0.0) + delta
        active_flags = {p.name: p.active for p in players}
        rows = []
        for name, elo in values.items():
            rows.append({
                "name": name,
                "elo": elo_round(elo),
                "elo_text": fmt_elo(elo),
                "active": active_flags.get(name, True),
            })
    rows.sort(key=lambda r: float(r.get("elo", 0)), reverse=True)
    return [{"rank": idx + 1, **r} for idx, r in enumerate(rows)]


def current_elo_map_for_season(players: List[Player], season_id: Any) -> Dict[str, float]:
    selected = str(season_id)
    current = repo.current_season_id()
    if selected == current:
        return {p.name: p.elo for p in players}
    standings = season_standings(players, selected)
    return {row["name"]: to_float(row.get("elo")) for row in standings}


def serialize_match_bundle(
    match: Dict[str, str],
    chapters: List[Dict[str, str]],
    player_rows: List[Dict[str, str]],
) -> Dict[str, Any]:
    return {
        **match,
        "team_a_players_list": split_players(match.get("team_a_players", "")),
        "team_b_players_list": split_players(match.get("team_b_players", "")),
        "chapters_rows": chapters,
        "player_rows": player_rows,
    }


def make_state(season_id: Any | None = None) -> Dict[str, Any]:
    players, active, rules, descriptions = load_context()
    selected = resolve_read_season_id(season_id)
    current = repo.current_season_id()
    seasons = repo.load_seasons()
    season = next((s for s in seasons if str(s.get("season_id")) == selected), None)
    matches = repo.load_matches(selected)
    chapters_by_match: Dict[str, List[Dict[str, str]]] = {}
    for row in repo.load_all_chapters(selected):
        chapters_by_match.setdefault(str(row.get("match_id", "")), []).append(row)
    for rows in chapters_by_match.values():
        rows.sort(key=lambda row: int(row.get("chapter", 0) or 0))
    players_by_match: Dict[str, List[Dict[str, str]]] = {}
    for row in repo.load_all_player_match_rows(selected):
        players_by_match.setdefault(str(row.get("match_id", "")), []).append(row)
    ranking = season_standings(players, selected)
    avg = sum(float(p.get("elo", 0)) for p in ranking) / len(ranking) if ranking else 0.0
    leader = ranking[0] if ranking else None
    booster_remaining = repo.load_boosters(selected)
    maps = repo.load_maps(selected, active_only=False)
    active_maps = [m for m in maps if str(m.get("active", "1")) != "0"]
    sanctions = repo.load_sanctions(selected)
    recent_sanctions = sanctions[:10]
    active_no_elo = repo.active_no_elo_players(selected, sanctions)
    season_players = repo.load_season_players(selected)

    def player_dict_with_boosters(p: Player) -> Dict[str, Any]:
        d = p.to_dict()
        d["booster_uses"] = int(booster_remaining.get(p.name, 5))
        return d

    serialized_players = [player_dict_with_boosters(p) for p in players]
    serialized_active_players = [
        row for row, player in zip(serialized_players, players) if player.active
    ]
    user = current_user()

    return {
        "players": serialized_players,
        "active_players": serialized_active_players,
        "standings": ranking,
        "rules": [
            {"key": key, "value": rules.get(key, default_value), "description": descriptions.get(key, default_desc)}
            for key, default_value, default_desc in DEFAULT_RULES
        ],
        "matches": [
            serialize_match_bundle(
                match,
                chapters_by_match.get(str(match.get("match_id", "")), []),
                players_by_match.get(str(match.get("match_id", "")), []),
            )
            for match in matches
        ],
        "maps": maps,
        "active_maps": active_maps,
        "sanctions": sanctions,
        "recent_sanctions": recent_sanctions,
        "active_no_elo_sanctions": active_no_elo,
        "season_players": [
            {
                **row,
                "booster_uses": int(
                    booster_remaining.get(row.get("player", ""), 5)
                ),
            }
            for row in season_players
        ],
        "season_player_names": [row.get("player", "") for row in season_players],
        "seasons": [
            {
                "season_id": s.get("season_id"),
                "name": s.get("name", ""),
                "active": str(s.get("active", "0")) == "1",
                "current": str(s.get("current", "0")) == "1",
                "created_at": s.get("created_at", ""),
            }
            for s in seasons
        ],
        "selected_season_id": selected,
        "current_season_id": current,
        "selected_season_name": season.get("name", f"Temporada {selected}") if season else f"Temporada {selected}",
        "is_current_season_selected": selected == current,
        "current_user": user,
        "permissions": {
            "can_view": bool(user),
            "can_moderate": has_role("moderator"),
            "can_admin": has_role("admin"),
            "can_select_season": bool(user),
            "can_edit_history": has_role("moderator"),
        },
        "stats": {
            "active_players": len(active),
            "total_matches": len(matches),
            "leader": f"{leader['name']} • {leader['elo_text']}" if leader else "-",
            "average_elo": fmt_elo(avg),
        }
    }


def generate_balanced_teams(selected: List[str], seed: Any = None) -> Dict[str, Any]:
    import random
    rnd = random.Random(seed if seed is not None else datetime.now().timestamp())
    players, active, _, _ = load_context()
    active_names = {p.name for p in active}
    if len(selected) < 2:
        raise ValueError("Selecciona al menos 2 jugadores.")
    if len(selected) % 2 != 0:
        raise ValueError("Selecciona una cantidad par de jugadores.")
    if len(selected) > 8:
        raise ValueError("Máximo 8 jugadores para equipos 4 vs 4.")
    if any(name not in active_names for name in selected):
        raise ValueError("Hay jugadores seleccionados que no están activos.")

    team_size = len(selected) // 2
    elo_map = {p.name: p.elo for p in players}
    first = selected[0]
    candidates = []
    for combo in itertools.combinations(selected, team_size):
        if first not in combo:
            continue
        a = list(combo)
        b = [name for name in selected if name not in a]
        a_elo = sum(elo_map.get(n, 0.0) for n in a)
        b_elo = sum(elo_map.get(n, 0.0) for n in b)
        candidates.append((abs(a_elo - b_elo), a_elo, b_elo, a, b))
    candidates.sort(key=lambda item: item[0])
    pool_size = min(len(candidates), max(3, min(10, len(candidates))))
    chosen = rnd.choice(candidates[:pool_size])
    _, a_elo, b_elo, a, b = chosen
    rnd.shuffle(a)
    rnd.shuffle(b)
    return {
        "team_a": a,
        "team_b": b,
        "team_a_elo": fmt_elo(a_elo),
        "team_b_elo": fmt_elo(b_elo),
        "diff": fmt_elo(abs(a_elo - b_elo)),
        "team_a_name": make_team_name(a, elo_map),
        "team_b_name": make_team_name(b, elo_map),
    }


def get_season_base_elos(players: List[Player], season_id: Any) -> Dict[str, float]:
    """Elo inicial del dataset seleccionado.

    Usa el snapshot de temporada cuando existe. Para compatibilidad con datos
    viejos, estima el inicio restando los deltas acumulados al Elo actual.
    """
    selected = str(season_id)
    start = _season_seed_elos(players, selected)
    if start:
        return {name: elo_round(value) for name, value in start.items()}
    return compute_base_elos_from_current_history(players, selected)


def build_player_profile(player_name: str, season_id: Any | None = None) -> Dict[str, Any]:
    players, _, _, _ = load_context()
    selected = resolve_read_season_id(season_id)
    seasons = repo.load_seasons()
    season = next((s for s in seasons if str(s.get("season_id")) == selected), None)
    player = player_by_name(players, player_name)

    base_elos = get_season_base_elos(players, selected)
    player_rows_all = [r for r in repo.load_all_player_match_rows(selected) if r.get("player") == player_name]
    current_from_players = player.elo if player else 0.0
    if player_name not in base_elos:
        # Jugador agregado después del snapshot: se estima su Elo inicial dentro del dataset.
        total = sum(to_float(r.get("total_delta")) for r in player_rows_all)
        sanction_total = repo.sanction_elo_penalty_total(selected, player_name).get(player_name, 0.0)
        base_elos[player_name] = elo_round(current_from_players - total - sanction_total)

    start_elo = elo_round(base_elos.get(player_name, current_from_players))
    current_elo = start_elo
    timeline: List[Dict[str, Any]] = [{
        "label": "Inicio",
        "date": season.get("created_at", "") if season else "",
        "elo": start_elo,
        "elo_text": fmt_elo(start_elo),
        "delta": fmt_delta(0),
        "type": "Inicio",
        "match_id": "",
    }]

    matches_by_id = {str(m.get("match_id")): m for m in repo.load_matches(selected)}
    player_rows_by_match = {str(r.get("match_id")): r for r in player_rows_all}

    events: List[Dict[str, Any]] = []
    for match_id, row in player_rows_by_match.items():
        match = matches_by_id.get(match_id)
        if not match:
            continue
        events.append({
            "kind": "match",
            "date": match.get("date", ""),
            "match_id": match_id,
            "match": match,
            "row": row,
        })

    for sanction in repo.load_sanctions(season_id=selected, player=player_name):
        if sanction.get("type") in {"elo_penalty", "elo_bonus"}:
            events.append({
                "kind": "sanction_elo",
                "date": sanction.get("date", ""),
                "sanction": sanction,
            })

    for reset in repo.load_resets(selected):
        try:
            reset_players = json.loads(reset.get("players_json") or "[]")
        except Exception:
            reset_players = []
        reset_player = next((item for item in reset_players if item.get("name") == player_name), None)
        if reset_player:
            events.append({
                "kind": "reset",
                "date": reset.get("date", ""),
                "reset": reset,
                "reset_player": reset_player,
            })

    def event_sort_key(item: Dict[str, Any]) -> Tuple[str, int, int]:
        # En la misma fecha/hora, primero partida y luego soft reset.
        match_id = int(item.get("match_id") or 0) if str(item.get("match_id", "")).isdigit() else 0
        order_map = {"match": 0, "sanction_elo": 1, "reset": 2}
        order = order_map.get(item.get("kind"), 9)
        return (item.get("date", ""), order, match_id)

    events.sort(key=event_sort_key)

    wins = losses = ties = 0
    mvp = feder = ag = booster_count = 0
    match_events: List[Dict[str, Any]] = []

    for event in events:
        if event["kind"] == "match":
            match = event["match"]
            row = event["row"]
            delta = to_float(row.get("total_delta"))
            current_elo = elo_round(current_elo + delta)
            team = row.get("team", "")
            winner = match.get("winner", "")
            if winner == "Empate":
                result = "Empate"
                ties += 1
            elif (winner == "Equipo A" and team == "A") or (winner == "Equipo B" and team == "B"):
                result = "Victoria"
                wins += 1
            else:
                result = "Derrota"
                losses += 1

            labels = [x.strip() for x in str(row.get("roles", "")).split(",") if x.strip()]
            booster_used = str(row.get("booster_used", "0")) == "1"
            if booster_used:
                booster_count += 1
            if "MVP" in labels:
                mvp += 1
            if "FEDER" in labels:
                feder += 1
            if "AG" in labels:
                ag += 1

            item = {
                "type": "Partida",
                "date": match.get("date", ""),
                "match_id": match.get("match_id", ""),
                "map_name": match.get("map_name", ""),
                "team": team,
                "result": result,
                "winner": winner,
                "score": f"{match.get('total_score_a', '0')}-{match.get('total_score_b', '0')}",
                "roles": ", ".join(labels),
                "booster_used": booster_used,
                "booster_delta": fmt_delta(to_float(row.get("booster_delta"))),
                "delta": fmt_delta(delta),
                "elo_after": fmt_elo(current_elo),
            }
            match_events.append(item)
            timeline.append({
                "label": f"#{match.get('match_id')} {match.get('map_name', '')}",
                "date": match.get("date", ""),
                "elo": current_elo,
                "elo_text": fmt_elo(current_elo),
                "delta": fmt_delta(delta),
                "type": "Partida",
                "match_id": match.get("match_id", ""),
            })
        elif event["kind"] == "sanction_elo":
            sanction = event["sanction"]
            delta = to_float(sanction.get("elo_penalty"), 0.0)
            current_elo = elo_round(current_elo + delta)
            is_bonus = sanction.get("type") == "elo_bonus"
            timeline.append({
                "label": "Bonificación de Elo" if is_bonus else "Penalización de Elo",
                "date": event.get("date", ""),
                "elo": current_elo,
                "elo_text": fmt_elo(current_elo),
                "delta": fmt_delta(delta),
                "type": "Bonificación" if is_bonus else "Sanción",
                "match_id": "",
            })
        else:
            reset_player = event["reset_player"]
            before = to_float(reset_player.get("before"), current_elo)
            after = elo_round(to_float(reset_player.get("after"), current_elo))
            delta = clean_round(after - before)
            current_elo = after
            timeline.append({
                "label": "Soft reset",
                "date": event.get("date", ""),
                "elo": current_elo,
                "elo_text": fmt_elo(current_elo),
                "delta": fmt_delta(delta),
                "type": "Soft reset",
                "match_id": "",
            })

    values = [to_float(p.get("elo")) for p in timeline]
    final_elo = elo_round(values[-1] if values else start_elo)
    total_change = clean_round(final_elo - start_elo)
    played = wins + losses + ties
    winrate = clean_round((wins / played) * 100) if played else 0.0
    player_sanctions = repo.load_sanctions(season_id=selected, player=player_name)
    active_player_sanctions = [r for r in player_sanctions if str(r.get("active", "1")) != "0"]
    return {
        "name": player_name,
        "active": player.active if player else False,
        "season_id": selected,
        "season_name": season.get("name", f"Temporada {selected}") if season else f"Temporada {selected}",
        "summary": {
            "played": played,
            "wins": wins,
            "losses": losses,
            "ties": ties,
            "winrate": f"{winrate:.1f}%",
            "mvp": mvp,
            "feder": feder,
            "ag": ag,
            "boosters_used": booster_count,
            "boosters_remaining": int(repo.load_boosters(selected).get(player_name, 5)),
            "start_elo": fmt_elo(start_elo),
            "current_elo": fmt_elo(final_elo),
            "total_change": fmt_delta(total_change),
            "highest_elo": fmt_elo(max(values) if values else start_elo),
            "lowest_elo": fmt_elo(min(values) if values else start_elo),
        },
        "timeline": timeline,
        "matches": match_events,
        "sanction_status": {
            "is_sanctioned": bool(active_player_sanctions),
            "active": active_player_sanctions,
        },
        "sanctions": player_sanctions,
    }
