// Page Demandes de transfert : le magasin cédant accepte ou refuse les demandes reçues ;
// le magasin demandeur suit ses demandes envoyées. L’acceptation met les stocks à jour.

const PROPOSAL_STATUS = {
  pending: ['En attente', 'elevated'],
  approved: ['Acceptée', 'healthy'],
  rejected: ['Refusée', 'critical']
};

function proposalStatusTag(status) {
  const [label, cls] = PROPOSAL_STATUS[status] || [status, ''];
  return `<span class="stock-state ${cls}">${esc(label)}</span>`;
}

function proposalDecision(p) {
  if (p.status === 'pending') return '';
  const when = p.decided_at ? new Date(p.decided_at).toLocaleString('fr-FR') : '';
  return `<small>${esc(p.decided_by || '')}${when ? ` · ${esc(when)}` : ''}${p.decision_comment ? ` · « ${esc(p.decision_comment)} »` : ''}</small>`;
}

function proposalRows(items, { actions }) {
  return items.map(p => {
    const asked = p.history?.[0]?.comment;
    const buttons = actions && p.status === 'pending'
      ? `<button type="button" class="table-action" data-accept="${esc(p.proposal_id)}">Accepter</button><button type="button" class="table-action" data-refuse="${esc(p.proposal_id)}">Refuser</button>`
      : proposalDecision(p);
    return `<tr><td><strong>${esc(p.part_id)}</strong><small>${new Date(p.created_at).toLocaleString('fr-FR')}${asked ? ` · « ${esc(asked)} »` : ''}</small></td><td>${esc(p.source_id)} → ${esc(p.requesting_store_id)}</td><td><b>${num(p.quantity, 0)}</b></td><td>${euro(p.total_cost_excl_tax)}</td><td>${proposalStatusTag(p.status)}</td><td class="row-actions">${buttons}</td></tr>`;
  }).join('');
}

function proposalTable(items, options, emptyTitle, emptyText) {
  if (!items.length) return emptyBlock(emptyTitle, emptyText);
  return `<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce</th><th>Cédant → demandeur</th><th>Quantité</th><th>Coût transfert HT</th><th>Statut</th><th>${options.actions ? 'Décision' : 'Réponse'}</th></tr></thead><tbody>${proposalRows(items, options)}</tbody></table></div>`;
}

// Fenêtre de décision propre à l’application. Résout le commentaire saisi ('' si vide),
// ou null si la personne annule. Le motif est obligatoire pour un refus.
function askTransferDecision(p, action) {
  const dialog = $('#transfer-dialog'), comment = $('#transfer-dialog-comment');
  const accept = action === 'validate';
  const what = p ? `${num(p.quantity, 0)} × ${p.part_id}` : 'ces pièces';
  $('#transfer-dialog-icon').innerHTML = stockIcon(accept ? 'transfer' : 'close');
  $('#transfer-dialog-title').textContent = accept ? 'Accepter ce transfert ?' : 'Refuser cette demande ?';
  $('#transfer-dialog-description').textContent = p
    ? `${p.requesting_store_id} demande ${what} à ${p.source_id}.`
    : '';
  $('#transfer-dialog-label').textContent = accept ? 'Commentaire (facultatif)' : 'Motif du refus (obligatoire)';
  $('#transfer-dialog-note').textContent = accept
    ? `Dès votre accord, ${what} sont retirées du stock de ${p?.source_id ?? 'votre magasin'} et ajoutées à celui de ${p?.requesting_store_id ?? 'du demandeur'}. Une sortie et une entrée sont inscrites dans les mouvements.`
    : `Aucun stock n’est modifié. ${p?.requesting_store_id ?? 'Le magasin demandeur'} verra votre motif dans ses demandes envoyées.`;
  $('#transfer-dialog-submit').textContent = accept ? 'Accepter le transfert' : 'Refuser la demande';
  comment.value = '';
  comment.required = !accept;
  dialog.returnValue = '';
  dialog.showModal();
  if (!accept) comment.focus();
  return new Promise(resolve => {
    dialog.addEventListener('close', () => {
      resolve(dialog.returnValue === 'confirm' ? comment.value.trim() : null);
    }, { once: true });
  });
}

async function refreshTransferBadge() {
  try {
    const result = await api('/proposals', { params: { box: 'incoming', status: 'pending' } });
    $('#transfer-badge').textContent = result.pending_incoming ? num(result.pending_incoming, 0) : '';
    return result.pending_incoming;
  } catch {
    $('#transfer-badge').textContent = '';
    return null;
  }
}

function renderTransfers(ticket) {
  const manager = isManager(), root = $('#other-page');
  root.innerHTML = `<div id="transfer-message" aria-live="polite"></div><div id="transfer-content" aria-live="polite">${loadingBlock()}</div>`;
  let shown = new Map();

  async function update() {
    try {
      const transfersOnly = list => list.filter(p => p.type === 'transfer');
      const [incoming, outgoing] = manager
        ? await Promise.all([
          api('/proposals', { params: { box: 'incoming' } }),
          api('/proposals', { params: { box: 'outgoing' } })
        ])
        : [await api('/proposals'), null];
      if (!isCurrent(ticket)) return;
      $('#transfer-badge').textContent = incoming.pending_incoming ? num(incoming.pending_incoming, 0) : '';
      const received = transfersOnly(incoming.items);
      const pending = received.filter(p => p.status === 'pending');
      const done = received.filter(p => p.status !== 'pending');
      const receivedTitle = manager ? `Demandes reçues par ${esc(appState.user.store_id)}` : 'Demandes de transfert du réseau';
      const sent = outgoing ? transfersOnly(outgoing.items) : [];
      shown = new Map(received.map(p => [p.proposal_id, p]));
      $('#transfer-content').innerHTML = `<section class="dashboard-panel"><div class="panel-title"><div><h2>${receivedTitle}</h2><p>Accepter une demande retire les pièces de votre stock et les ajoute à celui du magasin demandeur.</p></div><span class="tag">${num(pending.length, 0)} à traiter</span></div>${proposalTable(pending, { actions: true }, 'Aucune demande en attente', 'Les demandes de transfert des autres magasins apparaîtront ici.')}</section>
      ${manager ? `<section class="dashboard-panel"><div class="panel-title"><div><h2>Mes demandes envoyées</h2><p>Les demandes de votre magasin et la réponse du magasin cédant.</p></div><span class="tag">${num(sent.length, 0)}</span></div>${proposalTable(sent, { actions: false }, 'Aucune demande envoyée', 'Lancez une recherche : quand le réseau peut vous céder la pièce, envoyez la demande au magasin cédant.')}</section>` : ''}
      ${done.length ? `<section class="dashboard-panel"><div class="panel-title"><div><h2>Demandes déjà traitées</h2></div></div>${proposalTable(done, { actions: false }, '', '')}</section>` : ''}`;
      $('#transfer-content').querySelectorAll('[data-accept]').forEach(b => b.addEventListener('click', () => decide(b, 'validate')));
      $('#transfer-content').querySelectorAll('[data-refuse]').forEach(b => b.addEventListener('click', () => decide(b, 'reject')));
    } catch (error) {
      if (isCurrent(ticket)) $('#transfer-content').innerHTML = errorBlock(error);
    }
  }

  async function decide(button, action) {
    const id = button.dataset.accept || button.dataset.refuse;
    const proposal = shown.get(id);
    const comment = await askTransferDecision(proposal, action);
    if (comment === null) return;
    const body = comment ? { comment } : undefined;
    button.closest('td').querySelectorAll('button').forEach(b => { b.disabled = true; });
    try {
      const p = await api(`/proposals/${encodeURIComponent(id)}/${action}`, { method: 'POST', body });
      if (!isCurrent(ticket)) return;
      $('#transfer-message').innerHTML = p.status === 'approved'
        ? `<div class="success-banner" role="status">Transfert accepté : ${num(p.quantity, 0)} × ${esc(p.part_id)} passent de ${esc(p.source_id)} à ${esc(p.requesting_store_id)}. Les stocks sont mis à jour.</div>`
        : `<div class="success-banner" role="status">Demande refusée. ${esc(p.requesting_store_id)} verra votre motif.</div>`;
      update();
    } catch (error) {
      if (!isCurrent(ticket)) return;
      $('#transfer-message').innerHTML = errorBlock(error);
      update();
    }
  }

  update();
}

// Un motif fait seulement d’espaces ne compte pas : la fenêtre reste ouverte.
$('#transfer-dialog-form').addEventListener('submit', event => {
  const comment = $('#transfer-dialog-comment');
  if (event.submitter?.value !== 'confirm' || !comment.required || comment.value.trim()) return;
  event.preventDefault();
  comment.setCustomValidity('Indiquez le motif du refus.');
  comment.reportValidity();
});
$('#transfer-dialog-comment').addEventListener('input', event => event.target.setCustomValidity(''));
