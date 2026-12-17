// Page Tableau de bord : KPIs, alertes prioritaires, répartition par criticité.
function alertTable(items, { compact = false } = {}) {
  if (!items.length) return emptyBlock('Aucune alerte sur ce périmètre', 'Les stocks affichés couvrent leurs besoins jusqu’au prochain réapprovisionnement.');
  return `<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Magasin</th><th>Criticité</th><th>Disponible</th><th>Couverture</th>${compact ? '' : '<th>Conso. / jour</th><th>Délai réappro.</th>'}<th>Action suggérée</th><th><span class="sr-only">Action</span></th></tr></thead><tbody>${items.map(a => `<tr><td><strong>${esc(a.description)}</strong><small>${esc(a.part_id)} · ${esc(CATEGORY_LABEL[a.category] || a.category || '—')}</small></td><td>${esc(a.store_id)}</td><td>${criticalityTag(a.criticality)}</td><td><b>${num(a.available_stock)}</b></td><td>${num(a.coverage_days, 1)} j</td>${compact ? '' : `<td>${num(a.avg_daily_consumption, 4)}</td><td>${num(a.replenishment_lead_days, 1)} j</td>`}<td>${esc(SUGGESTED_ACTION[a.suggested_action] || '—')}</td><td><button type="button" class="table-action" data-open-part="${esc(a.part_id)}" data-store="${esc(a.store_id)}">Résoudre ↗</button></td></tr>`).join('')}</tbody></table></div>`;
}
function bindPartActions(root) {
  root.querySelectorAll('[data-open-part]').forEach(button => button.addEventListener('click', () => openSearch(button.dataset.openPart, button.dataset.store, button.dataset.quantity)));
}

function renderDashboard(ticket) {
  const manager = isManager();
  const root = $('#dashboard-page');
  root.innerHTML = `<div class="dashboard-toolbar"><div><span class="eyebrow">${manager ? 'Pilotage du magasin' : 'Pilotage du réseau'}</span><p>Données au ${frDate(appState.dataDate)}</p></div><div class="dashboard-filters">${storeFilter('dashboard-store')}${categoryFilter('dashboard-category')}</div></div><div id="dashboard-content" aria-live="polite"></div>`;
  async function update() {
    const t = newTicket();
    const params = { store_id: scopedStore($('#dashboard-store')?.value), category: $('#dashboard-category').value };
    $('#dashboard-content').innerHTML = loadingBlock();
    try {
      const [summary, alerts] = await Promise.all([
        api('/dashboard/summary', { params }),
        api('/alerts', { params: { ...params, page_size: 8 } })
      ]);
      if (!isCurrent(t)) return;
      const a = summary.alerts, totalAlerts = a.critical + a.high + a.moderate;
      const share = n => totalAlerts ? n / totalAlerts * 100 : 0;
      $('#dashboard-content').innerHTML = `<div class="kpi-grid"><article class="kpi-card"><span>Valeur du stock</span><strong class="kpi-money">${euro(summary.stock_value_excl_tax)}</strong><small>HT · quantité × PMP</small></article><article class="kpi-card kpi-alert"><span>Alertes à traiter</span><strong>${num(totalAlerts, 0)}</strong><small>${num(a.critical, 0)} critique(s) · ${num(a.high, 0)} élevée(s) · ${num(a.moderate, 0)} modérée(s)</small></article><article class="kpi-card"><span>Stock dormant ≥ ${summary.dormant_stock.threshold_months} mois</span><strong class="kpi-money">${euro(summary.dormant_stock.tied_up_value_excl_tax)}</strong><small>${num(summary.dormant_stock.reference_count, 0)} ligne(s) pièce / magasin</small></article><article class="kpi-card"><span>Économies potentielles</span><strong class="kpi-money">${euro(summary.potential_savings_excl_tax)}</strong><small>Transferts plutôt qu’achats</small></article></div>
      <div class="dashboard-columns"><section class="dashboard-panel"><div class="panel-title"><div><h2>Les alertes prioritaires</h2><p>${manager ? 'Les points d’attention de votre magasin.' : 'Les ruptures anticipées dans les magasins sélectionnés.'}</p></div><a href="#alertes">Tout voir (${num(alerts.pagination.total, 0)}) ↗</a></div>${alertTable(alerts.items, { compact: true })}</section>
      <aside class="dashboard-panel network-overview"><div class="panel-title"><div><h2>Répartition des alertes</h2><p>Par niveau de criticité.</p></div></div>${[['CRITICAL', a.critical], ['HIGH', a.high], ['MODERATE', a.moderate]].map(([key, n]) => `<div class="store-health"><div><strong>${CRITICALITY[key][0]}</strong><span>${num(n, 0)} alerte${n > 1 ? 's' : ''}</span></div><div class="health-bar health-${CRITICALITY[key][1]}" role="img" aria-label="${n} alertes ${CRITICALITY[key][0]}"><span style="width:${share(n)}%"></span></div></div>`).join('')}<div class="dashboard-tip"><span>${stockIcon('network')}</span><strong>Avant de commander</strong><p>Consultez la cascade pour vérifier les excédents compatibles du réseau avant de préparer une commande.</p><a href="#recherche">Rechercher une pièce →</a></div></aside></div>
      ${metaSources(summary.meta, '<p>Critique : couverture inférieure au délai de réapprovisionnement. Élevée : couverture inférieure à 1,5 × ce délai. Modérée : disponible sous le seuil minimal avec au moins une sortie sur 12 mois.</p>')}`;
      bindPartActions($('#dashboard-content'));
    } catch (error) {
      if (isCurrent(t)) $('#dashboard-content').innerHTML = errorBlock(error);
    }
  }
  $('#dashboard-store')?.addEventListener('change', update);
  $('#dashboard-category').addEventListener('change', update);
  update();
}
