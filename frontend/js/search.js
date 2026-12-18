// Page Recherche & cascade : recherche de pièce, cascade de décision, validation humaine.
let currentTrace = null;
let searchTicket = 0;

function resetSearch() {
  currentTrace = null;
  $('#query').value = '';
  $('#quantity').value = '1';
  $('#part-results').innerHTML = '';
  $('#results').innerHTML = '';
}

// Ouvre la recherche depuis une autre page (alerte, stock, dormant, en-tête).
function openSearch(partOrText, storeId, quantity) {
  $('#query').value = partOrText;
  $('#query').setCustomValidity('');
  if (storeId && !isManager()) $('#store').value = storeId;
  if (quantity) $('#quantity').value = String(Math.max(1, Math.ceil(quantity)));
  if (!$('#quantity').checkValidity()) $('#quantity').value = '1';
  if (location.hash === '#recherche') navigate(); else location.hash = 'recherche';
  window.scrollTo({ top: 0, behavior: 'smooth' });
  searchParts();
}

function requestParams() {
  const quantity = Number($('#quantity').value);
  if (!Number.isInteger(quantity) || quantity < 1) { $('#quantity').reportValidity(); return null; }
  const query = $('#query').value.trim();
  if (!query) { $('#query').setCustomValidity('Indiquez une pièce ou une référence.'); $('#query').reportValidity(); return null; }
  $('#query').setCustomValidity('');
  return { query, quantity, store: scopedStore($('#store').value) };
}

async function searchParts() {
  const request = requestParams();
  if (!request) return;
  const ticket = ++searchTicket;
  $('#results').innerHTML = '';
  $('#part-results').innerHTML = loadingBlock('Recherche de la pièce…');
  try {
    const result = await api('/parts/search', { params: { q: request.query, store_id: request.store, page_size: 20 } });
    if (ticket !== searchTicket) return;
    const exact = result.items.find(p => p.part_id.toLowerCase() === request.query.toLowerCase());
    if (exact) { $('#part-results').innerHTML = ''; runCascade(exact.part_id); return; }
    if (!result.items.length) {
      $('#part-results').innerHTML = `<div class="data-card empty"><h2>Aucune pièce trouvée</h2><p>Aucune référence ni désignation ne correspond à « ${esc(request.query)} ». Essayez une référence complète ou un autre mot-clé.</p></div>`;
      return;
    }
    if (result.items.length === 1) { $('#part-results').innerHTML = ''; runCascade(result.items[0].part_id); return; }
    $('#part-results').innerHTML = `<section class="dashboard-panel part-picker"><div class="panel-title"><div><h2>Choisissez la pièce</h2><p>${num(result.pagination.total, 0)} pièce(s) correspondent à « ${esc(request.query)} »${result.pagination.total > result.items.length ? ` · ${result.items.length} premières affichées` : ''}.</p></div></div><div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Type</th><th>Disponible à ${esc(request.store)}</th><th><span class="sr-only">Action</span></th></tr></thead><tbody>${result.items.map(p => `<tr><td><strong>${esc(p.description)}</strong><small>${esc(p.part_id)} · ${esc(CATEGORY_LABEL[p.category] || p.category || '—')}</small></td><td>${esc(p.manufacturer_type || '—')}</td><td><b>${num(p.available_stock)}</b></td><td><button type="button" class="table-action" data-cascade="${esc(p.part_id)}">Lancer la cascade ↗</button></td></tr>`).join('')}</tbody></table></div></section>`;
    $('#part-results').querySelectorAll('[data-cascade]').forEach(button => button.addEventListener('click', () => runCascade(button.dataset.cascade)));
  } catch (error) {
    if (ticket === searchTicket) $('#part-results').innerHTML = errorBlock(error);
  }
}

async function runCascade(partId) {
  const request = requestParams();
  if (!request) return;
  const ticket = ++searchTicket;
  currentTrace = null;
  $('#results').innerHTML = loadingBlock('Analyse du stock local, du réseau et des fournisseurs…');
  // Le résultat s'affiche sous la liste des pièces : on l'amène à l'écran,
  // sinon le clic sur « Lancer la cascade » semble ne rien faire.
  $('#results').scrollIntoView({ behavior: 'smooth', block: 'start' });
  try {
    const trace = await api('/cascade', { method: 'POST', body: { store_id: request.store, part_id: partId, quantity: request.quantity } });
    if (ticket !== searchTicket) return;
    currentTrace = trace;
    renderTrace(trace);
    $('#results').scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    if (ticket === searchTicket) $('#results').innerHTML = errorBlock(error);
  }
}

function stage(n, title, subtitle, status, body, kind = '') {
  return `<article class="stage ${kind === 'success' ? 'top-choice' : ''}"><div class="stage-top"><span class="number">${n}</span><div><h3>${title}</h3><small>${subtitle}</small></div><span class="status ${kind}">${status}</span></div><div class="stage-body">${body}</div></article>`;
}
function calculationText(calc) {
  if (!calc) return '';
  const inputs = Object.entries(calc.inputs || {}).map(([k, v]) => `${esc(k)} = ${esc(typeof v === 'object' ? JSON.stringify(v) : v)}`).join(' · ');
  return `<p><code>${esc(calc.formula)}</code><br>${inputs}<br>Résultat : ${esc(typeof calc.result === 'object' ? JSON.stringify(calc.result) : calc.result)}</p>`;
}

const LEVEL1_STATUS = { covered: ['Disponible', 'success'], partial: ['Quantité insuffisante', 'warning'], insufficient: ['Indisponible', 'warning'] };
const LEVEL2_STATUS = { covered: ['Solution trouvée', 'success'], partial: ['Couverture partielle', 'warning'], no_candidate: ['Aucun magasin cédant', ''], not_evaluated: ['Non nécessaire', ''] };
const OPTION_LABEL = {
  local_stock: ['Utiliser le stock local', 'La pièce est disponible dans votre magasin.'],
  transfer: ['Privilégier le réseau', 'Une pièce disponible ailleurs, une commande évitée.'],
  supplier_order: ['Commander au meilleur score', 'Le réseau ne couvre pas ce besoin. Une offre externe est proposée.'],
  none: ['Aucune solution', 'Ni le réseau ni les fournisseurs ne couvrent cette demande.']
};

function renderTrace(trace) {
  const [l1, l2, l3] = [1, 2, 3].map(n => trace.levels.find(l => l.level === n));
  const rec = trace.recommendation, req = trace.request;
  const q = req.quantity, plural = q > 1 ? 's' : '';
  let stages = '';
  if (l1) {
    const [label, kind] = LEVEL1_STATUS[l1.status] || [l1.status, ''];
    const eq = l1.evaluated_equivalents.length > 1 ? `<table class="mini-table"><thead><tr><th>Référence évaluée</th><th>Type</th><th>Disponible</th></tr></thead><tbody>${l1.evaluated_equivalents.map(e => `<tr><td>${esc(e.part_id)}</td><td>${esc(e.manufacturer_type || '—')}</td><td>${num(e.available_stock)}</td></tr>`).join('')}</tbody></table>` : '';
    stages += stage('01', 'Stock local', `Vérification du magasin ${esc(req.store_id)}`, label,
      `<p>${l1.status === 'covered' ? `<strong>${num(l1.covered_quantity)} pièce(s) couvertes</strong> par votre stock. Le besoin peut être servi immédiatement.` : l1.covered_quantity > 0 ? `Le stock local couvre ${num(l1.covered_quantity)} pièce(s) sur ${num(l1.requested_quantity)}.` : 'Aucune pièce disponible sur la référence exacte ou ses équivalents.'}</p><div class="stock-line"><span>Référence exacte <b>${num(l1.exact_available_stock)}</b></span><span>Demandé <b>${num(l1.requested_quantity)}</b></span><span>Couvert <b>${num(l1.covered_quantity)}</b></span></div>${eq}`, kind);
  }
  if (l2) {
    const [label, kind] = LEVEL2_STATUS[l2.status] || [l2.status, ''];
    const body = l2.status === 'not_evaluated' ? '<p>Votre stock couvre déjà cette demande.</p>'
      : l2.candidates.length ? `<table class="mini-table"><thead><tr><th>Magasin cédant</th><th>Disponible</th><th>Cessible</th><th>Proposé</th><th>Délai</th><th>Coût</th></tr></thead><tbody>${l2.candidates.map((c, i) => `<tr class="${i === 0 ? 'best' : ''}"><td>${esc(c.store_id)}${c.part_id !== req.part_id ? `<small> · ${esc(c.part_id)}</small>` : ''}${c.donor_stockout_risk ? ' ⚠' : ''}</td><td>${num(c.available_stock)}</td><td>${num(c.transferable_quantity)}</td><td>${num(c.proposed_quantity)}</td><td>${num(c.transfer_days)} j</td><td>${euro(c.total_transfer_cost)}</td></tr>`).join('')}</tbody></table>`
        : '<p>Aucun autre magasin ne peut céder cette pièce tout en préservant son stock de sécurité.</p>';
    stages += stage('02', 'Mutualisation inter-magasins', 'Recherche d’un excédent dans le réseau', label, body, l2.status === 'covered' ? 'success' : kind === 'warning' ? 'warning' : '');
  }
  if (l3) {
    const recommended = rec.option === 'supplier_order';
    const body = l3.status === 'no_offers' ? '<p>Aucune offre fournisseur pour cette pièce ni ses équivalents.</p>'
      : `<table class="mini-table"><thead><tr><th>Fournisseur</th><th>Pièce</th><th>Total HT</th><th>Délai</th><th>Score</th></tr></thead><tbody>${l3.offers.slice(0, 6).map(o => `<tr class="${o.rank === 1 ? 'best' : ''}"><td>${esc(o.supplier_id)}${o.rank === 1 ? ' ↗' : ''}</td><td>${esc(o.part_id)}<small> · ${num(o.ordered_quantity)} u.</small></td><td>${euro(o.total_price_excl_tax)}</td><td>${num(o.delivery_days)} j</td><td>${num(o.score, 1)}/100</td></tr>`).join('')}</tbody></table>${l3.offers.length > 6 ? `<p class="result-note">${l3.offers.length - 6} autre(s) offre(s) moins bien classée(s).</p>` : ''}`;
    stages += stage('03', 'Comparateur fournisseurs', 'Prix total HT · délai · disponibilité', l3.status === 'no_offers' ? 'Aucune offre' : recommended ? 'Solution recommandée' : 'Alternative comparée', body, recommended ? 'success' : '');
  }
  const [title, subtitle] = OPTION_LABEL[rec.option] || [rec.option, ''];
  const cmp = rec.comparison;
  const actionable = rec.option === 'transfer' || rec.option === 'supplier_order';
  const money = cmp && rec.option === 'transfer' ? euro(cmp.savings_excl_tax) : euro(rec.total_cost_excl_tax ?? 0);
  const moneyLabel = cmp && rec.option === 'transfer' ? 'd’achat externe évité, net du transport' : rec.option === 'supplier_order' ? 'HT · coût d’achat estimé' : 'de dépense externe';
  const calcs = trace.levels.map(l => l.calculation ? `<p><strong>Niveau ${l.level}</strong></p>${calculationText(l.calculation)}` : '').join('') + (cmp?.calculation ? `<p><strong>Transfert ou achat</strong></p>${calculationText(cmp.calculation)}` : '');
  $('#results').innerHTML = `<div class="result-heading"><div><h2>Résultat de la recherche</h2><p>${esc(req.store_id)} <span class="sep">/</span> ${num(q)} pièce${plural} demandée${plural} <span class="sep">/</span> ${esc(req.part_id)}</p></div><span class="tag">Trace ${esc(trace.trace_id)}</span></div><div id="validation-message"></div><div class="result-layout"><div class="cascade">${stages}</div><aside class="summary"><div class="summary-head"><div class="eyebrow">Recommandation</div><h3>${esc(title)}</h3><p>${esc(subtitle)}</p></div><div class="summary-content"><div class="money">${money} <small>HT</small></div><div class="money-label">${moneyLabel}</div><dl><dt>${rec.option === 'supplier_order' ? 'Fournisseur' : rec.option === 'transfer' ? 'Magasin cédant' : 'Magasin'}</dt><dd>${esc(rec.source_id || '—')}</dd><dt>Pièce</dt><dd>${esc(rec.part_id || req.part_id)}</dd><dt>Quantité proposée</dt><dd>${num(rec.quantity)}</dd>${cmp ? `<dt>Délai</dt><dd>${num(cmp.transfer_days)} j contre ${num(cmp.purchase_lead_days)} j (achat ${esc(cmp.reference_supplier_id)})</dd>` : ''}<dt>Coût HT</dt><dd>${euro(rec.total_cost_excl_tax)}</dd></dl><p class="rationale">${esc(rec.rationale)}</p>${actionable ? `<button class="primary" id="validate-button">${rec.option === 'transfer' ? `Envoyer la demande à ${esc(rec.source_id)}` : 'Valider la commande'} <span>→</span></button>` : ''}<div class="human-note"><span>${stockIcon('human')}</span><span>${rec.option === 'transfer' ? `${esc(rec.source_id)} reçoit la demande et l’accepte ou la refuse.<br>Les stocks sont mis à jour à l’acceptation.` : 'Votre validation reste nécessaire.<br>Aucune opération automatique.'}</span></div><details class="trace"><summary>Sources et calculs</summary>${calcs}<p>Données au ${frDate(trace.meta.data_date)} · règles v${esc(trace.meta.rules_version)} · ${trace.meta.sources.map(esc).join(', ')}.</p></details></div></aside></div><div class="result-note">Validation humaine obligatoire · Aucune commande ni expédition automatique</div>`;
  $('#validate-button')?.addEventListener('click', () => {
    const transfer = rec.option === 'transfer';
    $('#confirm-title').textContent = transfer ? `Envoyer la demande à ${rec.source_id} ?` : 'Valider cette proposition ?';
    $('#confirm-submit').textContent = transfer ? 'Envoyer la demande' : 'Valider la proposition';
    $('#confirm-note').textContent = transfer
      ? `La demande arrive dans l’espace de ${rec.source_id}, qui l’accepte ou la refuse. Si elle est acceptée, les pièces sont retirées de son stock et ajoutées au vôtre.`
      : 'La proposition est enregistrée et validée à votre nom. Aucune commande ni expédition n’est déclenchée automatiquement.';
    $('#confirm-description').textContent = `${transfer ? `Transfert de ${rec.source_id} vers ${req.store_id}` : `Commande auprès de ${rec.source_id}`} : ${num(rec.quantity)} × ${rec.part_id}, coût estimé ${euro(rec.total_cost_excl_tax)} HT.`;
    $('#confirm-comment').value = '';
    $('#confirm-dialog').returnValue = '';
    $('#confirm-dialog').showModal();
  });
}

async function submitProposal() {
  const trace = currentTrace, rec = trace?.recommendation, button = $('#validate-button');
  if (!trace || !button) return;
  const comment = $('#confirm-comment').value.trim() || undefined;
  button.disabled = true;
  button.textContent = 'Enregistrement…';
  try {
    const proposal = await api('/proposals', { method: 'POST', body: { trace_id: trace.trace_id, option: rec.option, source_id: rec.source_id, comment } });
    if (rec.option === 'transfer') {
      // Le magasin cédant décide : la demande part dans son espace, en attente.
      if (currentTrace !== trace) return;
      $('#validation-message').innerHTML = `<div class="success-banner" role="status">Demande envoyée à ${esc(proposal.source_id)} : ${num(proposal.quantity, 0)} × ${esc(proposal.part_id)}. Vous suivrez sa réponse dans « Demandes de transfert ».</div>`;
      button.textContent = 'Demande envoyée';
      return;
    }
    const decided = await api(`/proposals/${encodeURIComponent(proposal.proposal_id)}/validate`, { method: 'POST', body: { comment } });
    if (currentTrace !== trace) return;
    $('#validation-message').innerHTML = `<div class="success-banner" role="status">Proposition ${esc(decided.proposal_id)} validée par ${esc(decided.decided_by)} le ${new Date(decided.decided_at).toLocaleString('fr-FR')}. Aucune commande ni expédition n’est déclenchée automatiquement.</div>`;
    button.textContent = 'Proposition validée';
  } catch (error) {
    if (currentTrace !== trace) return;
    $('#validation-message').innerHTML = errorBlock(error);
    button.disabled = false;
    button.innerHTML = 'Réessayer la validation <span>→</span>';
  }
}

$('#search-form').addEventListener('submit', event => { event.preventDefault(); searchParts(); });
$('#query').addEventListener('input', () => $('#query').setCustomValidity(''));
$('#confirm-dialog').addEventListener('close', () => { if ($('#confirm-dialog').returnValue === 'confirm') submitProposal(); });
