const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const path = require('node:path');
const ctx = vm.createContext({});
for (const name of ['dashboard.js', 'dormants.js']) vm.runInContext(fs.readFileSync(path.join(__dirname, '..', name), 'utf8'), ctx);
const evaluate = code => JSON.parse(vm.runInContext(`JSON.stringify(${code})`, ctx));
assert.equal(evaluate("dormantMonths('2025-12-18')"), 11);
assert.equal(evaluate("dormantMonths('2025-12-17')"), 12);
assert.equal(evaluate("dormantMonths('2024-12-17')"), 24);
assert.equal(evaluate("dormantRows({role:'central'}).reduce((n,r)=>n+r.value,0)"), 750);
assert.equal(evaluate("dormantRows({role:'central'},'all',24).length"), 1);
assert.equal(evaluate("dormantRows({role:'central'},'MAG_02',6).length"), 0);
assert.equal(evaluate("dormantRows({role:'responsable',store:'MAG_01'},'MAG_03').every(r=>r.store==='MAG_01')"), true);
assert.equal(evaluate("dormantRows({role:'central'},'all',12,'MOTO').length"), 1);
const plans = evaluate('redistributionPlans()');
assert.equal(plans.reduce((n,p)=>n+p.value,0),405);
for (const p of plans) {
  assert(p.source !== p.target);
  assert(p.qty > 0);
  assert(p.after >= p.safety);
  assert.equal(p.value,p.qty*p.pmp);
  const target=evaluate(`demoInventory.find(r=>r.store==='${p.target}'&&r.ref==='${p.ref}')`);
  const total=plans.filter(x=>x.target===p.target&&x.ref===p.ref).reduce((n,x)=>n+x.qty,0);
  assert(total <= p.monthly*3-target.available,'Pas de double allocation du besoin cible');
  const given=plans.filter(x=>x.source===p.source&&x.ref===p.ref).reduce((n,x)=>n+x.qty,0);
  assert(given<=p.before-p.safety,'Préservation de la sécurité du cédant');
}
console.log('OK : ancienneté, valorisation, filtres, périmètre du responsable, allocations et sécurité des transferts.');
