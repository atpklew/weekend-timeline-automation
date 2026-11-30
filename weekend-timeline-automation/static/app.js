const state = {
  step: 1,
  releaseInspection: null,
  weekInspection: null,
  recentReleaseList: null,
  recentReleaseInspection: null,
  selectedRecentRelease: '',
  sourceMode: 'release',
  run: null,
  summary: null,
  changeFilter: 'exceptions',
  refreshTimer: null,
  lastRefreshDiff: null,
  autoRefreshSeconds: 300,
  changeSearch: '',
  timelineFilter: 'all',
  timelineSearch: '',
  issueFilter: 'open',
  profileRecommendationSource: '',
  finalArtifact: null,
  systemStatus: null,
  availableReleases: [],
};

const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

async function api(path, options = {}) {
  const method = String(options.method || 'GET').toUpperCase();
  const bodyIsFormData = typeof FormData !== 'undefined' && options.body instanceof FormData;
  const headers = { ...(options.headers || {}) };
  if (!bodyIsFormData && options.body !== undefined && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
  if (['POST', 'PUT', 'PATCH', 'DELETE'].includes(method)) headers['X-Weekend-Request'] = '1';
  const response = await fetch(path, { ...options, method, headers, credentials: 'same-origin' });
  if (!response.ok) {
    let message = 'The request could not be completed.';
    try {
      const payload = await response.json();
      message = payload?.error?.message || payload?.detail || message;
      const requestId = payload?.error?.requestId || response.headers.get('X-Request-ID');
      if (requestId) message = `${message} Request ID: ${requestId}`;
    } catch (_) {
      const requestId = response.headers.get('X-Request-ID');
      if (requestId) message = `${message} Request ID: ${requestId}`;
    }
    throw new Error(message);
  }
  const type = response.headers.get('content-type') || '';
  return type.includes('application/json') ? response.json() : response;
}

function toast(message, type = '') {
  const node = document.createElement('div');
  node.className = `toast ${type}`;
  node.textContent = message;
  $('#toast-region').append(node);
  setTimeout(() => node.remove(), 5200);
}

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>'"]/g, (char) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', "'": '&#039;', '"': '&quot;' }[char]));
}

function statusChip(status) {
  const label = String(status || '').replaceAll('_', ' ').replace(/\b\w/g, (m) => m.toUpperCase());
  return `<span class="status-chip ${escapeHtml(status)}">${escapeHtml(label)}</span>`;
}

function formatDate(value) {
  if (!value) return '—';
  const normalized = /^\d{4}-\d{2}-\d{2}$/.test(value) ? `${value}T12:00:00` : value;
  const date = new Date(normalized);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', { month: 'long', day: 'numeric', year: 'numeric', timeZone: 'America/New_York' }).format(date);
}

function formatDateTime(value) {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric', year: 'numeric', hour: 'numeric', minute: '2-digit', timeZone: 'America/New_York', timeZoneName: 'short' }).format(date);
}

function activeInspection() {
  if (state.sourceMode === 'recent_releases') return state.recentReleaseInspection;
  if (state.sourceMode === 'historical_week') return state.weekInspection;
  return state.releaseInspection;
}

function sourceModeFromRun(run = state.run) {
  return String((run?.release?.raw || {}).source_mode || 'release');
}

function recentReleaseCycle() {
  return $('#recent-release-cycle')?.value || 'on_cycle';
}

function recentReleaseLabel(release) {
  const date = release?.planned_start ? formatDateTime(release.planned_start) : 'Planned start unavailable';
  const cycle = release?.cycle_type || 'Cycle not identified';
  return `${release?.number || 'Release'} · ${cycle} · ${date}`;
}

function showView(name) {
  $('#build-view').classList.toggle('active', name === 'build');
  $('#history-view').classList.toggle('active', name === 'history');
  $('#nav-build').classList.toggle('active', name === 'build');
  $('#nav-history').classList.toggle('active', name === 'history');
  if (name === 'history') loadHistory();
}

function setStep(step) {
  state.step = step;
  $$('.step-panel').forEach((panel, index) => panel.classList.toggle('active', index + 1 === step));
  $$('#stepper li').forEach((item) => {
    const number = Number(item.dataset.step);
    item.classList.toggle('active', number === step);
    item.classList.toggle('done', number < step);
  });
  window.scrollTo({ top: 0, behavior: 'smooth' });
}

function renderReleaseContext() {
  const inspection = activeInspection();
  const release = state.run?.release || inspection?.release;
  if (!release) return;
  const mode = state.run ? sourceModeFromRun() : state.sourceMode;
  const weekend = state.run?.weekend_date || inspection?.weekendDate;
  const freeze = inspection?.freezeDeadline || '';
  const count = state.run?.changes?.length ?? inspection?.changeCount ?? 0;
  let primary = release.number;
  let sourceLabel = release.cycle_type || 'Release';
  if (mode === 'historical_week') {
    primary = `Historical week · ${formatDate(weekend)}`;
    sourceLabel = 'Sunday–Friday DEV pull';
  } else if (mode === 'recent_releases') {
    primary = release.number;
    sourceLabel = `${state.systemStatus?.environmentLabel || 'ServiceNow'} recent release · ${release.cycle_type || 'Cycle unavailable'}`;
  }
  $('#release-context').classList.remove('hidden');
  $('#release-context').innerHTML = `
    <strong>${escapeHtml(primary)}</strong>
    <span>${escapeHtml(sourceLabel)}</span>
    <span>Saturday: ${escapeHtml(formatDate(weekend))}</span>
    <span>${count} selected records</span>
    ${freeze ? `<span>Freeze: ${escapeHtml(formatDateTime(freeze))}</span>` : ''}
    ${state.run?.source_checked_at ? `<span>Last checked: ${escapeHtml(formatDateTime(state.run.source_checked_at))}</span>` : ''}
    <button class="button ghost" id="change-release">Change source</button>`;
  $('#change-release').onclick = () => {
    state.run = null;
    state.releaseInspection = null;
    state.weekInspection = null;
    state.recentReleaseInspection = null;
    state.selectedRecentRelease = '';
    state.profileRecommendationSource = '';
    $('#profile-select').value = 'auto';
    renderProfileRecommendation();
    if (state.refreshTimer) { clearInterval(state.refreshTimer); state.refreshTimer = null; }
    $('#release-context').classList.add('hidden');
    $('#release-result').innerHTML = '';
    setStep(1);
  };
}

async function initialize() {
  bindEvents();
  try {
    const profiles = await api('/api/profiles');
    $('#profile-select').innerHTML = '<option value="auto">Use recommended profile</option>' + profiles.filter((p) => p.id !== 'auto').map((p) => `<option value="${escapeHtml(p.id)}">${escapeHtml(p.label)}</option>`).join('');
  } catch (error) {
    toast(error.message, 'error');
  }
  await loadConnectionStatus(true);
  const configuredMode = state.systemStatus?.defaultSourceMode || 'release';
  const capabilities = state.systemStatus?.capabilities || {};
  let defaultMode = configuredMode;
  if (configuredMode === 'release' && !capabilities.releaseMode) {
    defaultMode = capabilities.recentReleaseMode ? 'recent_releases' : (capabilities.historicalWeekMode ? 'historical_week' : 'release');
  }
  setSourceMode(defaultMode);
  if (capabilities.releaseMode) await loadAvailableReleases();
  if (defaultMode === 'recent_releases' && capabilities.recentReleaseMode) await loadRecentReleases();
}

async function loadConnectionStatus(refresh = true) {
  try {
    const payload = await api(`/api/system/status?refresh=${refresh ? 'true' : 'false'}`);
    state.systemStatus = payload.serviceNow;
    state.systemStatus.defaultSourceMode = payload.defaultSourceMode || 'release';
    state.systemStatus.defaultWeekendDate = payload.defaultWeekendDate || '2025-09-06';
    state.systemStatus.recentReleases = payload.recentReleases || {};
    state.autoRefreshSeconds = Number(payload.autoRefreshSeconds || 300);
    renderConnectionStatus();
    if ($('#weekend-date') && !$('#weekend-date').dataset.userEdited) $('#weekend-date').value = state.systemStatus.defaultWeekendDate;
    if (state.systemStatus.capabilities?.releaseMode) await loadAvailableReleases();
    else renderReleaseOptions([]);
  } catch (error) {
    state.systemStatus = { status: 'unreachable', environmentLabel: 'SERVICE', instance: '', keyConfigured: false, capabilities: {} };
    renderConnectionStatus(error.message);
    renderReleaseOptions([]);
  }
}

function renderConnectionStatus(overrideMessage = '') {
  const status = state.systemStatus || {};
  const environment = status.environmentLabel || 'SERVICE';
  const badge = $('#connection-badge');
  const badgeText = badge.querySelector('span:last-child');
  badge.classList.remove('ok', 'error', 'warning');
  const tables = status.tables || {};
  const recentReady = Boolean(status.capabilities?.recentReleaseMode);
  const releaseReady = Boolean(status.capabilities?.releaseMode);
  const weekReady = Boolean(status.capabilities?.historicalWeekMode);

  let label = `${environment} CHECKING`;
  let cls = 'warning';
  let title = `${environment} connection is being checked`;
  let detail = 'Checking ServiceNow access.';
  if (status.status === 'auth_failed') {
    label = `${environment} AUTH FAILED`; cls = 'error'; title = `${environment} authentication failed`;
    detail = 'The configured API key is not accepted by this instance.';
  } else if (status.status === 'unreachable') {
    label = `${environment} UNREACHABLE`; cls = 'error'; title = `${environment} is unreachable`;
    detail = 'The selected ServiceNow instance could not be reached.';
  } else if (status.status === 'not_configured') {
    label = `${environment} NOT CONFIGURED`; cls = 'warning'; title = `${environment} is not configured`;
    detail = 'Add the approved API key before using a live data source.';
  } else if (recentReady || weekReady || releaseReady) {
    label = `${environment} AUTHENTICATED`; cls = 'ok'; title = `${environment} connection ready`;
    const modes = [recentReady ? 'recent release list' : '', weekReady ? 'historical weekly pull' : '', releaseReady ? 'release change lookup' : ''].filter(Boolean);
    detail = `${modes.join(', ')} ${modes.length === 1 ? 'is' : 'are'} available.`;
  } else {
    label = `${environment} ACCESS LIMITED`; cls = 'warning'; title = `${environment} access is limited`;
    detail = 'Authentication succeeded, but the required timeline source tables are not readable.';
  }

  badge.classList.add(cls);
  badgeText.textContent = label;
  $('#connection-title').textContent = title;
  const instance = status.instance || 'No ServiceNow URL selected';
  const tableDetail = [
    `rm_release: ${tables.rm_release?.status || 'unknown'}`,
    `change_request: ${tables.change_request?.status || 'unknown'}`,
    `sc_req_item: ${tables.sc_req_item?.status || 'unknown'}`,
    `sc_task: ${tables.sc_task?.status || 'unknown'}`,
  ].join(' · ');
  $('#connection-detail').textContent = overrideMessage || `${detail} Instance: ${instance} · ${tableDetail}`;
  $('#release-list-help').textContent = releaseReady
    ? `Showing readable releases from ${instance}.`
    : `Exact release lookup is unavailable here. Recent releases or Historical week mode may still be used.`;
}

function setSourceMode(mode) {
  state.sourceMode = ['recent_releases', 'historical_week', 'release'].includes(mode) ? mode : 'release';
  $$('#source-mode-switch button').forEach((button) => button.classList.toggle('active', button.dataset.sourceMode === state.sourceMode));
  $('#recent-release-fields').classList.toggle('hidden', state.sourceMode !== 'recent_releases');
  $('#historical-week-fields').classList.toggle('hidden', state.sourceMode !== 'historical_week');
  $('#release-source-fields').classList.toggle('hidden', state.sourceMode !== 'release');
  $('#release-result').innerHTML = '';
  state.releaseInspection = null;
  state.weekInspection = null;
  state.recentReleaseInspection = null;
  state.selectedRecentRelease = '';
  state.profileRecommendationSource = '';
  $('#profile-select').value = 'auto';
  renderProfileRecommendation();
}

async function loadAvailableReleases() {
  const select = $('#available-release-select');
  select.disabled = true;
  select.innerHTML = '<option value="">Loading releases…</option>';
  try {
    const payload = await api('/api/releases/available?limit=50&on_cycle_only=true');
    state.availableReleases = payload.releases || [];
    renderReleaseOptions(state.availableReleases);
  } catch (error) {
    state.availableReleases = [];
    renderReleaseOptions([]);
    toast(error.message, 'error');
  } finally {
    select.disabled = false;
  }
}

function renderReleaseOptions(releases) {
  const select = $('#available-release-select');
  const environment = state.systemStatus?.environmentLabel || 'selected';
  if (!releases.length) {
    select.innerHTML = `<option value="">No readable on-cycle releases in ${escapeHtml(environment)}</option>`;
    return;
  }
  select.innerHTML = `<option value="">Choose an on-cycle release (${releases.length} available)</option>` + releases.map((release) => {
    const date = release.planned_start ? formatDate(release.planned_start) : 'Date unavailable';
    const cycle = release.cycle_type || 'Cycle type unavailable';
    return `<option value="${escapeHtml(release.number)}">${escapeHtml(release.number)} · ${escapeHtml(date)} · ${escapeHtml(cycle)}</option>`;
  }).join('');
}

function openConnectionHelp() {
  const status = state.systemStatus || {};
  openDrawer('ServiceNow connection', `
    <div class="detail-section"><h3>Selected environment</h3><div class="detail-grid"><div><span>Environment</span><strong>${escapeHtml(status.environmentLabel || '—')}</strong></div><div><span>Instance</span><strong>${escapeHtml(status.instance || '—')}</strong></div><div><span>Status</span><strong>${escapeHtml(status.status || '—')}</strong></div><div><span>API key</span><strong>${status.keyConfigured ? 'Configured' : 'Not configured'}</strong></div></div></div>
    <div class="detail-section"><h3>Change the connection</h3><p>Stop the app, run <code>CONFIGURE_V40_3.bat</code>, choose Production or Development, and paste the API key approved for that exact instance.</p><p>Production FSR releases are in <code>https://atpco.service-now.com</code>. Development releases are in <code>https://atpcodev.service-now.com</code>.</p></div>
    <div class="detail-section"><h3>Why a release may not appear</h3><p>The release may be in a different instance, the API key may not be approved for the selected instance, or the integration user may not have read access to <code>rm_release</code> and <code>change_request</code>.</p></div>
  `, 'Connection help');
}

function bindEvents() {
  $('#nav-build').onclick = () => showView('build');
  $('#nav-history').onclick = () => showView('history');
  $('#recent-release-form').addEventListener('submit', loadRecentReleases);
  $('#release-form').addEventListener('submit', inspectRelease);
  $('#week-form').addEventListener('submit', inspectWeek);
  $('#weekend-date').addEventListener('change', () => { $('#weekend-date').dataset.userEdited = 'true'; });
  $$('#source-mode-switch button').forEach((button) => button.onclick = () => {
    setSourceMode(button.dataset.sourceMode);
    if (button.dataset.sourceMode === 'recent_releases' && state.systemStatus?.capabilities?.recentReleaseMode) loadRecentReleases();
  });
  $('#refresh-connection').onclick = async () => {
    await loadConnectionStatus(true);
    if (state.sourceMode === 'recent_releases' && state.systemStatus?.capabilities?.recentReleaseMode) await loadRecentReleases();
  };
  $('#refresh-releases').onclick = loadAvailableReleases;
  $('#available-release-select').onchange = (event) => {
    if (event.target.value) $('#release-number').value = event.target.value;
  };
  $('#profile-select').onchange = () => renderProfileRecommendation();
  $('#refresh-release').onclick = refreshRun;
  $('#continue-summary').onclick = () => goSummary();
  $('#build-timeline').onclick = buildTimeline;
  $('#validate-final').onclick = validateAndFinalize;
  $('#download-review').onclick = () => window.location.href = `/api/runs/${state.run.run_id}/downloads/review`;
  $('#download-final').onclick = () => { if (state.finalArtifact) window.location.href = `/api/history/${state.finalArtifact.artifact_id}/download`; };
  $('#open-history').onclick = () => showView('history');
  $('#refresh-history').onclick = loadHistory;
  $('#history-search').addEventListener('input', debounce(loadHistory, 250));
  $('#history-status').onchange = loadHistory;
  $('#change-search').addEventListener('input', (event) => { state.changeSearch = event.target.value.toLowerCase(); renderChanges(); });
  $('#timeline-search').addEventListener('input', (event) => { state.timelineSearch = event.target.value.toLowerCase(); renderTimeline(); });
  $$('[data-back]').forEach((button) => button.onclick = () => setStep(Number(button.dataset.back)));
  $$('#change-filters button').forEach((button) => button.onclick = () => { $$('#change-filters button').forEach(b => b.classList.remove('active')); button.classList.add('active'); state.changeFilter = button.dataset.filter; renderChanges(); });
  $$('#timeline-filters button').forEach((button) => button.onclick = () => { $$('#timeline-filters button').forEach(b => b.classList.remove('active')); button.classList.add('active'); state.timelineFilter = button.dataset.filter; renderTimeline(); });
  $$('.issue-tabs button').forEach((button) => button.onclick = () => { $$('.issue-tabs button').forEach(b => b.classList.remove('active')); button.classList.add('active'); state.issueFilter = button.dataset.severity; renderIssues(); });
  $('#close-drawer').onclick = closeDrawer;
  $('#drawer-backdrop').onclick = closeDrawer;
}

async function loadRecentReleases(event) {
  if (event) event.preventDefault();
  const button = $('#load-recent-releases');
  if (button) { button.disabled = true; button.textContent = 'Loading releases…'; }
  $('#release-result').innerHTML = '';
  $('#recent-release-result').innerHTML = '<div class="loading-card">Loading recent releases from ServiceNow…</div>';
  try {
    const cycle = recentReleaseCycle();
    const payload = await api(`/api/releases/recent?cycle=${encodeURIComponent(cycle)}&limit=250`);
    state.recentReleaseList = payload;
    state.selectedRecentRelease = '';
    state.recentReleaseInspection = null;
    renderRecentReleases();
  } catch (error) {
    $('#recent-release-result').innerHTML = `<div class="confirmation-card error-card"><div class="confirmation-icon">!</div><div><h3>Recent releases could not be loaded</h3><p>${escapeHtml(error.message)}</p><p class="muted">This source reads rm_release directly. It does not depend on the FSR dashboard or the History report.</p></div></div>`;
  } finally {
    if (button) { button.disabled = false; button.textContent = 'Load recent releases'; }
  }
}

function renderRecentReleases() {
  const data = state.recentReleaseList;
  if (!data) return;
  const releases = data.releases || [];
  const rows = releases.map((release) => {
    const description = release.raw?.short_description || release.raw?.description || '';
    const selected = state.selectedRecentRelease === release.number;
    return `<tr class="${selected ? 'selected-row' : ''}">
      <td><input type="radio" name="recent-release" value="${escapeHtml(release.number)}" ${selected ? 'checked' : ''} aria-label="Select ${escapeHtml(release.number)}"></td>
      <td><button class="row-link" data-select-recent-release="${escapeHtml(release.number)}">${escapeHtml(release.number)}</button></td>
      <td>${escapeHtml(release.cycle_type || '—')}</td>
      <td>${escapeHtml(release.state || '—')}</td>
      <td>${escapeHtml(formatDateTime(release.planned_start))}</td>
      <td>${escapeHtml(formatDateTime(release.planned_end))}</td>
      <td>${release.expected_change_count ?? '—'}</td>
      <td>${escapeHtml(description || '—')}</td>
    </tr>`;
  }).join('');
  $('#recent-release-result').innerHTML = `
    <div class="filter-confirmation-card recent-release-card">
      <div class="filter-confirmation-heading"><div class="confirmation-icon">✓</div><div><h3>Recent release list loaded</h3><p><strong>${escapeHtml(data.windowLabel || 'On and after last week')}</strong></p></div></div>
      <div class="confirmation-metadata">
        <div><span>Environment</span><strong>${escapeHtml(data.environmentLabel || 'ServiceNow')}</strong></div>
        <div><span>Window starts</span><strong>${escapeHtml(formatDateTime(data.windowStart))}</strong></div>
        <div><span>Release type</span><strong>${escapeHtml((data.cycleFilter || 'all').replaceAll('_',' '))}</strong></div>
        <div><span>Returned releases</span><strong>${data.count || 0}</strong></div>
        <div><span>Source</span><strong>Direct rm_release Table API</strong></div>
      </div>
      ${data.warnings?.length ? `<div class="inline-note warning-note"><strong>Source note</strong><span>${escapeHtml(data.warnings.join(' '))}</span></div>` : ''}
      <div class="table-wrap recent-release-table"><table><thead><tr><th></th><th>Release</th><th>Cycle</th><th>State</th><th>Planned start</th><th>Planned end</th><th>Changes</th><th>Description</th></tr></thead><tbody>${rows || '<tr><td colspan="8"><div class="empty-state"><h3>No releases found</h3><p>Try All releases, confirm rm_release access, or use Historical week mode.</p></div></td></tr>'}</tbody></table></div>
      <div class="panel-actions compact"><div class="action-note">Select an On-cycle release to load its related Change Requests.</div><button id="check-recent-release" class="button primary" ${releases.length ? '' : 'disabled'}>Check selected release</button></div>
    </div>`;
  $$('[data-select-recent-release]').forEach((node) => node.onclick = () => selectRecentRelease(node.dataset.selectRecentRelease));
  $$('input[name="recent-release"]').forEach((node) => node.onchange = () => selectRecentRelease(node.value));
  const check = $('#check-recent-release');
  if (check) check.onclick = inspectSelectedRecentRelease;
}

function selectRecentRelease(number) {
  state.selectedRecentRelease = number;
  renderRecentReleases();
}

async function inspectSelectedRecentRelease() {
  const releaseNumber = state.selectedRecentRelease;
  if (!releaseNumber) { toast('Choose a release from the list.', 'error'); return; }
  const button = $('#check-recent-release');
  button.disabled = true;
  button.textContent = 'Checking release…';
  try {
    const inspection = await api('/api/releases/recent/inspect', {
      method: 'POST',
      body: JSON.stringify({ release_number: releaseNumber }),
    });
    state.recentReleaseInspection = inspection;
    state.releaseInspection = null;
    state.weekInspection = null;
    renderSourceConfirmation();
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    button.disabled = false;
    button.textContent = 'Check selected release';
  }
}

async function inspectWeek(event) {
  event.preventDefault();
  const button = event.submitter;
  const weekendDate = $('#weekend-date').value;
  if (!weekendDate) return;
  button.disabled = true;
  button.textContent = 'Checking week…';
  $('#release-result').innerHTML = '';
  try {
    const inspection = await api('/api/weeks/inspect', {
      method: 'POST',
      body: JSON.stringify({
        weekend_date: weekendDate,
        include_saturday_late: $('#include-saturday-late').checked,
      }),
    });
    state.weekInspection = inspection;
    state.releaseInspection = null;
    renderSourceConfirmation();
  } catch (error) {
    $('#release-result').innerHTML = `<div class="confirmation-card error-card"><div class="confirmation-icon">!</div><div><h3>Historical week could not be loaded</h3><p>${escapeHtml(error.message)}</p></div></div>`;
  } finally {
    button.disabled = false;
    button.textContent = 'Check week';
  }
}

async function inspectRelease(event) {
  event.preventDefault();
  const button = event.submitter;
  const releaseNumber = $('#release-number').value.trim().toUpperCase();
  if (!releaseNumber) return;
  button.disabled = true;
  button.textContent = 'Checking release…';
  $('#release-result').innerHTML = '';
  try {
    const inspection = await api('/api/releases/inspect', { method: 'POST', body: JSON.stringify({ release_number: releaseNumber }) });
    state.releaseInspection = inspection;
    state.weekInspection = null;
    renderSourceConfirmation();
  } catch (error) {
    $('#release-result').innerHTML = `<div class="confirmation-card error-card"><div class="confirmation-icon">!</div><div><h3>Release could not be confirmed</h3><p>${escapeHtml(error.message)}</p></div></div>`;
  } finally {
    button.disabled = false;
    button.textContent = 'Check release';
  }
}

function renderSourceConfirmation() {
  const data = activeInspection();
  if (!data) return;
  renderProfileRecommendation(true);
  const release = data.release;
  const isWeek = state.sourceMode === 'historical_week';
  const isRecent = state.sourceMode === 'recent_releases';
  const window = data.intakeWindow || {};
  const heading = isWeek ? 'Historical week confirmed' : (isRecent ? 'Recent release confirmed' : 'Release confirmed');
  const selectedLabel = isWeek ? formatDate(data.weekendDate) : release.number;
  const selectedType = isWeek ? release.cycle_type : release.cycle_type || 'Release';
  $('#release-result').innerHTML = `
    <div class="confirmation-card" tabindex="-1" id="release-confirmation">
      <div class="confirmation-icon">✓</div>
      <div>
        <h3>${heading}</h3>
        <p><strong>Correct source selected:</strong> ${escapeHtml(selectedLabel || '')} — ${escapeHtml(selectedType || '')}</p>
        <div class="confirmation-metadata">
          <div><span>Saturday</span><strong>${escapeHtml(formatDate(data.weekendDate))}</strong></div>
          ${isWeek ? `<div><span>Intake window</span><strong>${escapeHtml(formatDate(window.intakeStartDate))} – ${escapeHtml(formatDate(window.intakeEndDate))}</strong></div>` : `<div><span>Release window · Eastern</span><strong>${escapeHtml(`${formatDateTime(release.planned_start)} – ${formatDateTime(release.planned_end)}`)}</strong></div>`}
          <div><span>${isWeek ? 'Candidate records' : 'Associated changes'}</span><strong>${data.changeCount}</strong></div>
          ${isWeek ? `<div><span>Parent requests</span><strong>${data.parentRecordCount || 0}</strong></div><div><span>Standalone tasks</span><strong>${data.standaloneTaskCount || 0}</strong></div><div><span>Change requests</span><strong>${data.changeRequestCount || 0}</strong></div><div><span>Filtered as non-timeline</span><strong>${data.excludedNoiseCount || 0}</strong></div>` : `<div><span>Change freeze</span><strong>${escapeHtml(formatDateTime(data.freezeDeadline))}</strong></div>`}
          ${isRecent ? `<div><span>Discovery source</span><strong>Recent rm_release window</strong></div>` : ''}
          <div><span>Environment</span><strong>${escapeHtml(data.environmentLabel || state.systemStatus?.environmentLabel || 'ServiceNow')} ServiceNow</strong></div>
        </div>
        ${isWeek && data.sourceWarnings?.length ? `<div class="inline-note warning-note"><strong>Partial source coverage</strong><span>${escapeHtml(data.sourceWarnings.join(' '))}</span></div>` : ''}
        ${isRecent && !data.changeCount ? `<div class="inline-note warning-note"><strong>No linked changes were returned</strong><span>The DEV release record is readable, but no Change Requests were returned through u_confirmed_release. You may still use Historical week mode for date-based candidate testing.</span></div>` : ''}
      </div>
      <button class="button primary" id="continue-review">Continue to review</button>
    </div>`;
  $('#continue-review').onclick = createRun;
  $('#release-confirmation').focus();
}

function renderProfileRecommendation(selectRecommended = false) {
  const node = $('#profile-recommendation');
  if (!node) return;
  const inspection = activeInspection();
  const recommendation = inspection?.profile_recommendation;
  const select = $('#profile-select');
  const profile = recommendation?.recommendedProfile;
  const option = [...select.options].find((item) => item.value === profile);
  if (!recommendation || !option) {
    node.classList.add('hidden');
    node.innerHTML = '';
    return;
  }
  const sourceKey = `${state.sourceMode}:${inspection.release?.number || ''}:${inspection.weekendDate || ''}:${profile}`;
  if (selectRecommended && sourceKey !== state.profileRecommendationSource) {
    select.value = profile;
    state.profileRecommendationSource = sourceKey;
  }
  const confidence = Number(recommendation.confidence);
  const confidenceLabel = Number.isFinite(confidence) ? ` · ${Math.round(Math.min(1, Math.max(0, confidence)) * 100)}% confidence` : '';
  const reasons = Array.isArray(recommendation.reasons) ? recommendation.reasons : [];
  const overridden = select.value !== profile && select.value !== 'auto';
  node.classList.remove('hidden');
  node.innerHTML = `<strong>Suggested profile: ${escapeHtml(option.textContent)}${escapeHtml(confidenceLabel)}</strong>${reasons.length ? `<ul>${reasons.map((reason) => `<li>${escapeHtml(reason)}</li>`).join('')}</ul>` : ''}<small>${overridden ? 'Your selected profile will be used for this draft.' : 'Recommended from the release changes. You can choose another profile above.'}</small>`;
}

async function createRun() {
  const button = $('#continue-review');
  button.disabled = true;
  button.textContent = 'Loading selected records…';
  try {
    const inspection = activeInspection();
    const payload = {
      source_mode: state.sourceMode,
      release_number: ['release', 'recent_releases'].includes(state.sourceMode) && inspection?.release?.number?.startsWith('RLSE') ? inspection.release.number : '',
      weekend_date: state.sourceMode === 'historical_week' ? inspection.weekendDate : '',
      include_saturday_late: state.sourceMode === 'historical_week' ? $('#include-saturday-late').checked : false,
      profile_name: $('#profile-select').value,
      output_mode: 'final',
    };
    state.run = await api('/api/runs', { method: 'POST', body: JSON.stringify(payload) });
    renderReleaseContext();
    state.lastRefreshDiff = null;
    renderUpdateSummary();
    renderChanges();
    scheduleAutoRefresh();
    setStep(2);
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    button.disabled = false;
    button.textContent = 'Continue to review';
  }
}

async function refreshRun(options = {}) {
  const silent = options && options.silent === true;
  if (!state.run?.run_id) return;
  const button = $('#refresh-release');
  if (button && !silent) { button.disabled = true; button.textContent = 'Checking ServiceNow…'; }
  try {
    const payload = await api(`/api/runs/${state.run.run_id}/refresh`, { method:'POST' });
    state.run = payload.run;
    state.lastRefreshDiff = payload.diff || {};
    renderReleaseContext();
    renderUpdateSummary(state.lastRefreshDiff);
    renderChanges();
    if (state.step >= 3) await goSummary({ preserveStep: true });
    if (state.step >= 4) renderDraft();
    const diff = state.lastRefreshDiff;
    const changed = (diff.added?.length || 0) + (diff.updated?.length || 0) + (diff.removed?.length || 0);
    if (!silent) toast(changed ? `${changed} ServiceNow update${changed === 1 ? '' : 's'} applied to the working timeline.` : 'The working timeline is already current.', 'success');
  } catch (error) {
    if (!silent) toast(error.message, 'error');
  } finally {
    if (button && !silent) { button.disabled = false; button.textContent = 'Check for updates'; }
  }
}

function scheduleAutoRefresh() {
  if (state.refreshTimer) clearInterval(state.refreshTimer);
  const seconds = Math.max(60, Number(state.autoRefreshSeconds || 300));
  state.refreshTimer = setInterval(() => {
    if (state.run?.status !== 'finalized') refreshRun({ silent: true });
  }, seconds * 1000);
}

function renderUpdateSummary(diff = state.lastRefreshDiff) {
  const node = $('#update-summary');
  if (!node) return;
  const added = diff?.added || [];
  const updated = diff?.updated || [];
  const removed = diff?.removed || [];
  if (!added.length && !updated.length && !removed.length) {
    node.classList.add('hidden');
    node.innerHTML = '';
    return;
  }
  node.classList.remove('hidden');
  node.innerHTML = `<strong>ServiceNow updates applied</strong><span>${added.length} new · ${updated.length} updated · ${removed.length} removed from the release</span>${added.length ? `<small>New: ${escapeHtml(added.join(', '))}</small>` : ''}${updated.length ? `<small>Updated: ${escapeHtml(updated.join(', '))}</small>` : ''}${removed.length ? `<small>Removed: ${escapeHtml(removed.join(', '))}</small>` : ''}`;
}

function changeCounts() {
  const counts = { total: 0, auto_placed: 0, auto_grouped: 0, reference_only: 0, needs_review: 0, attention: 0, excluded: 0, updates: 0 };
  (state.run?.changes || []).forEach((item) => {
    counts.total += 1;
    const status = automationLabel(item);
    if (status === 'manually_excluded') counts.excluded += 1;
    else if (status === 'needs_review') counts.needs_review += 1;
    else if (status === 'reference_only') counts.reference_only += 1;
    else if (status === 'auto_grouped') counts.auto_grouped += 1;
    else counts.auto_placed += 1;
    if (item.readiness?.missing_fields?.length || ['attention','emergency_attention'].includes(item.readiness?.status)) counts.attention += 1;
    if (['new','updated','removed'].includes(item.mapping?.delta_status)) counts.updates += 1;
  });
  return counts;
}

function automationLabel(item) {
  if (item.reviewer_status === 'excluded' || item.included === false) return 'manually_excluded';
  if (item.mapping?.review_required) return 'needs_review';
  if (item.mapping?.representation === 'reference_only') return 'reference_only';
  if (item.mapping?.representation === 'aggregate') return 'auto_grouped';
  return item.mapping?.automation_status || 'auto_placed';
}

function renderChanges() {
  const changes = state.run?.changes || [];
  const counts = changeCounts();
  $('#change-stats').innerHTML = [
    ['Release changes', counts.total, ''],
    ['Auto-placed', counts.auto_placed, 'success'],
    ['Auto-grouped', counts.auto_grouped, 'success'],
    ['Reference only', counts.reference_only, ''],
    ['Needs review', counts.needs_review, counts.needs_review ? 'warning' : 'success'],
    ['Attention flags', counts.attention, counts.attention ? 'warning' : ''],
    ['Manual exclusions', counts.excluded, counts.excluded ? 'danger' : '']
  ].map(([label, value, cls]) => `<div class="stat-card ${cls}"><span>${label}</span><strong>${value}</strong></div>`).join('');

  const order = { needs_review: 0, manually_excluded: 1, auto_placed: 2, auto_grouped: 3 };
  const filtered = changes.filter((item) => {
    const auto = automationLabel(item);
    const attention = Boolean(item.readiness?.missing_fields?.length || ['attention','emergency_attention'].includes(item.readiness?.status));
    const delta = item.mapping?.delta_status || '';
    if (state.changeFilter === 'exceptions' && auto !== 'needs_review') return false;
    if (state.changeFilter === 'updates' && !['new','updated','removed'].includes(delta)) return false;
    if (state.changeFilter === 'attention' && !attention) return false;
    if (state.changeFilter === 'auto' && !['auto_placed','auto_grouped','reference_only','reviewer_confirmed','manually_adjusted'].includes(auto)) return false;
    const haystack = JSON.stringify(item).toLowerCase();
    return !state.changeSearch || haystack.includes(state.changeSearch);
  }).sort((a,b) => (order[automationLabel(a)] ?? 9) - (order[automationLabel(b)] ?? 9));

  $('#changes-body').innerHTML = filtered.map((item) => {
    const c = item.change;
    const auto = automationLabel(item);
    const confidence = Math.round(Number(item.mapping?.confidence || 0) * 100);
    const missing = item.readiness?.missing_fields || [];
    const attention = missing.length ? missing.map((v) => v.replaceAll('_',' ')).join(', ') : (item.readiness?.attention_flags || []).join(', ') || 'None';
    const delta = item.mapping?.delta_status || 'current';
    return `<tr data-change="${escapeHtml(c.number)}"><td><button class="row-link" data-open-change="${escapeHtml(c.number)}">${escapeHtml(c.number)}</button></td><td>${escapeHtml(c.target_ci || '—')}</td><td>${escapeHtml(c.short_description)}</td><td>${statusChip(auto)}<br><small>${escapeHtml(item.mapping?.anchor || 'Provisional change row')}</small></td><td>${confidence}%</td><td>${escapeHtml(attention)}</td><td>${statusChip(delta)}</td></tr>`;
  }).join('') || `<tr><td colspan="7"><div class="empty-state"><h3>No records in this view</h3><p>${state.changeFilter === 'exceptions' ? 'No placement exceptions. Release changes are accounted for in the timeline or source references.' : 'Choose another filter or clear the search.'}</p></div></td></tr>`;

  $$('[data-open-change]').forEach((button) => button.onclick = () => openChange(button.dataset.openChange));
  $('#step2-next-note').textContent = counts.needs_review ? `${counts.needs_review} placement exception${counts.needs_review === 1 ? '' : 's'} need a quick decision. The current timeline already includes every release CHG.` : `All ${counts.total} release changes are represented in the working timeline.`;
  $('#continue-summary').textContent = counts.needs_review ? `Review ${counts.needs_review} exception${counts.needs_review === 1 ? '' : 's'} or continue` : 'Continue to automation summary';
  renderStep2Timeline();
}

function renderStep2Timeline() {
  const rows = state.run?.timelineRows || [];
  const changes = state.run?.changes || [];
  const byNumber = new Map(changes.map((item) => [item.change.number, item]));
  $('#step2-timeline-body').innerHTML = rows.map((row) => {
    const linked = (row.source_refs || []).map((ref) => byNumber.get(ref)).filter(Boolean);
    let status = 'profile';
    if (linked.some((i) => i.mapping?.review_required)) status = 'needs_review';
    else if (linked.some((i) => i.mapping?.delta_status === 'new')) status = 'new';
    else if (linked.some((i) => i.mapping?.delta_status === 'updated')) status = 'updated';
    else if (linked.some((i) => i.mapping?.representation === 'aggregate')) status = 'auto_grouped';
    else if (linked.length) status = 'auto_placed';
    return `<tr><td>${row.row_id}</td><td>${escapeHtml(row.start)}</td><td>${escapeHtml(row.finish)}</td><td>${escapeHtml(row.task_name)}</td><td>${escapeHtml(row.group || '—')}</td><td>${escapeHtml(row.predecessors || '—')}</td><td>${statusChip(status)}</td></tr>`;
  }).join('');
}

function openChange(number) {
  const item = state.run.changes.find((row) => row.change.number === number);
  if (!item) return;
  const c = item.change;
  const r = item.readiness;
  const m = item.mapping || {};
  const auto = automationLabel(item);
  const confidence = Math.round(Number(m.confidence || 0) * 100);
  const fields = ['implementation_plan','backout_plan','assignment_group','planned_start','planned_end','dependencies','approval'];
  const checklist = fields.map((field) => {
    const missing = (r.missing_fields || []).includes(field);
    const label = field.replaceAll('_',' ').replace(/\b\w/g, ch => ch.toUpperCase());
    return `<li class="${missing ? 'bad':'ok'}">${missing ? '!' : '✓'} ${escapeHtml(label)}${missing ? ' — attention flag only' : ''}</li>`;
  }).join('');
  const excluded = auto === 'manually_excluded';
  const reviewControls = excluded
    ? `<button class="button primary" data-review="accept">Restore to working draft</button>`
    : m.review_required
    ? `<label class="field"><span>Timeline placement</span><select id="change-placement">${placementOptions(m.anchor)}</select></label><div class="issue-actions"><button class="button primary" data-review="accept">Accept suggestion</button><button class="button secondary" data-review="map_existing">Save selected placement</button><button class="button secondary" data-review="needs_info">Needs more information</button><button class="button ghost" data-review="excluded">Exclude manually</button></div>`
    : `<details><summary>Adjust the automatic placement</summary><label class="field"><span>Timeline placement</span><select id="change-placement">${placementOptions(m.anchor)}</select></label><div class="issue-actions"><button class="button primary" data-review="map_existing">Save override</button><button class="button ghost" data-review="excluded">Exclude manually</button></div></details>`;
  openDrawer(number, `
    <div class="detail-section"><h3>Release membership</h3>${statusChip(excluded ? 'manually_excluded' : 'included')}<p>${excluded ? 'This release-member CHG was manually excluded. Its source remains recorded in the review evidence.' : 'This CHG is attached to the confirmed On-Cycle release and is represented in the working draft.'}</p></div>
    <div class="detail-section"><h3>Automatic result</h3>${statusChip(auto)}<div class="detail-grid"><div><span>Placement</span><strong>${escapeHtml(m.anchor || 'Provisional change row')}</strong></div><div><span>Confidence</span><strong>${confidence}%</strong></div><div><span>Representation</span><strong>${escapeHtml(m.representation || 'individual')}</strong></div><div><span>Rule</span><strong>${escapeHtml(m.rule_id || 'fallback')}</strong></div></div><p>${escapeHtml(m.reason || 'The app created a provisional row so the CHG remains visible in the draft.')}</p></div>
    <div class="detail-section"><h3>ServiceNow attention flags</h3><ul class="checklist">${checklist}</ul><p>These fields are shown for awareness. They do not automatically remove a CHG that is already in the confirmed release.</p></div>
    <div class="detail-section"><h3>Review decision</h3><label class="field"><span>Comment</span><textarea id="change-comment" rows="3">${escapeHtml(item.reviewer_comment || '')}</textarea></label>${reviewControls}</div>
  `, m.review_required ? 'Placement exception' : 'Automatic placement');
  $$('[data-review]').forEach((button) => button.onclick = () => saveChangeReview(number, button.dataset.review));
}

function placementOptions(selected) {
  const options = [
    ['GENERAL_RELEASE_CHANGE','Provisional release change row'],
    ['PROD_DB_CHANGE','PROD database changes'],
    ['RTST_DB_CHANGE','RTST database changes'],
    ['ARCHITECT_USER_HELP','Architect User Help Mode2'],
    ['ARCHITECT_TOOL_MODE2','Architect Tool Mode2'],
    ['PROD_DISTRIBUTED_MODE1','PROD Distributed Mode1 aggregate'],
    ['RTST_DISTRIBUTED_MODE1','RTST Distributed Mode1 aggregate'],
    ['F5_VALIDATION','F5 validation'],
    ['REFERENCE_ONLY','Reference only (no execution row)'],
    ['PROD_MAINFRAME_COBOL','PROD Mainframe COBOL aggregate'],
    ['RTST_MAINFRAME_COBOL','RTST Mainframe COBOL aggregate'],
    ['DATA_COPIES','Data Copies'],
    ['MAINFRAME_MAINTENANCE','Mainframe maintenance'],
    ['INFRASTRUCTURE_MAINTENANCE','Infrastructure maintenance'],
    ['ALL_ADDS','All Adds post-go-live row'],
    ['CONTROL_M_MFT','Control-M / MFT work'],
    ['EKS_WORK','EKS work'],
    ['MESSAGING_WORK','Messaging work']
  ];
  return options.map(([value,label]) => `<option value="${value}" ${value===selected?'selected':''}>${label}</option>`).join('');
}

async function saveChangeReview(number, decision) {
  try {
    const targetAnchor = decision === 'map_existing' ? ($('#change-placement')?.value || null) : null;
    const aggregateAnchors = new Set(['PROD_DISTRIBUTED_MODE1','RTST_DISTRIBUTED_MODE1','PROD_MAINFRAME_COBOL','RTST_MAINFRAME_COBOL','ALL_ADDS','CONTROL_M_MFT','EKS_WORK','MESSAGING_WORK','RTST_DB_CHANGE']);
    const representation = targetAnchor === 'REFERENCE_ONLY' ? 'reference_only' : targetAnchor === 'F5_VALIDATION' ? 'support' : targetAnchor ? (aggregateAnchors.has(targetAnchor) ? 'aggregate' : 'individual') : null;
    state.run = await api(`/api/runs/${state.run.run_id}/changes/${number}/review`, { method:'POST', body:JSON.stringify({ decision, comment: $('#change-comment').value, target_anchor: targetAnchor, representation }) });
    closeDrawer(); renderChanges(); toast('Review decision saved and the timeline was updated.', 'success');
  } catch (error) { toast(error.message, 'error'); }
}

async function goSummary(options = {}) {
  if (!state.run) return;
  state.summary = await api(`/api/runs/${state.run.run_id}/summary`);
  renderSummary();
  if (!options.preserveStep) setStep(3);
}

function renderSummary() {
  const s = state.summary;
  const headline = s.needs_review ? `Ready with ${s.needs_review} placement exception${s.needs_review === 1 ? '' : 's'}` : 'Automation complete';
  $('#build-summary').innerHTML = `<div class="summary-hero"><h3>${headline}</h3><p>All ${s.included} confirmed-release CHGs are represented in the working draft unless manually excluded.</p><div class="summary-breakdown"><div><span>Release changes</span><strong>${s.total_changes}</strong></div><div><span>Automatically placed</span><strong>${s.auto_placed || 0}</strong></div><div><span>Automatically grouped</span><strong>${s.auto_grouped || 0}</strong></div><div><span>Reference only</span><strong>${s.reference_only || 0}</strong></div><div><span>Placement review</span><strong>${s.needs_review || 0}</strong></div><div><span>Attention flags</span><strong>${s.attention_flags || 0}</strong></div><div><span>Manual exclusions</span><strong>${s.manually_excluded || 0}</strong></div><div><span>Timeline rows</span><strong>${s.final_row_count}</strong></div></div></div>`;
  $('#included-list').innerHTML = renderSummaryList(s.included_changes, true);
  $('#excluded-list').innerHTML = renderSummaryList(s.excluded_changes, false);
  $('#exclusion-ack-wrap').classList.toggle('hidden', !s.requires_acknowledgement);
  $('#exclusion-ack').checked = false;
  $('#build-timeline').disabled = !s.can_build;
  $('#build-timeline').textContent = s.needs_review ? `Continue with ${s.needs_review} exception${s.needs_review === 1 ? '' : 's'} flagged` : 'Continue to draft review';
}

function renderSummaryList(items, included) {
  if (!items?.length) return `<div class="empty-state"><p>${included ? 'No release changes were returned.' : 'No CHGs were manually excluded.'}</p></div>`;
  return items.map((item) => `<div class="list-item"><strong>${escapeHtml(item.changeNumber || item.number)} — ${escapeHtml(item.targetCI || 'No target CI')}</strong><span>${escapeHtml(item.summary)}</span><small>${escapeHtml(item.anchor || item.timelineAnchor || item.reason || '')} · ${escapeHtml(item.representation || '')}${item.confidence !== undefined ? ` · ${Math.round(Number(item.confidence) * 100)}% confidence` : ''}</small></div>`).join('');
}

async function buildTimeline() {
  const acknowledge = !state.summary.requires_acknowledgement || $('#exclusion-ack').checked;
  if (!acknowledge) { toast('Acknowledge the manually excluded CHGs before continuing.', 'error'); return; }
  const button = $('#build-timeline'); button.disabled = true; button.textContent = 'Preparing draft review…';
  try {
    state.run = await api(`/api/runs/${state.run.run_id}/build`, { method:'POST', body:JSON.stringify({ acknowledge_exclusions: acknowledge }) });
    renderReleaseContext(); renderDraft(); setStep(4);
  } catch (error) { toast(error.message, 'error'); }
  finally { button.disabled = false; button.textContent = 'Continue to draft review'; }
}

function renderDraft() {
  const rows = state.run.timelineRows || [], issues = state.run.issues || [];
  const blocking = issues.filter((i) => i.blocking && i.status === 'open').length;
  const warnings = issues.filter(isActionableWarning).length;
  const info = issues.filter((i) => i.severity === 'information').length;
  $('#draft-stats').innerHTML = [
    ['Timeline rows', rows.length, ''], ['Included changes', state.run.summary.included || 0, 'success'], ['Blocking issues', blocking, blocking ? 'danger' : 'success'], ['Warnings', warnings, warnings ? 'warning' : ''], ['Information', info, '']
  ].map(([label,value,cls]) => `<div class="stat-card ${cls}"><span>${label}</span><strong>${value}</strong></div>`).join('');
  renderTimeline(); renderIssues();
  $('#validation-message').textContent = blocking ? `${blocking} blocking issues must be resolved.` : warnings ? `${warnings} warning${warnings === 1 ? '' : 's'} need${warnings === 1 ? 's' : ''} review below.` : 'Draft is ready for validation.';
}

function isActionableWarning(issue) {
  return issue.severity === 'warning' && !issue.blocking && issue.status === 'open';
}

function issueRowKeys() { return new Set((state.run?.issues || []).filter((i) => i.status === 'open' && (i.blocking || isActionableWarning(i))).map((i) => i.row_key).filter(Boolean)); }

function renderTimeline() {
  const issues = issueRowKeys();
  const rows = (state.run?.timelineRows || []).filter((row) => {
    if (state.timelineFilter === 'issues' && !issues.has(row.row_key)) return false;
    if (state.timelineFilter === 'change' && !row.source_refs?.length) return false;
    const haystack = JSON.stringify(row).toLowerCase();
    return !state.timelineSearch || haystack.includes(state.timelineSearch);
  });
  $('#timeline-body').innerHTML = rows.map((row) => `<tr class="${issues.has(row.row_key) ? 'timeline-issue':''}"><td>${row.row_id}</td><td>${escapeHtml(row.start)}</td><td>${escapeHtml(row.finish)}</td><td>${row.duration_minutes} mins</td><td><button class="row-link" data-open-row="${escapeHtml(row.row_key)}">${escapeHtml(row.task_name)}</button></td><td>${escapeHtml(row.group || '—')}</td><td>${escapeHtml(row.predecessors || '—')}</td><td>${issues.has(row.row_key) ? statusChip('warning') : statusChip('ready')}</td></tr>`).join('');
  $$('[data-open-row]').forEach((button) => button.onclick = () => openTimelineRow(button.dataset.openRow));
}

function renderIssues() {
  const issues = (state.run?.issues || []).filter((issue) => {
    if (state.issueFilter === 'open') return issue.status === 'open' && (issue.blocking || isActionableWarning(issue));
    if (state.issueFilter === 'blocking') return issue.blocking;
    return issue.severity === state.issueFilter;
  });
  $('#issue-list').innerHTML = issues.map((issue) => {
    const detail = `<p>${escapeHtml(issue.description)}</p>${issue.recommended_action ? `<p class="issue-recommendation"><strong>Recommended action</strong>${escapeHtml(issue.recommended_action)}</p>` : ''}`;
    if (issue.severity === 'information' && !issue.blocking) {
      return `<details class="issue-item issue-context"><summary>${escapeHtml(issue.title)}</summary>${detail}</details>`;
    }
    const review = isActionableWarning(issue) ? `<div class="issue-actions"><button class="button secondary" type="button" data-ack-issue="${escapeHtml(issue.issue_id)}">Acknowledge</button></div>` : `<p class="issue-resolution">${issue.status === 'acknowledged' ? 'Acknowledged' : ''}${issue.resolution_comment ? ` · ${escapeHtml(issue.resolution_comment)}` : ''}</p>`;
    return `<div class="issue-item"><div>${statusChip(issue.severity)}</div><h4>${escapeHtml(issue.title)}</h4>${detail}${review}</div>`;
  }).join('') || `<div class="empty-state"><p>${state.issueFilter === 'open' ? 'No open issues need review. Informational context is available in its tab.' : 'No issues in this view.'}</p></div>`;
  $$('[data-ack-issue]').forEach((button) => {
    button.addEventListener('click', () => acknowledgeIssue(button.dataset.ackIssue, button));
  });
}

function openTimelineRow(rowKey) {
  const row = state.run.timelineRows.find((r) => r.row_key === rowKey);
  if (!row) return;
  const refs = row.source_refs?.length ? row.source_refs.join(', ') : 'Recurring profile row';
  openDrawer(row.task_name, `<div class="detail-section"><h3>Timeline placement</h3><div class="detail-grid"><div><span>Row ID</span><strong>${row.row_id}</strong></div><div><span>Section</span><strong>${escapeHtml(row.section || '—')}</strong></div><div><span>Source</span><strong>${escapeHtml(refs)}</strong></div><div><span>Revision</span><strong>${state.run.draft_revision}</strong></div></div></div><div class="detail-section"><h3>Edit draft row</h3><label class="field"><span>Task name</span><input id="edit-task-name" value="${escapeHtml(row.task_name)}"></label><div class="detail-grid"><label class="field"><span>Start</span><input id="edit-start" value="${escapeHtml(row.start)}"></label><label class="field"><span>Finish</span><input id="edit-finish" value="${escapeHtml(row.finish)}"></label><label class="field"><span>Duration minutes</span><input id="edit-duration" type="number" min="0" value="${row.duration_minutes}"></label><label class="field"><span>Group</span><input id="edit-group" value="${escapeHtml(row.group || '')}"></label></div><label class="field"><span>Predecessor</span><input id="edit-pred" value="${escapeHtml(row.predecessors || '')}"></label><label class="field"><span>Notes</span><textarea id="edit-notes" rows="4">${escapeHtml(row.notes || '')}</textarea></label><label class="field"><span>Reason for change</span><textarea id="edit-reason" rows="2" placeholder="Required for the review record"></textarea></label><button id="save-row-edit" class="button primary">Save as new revision</button></div>`, 'Timeline row');
  $('#save-row-edit').onclick = () => saveRowEdit(row);
}

async function saveRowEdit(row) {
  try {
    state.run = await api(`/api/runs/${state.run.run_id}/rows/${encodeURIComponent(row.row_key)}`, { method:'PATCH', body:JSON.stringify({ expected_revision: state.run.draft_revision, changes:{ task_name: $('#edit-task-name').value, start: $('#edit-start').value, finish: $('#edit-finish').value, duration_minutes: Number($('#edit-duration').value), group: $('#edit-group').value, predecessors: $('#edit-pred').value, notes: $('#edit-notes').value }, reason: $('#edit-reason').value }) });
    closeDrawer(); renderDraft(); toast('Draft revision updated.', 'success');
  } catch (error) { toast(error.message, 'error'); }
}

async function acknowledgeIssue(issueId, button) {
  const issue = (state.run?.issues || []).find((item) => item.issue_id === issueId);
  if (!issue || !isActionableWarning(issue)) return;
  button.disabled = true;
  button.textContent = 'Saving review…';
  try {
    state.run = await api(`/api/runs/${state.run.run_id}/issues/${encodeURIComponent(issueId)}/acknowledge`, { method:'POST', body:JSON.stringify({}) });
    renderDraft(); toast('Warning acknowledged.', 'success');
  } catch (error) {
    toast(error.message, 'error');
  } finally {
    button.disabled = false;
    button.textContent = 'Acknowledge';
  }
}

async function validateAndFinalize() {
  const button = $('#validate-final'); button.disabled = true; button.textContent = 'Validating final draft…';
  try {
    const validation = await api(`/api/runs/${state.run.run_id}/validate`, { method:'POST' });
    state.run = await api(`/api/runs/${state.run.run_id}`);
    renderDraft();
    if (!validation.valid) {
      toast(`Final validation found ${validation.blockingIssues} blocking issues and ${validation.warningsToAcknowledge} warnings.`, 'error');
      return;
    }
    state.finalArtifact = await api(`/api/runs/${state.run.run_id}/finalize`, { method:'POST' });
    state.run = await api(`/api/runs/${state.run.run_id}`);
    if (state.refreshTimer) { clearInterval(state.refreshTimer); state.refreshTimer = null; }
    renderFinal(); setStep(5); toast('Final timeline created.', 'success');
  } catch (error) { toast(error.message, 'error'); }
  finally { button.disabled = false; button.textContent = 'Validate final draft'; }
}

function renderFinal() {
  const s = state.run.summary || {};
  const mode = sourceModeFromRun();
  const sourceLabel = mode === 'historical_week' ? 'Historical week' : (mode === 'recent_releases' ? `Recent release · ${state.run.release_number}` : state.run.release_number);
  $('#final-summary').innerHTML = `<div class="detail-grid"><div><span>Source</span><strong>${escapeHtml(sourceLabel)}</strong></div><div><span>Saturday</span><strong>${escapeHtml(formatDate(state.run.weekend_date))}</strong></div><div><span>Timeline rows</span><strong>${s.final_row_count || state.run.timelineRows.length}</strong></div><div><span>Included changes</span><strong>${s.included || 0}</strong></div><div><span>Revision</span><strong>${state.run.draft_revision}</strong></div><div><span>Status</span><strong>Final</strong></div></div>`;
}

async function loadHistory() {
  try {
    const search = encodeURIComponent($('#history-search').value || '');
    const status = encodeURIComponent($('#history-status').value || '');
    const rows = await api(`/api/history?search=${search}&status=${status}`);
    $('#history-body').innerHTML = rows.map((item) => `<tr><td>${escapeHtml(formatDate(item.weekend_date))}</td><td>${escapeHtml(item.release_number)}</td><td>${statusChip(item.artifact_status)}</td><td>${item.revision_number}</td><td>${escapeHtml(item.profile_name)}</td><td>${escapeHtml(item.finalized_by || item.created_by)}</td><td><button class="button secondary" data-download-artifact="${escapeHtml(item.artifact_id)}">Download Excel</button> <button class="button ghost" data-view-artifact="${escapeHtml(item.artifact_id)}">View details</button> ${item.artifact_status === 'final' ? `<button class="button ghost" data-correct-artifact="${escapeHtml(item.artifact_id)}">Create correction</button>`:''}</td></tr>`).join('');
    $('#history-empty').classList.toggle('hidden', rows.length > 0);
    $$('[data-download-artifact]').forEach((button) => button.onclick = () => window.location.href = `/api/history/${button.dataset.downloadArtifact}/download`);
    $$('[data-view-artifact]').forEach((button) => button.onclick = () => openHistoryDetail(button.dataset.viewArtifact));
    $$('[data-correct-artifact]').forEach((button) => button.onclick = () => createCorrection(button.dataset.correctArtifact));
  } catch (error) { toast(error.message, 'error'); }
}


async function openHistoryDetail(artifactId) {
  try {
    const [artifact, revisions, record] = await Promise.all([
      api(`/api/history/${artifactId}`),
      api(`/api/history/${artifactId}/revisions`),
      api(`/api/history/${artifactId}/review-record`)
    ]);
    const issueCount = record.issues?.length || 0;
    openDrawer(`${artifact.release_number} — ${formatDate(artifact.weekend_date)}`, `<div class="detail-section"><h3>Timeline summary</h3><div class="detail-grid"><div><span>Status</span><strong>${escapeHtml(artifact.artifact_status)}</strong></div><div><span>Revision</span><strong>${artifact.revision_number}</strong></div><div><span>Draft revision</span><strong>${artifact.source_draft_revision || record.sourceDraftRevision || '—'}</strong></div><div><span>Profile</span><strong>${escapeHtml(artifact.profile_name)}</strong></div><div><span>File size</span><strong>${Math.round(artifact.file_size/1024)} KB</strong></div><div><span>Finalized by</span><strong>${escapeHtml(artifact.finalized_by || artifact.created_by)}</strong></div><div><span>Finalized at</span><strong>${escapeHtml(formatDateTime(artifact.finalized_at || artifact.created_at))}</strong></div></div></div><div class="detail-section"><h3>Integrity</h3><p><code>${escapeHtml(artifact.sha256)}</code></p><p class="muted">${escapeHtml(artifact.integrity_algorithm || 'sha256')}</p></div><div class="detail-section"><h3>Review record</h3><p>${issueCount} recorded issues · ${record.edits?.length || 0} audited row edits</p></div><div class="detail-section"><h3>Revision history</h3>${revisions.map((r) => `<div class="list-item"><strong>Revision ${r.revision_number} — ${escapeHtml(r.artifact_status)}</strong><small>${escapeHtml(r.file_name)}</small></div>`).join('')}</div><div class="detail-section"><button class="button primary" data-drawer-download-artifact="${escapeHtml(artifactId)}">Download this version</button></div>`, 'Previous timeline');
    const downloadButton = $('[data-drawer-download-artifact]');
    if (downloadButton) downloadButton.addEventListener('click', () => { window.location.href = `/api/history/${artifactId}/download`; });
  } catch (error) { toast(error.message, 'error'); }
}

async function createCorrection(artifactId) {
  if (!confirm('Create a corrected draft revision from this final timeline?')) return;
  try {
    state.run = await api(`/api/history/${artifactId}/create-correction`, { method:'POST' });
    const correctedMode = sourceModeFromRun(state.run);
    setSourceMode(correctedMode);
    if (correctedMode === 'historical_week') {
      state.weekInspection = { release: state.run.release, weekendDate: state.run.weekend_date, changeCount: state.run.changes.length, intakeWindow: state.run.release?.raw?.window || {} };
    } else if (correctedMode === 'recent_releases') {
      state.recentReleaseInspection = { release: state.run.release, weekendDate: state.run.weekend_date, changeCount: state.run.changes.length };
      state.selectedRecentRelease = state.run.release_number;
    } else {
      state.releaseInspection = { release: state.run.release, weekendDate: state.run.weekend_date, changeCount: state.run.changes.length };
    }
    renderReleaseContext(); renderDraft(); showView('build'); setStep(4); toast('Corrected draft created.', 'success');
  } catch (error) { toast(error.message, 'error'); }
}

function openDrawer(title, content, eyebrow = 'Details') {
  $('#drawer-title').textContent = title;
  $('#drawer-eyebrow').textContent = eyebrow;
  $('#drawer-content').innerHTML = content;
  $('#drawer-backdrop').classList.remove('hidden');
  $('#detail-drawer').classList.add('open');
  $('#detail-drawer').setAttribute('aria-hidden', 'false');
}

function closeDrawer() {
  $('#drawer-backdrop').classList.add('hidden');
  $('#detail-drawer').classList.remove('open');
  $('#detail-drawer').setAttribute('aria-hidden', 'true');
}

function debounce(fn, delay) { let timer; return (...args) => { clearTimeout(timer); timer = setTimeout(() => fn(...args), delay); }; }

document.addEventListener('DOMContentLoaded', initialize);
