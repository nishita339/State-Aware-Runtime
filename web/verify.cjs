const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
const { simulate, stats, rankRows, data, budgets, picked } = vm.runInNewContext(
  [read('data.js'), read('engine.js'), '({simulate, stats, rankRows, data, budgets, picked})'].join('\n'),
  { Math, Date }
);
const reference = name => read(name).trim().split(/\r?\n/).slice(1).sort();
const original = [], online = [];
for (const profile of ['brief', 'bursty']) {
  for (let seed = 27001; seed <= 27010; seed++) {
    const trace = simulate(profile, seed);
    assert.equal(trace.length, 8991);
    for (const row of trace) {
      if (!row.age) assert.equal(row.online, -Infinity);
      else assert.ok(Number.isFinite(row.online) && row.online >= 0 && row.online <= 1);
    }
    for (const budget of budgets) {
      const results = stats(trace, budget);
      assert.equal(results.length, 7);
      for (const {method, checks, errors, caught} of results) {
        assert.equal(checks, Math.floor(trace.length * budget / 100));
        assert.ok(caught <= checks && caught <= errors);
        const target = method === 'online' ? online : original;
        target.push([profile, seed, budget, method, checks, errors, caught].join(','));
      }
      assert.equal(trace.slice(-91).filter(e => picked(e, 'online', budget)).length, Math.floor(91 * budget / 100));
    }
  }
}
assert.equal(original.length, 600);
assert.equal(online.length, 100);
assert.deepEqual(original.sort(), reference('../research/verisense/manuscript/evidence/uci_per_seed.csv'));
assert.deepEqual(online.sort(), reference('online_reference.csv'));

// Alter every hidden reading. No ranking score or selection may change.
const schedule = data.schedules[0];
const originalRows = data.rows.slice(0, 400);
const hidden = originalRows.map(([ts, a, b], i) => schedule.bursty[i] === i ? [ts, a, b] : [ts, 47, 93]);
const first = rankRows(originalRows, schedule, 'bursty');
assert.deepEqual(rankRows(hidden, schedule, 'bursty'), first);
const prefix = rankRows(originalRows.slice(0, 217), schedule, 'bursty');
prefix.forEach((row, i) => {
  assert.equal(row.online, first[i].online);
  if (i < 200) assert.deepEqual(row.rank, first[i].rank);
});
console.log('Matched 600 original and 100 online UCI results. Quota, hidden-value and prefix checks passed.');
