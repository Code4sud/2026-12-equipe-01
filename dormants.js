const dormantDate = '2026-12-17';
// Historique et PMP fictifs, communs aux vues de stock et à l’analyse des dormants.
const dormantFacts = {
  'MAG_01/AUTO-018':{lastOut:'2025-08-02',pmp:9.5,monthly:0},
  'MAG_02/AUTO-018':{lastOut:'2026-12-12',pmp:9.5,monthly:6},
  'MAG_03/AUTO-018':{lastOut:'2024-09-10',pmp:9.5,monthly:0},
  'MAG_03/MOTO-001':{lastOut:'2025-10-04',pmp:29,monthly:0},
  'MAG_02/MOTO-001':{lastOut:'2026-12-14',pmp:29,monthly:4},
  'MAG_01/MOTO-001':{lastOut:'2026-12-10',pmp:29,monthly:4}
};
function dormantMonths(date,asOf=dormantDate) {
  const a=new Date(asOf+'T00:00:00Z'), b=new Date(date+'T00:00:00Z');
  return Math.max(0,(a.getUTCFullYear()-b.getUTCFullYear())*12+a.getUTCMonth()-b.getUTCMonth()-(a.getUTCDate()<b.getUTCDate()?1:0));
}
function dormantRows(profile,store='all',months=12,category='all') {
  return inventoryScope(profile,store,category).map(row=>({...row,...dormantFacts[`${row.store}/${row.ref}`]})).filter(row=>row.lastOut&&row.physical>0&&dormantMonths(row.lastOut)>=months).map(row=>({...row,months:dormantMonths(row.lastOut),value:row.physical*row.pmp,cessible:Math.max(0,row.available-row.safety)}));
}
function redistributionPlans() {
  // Allocation globale : une même demande cible ne reçoit pas plusieurs fois sa quantité.
  const capacity=new Map();
  demoInventory.forEach(row=>{
    const fact=dormantFacts[`${row.store}/${row.ref}`];
    if(fact?.monthly>0) capacity.set(`${row.store}/${row.ref}`,Math.max(0,Math.ceil(fact.monthly*3)-row.available));
  });
  const plans=[];
  dormantRows({role:'central'},'all',6).sort((a,b)=>b.months-a.months).forEach(source=>{
    let remaining=source.cessible;
    demoInventory.filter(r=>r.ref===source.ref&&r.store!==source.store).forEach(target=>{
      const key=`${target.store}/${target.ref}`,need=capacity.get(key)||0;
      const qty=Math.min(remaining,need);
      if(!qty)return;
      plans.push({id:`${source.store}-${target.store}-${source.ref}`,source:source.store,target:target.store,ref:source.ref,label:source.label,qty,pmp:source.pmp,value:qty*source.pmp,before:source.available,after:source.available-qty,safety:source.safety,monthly:dormantFacts[key].monthly,need});
      capacity.set(key,need-qty);remaining-=qty;
    });
  });
  // Le stock restant est calculé après l’ensemble des propositions du magasin cédant.
  plans.forEach(p=>p.after=p.before-plans.filter(x=>x.source===p.source&&x.ref===p.ref).reduce((n,x)=>n+x.qty,0));
  return plans;
}
const dormantApprovals=new Set();
function renderDormants() {
  const manager=activeProfile.role==='responsable',root=$('#other-page');
  root.innerHTML=`<div class="dashboard-toolbar"><div><span class="eyebrow">Valorisation des stocks</span><p>Situation fictive au 17 décembre 2026 · Dernière sortie connue</p></div><div class="dashboard-filters">${manager?'':`<label>Magasin cédant<select id="dormant-store"><option value="all">Tout le réseau</option>${['MAG_01','MAG_02','MAG_03'].map(id=>`<option>${id}</option>`).join('')}</select></label>`}<label>Sans sortie depuis<select id="dormant-months"><option value="6">Au moins 6 mois</option><option value="12" selected>Au moins 12 mois</option><option value="24">Au moins 24 mois</option></select></label><label>Famille<select id="dormant-category"><option value="all">Auto & Moto</option><option value="AUTO">Automobile</option><option value="MOTO">Moto</option></select></label></div></div><div id="dormant-content" aria-live="polite"></div>`;
  function update(){
    const rows=dormantRows(activeProfile,$('#dormant-store')?.value||'all',Number($('#dormant-months').value),$('#dormant-category').value);
    const plans=redistributionPlans().filter(p=>rows.some(r=>r.store===p.source&&r.ref===p.ref));
    const total=rows.reduce((n,r)=>n+r.value,0),qty=rows.reduce((n,r)=>n+r.physical,0),redistributed=plans.reduce((n,p)=>n+p.value,0);
    $('#dormant-content').innerHTML=`<div class="kpi-grid"><article class="kpi-card"><span>Lignes dormantes</span><strong>${rows.length}</strong><small>Une référence dans un magasin</small></article><article class="kpi-card"><span>Pièces immobilisées</span><strong>${qty}</strong><small>Stock physique du périmètre</small></article><article class="kpi-card kpi-alert"><span>Valeur immobilisée</span><strong class="kpi-money">${euro(total)}</strong><small>Quantité physique × PMP</small></article><article class="kpi-card"><span>Valeur à redistribuer</span><strong class="kpi-money">${euro(redistributed)}</strong><small>Potentiel proposé · aucune économie réalisée</small></article></div>
    <section class="dashboard-panel"><div class="panel-title"><div><h2>${manager?'Les pièces dormantes de votre magasin':'Stocks dormants du réseau'}</h2><p>Ancienneté calculée en mois révolus, depuis la dernière sortie.</p></div><span class="tag">${rows.length} lignes</span></div>${rows.length?`<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Magasin</th><th>Dernière sortie</th><th>Ancienneté</th><th>Physique / réservé</th><th>PMP</th><th>Valeur immobilisée</th></tr></thead><tbody>${rows.map(r=>`<tr><td><strong>${r.label}</strong><small>${r.ref} · ${r.category}</small></td><td>${r.store}</td><td>${r.lastOut.split('-').reverse().join('/')}</td><td><span class="stock-state ${r.months>=24?'critical':'elevated'}">${r.months} mois</span></td><td>${r.physical} / ${r.reserved}</td><td>${euro(r.pmp)}</td><td><b>${euro(r.value)}</b></td></tr>`).join('')}</tbody></table></div>`:'<div class="dashboard-empty"><span><svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg></span><h3>Aucun stock dormant sur ce périmètre</h3><p>Essayez une autre famille ou un seuil d’ancienneté plus court.</p></div>'}</section>
    <div class="result-heading"><div><h2>Propositions de redistribution</h2><p>Propositions vers des magasins ayant une consommation active sur la même référence.</p></div><span class="tag">${plans.length} proposition${plans.length>1?'S':''}</span></div>
    <div class="redistribution-grid">${plans.length?plans.map(p=>`<article class="redistribution-card"><div class="redistribution-route"><span>${p.source}</span><i>→</i><span>${p.target}</span><span class="tag">${p.qty} pièces</span></div><h3>${p.label}</h3><p class="redistribution-ref">${p.ref} · Référence exacte</p><div class="redistribution-value"><strong>${euro(p.value)}</strong><span>de stock remis en circulation<br>si la proposition est exécutée</span></div><p class="redistribution-reason">Le magasin ${p.target} consomme ${p.monthly} pièce(s) / mois. Cette proposition contribue à sa couverture cible de 3 mois.</p><div class="redistribution-safe">${p.after} pièce(s) conservée(s) chez ${p.source}, pour un seuil de sécurité de ${p.safety}.</div><details class="trace"><summary>Voir les calculs et les sources</summary><p>Historique fictif au ${dormantDate}. Besoin cible restant à l’allocation : ${p.need} pièce(s). Cessible du cédant : max(0, ${p.before} − ${p.safety}). Quantité proposée : minimum du cessible restant et du besoin cible. Les autres propositions déjà allouées sont déduites. Valeur : ${p.qty} × ${euro(p.pmp)} = ${euro(p.value)}. Stock final cédant : ${p.after}, après toutes ses propositions. Coûts et délais de transport non évalués sur cette page.</p></details><button class="${dormantApprovals.has(p.id)?'secondary':'primary'} redistribution-button" data-plan="${p.id}" ${dormantApprovals.has(p.id)?'disabled':''}>${dormantApprovals.has(p.id)?(manager?'Demande simulée':'Proposition validée'):manager?'Soumettre la redistribution →':'Valider la proposition →'}</button></article>`).join(''):'<div class="data-card empty"><h2>Aucune redistribution proposée</h2><p>Aucun excédent dormant transférable ne répond à un besoin actif sur ce périmètre.</p></div>'}</div>
    <details class="dashboard-sources"><summary>Sources, valorisation et limites</summary><p>Jeu fictif intégré à la démo, version du 17/12/2026, partagé avec les vues de stock. Valeur immobilisée = stock physique × PMP, y compris les pièces réservées. Les transferts préservent les réservations et le seuil de sécurité. Les besoins cibles sont plafonnés à 3 mois de consommation moyenne fictive, moins le stock disponible. Les allocations sont calculées sur tout le réseau, des stocks les plus anciens aux plus récents, avant application des filtres. Seules les références exactes sont considérées ici. Aucun transfert réel, aucune modification des stocks. La valeur redistribuée est une valeur comptable potentielle, pas une économie financière. Les lignes sans historique de sortie connu sont exclues de l’analyse.</p></details>`;
    $('#dormant-content').querySelectorAll('[data-plan]').forEach(button=>button.addEventListener('click',()=>{
      const p=plans.find(plan=>plan.id===button.dataset.plan);
      const dialog=$('#redistribution-dialog');
      $('#redistribution-dialog-title').textContent=manager?'Soumettre cette redistribution ?':'Valider cette redistribution ?';
      $('#redistribution-description').textContent=`${p.qty} pièce(s) ${p.ref} de ${p.source} vers ${p.target}, soit ${euro(p.value)} de valeur comptable. ${manager?'La demande sera marquée comme soumise dans cette démo.':'La proposition sera marquée comme validée dans cette démo.'}`;
      dialog.onclose=()=>{if(dialog.returnValue==='confirm'){dormantApprovals.add(p.id);update();$('#dormant-feedback').textContent=manager?'Demande soumise dans la démo. Aucun transfert réel.':'Proposition validée dans la démo. Aucun transfert réel.';}};
      dialog.returnValue='';
      dialog.showModal();
    }));
  }
  root.insertAdjacentHTML('beforeend','<p id="dormant-feedback" class="result-note" role="status"></p>');
  ['#dormant-store','#dormant-months','#dormant-category'].forEach(id=>$(id)?.addEventListener('change',()=>{$('#dormant-feedback').textContent='';update();}));
  update();
}
