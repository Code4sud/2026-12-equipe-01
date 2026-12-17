// Assistant Stockop : questions en français, transmises à l’agent IA du backend (POST /assistant/chat).
// Le backend appelle les routes métier, puis vérifie que chaque chiffre de la réponse figure dans les données.
function initializeAssistant() {
  const manager = isManager();
  const launch = document.createElement('button'); launch.className = 'assistant-launch'; launch.type = 'button'; launch.innerHTML = '<span>' + stockIcon('message') + '</span> Assistant IA'; launch.setAttribute('aria-controls', 'assistant-window'); launch.setAttribute('aria-expanded', 'false');
  const panel = document.createElement('section'); panel.id = 'assistant-window'; panel.className = 'assistant-window'; panel.hidden = true; panel.setAttribute('aria-label', 'Assistant Stockop');
  panel.innerHTML = `<div class="assistant-drag" id="assistant-drag"><span class="assistant-logo">${stockIcon('message')}</span><div><h2>Assistant Stockop</h2><small>${manager ? esc(appState.user.store_id) + ' · Responsable magasin' : 'Vue réseau · Gestionnaire central'}</small></div><button type="button" class="assistant-reset" aria-label="Effacer la conversation" title="Effacer la conversation">${stockIcon('reset')}</button><button type="button" class="assistant-close" aria-label="Fermer l’assistant">${stockIcon('close')}</button></div><div class="assistant-notice">Agent IA en lecture seule · chiffres vérifiés sur les données.</div><div class="assistant-messages" role="log" aria-label="Conversation" aria-live="polite"></div><div class="assistant-suggestions"></div><form class="assistant-form"><label class="sr-only" for="assistant-question">Votre question sur les stocks</label><textarea id="assistant-question" rows="2" maxlength="2000" placeholder="Votre question sur les stocks" required></textarea><button type="submit" aria-label="Envoyer la question">↑</button></form><div class="assistant-footnote">L’IA recommande. Vous décidez. · <button type="button" class="assistant-reposition">Recentrer</button></div>`;
  document.body.append(launch, panel);
  const messages = panel.querySelector('.assistant-messages'), input = panel.querySelector('textarea'), sendButton = panel.querySelector('form button');
  let history = [], busy = false, generation = 0;

  function intro() {
    generation++;
    history = [];
    messages.replaceChildren();
    const p = document.createElement('div'); p.className = 'assistant-message assistant-response';
    p.textContent = `Bonjour, je peux vous aider à comprendre ${manager ? 'les stocks de ' + appState.user.store_id : 'les stocks du réseau'} : alertes, stocks dormants, prévisions, disponibilité d’une pièce ou cascade. Que souhaitez-vous savoir ?`;
    messages.append(p);
  }
  intro();

  api('/assistant/suggestions').then(result => {
    const box = panel.querySelector('.assistant-suggestions');
    result.suggestions.slice(0, 4).forEach(text => {
      const button = document.createElement('button'); button.type = 'button'; button.textContent = text;
      button.addEventListener('click', () => ask(text));
      box.append(button);
    });
  }).catch(() => { /* Les suggestions sont facultatives. */ });

  function close() { panel.hidden = true; launch.setAttribute('aria-expanded', 'false'); launch.focus(); }
  launch.addEventListener('click', () => { if (!panel.hidden) { close(); return; } panel.hidden = false; launch.setAttribute('aria-expanded', 'true'); constrain(); input.focus(); });
  panel.querySelector('.assistant-close').addEventListener('click', close);
  panel.querySelector('.assistant-reset').addEventListener('click', () => { intro(); input.focus(); });
  panel.addEventListener('keydown', e => { if (e.key === 'Escape') { e.preventDefault(); close(); } });

  function append(className, text) {
    const node = document.createElement('div'); node.className = `assistant-message ${className}`;
    if (text !== undefined) node.textContent = text;
    messages.append(node);
    while (messages.children.length > 41) messages.firstElementChild.remove();
    messages.scrollTop = messages.scrollHeight;
    return node;
  }

  async function ask(question) {
    question = question.trim();
    if (!question || busy) return;
    busy = true; sendButton.disabled = true;
    const myGeneration = generation;
    append('assistant-user', question);
    input.value = '';
    const pending = append('assistant-response assistant-pending', 'Analyse des données en cours…');
    try {
      const answer = await api('/assistant/chat', { method: 'POST', body: { question, history: history.slice(-20) } });
      if (myGeneration !== generation) return;
      pending.classList.remove('assistant-pending');
      pending.replaceChildren();
      const body = document.createElement('p'); body.textContent = answer.answer; pending.append(body);
      if (answer.calculations?.length) {
        const details = document.createElement('details'), summary = document.createElement('summary');
        summary.textContent = 'Sources et calculs'; details.append(summary);
        answer.calculations.forEach(calc => {
          const line = document.createElement('p');
          line.textContent = `${calc.tool} · ${calc.formula} → ${typeof calc.result === 'object' ? JSON.stringify(calc.result) : calc.result}`;
          details.append(line);
        });
        pending.append(details);
      }
      const source = document.createElement('p'); source.className = 'assistant-source';
      source.textContent = `${answer.figures_verified ? 'Chiffres vérifiés' : 'Réponse sans chiffre vérifié'} · données au ${frDate(answer.meta.data_date)} · règles v${answer.meta.rules_version}`;
      pending.append(source);
      history.push({ role: 'user', content: question.slice(0, 4000) }, { role: 'assistant', content: answer.answer.slice(0, 4000) });
    } catch (error) {
      if (myGeneration !== generation) return;
      pending.classList.remove('assistant-pending');
      pending.classList.add('assistant-error');
      pending.textContent = error.status === 503 ? 'L’agent IA n’est pas configuré sur le serveur (clé Oreus manquante).' : error.message;
    } finally {
      busy = false; sendButton.disabled = false;
      messages.scrollTop = messages.scrollHeight;
      input.focus();
    }
  }
  panel.querySelector('form').addEventListener('submit', e => { e.preventDefault(); ask(input.value); });
  input.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); ask(input.value); } });

  let drag = null;
  const handle = panel.querySelector('.assistant-drag');
  function constrain() { if (panel.hidden) return; const rect = panel.getBoundingClientRect(); if (panel.style.left) { panel.style.left = Math.max(8, Math.min(rect.left, window.innerWidth - rect.width - 8)) + 'px'; panel.style.top = Math.max(8, Math.min(rect.top, window.innerHeight - rect.height - 8)) + 'px'; } }
  handle.addEventListener('pointerdown', e => { if (e.target.closest('button') || e.button !== 0) return; const rect = panel.getBoundingClientRect(); drag = { x: e.clientX - rect.left, y: e.clientY - rect.top }; panel.style.left = rect.left + 'px'; panel.style.top = rect.top + 'px'; panel.style.bottom = 'auto'; panel.style.right = 'auto'; handle.setPointerCapture(e.pointerId); });
  handle.addEventListener('pointermove', e => { if (!drag) return; panel.style.left = Math.max(8, Math.min(e.clientX - drag.x, window.innerWidth - panel.offsetWidth - 8)) + 'px'; panel.style.top = Math.max(8, Math.min(e.clientY - drag.y, window.innerHeight - panel.offsetHeight - 8)) + 'px'; });
  for (const name of ['pointerup', 'pointercancel', 'lostpointercapture']) handle.addEventListener(name, () => drag = null);
  panel.querySelector('.assistant-reposition').addEventListener('click', () => { panel.style.left = ''; panel.style.top = ''; panel.style.bottom = ''; panel.style.right = ''; input.focus(); });
  window.addEventListener('resize', constrain);
  return () => { generation++; window.removeEventListener('resize', constrain); launch.remove(); panel.remove(); };
}
