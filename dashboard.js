// Jeu de démonstration partagé par le tableau de bord et les vues stock/alertes.
const demoInventory = ['MAG_01', 'MAG_02', 'MAG_03'].flatMap(store => [
  {store, ref:'MOTO-001', label:'Plaquettes de frein avant moto', category:'MOTO', physical:{MAG_01:0,MAG_02:2,MAG_03:18}[store], reserved:0, safety:6, scenario:'transfer'},
  {store, ref:'AUTO-018', label:'Filtre à huile', category:'AUTO', physical:12, reserved:0, safety:3, scenario:'local'},
  {store, ref:'AUTO-042', label:'Alternateur auto', category:'AUTO', physical:0, reserved:0, safety:2, scenario:'supplier'}
]).map(row => ({...row, available:row.physical-row.reserved}));
function inventoryScope(profile, store='all', category='all') {
  return demoInventory.filter(row => (profile.role === 'responsable' ? row.store === profile.store : store === 'all' || row.store === store) && (category === 'all' || row.category === category));
}
function inventoryStats(rows) {
  return {references:new Set(rows.map(r=>r.ref)).size, units:rows.reduce((n,r)=>n+r.available,0), alerts:rows.filter(r=>r.available<r.safety).length, ruptures:rows.filter(r=>r.available===0).length};
}
function inventoryStatus(row) {
  return row.available === 0 ? '<span class="stock-state critical">En rupture</span>' : row.available < row.safety ? '<span class="stock-state elevated">Sous sécurité</span>' : '<span class="stock-state healthy">Disponible</span>';
}
function inventoryTable(rows, alerts=false) {
  const sorted = alerts ? [...rows].filter(r=>r.available<r.safety).sort((a,b)=>a.available-b.available || a.store.localeCompare(b.store)) : rows;
  if (!sorted.length) return '<div class="dashboard-empty"><span><svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12 4 4L19 6"/></svg></span><h3>Aucune alerte sur ce périmètre</h3><p>Les stocks affichés couvrent leurs seuils de sécurité.</p></div>';
  return `<div class="table-scroll"><table class="inventory-table"><thead><tr><th>Pièce / référence</th><th>Magasin</th><th>Disponible</th><th>Sécurité</th><th>État</th><th><span class="sr-only">Action</span></th></tr></thead><tbody>${sorted.map(r=>`<tr><td><strong>${r.label}</strong><small>${r.ref} <span>· ${r.category}</span></small></td><td>${r.store}</td><td><b>${r.available}</b></td><td>${r.safety}</td><td>${inventoryStatus(r)}</td><td><button class="table-action" data-open-search="${r.scenario}" data-store="${r.store}">${alerts?'Résoudre':'Rechercher'} ↗</button></td></tr>`).join('')}</tbody></table></div>`;
}
function bindInventoryActions(root) {
  root.querySelectorAll('[data-open-search]').forEach(button=>button.addEventListener('click',()=>{
    $('#query').value=scenarios[button.dataset.openSearch];
    $('#quantity').value=button.dataset.openSearch==='transfer'?4:2;
    $('#store').value=activeProfile.role==='responsable'?activeProfile.store:button.dataset.store;
    render();
    if(location.hash==='#recherche') navigate(); else location.hash='recherche';
    window.scrollTo({top:0,behavior:'smooth'});
  }));
}
function renderDashboard() {
  const manager=activeProfile.role==='responsable';
  const root=$('#dashboard-page');
  root.innerHTML=`<div class="dashboard-toolbar"><div><span class="eyebrow">${manager?'Pilotage du magasin':'Pilotage du réseau'}</span><p>Données fictives · Référentiel du 17 décembre 2026</p></div><div class="dashboard-filters">${manager?'':`<label>Magasin<select id="dashboard-store"><option value="all">Tous les magasins</option>${['MAG_01','MAG_02','MAG_03'].map(id=>`<option>${id}</option>`).join('')}</select></label>`}<label>Famille<select id="dashboard-category"><option value="all">Auto & Moto</option><option value="AUTO">Automobile</option><option value="MOTO">Moto</option></select></label></div></div><div id="dashboard-content" aria-live="polite"></div>`;
  function update() {
    const rows=inventoryScope(activeProfile,$('#dashboard-store')?.value||'all',$('#dashboard-category').value);
    const stats=inventoryStats(rows);
    const stores=[...new Set(rows.map(r=>r.store))];
    const healthy=rows.filter(r=>r.available>=r.safety).length;
    const healthPercent=rows.length?Math.round(healthy/rows.length*100):0;
    $('#dashboard-content').innerHTML=`<div class="kpi-grid"><article class="kpi-card"><span>Références suivies</span><strong>${stats.references.toLocaleString('fr-FR')}</strong><small>${rows.length} lignes pièce / magasin</small></article><article class="kpi-card"><span>Pièces disponibles</span><strong>${stats.units.toLocaleString('fr-FR')}</strong><small>Stock physique − réservé</small></article><article class="kpi-card kpi-alert"><span>Alertes à traiter</span><strong>${stats.alerts}</strong><small>Disponibilité sous le stock de sécurité</small></article><article class="kpi-card"><span>Ruptures de stock</span><strong>${stats.ruptures}</strong><small>Lignes avec une disponibilité nulle</small></article></div>
    <div class="dashboard-columns"><section class="dashboard-panel"><div class="panel-title"><div><h2>Les alertes prioritaires</h2><p>${manager?'Les points d’attention de votre magasin.':'Les besoins à traiter dans les magasins sélectionnés.'}</p></div><a href="#alertes">Tout voir ↗</a></div>${inventoryTable(rows,true)}</section><aside class="dashboard-panel network-overview"><div class="panel-title"><div><h2>${manager?'Votre magasin':'Santé du réseau'}</h2><p>${manager?'Disponibilité des références suivies.':'Une lecture rapide par magasin.'}</p></div></div><div class="availability-visual"><div class="availability-ring" style="--share:${healthPercent}%" role="img" aria-label="${healthy} lignes sur ${rows.length} au-dessus du seuil de sécurité"><strong>${healthPercent}%</strong></div><div class="availability-caption"><strong>Au-dessus du seuil<br>de sécurité</strong><p>${healthy} sur ${rows.length} lignes du périmètre</p><span><i></i> Stocks disponibles</span></div></div>${stores.map(id=>{const part=rows.filter(r=>r.store===id), healthy=part.filter(r=>r.available>=r.safety).length, alerts=part.length-healthy;return `<div class="store-health"><div><strong>${id}</strong><span>${alerts?alerts+' alerte'+(alerts>1?'s':''):'Aucune alerte'}</span></div><div class="health-bar" role="img" aria-label="${healthy} références sur ${part.length} au-dessus du seuil de sécurité"><span style="width:${healthy/part.length*100}%"></span></div><small>${healthy} / ${part.length} références au-dessus du seuil</small></div>`}).join('')}<div class="dashboard-tip"><span><svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="9" y="3" width="6" height="5" rx="1"/><rect x="2" y="16" width="6" height="5" rx="1"/><rect x="16" y="16" width="6" height="5" rx="1"/><path d="M12 8v4M5 16v-4h14v4"/></svg></span><strong>Avant de commander</strong><p>Consultez la cascade pour vérifier les excédents compatibles avant de préparer une commande.</p><a href="#recherche">Rechercher une pièce →</a></div></aside></div>
    <section class="dashboard-panel dashboard-stock"><div class="panel-title"><div><h2>${manager?'Le stock de votre magasin':'Les stocks du réseau'}</h2><p>Stocks disponibles et seuils de sécurité, par référence.</p></div><span class="tag">${rows.length} lignes</span></div>${inventoryTable(rows)}</section>
    <details class="dashboard-sources"><summary>Sources et règles des indicateurs</summary><p>Jeu fictif intégré à la démo, version du 17/12/2026. Aucune donnée CSV métier. Références suivies : nombre de références distinctes. Pièces disponibles : somme du stock physique moins le réservé. Une alerte correspond à une ligne pièce / magasin dont le disponible est inférieur au stock de sécurité ; les ruptures (disponible = 0) en font partie. Les seuils de sécurité sont des valeurs fictives préétablies. Les filtres s’appliquent à tous les indicateurs, tableaux et barres de cette page.</p></details>`;
    bindInventoryActions($('#dashboard-content'));
  }
  $('#dashboard-store')?.addEventListener('change',update);
  $('#dashboard-category').addEventListener('change',update);
  update();
}
