const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
const { simulate, stats } = vm.runInNewContext(
  [read('data.js'), read('engine.js'), '({simulate, stats})'].join('\n')
);
const reference = read('../research/verisense/manuscript/evidence/uci_per_seed.csv')
  .trim().split(/\r?\n/).slice(1);
const actual = [];
for (const profile of ['brief', 'bursty']) {
  for (let seed = 27001; seed <= 27010; seed++) {
    const trace = simulate(profile, seed);
    for (const budget of [1, 2, 5, 10, 20]) {
      for (const {method, checks, errors, caught} of stats(trace, budget)) {
        actual.push([profile, seed, budget, method, checks, errors, caught].join(','));
      }
    }
  }
}
assert.equal(actual.length, 600);
assert.deepEqual(actual.sort(), reference.sort());
console.log('VeriSense AI: all 600 UCI results match.');
