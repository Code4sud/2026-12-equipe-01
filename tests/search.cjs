const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const assert=require('node:assert/strict');
const source=fs.readFileSync(path.join(__dirname,'..','app.js'),'utf8');
const start=source.indexOf('function resolveScenario('),end=source.indexOf('function invalidateSearch()',start);
const ctx=vm.createContext({});vm.runInContext(source.slice(start,end),ctx);
for(const [query,result] of [['AUTO-018','local'],[' Filtre à huile ','local'],['AUTO-042','supplier'],['Alternateur auto AUTO-042','supplier'],['MOTO-001','transfer'],['MOTO-001-EQ','transfer'],['Plaquettes de frein avant moto','transfer'],['pièce inconnue',undefined]]){
  assert.equal(vm.runInContext(`resolveScenario(${JSON.stringify(query)})`,ctx),result);
}
console.log('OK : recherche par référence, désignation, accents, espaces et pièce inconnue.');
