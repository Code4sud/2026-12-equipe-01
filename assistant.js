// Réponses déterministes de démonstration. Aucune requête vers une IA externe.
function answerStockQuestion(question, profile) {
  const text=question.toLocaleLowerCase('fr').normalize('NFD').replace(/[\u0300-\u036f]/g,'');
  const manager=profile.role==='responsable';
  const requested=text.match(/mag[_ -]?\d{2}/)?.[0].replace(/[ _-]/g,'').replace('mag','MAG_');
  const scope=manager?profile.store:requested||'all';
  if(requested&&!['MAG_01','MAG_02','MAG_03'].includes(requested))return {body:'Ce magasin ne figure pas dans le réseau de démonstration (MAG_01 à MAG_03).',calculation:'Aucun calcul effectué : magasin inconnu.',source:'Référentiel fictif des magasins · 17/12/2026.'};
  if(manager&&requested&&requested!==profile.store) return {body:`Votre espace est limité à ${profile.store}. Je peux analyser les stocks et les alertes de votre magasin. Les propositions de redistribution peuvent mentionner un partenaire du réseau.`,calculation:'Aucun calcul effectué : demande hors du périmètre de votre rôle.',source:'Profil de démonstration · rôle et magasin enregistrés localement.'};
  const category=/\bmoto\b/.test(text)?'MOTO':/\bauto\b|automobile/.test(text)?'AUTO':'all';
  let rows=inventoryScope(profile,scope,category);
  const ref=text.match(/(?:auto|moto)[- _]?\d{3}/)?.[0].toUpperCase().replace(/[- _]?([0-9]{3})$/,'-$1');
  if(ref) rows=rows.filter(r=>r.ref===ref);
  const namedRef=/plaquette/.test(text)?'MOTO-001':/alternateur/.test(text)?'AUTO-042':/filtre/.test(text)?'AUTO-018':null;
  if(namedRef)rows=rows.filter(r=>r.ref===namedRef);
  const scopeLabel=manager?profile.store:scope==='all'?'le réseau':scope;
  const source='Jeu fictif intégré à la démo · version du 17/12/2026 · référentiel des stocks (dashboard.js). Aucun CSV métier ni service IA utilisé.';
  if(!question.trim())return {body:'Posez une question sur les stocks, les alertes ou les stocks dormants.',calculation:'Aucun calcul effectué.',source};
  if(/redistrib|dorman|immobilis|sans sortie/.test(text)) {
    const months=Number(text.match(/\b(6|12|24)\s*mois/)?.[1]||12);
    let dormant=dormantRows(profile,scope,months,category);
    if(ref)dormant=dormant.filter(r=>r.ref===ref);
    if(namedRef)dormant=dormant.filter(r=>r.ref===namedRef);
    const value=dormant.reduce((n,r)=>n+r.value,0);
    const plans=redistributionPlans().filter(p=>dormant.some(r=>r.store===p.source&&r.ref===p.ref));
    const list=dormant.map(r=>`${r.ref} · ${r.store} : ${r.physical} pièces, ${r.months} mois sans sortie, ${euro(r.value)}.`).join('\n');
    const proposals=plans.map(p=>`${p.qty} ${p.ref} : ${p.source} → ${p.target} ; ${p.after} pièces restent chez le cédant (sécurité : ${p.safety}).`).join('\n');
    return {body:`Pour ${scopeLabel}, ${dormant.length} ligne(s) sans sortie depuis au moins ${months} mois, soit ${euro(value)} immobilisés.\n${list||'Aucune ligne correspondante.'}\n\n${plans.length?'Redistributions proposées :\n'+proposals:'Aucune redistribution proposée sur ce périmètre.'}\nCes propositions nécessitent une validation humaine et ne déclenchent aucun transfert.`,calculation:`Ancienneté : mois révolus entre la dernière sortie et le 17/12/2026.\nValeur immobilisée = somme(quantité physique × PMP).\n${dormant.map(r=>`${r.store}/${r.ref} : ${r.physical} × ${euro(r.pmp)} = ${euro(r.value)}`).join('\n')||'Somme vide = 0 €.'}\nRedistribution : min(excédent disponible après sécurité, besoin cible restant à 3 mois). Allocation globale des stocks les plus anciens d’abord. Valeur comptable proposée : ${euro(plans.reduce((n,p)=>n+p.value,0))}, hors transport ; ce n’est pas une économie.`,source:source+' Historique de dernière sortie, PMP et allocations : dormants.js.'};
  }
  if(/alerte|rupture|securite|critique|manqu/.test(text)) {
    const alerts=rows.filter(r=>r.available<r.safety).sort((a,b)=>a.available-b.available);
    return {body:`Pour ${scopeLabel}, ${alerts.length} alerte(s), dont ${alerts.filter(r=>r.available===0).length} rupture(s).\n${alerts.map(r=>`${r.store} · ${r.ref} : ${r.available} disponible(s), sécurité à ${r.safety} — ${r.available===0?'en rupture':'sous le seuil'}.`).join('\n')||'Aucune alerte sur ce périmètre.'}\nVous pouvez ouvrir la recherche pour étudier une solution.`,calculation:`Disponible = physique − réservé. Alerte si disponible < sécurité ; rupture si disponible = 0.\n${rows.map(r=>`${r.store}/${r.ref} : ${r.physical} − ${r.reserved} = ${r.available} ; seuil ${r.safety}.`).join('\n')||'Aucune ligne correspondante.'}\nLes seuils sont préétablis pour la démonstration.`,source};
  }
  if(/stock|disponib|combien|piece|reference|filtre|plaquette|alternateur|resume|synthese|bilan/.test(text)) {
    if(/plaquette/.test(text))rows=rows.filter(r=>r.ref==='MOTO-001');
    if(/alternateur/.test(text))rows=rows.filter(r=>r.ref==='AUTO-042');
    if(/filtre/.test(text))rows=rows.filter(r=>r.ref==='AUTO-018');
    const stats=inventoryStats(rows);
    return {body:`Pour ${scopeLabel}, ${stats.references} référence(s) et ${stats.units} pièce(s) disponibles.\n${rows.map(r=>`${r.store} · ${r.ref} (${r.label}) : ${r.available} disponible(s).`).join('\n')||'Aucune ligne correspondante.'}`,calculation:`Stock disponible = stock physique − stock réservé.\n${rows.map(r=>`${r.store}/${r.ref} : ${r.physical} − ${r.reserved} = ${r.available}`).join('\n')||'Aucune ligne correspondante.'}\nTotal = ${rows.map(r=>r.available).join(' + ')||0} = ${stats.units}. Références : nombre de codes distincts (${stats.references}).`,source};
  }
  return {body:'Je peux répondre sur les stocks disponibles, les alertes, les ruptures, la valeur des dormants et les redistributions. Essayez « Quels stocks moto sont disponibles ? » ou « Quelle valeur dort depuis 12 mois ? ». Cette démo ne comprend pas encore toutes les formulations.',calculation:'Aucun calcul effectué : question non reconnue. Aucun chiffre n’a été généré.',source};
}
function initializeAssistant(){
  const launch=document.createElement('button');launch.className='assistant-launch';launch.type='button';launch.innerHTML='<span>'+stockIcon('message')+'</span> Assistant IA';launch.setAttribute('aria-controls','assistant-window');launch.setAttribute('aria-expanded','false');
  const panel=document.createElement('section');panel.id='assistant-window';panel.className='assistant-window';panel.hidden=true;panel.setAttribute('aria-label','Assistant STOCK-IA');
  panel.innerHTML=`<div class="assistant-drag" id="assistant-drag"><span class="assistant-logo">${stockIcon('message')}</span><div><h2>Assistant STOCK-IA</h2><small>${activeProfile.role==='responsable'?activeProfile.store+' · Responsable magasin':'Vue réseau · Gestionnaire central'}</small></div><button type="button" class="assistant-reset" aria-label="Effacer la conversation" title="Effacer la conversation">${stockIcon('reset')}</button><button type="button" class="assistant-close" aria-label="Fermer l’assistant">${stockIcon('close')}</button></div><div class="assistant-notice">Démo locale · Réponses calculées, sans modèle IA connecté.</div><div class="assistant-messages" role="log" aria-label="Conversation" aria-live="polite"></div><div class="assistant-suggestions"><button type="button">Mes alertes</button><button type="button">Stocks moto disponibles</button><button type="button">Valeur des stocks dormants</button></div><form class="assistant-form"><label class="sr-only" for="assistant-question">Votre question sur les stocks</label><textarea id="assistant-question" rows="2" maxlength="600" placeholder="Votre question sur les stocks" required></textarea><button type="submit" aria-label="Envoyer la question">↑</button></form><div class="assistant-footnote">L’IA recommande. Vous décidez. · <button type="button" class="assistant-reposition">Recentrer</button></div>`;
  document.body.append(launch,panel);
  const messages=panel.querySelector('.assistant-messages'),input=panel.querySelector('textarea');
  function intro(){messages.replaceChildren();const p=document.createElement('div');p.className='assistant-message assistant-response';p.textContent=`Bonjour, je peux vous aider à comprendre ${activeProfile.role==='responsable'?'les stocks de '+activeProfile.store:'les stocks du réseau'}. Mes réponses affichent les sources et les calculs. Que souhaitez-vous savoir ?`;messages.append(p);}
  intro();
  function close(){panel.hidden=true;launch.setAttribute('aria-expanded','false');launch.focus();}
  launch.addEventListener('click',()=>{if(!panel.hidden){close();return;}panel.hidden=false;launch.setAttribute('aria-expanded','true');constrain();input.focus();});
  panel.querySelector('.assistant-close').addEventListener('click',close);
  panel.querySelector('.assistant-reset').addEventListener('click',()=>{intro();input.focus();});
  panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();close();}});
  function ask(question){
    question=question.trim();if(!question)return;
    const user=document.createElement('div');user.className='assistant-message assistant-user';user.textContent=question;messages.append(user);
    const answer=answerStockQuestion(question,activeProfile),reply=document.createElement('div');reply.className='assistant-message assistant-response';
    const body=document.createElement('p');body.textContent=answer.body;reply.append(body);
    const details=document.createElement('details'),summary=document.createElement('summary');summary.textContent='Sources et calculs';details.append(summary);
    const calculation=document.createElement('p');calculation.textContent=answer.calculation;details.append(calculation);reply.append(details);
    const sources=document.createElement('p');sources.className='assistant-source';sources.textContent=answer.source;reply.append(sources);messages.append(reply);
    while(messages.children.length>41)messages.firstElementChild.remove();
    messages.scrollTop=messages.scrollHeight;input.value='';input.focus();
  }
  panel.querySelector('form').addEventListener('submit',e=>{e.preventDefault();ask(input.value);});
  input.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();ask(input.value);}});
  panel.querySelectorAll('.assistant-suggestions button').forEach(button=>button.addEventListener('click',()=>ask(button.textContent)));
  let drag=null;
  const handle=panel.querySelector('.assistant-drag');
  function constrain(){if(panel.hidden)return;const rect=panel.getBoundingClientRect();if(panel.style.left){panel.style.left=Math.max(8,Math.min(rect.left,window.innerWidth-rect.width-8))+'px';panel.style.top=Math.max(8,Math.min(rect.top,window.innerHeight-rect.height-8))+'px';}}
  handle.addEventListener('pointerdown',e=>{if(e.target.closest('button')||e.button!==0)return;const rect=panel.getBoundingClientRect();drag={x:e.clientX-rect.left,y:e.clientY-rect.top};panel.style.left=rect.left+'px';panel.style.top=rect.top+'px';panel.style.bottom='auto';panel.style.right='auto';handle.setPointerCapture(e.pointerId);});
  handle.addEventListener('pointermove',e=>{if(!drag)return;panel.style.left=Math.max(8,Math.min(e.clientX-drag.x,window.innerWidth-panel.offsetWidth-8))+'px';panel.style.top=Math.max(8,Math.min(e.clientY-drag.y,window.innerHeight-panel.offsetHeight-8))+'px';});
  for(const name of ['pointerup','pointercancel','lostpointercapture'])handle.addEventListener(name,()=>drag=null);
  panel.querySelector('.assistant-reposition').addEventListener('click',()=>{panel.style.left='';panel.style.top='';panel.style.bottom='';panel.style.right='';input.focus();});
  window.addEventListener('resize',constrain);
  return ()=>{window.removeEventListener('resize',constrain);launch.remove();panel.remove();};
}
