// Page Prévisions : sorties mensuelles réelles et projection à 1, 3 ou 6 mois.

// Le backend publie les points projetés en CUMUL (au pas k : μ·k ± z·s·√k).
// On les ramène à l'échelle mensuelle de l'historique : μ par mois, et
// μ ± z·s pour la fourchette d'un mois isolé. Le cumul reste dans `cumulative`.
function monthlySeries(series) {
  let step = 0;
  return series.map(p => {
    if (p.forecasted === null || p.forecasted === undefined) return p;
    step += 1;
    const monthly = p.forecasted / step;
    const width = p.high !== null && p.high !== undefined ? (p.high - p.forecasted) / Math.sqrt(step) : 0;
    return { period: p.period, actual: null, forecasted: monthly, low: Math.max(0, monthly - width), high: monthly + width, cumulative: p.forecasted };
  });
}

function forecastChart(series) {
  const values = series.flatMap(p => [p.actual, p.forecasted, p.high]).filter(v => v !== null && v !== undefined);
  const max = Math.max(5, ...values) * 1.1;
  const left = 56, right = 600, top = 20, bottom = 215;
  const step = series.length > 1 ? (right - left) / (series.length - 1) : 0;
  const x = i => left + i * step, y = n => bottom - n / max * (bottom - top);
  const line = key => series.map((p, i) => p[key] === null || p[key] === undefined ? null : [x(i), y(p[key])]).filter(Boolean);
  const actual = line('actual');
  const firstForecast = series.findIndex(p => p.forecasted !== null && p.forecasted !== undefined);
  let forecast = line('forecasted');
  // Relie la projection au dernier mois réel pour une lecture continue.
  if (firstForecast > 0 && series[firstForecast - 1].actual !== null) forecast = [[x(firstForecast - 1), y(series[firstForecast - 1].actual)], ...forecast];
  const bandPoints = series.map((p, i) => p.high === null || p.high === undefined ? null : i).filter(i => i !== null);
  const band = bandPoints.length ? bandPoints.map(i => `${x(i)},${y(series[i].high)}`).concat(bandPoints.slice().reverse().map(i => `${x(i)},${y(series[i].low ?? 0)}`)).join(' ') : '';
  const path = pts => pts.map(([px, py], i) => `${i ? 'L' : 'M'}${px},${py}`).join(' ');
  const label = series.map(p => `${p.period} : ${p.actual ?? p.forecasted}`).join(', ');
  return `<svg class="forecast-chart" viewBox="0 0 640 260" role="img" aria-label="Sorties mensuelles et prévision : ${esc(label)}"><title>Sorties mensuelles et prévision</title>${Array.from({ length: 5 }, (_, i) => { const n = max * i / 4; return `<line x1="${left}" x2="${right}" y1="${y(n)}" y2="${y(n)}" stroke="#e3e8e4"/><text x="${left - 8}" y="${y(n) + 4}" text-anchor="end">${num(n, 0)}</text>`; }).join('')}${band ? `<polygon points="${band}" fill="#efe7d6"/>` : ''}<path d="${path(actual)}" fill="none" stroke="#465237" stroke-width="2.5" stroke-linecap="round"/>${forecast.length ? `<path class="forecast-line" d="${path(forecast)}" fill="none" stroke="#bd995c" stroke-width="2.5" stroke-dasharray="6 5" stroke-linecap="round"/>` : ''}${series.map((p, i) => `<text x="${x(i)}" y="242" text-anchor="middle">${(series.length - 1 - i) % 2 === 0 ? esc(p.period.slice(2)) : ''}</text>`).join('')}</svg>`;
}

function renderForecasts() {
  const manager = isManager(), root = $('#other-page');
  root.innerHTML = `<div class="dashboard-toolbar"><div><span class="eyebrow">Planification des besoins</span><p>Projection à partir des sorties réelles · données au ${frDate(appState.dataDate)}</p></div><div class="dashboard-filters">${storeFilter('forecast-store', 'Magasin', 'Tout le réseau')}${categoryFilter('forecast-category')}</div></div><div class="forecast-horizons" role="group" aria-label="Horizon de prévision">${[1, 3, 6].map(h => `<button type="button" data-horizon="${h}" aria-pressed="${h === 3}" class="${h === 3 ? 'active' : ''}">${h} mois <span>${{ 1: 'Court terme', 3: 'Planification', 6: 'Anticipation' }[h]}</span></button>`).join('')}</div><div id="forecast-content" aria-live="polite"></div>`;
  let horizon = 3;
  async function update() {
    const t = newTicket();
    $('#forecast-content').innerHTML = loadingBlock();
    try {
      const result = await api('/forecasts', { params: { store_id: scopedStore($('#forecast-store')?.value), category: $('#forecast-category').value, horizon } });
      if (!isCurrent(t)) return;
      const item = result.items[0];
      if (!item) { $('#forecast-content').innerHTML = emptyBlock('Historique insuffisant', 'Aucune sortie ne permet d’estimer la consommation sur ce périmètre.'); return; }
      const [relLabel, relClass] = RELIABILITY[item.reliability] || [item.reliability, ''];
      const history = item.series.filter(p => p.actual !== null && p.actual !== undefined);
      const monthly = monthlySeries(item.series);
      const projected = monthly.filter(p => p.forecasted !== null && p.forecasted !== undefined);
      const avg = history.length ? history.reduce((n, p) => n + p.actual, 0) / history.length : null;
      $('#forecast-content').innerHTML = `<div class="kpi-grid"><article class="kpi-card"><span>Besoins à ${item.horizon_months} mois</span><strong>${num(item.forecasted_quantity, 1)}</strong><small>Pièces · consommation cumulée estimée</small></article><article class="kpi-card"><span>Moyenne mensuelle observée</span><strong>${num(avg, 1)}</strong><small>Sur ${history.length} mois complets</small></article><article class="kpi-card"><span>Fiabilité</span><strong class="confidence-word">${esc(relLabel)}</strong><small>Selon la régularité de l’historique</small></article><article class="kpi-card"><span>Fourchette mensuelle</span><strong>${projected.length ? `${num(projected[0].low, 0)} – ${num(projected[0].high, 0)}` : '—'}</strong><small>Fourchette à 80 %, écart MAD</small></article></div>
      <div class="dashboard-columns"><section class="dashboard-panel"><div class="panel-title"><div><h2>Sorties mensuelles et projection</h2><p>${manager ? esc(appState.user.store_id) : esc(item.scope.store_id || 'Tout le réseau')} · ${esc(CATEGORY_LABEL[item.scope.category] || 'Auto & Moto')}</p></div><span class="tag">Projection</span></div>${forecastChart(monthly)}<div class="forecast-legend"><span><i></i> Sorties réelles</span><span><i class="dashed"></i> Prévision mensuelle</span><span><i class="band"></i> Intervalle bas – haut (par mois)</span></div></section>
      <aside class="dashboard-panel"><div class="panel-title"><div><h2>Méthode</h2><p>Calcul du backend, sans retouche.</p></div></div><p class="forecast-method">${esc(item.method)}</p><div class="dashboard-tip"><span>${stockIcon('info')}</span><strong>Fiabilité ${esc(relLabel.toLowerCase())}</strong><p>${esc(item.reliability_reason)}</p><span class="stock-state ${relClass}">${esc(relLabel)}</span></div></aside></div>
      <section class="dashboard-panel dashboard-stock"><div class="panel-title"><div><h2>Détail par mois</h2><p>Horizon ${item.horizon_months} mois</p></div></div><div class="table-scroll"><table class="inventory-table"><thead><tr><th>Mois</th><th>Sorties réelles</th><th>Prévision du mois</th><th>Bas</th><th>Haut</th><th>Cumul prévu</th></tr></thead><tbody>${monthly.map(p => `<tr><td>${esc(p.period)}</td><td>${num(p.actual, 1)}</td><td>${num(p.forecasted, 1)}</td><td>${num(p.low, 1)}</td><td>${num(p.high, 1)}</td><td>${num(p.cumulative, 1)}</td></tr>`).join('')}</tbody></table></div></section>${metaSources(result.meta)}`;
    } catch (error) {
      if (isCurrent(t)) $('#forecast-content').innerHTML = errorBlock(error);
    }
  }
  root.querySelectorAll('[data-horizon]').forEach(button => button.addEventListener('click', () => {
    horizon = Number(button.dataset.horizon);
    root.querySelectorAll('[data-horizon]').forEach(b => { b.classList.toggle('active', b === button); b.setAttribute('aria-pressed', String(b === button)); });
    update();
  }));
  ['#forecast-store', '#forecast-category'].forEach(id => $(id)?.addEventListener('change', update));
  update();
}
