// Pages Stocks et Alertes.
function renderStocks() {
  const manager = isManager(), root = $('#other-page');
  const firstStore = manager ? appState.user.store_id : appState.stores[0]?.store_id;
  root.innerHTML = `<div class="dashboard-toolbar"><div><span class="eyebrow">${manager ? 'Mon stock' : 'Stocks du réseau'}</span><p>Données au ${frDate(appState.dataDate)} · disponible = physique − réservé</p></div><form class="dashboard-filters" id="stocks-filters">${manager ? '' : `<label>Magasin<select id="stocks-store">${storeOptions({ selected: firstStore })}</select></label>`}${categoryFilter('stocks-category')}<label>Pièce<input id="stocks-query" type="search" maxlength="200" placeholder="Référence ou désignation"></label></form></div><div id="stocks-content" aria-live="polite"></div><div id="stock-detail" aria-live="polite"></div>`;
  let page = 1;
  async function update() {
    const t = newTicket();
    const store = scopedStore($('#stocks-store')?.value || firstStore);
    $('#stocks-content').innerHTML = loadingBlock();
    try {
      const result = await api('/parts/search', { params: { store_id: store, category: $('#stocks-category').value, q: $('#stocks-query').value.trim(), page, page_size: 25 } });
      if (!isCurrent(t)) return;
      $('#stocks-content').innerHTML = `<section class="dashboard-panel"><div class="panel-title"><div><h2>${manager ? 'Le stock de votre magasin' : `Le stock de ${esc(store)}`}</h2><p>Pièces du catalogue et leur disponibilité dans le magasin.</p></div><span class="tag">${num(result.pagination.total, 0)} pièces</span></div>${result.items.length ? `<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Fabricant</th><th>Équivalence</th><th>Disponible</th><th><span class="sr-only">Actions</span></th></tr></thead><tbody>${result.items.map(p => `<tr><td><strong>${esc(p.description)}</strong><small>${esc(p.part_id)} · ${esc(CATEGORY_LABEL[p.category] || p.category || '—')}</small></td><td>${esc(p.manufacturer_anon || '—')}<small>${esc(p.manufacturer_type || '')}</small></td><td>${esc(p.equivalence_id || '—')}</td><td><b>${num(p.available_stock)}</b></td><td class="row-actions"><button type="button" class="table-action" data-stock-detail="${esc(p.part_id)}">Réseau</button><button type="button" class="table-action" data-open-part="${esc(p.part_id)}" data-store="${esc(store)}">Rechercher ↗</button></td></tr>`).join('')}</tbody></table></div>` : emptyBlock('Aucune pièce', 'Aucune pièce ne correspond à ces filtres.')}${pager(result.pagination, n => { page = n; update(); })}</section>${metaSources(result.meta)}`;
      bindPartActions($('#stocks-content'));
      $('#stocks-content').querySelectorAll('[data-stock-detail]').forEach(button => button.addEventListener('click', () => showStockDetail(button.dataset.stockDetail)));
    } catch (error) {
      if (isCurrent(t)) $('#stocks-content').innerHTML = errorBlock(error);
    }
  }
  async function showStockDetail(partId) {
    const target = $('#stock-detail');
    target.innerHTML = loadingBlock('Stock de la pièce dans le réseau…');
    target.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    try {
      const result = await api(`/parts/${encodeURIComponent(partId)}/stocks`);
      target.innerHTML = `<section class="dashboard-panel"><div class="panel-title"><div><h2>${esc(partId)} dans ${manager ? 'votre magasin' : 'le réseau'}</h2><p>Total disponible : ${num(result.total_available_stock)} · valeur ${euro(result.total_value_excl_tax)} HT</p></div><button type="button" class="table-action" id="close-stock-detail">Fermer</button></div><div class="table-scroll"><table class="inventory-table"><thead><tr><th>Magasin</th><th>Physique</th><th>Réservé</th><th>Disponible</th><th>Seuil minimal</th><th>PMP</th><th>État</th></tr></thead><tbody>${result.items.map(s => `<tr><td>${esc(s.store_id)}</td><td>${num(s.physical_stock)}</td><td>${num(s.reserved_stock)}</td><td><b>${num(s.available_stock)}</b></td><td>${num(s.min_threshold)}</td><td>${euro(s.weighted_avg_cost_eur)}</td><td>${s.available_stock <= 0 ? '<span class="stock-state critical">En rupture</span>' : s.available_stock < (s.min_threshold || 0) ? '<span class="stock-state elevated">Sous le seuil</span>' : '<span class="stock-state healthy">Disponible</span>'}</td></tr>`).join('')}</tbody></table></div></section>`;
      $('#close-stock-detail').addEventListener('click', () => { target.innerHTML = ''; });
    } catch (error) {
      target.innerHTML = errorBlock(error);
    }
  }
  let typing;
  $('#stocks-filters').addEventListener('submit', event => { event.preventDefault(); page = 1; update(); });
  $('#stocks-query').addEventListener('input', () => { clearTimeout(typing); typing = setTimeout(() => { page = 1; update(); }, 350); });
  $('#stocks-store')?.addEventListener('change', () => { page = 1; $('#stock-detail').innerHTML = ''; update(); });
  $('#stocks-category').addEventListener('change', () => { page = 1; update(); });
  update();
}

function renderAlerts() {
  const manager = isManager(), root = $('#other-page');
  root.innerHTML = `<div class="dashboard-toolbar"><div><span class="eyebrow">Ruptures anticipées</span><p>Données au ${frDate(appState.dataDate)} · ${manager ? esc(appState.user.store_id) : 'tout le réseau'}</p></div><div class="dashboard-filters">${storeFilter('alerts-store')}${categoryFilter('alerts-category')}<label>Criticité<select id="alerts-criticality"><option value="all">Toutes</option><option value="CRITICAL">Critique</option><option value="HIGH">Élevée</option><option value="MODERATE">Modérée</option></select></label></div></div><div id="alerts-content" aria-live="polite"></div>`;
  let page = 1;
  async function update() {
    const t = newTicket();
    $('#alerts-content').innerHTML = loadingBlock();
    try {
      const result = await api('/alerts', { params: { store_id: scopedStore($('#alerts-store')?.value), category: $('#alerts-category').value, criticality: $('#alerts-criticality').value, page, page_size: 25 } });
      if (!isCurrent(t)) return;
      $('#alerts-content').innerHTML = `<section class="dashboard-panel"><div class="panel-title"><div><h2>Alertes à traiter</h2><p>Classées de la plus critique à la moins critique.</p></div><span class="tag">${num(result.pagination.total, 0)} alertes</span></div>${alertTable(result.items)}${pager(result.pagination, n => { page = n; update(); })}</section>${metaSources(result.meta, '<p>Couverture (jours) = disponible / max(0,01 ; consommation moyenne journalière). Critique si couverture < délai de réapprovisionnement ; élevée si couverture < 1,5 × ce délai ; modérée si disponible < seuil minimal avec au moins une sortie sur 12 mois.</p>')}`;
      bindPartActions($('#alerts-content'));
    } catch (error) {
      if (isCurrent(t)) $('#alerts-content').innerHTML = errorBlock(error);
    }
  }
  ['#alerts-store', '#alerts-category', '#alerts-criticality'].forEach(id => $(id)?.addEventListener('change', () => { page = 1; update(); }));
  update();
}
