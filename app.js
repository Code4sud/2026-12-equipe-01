let activeProfile = {firstName:'Gestionnaire',lastName:'central',role:'central',store:null};
try {
  const view = JSON.parse(localStorage.getItem('stockia.demoView'));
  if (view?.role === 'central') activeProfile = {firstName:'Gestionnaire',lastName:'central',role:'central',store:null};
  else if (view?.role === 'responsable' && ['MAG_01','MAG_02','MAG_03'].includes(view.store)) activeProfile = {firstName:'Responsable',lastName:'magasin',role:'responsable',store:view.store};
} catch { /* La vue réseau reste disponible sans stockage local. */ }
const $ = s => document.querySelector(s);
const euro = n => new Intl.NumberFormat('fr-FR',{style:'currency',currency:'EUR'}).format(n);
let scenario = 'transfer', current, validated = false;
const scenarios = {transfer:'Plaquettes de frein avant moto',supplier:'Alternateur auto AUTO-042',local:'Filtre à huile AUTO-018'};
const stocks={MAG_01:0,MAG_02:2,MAG_03:18};
function stage(n,title,subtitle,status,body,kind='') { return `<article class="stage ${kind==='success'?'top-choice':''}"><div class="stage-top"><span class="number">${n}</span><div><h3>${title}</h3><small>${subtitle}</small></div><span class="status ${kind}">${status}</span></div><div class="stage-body">${body}</div></article>`; }
function render(){
 const q=Number($('#quantity').value), store=activeProfile.role==='responsable'?activeProfile.store:$('#store').value;
 if(!Number.isInteger(q)||q<1||q>999){invalidateSearch();return;}
 const query=$('#query').value.trim().toLowerCase();
 if(!query){$('#query').setCustomValidity('Indiquez une pièce ou une référence.');$('#query').reportValidity();return;}$('#query').setCustomValidity('');
 const resolved=resolveScenario(query);
 if(!resolved){$('#results').innerHTML='<div class="data-card empty" style="margin-top:24px"><h2>Cette pièce n’est pas dans le jeu de démonstration</h2><p>Choisissez l’un des trois scénarios pour explorer la cascade sur les données fictives disponibles.</p></div>';return;}
 scenario=resolved;
 document.querySelectorAll('[data-scenario]').forEach(b=>b.classList.toggle('active',b.dataset.scenario===scenario));
 validated=false;
 const localStock=scenario==='local'?12:scenario==='transfer'?stocks[store]:0;
 const local=localStock>=q;
 const donor=store!=='MAG_03'&&scenario==='transfer'&&q<=12&&!local;
 const supplier=!local&&!donor;
 const unit=scenario==='supplier'?148:scenario==='local'?12:38;
 const offers=[{id:'FOUR_02',unit,days:2,score:94},{id:'FOUR_01',unit:unit+7,days:3,score:78},{id:'FOUR_03',unit:unit+16,days:5,score:61}];
 const cost=local?0:donor?12:q*unit,saving=donor?q*unit-12:0;
 current={q,store,local,donor,supplier,cost};
 let stages=stage('01','Stock local',`Vérification du magasin ${store}`,local?'Disponible':localStock?'Quantité insuffisante':'Indisponible',`<p>${local?`<strong>${localStock} pièces disponibles</strong> dans votre magasin. Le besoin peut être couvert immédiatement.`:`${localStock?'Le stock local ne couvre pas toute la demande.':'Aucune pièce disponible sur la référence exacte ou ses équivalents.'}`}</p><div class="stock-line"><span>Stock physique <b>${localStock}</b></span><span>Réservé <b>0</b></span><span>Disponible <b>${localStock}</b></span></div>`,local?'success':'warning');
 stages+=stage('02','Mutualisation inter-magasins','Recherche d’un excédent dans le réseau',local?'Non nécessaire':donor?'Solution recommandée':'Non retenu',local?'<p>Votre stock couvre déjà cette demande.</p>':donor?`<p><strong>MAG_03 peut vous céder ${q} pièces compatibles.</strong><br>Référence MOTO-001-EQ · Équivalence de démonstration EQ-M01</p><div class="stock-line"><span>Disponible <b>18</b></span><span>Sécurité <b>6</b></span><span>Cessible <b>12</b></span></div><p style="margin-top:12px">Après transfert : ${18-q} pièces restantes, au-dessus du stock de sécurité.</p>`:'<p>Aucun autre magasin ne peut couvrir intégralement la demande tout en préservant son stock de sécurité.</p>',donor?'success':'');
 stages+=stage('03','Comparateur fournisseurs','Prix total HT · délai · disponibilité',supplier?'Solution recommandée':donor?'Alternative comparée':'Non nécessaire',local?'<p>Aucun achat externe nécessaire pour cette demande.</p>':`<p>${donor?'Le transfert est comparé à un achat neuf.':'Offres fictives disponibles pour la quantité demandée.'}</p><table class="mini-table"><thead><tr><th>Fournisseur</th><th>Total HT</th><th>Délai</th><th>Score démo</th></tr></thead><tbody>${offers.map((o,i)=>`<tr class="${i===0?'best':''}"><td>${o.id}${i===0?' ↗':''}</td><td>${euro(o.unit*q)}</td><td>${o.days} j</td><td>${o.score}/100</td></tr>`).join('')}</tbody></table>`,supplier?'success':'');
 $('#results').innerHTML=`<div class="result-heading"><div><h2>Résultat de la recherche</h2><p>${store} <span style="margin:0 8px">/</span> ${q} pièce${q>1?'s':''} demandée${q>1?'s':''} <span style="margin:0 8px">/</span> ${scenario==='transfer'?'MOTO':'AUTO'}</p></div><span class="tag">Analyse terminée</span></div><div id="validation-message"></div><div class="result-layout"><div class="cascade">${stages}</div><aside class="summary"><div class="summary-head"><div class="eyebrow">Recommandation</div><h3>${local?'Utiliser le stock local':donor?'Privilégier le réseau':'Commander au meilleur coût'}</h3><p>${local?'La pièce est déjà disponible sur votre site.':donor?'Une pièce disponible ailleurs, une commande évitée.':'Le réseau ne couvre pas ce besoin. Une offre externe est proposée.'}</p></div><div class="summary-content"><div class="money">${euro(donor?saving:cost)}${donor?' <small>HT</small>':''}</div><div class="money-label">${donor?'d’achat externe évité, net du transport':local?'de dépense externe supplémentaire':'HT · coût d’achat estimé'}</div><dl><dt>${local?'Magasin':donor?'Magasin cédant':'Fournisseur'}</dt><dd>${local?store:donor?'MAG_03':'FOUR_02'}</dd><dt>Quantité proposée</dt><dd>${q} pièce${q>1?'s':''}</dd><dt>${local?'Disponibilité':'Délai estimé'}</dt><dd>${local?'Immédiate':donor?'1 jour':'2 jours'}</dd><dt>${donor?'Transport estimé':'Coût externe HT'}</dt><dd>${euro(cost)}</dd></dl><button class="primary" id="validate-button">${local?'Valider l’utilisation':donor?'Valider le transfert':'Valider la proposition'} <span>→</span></button><div class="human-note"><span><svg class="ui-icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="7" r="3"/><path d="M6 21v-3a6 6 0 0 1 12 0v3"/></svg></span><span>Votre validation reste nécessaire.<br>Aucune action réelle en mode démo.</span></div><details class="trace"><summary>Sources et calculs</summary><p>Jeu fictif intégré à la démo, version du 17/12/2026. Aucune donnée des CSV métier n’est utilisée.</p><p>${donor?`Disponible : 18 − 0 = 18.<br>Sécurité : seuil fictif préétabli à 6 pièces, identique au tableau de bord.<br>Cessible : max(0, 18 − 6) = 12.<br>Achat externe : ${q} × 38 € = ${euro(q*38)}.<br>Achat évité net du transport : ${euro(q*38)} − 12 € = ${euro(saving)}. Le PMP des pièces transférées n’est pas inclus dans cet indicateur.`:local?`Disponible : 12 − 0 = 12.<br>Quantité demandée : ${q}. Aucun achat externe.`:`Achat externe : ${q} × ${unit} € = ${euro(cost)}.<br>Les scores sont des valeurs illustratives préétablies, non des résultats du moteur métier. Pondération cible : prix 60 %, délai 30 %, disponibilité 10 %.`}</p><p>Les coûts et délais sont fictifs. L’intégration du moteur métier remplacera ces résultats de démonstration.</p></details></div></aside></div><div class="result-note">Résultats illustratifs · Validation humaine obligatoire · Aucune opération automatique</div>`;
 $('#validate-button').addEventListener('click',()=>{$('#confirm-description').textContent=`${local?'Utilisation locale':donor?'Transfert de MAG_03 vers '+store:'Proposition d’achat auprès de FOUR_02'} : ${q} pièce${q>1?'s':''}, coût externe estimé ${euro(cost)}.`;$('#confirm-dialog').returnValue='';$('#confirm-dialog').showModal();});
}
function resolveScenario(query) {
  const normalized=query.toLocaleLowerCase('fr').normalize('NFD').replace(/[\u0300-\u036f]/g,'').trim();
  const aliases={transfer:['moto-001','moto-001-eq','plaquettes','plaquettes de frein','plaquettes de frein avant moto'],supplier:['auto-042','alternateur','alternateur auto','alternateur auto auto-042'],local:['auto-018','filtre','filtre a huile','filtre a huile auto-018']};
  return Object.keys(aliases).find(key=>aliases[key].includes(normalized));
}
function invalidateSearch() {
  current=null;validated=false;
  $('#results').innerHTML='<div class="data-card empty" style="margin-top:24px"><h2>Votre demande a changé</h2><p>Lancez la recherche pour obtenir une recommandation à jour.</p></div>';
}
for(const id of ['#query','#quantity','#store']) $(id).addEventListener('input',invalidateSearch);
$('#search-form').addEventListener('submit',e=>{e.preventDefault();render();});
$('#query').addEventListener('input',()=>$('#query').setCustomValidity(''));
 document.querySelectorAll('[data-scenario]').forEach(b=>b.addEventListener('click',()=>{scenario=b.dataset.scenario;$('#query').value=scenarios[scenario];$('#quantity').value=scenario==='transfer'?4:2;render();}));
$('#confirm-dialog').addEventListener('close',()=>{if($('#confirm-dialog').returnValue==='confirm'&&current&&$('#validate-button')){validated=true;$('#validation-message').innerHTML='<div class="success-banner" role="status">Proposition validée dans la démo. Aucune commande ni expédition réelle n’a été créée.</div>';$('#validate-button').textContent='Simulation validée';$('#validate-button').disabled=true;}});
const pages={previsions:['Prévisions des besoins','Estimez les besoins du réseau à 1, 3 et 6 mois.'],dashboard:['Une vue claire. Les bonnes décisions.','Pilotez les stocks et les alertes de votre réseau.'],stocks:['Stocks du réseau','Explorez les disponibilités fictives du réseau.'],alertes:['Alertes et ruptures','Les alertes de démonstration, classées par priorité.'],dormants:['Stocks dormants','Repérez les pièces immobilisées et leur potentiel de redistribution.']};
function navigate() {
  const manager = activeProfile?.role === 'responsable';
  const page = location.hash.slice(1) || 'dashboard';
  const key = pages[page] ? page : 'recherche';
  document.querySelectorAll('nav a').forEach(a => a.classList.toggle('active', a.dataset.page === key));
  $('#dashboard-page').hidden = key !== 'dashboard';
  $('#search-page').hidden = key !== 'recherche';
  $('#other-page').hidden = key === 'recherche' || key === 'dashboard';
  $('#breadcrumb').textContent = document.querySelector(`nav a[data-page="${key}"]`).childNodes[1].textContent.trim();
  $('#page-title').textContent = key === 'recherche' ? (manager ? 'Recherche de pièces' : 'Recherche de pièces') : key === 'stocks' && manager ? 'Stock du magasin' : pages[key][0];
  $('#page-subtitle').textContent = manager ? `Espace responsable · ${activeProfile.store} · ${key === 'recherche' ? 'Trouvez une solution pour votre atelier.' : 'Suivez les données de votre magasin.'}` : key === 'recherche' ? 'Cherchez dans votre stock, mobilisez le réseau, puis comparez les fournisseurs.' : pages[key][1];
  if (key === 'dashboard') {
    $('#page-title').textContent = manager ? 'Tableau de bord du magasin' : 'Tableau de bord du réseau';
    $('#page-subtitle').textContent = manager ? `Espace responsable · ${activeProfile.store} · Vos stocks, vos alertes et vos prochaines actions.` : 'Espace gestionnaire central · Disponibilités et priorités des trois magasins pilotes.';
    renderDashboard();
    return;
  }
  if (key === 'recherche') return;
  if (key === 'stocks' || key === 'alertes') {
    const rows = inventoryScope(activeProfile);
    $('#other-page').innerHTML = `<section class="dashboard-panel"><div class="panel-title"><div><h2>${key === 'stocks' ? (manager ? 'Mon stock' : 'Stocks du réseau') : 'Alertes à traiter'}</h2><p>Jeu fictif · 17/12/2026 · ${manager ? activeProfile.store : '3 magasins pilotes'}</p></div><a href="#dashboard">Tableau de bord ↗</a></div>${inventoryTable(rows,key === 'alertes')}</section>`;
    bindInventoryActions($('#other-page'));
  } else if (key === 'previsions') {
    renderForecasts();
  } else {
    renderDormants();
  }
}
function loadProfile() {
  const profile=activeProfile, manager=profile.role==='responsable';
  const initials=manager?'RM':'GC';
  $('#profile-name').textContent=manager?'Responsable magasin':'Gestionnaire central';
  $('#profile-role').textContent=manager?`Responsable magasin · ${profile.store}`:'Gestionnaire central · Réseau';
  $('#profile-avatar').textContent=initials;
  $('#header-profile').textContent=initials;
  $('#demo-role').value=manager?profile.store:'central';
  $('#store').disabled=manager;
  if(manager)$('#store').value=profile.store;
  document.querySelector('nav a[data-page="stocks"]').childNodes[1].textContent=manager?'Mon stock':'Stocks du réseau';
  document.querySelector('.workspace small').textContent=manager?`Espace ${profile.store}`:'3 magasins pilotes';
  document.querySelector('.network-pill').textContent=manager?`Mon magasin · ${profile.store}`:'3 magasins connectés';
  document.querySelector('.sidebar-note p').textContent=manager?'Recherchez pour votre magasin et mobilisez les excédents du réseau.':'Mobilisez les stocks existants avant de commander.';
  document.querySelector('.badge').textContent=inventoryStats(inventoryScope(profile)).alerts;
}
let disposeAssistant=null;
$('#demo-role').addEventListener('change',event=>{
  const value=event.target.value;
  const view=value==='central'?{role:'central',store:null}:{role:'responsable',store:value};
  if(view.role==='responsable'&&!['MAG_01','MAG_02','MAG_03'].includes(view.store))return;
  try{localStorage.setItem('stockia.demoView',JSON.stringify(view));}catch{/* Changement disponible sans stockage. */}
  activeProfile={firstName:view.role==='central'?'Gestionnaire':'Responsable',lastName:view.role==='central'?'central':'magasin',...view};
  disposeAssistant?.();
  dormantApprovals.clear();
  loadProfile();navigate();render();
  disposeAssistant=initializeAssistant();
});
window.addEventListener('hashchange',navigate);
loadProfile();navigate();render();disposeAssistant=initializeAssistant();

$('#header-search').addEventListener('submit',event=>{
  event.preventDefault();
  const query=$('#header-query').value.trim();
  if(!query)return;
  $('#query').value=query;
  $('#query').setCustomValidity('');
  if(!$('#quantity').checkValidity())$('#quantity').value='1';
  render();
  if(location.hash==='#recherche')navigate();else location.hash='recherche';
  window.scrollTo({top:0,behavior:'smooth'});
});

// Le bouton reste dans l’en-tête, même lorsque la navigation est masquée.
function setSidebarCollapsed(collapsed, persist=true) {
  const sidebar=$('#sidebar'), toggle=$('#sidebar-toggle');
  if(collapsed&&sidebar.contains(document.activeElement))toggle.focus();
  sidebar.hidden=collapsed;
  document.body.classList.toggle('sidebar-collapsed',collapsed);
  toggle.setAttribute('aria-expanded',String(!collapsed));
  const label=collapsed?'Ouvrir la barre latérale':'Fermer la barre latérale';
  toggle.setAttribute('aria-label',label);
  toggle.title=label;
  if(persist)try{localStorage.setItem('stockia.sidebarCollapsed',String(collapsed));}catch{/* Fonctionne sans stockage local. */}
}
let initialSidebarCollapsed=false;
try{initialSidebarCollapsed=localStorage.getItem('stockia.sidebarCollapsed')==='true';}catch{/* Navigation ouverte par défaut. */}
setSidebarCollapsed(initialSidebarCollapsed,false);
$('#sidebar-toggle').addEventListener('click',()=>setSidebarCollapsed(!$('#sidebar').hidden));
