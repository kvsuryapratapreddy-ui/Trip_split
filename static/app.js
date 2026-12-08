/* =========================================================================
 * TripSplit Interactive SPA Frontend
 * Real-time SSE sync, Multi-Stop Route & Map, Smart Expense Splits,
 * Late-Joiner / Early-Leaver Rules, Charts & Minimised Debt Settlement
 * ========================================================================= */

const TRAVEL_MODES = [
  { value: 'car', label: 'Car / Cab', icon: '🚗', color: '#4f46e5' },
  { value: 'train', label: 'Train', icon: '🚆', color: '#0284c7' },
  { value: 'bus', label: 'Bus', icon: '🚌', color: '#d97706' },
  { value: 'flight', label: 'Flight', icon: '✈️', color: '#7c3aed' },
  { value: 'bike', label: 'Bike / Scooter', icon: '🛵', color: '#059669' },
  { value: 'walking', label: 'Walking', icon: '🚶', color: '#64748b' },
];

const CATEGORIES = [
  { value: 'stay', label: 'Stay', icon: '🏨', color: '#4f46e5' },
  { value: 'food', label: 'Food', icon: '🍽️', color: '#f59e0b' },
  { value: 'transport', label: 'Transport', icon: '🚆', color: '#0ea5e9' },
  { value: 'activities', label: 'Activities', icon: '🎟️', color: '#10b981' },
  { value: 'shopping', label: 'Shopping', icon: '🛍️', color: '#ec4899' },
  { value: 'other', label: 'Other', icon: '🧾', color: '#64748b' },
];

const state = {
  tripData: null,
  currentMemberId: null,
  activeTab: 'route',
  eventSource: null,
  map: null,
  charts: {},
};

// -------------------------------------------------------------------------
// Utilities
// -------------------------------------------------------------------------
function esc(str) {
  if (str === null || str === undefined) return '';
  return String(str)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function fmtMoney(amount, symbol = null) {
  const sym = symbol ?? state.tripData?.trip?.currency_symbol ?? '₹';
  const num = Number(amount || 0);
  return `${sym}${num.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function showToast(message, type = 'info') {
  const container = document.getElementById('toast-container');
  const el = document.createElement('div');
  el.className = `toast ${type}`;
  el.textContent = message;
  container.appendChild(el);
  setTimeout(() => {
    el.style.opacity = '0';
    el.style.transition = 'opacity 0.25s ease';
    setTimeout(() => el.remove(), 260);
  }, 3400);
}

async function api(url, options = {}) {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
    ...options,
  });
  let data = null;
  try {
    data = await res.json();
  } catch (_) {}
  if (!res.ok) {
    const detail = data?.detail || `Request failed (${res.status})`;
    const err = new Error(detail);
    err.status = res.status;
    throw err;
  }
  return data;
}

function getCurrentMember() {
  if (!state.tripData) return null;
  return state.tripData.members.find(m => m.id === state.currentMemberId) || state.tripData.members[0] || null;
}

function isCurrentUserAdmin() {
  return getCurrentMember()?.role === 'admin';
}

function isMemberEligible(member, expenseDate) {
  if (!expenseDate) return true;
  const expDay = expenseDate.slice(0, 10);
  const joinDay = (member.joined_at || '').slice(0, 10);
  if (joinDay && expDay < joinDay) return false;
  if (member.left_at) {
    const leftDay = member.left_at.slice(0, 10);
    if (expDay > leftDay) return false;
  }
  return true;
}

function modeMeta(mode) {
  return TRAVEL_MODES.find(m => m.value === mode) || TRAVEL_MODES[0];
}

function catMeta(cat) {
  return CATEGORIES.find(c => c.value === cat) || CATEGORIES[CATEGORIES.length - 1];
}

// -------------------------------------------------------------------------
// Navigation & Initialization
// -------------------------------------------------------------------------
async function init() {
  const path = window.location.pathname;
  if (path.startsWith('/join/')) {
    const code = decodeURIComponent(path.replace('/join/', '').trim());
    if (code) {
      await loadLobby();
      document.getElementById('lobby-join-code').value = code.toUpperCase();
      document.getElementById('lobby-join-name').focus();
      showToast(`Enter your name to join trip ${code.toUpperCase()}`, 'info');
      return;
    }
  }
  if (path.startsWith('/trip/')) {
    const id = parseInt(path.replace('/trip/', ''), 10);
    if (!Number.isNaN(id)) {
      await openTrip(id);
      return;
    }
  }
  await loadLobby();
}

function goHome() {
  disconnectSSE();
  state.tripData = null;
  window.history.pushState({}, '', '/');
  document.getElementById('trip-view').classList.add('hidden');
  document.getElementById('header-trip-controls').classList.add('hidden');
  document.getElementById('lobby-view').classList.remove('hidden');
  loadLobby();
}

async function loadLobby() {
  const listEl = document.getElementById('lobby-trips-list');
  listEl.innerHTML = `<div class="text-sm text-slate-400 py-6 text-center">Loading trips...</div>`;
  try {
    const trips = await api('/api/trips');
    if (!trips.length) {
      listEl.innerHTML = `<div class="text-sm text-slate-500 py-8 text-center">No trips yet. Create one or reset the demo!</div>`;
      return;
    }
    listEl.innerHTML = trips.map(t => `
      <div onclick="openTrip(${t.id})" class="cursor-pointer p-4 rounded-xl border border-slate-200 hover:border-indigo-300 hover:bg-indigo-50/30 transition flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <div class="flex items-center gap-2">
            <span class="font-bold text-slate-900">${esc(t.name)}</span>
            ${t.is_demo ? '<span class="px-2 py-0.5 text-[11px] font-bold rounded-full bg-indigo-100 text-indigo-700">Demo</span>' : ''}
            <span class="px-2 py-0.5 text-[11px] font-semibold rounded-full ${t.status === 'closed' ? 'bg-slate-200 text-slate-700' : 'bg-emerald-100 text-emerald-700'}">
              ${t.status === 'closed' ? 'Closed' : 'Active'}
            </span>
          </div>
          <div class="text-xs text-slate-500 mt-1">
            ${esc(t.origin)} → ${esc(t.destination)} • ${esc(t.start_date)} to ${esc(t.end_date)} • Code: <span class="font-mono font-semibold text-slate-700">${esc(t.join_code)}</span>
          </div>
        </div>
        <div class="flex items-center gap-4 text-xs font-semibold text-slate-600 shrink-0">
          <span>${t.stop_count} stops</span>
          <span>${t.member_count} members</span>
          <span class="text-slate-900 font-bold">${fmtMoney(t.total_spend, t.currency_symbol)}</span>
        </div>
      </div>
    `).join('');
  } catch (err) {
    listEl.innerHTML = `<div class="text-sm text-red-600 py-4">${esc(err.message)}</div>`;
  }
}

async function openDemoTrip() {
  try {
    const data = await api('/api/trips/by-code/RAJ2026');
    await openTrip(data.trip.id);
  } catch (err) {
    await resetDemo();
  }
}

async function resetDemo() {
  try {
    const data = await api('/api/demo/reset', { method: 'POST' });
    showToast('Rajasthan Trip demo restored!', 'success');
    await openTrip(data.trip.id);
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function openTrip(tripId, preferredMemberId = null) {
  document.getElementById('lobby-view').classList.add('hidden');
  document.getElementById('global-loading').classList.remove('hidden');
  try {
    const data = await api(`/api/trips/${tripId}`);
    state.tripData = data;

    // Restore or select acting member
    const savedId = preferredMemberId || parseInt(localStorage.getItem(`tripsplit_member_${tripId}`) || '0', 10);
    const validMember = data.members.find(m => m.id === savedId) || data.members[0];
    state.currentMemberId = validMember ? validMember.id : null;
    if (state.currentMemberId) {
      localStorage.setItem(`tripsplit_member_${tripId}`, String(state.currentMemberId));
    }

    window.history.pushState({}, '', `/trip/${tripId}`);
    document.getElementById('global-loading').classList.add('hidden');
    document.getElementById('trip-view').classList.remove('hidden');
    document.getElementById('header-trip-controls').classList.remove('hidden');

    renderAll();
    connectSSE(tripId);
  } catch (err) {
    document.getElementById('global-loading').classList.add('hidden');
    showToast(err.message, 'error');
    goHome();
  }
}

async function refreshTripSilent() {
  if (!state.tripData) return;
  try {
    const fresh = await api(`/api/trips/${state.tripData.trip.id}`);
    state.tripData = fresh;
    if (!fresh.members.some(m => m.id === state.currentMemberId) && fresh.members.length) {
      state.currentMemberId = fresh.members[0].id;
    }
    renderAll();
  } catch (_) {}
}

// -------------------------------------------------------------------------
// Real-Time Sync (Server-Sent Events)
// -------------------------------------------------------------------------
function connectSSE(tripId) {
  disconnectSSE();
  const dot = document.getElementById('live-sync-dot');
  const txt = document.getElementById('live-sync-text');

  try {
    const es = new EventSource(`/api/trips/${tripId}/events`);
    state.eventSource = es;

    es.onopen = () => {
      dot.classList.remove('offline');
      txt.textContent = 'Live Sync';
    };

    es.onmessage = (event) => {
      try {
        const msg = JSON.parse(event.data);
        if (msg.type === 'trip_updated') {
          refreshTripSilent();
        }
      } catch (_) {}
    };

    es.onerror = () => {
      dot.classList.add('offline');
      txt.textContent = 'Reconnecting...';
    };
  } catch (_) {
    dot.classList.add('offline');
    txt.textContent = 'Manual Sync';
  }
}

function disconnectSSE() {
  if (state.eventSource) {
    state.eventSource.close();
    state.eventSource = null;
  }
}

// -------------------------------------------------------------------------
// Rendering — Header, Tabs & KPIs
// -------------------------------------------------------------------------
function renderAll() {
  if (!state.tripData) return;
  renderHeaderAndKPIs();
  renderRouteTab();
  renderExpenses();
  renderMembersTab();
  renderSettlementTab();
}

function renderHeaderAndKPIs() {
  const { trip, members, stops, balances, analytics } = state.tripData;

  // Acting member selector
  const select = document.getElementById('active-member-select');
  select.innerHTML = members.map(m => `
    <option value="${m.id}" ${m.id === state.currentMemberId ? 'selected' : ''}>
      ${esc(m.name)} (${m.role === 'admin' ? 'Admin' : 'Member'})${!m.is_active ? ' • Left' : ''}
    </option>
  `).join('');

  document.getElementById('trip-title').textContent = trip.name;
  const badge = document.getElementById('trip-status-badge');
  if (trip.status === 'closed') {
    badge.textContent = 'Closed & Finalized';
    badge.className = 'px-2.5 py-0.5 rounded-full text-xs font-bold bg-slate-200 text-slate-700';
  } else {
    badge.textContent = 'Active Trip';
    badge.className = 'px-2.5 py-0.5 rounded-full text-xs font-bold bg-emerald-100 text-emerald-700';
  }

  document.getElementById('trip-code-pill').textContent = `Code: ${trip.join_code}`;
  document.getElementById('trip-subtitle').innerHTML = `
    <span>📍 ${esc(trip.origin)} → ${esc(trip.destination)}</span>
    <span>•</span>
    <span>📅 ${esc(trip.start_date)} to ${esc(trip.end_date)}</span>
    <span>•</span>
    <span>💱 ${esc(trip.base_currency)} (${esc(trip.currency_symbol)})</span>
  `;

  // Admin close/reopen toggle
  const toggleBtn = document.getElementById('btn-toggle-trip-status');
  if (isCurrentUserAdmin()) {
    toggleBtn.classList.remove('hidden');
    toggleBtn.textContent = trip.status === 'closed' ? 'Reopen Trip' : 'Close & Settle Trip';
    toggleBtn.className = trip.status === 'closed' ? 'btn btn-secondary btn-sm' : 'btn btn-success btn-sm';
  } else {
    toggleBtn.classList.add('hidden');
  }

  // Disable add-expense buttons when closed
  const isClosed = trip.status === 'closed';
  document.getElementById('btn-add-expense-top').disabled = isClosed;
  document.getElementById('btn-add-expense-tab').disabled = isClosed;

  // KPIs
  document.getElementById('kpi-total').textContent = fmtMoney(analytics.total);
  document.getElementById('kpi-avg').textContent = fmtMoney(analytics.avg_per_person);
  document.getElementById('kpi-stops').textContent = `${stops.length} stops`;

  const myBal = balances.find(b => b.member_id === state.currentMemberId);
  const myBalEl = document.getElementById('kpi-my-balance');
  if (myBal) {
    if (myBal.net_minor > 0) {
      myBalEl.textContent = `+${fmtMoney(myBal.net)} (Owed)`;
      myBalEl.className = 'text-lg font-extrabold text-emerald-600 mt-0.5';
    } else if (myBal.net_minor < 0) {
      myBalEl.textContent = `-${fmtMoney(Math.abs(myBal.net))} (Owes)`;
      myBalEl.className = 'text-lg font-extrabold text-rose-600 mt-0.5';
    } else {
      myBalEl.textContent = `${fmtMoney(0)} (Settled)`;
      myBalEl.className = 'text-lg font-extrabold text-slate-600 mt-0.5';
    }
  }
}

function onSwitchMember(val) {
  state.currentMemberId = parseInt(val, 10);
  if (state.tripData) {
    localStorage.setItem(`tripsplit_member_${state.tripData.trip.id}`, String(state.currentMemberId));
  }
  renderAll();
  const m = getCurrentMember();
  if (m) showToast(`Switched view to ${m.name} (${m.role})`, 'info');
}

function switchTab(tabName) {
  state.activeTab = tabName;
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.tab === tabName);
  });
  document.querySelectorAll('.tab-panel').forEach(panel => {
    panel.classList.toggle('hidden', panel.id !== `tab-${tabName}`);
  });
  if (tabName === 'route' && state.map) {
    setTimeout(() => state.map.invalidateSize(), 120);
  }
  if (tabName === 'settlement') {
    renderCharts();
  }
}

// -------------------------------------------------------------------------
// TAB 1: Route Timeline & Interactive Leaflet Map
// -------------------------------------------------------------------------
function renderRouteTab() {
  const { stops } = state.tripData;
  const timeline = document.getElementById('route-timeline');

  if (!stops.length) {
    timeline.innerHTML = `<div class="text-sm text-slate-500 py-8 text-center">No stops planned yet. Add your first stop!</div>`;
    return;
  }

  let html = '';
  stops.forEach((stop, idx) => {
    const isOrigin = idx === 0;
    const isDest = idx === stops.length - 1;
    const roleTag = isOrigin
      ? '<span class="px-2 py-0.5 rounded-md bg-emerald-100 text-emerald-700 text-[11px] font-bold">Origin</span>'
      : isDest
      ? '<span class="px-2 py-0.5 rounded-md bg-indigo-100 text-indigo-700 text-[11px] font-bold">Destination</span>'
      : `<span class="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[11px] font-bold">Stop #${idx + 1}</span>`;

    // Leg connector before stops[idx] (when idx > 0)
    if (idx > 0) {
      const m = modeMeta(stop.travel_mode_from_prev || 'car');
      const est = stop.leg_estimate;
      html += `
        <div class="route-connector flex flex-wrap items-center justify-between gap-2">
          <div class="flex flex-wrap items-center gap-2">
            <span class="text-xs font-semibold text-slate-500">Travel mode:</span>
            <select onchange="changeLegMode(${stop.id}, this.value, ${stop.version})"
              class="text-xs font-semibold px-2.5 py-1 rounded-lg border border-slate-200 bg-white text-slate-800 cursor-pointer hover:border-indigo-400">
              ${TRAVEL_MODES.map(tm => `<option value="${tm.value}" ${tm.value === (stop.travel_mode_from_prev || 'car') ? 'selected' : ''}>${tm.icon} ${tm.label}</option>`).join('')}
            </select>
            ${est ? `<span class="text-xs text-slate-500 bg-slate-100 px-2 py-0.5 rounded-md">~${est.distance_km} km • Est. ${est.estimated_duration}</span>` : ''}
          </div>
          <button onclick="openStopModal(null, ${idx})" class="text-xs font-semibold text-indigo-600 hover:text-indigo-800 hover:bg-indigo-50 px-2.5 py-1 rounded-lg transition">
            + Insert Stop Here
          </button>
        </div>
      `;
    }

    html += `
      <div class="p-4 rounded-xl border border-slate-200 bg-white hover:border-slate-300 transition flex flex-col sm:flex-row sm:items-start justify-between gap-3">
        <div class="flex items-start gap-3">
          <div class="w-8 h-8 rounded-full flex items-center justify-center font-bold text-xs shrink-0 ${isOrigin ? 'bg-emerald-600 text-white' : isDest ? 'bg-indigo-600 text-white' : 'bg-slate-800 text-white'}">
            ${idx + 1}
          </div>
          <div>
            <div class="flex flex-wrap items-center gap-2">
              <span class="font-bold text-slate-900 text-base">${esc(stop.name)}</span>
              ${roleTag}
              ${stop.duration_hours ? `<span class="text-xs text-slate-500">⏱ ${stop.duration_hours}h stay</span>` : ''}
            </div>
            <div class="text-xs text-slate-500 mt-1 flex flex-wrap gap-x-3 gap-y-0.5">
              ${stop.arrival_at ? `<span>Arr: ${esc(stop.arrival_at.replace('T', ' '))}</span>` : ''}
              ${stop.departure_at ? `<span>Dep: ${esc(stop.departure_at.replace('T', ' '))}</span>` : ''}
            </div>
            ${stop.notes ? `<p class="text-xs text-slate-600 mt-1.5 bg-slate-50 px-2.5 py-1.5 rounded-lg border border-slate-100">${esc(stop.notes)}</p>` : ''}
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-1.5 shrink-0 no-print">
          <button onclick="openSuggestionsModal('${esc(stop.name)}')" class="btn btn-secondary btn-sm" title="Places to visit & local food">
            Local Guide
          </button>
          ${idx > 0 ? `<button onclick="moveStop(${idx}, -1)" class="btn btn-secondary btn-sm" title="Move up">↑</button>` : ''}
          ${idx < stops.length - 1 ? `<button onclick="moveStop(${idx}, 1)" class="btn btn-secondary btn-sm" title="Move down">↓</button>` : ''}
          <button onclick="openStopModal(${stop.id})" class="btn btn-secondary btn-sm">Edit</button>
          ${stops.length > 2 ? `<button onclick="deleteStop(${stop.id}, '${esc(stop.name)}')" class="btn btn-danger btn-sm">✕</button>` : ''}
        </div>
      </div>
    `;
  });

  timeline.innerHTML = html;
  renderMap();
}

function renderMap() {
  const mapEl = document.getElementById('route-map');
  if (!mapEl || typeof L === 'undefined') {
    if (mapEl) mapEl.innerHTML = '<div class="h-full flex items-center justify-center text-xs text-slate-500">Map preview unavailable offline — route timeline works normally.</div>';
    return;
  }

  const stops = state.tripData.stops.filter(s => s.lat !== null && s.lng !== null);
  if (state.map) {
    state.map.remove();
    state.map = null;
  }

  if (!stops.length) {
    mapEl.innerHTML = '<div class="h-full flex items-center justify-center text-xs text-slate-500">Add recognized city names or coordinates to view the route map.</div>';
    return;
  }

  state.map = L.map('route-map', { scrollWheelZoom: false });
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    attribution: '&copy; OpenStreetMap contributors',
    maxZoom: 18,
  }).addTo(state.map);

  const bounds = [];
  stops.forEach((s, i) => {
    const pos = [s.lat, s.lng];
    bounds.push(pos);
    const icon = L.divIcon({
      className: 'custom-map-pin',
      html: `<div style="background:#4f46e5;color:#fff;width:26px;height:26px;border-radius:999px;display:flex;align-items:center;justify-content:center;font-weight:700;font-size:12px;border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,0.3);">${i + 1}</div>`,
      iconSize: [26, 26],
      iconAnchor: [13, 13],
    });
    L.marker(pos, { icon })
      .addTo(state.map)
      .bindPopup(`<strong>${i + 1}. ${esc(s.name)}</strong><br/>${esc(s.notes || '')}`);

    if (i > 0) {
      const prev = stops[i - 1];
      const m = modeMeta(s.travel_mode_from_prev || 'car');
      L.polyline([[prev.lat, prev.lng], pos], {
        color: m.color,
        weight: 4,
        dashArray: s.travel_mode_from_prev === 'flight' ? '8, 8' : null,
        opacity: 0.85,
      }).addTo(state.map).bindTooltip(`${m.icon} ${m.label}`);
    }
  });

  if (bounds.length === 1) {
    state.map.setView(bounds[0], 10);
  } else {
    state.map.fitBounds(bounds, { padding: [35, 35] });
  }
}

async function changeLegMode(stopId, newMode, version) {
  try {
    const data = await api(`/api/trips/${state.tripData.trip.id}/stops/${stopId}`, {
      method: 'PATCH',
      body: JSON.stringify({
        travel_mode_from_prev: newMode,
        expected_version: version,
        actor_member_id: state.currentMemberId,
      }),
    });
    state.tripData = data;
    renderAll();
    showToast(`Travel mode updated to ${modeMeta(newMode).label}`, 'success');
  } catch (err) {
    showToast(err.message, 'error');
    if (err.status === 409) await refreshTripSilent();
  }
}

async function moveStop(index, delta) {
  const ids = state.tripData.stops.map(s => s.id);
  const target = index + delta;
  if (target < 0 || target >= ids.length) return;
  [ids[index], ids[target]] = [ids[target], ids[index]];
  try {
    const data = await api(`/api/trips/${state.tripData.trip.id}/stops/reorder`, {
      method: 'POST',
      body: JSON.stringify({
        stop_ids: ids,
        actor_member_id: state.currentMemberId,
        expected_trip_version: state.tripData.trip.version,
      }),
    });
    state.tripData = data;
    renderAll();
    showToast('Route order updated for everyone!', 'success');
  } catch (err) {
    showToast(err.message, 'error');
    if (err.status === 409) await refreshTripSilent();
  }
}

async function deleteStop(stopId, stopName) {
  if (!confirm(`Remove "${stopName}" from the trip route?`)) return;
  try {
    const data = await api(`/api/trips/${state.tripData.trip.id}/stops/${stopId}?actor_member_id=${state.currentMemberId}`, {
      method: 'DELETE',
    });
    state.tripData = data;
    renderAll();
    showToast(`Removed ${stopName} from route`, 'info');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// -------------------------------------------------------------------------
// TAB 2: Expenses List
// -------------------------------------------------------------------------
function renderExpenses() {
  const listEl = document.getElementById('expenses-list');
  const filter = document.getElementById('expense-category-filter')?.value || 'all';
  const isClosed = state.tripData.trip.status === 'closed';

  let expenses = state.tripData.expenses;
  if (filter === 'fixed') {
    expenses = expenses.filter(e => e.is_fixed_cost);
  } else if (filter !== 'all') {
    expenses = expenses.filter(e => e.category === filter);
  }

  if (!expenses.length) {
    listEl.innerHTML = `
      <div class="text-center py-10 bg-slate-50 rounded-xl border border-dashed border-slate-200">
        <p class="text-sm font-semibold text-slate-600">No expenses found</p>
        <p class="text-xs text-slate-400 mt-1">Log hotel bookings, meals, or transport to track live balances.</p>
      </div>
    `;
    return;
  }

  listEl.innerHTML = expenses.map(e => {
    const cm = catMeta(e.category);
    return `
      <div class="p-4 rounded-xl border border-slate-200 bg-white hover:border-slate-300 transition">
        <div class="flex flex-col sm:flex-row sm:items-start justify-between gap-2">
          <div class="flex items-start gap-3">
            <div class="w-10 h-10 rounded-xl bg-slate-100 flex items-center justify-center text-lg shrink-0">${cm.icon}</div>
            <div>
              <div class="flex flex-wrap items-center gap-2">
                <span class="font-bold text-slate-900">${esc(e.title)}</span>
                <span class="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[11px] font-semibold">${cm.label}</span>
                ${e.is_fixed_cost ? '<span class="px-2 py-0.5 rounded-md bg-amber-100 text-amber-800 text-[11px] font-bold">Fixed Upfront</span>' : ''}
                <span class="px-2 py-0.5 rounded-md bg-indigo-50 text-indigo-700 text-[11px] font-semibold">${e.split_type === 'equal' ? 'Equal Split' : 'Exact Split'}</span>
              </div>
              <div class="text-xs text-slate-500 mt-1">
                Paid by <strong class="text-slate-700">${esc(e.paid_by_name)}</strong> on ${esc(e.expense_date)}
                ${e.notes ? ` • ${esc(e.notes)}` : ''}
              </div>
              <div class="flex flex-wrap gap-1.5 mt-2">
                ${e.splits.map(s => `
                  <span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-medium ${s.admin_override ? 'bg-amber-50 text-amber-800 border border-amber-200' : 'bg-slate-100 text-slate-700'}">
                    ${esc(s.member_name)}: <strong>${fmtMoney(s.share)}</strong>${s.admin_override ? ' (Admin override)' : ''}
                  </span>
                `).join('')}
              </div>
            </div>
          </div>

          <div class="flex sm:flex-col items-center sm:items-end justify-between gap-2 shrink-0">
            <div class="text-lg font-extrabold text-slate-900">${fmtMoney(e.amount)}</div>
            ${!isClosed ? `
              <div class="flex items-center gap-1.5 no-print">
                <button onclick="openExpenseModal(${e.id})" class="btn btn-secondary btn-sm">Edit</button>
                <button onclick="deleteExpense(${e.id}, '${esc(e.title)}')" class="btn btn-danger btn-sm">Delete</button>
              </div>
            ` : ''}
          </div>
        </div>
      </div>
    `;
  }).join('');
}

async function deleteExpense(expenseId, title) {
  if (!confirm(`Delete expense "${title}"?`)) return;
  try {
    const data = await api(`/api/trips/${state.tripData.trip.id}/expenses/${expenseId}?actor_member_id=${state.currentMemberId}`, {
      method: 'DELETE',
    });
    state.tripData = data;
    renderAll();
    showToast('Expense deleted', 'info');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// -------------------------------------------------------------------------
// TAB 3: Members, Live Balances & Activity Log
// -------------------------------------------------------------------------
function renderMembersTab() {
  const { balances, activity } = state.tripData;
  const admin = isCurrentUserAdmin();

  document.getElementById('members-balances-list').innerHTML = balances.map(b => {
    const netClass = b.net_minor > 0 ? 'text-emerald-600 bg-emerald-50 border-emerald-200'
      : b.net_minor < 0 ? 'text-rose-600 bg-rose-50 border-rose-200'
      : 'text-slate-600 bg-slate-50 border-slate-200';
    const netLabel = b.net_minor > 0 ? `Owed ${fmtMoney(b.net)}`
      : b.net_minor < 0 ? `Owes ${fmtMoney(Math.abs(b.net))}`
      : 'Settled';

    return `
      <div class="p-4 rounded-xl border border-slate-200 bg-white flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <div class="w-10 h-10 rounded-full text-white font-bold flex items-center justify-center shrink-0" style="background:${esc(b.avatar_color)}">
            ${esc(b.name.slice(0, 2).toUpperCase())}
          </div>
          <div>
            <div class="flex flex-wrap items-center gap-1.5">
              <span class="font-bold text-slate-900">${esc(b.name)}</span>
              <span class="px-2 py-0.5 rounded-md text-[11px] font-bold ${b.role === 'admin' ? 'bg-indigo-100 text-indigo-700' : 'bg-slate-100 text-slate-600'}">
                ${b.role === 'admin' ? 'Admin' : 'Member'}
              </span>
              ${!b.is_active ? `<span class="px-2 py-0.5 rounded-md text-[11px] font-bold bg-rose-100 text-rose-700">Left ${esc((b.left_at || '').slice(0, 10))}</span>` : ''}
            </div>
            <div class="text-xs text-slate-500 mt-0.5">
              Joined: ${esc((b.joined_at || '').slice(0, 10))} • Paid: <strong>${fmtMoney(b.paid)}</strong> • Consumed: <strong>${fmtMoney(b.consumed)}</strong>
            </div>
          </div>
        </div>

        <div class="flex flex-wrap items-center gap-2">
          <span class="px-3 py-1 rounded-xl text-xs font-extrabold border ${netClass}">${netLabel}</span>
          ${admin ? `
            <button onclick="openManageMemberModal(${b.member_id})" class="btn btn-secondary btn-sm no-print">Manage</button>
          ` : ''}
        </div>
      </div>
    `;
  }).join('');

  document.getElementById('activity-feed').innerHTML = activity.length
    ? activity.map(a => `
        <div class="text-xs p-2.5 rounded-lg bg-slate-50 border border-slate-100">
          <div class="font-semibold text-slate-800">${esc(a.actor_name)}</div>
          <div class="text-slate-600 mt-0.5">${esc(a.action)}</div>
          <div class="text-[10px] text-slate-400 mt-1">${esc(a.created_at.replace('T', ' ').slice(0, 16))} UTC</div>
        </div>
      `).join('')
    : '<div class="text-xs text-slate-400 text-center py-6">No activity yet.</div>';
}

// -------------------------------------------------------------------------
// TAB 4: Analytics & Minimised Settlement
// -------------------------------------------------------------------------
function renderSettlementTab() {
  const { trip, settlement, balances, analytics } = state.tripData;
  const admin = isCurrentUserAdmin();

  const banner = document.getElementById('settlement-banner');
  if (trip.status === 'closed') {
    banner.className = 'card p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-emerald-50 border-emerald-200';
    banner.innerHTML = `
      <div>
        <div class="text-xs font-bold uppercase tracking-wider text-emerald-700">End-of-Trip Report Finalized</div>
        <h2 class="text-lg font-extrabold text-slate-900 mt-0.5">Total Spend: ${fmtMoney(analytics.total)} across ${analytics.expense_count} expenses</h2>
        <p class="text-xs text-slate-600 mt-0.5">Fixed costs: ${fmtMoney(analytics.fixed_total)} • Shared variable costs: ${fmtMoney(analytics.variable_total)}</p>
      </div>
      ${admin ? `<button onclick="toggleTripStatus()" class="btn btn-secondary btn-sm no-print">Reopen Trip</button>` : ''}
    `;
  } else {
    banner.className = 'card p-5 flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-indigo-50/70 border-indigo-200';
    banner.innerHTML = `
      <div>
        <div class="text-xs font-bold uppercase tracking-wider text-indigo-700">Live Preview (Trip Still Active)</div>
        <h2 class="text-lg font-extrabold text-slate-900 mt-0.5">Running Total: ${fmtMoney(analytics.total)} (${settlement.length} transfer${settlement.length === 1 ? '' : 's'} needed)</h2>
        <p class="text-xs text-slate-600 mt-0.5">Close the trip when done to lock expenses and finalize the settlement plan.</p>
      </div>
      ${admin ? `<button onclick="toggleTripStatus()" class="btn btn-success btn-sm no-print">Close Trip &amp; Finalize</button>` : ''}
    `;
  }

  const listEl = document.getElementById('settlement-transfers-list');
  if (!settlement.length) {
    listEl.innerHTML = `
      <div class="p-6 text-center rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-sm font-semibold">
        All balances are settled! Zero transfers needed.
      </div>
    `;
  } else {
    listEl.innerHTML = settlement.map(s => `
      <div class="p-4 rounded-xl border ${s.is_paid ? 'bg-emerald-50/60 border-emerald-200' : 'bg-white border-slate-200'} flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div class="flex items-center gap-3">
          <span class="px-3 py-1 rounded-lg bg-rose-50 text-rose-700 font-bold text-sm">${esc(s.from_name)}</span>
          <span class="text-slate-400 font-bold">→ pays →</span>
          <span class="px-3 py-1 rounded-lg bg-emerald-50 text-emerald-700 font-bold text-sm">${esc(s.to_name)}</span>
        </div>
        <div class="flex items-center gap-3">
          <span class="text-lg font-extrabold ${s.is_paid ? 'line-through text-slate-400' : 'text-slate-900'}">${fmtMoney(s.amount)}</span>
          <button onclick="toggleSettlementPaid(${s.from_member_id}, ${s.to_member_id}, ${s.amount})"
            class="btn btn-sm no-print ${s.is_paid ? 'btn-secondary' : 'btn-success'}">
            ${s.is_paid ? '✓ Paid' : 'Mark Paid'}
          </button>
        </div>
      </div>
    `).join('');
  }

  // Paid vs Consumed Table
  document.getElementById('paid-consumed-table').innerHTML = `
    <table class="w-full text-sm text-left border-collapse">
      <thead>
        <tr class="border-b border-slate-200 text-xs uppercase text-slate-500">
          <th class="py-2 pr-4">Member</th>
          <th class="py-2 px-3 text-right">Paid</th>
          <th class="py-2 px-3 text-right">Consumed (Fair Share)</th>
          <th class="py-2 pl-3 text-right">Net Balance</th>
        </tr>
      </thead>
      <tbody>
        ${balances.map(b => `
          <tr class="border-b border-slate-100">
            <td class="py-2.5 pr-4 font-semibold text-slate-900">${esc(b.name)}${!b.is_active ? ' <span class="text-xs text-rose-600">(Left)</span>' : ''}</td>
            <td class="py-2.5 px-3 text-right font-mono">${fmtMoney(b.paid)}</td>
            <td class="py-2.5 px-3 text-right font-mono">${fmtMoney(b.consumed)}</td>
            <td class="py-2.5 pl-3 text-right font-mono font-bold ${b.net_minor > 0 ? 'text-emerald-600' : b.net_minor < 0 ? 'text-rose-600' : 'text-slate-500'}">
              ${b.net_minor > 0 ? '+' : ''}${fmtMoney(b.net)}
            </td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;

  if (state.activeTab === 'settlement') {
    renderCharts();
  }
}

function renderCharts() {
  if (typeof Chart === 'undefined' || !state.tripData) return;
  const { analytics, balances, trip } = state.tripData;

  ['category', 'daily', 'paidConsumed'].forEach(k => {
    if (state.charts[k]) {
      state.charts[k].destroy();
      state.charts[k] = null;
    }
  });

  // 1. Category Doughnut
  const catCtx = document.getElementById('chart-category');
  if (catCtx && analytics.category_breakdown.length) {
    state.charts.category = new Chart(catCtx, {
      type: 'doughnut',
      data: {
        labels: analytics.category_breakdown.map(c => catMeta(c.category).label),
        datasets: [{
          data: analytics.category_breakdown.map(c => c.amount),
          backgroundColor: analytics.category_breakdown.map(c => catMeta(c.category).color),
          borderWidth: 2,
          borderColor: '#ffffff',
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'right' } },
      },
    });
  }

  // 2. Day-wise Trend Bar/Line
  const dayCtx = document.getElementById('chart-daily');
  if (dayCtx && analytics.day_trend.length) {
    state.charts.daily = new Chart(dayCtx, {
      type: 'bar',
      data: {
        labels: analytics.day_trend.map(d => d.date),
        datasets: [{
          label: `Spend (${trip.base_currency})`,
          data: analytics.day_trend.map(d => d.amount),
          backgroundColor: '#4f46e5',
          borderRadius: 8,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: { y: { beginAtZero: true } },
      },
    });
  }

  // 3. Paid vs Consumed Grouped Bar
  const pcCtx = document.getElementById('chart-paid-consumed');
  if (pcCtx && balances.length) {
    state.charts.paidConsumed = new Chart(pcCtx, {
      type: 'bar',
      data: {
        labels: balances.map(b => b.name),
        datasets: [
          { label: 'Total Paid', data: balances.map(b => b.paid), backgroundColor: '#10b981', borderRadius: 6 },
          { label: 'Actual Consumed', data: balances.map(b => b.consumed), backgroundColor: '#6366f1', borderRadius: 6 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: { y: { beginAtZero: true } },
      },
    });
  }
}

async function toggleSettlementPaid(fromId, toId, amount) {
  try {
    const data = await api(`/api/trips/${state.tripData.trip.id}/settlement/mark-paid`, {
      method: 'POST',
      body: JSON.stringify({
        from_member_id: fromId,
        to_member_id: toId,
        amount,
        actor_member_id: state.currentMemberId,
      }),
    });
    state.tripData = data;
    renderAll();
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function toggleTripStatus() {
  const { trip } = state.tripData;
  const nextStatus = trip.status === 'closed' ? 'active' : 'closed';
  try {
    const data = await api(`/api/trips/${trip.id}`, {
      method: 'PATCH',
      body: JSON.stringify({
        status: nextStatus,
        actor_member_id: state.currentMemberId,
        expected_version: trip.version,
      }),
    });
    state.tripData = data;
    renderAll();
    if (nextStatus === 'closed') {
      switchTab('settlement');
      showToast('Trip closed! Final settlement report generated.', 'success');
    } else {
      showToast('Trip reopened for editing.', 'info');
    }
  } catch (err) {
    showToast(err.message, 'error');
    if (err.status === 409) await refreshTripSilent();
  }
}

function copySettlementText() {
  const { trip, settlement, analytics } = state.tripData;
  const lines = [
    `TripSplit Settlement — ${trip.name}`,
    `Total Spend: ${fmtMoney(analytics.total)} | Avg/person: ${fmtMoney(analytics.avg_per_person)}`,
    '',
    settlement.length ? 'Settlement Plan:' : 'Everyone is settled!',
    ...settlement.map(s => `• ${s.from_name} pays ${s.to_name}: ${fmtMoney(s.amount)}${s.is_paid ? ' [PAID]' : ''}`),
  ];
  navigator.clipboard.writeText(lines.join('\n')).then(() => {
    showToast('Settlement summary copied to clipboard!', 'success');
  });
}

function exportTripCSV() {
  window.location.href = `/api/trips/${state.tripData.trip.id}/export.csv`;
}

function copyJoinCode() {
  const code = state.tripData.trip.join_code;
  navigator.clipboard.writeText(code).then(() => showToast(`Join code ${code} copied!`, 'success'));
}

// -------------------------------------------------------------------------
// Modals Helper
// -------------------------------------------------------------------------
function openModal(html) {
  document.getElementById('modal-content').innerHTML = html;
  document.getElementById('modal-root').classList.remove('hidden');
}

function closeModal() {
  document.getElementById('modal-root').classList.add('hidden');
}

// -------------------------------------------------------------------------
// Modal: Create Trip
// -------------------------------------------------------------------------
function openCreateTripModal() {
  const today = new Date().toISOString().slice(0, 10);
  const nextWeek = new Date(Date.now() + 4 * 86400000).toISOString().slice(0, 10);
  openModal(`
    <div class="flex items-center justify-between mb-4">
      <h3 class="text-lg font-extrabold text-slate-900">Create a New Trip</h3>
      <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
    </div>
    <form onsubmit="submitCreateTrip(event)" class="space-y-3.5">
      <div>
        <label class="field-label">Trip Name</label>
        <input id="ct-name" class="field-input" placeholder="e.g. Goa Beach Escape" required />
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="field-label">Origin</label>
          <input id="ct-origin" class="field-input" placeholder="e.g. Mumbai" required />
        </div>
        <div>
          <label class="field-label">Destination</label>
          <input id="ct-dest" class="field-input" placeholder="e.g. Goa" required />
        </div>
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="field-label">Start Date</label>
          <input id="ct-start" type="date" value="${today}" class="field-input" required />
        </div>
        <div>
          <label class="field-label">End Date</label>
          <input id="ct-end" type="date" value="${nextWeek}" class="field-input" required />
        </div>
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="field-label">Base Currency</label>
          <select id="ct-currency" class="field-input">
            <option value="INR">INR (₹)</option>
            <option value="USD">USD ($)</option>
            <option value="EUR">EUR (€)</option>
            <option value="GBP">GBP (£)</option>
            <option value="JPY">JPY (¥)</option>
            <option value="AUD">AUD (A$)</option>
            <option value="SGD">SGD (S$)</option>
          </select>
        </div>
        <div>
          <label class="field-label">Initial Travel Mode</label>
          <select id="ct-mode" class="field-input">
            ${TRAVEL_MODES.map(m => `<option value="${m.value}">${m.icon} ${m.label}</option>`).join('')}
          </select>
        </div>
      </div>
      <div>
        <label class="field-label">Your Name (Trip Admin)</label>
        <input id="ct-creator" class="field-input" placeholder="e.g. Aman" required />
      </div>
      <div class="flex justify-end gap-2 pt-2">
        <button type="button" onclick="closeModal()" class="btn btn-secondary">Cancel</button>
        <button type="submit" class="btn btn-primary">Create Trip</button>
      </div>
    </form>
  `);
}

async function submitCreateTrip(e) {
  e.preventDefault();
  try {
    const data = await api('/api/trips', {
      method: 'POST',
      body: JSON.stringify({
        name: document.getElementById('ct-name').value,
        origin: document.getElementById('ct-origin').value,
        destination: document.getElementById('ct-dest').value,
        start_date: document.getElementById('ct-start').value,
        end_date: document.getElementById('ct-end').value,
        base_currency: document.getElementById('ct-currency').value,
        initial_travel_mode: document.getElementById('ct-mode').value,
        creator_name: document.getElementById('ct-creator').value,
      }),
    });
    closeModal();
    showToast('Trip created! Share the invite code with friends.', 'success');
    await openTrip(data.trip.id, data.current_member_id);
  } catch (err) {
    showToast(err.message, 'error');
  }
}

async function handleQuickJoin(e) {
  e.preventDefault();
  const code = document.getElementById('lobby-join-code').value.trim();
  const name = document.getElementById('lobby-join-name').value.trim();
  const joinDate = document.getElementById('lobby-join-date').value;
  try {
    const data = await api(`/api/trips/join/${encodeURIComponent(code)}`, {
      method: 'POST',
      body: JSON.stringify({
        name,
        joined_at: joinDate ? `${joinDate}T09:00:00` : null,
      }),
    });
    showToast(`Welcome to ${data.trip.name}, ${name}!`, 'success');
    await openTrip(data.trip.id, data.current_member_id);
  } catch (err) {
    showToast(err.message, 'error');
  }
}

// -------------------------------------------------------------------------
// Modal: Share / Invite Link
// -------------------------------------------------------------------------
function openShareModal() {
  const { trip } = state.tripData;
  const link = `${window.location.origin}/join/${trip.join_code}`;
  openModal(`
    <div class="flex items-center justify-between mb-4">
      <h3 class="text-lg font-extrabold text-slate-900">Invite Friends to ${esc(trip.name)}</h3>
      <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
    </div>
    <p class="text-xs text-slate-500 mb-4">Anyone who joins mid-trip has their join date recorded automatically and won't be charged for earlier expenses.</p>
    <div class="space-y-3">
      <div>
        <label class="field-label">Shareable Link</label>
        <div class="flex gap-2">
          <input id="share-link-input" readonly value="${esc(link)}" class="field-input font-mono text-xs bg-slate-50" />
          <button onclick="navigator.clipboard.writeText('${esc(link)}'); showToast('Invite link copied!', 'success')" class="btn btn-primary btn-sm shrink-0">Copy</button>
        </div>
      </div>
      <div>
        <label class="field-label">Join Code</label>
        <div class="flex gap-2">
          <input readonly value="${esc(trip.join_code)}" class="field-input font-mono font-bold tracking-widest text-center bg-slate-50" />
          <button onclick="copyJoinCode()" class="btn btn-secondary btn-sm shrink-0">Copy Code</button>
        </div>
      </div>
    </div>
  `);
}

// -------------------------------------------------------------------------
// Modal: Add / Edit Stop (supports inserting between existing stops)
// -------------------------------------------------------------------------
function openStopModal(stopId = null, insertAtPosition = null) {
  const existing = stopId ? state.tripData.stops.find(s => s.id === stopId) : null;
  const isEdit = Boolean(existing);
  const showMode = isEdit ? existing.position > 0 : (insertAtPosition === null || insertAtPosition > 0);

  openModal(`
    <div class="flex items-center justify-between mb-4">
      <h3 class="text-lg font-extrabold text-slate-900">
        ${isEdit ? `Edit Stop: ${esc(existing.name)}` : insertAtPosition !== null ? `Insert Stop at Position #${insertAtPosition + 1}` : 'Add New Stop'}
      </h3>
      <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
    </div>
    <form onsubmit="submitStopForm(event, ${stopId || 'null'}, ${insertAtPosition === null ? 'null' : insertAtPosition}, ${existing?.version || 'null'})" class="space-y-3.5">
      <div>
        <label class="field-label">Stop / City Name</label>
        <input id="st-name" class="field-input" value="${esc(existing?.name || '')}" placeholder="e.g. Ajmer" required />
      </div>
      ${showMode ? `
        <div>
          <label class="field-label">Travel Mode from Previous Stop</label>
          <select id="st-mode" class="field-input">
            ${TRAVEL_MODES.map(m => `<option value="${m.value}" ${(existing?.travel_mode_from_prev || 'car') === m.value ? 'selected' : ''}>${m.icon} ${m.label}</option>`).join('')}
          </select>
        </div>
      ` : ''}
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="field-label">Planned Arrival</label>
          <input id="st-arr" type="datetime-local" value="${esc((existing?.arrival_at || '').slice(0, 16))}" class="field-input" />
        </div>
        <div>
          <label class="field-label">Planned Departure</label>
          <input id="st-dep" type="datetime-local" value="${esc((existing?.departure_at || '').slice(0, 16))}" class="field-input" />
        </div>
      </div>
      <div>
        <label class="field-label">Duration of Stay (hours)</label>
        <input id="st-dur" type="number" step="0.5" min="0" value="${existing?.duration_hours ?? ''}" placeholder="e.g. 4" class="field-input" />
      </div>
      <div>
        <label class="field-label">Notes</label>
        <textarea id="st-notes" rows="2" class="field-input" placeholder="Key sights, meeting point, bookings...">${esc(existing?.notes || '')}</textarea>
      </div>
      <div class="flex justify-end gap-2 pt-2">
        <button type="button" onclick="closeModal()" class="btn btn-secondary">Cancel</button>
        <button type="submit" class="btn btn-primary">${isEdit ? 'Save Stop' : 'Add Stop'}</button>
      </div>
    </form>
  `);
}

async function submitStopForm(e, stopId, insertPos, version) {
  e.preventDefault();
  const payload = {
    name: document.getElementById('st-name').value.trim(),
    arrival_at: document.getElementById('st-arr').value || null,
    departure_at: document.getElementById('st-dep').value || null,
    duration_hours: document.getElementById('st-dur').value ? parseFloat(document.getElementById('st-dur').value) : null,
    notes: document.getElementById('st-notes').value.trim(),
    actor_member_id: state.currentMemberId,
  };
  const modeEl = document.getElementById('st-mode');
  if (modeEl) payload.travel_mode_from_prev = modeEl.value;

  try {
    let data;
    if (stopId) {
      payload.expected_version = version;
      data = await api(`/api/trips/${state.tripData.trip.id}/stops/${stopId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
    } else {
      if (insertPos !== null) payload.insert_at_position = insertPos;
      data = await api(`/api/trips/${state.tripData.trip.id}/stops`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    }
    state.tripData = data;
    closeModal();
    renderAll();
    showToast(stopId ? 'Stop updated!' : 'Stop added to route!', 'success');
  } catch (err) {
    showToast(err.message, 'error');
    if (err.status === 409) {
      closeModal();
      await refreshTripSilent();
    }
  }
}

// -------------------------------------------------------------------------
// Modal: Local Travel Guide (Extra Feature)
// -------------------------------------------------------------------------
async function openSuggestionsModal(stopName) {
  openModal(`<div class="py-8 text-center text-sm text-slate-500">Loading travel guide for ${esc(stopName)}...</div>`);
  try {
    const info = await api(`/api/stops/suggestions?name=${encodeURIComponent(stopName)}`);
    openModal(`
      <div class="flex items-center justify-between mb-4">
        <h3 class="text-lg font-extrabold text-slate-900">Local Guide: ${esc(info.stop)}</h3>
        <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
      </div>
      <div class="space-y-4">
        <div>
          <h4 class="text-xs font-bold uppercase tracking-wider text-indigo-600 mb-2">Places to Visit</h4>
          <ul class="space-y-1.5">
            ${info.places.map(p => `<li class="text-sm text-slate-700 bg-slate-50 px-3 py-1.5 rounded-lg">📍 ${esc(p)}</li>`).join('')}
          </ul>
        </div>
        <div>
          <h4 class="text-xs font-bold uppercase tracking-wider text-amber-600 mb-2">Local Food to Try</h4>
          <ul class="space-y-1.5">
            ${info.food.map(f => `<li class="text-sm text-slate-700 bg-amber-50/70 px-3 py-1.5 rounded-lg">🍽️ ${esc(f)}</li>`).join('')}
          </ul>
        </div>
        <div class="p-3 rounded-xl bg-indigo-50 border border-indigo-100 text-xs text-indigo-900">
          <strong>Pro Tip:</strong> ${esc(info.tip)}
        </div>
      </div>
    `);
  } catch (err) {
    showToast(err.message, 'error');
    closeModal();
  }
}

// -------------------------------------------------------------------------
// Modal: Add / Edit Expense (Late-Joiner, Early-Leaver, Equal/Exact, Fixed)
// -------------------------------------------------------------------------
function openExpenseModal(expenseId = null) {
  const existing = expenseId ? state.tripData.expenses.find(e => e.id === expenseId) : null;
  const { trip, members } = state.tripData;
  const defaultDate = existing?.expense_date || trip.start_date;
  const defaultPaidBy = existing?.paid_by || state.currentMemberId || members[0]?.id;
  const splitType = existing?.split_type || 'equal';
  const admin = isCurrentUserAdmin();

  openModal(`
    <div class="flex items-center justify-between mb-4">
      <h3 class="text-lg font-extrabold text-slate-900">${existing ? 'Edit Expense' : 'Add Expense'}</h3>
      <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
    </div>
    <form onsubmit="submitExpenseForm(event, ${expenseId || 'null'}, ${existing?.version || 'null'})" class="space-y-3.5">
      <div>
        <label class="field-label">Description</label>
        <input id="ex-title" class="field-input" value="${esc(existing?.title || '')}" placeholder="e.g. Dinner in Jaipur" required />
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="field-label">Amount (${esc(trip.currency_symbol)})</label>
          <input id="ex-amount" type="number" step="0.01" min="0.01" value="${existing?.amount ?? ''}" oninput="updateExpenseSplitUI()" class="field-input font-mono font-bold" required />
        </div>
        <div>
          <label class="field-label">Date</label>
          <input id="ex-date" type="date" value="${esc(defaultDate)}" onchange="updateExpenseSplitUI(true)" class="field-input" required />
        </div>
      </div>
      <div class="grid grid-cols-2 gap-3">
        <div>
          <label class="field-label">Category</label>
          <select id="ex-category" class="field-input">
            ${CATEGORIES.map(c => `<option value="${c.value}" ${(existing?.category || 'food') === c.value ? 'selected' : ''}>${c.icon} ${c.label}</option>`).join('')}
          </select>
        </div>
        <div>
          <label class="field-label">Paid By</label>
          <select id="ex-paid-by" class="field-input">
            ${members.map(m => `<option value="${m.id}" ${m.id === defaultPaidBy ? 'selected' : ''}>${esc(m.name)}</option>`).join('')}
          </select>
        </div>
      </div>

      <div class="flex flex-wrap items-center justify-between gap-2 bg-slate-50 p-3 rounded-xl border border-slate-200">
        <label class="inline-flex items-center gap-2 text-xs font-semibold text-slate-700 cursor-pointer">
          <input id="ex-fixed" type="checkbox" ${existing?.is_fixed_cost ? 'checked' : ''} class="rounded text-indigo-600" />
          <span>Fixed / Upfront Cost (hotel, tickets, rental)</span>
        </label>
        <div class="inline-flex rounded-lg bg-slate-200 p-0.5 text-xs font-semibold">
          <button type="button" id="btn-split-equal" onclick="setSplitType('equal')" class="px-2.5 py-1 rounded-md ${splitType === 'equal' ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-600'}">Equal</button>
          <button type="button" id="btn-split-exact" onclick="setSplitType('exact')" class="px-2.5 py-1 rounded-md ${splitType === 'exact' ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-600'}">Exact</button>
        </div>
        <input type="hidden" id="ex-split-type" value="${splitType}" />
      </div>

      ${admin ? `
        <label class="inline-flex items-center gap-2 text-xs font-semibold text-amber-800 bg-amber-50 px-3 py-2 rounded-xl border border-amber-200 w-full cursor-pointer">
          <input id="ex-admin-override" type="checkbox" ${existing?.splits?.some(s => s.admin_override) ? 'checked' : ''} onchange="updateExpenseSplitUI()" />
          <span>Admin Override: allow including late joiners / early leavers</span>
        </label>
      ` : ''}

      <div>
        <div class="flex items-center justify-between mb-1.5">
          <label class="field-label !mb-0">Split Among</label>
          <span id="ex-split-summary" class="text-xs font-semibold text-indigo-600"></span>
        </div>
        <div id="ex-participants-box" class="space-y-1.5 max-h-48 overflow-y-auto p-2.5 rounded-xl border border-slate-200 bg-slate-50/50"></div>
      </div>

      <div>
        <label class="field-label">Notes (optional)</label>
        <input id="ex-notes" class="field-input" value="${esc(existing?.notes || '')}" placeholder="Optional receipt note..." />
      </div>

      <div class="flex justify-end gap-2 pt-2">
        <button type="button" onclick="closeModal()" class="btn btn-secondary">Cancel</button>
        <button type="submit" class="btn btn-primary">${existing ? 'Update Expense' : 'Save Expense'}</button>
      </div>
    </form>
  `);

  window._editingExpense = existing;
  updateExpenseSplitUI(!existing);
}

function setSplitType(type) {
  document.getElementById('ex-split-type').value = type;
  document.getElementById('btn-split-equal').className = `px-2.5 py-1 rounded-md ${type === 'equal' ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-600'}`;
  document.getElementById('btn-split-exact').className = `px-2.5 py-1 rounded-md ${type === 'exact' ? 'bg-white text-indigo-700 shadow-sm' : 'text-slate-600'}`;
  updateExpenseSplitUI(false);
}

function updateExpenseSplitUI(reselectByDate = false) {
  const box = document.getElementById('ex-participants-box');
  if (!box) return;

  const { members } = state.tripData;
  const dateVal = document.getElementById('ex-date').value;
  const splitType = document.getElementById('ex-split-type').value;
  const amount = parseFloat(document.getElementById('ex-amount').value || '0') || 0;
  const override = document.getElementById('ex-admin-override')?.checked || false;
  const existing = window._editingExpense;

  // Capture existing selections if already rendered
  const prevChecked = new Set();
  const prevExact = {};
  box.querySelectorAll('input[data-member-check]').forEach(cb => {
    if (cb.checked) prevChecked.add(parseInt(cb.dataset.memberCheck, 10));
  });
  box.querySelectorAll('input[data-member-exact]').forEach(inp => {
    prevExact[parseInt(inp.dataset.memberExact, 10)] = inp.value;
  });

  const hasRenderedBefore = box.children.length > 0;

  box.innerHTML = members.map(m => {
    const eligible = isMemberEligible(m, dateVal);
    const disabled = !eligible && !override;

    let checked = false;
    if (!hasRenderedBefore && existing) {
      checked = existing.splits.some(s => s.member_id === m.id);
    } else if (reselectByDate || !hasRenderedBefore) {
      checked = eligible;
    } else {
      checked = prevChecked.has(m.id) && !disabled;
    }

    let exactVal = '';
    if (prevExact[m.id] !== undefined) {
      exactVal = prevExact[m.id];
    } else if (!hasRenderedBefore && existing) {
      const sp = existing.splits.find(s => s.member_id === m.id);
      exactVal = sp ? sp.share : '';
    }

    const reasonTag = !eligible
      ? `<span class="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-amber-100 text-amber-800">${dateVal < (m.joined_at || '').slice(0, 10) ? `Joined ${m.joined_at.slice(0, 10)}` : `Left ${(m.left_at || '').slice(0, 10)}`}</span>`
      : '';

    return `
      <div class="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg ${disabled ? 'opacity-50 bg-slate-100' : 'bg-white border border-slate-200'}">
        <label class="flex items-center gap-2 text-xs font-semibold text-slate-800 cursor-pointer flex-1">
          <input type="checkbox" data-member-check="${m.id}" ${checked ? 'checked' : ''} ${disabled ? 'disabled' : ''} onchange="refreshSplitSummary()" />
          <span>${esc(m.name)}</span>
          ${reasonTag}
        </label>
        ${splitType === 'exact' ? `
          <input type="number" step="0.01" min="0" data-member-exact="${m.id}" value="${esc(exactVal)}" ${disabled ? 'disabled' : ''} oninput="refreshSplitSummary()" placeholder="0.00" class="w-24 px-2 py-1 text-xs font-mono text-right border border-slate-300 rounded-md" />
        ` : `<span data-equal-share="${m.id}" class="text-xs font-mono text-slate-500"></span>`}
      </div>
    `;
  }).join('');

  refreshSplitSummary();
}

function refreshSplitSummary() {
  const summaryEl = document.getElementById('ex-split-summary');
  if (!summaryEl) return;
  const splitType = document.getElementById('ex-split-type').value;
  const amount = parseFloat(document.getElementById('ex-amount').value || '0') || 0;
  const totalMinor = Math.round(amount * 100);

  if (splitType === 'equal') {
    const selectedIds = [];
    document.querySelectorAll('input[data-member-check]:checked').forEach(cb => {
      selectedIds.push(parseInt(cb.dataset.memberCheck, 10));
    });
    selectedIds.sort((a, b) => a - b);

    document.querySelectorAll('[data-equal-share]').forEach(el => { el.textContent = '—'; });
    if (!selectedIds.length || totalMinor <= 0) {
      summaryEl.textContent = `${selectedIds.length} selected`;
      return;
    }
    const base = Math.floor(totalMinor / selectedIds.length);
    const rem = totalMinor % selectedIds.length;
    selectedIds.forEach((mid, idx) => {
      const share = (base + (idx < rem ? 1 : 0)) / 100;
      const el = document.querySelector(`[data-equal-share="${mid}"]`);
      if (el) el.textContent = fmtMoney(share);
    });
    summaryEl.textContent = `Exact match across ${selectedIds.length} member${selectedIds.length === 1 ? '' : 's'}`;
  } else {
    let sumMinor = 0;
    document.querySelectorAll('input[data-member-exact]').forEach(inp => {
      const mid = inp.dataset.memberExact;
      const cb = document.querySelector(`input[data-member-check="${mid}"]`);
      const val = parseFloat(inp.value || '0') || 0;
      if (val > 0 && cb && !cb.disabled) {
        cb.checked = true;
        sumMinor += Math.round(val * 100);
      }
    });
    const diff = (totalMinor - sumMinor) / 100;
    if (Math.abs(diff) < 0.005 && totalMinor > 0) {
      summaryEl.textContent = '✓ Exact match!';
      summaryEl.className = 'text-xs font-semibold text-emerald-600';
    } else {
      summaryEl.textContent = `Remaining: ${fmtMoney(diff)}`;
      summaryEl.className = 'text-xs font-semibold text-rose-600';
    }
  }
}

async function submitExpenseForm(e, expenseId, version) {
  e.preventDefault();
  const splitType = document.getElementById('ex-split-type').value;
  const participantIds = [];
  const exactAmounts = {};

  document.querySelectorAll('input[data-member-check]:checked').forEach(cb => {
    const mid = parseInt(cb.dataset.memberCheck, 10);
    participantIds.push(mid);
  });

  if (splitType === 'exact') {
    document.querySelectorAll('input[data-member-exact]').forEach(inp => {
      const val = parseFloat(inp.value || '0');
      if (val > 0) exactAmounts[inp.dataset.memberExact] = val;
    });
  }

  const payload = {
    title: document.getElementById('ex-title').value.trim(),
    amount: parseFloat(document.getElementById('ex-amount').value),
    category: document.getElementById('ex-category').value,
    expense_date: document.getElementById('ex-date').value,
    paid_by: parseInt(document.getElementById('ex-paid-by').value, 10),
    split_type: splitType,
    participant_ids: participantIds,
    exact_amounts: splitType === 'exact' ? exactAmounts : null,
    is_fixed_cost: document.getElementById('ex-fixed').checked,
    allow_admin_override: document.getElementById('ex-admin-override')?.checked || false,
    notes: document.getElementById('ex-notes').value.trim(),
    actor_member_id: state.currentMemberId,
  };

  try {
    let data;
    if (expenseId) {
      payload.expected_version = version;
      data = await api(`/api/trips/${state.tripData.trip.id}/expenses/${expenseId}`, {
        method: 'PATCH',
        body: JSON.stringify(payload),
      });
    } else {
      data = await api(`/api/trips/${state.tripData.trip.id}/expenses`, {
        method: 'POST',
        body: JSON.stringify(payload),
      });
    }
    state.tripData = data;
    closeModal();
    renderAll();
    showToast(expenseId ? 'Expense updated!' : 'Expense added & balances updated!', 'success');
  } catch (err) {
    showToast(err.message, 'error');
    if (err.status === 409) {
      closeModal();
      await refreshTripSilent();
    }
  }
}

// -------------------------------------------------------------------------
// Modals: Add Member / Manage Member (Late Joiner, Early Leaver, Role)
// -------------------------------------------------------------------------
function openAddMemberModal() {
  const { trip } = state.tripData;
  openModal(`
    <div class="flex items-center justify-between mb-4">
      <h3 class="text-lg font-extrabold text-slate-900">Add / Join Member</h3>
      <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
    </div>
    <p class="text-xs text-slate-500 mb-4">Record the exact date they join. They will NOT be charged for earlier expenses unless an Admin overrides.</p>
    <form onsubmit="submitAddMember(event)" class="space-y-3.5">
      <div>
        <label class="field-label">Member Name</label>
        <input id="am-name" class="field-input" placeholder="e.g. Kabir" required />
      </div>
      <div>
        <label class="field-label">Join Date</label>
        <input id="am-date" type="date" value="${esc(trip.start_date)}" class="field-input" required />
      </div>
      <div class="flex justify-end gap-2 pt-2">
        <button type="button" onclick="closeModal()" class="btn btn-secondary">Cancel</button>
        <button type="submit" class="btn btn-primary">Add to Trip</button>
      </div>
    </form>
  `);
}

async function submitAddMember(e) {
  e.preventDefault();
  try {
    const data = await api(`/api/trips/join/${encodeURIComponent(state.tripData.trip.join_code)}`, {
      method: 'POST',
      body: JSON.stringify({
        name: document.getElementById('am-name').value.trim(),
        joined_at: `${document.getElementById('am-date').value}T09:00:00`,
      }),
    });
    state.tripData = data;
    closeModal();
    renderAll();
    showToast('Member added to trip!', 'success');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

function openManageMemberModal(memberId) {
  const m = state.tripData.members.find(x => x.id === memberId);
  if (!m) return;
  const defaultLeft = (m.left_at || state.tripData.trip.end_date).slice(0, 10);

  openModal(`
    <div class="flex items-center justify-between mb-4">
      <h3 class="text-lg font-extrabold text-slate-900">Manage ${esc(m.name)}</h3>
      <button onclick="closeModal()" class="text-slate-400 hover:text-slate-600 font-bold">✕</button>
    </div>
    <form onsubmit="submitManageMember(event, ${m.id})" class="space-y-3.5">
      <div>
        <label class="field-label">Role</label>
        <select id="mm-role" class="field-input">
          <option value="member" ${m.role === 'member' ? 'selected' : ''}>Member</option>
          <option value="admin" ${m.role === 'admin' ? 'selected' : ''}>Trip Admin</option>
        </select>
      </div>
      <div>
        <label class="field-label">Join Date</label>
        <input id="mm-joined" type="date" value="${esc((m.joined_at || '').slice(0, 10))}" class="field-input" required />
      </div>
      <div class="p-3 rounded-xl bg-slate-50 border border-slate-200 space-y-2.5">
        <label class="flex items-center gap-2 text-xs font-bold text-slate-800 cursor-pointer">
          <input id="mm-left-toggle" type="checkbox" ${!m.is_active ? 'checked' : ''} onchange="document.getElementById('mm-left-date-wrap').classList.toggle('hidden', !this.checked)" />
          <span>Mark member as left / inactive (excluded from later expenses)</span>
        </label>
        <div id="mm-left-date-wrap" class="${m.is_active ? 'hidden' : ''}">
          <label class="field-label">Effective Leave Date (last active day)</label>
          <input id="mm-left-date" type="date" value="${esc(defaultLeft)}" class="field-input" />
        </div>
      </div>
      <div class="flex justify-end gap-2 pt-2">
        <button type="button" onclick="closeModal()" class="btn btn-secondary">Cancel</button>
        <button type="submit" class="btn btn-primary">Save Changes</button>
      </div>
    </form>
  `);
}

async function submitManageMember(e, memberId) {
  e.preventDefault();
  const isLeft = document.getElementById('mm-left-toggle').checked;
  const payload = {
    actor_member_id: state.currentMemberId,
    role: document.getElementById('mm-role').value,
    joined_at: `${document.getElementById('mm-joined').value}T09:00:00`,
    is_active: !isLeft,
    left_at: isLeft ? `${document.getElementById('mm-left-date').value}T23:59:59` : null,
  };
  try {
    const data = await api(`/api/trips/${state.tripData.trip.id}/members/${memberId}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    });
    state.tripData = data;
    closeModal();
    renderAll();
    showToast('Member updated!', 'success');
  } catch (err) {
    showToast(err.message, 'error');
  }
}

window.addEventListener('DOMContentLoaded', init);
