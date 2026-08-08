let state = null;
let selectedHistoryId = null;
let editMatchId = null;
let selectedProfileName = null;
let currentProfile = null;
let rerollSeed = Date.now();
let autoSelectedPlayers = new Set();
let infoPages = [];
let currentInfoKey = "reglas";
let currentInfoPage = null;
let infoEditorOpen = false;
let editingSanctionId = null;

const $ = (id) => document.getElementById(id);

const ROLE_LEVEL = { user: 1, moderator: 2, admin: 3 };
let currentUser = null;

function hasRole(role) {
  const current = currentUser?.role || state?.current_user?.role || null;
  return (ROLE_LEVEL[current] || 0) >= (ROLE_LEVEL[role] || 0);
}

function isStaffSession(user = currentUser) {
  return Boolean(user?.authenticated && ['moderator', 'admin'].includes(user?.role));
}

function setAuthView(loggedIn, user = null) {
  currentUser = user;
  document.body.classList.toggle('auth-ready', loggedIn);
  document.body.classList.toggle('auth-locked', !loggedIn);
  if ($('sidebar-user-name')) $('sidebar-user-name').textContent = user?.username || 'Sin sesión';
  if ($('sidebar-user-role')) $('sidebar-user-role').textContent = user?.role_label || '-';
  if ($('session-btn')) $('session-btn').textContent = isStaffSession(user) ? 'Cerrar sesión' : 'Iniciar sesión';
}

function openStaffLogin() {
  const modal = $('login-screen');
  if (!modal) return;
  modal.classList.remove('hidden');
  modal.setAttribute('aria-hidden', 'false');
  $('session-btn')?.setAttribute('aria-expanded', 'true');
  document.body.classList.add('login-modal-open');
  setTimeout(() => $('login-username')?.focus(), 0);
}

function closeStaffLogin() {
  const modal = $('login-screen');
  if (!modal) return;
  modal.classList.add('hidden');
  modal.setAttribute('aria-hidden', 'true');
  $('session-btn')?.setAttribute('aria-expanded', 'false');
  document.body.classList.remove('login-modal-open');
  if ($('login-password')) $('login-password').value = '';
  $('session-btn')?.focus();
}

async function checkSession() {
  try {
    const json = await api('/api/session');
    if (json.logged_in) {
      setAuthView(true, json.user);
      await loadState();
      await loadInfoPages();
    } else {
      await loginGuest(false);
    }
  } catch (err) {
    setAuthView(false);
    toast('No se pudo cargar el acceso de Usuario.', true);
  }
}

async function loginGuest(showMessage = false) {
  try {
    const json = await api('/api/login/guest', { method: 'POST', body: JSON.stringify({}) });
    setAuthView(true, json.user);
    await loadState();
    await loadInfoPages();
    if (showMessage) toast(json.message || 'Ingresaste como Usuario.');
  } catch (err) { toast(err.message, true); }
}

async function loginStaff() {
  try {
    const json = await api('/api/login', {
      method: 'POST',
      body: JSON.stringify({ username: $('login-username').value, password: $('login-password').value })
    });
    $('login-password').value = '';
    setAuthView(true, json.user);
    closeStaffLogin();
    toast(json.message || 'Sesión iniciada.');
    await loadState();
    await loadInfoPages();
  } catch (err) { toast(err.message, true); }
}

async function logout() {
  try { await api('/api/logout', { method: 'POST', body: JSON.stringify({}) }); } catch (_) {}
  state = null;
  selectedHistoryId = null;
  selectedProfileName = null;
  currentProfile = null;
  showPage('dashboard');
  await loginGuest(false);
  toast('Sesión cerrada. Continúas como Usuario.');
}

async function handleSessionAction() {
  if (isStaffSession()) await logout();
  else openStaffLogin();
}

function applyPermissions() {
  if (!state) return;
  currentUser = state.current_user || currentUser;
  document.querySelectorAll('[data-min-role]').forEach(element => {
    const minRole = element.dataset.minRole || 'user';
    element.classList.toggle('role-hidden', !hasRole(minRole));
  });
  const active = document.querySelector('.nav-btn.active');
  if (active && active.classList.contains('role-hidden')) showPage('dashboard');
  for (const id of ['season-select-standings', 'season-select-history', 'season-select-admin']) {
    if ($(id)) {
      $(id).disabled = !state.permissions?.can_select_season;
      $(id).title = state.permissions?.can_select_season ? 'Esta selección solo afecta tu sesión.' : '';
    }
  }
  if ($('sidebar-user-name')) $('sidebar-user-name').textContent = currentUser?.username || 'Usuario';
  if ($('sidebar-user-role')) $('sidebar-user-role').textContent = currentUser?.role_label || 'Usuario';
}

function escapeHtml(value) {
  return String(value ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#039;');
}

function truncateText(value, maxLength = 48) {
  const text = String(value ?? '').trim();
  if (text.length <= maxLength) return text;
  return `${text.slice(0, maxLength).trimEnd()}…`;
}

function deltaClass(value) {
  const n = Number(String(value ?? 0).replace(',', '.'));
  if (n > 0) return 'positive';
  if (n < 0) return 'negative';
  return 'neutral';
}

function toast(message, isError = false) {
  const el = $('toast');
  el.textContent = message;
  el.classList.toggle('error', isError);
  el.classList.add('show');
  setTimeout(() => el.classList.remove('show'), 3200);
}

async function api(path, options = {}) {
  const config = {
    headers: { 'Content-Type': 'application/json' },
    credentials: 'same-origin',
    ...options,
  };
  const res = await fetch(path, config);
  let json = {};
  try { json = await res.json(); } catch (_) { json = { ok: false, error: 'Respuesta inválida del servidor.' }; }
  if (!json.ok) {
    throw new Error(json.error || 'Ocurrió un error.' );
  }
  return json;
}

async function loadState(seasonId = null) {
  const path = seasonId ? `/api/state?season_id=${encodeURIComponent(seasonId)}` : '/api/state';
  const json = await api(path);
  state = json.data;
  renderAll();
}

function setStateFromResponse(json) {
  if (json.state) {
    state = json.state.data || json.state;
  }
  renderAll();
  if (json.message) toast(json.message);
}

function renderAll() {
  if (!state) return;
  currentUser = state.current_user || currentUser;
  applyPermissions();
  renderSeasonSelectors();
  renderDashboard();
  renderInfo();
  renderMapSelect();
  renderStandings();
  renderAutoPlayers();
  renderTeamSlots('a');
  renderTeamSlots('b');
  updateTeamSummary();
  updateRolesAndManual();
  renderHistory();
  renderSanctions();
  renderAdminMaps();
  renderAdminPlayers();
  renderRules();
  renderSeasonControls();
  if (currentProfile) renderPlayerProfile(currentProfile);
}

function safeUrl(url) {
  const value = String(url || '').trim();
  if (value.startsWith('/uploads/')) return value;
  if (value.startsWith('http://') || value.startsWith('https://')) return value;
  return '#';
}

function renderInlineMarkdown(text) {
  let html = escapeHtml(text);
  html = html.replace(/!\[([^\]]*)\]\(([^)]+)\)/g, (_, alt, url) => `<img src="${safeUrl(url)}" alt="${escapeHtml(alt)}">`);
  html = html.replace(/\[([^\]]+)\]\(([^)]+)\)/g, (_, label, url) => `<a href="${safeUrl(url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(label)}</a>`);
  html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
  html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  html = html.replace(/\*([^*]+)\*/g, '<em>$1</em>');
  return html;
}

function isMarkdownTableStart(lines, i) {
  return lines[i]?.trim().startsWith('|') && lines[i + 1]?.trim().match(/^\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?$/);
}

function parseTable(lines, start) {
  const rows = [];
  let i = start;
  while (i < lines.length && lines[i].trim().startsWith('|')) {
    rows.push(lines[i].trim());
    i++;
  }
  const cells = row => row.replace(/^\|/, '').replace(/\|$/, '').split('|').map(c => c.trim());
  const header = cells(rows[0] || '');
  const aligns = cells(rows[1] || '').map(c => c.startsWith(':') && c.endsWith(':') ? 'center' : c.endsWith(':') ? 'right' : 'left');
  const body = rows.slice(2).map(r => cells(r));
  let html = '<div class="table-wrap info-table-wrap"><table><thead><tr>';
  html += header.map((h, idx) => `<th class="${aligns[idx] === 'right' ? 'right' : ''}">${renderInlineMarkdown(h)}</th>`).join('');
  html += '</tr></thead><tbody>';
  html += body.map(row => `<tr>${row.map((c, idx) => `<td class="${aligns[idx] === 'right' ? 'right' : ''}">${renderInlineMarkdown(c)}</td>`).join('')}</tr>`).join('');
  html += '</tbody></table></div>';
  return { html, next: i };
}

function markdownToHtml(markdown) {
  const lines = String(markdown || '').replace(/\r\n/g, '\n').split('\n');
  let html = '';
  let i = 0;
  let inList = false;
  let inOrdered = false;
  let inCode = false;
  let codeBuffer = [];

  const closeList = () => {
    if (inList) { html += inOrdered ? '</ol>' : '</ul>'; inList = false; inOrdered = false; }
  };

  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trimEnd();
    const trimmed = line.trim();

    if (trimmed.startsWith('```')) {
      if (inCode) {
        html += `<pre><code>${escapeHtml(codeBuffer.join('\n'))}</code></pre>`;
        codeBuffer = [];
        inCode = false;
      } else {
        closeList();
        inCode = true;
      }
      i++;
      continue;
    }
    if (inCode) { codeBuffer.push(raw); i++; continue; }

    if (!trimmed) { closeList(); i++; continue; }

    if (isMarkdownTableStart(lines, i)) {
      closeList();
      const parsed = parseTable(lines, i);
      html += parsed.html;
      i = parsed.next;
      continue;
    }

    const heading = trimmed.match(/^(#{1,6})\s+(.*)$/);
    if (heading) {
      closeList();
      const level = Math.min(heading[1].length, 4);
      html += `<h${level}>${renderInlineMarkdown(heading[2])}</h${level}>`;
      i++;
      continue;
    }

    if (trimmed.startsWith('> ')) {
      closeList();
      html += `<blockquote>${renderInlineMarkdown(trimmed.slice(2))}</blockquote>`;
      i++;
      continue;
    }

    const unordered = trimmed.match(/^[-*]\s+(.*)$/);
    const ordered = trimmed.match(/^\d+[.)]\s+(.*)$/);
    if (unordered || ordered) {
      const wantOrdered = Boolean(ordered);
      if (!inList || inOrdered !== wantOrdered) { closeList(); html += wantOrdered ? '<ol>' : '<ul>'; inList = true; inOrdered = wantOrdered; }
      const content = (unordered ? unordered[1] : ordered[1]);
      html += `<li>${renderInlineMarkdown(content)}</li>`;
      i++;
      continue;
    }

    closeList();
    html += `<p>${renderInlineMarkdown(trimmed)}</p>`;
    i++;
  }
  closeList();
  if (inCode) html += `<pre><code>${escapeHtml(codeBuffer.join('\n'))}</code></pre>`;
  return html || '<p class="neutral">Sin contenido.</p>';
}

async function loadInfoPages() {
  try {
    const json = await api('/api/info/pages');
    infoPages = json.data || [];
    if (!infoPages.some(p => p.key === currentInfoKey)) currentInfoKey = infoPages[0]?.key || 'reglas';
    await loadInfoPage(currentInfoKey);
  } catch (err) { toast(err.message, true); }
}

async function loadInfoPage(key) {
  try {
    currentInfoKey = key;
    const json = await api(`/api/info/pages/${encodeURIComponent(key)}`);
    currentInfoPage = json.data;
    infoEditorOpen = false;
    renderInfo();
  } catch (err) { toast(err.message, true); }
}

function renderInfo() {
  if (!$('info-tabs')) return;
  const pages = infoPages.length ? infoPages : [
    {key:'reglas', title:'Reglas'}, {key:'elo', title:'Sobre el ELO'}, {key:'potenciadores', title:'Potenciadores'}, {key:'sanciones', title:'Sanciones'}, {key:'otros', title:'Otros'}
  ];
  $('info-tabs').innerHTML = pages.map(p => `<button class="info-tab ${p.key === currentInfoKey ? 'active' : ''}" data-info-key="${escapeHtml(p.key)}">${escapeHtml(p.title)}</button>`).join('');
  document.querySelectorAll('.info-tab').forEach(btn => btn.addEventListener('click', () => loadInfoPage(btn.dataset.infoKey)));

  const page = currentInfoPage || pages.find(p => p.key === currentInfoKey) || pages[0];
  if ($('info-title')) $('info-title').textContent = page.title || 'Información';
  if ($('info-rendered')) $('info-rendered').innerHTML = markdownToHtml(page.content || '');
  if ($('info-editor')) $('info-editor').value = page.content || '';

  const canEdit = hasRole('admin');
  if ($('info-edit-toggle-btn')) $('info-edit-toggle-btn').classList.toggle('hidden', !canEdit);
  if ($('info-editor-panel')) $('info-editor-panel').classList.toggle('hidden', !canEdit || !infoEditorOpen);
}

function insertAtCursor(textarea, text) {
  if (!textarea) return;
  const start = textarea.selectionStart || 0;
  const end = textarea.selectionEnd || 0;
  const before = textarea.value.slice(0, start);
  const after = textarea.value.slice(end);
  textarea.value = before + text + after;
  const pos = start + text.length;
  textarea.focus();
  textarea.setSelectionRange(pos, pos);
}

async function saveInfoPage() {
  if (!hasRole('admin')) { toast('Solo Admin puede editar información.', true); return; }
  try {
    const json = await api(`/api/info/pages/${encodeURIComponent(currentInfoKey)}`, {
      method: 'PUT',
      body: JSON.stringify({ content: $('info-editor').value })
    });
    currentInfoPage = json.data;
    infoEditorOpen = false;
    renderInfo();
    toast(json.message || 'Información guardada.');
  } catch (err) { toast(err.message, true); }
}

async function uploadInfoImage() {
  if (!hasRole('admin')) { toast('Solo Admin puede subir imágenes.', true); return; }
  const input = $('info-image-input');
  if (!input || !input.files || !input.files[0]) return;
  const form = new FormData();
  form.append('image', input.files[0]);
  try {
    const res = await fetch('/api/info/upload', { method: 'POST', body: form, credentials: 'same-origin' });
    const json = await res.json();
    if (!json.ok) throw new Error(json.error || 'No se pudo subir la imagen.');
    $('info-image-markdown').value = json.data.markdown;
    insertAtCursor($('info-editor'), `\n${json.data.markdown}\n`);
    $('info-rendered').innerHTML = markdownToHtml($('info-editor').value);
    toast(json.message || 'Imagen subida.');
  } catch (err) { toast(err.message, true); }
}

function playerEloMap() {
  const map = {};
  for (const p of (state?.players || [])) map[p.name] = Number(p.elo || 0);
  return map;
}

function playerBoosterMap() {
  const map = {};
  for (const p of (state?.players || [])) map[p.name] = Number(p.booster_uses ?? 5);
  for (const p of (state?.season_players || [])) map[p.player] = Number(p.booster_uses ?? 5);
  return map;
}

function activePlayerNames() {
  return (state?.active_players || []).map(p => p.name);
}

function normalizePlayerSearch(value) {
  return String(value || '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .trim();
}

function filterPlayerNames(names, query) {
  const term = normalizePlayerSearch(query);
  if (!term) return names;
  return names.filter(name => normalizePlayerSearch(name).includes(term));
}

function stateRuleValue(key, fallback) {
  const row = (state?.rules || []).find(rule => rule.key === key);
  const value = Number(row?.value);
  return Number.isFinite(value) ? value : fallback;
}

function rankThresholds() {
  const amateur = Math.max(0.1, stateRuleValue('rank_amateur_min', 25.0));
  return {
    amateur,
    pro: Math.max(amateur + 0.1, stateRuleValue('rank_pro_min', 50.0)),
  };
}

function rankForElo(value, thresholds = rankThresholds()) {
  const elo = Number(value) || 0;
  if (elo >= thresholds.pro) return { key: 'pro', label: 'Pro' };
  if (elo >= thresholds.amateur) return { key: 'amateur', label: 'Amateur' };
  return { key: 'novice', label: 'Novice' };
}

function rankRangeLabels(thresholds = rankThresholds()) {
  return {
    novice: `0.0 – ${Math.max(0, thresholds.amateur - 0.1).toFixed(1)}`,
    amateur: `${thresholds.amateur.toFixed(1)} – ${(thresholds.pro - 0.1).toFixed(1)}`,
    pro: `${thresholds.pro.toFixed(1)} o más`,
  };
}

function seasonPlayerNames(atDate = null) {
  const target = atDate && String(atDate).length === 10
    ? `${atDate} 23:59:59.999999`
    : String(atDate || '');
  return (state?.season_players || [])
    .filter(p => !atDate || !p.joined_at || String(p.joined_at) <= target)
    .map(p => p.player);
}

function activeMaps() {
  return (state?.active_maps || []).slice().sort((a,b) => String(a.name).localeCompare(String(b.name)));
}

function allSeasonMaps() {
  return (state?.maps || []).slice().sort((a,b) => String(a.name).localeCompare(String(b.name)));
}

function selectedMapFromSelect(selectId = 'match-map-select') {
  const select = $(selectId);
  if (!select) return null;
  const id = String(select.value || '');
  return allSeasonMaps().find(m => String(m.map_id) === id) || null;
}

function renderMapSelect() {
  const select = $('match-map-select');
  if (!select || !state) return;
  const maps = activeMaps();
  const previous = select.value;
  if (!maps.length) {
    select.innerHTML = `<option value="">No hay mapas activos en esta temporada</option>`;
    select.disabled = true;
    $('match-chapters').value = '';
    if ($('match-map-info')) $('match-map-info').textContent = 'Un Admin debe agregar y activar mapas para esta temporada.';
    if ($('save-match-btn')) $('save-match-btn').disabled = true;
    return;
  }
  select.disabled = false;
  select.innerHTML = `<option value="">Selecciona un mapa</option>` + maps.map(m => `<option value="${escapeHtml(m.map_id)}" data-chapters="${escapeHtml(m.chapters)}">${escapeHtml(m.name)} • ${escapeHtml(m.chapters)} caps</option>`).join('');
  if (previous && maps.some(m => String(m.map_id) === String(previous))) select.value = previous;
  else if (!select.value && maps.length === 1) select.value = maps[0].map_id;
  updateSelectedMapInfo(false);
}

function updateSelectedMapInfo(rebuild = true) {
  const selected = selectedMapFromSelect('match-map-select');
  if (selected) {
    $('match-chapters').value = selected.chapters;
    if ($('match-map-info')) $('match-map-info').textContent = `${selected.name} tiene ${selected.chapters} capítulos.`;
    if (rebuild) buildScoreTable(Number(selected.chapters));
  } else {
    $('match-chapters').value = '';
    if ($('match-map-info')) $('match-map-info').textContent = 'Selecciona un mapa registrado para esta temporada.';
  }
  renderSeasonControls();
}

function makePlayerOptionHtml(selectedName, includeBlank = true, allowedNames = null) {
  const names = allowedNames || activePlayerNames();
  let html = includeBlank ? `<option value=""></option>` : '';
  for (const name of names) {
    html += `<option value="${escapeHtml(name)}" ${name === selectedName ? 'selected' : ''}>${escapeHtml(name)}</option>`;
  }
  if (selectedName && !names.includes(selectedName)) {
    html += `<option value="${escapeHtml(selectedName)}" selected>${escapeHtml(selectedName)} (inactivo)</option>`;
  }
  return html;
}

function getTeam(side) {
  const arr = [];
  const prefix = side === 'a' ? 'team-a-slot-' : 'team-b-slot-';
  for (let i = 0; i < 4; i++) {
    const el = $(prefix + i);
    if (el && el.value) arr.push(el.value);
  }
  return arr;
}

function renderTeamSlots(side, values = null) {
  const container = side === 'a' ? $('team-a-selects') : $('team-b-selects');
  if (!container) return;
  const old = values || [...container.querySelectorAll('select')].map(select => select.value);
  const search = $(side === 'a' ? 'team-a-player-search' : 'team-b-player-search')?.value || '';
  const filteredNames = filterPlayerNames(activePlayerNames(), search);
  container.innerHTML = '';
  for (let i = 0; i < 4; i++) {
    const select = document.createElement('select');
    select.id = `${side === 'a' ? 'team-a' : 'team-b'}-slot-${i}`;
    const selectedName = old[i] || '';
    const visibleNames = selectedName && !filteredNames.includes(selectedName)
      ? [selectedName, ...filteredNames]
      : filteredNames;
    select.innerHTML = makePlayerOptionHtml(selectedName, true, visibleNames);
    select.addEventListener('change', () => { updateTeamSummary(); updateRolesAndManual(); });
    container.appendChild(select);
  }
}

function setTeams(teamA, teamB) {
  renderTeamSlots('a', teamA);
  renderTeamSlots('b', teamB);
  updateTeamSummary();
  updateRolesAndManual();
}

function uniqueParticipants() {
  return [...new Set([...getTeam('a'), ...getTeam('b')].filter(Boolean))];
}

function makeTeamName(names) {
  if (!names.length) return '';
  const elo = playerEloMap();
  const top = [...names].sort((a,b) => (elo[b] || 0) - (elo[a] || 0))[0];
  return `EQUIPO ${top}`;
}

function teamElo(names) {
  const elo = playerEloMap();
  return names.reduce((sum, n) => sum + (elo[n] || 0), 0);
}

function updateTeamSummary() {
  const a = getTeam('a');
  const b = getTeam('b');
  const aElo = teamElo(a);
  const bElo = teamElo(b);
  $('team-a-title').textContent = makeTeamName(a) || 'Equipo A';
  $('team-b-title').textContent = makeTeamName(b) || 'Equipo B';
  $('team-summary').textContent = a.length || b.length
    ? `${makeTeamName(a) || 'Equipo A'}: ${aElo.toFixed(1)} | ${makeTeamName(b) || 'Equipo B'}: ${bElo.toFixed(1)} | Diferencia: ${Math.abs(aElo-bElo).toFixed(1)}`
    : 'Sin equipos seleccionados.';
}


function seasonOptionsHtml() {
  return (state?.seasons || []).map(s => {
    const label = `${s.name}${s.current ? ' • actual' : ''}`;
    return `<option value="${escapeHtml(s.season_id)}" ${String(s.season_id) === String(state.selected_season_id) ? 'selected' : ''}>${escapeHtml(label)}</option>`;
  }).join('');
}

function renderSeasonSelectors() {
  for (const id of ['season-select-standings', 'season-select-history', 'season-select-admin']) {
    const el = $(id);
    if (el) {
      el.innerHTML = seasonOptionsHtml();
      el.disabled = !state.permissions?.can_select_season;
      el.title = state.permissions?.can_select_season ? 'Esta selección solo afecta tu sesión.' : '';
    }
  }
}

function renderSeasonControls() {
  const selected = (state?.seasons || []).find(s => String(s.season_id) === String(state.selected_season_id));
  const current = (state?.seasons || []).find(s => String(s.season_id) === String(state.current_season_id));
  if ($('season-name-input')) $('season-name-input').value = selected?.name || '';
  if ($('season-admin-summary')) {
    $('season-admin-summary').textContent = selected
      ? `Dataset seleccionado: ${selected.name}. Temporada actual activa: ${current?.name || '-'}.`
      : 'Sin temporada seleccionada.';
  }
  const canEditCurrent = state?.is_current_season_selected;
  if ($('match-season-warning')) {
    $('match-season-warning').textContent = !canEditCurrent
      ? `Estás viendo ${state.selected_season_name}. Para registrar partidas, selecciona la temporada actual desde Administración.`
      : !activeMaps().length
        ? `Registrando en: ${state.selected_season_name}. Un Admin debe agregar mapas activos antes de registrar partidas.`
        : `Registrando en: ${state.selected_season_name}`;
  }
  if ($('save-match-btn')) $('save-match-btn').disabled = !canEditCurrent || !activeMaps().length;
  if ($('preview-reset-btn')) $('preview-reset-btn').disabled = !canEditCurrent;
  if ($('apply-reset-btn')) $('apply-reset-btn').disabled = !canEditCurrent;
  if ($('dashboard-season-label')) $('dashboard-season-label').textContent = `Dataset: ${state.selected_season_name}`;
}

async function selectSeason(seasonId) {
  if (!state?.permissions?.can_select_season) {
    toast('No tienes permiso para seleccionar una temporada.', true);
    renderSeasonSelectors();
    return;
  }
  try {
    const json = await api('/api/seasons/select', {
      method: 'PUT',
      body: JSON.stringify({ season_id: seasonId })
    });
    selectedHistoryId = null;
    setStateFromResponse(json);
    if (selectedProfileName) await loadPlayerProfile(selectedProfileName, false);
    if (state.is_current_season_selected) await previewReset();
    else $('soft-preview-body').innerHTML = `<tr><td colspan="4" class="neutral">Selecciona la temporada actual para usar soft reset.</td></tr>`;
  } catch (err) { toast(err.message, true); }
}

async function saveSeasonName() {
  try {
    const id = $('season-select-admin').value;
    const name = $('season-name-input').value;
    const json = await api(`/api/seasons/${encodeURIComponent(id)}`, {
      method: 'PUT',
      body: JSON.stringify({ name })
    });
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

async function createSeason() {
  const name = prompt('Nombre de la nueva temporada:', `Temporada ${(state?.seasons || []).length + 1}`);
  if (name === null) return;
  if (!confirm('¿Crear una nueva temporada? La temporada actual quedará archivada y el historial visible empezará vacío.')) return;
  try {
    const json = await api('/api/seasons', {
      method: 'POST',
      body: JSON.stringify({ name })
    });
    selectedHistoryId = null;
    setStateFromResponse(json);
    $('soft-preview-body').innerHTML = '';
    await previewReset();
  } catch (err) { toast(err.message, true); }
}

function renderDashboard() {
  $('stat-players').textContent = state.stats.active_players;
  $('stat-matches').textContent = state.stats.total_matches;
  $('stat-leader').textContent = state.stats.leader;
  $('stat-average').textContent = state.stats.average_elo;
  if ($('dashboard-season-label')) $('dashboard-season-label').textContent = `Dataset: ${state.selected_season_name}`;
  $('dashboard-top').innerHTML = (state.standings || []).slice(0,10).map(p => `
    <tr><td>${p.rank}</td><td>${escapeHtml(p.name)}</td><td class="right">${p.elo_text}</td></tr>
  `).join('') || `<tr><td colspan="3" class="neutral">Sin jugadores.</td></tr>`;
  $('dashboard-recent').innerHTML = (state.matches || []).slice(0,10).map(m => `
    <tr><td>${m.match_id}</td><td>${escapeHtml(m.map_name)}</td><td>${escapeHtml(m.winner)}</td><td>${m.total_score_a}-${m.total_score_b}</td></tr>
  `).join('') || `<tr><td colspan="4" class="neutral">Sin partidas.</td></tr>`;
  if ($('dashboard-maps')) {
    const maps = activeMaps();
    $('dashboard-maps').innerHTML = maps.map(m => `
      <tr><td>${escapeHtml(m.name)}</td><td>${escapeHtml(m.chapters)}</td><td><span class="status-badge green-badge">Activo</span></td></tr>
    `).join('') || `<tr><td colspan="3" class="neutral">No hay mapas activos registrados para esta temporada.</td></tr>`;
  }
  if ($('dashboard-sanctions')) {
    $('dashboard-sanctions').innerHTML = (state.recent_sanctions || []).slice(0, 8).map(r => `
      <tr><td>${escapeHtml(r.player)}</td><td>${escapeHtml(r.type_label || r.type)}</td><td><span class="reason-preview" title="${escapeHtml(r.reason)}">${escapeHtml(truncateText(r.reason))}</span></td><td>${escapeHtml(r.date)}</td></tr>
    `).join('') || `<tr><td colspan="4" class="neutral">Sin sanciones registradas en esta temporada.</td></tr>`;
  }
}

function renderStandings() {
  const query = $('standings-player-search')?.value || '';
  const normalizedQuery = normalizePlayerSearch(query);
  const allStandings = state.standings || [];
  const standings = allStandings.filter(p => !normalizedQuery || normalizePlayerSearch(p.name).includes(normalizedQuery));
  const emptyMessage = normalizedQuery ? 'No se encontraron jugadores con ese filtro.' : 'Sin jugadores.';
  const thresholds = rankThresholds();
  const ranges = rankRangeLabels(thresholds);
  const counts = { novice: 0, amateur: 0, pro: 0 };
  allStandings.forEach(player => { counts[rankForElo(player.elo, thresholds).key] += 1; });
  $('standings-rank-summary').innerHTML = [
    { key: 'novice', label: 'Novice' },
    { key: 'amateur', label: 'Amateur' },
    { key: 'pro', label: 'Pro' },
  ].map(rank => `
    <div class="rank-summary-card rank-summary-${rank.key}">
      <span class="rank-badge rank-${rank.key}">${rank.label}</span>
      <strong>${counts[rank.key]} ${counts[rank.key] === 1 ? 'jugador' : 'jugadores'}</strong>
      <small>${ranges[rank.key]} Elo</small>
    </div>
  `).join('');
  $('standings-body').innerHTML = standings.map(p => {
    const rank = rankForElo(p.elo, thresholds);
    return `
      <tr class="clickable-player" data-player="${escapeHtml(p.name)}">
        <td class="standing-position"><span>${p.rank}</span></td>
        <td class="standing-player"><button class="player-link" data-player="${escapeHtml(p.name)}">${escapeHtml(p.name)}</button></td>
        <td><span class="rank-badge rank-${rank.key}">${rank.label}</span></td>
        <td class="right standing-elo"><strong>${p.elo_text}</strong></td>
      </tr>`;
  }).join('') || `<tr><td colspan="4" class="neutral">${emptyMessage}</td></tr>`;
  document.querySelectorAll('.player-link').forEach(btn => btn.addEventListener('click', (e) => {
    e.stopPropagation();
    loadPlayerProfile(btn.dataset.player);
  }));
  document.querySelectorAll('.clickable-player').forEach(row => row.addEventListener('dblclick', () => loadPlayerProfile(row.dataset.player)));
}


async function loadPlayerProfile(name, navigate = true) {
  try {
    const seasonId = state?.selected_season_id || '';
    const json = await api(`/api/players/${encodeURIComponent(name)}/profile?season_id=${encodeURIComponent(seasonId)}`);
    selectedProfileName = name;
    currentProfile = json.data;
    if (navigate) showPage('player-profile');
    renderPlayerProfile(currentProfile);
  } catch (err) { toast(err.message, true); }
}

function renderPlayerProfile(profile) {
  if (!profile) return;
  $('profile-empty').classList.add('hidden');
  $('profile-content').classList.remove('hidden');
  $('profile-title').textContent = `Perfil de ${profile.name}`;
  $('profile-subtitle').textContent = `Estadísticas del jugador en ${profile.season_name}.`;
  $('profile-season-label').textContent = `Dataset: ${profile.season_name}`;

  const s = profile.summary || {};
  $('profile-played').textContent = s.played ?? 0;
  $('profile-record').textContent = `${s.wins ?? 0} / ${s.losses ?? 0}`;
  $('profile-current-elo').textContent = s.current_elo ?? '0.0';
  $('profile-total-change').textContent = s.total_change ?? '0.00';
  $('profile-total-change').className = deltaClass(s.total_change);
  $('profile-mvp').textContent = s.mvp ?? 0;
  $('profile-feder').textContent = s.feder ?? 0;
  $('profile-ag').textContent = s.ag ?? 0;
  if ($('profile-boosters')) $('profile-boosters').textContent = `${s.boosters_used ?? 0} usados / ${s.boosters_remaining ?? 5} restantes`;
  $('profile-winrate').textContent = s.winrate ?? '0.0%';
  $('profile-start-elo').textContent = s.start_elo ?? '0.0';
  $('profile-highest-elo').textContent = s.highest_elo ?? '0.0';
  $('profile-lowest-elo').textContent = s.lowest_elo ?? '0.0';
  $('profile-ties').textContent = s.ties ?? 0;

  if ($('profile-sanction-status')) {
    const active = profile.sanction_status?.active || [];
    $('profile-sanction-status').className = active.length ? 'sanction-status warning-box' : 'muted-box';
    $('profile-sanction-status').innerHTML = active.length ? active.map(r => `
      <div><strong>${escapeHtml(r.type_label || r.type)}</strong>: ${escapeHtml(r.reason)} ${r.type === 'no_elo_matches' ? `• Restantes: ${escapeHtml(r.matches_remaining)}` : ''}</div>
    `).join('') : 'Sin sanciones activas.';
  }

  $('profile-matches-body').innerHTML = (profile.matches || []).map(m => `
    <tr><td>${m.match_id}</td><td>${escapeHtml(m.date)}</td><td>${escapeHtml(m.map_name)}</td><td>${escapeHtml(m.team)}</td><td>${escapeHtml(m.result)}</td><td>${escapeHtml(m.score)}</td><td>${escapeHtml(m.roles)}</td><td>${m.booster_used ? 'Sí' : 'No'}</td><td class="${deltaClass(m.delta)}">${m.delta}</td><td>${m.elo_after}</td></tr>
  `).join('') || `<tr><td colspan="10" class="neutral">Este jugador no tiene partidas en esta temporada.</td></tr>`;

  if ($('profile-sanctions-body')) {
    $('profile-sanctions-body').innerHTML = (profile.sanctions || []).map(r => `
      <tr><td>${escapeHtml(r.date)}</td><td>${escapeHtml(r.type_label || r.type)}</td><td>${escapeHtml(r.reason)}</td><td>${escapeHtml(r.matches_remaining || '0')}</td><td class="${deltaClass(r.elo_penalty)}">${escapeHtml(r.elo_penalty || '0.00')}</td><td>${escapeHtml(r.created_by || '')}</td></tr>
    `).join('') || `<tr><td colspan="6" class="neutral">Sin sanciones registradas.</td></tr>`;
  }

  drawEloChart(profile.timeline || []);
}

function drawEloChart(points) {
  const canvas = $('elo-chart');
  if (!canvas) return;
  const ctx = canvas.getContext('2d');
  const dpr = window.devicePixelRatio || 1;
  const rect = canvas.getBoundingClientRect();
  const width = rect.width || canvas.width;
  const height = 360;
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);

  const pad = { left: 58, right: 22, top: 24, bottom: 48 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const values = points.map(p => Number(p.elo)).filter(n => Number.isFinite(n));
  if (points.length < 2 || !values.length) {
    ctx.fillStyle = '#9aa5a1';
    ctx.font = '15px Segoe UI';
    ctx.fillText('Sin datos suficientes para graficar la evolución.', pad.left, 80);
    $('profile-chart-legend').textContent = 'Sin datos suficientes para graficar.';
    return;
  }

  let min = Math.min(...values);
  let max = Math.max(...values);
  if (min === max) { min -= 1; max += 1; }
  const paddingY = Math.max(0.5, (max - min) * 0.18);
  min -= paddingY;
  max += paddingY;
  const yFor = v => pad.top + (max - v) / (max - min) * plotH;
  const xFor = i => pad.left + (points.length === 1 ? 0 : i / (points.length - 1) * plotW);

  ctx.strokeStyle = '#283438';
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let i = 0; i <= 4; i++) {
    const y = pad.top + i / 4 * plotH;
    ctx.moveTo(pad.left, y);
    ctx.lineTo(width - pad.right, y);
  }
  ctx.stroke();

  ctx.fillStyle = '#9aa5a1';
  ctx.font = '12px Segoe UI';
  ctx.textAlign = 'right';
  for (let i = 0; i <= 4; i++) {
    const v = max - i / 4 * (max - min);
    ctx.fillText(v.toFixed(1), pad.left - 10, pad.top + i / 4 * plotH + 4);
  }

  const gradient = ctx.createLinearGradient(0, pad.top, 0, pad.top + plotH);
  gradient.addColorStop(0, 'rgba(67, 160, 71, 0.26)');
  gradient.addColorStop(1, 'rgba(67, 160, 71, 0.02)');
  ctx.beginPath();
  points.forEach((p, i) => {
    const x = xFor(i), y = yFor(Number(p.elo));
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.lineTo(xFor(points.length - 1), pad.top + plotH);
  ctx.lineTo(xFor(0), pad.top + plotH);
  ctx.closePath();
  ctx.fillStyle = gradient;
  ctx.fill();

  ctx.beginPath();
  points.forEach((p, i) => {
    const x = xFor(i), y = yFor(Number(p.elo));
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  });
  ctx.strokeStyle = '#43a047';
  ctx.lineWidth = 3;
  ctx.stroke();

  points.forEach((p, i) => {
    const x = xFor(i), y = yFor(Number(p.elo));
    ctx.beginPath();
    ctx.arc(x, y, (p.type === 'Soft reset' || p.type === 'Sanción') ? 5 : 4, 0, Math.PI * 2);
    ctx.fillStyle = p.type === 'Soft reset' ? '#d3a332' : p.type === 'Sanción' ? '#d32f2f' : '#f2f5f2';
    ctx.fill();
    ctx.strokeStyle = '#0b0f10';
    ctx.lineWidth = 2;
    ctx.stroke();
  });

  ctx.fillStyle = '#9aa5a1';
  ctx.textAlign = 'center';
  ctx.font = '12px Segoe UI';
  const step = Math.max(1, Math.ceil(points.length / 7));
  points.forEach((p, i) => {
    if (i % step !== 0 && i !== points.length - 1) return;
    const label = p.match_id ? `#${p.match_id}` : p.type;
    ctx.fillText(label, xFor(i), height - 20);
  });

  const first = points[0];
  const last = points[points.length - 1];
  $('profile-chart-legend').textContent = `Inicio: ${first.elo_text} | Final: ${last.elo_text} | Puntos graficados: ${points.length}. Amarillo = soft reset, rojo = sanción de Elo.`;
}

function syncAutoSelectedFromVisible() {
  const grid = $('auto-player-grid');
  if (!grid) return;
  grid.querySelectorAll('input[type="checkbox"]').forEach(input => {
    if (input.checked) autoSelectedPlayers.add(input.value);
    else autoSelectedPlayers.delete(input.value);
  });
}

function renderAutoPlayers() {
  const grid = $('auto-player-grid');
  if (!grid) return;
  const filter = normalizePlayerSearch($('auto-player-search')?.value || '');
  const players = [...(state.active_players || [])]
    .sort((a,b) => b.elo - a.elo)
    .filter(p => !filter || normalizePlayerSearch(p.name).includes(filter));
  grid.innerHTML = players.map(p => `
    <label class="check-card">
      <input type="checkbox" value="${escapeHtml(p.name)}" ${autoSelectedPlayers.has(p.name) ? 'checked' : ''}>
      <span>${escapeHtml(p.name)} <strong>${p.elo_text}</strong> <em class="booster-mini">x2: ${p.booster_uses ?? 5}</em></span>
    </label>
  `).join('') || `<div class="muted-box">No se encontraron jugadores con ese filtro.</div>`;
  grid.querySelectorAll('input[type="checkbox"]').forEach(input => input.addEventListener('change', () => {
    if (input.checked) autoSelectedPlayers.add(input.value);
    else autoSelectedPlayers.delete(input.value);
  }));
}

function selectedAutoPlayers() {
  syncAutoSelectedFromVisible();
  return [...autoSelectedPlayers];
}

async function generateTeams() {
  try {
    rerollSeed = Date.now() + Math.random();
    const json = await api('/api/auto-teams', {
      method: 'POST',
      body: JSON.stringify({ players: selectedAutoPlayers(), seed: rerollSeed })
    });
    const d = json.data;
    setTeams(d.team_a, d.team_b);
    $('auto-summary').textContent = `${d.team_a_name} (${d.team_a_elo}) vs ${d.team_b_name} (${d.team_b_elo}) | Diferencia ${d.diff}. Puedes rerollear o editar manualmente.`;
  } catch (err) {
    toast(err.message, true);
  }
}

function clearMatchForm() {
  if ($('match-map-select')) $('match-map-select').value = '';
  $('match-chapters').value = activeMaps()[0]?.chapters || '';
  $('campaign-winner').value = 'Equipo A';
  if ($('team-a-player-search')) $('team-a-player-search').value = '';
  if ($('team-b-player-search')) $('team-b-player-search').value = '';
  setTeams([], []);
  $('score-table-area').className = 'score-area muted-box';
  $('score-table-area').innerHTML = 'Crea la tabla para llenar los puntajes.';
  $('auto-summary').textContent = 'Selecciona jugadores y genera equipos balanceados.';
  if ($('auto-player-search')) $('auto-player-search').value = '';
  autoSelectedPlayers.clear();
  renderAutoPlayers();
  updateSelectedMapInfo(false);
}


function updateRolesAndManual(prefix = '') {
  if (prefix === 'edit') return updateEditRolesAndManual();
  const participants = uniqueParticipants();
  const teamA = getTeam('a');
  const teamB = getTeam('b');
  const currentManual = {};
  const currentBoosters = {};
  document.querySelectorAll('#manual-adjustments .manual-input').forEach(input => {
    currentManual[input.dataset.player] = input.value;
  });
  document.querySelectorAll('#manual-adjustments .booster-input').forEach(input => {
    currentBoosters[input.dataset.player] = input.checked;
  });
  const values = `<option value=""></option>` + participants.map(n => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join('');
  for (const id of ['role-feder1', 'role-feder2']) {
    const current = $(id).value;
    $(id).innerHTML = values;
    if (participants.includes(current)) $(id).value = current;
  }
  const winnerValue = $('campaign-winner').value;
  const mvpList = winnerValue === 'Equipo A' ? teamA : winnerValue === 'Equipo B' ? teamB : [];
  const mvpCurrent = $('role-mvp').value;
  $('role-mvp').innerHTML = `<option value=""></option>` + mvpList.map(n => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join('');
  if (mvpList.includes(mvpCurrent)) $('role-mvp').value = mvpCurrent;
  $('role-mvp').disabled = !mvpList.length;
  $('role-mvp').title = mvpList.length ? 'Solo jugadores del equipo ganador.' : 'No se puede asignar MVP en un empate.';
  const agList = winnerValue === 'Equipo A' ? teamB : winnerValue === 'Equipo B' ? teamA : participants;
  const agCurrent = $('role-ag').value;
  $('role-ag').innerHTML = `<option value=""></option>` + agList.map(n => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join('');
  if (agList.includes(agCurrent)) $('role-ag').value = agCurrent;

  const manual = $('manual-adjustments');
  if (!participants.length) {
    manual.className = 'manual-grid muted-box';
    manual.innerHTML = 'Selecciona equipos para habilitar ajustes.';
    return;
  }
  const boosters = playerBoosterMap();
  manual.className = 'manual-grid';
  manual.innerHTML = participants.map(name => {
    const remaining = Number(boosters[name] ?? 5);
    const disabled = remaining <= 0 ? 'disabled' : '';
    const title = remaining <= 0 ? 'Sin usos disponibles esta temporada' : 'Activar Elo x2 para esta partida';
    const checked = currentBoosters[name] ? 'checked' : '';
    const manualValue = Object.prototype.hasOwnProperty.call(currentManual, name) ? currentManual[name] : '0';
    return `
      <div class="manual-row booster-row">
        <span>${escapeHtml(name)}</span>
        <label class="booster-toggle" title="${title}"><input class="booster-input" data-player="${escapeHtml(name)}" type="checkbox" ${checked} ${disabled}> Elo x2 <small>${remaining}/5</small></label>
        <input class="manual-input" data-player="${escapeHtml(name)}" type="number" step="0.1" value="${escapeHtml(manualValue)}">
      </div>`;
  }).join('');
}

function buildScoreTable(chapters = null) {
  const count = Number(chapters || $('match-chapters').value || 0);
  if (count < 1 || count > 20) {
    toast('La cantidad de capítulos debe estar entre 1 y 20.', true);
    return;
  }
  $('score-table-area').className = 'score-area';
  let rows = '';
  for (let i = 1; i <= count; i++) {
    rows += `<tr><td>${i}</td><td><input class="score-a" data-chapter="${i}" type="number" min="0" value="0"></td><td><input class="score-b" data-chapter="${i}" type="number" min="0" value="0"></td></tr>`;
  }
  $('score-table-area').innerHTML = `<div class="table-wrap"><table><thead><tr><th>Capítulo</th><th>Puntaje Equipo A</th><th>Puntaje Equipo B</th></tr></thead><tbody>${rows}</tbody></table></div>`;
  document.querySelectorAll('#score-table-area .score-a, #score-table-area .score-b').forEach(input => {
    input.addEventListener('input', () => syncWinnerFromScores(false));
  });
  syncWinnerFromScores(false);
}

function syncWinnerFromScores(editing) {
  const prefix = editing ? '#edit-scores .edit-score-' : '#score-table-area .score-';
  const totalA = [...document.querySelectorAll(`${prefix}a`)].reduce((sum, input) => sum + Number(input.value || 0), 0);
  const totalB = [...document.querySelectorAll(`${prefix}b`)].reduce((sum, input) => sum + Number(input.value || 0), 0);
  const winner = totalA > totalB ? 'Equipo A' : totalB > totalA ? 'Equipo B' : 'Empate';
  const select = $(editing ? 'edit-winner' : 'campaign-winner');
  if (select) select.value = winner;
  if (editing) updateEditRolesAndManual();
  else updateRolesAndManual();
}

function collectMatchPayload() {
  const teamA = getTeam('a');
  const teamB = getTeam('b');
  const scores = [...document.querySelectorAll('#score-table-area .score-a')].map(aInput => {
    const cap = Number(aInput.dataset.chapter);
    const bInput = document.querySelector(`#score-table-area .score-b[data-chapter="${cap}"]`);
    return { chapter: cap, score_a: Number(aInput.value || 0), score_b: Number(bInput.value || 0) };
  });
  const manual = {};
  document.querySelectorAll('#manual-adjustments .manual-input').forEach(input => manual[input.dataset.player] = Number(input.value || 0));
  const boosters = {};
  document.querySelectorAll('#manual-adjustments .booster-input').forEach(input => boosters[input.dataset.player] = Boolean(input.checked));
  return {
    team_a: teamA,
    team_b: teamB,
    map_id: $('match-map-select').value,
    map_name: selectedMapFromSelect('match-map-select')?.name || '',
    chapters: Number($('match-chapters').value || 0),
    winner: $('campaign-winner').value,
    scores,
    roles: {
      'MVP': $('role-mvp').value,
      'FEDER 1': $('role-feder1').value,
      'FEDER 2': $('role-feder2').value,
      'AG': $('role-ag').value,
    },
    manual_deltas: manual,
    boosters,
  };
}

async function saveMatch() {
  try {
    if (!document.querySelector('#score-table-area .score-a')) buildScoreTable();
    const json = await api('/api/matches', {
      method: 'POST',
      body: JSON.stringify(collectMatchPayload())
    });
    setStateFromResponse(json);
    clearMatchForm();
    showPage('history');
  } catch (err) {
    toast(err.message, true);
  }
}

function renderHistory() {
  const body = $('history-body');
  const canEdit = hasRole('moderator');
  body.innerHTML = (state.matches || []).map(m => {
    const editable = canEdit && String(m.calculation_version || 'legacy') !== 'legacy';
    return `
    <tr data-match-id="${m.match_id}" class="history-row">
      <td>${m.match_id}</td><td>${escapeHtml(m.date)}</td><td>${escapeHtml(m.map_name)}</td><td>${escapeHtml(m.winner)}</td>
      <td>${escapeHtml(m.team_a_name)}</td><td>${m.total_score_a}</td><td>${m.total_score_b}</td><td>${escapeHtml(m.team_b_name)}</td>
      <td>${editable ? `<button class="mini-btn green edit-match" data-id="${m.match_id}">Editar</button> <button class="mini-btn red delete-match" data-id="${m.match_id}">Borrar</button>` : `<span class="readonly-badge">${canEdit ? 'Fórmula histórica' : 'Solo lectura'}</span>`}</td>
    </tr>
  `;
  }).join('') || `<tr><td colspan="9" class="neutral">Sin partidas registradas.</td></tr>`;

  document.querySelectorAll('.history-row').forEach(row => row.addEventListener('click', (e) => {
    if (e.target.tagName === 'BUTTON') return;
    selectedHistoryId = row.dataset.matchId;
    renderHistoryDetails();
  }));
  document.querySelectorAll('.edit-match').forEach(btn => btn.addEventListener('click', () => openEditModal(btn.dataset.id)));
  document.querySelectorAll('.delete-match').forEach(btn => btn.addEventListener('click', () => deleteMatch(btn.dataset.id)));

  if (!selectedHistoryId && state.matches.length) selectedHistoryId = String(state.matches[0].match_id);
  renderHistoryDetails();
}

function renderHistoryDetails() {
  const m = (state.matches || []).find(x => String(x.match_id) === String(selectedHistoryId));
  $('history-chapters').innerHTML = m ? (m.chapters_rows || []).map(r => `
    <tr><td>${r.chapter}</td><td>${r.score_a}</td><td>${r.score_b}</td><td>${r.winner}</td><td>${r.diff}</td><td>${r.bonus150}</td><td class="${deltaClass(r.delta_a)}">${r.delta_a}</td><td class="${deltaClass(r.delta_b)}">${r.delta_b}</td></tr>
  `).join('') : `<tr><td colspan="8" class="neutral">Selecciona una partida.</td></tr>`;
  $('history-players').innerHTML = m ? (m.player_rows || []).map(r => `
    <tr><td>${escapeHtml(r.player)}</td><td>${r.team}</td><td class="${deltaClass(r.chapters_delta)}">${r.chapters_delta}</td><td class="${deltaClass(r.special_role_delta)}">${r.special_role_delta}</td><td class="${deltaClass(r.manual_delta)}">${r.manual_delta}</td><td>${String(r.sanction_no_elo_applied || '0') === '1' ? 'Sin elo' : 'No'}</td><td class="${deltaClass(r.sanction_removed_delta)}">${r.sanction_removed_delta || '0.00'}</td><td>${String(r.booster_used || '0') === '1' ? 'Sí' : 'No'}</td><td class="${deltaClass(r.booster_delta)}">${r.booster_delta || '0.00'}</td><td class="${deltaClass(r.total_delta)}">${r.total_delta}</td><td>${escapeHtml(r.roles)}</td></tr>
  `).join('') : `<tr><td colspan="11" class="neutral">Selecciona una partida.</td></tr>`;
}

async function deleteMatch(id) {
  if (!confirm(`¿Seguro que deseas borrar la partida #${id}? Se recalculará la tabla de posiciones.`)) return;
  try {
    const json = await api(`/api/matches/${id}`, { method: 'DELETE' });
    selectedHistoryId = null;
    setStateFromResponse(json);
  } catch (err) {
    toast(err.message, true);
  }
}


function renderSanctionPlayerOptions(preferredValue = null) {
  const select = $('sanction-player');
  if (!select) return;
  const current = preferredValue ?? select.value;
  const query = $('sanction-player-search')?.value || '';
  const names = filterPlayerNames((state.active_players || []).map(p => p.name), query);
  const visibleNames = current && !names.includes(current) ? [current, ...names] : names;
  select.innerHTML = `<option value="">Selecciona jugador</option>` + visibleNames.map(name => `<option value="${escapeHtml(name)}">${escapeHtml(name)}</option>`).join('');
  if (current && visibleNames.includes(current)) select.value = current;
}

function renderSanctions() {
  if (!$('sanctions-players-body')) return;
  const activeNoElo = state.active_no_elo_sanctions || {};
  $('sanctions-players-body').innerHTML = (state.active_players || []).map(p => `
    <tr><td>${escapeHtml(p.name)}</td><td>${escapeHtml(p.elo_text)}</td><td>${Number(activeNoElo[p.name] || 0)}</td><td>${p.booster_uses ?? 5}/5</td></tr>
  `).join('') || `<tr><td colspan="4" class="neutral">Sin jugadores activos.</td></tr>`;
  if ($('sanctions-history-body')) {
    $('sanctions-history-body').innerHTML = (state.sanctions || []).map(r => `
      <tr data-sanction-id="${escapeHtml(r.sanction_id)}">
        <td>${escapeHtml(r.sanction_id)}</td>
        <td>${escapeHtml(r.date)}</td>
        <td>${escapeHtml(r.player)}</td>
        <td>${escapeHtml(r.type_label || r.type)}</td>
        <td>${escapeHtml(r.reason)}</td>
        <td>${escapeHtml(r.matches_remaining || '0')}</td>
        <td class="${deltaClass(r.elo_penalty)}">${escapeHtml(r.elo_penalty || '0.00')}</td>
        <td>${escapeHtml(r.created_by || '')}</td>
        <td class="actions-cell">
          <button class="mini-btn green edit-sanction" data-sanction-id="${escapeHtml(r.sanction_id)}">Editar</button>
          <button class="mini-btn danger-outline delete-sanction" data-sanction-id="${escapeHtml(r.sanction_id)}">Eliminar</button>
        </td>
      </tr>
    `).join('') || `<tr><td colspan="9" class="neutral">Sin sanciones registradas en esta temporada.</td></tr>`;
  }
  if ($('sanction-player')) {
    renderSanctionPlayerOptions();
  }
  if ($('sanction-season-warning')) {
    $('sanction-season-warning').textContent = state.is_current_season_selected
      ? `Asignando sanciones en: ${state.selected_season_name}`
      : `Estás viendo ${state.selected_season_name}. Para asignar sanciones, selecciona la temporada actual.`;
  }
  if ($('assign-sanction-btn')) $('assign-sanction-btn').disabled = !state.is_current_season_selected && !editingSanctionId;
}

function cancelSanctionEdit() {
  editingSanctionId = null;
  if ($('sanction-form-title')) $('sanction-form-title').textContent = 'Registrar sanción o ajuste';
  if ($('assign-sanction-btn')) $('assign-sanction-btn').textContent = 'Guardar registro';
  if ($('cancel-sanction-edit-btn')) $('cancel-sanction-edit-btn').classList.add('hidden');
  if ($('sanction-reason')) $('sanction-reason').value = '';
  if ($('sanction-matches')) $('sanction-matches').value = '1';
  if ($('sanction-elo')) $('sanction-elo').value = '0.3';
  updateSanctionTypeFields();
}

function startEditSanction(sanctionId) {
  if (!hasRole('moderator')) { toast('Solo Moderadores/Admins pueden editar sanciones.', true); return; }
  const row = (state.sanctions || []).find(r => String(r.sanction_id) === String(sanctionId));
  if (!row) { toast('No se encontró la sanción.', true); return; }
  editingSanctionId = String(row.sanction_id);
  if ($('sanction-form-title')) $('sanction-form-title').textContent = `Editar sanción #${row.sanction_id}`;
  if ($('sanction-player-search')) $('sanction-player-search').value = '';
  renderSanctionPlayerOptions(row.player || '');
  if ($('sanction-type')) $('sanction-type').value = row.type || 'no_elo_matches';
  if ($('sanction-matches')) $('sanction-matches').value = row.matches_assigned || row.matches_remaining || '1';
  if ($('sanction-elo')) $('sanction-elo').value = Math.abs(Number(row.elo_penalty || 0)).toFixed(1);
  if ($('sanction-reason')) $('sanction-reason').value = row.reason || '';
  if ($('assign-sanction-btn')) $('assign-sanction-btn').textContent = 'Guardar cambios';
  if ($('cancel-sanction-edit-btn')) $('cancel-sanction-edit-btn').classList.remove('hidden');
  updateSanctionTypeFields();
  document.querySelector('#page-sanctions .panel-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

async function deleteSanction(sanctionId) {
  if (!hasRole('moderator')) { toast('Solo Moderadores/Admins pueden eliminar sanciones.', true); return; }
  const row = (state.sanctions || []).find(r => String(r.sanction_id) === String(sanctionId));
  if (!row) { toast('No se encontró la sanción.', true); return; }
  if (!confirm(`¿Eliminar permanentemente la sanción #${row.sanction_id} de ${row.player}?`)) return;
  try {
    const json = await api(`/api/sanctions/${encodeURIComponent(sanctionId)}`, { method: 'DELETE' });
    if (editingSanctionId === String(sanctionId)) cancelSanctionEdit();
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

function updateSanctionTypeFields() {
  const type = $('sanction-type')?.value || 'no_elo_matches';
  if ($('sanction-matches-box')) $('sanction-matches-box').classList.toggle('hidden', type !== 'no_elo_matches');
  const isElo = type === 'elo_penalty' || type === 'elo_bonus';
  if ($('sanction-elo-box')) $('sanction-elo-box').classList.toggle('hidden', !isElo);
  if ($('sanction-elo-label')) $('sanction-elo-label').textContent = type === 'elo_bonus' ? 'Elo a agregar' : 'Elo a restar';
}

async function assignSanction() {
  if (!hasRole('moderator')) { toast('Solo Moderadores/Admins pueden asignar sanciones.', true); return; }
  const type = $('sanction-type').value;
  const label = $('sanction-type').selectedOptions[0]?.textContent || type;
  const player = $('sanction-player').value;
  if (!player) { toast('Selecciona un jugador.', true); return; }
  const actionLabel = editingSanctionId ? 'Guardar cambios del registro' : 'Crear el registro';
  if (!confirm(`¿${actionLabel} "${label}" para ${player}?`)) return;
  try {
    const payload = {
      player,
      type,
      matches: $('sanction-matches').value,
      elo_penalty: $('sanction-elo').value,
      reason: $('sanction-reason').value,
    };
    const json = await api(editingSanctionId ? `/api/sanctions/${encodeURIComponent(editingSanctionId)}` : '/api/sanctions', {
      method: editingSanctionId ? 'PUT' : 'POST',
      body: JSON.stringify(payload)
    });
    cancelSanctionEdit();
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

function renderAdminMaps() {
  if (!hasRole('admin') || !$('admin-maps-body')) return;
  const rows = allSeasonMaps();
  $('admin-maps-body').innerHTML = rows.map(m => `
    <tr data-map-id="${escapeHtml(m.map_id)}" data-active="${String(m.active || '1') !== '0' ? '1' : '0'}">
      <td><input class="admin-map-name" value="${escapeHtml(m.name)}"></td>
      <td><input class="admin-map-chapters" type="number" min="1" max="20" step="1" value="${escapeHtml(m.chapters)}"></td>
      <td class="actions-cell">
        <button class="mini-btn green save-map">Guardar</button>
        <button class="mini-btn danger-outline delete-map-permanent">Eliminar</button>
      </td>
    </tr>
  `).join('') || `<tr><td colspan="3" class="neutral">No hay mapas registrados en esta temporada.</td></tr>`;
  document.querySelectorAll('.save-map').forEach(btn => btn.addEventListener('click', () => saveMapRow(btn.closest('tr'))));
  document.querySelectorAll('.delete-map-permanent').forEach(btn => btn.addEventListener('click', () => deleteMapPermanent(btn.closest('tr').dataset.mapId)));
}

async function addMap() {
  if (!hasRole('admin')) return;
  try {
    const json = await api('/api/maps', {
      method: 'POST',
      body: JSON.stringify({ season_id: state.selected_season_id, name: $('new-map-name').value, chapters: $('new-map-chapters').value, active: true })
    });
    $('new-map-name').value = '';
    $('new-map-chapters').value = '5';
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

async function saveMapRow(row) {
  if (!hasRole('admin')) return;
  try {
    const mapId = row.dataset.mapId;
    const json = await api(`/api/maps/${encodeURIComponent(mapId)}`, {
      method: 'PUT',
      body: JSON.stringify({
        name: row.querySelector('.admin-map-name').value,
        chapters: row.querySelector('.admin-map-chapters').value,
        active: row.dataset.active !== '0',
      })
    });
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

async function deleteMapPermanent(mapId) {
  const row = (state.maps || []).find(m => String(m.map_id) === String(mapId));
  const name = row?.name || `ID ${mapId}`;
  if (!confirm(`¿Eliminar permanentemente el mapa ${name}? Las partidas antiguas conservarán el nombre del mapa registrado.`)) return;
  try {
    const json = await api(`/api/maps/${encodeURIComponent(mapId)}`, { method: 'DELETE' });
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

function renderAdminPlayers() {
  if (!hasRole('admin')) return;
  $('admin-players-body').innerHTML = (state.players || []).map(p => `
    <tr data-player="${escapeHtml(p.name)}">
      <td><input class="admin-name" value="${escapeHtml(p.name)}"></td>
      <td><strong>${escapeHtml(p.elo_text)}</strong></td>
      <td><input class="admin-booster" type="number" min="0" max="5" step="1" value="${p.booster_uses ?? 5}"></td>
      <td class="actions-cell">
        <button class="mini-btn green save-player">Guardar</button>
        <button class="mini-btn danger-outline delete-player-permanent">Eliminar</button>
      </td>
    </tr>
  `).join('');
  document.querySelectorAll('.save-player').forEach(btn => btn.addEventListener('click', () => savePlayerRow(btn.closest('tr'))));
  document.querySelectorAll('.delete-player-permanent').forEach(btn => btn.addEventListener('click', () => deletePlayerPermanent(btn.closest('tr').dataset.player)));
}

async function addPlayer() {
  try {
    const json = await api('/api/players', { method: 'POST', body: JSON.stringify({ name: $('new-player-name').value, elo: $('new-player-elo').value }) });
    $('new-player-name').value = '';
    $('new-player-elo').value = '';
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

async function savePlayerRow(row) {
  try {
    const oldName = row.dataset.player;
    const json = await api(`/api/players/${encodeURIComponent(oldName)}`, {
      method: 'PUT',
      body: JSON.stringify({ name: row.querySelector('.admin-name').value, booster_uses: row.querySelector('.admin-booster').value })
    });
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

async function deletePlayerPermanent(name) {
  if (!confirm(`¿Eliminar a ${name} de la lista de jugadores? El historial antiguo se conservará, pero el jugador ya no aparecerá en administración ni ranking actual.`)) return;
  if (!confirm('Confirmación final: el jugador será retirado de la lista actual. ¿Continuar?')) return;
  try {
    const json = await api(`/api/players/${encodeURIComponent(name)}/permanent`, { method: 'DELETE' });
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

function renderRules() {
  if (!hasRole('admin')) return;
  const rankKeys = new Set(['rank_amateur_min', 'rank_pro_min']);
  $('rules-body').innerHTML = (state.rules || []).filter(r => !rankKeys.has(r.key)).map(r => `
    <tr><td>${escapeHtml(r.key)}</td><td><input class="rule-input" data-key="${escapeHtml(r.key)}" type="number" step="0.01" value="${r.value}"></td><td>${escapeHtml(r.description)}</td></tr>
  `).join('');
  $('rank-amateur-min').value = stateRuleValue('rank_amateur_min', 25.0).toFixed(1);
  $('rank-pro-min').value = stateRuleValue('rank_pro_min', 50.0).toFixed(1);
  updateRankSettingsPreview();
}

function updateRankSettingsPreview() {
  const preview = $('rank-settings-preview');
  if (!preview) return;
  const amateur = Number($('rank-amateur-min').value);
  const pro = Number($('rank-pro-min').value);
  if (!Number.isFinite(amateur) || !Number.isFinite(pro) || amateur < 0.1 || pro - amateur < 0.1) {
    preview.innerHTML = '<span class="rank-settings-error">Revisa los límites: Pro debe comenzar al menos 0.1 de Elo después de Amateur.</span>';
    return;
  }
  const ranges = rankRangeLabels({ amateur, pro });
  preview.innerHTML = [
    { key: 'novice', label: 'Novice' },
    { key: 'amateur', label: 'Amateur' },
    { key: 'pro', label: 'Pro' },
  ].map(rank => `<span><span class="rank-badge rank-${rank.key}">${rank.label}</span><strong>${ranges[rank.key]}</strong></span>`).join('');
}

async function saveRules() {
  try {
    const rules = {};
    document.querySelectorAll('.rule-input').forEach(input => rules[input.dataset.key] = Number(input.value || 0));
    const json = await api('/api/rules', { method: 'PUT', body: JSON.stringify({ rules }) });
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

async function previewReset() {
  if (!hasRole('admin')) {
    if ($('soft-preview-body')) $('soft-preview-body').innerHTML = `<tr><td colspan="4" class="neutral">Solo administradores pueden usar soft reset.</td></tr>`;
    return;
  }
  try {
    const json = await api('/api/soft-reset/preview', { method: 'POST', body: JSON.stringify({ factor: $('soft-factor').value }) });
    $('soft-preview-body').innerHTML = json.data.rows.map(r => `
      <tr><td>${escapeHtml(r.name)}</td><td>${r.before}</td><td>${r.after}</td><td class="${deltaClass(r.delta)}">${r.delta}</td></tr>
    `).join('');
  } catch (err) { toast(err.message, true); }
}

async function applyReset() {
  if (!hasRole('admin')) { toast('Solo administradores pueden aplicar soft reset.', true); return; }
  if (!confirm('¿Confirmas aplicar el soft reset? Esta acción modificará el Elo actual de los jugadores.')) return;
  try {
    const json = await api('/api/soft-reset/apply', { method: 'POST', body: JSON.stringify({ factor: $('soft-factor').value }) });
    setStateFromResponse(json);
    await previewReset();
  } catch (err) { toast(err.message, true); }
}

async function renderModerators() {
  if (!hasRole('admin') || !$('moderators-body')) return;
  try {
    const json = await api('/api/users/moderators');
    $('moderators-body').innerHTML = (json.data || []).map(u => `
      <tr data-username="${escapeHtml(u.username)}">
        <td><input class="mod-username" value="${escapeHtml(u.username)}"></td>
        <td><input class="mod-password" type="password" minlength="8" autocomplete="new-password" placeholder="Dejar vacío para mantener"></td>
        <td>Moderador</td>
        <td>${escapeHtml(u.created_at || '')}</td>
        <td class="actions-cell">
          <button class="mini-btn green save-moderator">Guardar</button>
          <button class="mini-btn red delete-moderator" data-username="${escapeHtml(u.username)}">Eliminar permanente</button>
        </td>
      </tr>
    `).join('') || `<tr><td colspan="5" class="neutral">No hay moderadores creados.</td></tr>`;
    document.querySelectorAll('.save-moderator').forEach(btn => btn.addEventListener('click', () => saveModerator(btn.closest('tr'))));
    document.querySelectorAll('.delete-moderator').forEach(btn => btn.addEventListener('click', () => deleteModerator(btn.dataset.username)));
  } catch (err) {
    $('moderators-body').innerHTML = `<tr><td colspan="5" class="neutral">No se pudieron cargar moderadores.</td></tr>`;
  }
}


async function createModerator() {
  if (!hasRole('admin')) return;
  try {
    const username = $('new-mod-username').value;
    const password = $('new-mod-password').value;
    const json = await api('/api/users/moderators', {
      method: 'POST',
      body: JSON.stringify({ username, password })
    });
    $('new-mod-username').value = '';
    $('new-mod-password').value = '';
    toast(json.message || 'Moderador creado.');
    await renderModerators();
  } catch (err) { toast(err.message, true); }
}

async function saveModerator(row) {
  if (!hasRole('admin')) return;
  const oldUsername = row.dataset.username;
  const username = row.querySelector('.mod-username').value;
  const password = row.querySelector('.mod-password').value;
  try {
    const json = await api(`/api/users/moderators/${encodeURIComponent(oldUsername)}`, {
      method: 'PUT',
      body: JSON.stringify({ username, password })
    });
    toast(json.message || 'Moderador actualizado.');
    await renderModerators();
  } catch (err) { toast(err.message, true); }
}

async function deleteModerator(username) {
  if (!confirm(`¿Eliminar permanentemente al moderador ${username}?`)) return;
  try {
    const json = await api(`/api/users/moderators/${encodeURIComponent(username)}`, { method: 'DELETE' });
    toast(json.message || 'Moderador eliminado.');
    await renderModerators();
  } catch (err) { toast(err.message, true); }
}

function rolesFromPlayerRows(rows) {
  const roles = { 'MVP': '', 'FEDER 1': '', 'FEDER 2': '', 'AG': '' };
  const feders = [];
  for (const r of rows || []) {
    const labels = String(r.roles || '').split(',').map(x => x.trim()).filter(Boolean);
    if (labels.includes('MVP')) roles['MVP'] = r.player;
    if (labels.includes('FEDER')) feders.push(r.player);
    if (labels.includes('AG')) roles['AG'] = r.player;
  }
  roles['FEDER 1'] = feders[0] || '';
  roles['FEDER 2'] = feders[1] || '';
  return roles;
}

function manualFromPlayerRows(rows) {
  const manual = {};
  for (const r of rows || []) manual[r.player] = Number(String(r.manual_delta || 0).replace(',', '.'));
  return manual;
}

function boostersFromPlayerRows(rows) {
  const boosters = {};
  for (const r of rows || []) boosters[r.player] = String(r.booster_used || '0') === '1';
  return boosters;
}

function renderEditTeamSlots(side, values = []) {
  const container = side === 'a' ? $('edit-team-a') : $('edit-team-b');
  const match = (state.matches || []).find(x => String(x.match_id) === String(editMatchId));
  const allowedNames = seasonPlayerNames(match?.date || null);
  container.innerHTML = '';
  for (let i = 0; i < 4; i++) {
    const select = document.createElement('select');
    select.className = `edit-team-${side}-slot`;
    select.innerHTML = makePlayerOptionHtml(values[i] || '', true, allowedNames);
    select.addEventListener('change', updateEditRolesAndManual);
    container.appendChild(select);
  }
}

function getEditTeam(side) {
  return [...document.querySelectorAll(`.edit-team-${side}-slot`)].map(x => x.value).filter(Boolean);
}

function buildEditScores(rows = null) {
  const count = Number($('edit-chapters-count').value || 0);
  let html = '';
  for (let i = 1; i <= count; i++) {
    const existing = rows ? rows.find(r => Number(r.chapter) === i) : null;
    html += `<div class="score-row"><span>Cap. ${i}</span><input class="edit-score-a" data-chapter="${i}" type="number" min="0" value="${existing ? existing.score_a : 0}"><input class="edit-score-b" data-chapter="${i}" type="number" min="0" value="${existing ? existing.score_b : 0}"></div>`;
  }
  $('edit-scores').innerHTML = html;
  document.querySelectorAll('#edit-scores .edit-score-a, #edit-scores .edit-score-b').forEach(input => {
    input.addEventListener('input', () => syncWinnerFromScores(true));
  });
  syncWinnerFromScores(true);
}

function setSelectOptions(id, options, value) {
  const select = $(id);
  select.innerHTML = `<option value=""></option>` + options.map(n => `<option value="${escapeHtml(n)}">${escapeHtml(n)}</option>`).join('');
  if (value && options.includes(value)) select.value = value;
}

function updateEditRolesAndManual() {
  const m = (state.matches || []).find(x => String(x.match_id) === String(editMatchId));
  const teamA = getEditTeam('a');
  const teamB = getEditTeam('b');
  const participants = [...new Set([...teamA, ...teamB])];
  const currentManual = {};
  const currentBoosters = {};
  document.querySelectorAll('#edit-manual .edit-manual-input').forEach(input => {
    currentManual[input.dataset.player] = input.value;
  });
  document.querySelectorAll('#edit-manual .edit-booster-input').forEach(input => {
    currentBoosters[input.dataset.player] = input.checked;
  });
  const currentRoles = m ? rolesFromPlayerRows(m.player_rows) : {};
  const editWinnerValue = $('edit-winner').value;
  const editMvpList = editWinnerValue === 'Equipo A' ? teamA : editWinnerValue === 'Equipo B' ? teamB : [];
  setSelectOptions('edit-role-mvp', editMvpList, $('edit-role-mvp').value || currentRoles['MVP']);
  $('edit-role-mvp').disabled = !editMvpList.length;
  $('edit-role-mvp').title = editMvpList.length ? 'Solo jugadores del equipo ganador.' : 'No se puede asignar MVP en un empate.';
  setSelectOptions('edit-role-feder1', participants, $('edit-role-feder1').value || currentRoles['FEDER 1']);
  setSelectOptions('edit-role-feder2', participants, $('edit-role-feder2').value || currentRoles['FEDER 2']);
  const agList = editWinnerValue === 'Equipo A' ? teamB : editWinnerValue === 'Equipo B' ? teamA : participants;
  setSelectOptions('edit-role-ag', agList, $('edit-role-ag').value || currentRoles['AG']);

  const manual = m ? manualFromPlayerRows(m.player_rows) : {};
  const used = m ? boostersFromPlayerRows(m.player_rows) : {};
  const remainingMap = playerBoosterMap();
  $('edit-manual').innerHTML = participants.map(name => {
    const remaining = Number(remainingMap[name] ?? 5);
    const currentlyUsed = Object.prototype.hasOwnProperty.call(currentBoosters, name) ? currentBoosters[name] : Boolean(used[name]);
    const manualValue = Object.prototype.hasOwnProperty.call(currentManual, name) ? currentManual[name] : (manual[name] ?? 0);
    const checked = currentlyUsed ? 'checked' : '';
    const disabled = remaining <= 0 && !currentlyUsed ? 'disabled' : '';
    const labelRemaining = currentlyUsed ? `${remaining}/5 + uso actual` : `${remaining}/5`;
    return `
      <div class="manual-row booster-row">
        <span>${escapeHtml(name)}</span>
        <label class="booster-toggle"><input class="edit-booster-input" data-player="${escapeHtml(name)}" type="checkbox" ${checked} ${disabled}> Elo x2 <small>${labelRemaining}</small></label>
        <input class="edit-manual-input" data-player="${escapeHtml(name)}" type="number" step="0.1" value="${escapeHtml(manualValue)}">
      </div>`;
  }).join('') || '<div class="muted-box">Selecciona equipos.</div>';
}

function renderEditMapSelect(match) {
  const select = $('edit-map-select');
  if (!select) return;
  const maps = activeMaps();
  const currentName = match?.map_name || '';
  const currentChapters = Number(match?.chapters || 1);
  const matching = maps.find(m => String(m.name).toLowerCase() === String(currentName).toLowerCase());
  let html = '';
  if (currentName && !matching) {
    html += `<option value="" data-chapters="${currentChapters}" selected>${escapeHtml(currentName)} • ${currentChapters} caps (no registrado/inhabilitado)</option>`;
  } else {
    html += `<option value="">Selecciona un mapa</option>`;
  }
  html += maps.map(m => `<option value="${escapeHtml(m.map_id)}" data-chapters="${escapeHtml(m.chapters)}" ${matching && String(m.map_id) === String(matching.map_id) ? 'selected' : ''}>${escapeHtml(m.name)} • ${escapeHtml(m.chapters)} caps</option>`).join('');
  select.innerHTML = html;
  const opt = select.selectedOptions[0];
  $('edit-chapters-count').value = opt?.dataset?.chapters || currentChapters;
}

function updateEditMapInfo(rebuild = true) {
  const select = $('edit-map-select');
  const opt = select?.selectedOptions?.[0];
  const chapters = Number(opt?.dataset?.chapters || 0);
  if (chapters) $('edit-chapters-count').value = chapters;
  if (rebuild) buildEditScores();
}

function openEditModal(id) {
  const m = (state.matches || []).find(x => String(x.match_id) === String(id));
  if (!m) return;
  editMatchId = id;
  $('edit-title').textContent = `Editar partida #${id}`;
  renderEditMapSelect(m);
  $('edit-winner').value = m.winner || 'Equipo A';
  renderEditTeamSlots('a', m.team_a_players_list || []);
  renderEditTeamSlots('b', m.team_b_players_list || []);
  buildEditScores(m.chapters_rows || []);

  const roles = rolesFromPlayerRows(m.player_rows);
  $('edit-role-mvp').value = roles['MVP'];
  $('edit-role-feder1').value = roles['FEDER 1'];
  $('edit-role-feder2').value = roles['FEDER 2'];
  $('edit-role-ag').value = roles['AG'];
  updateEditRolesAndManual();
  $('edit-role-mvp').value = roles['MVP'];
  $('edit-role-feder1').value = roles['FEDER 1'];
  $('edit-role-feder2').value = roles['FEDER 2'];
  $('edit-role-ag').value = roles['AG'];
  $('edit-modal').classList.remove('hidden');
}

function closeEditModal() {
  editMatchId = null;
  $('edit-modal').classList.add('hidden');
}

function collectEditPayload() {
  const scores = [...document.querySelectorAll('#edit-scores .edit-score-a')].map(aInput => {
    const cap = Number(aInput.dataset.chapter);
    const bInput = document.querySelector(`#edit-scores .edit-score-b[data-chapter="${cap}"]`);
    return { chapter: cap, score_a: Number(aInput.value || 0), score_b: Number(bInput.value || 0) };
  });
  const manual = {};
  document.querySelectorAll('#edit-manual .edit-manual-input').forEach(input => manual[input.dataset.player] = Number(input.value || 0));
  const boosters = {};
  document.querySelectorAll('#edit-manual .edit-booster-input').forEach(input => boosters[input.dataset.player] = Boolean(input.checked));
  return {
    team_a: getEditTeam('a'),
    team_b: getEditTeam('b'),
    map_id: $('edit-map-select').value,
    map_name: $('edit-map-select').selectedOptions[0]?.textContent?.replace(/ • .*/, '') || '',
    chapters: Number($('edit-chapters-count').value || 0),
    winner: $('edit-winner').value,
    scores,
    roles: {
      'MVP': $('edit-role-mvp').value,
      'FEDER 1': $('edit-role-feder1').value,
      'FEDER 2': $('edit-role-feder2').value,
      'AG': $('edit-role-ag').value,
    },
    manual_deltas: manual,
    boosters,
  };
}

async function saveEditMatch() {
  try {
    const json = await api(`/api/matches/${editMatchId}`, { method: 'PUT', body: JSON.stringify(collectEditPayload()) });
    closeEditModal();
    selectedHistoryId = String(editMatchId);
    setStateFromResponse(json);
  } catch (err) { toast(err.message, true); }
}

function showPage(page) {
  document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
  $(`page-${page}`).classList.add('active');
  document.querySelectorAll('.nav-btn').forEach(btn => btn.classList.toggle('active', btn.dataset.page === page));
  if (page === 'admin' && hasRole('admin')) {
    renderModerators();
    if (state?.is_current_season_selected) previewReset();
  }
}

function initEvents() {
  $('login-staff-btn').addEventListener('click', loginStaff);
  $('close-login-modal').addEventListener('click', closeStaffLogin);
  $('login-screen').addEventListener('click', e => { if (e.target === $('login-screen')) closeStaffLogin(); });
  $('login-username').addEventListener('keydown', e => { if (e.key === 'Enter') loginStaff(); });
  $('login-password').addEventListener('keydown', e => { if (e.key === 'Enter') loginStaff(); });
  $('session-btn').addEventListener('click', handleSessionAction);
  document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && !$('login-screen').classList.contains('hidden')) closeStaffLogin();
  });
  document.querySelectorAll('.nav-btn').forEach(btn => btn.addEventListener('click', () => {
    if (btn.classList.contains('role-hidden')) return;
    showPage(btn.dataset.page);
  }));
  $('refresh-btn').addEventListener('click', () => loadState());
  $('generate-teams-btn').addEventListener('click', generateTeams);
  $('clear-teams-btn').addEventListener('click', () => {
    $('team-a-player-search').value = '';
    $('team-b-player-search').value = '';
    setTeams([], []);
  });
  $('auto-player-search').addEventListener('input', renderAutoPlayers);
  $('team-a-player-search').addEventListener('input', () => renderTeamSlots('a'));
  $('team-b-player-search').addEventListener('input', () => renderTeamSlots('b'));
  $('match-map-select').addEventListener('change', () => updateSelectedMapInfo(true));
  $('build-score-table-btn').addEventListener('click', () => buildScoreTable());
  $('campaign-winner').addEventListener('change', updateRolesAndManual);
  $('save-match-btn').addEventListener('click', saveMatch);
  $('reset-match-form-btn').addEventListener('click', clearMatchForm);
  $('add-map-btn').addEventListener('click', addMap);
  $('add-player-btn').addEventListener('click', addPlayer);
  $('save-rules-btn').addEventListener('click', saveRules);
  $('rank-amateur-min').addEventListener('input', updateRankSettingsPreview);
  $('rank-pro-min').addEventListener('input', updateRankSettingsPreview);
  $('preview-reset-btn').addEventListener('click', previewReset);
  $('apply-reset-btn').addEventListener('click', applyReset);
  $('close-edit-modal').addEventListener('click', closeEditModal);
  $('cancel-edit-btn').addEventListener('click', closeEditModal);
  $('save-edit-btn').addEventListener('click', saveEditMatch);
  $('edit-map-select').addEventListener('change', () => updateEditMapInfo(true));
  $('edit-winner').addEventListener('change', updateEditRolesAndManual);
  $('edit-rebuild-scores-btn').addEventListener('click', () => buildEditScores());
  $('season-select-standings').addEventListener('change', e => selectSeason(e.target.value));
  $('standings-player-search').addEventListener('input', renderStandings);
  $('season-select-history').addEventListener('change', e => selectSeason(e.target.value));
  $('season-select-admin').addEventListener('change', e => selectSeason(e.target.value));
  $('save-season-name-btn').addEventListener('click', saveSeasonName);
  $('create-season-btn').addEventListener('click', createSeason);
  $('create-moderator-btn').addEventListener('click', createModerator);
  if ($('sanction-type')) $('sanction-type').addEventListener('change', updateSanctionTypeFields);
  if ($('sanction-player-search')) $('sanction-player-search').addEventListener('input', () => renderSanctionPlayerOptions());
  if ($('assign-sanction-btn')) $('assign-sanction-btn').addEventListener('click', assignSanction);
  if ($('cancel-sanction-edit-btn')) $('cancel-sanction-edit-btn').addEventListener('click', cancelSanctionEdit);
  if ($('sanctions-history-body')) $('sanctions-history-body').addEventListener('click', e => {
    const editBtn = e.target.closest('.edit-sanction');
    const deleteBtn = e.target.closest('.delete-sanction');
    if (editBtn) startEditSanction(editBtn.dataset.sanctionId);
    if (deleteBtn) deleteSanction(deleteBtn.dataset.sanctionId);
  });
  $('profile-back-standings-btn').addEventListener('click', () => showPage('standings'));
  if ($('info-edit-toggle-btn')) $('info-edit-toggle-btn').addEventListener('click', () => { infoEditorOpen = !infoEditorOpen; renderInfo(); });
  if ($('info-cancel-edit-btn')) $('info-cancel-edit-btn').addEventListener('click', () => { infoEditorOpen = false; renderInfo(); });
  if ($('info-preview-btn')) $('info-preview-btn').addEventListener('click', () => { $('info-rendered').innerHTML = markdownToHtml($('info-editor').value); });
  if ($('info-save-btn')) $('info-save-btn').addEventListener('click', saveInfoPage);
  if ($('info-image-input')) $('info-image-input').addEventListener('change', uploadInfoImage);
  document.querySelectorAll('[data-md-insert]').forEach(btn => btn.addEventListener('click', () => { insertAtCursor($('info-editor'), btn.dataset.mdInsert || ''); $('info-rendered').innerHTML = markdownToHtml($('info-editor').value); }));
}

window.addEventListener('DOMContentLoaded', async () => {
  initEvents();
  renderTeamSlots('a');
  renderTeamSlots('b');
  buildScoreTable(5);
  await checkSession();
});
