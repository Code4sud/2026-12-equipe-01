const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const assert=require('node:assert/strict');
const ctx=vm.createContext({});
for(const name of ['dashboard.js','dormants.js','forecasts.js'])vm.runInContext(fs.readFileSync(path.join(__dirname,'..',name),'utf8'),ctx);
const calc=code=>JSON.parse(vm.runInContext(`JSON.stringify(${code})`,ctx));
for(const h of [1,3,6]){
  const rows=calc(`forecastRows({role:'central'},'all','all',${h})`);
  assert.equal(rows.filter(r=>r.known).reduce((n,r)=>n+r.need,0),14*h);
  assert.equal(rows.filter(r=>!r.known).length,3);
  assert(rows.filter(r=>r.known).every(r=>r.shortfall===Math.max(0,r.need+r.safety-r.available)));
}
assert.deepEqual(calc("forecastTotals(forecastRows({role:'central'},'all','all',3))"),{need:42,shortfall:43,known:6,missing:3});
const own=calc("forecastRows({role:'responsable',store:'MAG_01'},'MAG_03','all',3)");assert(own.every(r=>r.store==='MAG_01'));assert.equal(own.reduce((n,r)=>n+(r.need||0),0),12);
assert.equal(calc("forecastRows({role:'central'},'MAG_02','AUTO',6).find(r=>r.known).need"),36);
assert.equal(calc("forecastConfidence(4,1)"),'Faible');assert.equal(calc("forecastConfidence(12,6)"),'Moyenne');assert.equal(calc("forecastConfidence(24,6)"),'Élevée');
assert.equal(calc("forecastRows({role:'central'},'MAG_03','MOTO',6)[0].need"),0);
const chart=vm.runInContext("forecastChart(forecastRows({role:'central'}))",ctx);assert(!chart.includes('NaN'));assert(chart.includes('role="img"'));
console.log('OK : trois horizons, totaux réseau, périmètres et filtres, historique absent/à zéro, fiabilité et calcul des besoins à couvrir.');
