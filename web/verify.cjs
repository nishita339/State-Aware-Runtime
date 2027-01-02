const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const read = name => fs.readFileSync(path.join(__dirname, name), 'utf8');
const { simulate, stats, rankRows, data, budgets, picked, sensorCSV } = vm.runInNewContext(
  [read('data.js'), read('engine.js'), '({simulate, stats, rankRows, data, budgets, picked, sensorCSV})'].join('\n'),
  { Math, Date }
);
const reference = name => read(name).trim().split(/\r?\n/).slice(1).sort();
const original = [], online = [], paired = [];
for (const profile of ['brief', 'bursty']) {
  for (let seed = 27001; seed <= 27010; seed++) {
    for (const width of [100, 500]) {
      const trace = simulate(profile, seed, width);
      assert.equal(trace.length, 8991);
      for (const row of trace) {
        for (const score of [row.online, row.ensemble]) {
          if (!row.age) assert.equal(score, -Infinity);
          else assert.ok(Number.isFinite(score) && score >= 0 && score <= 1);
        }
      }
      for (const budget of budgets) {
        const results = stats(trace, budget);
        assert.equal(results.length, 8);
        for (const {method, checks, errors, caught} of results) {
          assert.equal(checks, Math.floor(trace.length * budget / 100));
          assert.ok(caught <= checks && caught <= errors);
          if (method === 'ensemble' || method === 'online') {
            paired.push([profile, seed, width, budget, method, checks, errors, caught].join(','));
          }
          if (width !== 100 || method === 'ensemble') continue;
          const target = method === 'online' ? online : original;
          target.push([profile, seed, budget, method, checks, errors, caught].join(','));
        }
        const tail = trace.length % width;
        assert.equal(trace.slice(-tail).filter(e => picked(e, 'ensemble', budget)).length, Math.floor(tail * budget / 100));
        if (width === 100) assert.equal(trace.slice(-91).filter(e => picked(e, 'online', budget)).length, Math.floor(91 * budget / 100));
      }
    }
  }
}
assert.equal(paired.length, 400);
assert.deepEqual(paired.sort(), reference('ensemble_reference.csv'));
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
  assert.equal(row.ensemble, first[i].ensemble);
  if (i < 200) assert.deepEqual(row.rank, first[i].rank);
});
const csv = 'timestamp,temperature,humidity\n' + data.rows.slice(0, 123).map(row => row.join(',')).join('\n');
const own = sensorCSV(csv);
assert.deepEqual(sensorCSV(csv), own);
for (const invalid of ['csv', csv.replace('13.6,48.9', '13.6,140'), csv.replace('18:00', '18:15'),
                       csv.replace('13.6,48.9', ',48.9'), csv.replace('2004-03-10', '2004-02-31')]) {
  assert.throws(() => sensorCSV(invalid));
}
const flat = sensorCSV(csv.split('\n').map((line,i) => i ? line.split(',')[0]+',25,40' : line).join('\n'));
for (const width of [100,500]) {
  const trial = stats(simulate('brief', 27001, width, flat), 5);
  assert.ok(trial.every(v => v.checks === 6 && v.errors === 0 && v.caught === 0));
}
console.log('600 archived, 100 prior online and 400 paired comparisons matched. Quota, CSV, hidden-value and prefix checks passed.');
