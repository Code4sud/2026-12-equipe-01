// Page Stocks dormants : valeur immobilisée et redistributions suggérées par le backend.
function renderDormants() {
  const manager = isManager(), root = $('#other-page');
  root.innerHTML = `<div class="dashboard-toolbar"><div><span class="eyebrow">Valorisation des stocks</span><p>Données au ${frDate(appState.dataDate)} · ancienneté depuis la dernière sortie</p></div><div class="dashboard-filters">${storeFilter('dormant-store', 'Magasin cédant', 'Tout le réseau')}<label>Sans sortie depuis<select id="dormant-months"><option value="6">Au moins 6 mois</option><option value="12" selected>Au moins 12 mois</option><option value="24">Au moins 24 mois</option></select></label>${categoryFilter('dormant-category')}</div></div><div id="dormant-content" aria-live="polite"></div>`;
  let page = 1;
  async function update() {
    const t = newTicket();
    $('#dormant-content').innerHTML = loadingBlock();
    try {
      const result = await api('/dormant-stock', { params: { threshold_months: $('#dormant-months').value, store_id: scopedStore($('#dormant-store')?.value), category: $('#dormant-category').value, page, page_size: 25 } });
      if (!isCurrent(t)) return;
      const pageValue = result.items.reduce((n, r) => n + r.tied_up_value_excl_tax, 0);
      const suggestions = result.items.filter(r => r.redistribution);
      $('#dormant-content').innerHTML = `<div class="kpi-grid"><article class="kpi-card"><span>Lignes dormantes</span><strong>${num(result.pagination.total, 0)}</strong><small>Une référence dans un magasin</small></article><article class="kpi-card kpi-alert"><span>Valeur immobilisée</span><strong class="kpi-money">${euro(result.total_value_excl_tax)}</strong><small>Quantité physique × PMP, tout le périmètre</small></article><article class="kpi-card"><span>Valeur de cette page</span><strong class="kpi-money">${euro(pageValue)}</strong><small>${result.items.length} ligne(s) affichée(s)</small></article><article class="kpi-card"><span>Redistributions suggérées</span><strong>${suggestions.length}</strong><small>Sur cette page</small></article></div>
      <section class="dashboard-panel"><div class="panel-title"><div><h2>${manager ? 'Les pièces dormantes de votre magasin' : 'Stocks dormants du réseau'}</h2><p>Classés par ancienneté, en mois révolus depuis la dernière sortie.</p></div><span class="tag">${num(result.pagination.total, 0)} lignes</span></div>${result.items.length ? `<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Magasin</th><th>Dernière sortie</th><th>Ancienneté</th><th>Quantité</th><th>PMP</th><th>Valeur immobilisée</th><th>Redistribution</th></tr></thead><tbody>${result.items.map(r => `<tr><td><strong>${esc(r.description)}</strong><small>${esc(r.part_id)} · ${esc(CATEGORY_LABEL[r.category] || r.category || '—')}</small></td><td>${esc(r.store_id)}</td><td>${r.last_outbound_date ? frDate(r.last_outbound_date) : 'Aucune connue'}</td><td><span class="stock-state ${r.months_without_outbound >= 24 ? 'critical' : 'elevated'}">${num(r.months_without_outbound, 0)} mois</span></td><td>${num(r.quantity)}</td><td>${euro(r.weighted_avg_cost_eur)}</td><td><b>${euro(r.tied_up_value_excl_tax)}</b></td><td>${r.redistribution ? `<strong>→ ${esc(r.redistribution.target_store_id)}</strong><small>${esc(r.redistribution.reason)}</small><button type="button" class="table-action" data-open-part="${esc(r.part_id)}" data-store="${esc(r.redistribution.target_store_id)}">Lancer la cascade ↗</button>` : '<small>Aucun besoin actif dans le réseau</small>'}</td></tr>`).join('')}</tbody></table></div>` : emptyBlock('Aucun stock dormant sur ce périmètre', 'Essayez une autre famille ou un seuil d’ancienneté plus court.')}${pager(result.pagination, n => { page = n; update(); })}</section>
      ${metaSources(result.meta, '<p>Valeur immobilisée = stock physique × PMP. Une redistribution n’est suggérée que vers un magasin ayant une consommation active sur la même référence ; elle passe ensuite par la cascade et une validation humaine.</p>')}`;
      bindPartActions($('#dormant-content'));
    } catch (error) {
      if (isCurrent(t)) $('#dormant-content').innerHTML = errorBlock(error);
    }
  }
  ['#dormant-store', '#dormant-months', '#dormant-category'].forEach(id => $(id)?.addEventListener('change', () => { page = 1; update(); }));
  update();
}
