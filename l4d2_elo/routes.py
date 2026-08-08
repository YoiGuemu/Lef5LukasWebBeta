from io import BytesIO
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, ZipFile

from flask import Blueprint, jsonify, render_template, request, send_file, send_from_directory
from werkzeug.utils import secure_filename

from .auth import current_user, login_as_guest, login_as_staff, login_required, logout_user, require_role
from .config import APP_TITLE, DATA_DIR, DEFAULT_RULES, UPLOADS_DIR, ALLOWED_INFO_IMAGE_EXTENSIONS, MAX_INFO_IMAGE_SIZE_MB
from .models import Player
from .services import (
    build_match_rows,
    build_player_profile,
    current_elo_map_for_season,
    generate_balanced_teams,
    load_context,
    make_state,
    parse_match_payload,
    player_by_name,
    recalculate_season_from_event,
    recalculate_matches_from,
    repo,
    sanction_timeline_key,
    selected_season_id,
    set_selected_season_id,
)
from .utils import clean_round, elo_round, fmt_delta, fmt_elo, require_finite_number, to_float

bp = Blueprint("main", __name__)


def ok(**payload):
    return jsonify({"ok": True, **payload})


def fail(message: str, status: int = 400):
    return jsonify({"ok": False, "error": message}), status


def audit_change(change_type: str) -> None:
    user = current_user() or {}
    repo.append_audit(str(user.get("username", "")), change_type)


def strict_boolean(data, key: str, default=None) -> bool:
    if key not in data and default is None:
        raise ValueError(f"Valor inválido para {key}.")
    value = data.get(key, default)
    if not isinstance(value, bool):
        raise ValueError(f"Valor inválido para {key}.")
    return value


@bp.get("/")
def index():
    if not current_user():
        login_as_guest()
    return render_template("index.html", title=APP_TITLE)


@bp.get("/api/session")
def api_session():
    user = current_user()
    return ok(logged_in=bool(user), user=user)


@bp.post("/api/login/guest")
def api_login_guest():
    login_as_guest()
    return ok(message="Ingresaste como Usuario. Solo lectura.", user=current_user())


@bp.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    username = str(data.get("username", "")).strip()
    password = str(data.get("password", ""))
    if not username or not password:
        return fail("Debes ingresar usuario y contraseña.")
    user_row = repo.find_user(username)
    if not user_row or not login_as_staff(user_row, password):
        return fail("Usuario o contraseña incorrectos.", 401)
    return ok(message=f"Sesión iniciada como {current_user()['role_label']}.", user=current_user())


@bp.post("/api/logout")
def api_logout():
    logout_user()
    return ok(message="Sesión cerrada.")


@bp.get("/api/state")
@login_required
def api_state():
    season_id = request.args.get("season_id")
    return ok(data=make_state(season_id))


@bp.put("/api/seasons/select")
@login_required
def api_select_season():
    try:
        data = request.get_json(silent=True) or {}
        season_id = data.get("season_id")
        set_selected_season_id(season_id)
        return ok(message="Dataset de temporada seleccionado.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/seasons/<int:season_id>")
@require_role("admin")
def api_rename_season(season_id: int):
    try:
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        if not name:
            return fail("El nombre de la temporada no puede estar vacío.")
        repo.rename_season(season_id, name)
        audit_change("season.rename")
        return ok(message="Temporada renombrada.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.post("/api/seasons")
@require_role("admin")
def api_create_season():
    try:
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        new_season = repo.create_new_season(name)
        set_selected_season_id(new_season["season_id"])
        audit_change("season.create")
        return ok(message=f"Nueva temporada creada: {new_season['name']}.", state=make_state(new_season["season_id"]))
    except Exception as exc:
        return fail(str(exc))


@bp.get("/api/players/<path:name>/profile")
@login_required
def api_player_profile(name: str):
    try:
        season_id = request.args.get("season_id") or selected_season_id()
        profile = build_player_profile(unquote(name), season_id)
        return ok(data=profile)
    except Exception as exc:
        return fail(str(exc))




@bp.get("/uploads/<path:filename>")
@login_required
def uploaded_file(filename: str):
    return send_from_directory(UPLOADS_DIR, filename)


@bp.get("/api/info/pages")
@login_required
def api_info_pages():
    try:
        return ok(data=repo.info_pages_meta())
    except Exception as exc:
        return fail(str(exc))


@bp.get("/api/info/pages/<page_key>")
@login_required
def api_info_page(page_key: str):
    try:
        return ok(data=repo.load_info_page(page_key))
    except Exception as exc:
        return fail(str(exc), 404)


@bp.put("/api/info/pages/<page_key>")
@require_role("admin")
def api_update_info_page(page_key: str):
    try:
        data = request.get_json(silent=True) or {}
        content = str(data.get("content", ""))
        page = repo.save_info_page(page_key, content)
        audit_change("info.update")
        return ok(message="Información actualizada.", data=page)
    except Exception as exc:
        return fail(str(exc))


@bp.post("/api/info/upload")
@require_role("admin")
def api_upload_info_image():
    try:
        if request.content_length and request.content_length > MAX_INFO_IMAGE_SIZE_MB * 1024 * 1024 + 1024 * 128:
            return fail(f"La imagen supera el límite de {MAX_INFO_IMAGE_SIZE_MB} MB.")
        if "image" not in request.files:
            return fail("Debes seleccionar una imagen.")
        file = request.files["image"]
        if not file or not file.filename:
            return fail("Debes seleccionar una imagen válida.")
        raw_name = secure_filename(file.filename)
        ext = raw_name.rsplit(".", 1)[-1].lower() if "." in raw_name else ""
        if ext not in ALLOWED_INFO_IMAGE_EXTENSIONS:
            return fail("Formato no permitido. Usa PNG, JPG, JPEG o WEBP.")
        stem = Path(raw_name).stem[:60] or "imagen"
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        filename = f"{stem}_{stamp}.{ext}"
        UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
        path = UPLOADS_DIR / filename
        file.save(path)
        if path.stat().st_size > MAX_INFO_IMAGE_SIZE_MB * 1024 * 1024:
            path.unlink(missing_ok=True)
            return fail(f"La imagen supera el límite de {MAX_INFO_IMAGE_SIZE_MB} MB.")
        url = f"/uploads/{filename}"
        audit_change("info.image_upload")
        return ok(message="Imagen subida.", data={"filename": filename, "url": url, "markdown": f"![Descripción de la imagen]({url})"})
    except Exception as exc:
        return fail(str(exc))

@bp.post("/api/auto-teams")
@require_role("moderator")
def api_auto_teams():
    try:
        data = request.get_json(silent=True) or {}
        selected = [str(x).strip() for x in data.get("players", []) if str(x).strip()]
        teams = generate_balanced_teams(selected, data.get("seed"))
        return ok(data=teams)
    except Exception as exc:
        return fail(str(exc))


@bp.post("/api/matches")
@require_role("moderator")
def api_create_match():
    try:
        season_id = selected_season_id()
        if str(season_id) != str(repo.current_season_id()):
            return fail("Solo puedes registrar partidas en la temporada actual. Selecciona la temporada actual desde Administración.")
        players, _, rules, _ = load_context()
        date_text = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")
        active_names = {player.name for player in players if player.active}
        eligible_names = [
            name for name in repo.season_player_names(season_id, date_text)
            if name in active_names
        ]
        payload = parse_match_payload(
            request.get_json(silent=True) or {},
            players,
            season_id,
            eligible_names,
        )
        elo_map = current_elo_map_for_season(players, season_id)
        team_a_elo = clean_round(sum(elo_map.get(n, 0.0) for n in payload["team_a"]))
        team_b_elo = clean_round(sum(elo_map.get(n, 0.0) for n in payload["team_b"]))
        match_id = repo.next_match_id()
        no_elo_assignments = repo.allocate_no_elo_assignments(
            season_id,
            payload["team_a"] + payload["team_b"],
            date_text,
        )
        match_row, chapter_rows, player_rows = build_match_rows(
            match_id,
            season_id,
            date_text,
            payload,
            team_a_elo,
            team_b_elo,
            elo_map,
            rules,
            no_elo_assignments,
        )
        repo.apply_booster_usage_change(season_id, [], payload.get("booster_players", []))
        players_by_name = {p.name: p for p in players}
        for row in player_rows:
            name = row["player"]
            if name in players_by_name:
                players_by_name[name].elo = elo_round(players_by_name[name].elo + to_float(row.get("total_delta")))
        repo.append_match(match_row, chapter_rows, player_rows)
        repo.sync_no_elo_sanction_balances(season_id)
        repo.save_players(players)
        audit_change("match.create")
        return ok(message=f"Partida #{match_id} registrada correctamente.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/matches/<int:match_id>")
@require_role("moderator")
def api_update_match(match_id: int):
    try:
        players, _, rules, _ = load_context()
        match, _, old_player_rows = repo.load_match_bundle(match_id)
        if not match:
            return fail("No se encontró la partida.", 404)
        season_id = str(match.get("season_id", "1"))
        if str(match.get("calculation_version", "legacy") or "legacy") == "legacy":
            return fail(
                "Esta partida usa una fórmula histórica que ya no está disponible. "
                "Se conserva en solo lectura para no alterar su Elo original."
            )
        eligible_names = repo.season_player_names(
            season_id,
            str(match.get("date", "")),
        )
        payload = parse_match_payload(
            request.get_json(silent=True) or {},
            players,
            season_id,
            eligible_names,
        )
        old_boosters = [r.get("player", "") for r in old_player_rows if str(r.get("booster_used", "0")) == "1"]
        new_boosters = list(payload.get("booster_players", []))
        repo.apply_booster_usage_change(season_id, old_boosters, new_boosters)
        recalculated = recalculate_matches_from(match_id, payload, players, rules)
        later = max(0, recalculated - 1)
        suffix = f" y {later} partida(s) posterior(es)" if later else ""
        audit_change("match.update")
        return ok(message=f"Partida #{match_id}{suffix} recalculada(s) correctamente.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.delete("/api/matches/<int:match_id>")
@require_role("moderator")
def api_delete_match(match_id: int):
    try:
        players, _, rules, _ = load_context()
        match, _, old_player_rows = repo.load_match_bundle(match_id)
        if not match:
            return fail("No se encontró la partida.", 404)
        season_id = str(match.get("season_id", "1"))
        if str(match.get("calculation_version", "legacy") or "legacy") == "legacy":
            return fail(
                "Esta partida usa una fórmula histórica que ya no está disponible. "
                "Se conserva en solo lectura para no alterar su Elo original."
            )
        target_key = (
            str(match.get("date", "")),
            0,
            int(match.get("match_id", 0) or 0),
        )
        old_boosters = [r.get("player", "") for r in old_player_rows if str(r.get("booster_used", "0")) == "1"]
        repo.apply_booster_usage_change(season_id, old_boosters, [])
        repo.delete_match(match_id)
        recalculate_season_from_event(season_id, players, rules, start_key=target_key)
        audit_change("match.delete")
        return ok(message=f"Partida #{match_id} eliminada.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.get("/api/sanctions")
@login_required
def api_list_sanctions():
    try:
        season_id = request.args.get("season_id") or selected_season_id()
        return ok(data=repo.load_sanctions(season_id=season_id))
    except Exception as exc:
        return fail(str(exc))


def _is_timeline_event(row):
    return bool(row) and row.get("type") in {
        "elo_penalty",
        "elo_bonus",
        "no_elo_matches",
    }


def _recalculate_from_sanction(row, start_key=None):
    players, _, rules, _ = load_context()
    return recalculate_season_from_event(
        row.get("season_id", repo.current_season_id()),
        players,
        rules,
        start_key=start_key or sanction_timeline_key(row),
    )


@bp.post("/api/sanctions")
@require_role("moderator")
def api_create_sanction():
    try:
        season_id = selected_season_id()
        if str(season_id) != str(repo.current_season_id()):
            return fail("Solo puedes asignar sanciones en la temporada actual. Selecciona la temporada actual desde Administración.")
        data = request.get_json(silent=True) or {}
        player = str(data.get("player", "")).strip()
        sanction_type = str(data.get("type", "")).strip()
        reason = str(data.get("reason", "")).strip()
        matches = data.get("matches", 0)
        elo_penalty = data.get("elo_penalty", 0)
        user = current_user() or {}
        sanctions_before = repo.load_sanctions()
        try:
            row = repo.create_sanction(
                season_id=season_id,
                player=player,
                sanction_type=sanction_type,
                matches=matches,
                elo_penalty=elo_penalty,
                reason=reason,
                created_by=user.get("username", ""),
            )
            recalculated = _recalculate_from_sanction(row) if _is_timeline_event(row) else 0
        except Exception:
            repo.save_sanctions(sanctions_before)
            raise
        suffix = f" Se recalcularon {recalculated} partida(s) posterior(es)." if recalculated else ""
        audit_change("sanction.create")
        return ok(message=f"Registro de Elo/sanción asignado correctamente.{suffix}", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/sanctions/<int:sanction_id>")
@require_role("moderator")
def api_update_sanction(sanction_id: int):
    try:
        data = request.get_json(silent=True) or {}
        player = str(data.get("player", "")).strip()
        sanction_type = str(data.get("type", "")).strip()
        reason = str(data.get("reason", "")).strip()
        matches = data.get("matches", 0)
        elo_penalty = data.get("elo_penalty", 0)
        sanctions_before = repo.load_sanctions()
        old_row = repo.get_sanction(sanction_id)
        if not old_row:
            return fail("La sanción no existe.", 404)
        start_key = sanction_timeline_key(old_row)
        try:
            old_row, new_row = repo.update_sanction(
                sanction_id=sanction_id,
                player=player,
                sanction_type=sanction_type,
                matches=matches,
                elo_penalty=elo_penalty,
                reason=reason,
            )
            recalculated = _recalculate_from_sanction(new_row, start_key) if _is_timeline_event(old_row) or _is_timeline_event(new_row) else 0
        except Exception:
            repo.save_sanctions(sanctions_before)
            raise
        suffix = f" Se recalcularon {recalculated} partida(s) posterior(es)." if recalculated else ""
        audit_change("sanction.update")
        return ok(message=f"Registro actualizado correctamente.{suffix}", state=make_state(selected_season_id()))
    except Exception as exc:
        return fail(str(exc))


@bp.delete("/api/sanctions/<int:sanction_id>")
@require_role("moderator")
def api_delete_sanction(sanction_id: int):
    try:
        sanctions_before = repo.load_sanctions()
        old_row = repo.get_sanction(sanction_id)
        if not old_row:
            return fail("La sanción no existe.", 404)
        start_key = sanction_timeline_key(old_row)
        try:
            old_row = repo.delete_sanction(sanction_id)
            recalculated = _recalculate_from_sanction(old_row, start_key) if _is_timeline_event(old_row) else 0
        except Exception:
            repo.save_sanctions(sanctions_before)
            raise
        suffix = f" Se recalcularon {recalculated} partida(s) posterior(es)." if recalculated else ""
        audit_change("sanction.delete")
        return ok(message=f"Registro eliminado correctamente.{suffix}", state=make_state(selected_season_id()))
    except Exception as exc:
        return fail(str(exc))


@bp.post("/api/players")
@require_role("admin")
def api_create_player():
    try:
        data = request.get_json(silent=True) or {}
        name = str(data.get("name", "")).strip()
        elo = elo_round(require_finite_number(data.get("elo"), "Elo inicial", -100000, 100000))
        if not name:
            return fail("Debes escribir el nombre del jugador.")
        players, _, _, _ = load_context()
        if any(p.name.lower() == name.lower() for p in players):
            return fail("Ya existe un jugador con ese nombre.")
        if any(
            str(row.get("player", "")).strip().lower() == name.lower()
            for row in repo.load_season_players()
        ):
            return fail(
                "Ya existe una identidad histórica con ese nombre. "
                "Usa otro nombre para no mezclar jugadores."
            )
        players.append(Player(name, elo, True))
        repo.save_players(players)
        repo.add_player_to_season_seed(repo.current_season_id(), name, elo)
        repo.set_booster_remaining(repo.current_season_id(), name, 5)
        audit_change("player.create")
        return ok(message="Jugador agregado.", state=make_state())
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/players/<path:old_name>")
@require_role("admin")
def api_update_player(old_name: str):
    try:
        old_name = unquote(old_name)
        data = request.get_json(silent=True) or {}
        new_name = str(data.get("name", old_name)).strip()
        if "elo" in data:
            return fail("El ELO se modifica desde la sección Sanciones mediante una penalización o bonificación.")
        players, _, _, _ = load_context()
        target = player_by_name(players, old_name)
        if not target:
            return fail("No se encontró el jugador.", 404)
        if not new_name:
            return fail("El nombre no puede estar vacío.")
        if new_name.lower() != old_name.lower() and any(p.name.lower() == new_name.lower() for p in players):
            return fail("Ya existe otro jugador con ese nombre.")
        if new_name.lower() != old_name.lower() and any(
            str(row.get("player", "")).strip().lower() == new_name.lower()
            for row in repo.load_season_players()
        ):
            return fail(
                "Ya existe una identidad histórica con ese nombre. "
                "No se pueden fusionar jugadores por nombre."
            )
        booster_uses_raw = data.get("booster_uses", None)
        target.name = new_name
        repo.save_players(players)
        if new_name != old_name:
            repo.rename_player_in_history(old_name, new_name)
        if booster_uses_raw is not None:
            repo.set_booster_remaining(selected_season_id(), new_name, booster_uses_raw)
        audit_change("player.update")
        return ok(message="Jugador actualizado.", state=make_state())
    except Exception as exc:
        return fail(str(exc))


@bp.delete("/api/players/<path:name>/permanent")
@require_role("admin")
def api_delete_player_permanent(name: str):
    try:
        name = unquote(name)
        repo.delete_player_permanently(name)
        audit_change("player.delete")
        return ok(message="Jugador eliminado permanentemente. El historial antiguo se conserva.", state=make_state())
    except Exception as exc:
        return fail(str(exc))



@bp.post("/api/maps")
@require_role("admin")
def api_create_map():
    try:
        data = request.get_json(silent=True) or {}
        season_id = selected_season_id()
        name = str(data.get("name", "")).strip()
        chapters = data.get("chapters", 0)
        active = strict_boolean(data, "active", True)
        repo.create_map(season_id, name, chapters, active)
        audit_change("map.create")
        return ok(message="Mapa agregado a la temporada.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/maps/<int:map_id>")
@require_role("admin")
def api_update_map(map_id: int):
    try:
        data = request.get_json(silent=True) or {}
        season_id = selected_season_id()
        name = str(data.get("name", "")).strip()
        chapters = data.get("chapters", 0)
        active = strict_boolean(data, "active")
        row = repo.update_map(map_id, name, chapters, active, season_id)
        audit_change("map.update")
        return ok(message="Mapa actualizado.", state=make_state(row.get("season_id")))
    except Exception as exc:
        return fail(str(exc))


@bp.delete("/api/maps/<int:map_id>")
@require_role("admin")
def api_delete_map(map_id: int):
    try:
        season_id = selected_season_id()
        repo.delete_map_permanently(map_id, season_id)
        audit_change("map.delete")
        return ok(message="Mapa eliminado permanentemente.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/rules")
@require_role("admin")
def api_update_rules():
    try:
        data = request.get_json(silent=True) or {}
        updates = data.get("rules", {})
        _, _, rules, descriptions = load_context()
        valid_keys = {key for key, _, _ in DEFAULT_RULES}
        for key, value in updates.items():
            if key in valid_keys:
                if key.startswith("rank_"):
                    minimum, maximum = 0, 100000
                else:
                    minimum, maximum = (0 if key == "diff_threshold" else -1000), 1000
                rules[key] = require_finite_number(value, f"regla {key}", minimum, maximum)
        amateur_min = rules.get("rank_amateur_min", 25.0)
        pro_min = rules.get("rank_pro_min", 50.0)
        if amateur_min < 0.1:
            return fail("El rango Amateur debe comenzar como mínimo en 0.1 de Elo.")
        if pro_min - amateur_min < 0.1:
            return fail("El rango Pro debe comenzar al menos 0.1 de Elo después de Amateur.")
        repo.save_rules(rules, descriptions)
        audit_change("rules.update")
        return ok(message="Reglas actualizadas.", state=make_state())
    except Exception as exc:
        return fail(str(exc))


@bp.post("/api/soft-reset/preview")
@require_role("admin")
def api_soft_reset_preview():
    try:
        if str(selected_season_id()) != str(repo.current_season_id()):
            return fail("El soft reset solo se puede previsualizar en la temporada actual. Selecciónala desde Administración.")
        data = request.get_json(silent=True) or {}
        factor = require_finite_number(data.get("factor", 0.3), "factor de soft reset", 0, 1)
        players, active, _, _ = load_context()
        if not active:
            return fail("No hay jugadores activos.")
        average = sum(p.elo for p in active) / len(active)
        rows = []
        for p in active:
            new_elo = elo_round(average + (p.elo - average) * factor)
            rows.append({"name": p.name, "before": fmt_elo(p.elo), "after": fmt_elo(new_elo), "delta": fmt_delta(new_elo - p.elo)})
        return ok(data={"average": fmt_elo(average), "factor": factor, "rows": rows})
    except Exception as exc:
        return fail(str(exc))


@bp.post("/api/soft-reset/apply")
@require_role("admin")
def api_soft_reset_apply():
    try:
        season_id = selected_season_id()
        if str(season_id) != str(repo.current_season_id()):
            return fail("El soft reset solo se puede aplicar en la temporada actual. Selecciónala desde Administración.")
        data = request.get_json(silent=True) or {}
        factor = require_finite_number(data.get("factor", 0.3), "factor de soft reset", 0, 1)
        players, active, _, _ = load_context()
        if not active:
            return fail("No hay jugadores activos.")
        average = sum(p.elo for p in active) / len(active)
        before_after = []
        for p in players:
            if p.active:
                before = p.elo
                p.elo = elo_round(average + (p.elo - average) * factor)
                before_after.append({"name": p.name, "before": fmt_elo(before), "after": fmt_elo(p.elo)})
        repo.save_players(players)
        repo.log_reset(season_id, factor, average, before_after)
        audit_change("soft_reset.apply")
        return ok(message="Soft reset aplicado correctamente.", state=make_state(season_id))
    except Exception as exc:
        return fail(str(exc))


@bp.get("/api/users/moderators")
@require_role("admin")
def api_list_moderators():
    try:
        users = []
        for row in repo.load_users():
            if row.get("role") == "moderator":
                users.append({
                    "username": row.get("username", ""),
                    "role": row.get("role", "moderator"),
                    "active": str(row.get("active", "1")) != "0",
                    "created_at": row.get("created_at", ""),
                })
        return ok(data=users)
    except Exception as exc:
        return fail(str(exc))


@bp.get("/api/audit-log")
@require_role("admin")
def api_audit_log():
    try:
        return ok(data=repo.load_audit_log(request.args.get("limit", 200)))
    except Exception as exc:
        return fail(str(exc))


@bp.get("/api/admin/data-backup")
@require_role("admin")
def api_download_data_backup():
    """Genera un ZIP temporal en memoria con los CSV de data/."""
    try:
        csv_files = sorted(
            (path for path in DATA_DIR.rglob("*.csv") if path.is_file()),
            key=lambda path: path.relative_to(DATA_DIR).as_posix().lower(),
        )
        if not csv_files:
            return fail("No hay archivos CSV disponibles para descargar.", 404)

        archive_buffer = BytesIO()
        with ZipFile(
            archive_buffer,
            mode="w",
            compression=ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            for csv_path in csv_files:
                archive.write(
                    csv_path,
                    arcname=csv_path.relative_to(DATA_DIR).as_posix(),
                )
        archive_buffer.seek(0)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        response = send_file(
            archive_buffer,
            mimetype="application/zip",
            as_attachment=True,
            download_name=f"l5l_data_csv_{timestamp}.zip",
            max_age=0,
        )
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        return response
    except Exception as exc:
        return fail(f"No se pudo generar el respaldo: {exc}", 500)


@bp.post("/api/users/moderators")
@require_role("admin")
def api_create_moderator():
    try:
        data = request.get_json(silent=True) or {}
        username = str(data.get("username", "")).strip()
        password = str(data.get("password", ""))
        row = repo.create_moderator(username, password)
        audit_change("moderator.create")
        return ok(message=f"Moderador {row['username']} creado correctamente.")
    except Exception as exc:
        return fail(str(exc))


@bp.put("/api/users/moderators/<path:username>")
@require_role("admin")
def api_update_moderator(username: str):
    try:
        data = request.get_json(silent=True) or {}
        new_username = str(data.get("username", "")).strip()
        password = data.get("password", None)
        repo.update_moderator(unquote(username), new_username, password)
        audit_change("moderator.update")
        return ok(message="Moderador actualizado correctamente.")
    except Exception as exc:
        return fail(str(exc))


@bp.delete("/api/users/moderators/<path:username>")
@require_role("admin")
def api_delete_moderator(username: str):
    try:
        repo.delete_moderator_permanently(unquote(username))
        audit_change("moderator.delete")
        return ok(message="Moderador eliminado permanentemente.")
    except Exception as exc:
        return fail(str(exc))
