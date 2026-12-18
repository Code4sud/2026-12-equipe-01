// Page Stocks dormants : valeur immobilisée et redistributions suggérées par le backend.

// Le contrat ne porte pas de compteurs de composition : la part bornée et le nombre de
// lignes redistribuables se lisent sur la population entière, page par page, à la taille
// de page maximale (4 appels pour 643 lignes). Un échec de ce scan ne casse pas la page.
async function scanDormantPopulation(params) {
  let index = 1, total = 0, bounded = 0, floorMonths = 0, redistributable = 0;
  for (;;) {
    const chunk = await api('/dormant-stock', { params: { ...params, page: index, page_size: 200 } });
    total = chunk.pagination.total;
    for (const item of chunk.items) {
      if (item.redistribution) redistributable += 1;
      if (!item.last_outbound_date) {
        bounded += 1;
        if (item.months_without_outbound > floorMonths) floorMonths = item.months_without_outbound;
      }
    }
    if (!chunk.items.length || index * 200 >= total) break;
    index += 1;
  }
  return { total, bounded, floorMonths, redistributable };
}

function renderDormants() {
  const manager = isManager(), root = $('#other-page');
  root.innerHTML = `<div class="dashboard-toolbar"><div><span class="eyebrow">Valorisation des stocks</span><p>Données au ${frDate(appState.dataDate)} · ancienneté depuis la dernière sortie</p></div><div class="dashboard-filters">${storeFilter('dormant-store', 'Magasin cédant', 'Tout le réseau')}<label>Sans sortie depuis<select id="dormant-months"><option value="6">Au moins 6 mois</option><option value="12" selected>Au moins 12 mois</option><option value="24">Au moins 24 mois</option></select></label>${categoryFilter('dormant-category')}</div></div><div id="dormant-content" aria-live="polite"></div>`;
  let page = 1;
  async function update() {
    const t = newTicket();
    $('#dormant-content').innerHTML = loadingBlock();
    try {
      const filters = { threshold_months: $('#dormant-months').value, store_id: scopedStore($('#dormant-store')?.value), category: $('#dormant-category').value };
      const [result, stats] = await Promise.all([
        api('/dormant-stock', { params: { ...filters, page, page_size: 25 } }),
        scanDormantPopulation(filters).catch(() => null),
      ]);
      if (!isCurrent(t)) return;
      const pageValue = result.items.reduce((n, r) => n + r.tied_up_value_excl_tax, 0);
      const suggestions = result.items.filter(r => r.redistribution);
      const boundedNote = stats && stats.bounded
        ? `dont ${num(stats.bounded, 0)} sans sortie connue (ancienneté bornée au premier mouvement, il y a ${num(stats.floorMonths, 0)} mois)`
        : 'Une référence dans un magasin';
      const redistributable = stats ? stats.redistributable : suggestions.length;
      const redistributableNote = stats
        ? `sur ${num(stats.total, 0)} ligne(s) dormante(s)`
        : 'Sur cette page';
      $('#dormant-content').innerHTML = `<div class="kpi-grid"><article class="kpi-card"><span>Lignes dormantes</span><strong>${num(result.pagination.total, 0)}</strong><small>${boundedNote}</small></article><article class="kpi-card kpi-alert"><span>Valeur immobilisée</span><strong class="kpi-money">${euro(result.total_value_excl_tax)}</strong><small>Quantité physique × PMP, tout le périmètre</small></article><article class="kpi-card"><span>Valeur de cette page</span><strong class="kpi-money">${euro(pageValue)}</strong><small>${result.items.length} ligne(s) affichée(s)</small></article><article class="kpi-card"><span>Redistributions suggérées</span><strong>${num(redistributable, 0)}</strong><small>${redistributableNote}</small></article></div>
      <section class="dashboard-panel"><div class="panel-title"><div><h2>${manager ? 'Les pièces dormantes de votre magasin' : 'Stocks dormants du réseau'}</h2><p>Classés par valeur immobilisée décroissante, puis magasin et référence.</p></div><span class="tag">${num(result.pagination.total, 0)} lignes</span></div>${result.items.length ? `<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Magasin</th><th>Dernière sortie</th><th>Ancienneté</th><th>Quantité</th><th>PMP</th><th>Valeur immobilisée</th><th>Redistribution</th></tr></thead><tbody>${result.items.map(r => `<tr><td><strong>${esc(r.description)}</strong><small>${esc(r.part_id)} · ${esc(CATEGORY_LABEL[r.category] || r.category || '—')}</small></td><td>${esc(r.store_id)}</td><td>${r.last_outbound_date ? frDate(r.last_outbound_date) : 'Aucune connue'}</td><td><span class="stock-state ${r.months_without_outbound >= 24 ? 'critical' : 'elevated'}">${num(r.months_without_outbound, 0)} mois</span></td><td>${num(r.quantity)}</td><td>${euro(r.weighted_avg_cost_eur)}</td><td><b>${euro(r.tied_up_value_excl_tax)}</b></td><td>${r.redistribution ? `<strong>→ ${esc(r.redistribution.target_store_id)}</strong><small>${esc(r.redistribution.reason)}</small><button type="button" class="table-action" data-open-part="${esc(r.part_id)}" data-store="${esc(r.redistribution.target_store_id)}">Lancer la cascade ↗</button>` : '<small>Aucun besoin actif dans le réseau</small>'}</td></tr>`).join('')}</tbody></table></div>` : emptyBlock('Aucun stock dormant sur ce périmètre', 'Essayez une autre famille ou un seuil d’ancienneté plus court.')}${pager(result.pagination, n => { page = n; update(); })}</section>
      ${metaSources(result.meta, '<p>Valeur immobilisée = stock physique × PMP, sur la quantité physique (réservée ou non). Sans sortie connue, l’ancienneté est un plancher borné au premier mouvement du pipeline, pas une mesure. Une redistribution n’est suggérée que si un magasin a des sorties sur la référence ou un équivalent dans les 365 derniers jours, qu’il est en tension et que le magasin cédant peut céder ; elle passe ensuite par la cascade et une validation humaine.</p>')}`;
      bindPartActions($('#dormant-content'));
    } catch (error) {
      if (isCurrent(t)) $('#dormant-content').innerHTML = errorBlock(error);
    }
  }
  ['#dormant-store', '#dormant-months', '#dormant-category'].forEach(id => $(id)?.addEventListener('change', () => { page = 1; update(); }));
  update();
}
