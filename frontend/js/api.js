// Client de l’API STOCK-IA : jeton Bearer, erreurs normalisées, formatage partagé.
// En Docker, nginx sert le frontend et relaie /api vers le backend (même origine).
// En développement (python -m http.server 5173), l’API est appelée directement sur le port 8000.
const API_BASE = window.STOCKOP_API_BASE || (location.port === '5173' ? `${location.protocol}//${location.hostname}:8000/api/v1` : '/api/v1');
const $ = s => document.querySelector(s);
const SESSION_KEY = 'stockop.session';

class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

const session = {
  get() {
    try { return JSON.parse(sessionStorage.getItem(SESSION_KEY)); } catch { return null; }
  },
  set(value) {
    try { sessionStorage.setItem(SESSION_KEY, JSON.stringify(value)); } catch { /* Session valable jusqu’au rechargement. */ }
    session.memory = value;
  },
  clear() {
    try { sessionStorage.removeItem(SESSION_KEY); } catch { /* Rien à effacer. */ }
    session.memory = null;
  },
  memory: null,
  current() { return session.memory || session.get(); }
};

function queryString(params = {}) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== '' && value !== 'all') search.set(key, value);
  }
  const text = search.toString();
  return text ? `?${text}` : '';
}

async function api(path, { method = 'GET', body, params, auth = true } = {}) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  const token = session.current()?.token;
  if (auth && token) headers.Authorization = `Bearer ${token}`;
  let response;
  try {
    response = await fetch(`${API_BASE}${path}${queryString(params)}`, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch {
    throw new ApiError(0, 'network_error', 'Le serveur STOCK-IA est injoignable. Vérifiez que le backend est démarré.');
  }
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new ApiError(response.status, payload?.code || 'http_error', payload?.message || `Erreur ${response.status}`, payload?.details);
    if (response.status === 401 && auth) window.dispatchEvent(new CustomEvent('stockop:unauthorized'));
    throw error;
  }
  return payload;
}

// ---------- Formatage ----------
const euro = n => n === null || n === undefined ? '—' : new Intl.NumberFormat('fr-FR', { style: 'currency', currency: 'EUR' }).format(n);
const num = (n, digits = 2) => n === null || n === undefined ? '—' : Number(n).toLocaleString('fr-FR', { maximumFractionDigits: digits });
const frDate = value => value ? new Date(`${String(value).slice(0, 10)}T00:00:00`).toLocaleDateString('fr-FR') : '—';
const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const CRITICALITY = {
  CRITICAL: ['Critique', 'critical'],
  HIGH: ['Élevée', 'elevated'],
  MODERATE: ['Modérée', 'healthy']
};
const RELIABILITY = { HIGH: ['Élevée', 'healthy'], MEDIUM: ['Moyenne', 'elevated'], LOW: ['Faible', 'critical'] };
const SUGGESTED_ACTION = {
  rebalancing_transfer: 'Transfert inter-magasins',
  supplier_preorder: 'Commande fournisseur',
  monitor: 'Surveiller'
};
const CATEGORY_LABEL = { AUTO: 'Automobile', MOTO: 'Moto' };

function criticalityTag(value) {
  const [label, cls] = CRITICALITY[value] || [value, ''];
  return `<span class="stock-state ${cls}">${esc(label)}</span>`;
}

// ---------- États d’affichage ----------
function loadingBlock(text = 'Chargement des données…') {
  return `<div class="data-card empty state-loading" role="status"><span class="spinner" aria-hidden="true"></span><p>${esc(text)}</p></div>`;
}
function errorBlock(error) {
  const message = error instanceof ApiError ? error.message : 'Une erreur inattendue est survenue.';
  return `<div class="data-card empty state-error" role="alert"><h2>Impossible d’afficher ces données</h2><p>${esc(message)}</p></div>`;
}
function emptyBlock(title, text) {
  return `<div class="dashboard-empty"><span>${stockIcon('check')}</span><h3>${esc(title)}</h3><p>${esc(text)}</p></div>`;
}
function metaSources(meta, extra = '') {
  if (!meta) return '';
  return `<details class="dashboard-sources"><summary>Sources et règles de calcul</summary><p>Données au ${frDate(meta.data_date)} · règles v${esc(meta.rules_version)}. Fichiers : ${meta.sources.map(esc).join(', ')}.</p>${extra}</details>`;
}
function pager(pagination, onChange) {
  if (!pagination || pagination.total <= pagination.page_size) return '';
  const pages = Math.ceil(pagination.total / pagination.page_size);
  const id = `pager-${Math.random().toString(36).slice(2, 8)}`;
  queueMicrotask(() => {
    const root = document.getElementById(id);
    root?.querySelectorAll('[data-page-to]').forEach(button => button.addEventListener('click', () => onChange(Number(button.dataset.pageTo))));
  });
  return `<nav class="pager" id="${id}" aria-label="Pagination"><button type="button" class="secondary" data-page-to="${pagination.page - 1}" ${pagination.page <= 1 ? 'disabled' : ''}>← Précédent</button><span>Page ${pagination.page} / ${pages} · ${num(pagination.total, 0)} lignes</span><button type="button" class="secondary" data-page-to="${pagination.page + 1}" ${pagination.page >= pages ? 'disabled' : ''}>Suivant →</button></nav>`;
}
