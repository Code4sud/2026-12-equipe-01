// Shell de l’application : connexion, profil, navigation entre les pages.
const appState = { user: null, stores: [], dataDate: null };
const isManager = () => appState.user?.role === 'store_manager';

// Chaque rendu asynchrone prend un ticket : une réponse arrivée après un changement de page est ignorée.
let pageTicket = 0;
const newTicket = () => ++pageTicket;
const isCurrent = ticket => ticket === pageTicket;

function storeOptions({ allowAll = false, allLabel = 'Tous les magasins', selected } = {}) {
  const all = allowAll && !isManager() ? `<option value="all">${esc(allLabel)}</option>` : '';
  return all + appState.stores.map(s => `<option value="${esc(s.store_id)}" ${s.store_id === selected ? 'selected' : ''}>${esc(s.store_id)}</option>`).join('');
}
function storeFilter(id, label = 'Magasin', allLabel = 'Tous les magasins') {
  return isManager() ? '' : `<label>${esc(label)}<select id="${id}">${storeOptions({ allowAll: true, allLabel })}</select></label>`;
}
function categoryFilter(id) {
  return `<label>Famille<select id="${id}"><option value="all">Auto & Moto</option><option value="AUTO">Automobile</option><option value="MOTO">Moto</option></select></label>`;
}
// Le responsable de magasin est toujours limité à son magasin (le backend l’impose aussi).
const scopedStore = value => isManager() ? appState.user.store_id : value;

const pages = {
  dashboard: ['Tableau de bord', 'Pilotez les stocks et les alertes de votre réseau.'],
  recherche: ['Recherche de pièces', 'Cherchez dans votre stock, mobilisez le réseau, puis comparez les fournisseurs.'],
  stocks: ['Stocks du réseau', 'Consultez les disponibilités des pièces par magasin.'],
  alertes: ['Alertes et ruptures', 'Les ruptures anticipées, classées par criticité.'],
  previsions: ['Prévisions des besoins', 'Estimez les besoins à 1, 3 et 6 mois à partir de l’historique des sorties.'],
  dormants: ['Stocks dormants', 'Repérez les pièces immobilisées et leur potentiel de redistribution.'],
  transferts: ['Demandes de transfert', 'Acceptez ou refusez les demandes des autres magasins, et suivez les vôtres.']
};

function navigate() {
  if (!appState.user) return;
  const ticket = newTicket();
  const manager = isManager();
  const page = location.hash.slice(1) || 'dashboard';
  const key = pages[page] ? page : 'dashboard';
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('active', a.dataset.page === key));
  $('#dashboard-page').hidden = key !== 'dashboard';
  $('#search-page').hidden = key !== 'recherche';
  $('#other-page').hidden = key === 'recherche' || key === 'dashboard';
  $('#breadcrumb').textContent = document.querySelector(`nav a[data-page="${key}"]`).childNodes[1].textContent.trim();
  let [title, subtitle] = pages[key];
  if (key === 'dashboard') title = manager ? 'Tableau de bord du magasin' : 'Tableau de bord du réseau';
  if (key === 'stocks' && manager) title = 'Stock du magasin';
  if (manager) subtitle = `Espace responsable · ${appState.user.store_id} · ${subtitle}`;
  $('#page-title').textContent = title;
  $('#page-subtitle').textContent = subtitle;
  if (key === 'dashboard') renderDashboard(ticket);
  else if (key === 'stocks') renderStocks(ticket);
  else if (key === 'alertes') renderAlerts(ticket);
  else if (key === 'previsions') renderForecasts(ticket);
  else if (key === 'dormants') renderDormants(ticket);
  else if (key === 'transferts') renderTransfers(ticket);
}

function applyProfile() {
  const user = appState.user, manager = isManager();
  const initials = user.name.split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase();
  $('#profile-name').textContent = user.name;
  $('#profile-role').textContent = manager ? `Responsable magasin · ${user.store_id}` : 'Gestionnaire central · Réseau';
  $('#profile-avatar').textContent = initials;
  $('#header-profile').textContent = initials;
  $('#workspace-scope').textContent = manager ? `Espace ${user.store_id}` : `${appState.stores.length} magasins`;
  $('#network-pill').innerHTML = `<span class="online"></span> ${manager ? `Mon magasin · ${esc(user.store_id)}` : `${appState.stores.length} magasins connectés`}`;
  document.querySelector('nav a[data-page="stocks"]').childNodes[1].textContent = manager ? 'Mon stock' : 'Stocks du réseau';
  document.querySelector('.sidebar-note p').textContent = manager ? 'Recherchez pour votre magasin et mobilisez les excédents du réseau.' : 'Mobilisez les stocks existants avant de commander.';
  $('#store').innerHTML = storeOptions({ selected: user.store_id });
  $('#store').disabled = manager;
  $('#data-status').textContent = appState.dataDate ? `Données au ${frDate(appState.dataDate)}` : 'Données disponibles';
}

async function refreshAlertBadge() {
  try {
    const summary = await api('/dashboard/summary');
    const total = summary.alerts.critical + summary.alerts.high + summary.alerts.moderate;
    $('#alert-badge').textContent = total ? num(total, 0) : '';
  } catch { $('#alert-badge').textContent = ''; }
}

let disposeAssistant = null;
let transferBadgeTimer = null;
async function boot(user) {
  appState.user = user;
  const stores = await api('/stores');
  appState.stores = stores.items;
  appState.dataDate = stores.meta.data_date;
  document.body.classList.remove('logged-out');
  applyProfile();
  resetSearch();
  if (!location.hash) location.hash = 'dashboard'; else navigate();
  refreshAlertBadge();
  refreshTransferBadge();
  clearInterval(transferBadgeTimer);
  // Une demande envoyée par un autre magasin apparaît sans recharger la page.
  transferBadgeTimer = setInterval(() => { if (appState.user) refreshTransferBadge(); }, 30000);
  disposeAssistant?.();
  disposeAssistant = initializeAssistant();
}

function showLogin(message = '') {
  appState.user = null;
  clearInterval(transferBadgeTimer);
  disposeAssistant?.();
  disposeAssistant = null;
  document.body.classList.add('logged-out');
  $('#login-error').textContent = message;
  $('#login-password').value = '';
  $('#login-username').focus();
}

$('#login-form').addEventListener('submit', async event => {
  event.preventDefault();
  const button = event.submitter || $('#login-form button');
  button.disabled = true;
  $('#login-error').textContent = '';
  try {
    const result = await api('/auth/login', { method: 'POST', auth: false, body: { username: $('#login-username').value.trim(), password: $('#login-password').value } });
    session.set({ token: result.access_token, user: result.user });
    await boot(result.user);
  } catch (error) {
    session.clear();
    $('#login-error').textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
$('#logout-button').addEventListener('click', () => { session.clear(); showLogin(); });
window.addEventListener('stockop:unauthorized', () => { session.clear(); showLogin('Votre session a expiré. Reconnectez-vous.'); });
window.addEventListener('hashchange', navigate);

$('#header-search').addEventListener('submit', event => {
  event.preventDefault();
  const query = $('#header-query').value.trim();
  if (query) openSearch(query);
});

// Le bouton reste dans l’en-tête, même lorsque la navigation est masquée.
function setSidebarCollapsed(collapsed, persist = true) {
  const sidebar = $('#sidebar'), toggle = $('#sidebar-toggle');
  if (collapsed && sidebar.contains(document.activeElement)) toggle.focus();
  sidebar.hidden = collapsed;
  document.body.classList.toggle('sidebar-collapsed', collapsed);
  toggle.setAttribute('aria-expanded', String(!collapsed));
  const label = collapsed ? 'Ouvrir la barre latérale' : 'Fermer la barre latérale';
  toggle.setAttribute('aria-label', label);
  toggle.title = label;
  if (persist) try { localStorage.setItem('stockia.sidebarCollapsed', String(collapsed)); } catch { /* Fonctionne sans stockage local. */ }
}
let initialSidebarCollapsed = false;
try { initialSidebarCollapsed = localStorage.getItem('stockia.sidebarCollapsed') === 'true'; } catch { /* Navigation ouverte par défaut. */ }
setSidebarCollapsed(initialSidebarCollapsed, false);
$('#sidebar-toggle').addEventListener('click', () => setSidebarCollapsed(!$('#sidebar').hidden));

// Reprise de session : le jeton est revalidé auprès du backend.
(async () => {
  if (!session.current()?.token) { showLogin(); return; }
  try {
    await boot(await api('/me'));
  } catch (error) {
    session.clear();
    showLogin(error.status === 401 ? '' : error.message);
  }
})();
