'use strict';
const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const pct = (x, y) => y ? (x * 100 / y).toFixed(2) + '%' : '—';
const colors = { online: '#00795e', ml: '#7867be', threshold: '#ce791e', hybrid: '#337ba3' };
const hints = {
  online: 'Learns from pairs of delivered readings. It estimates how likely a heat or humidity alert is to change during a missed refresh.',
  ml: 'The original gradient boosting model uses 16 features from cached readings and visible history.',
  threshold: 'Prioritizes stale readings nearest 35 °C or 80% relative humidity.',
  hybrid: 'Adds the ranks from the original ML model and threshold rule. A lower sum comes first.',
  oldest: 'Checks the longest stretches without a successful refresh first.',
  random: 'Shuffles all readings within each batch using the schedule’s tie order.',
  stale_random: 'Checks stale readings first, breaking ties at random.'
};
const icons = {
  database: 'M3 6a9 3.5 0 1 0 18 0 9 3.5 0 1 0-18 0M3 6v12a9 3.5 0 0 0 18 0V6M3 12a9 3.5 0 0 0 18 0',
  calendar: 'M4 5h16v16H4zM8 3v5m8-5v5M4 11h16M8 15h2m4 0h2M8 18h2',
  pulse: 'M2 12h5l3-9 4 18 3-9h5',
  sliders: 'M3 7h4m5 0h9M3 17h9m5 0h4M7 7a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0m5 10a2.5 2.5 0 1 0 5 0 2.5 2.5 0 1 0-5 0',
  download: 'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
  reset: 'M3 4v6h6M3 10a9 9 0 1 1 1 7',
  paper: 'M5 2h10l4 4v16H5zM14 2v6h5M9 12h6m-6 4h5',
  github: 'M9 22v-4c-4 1.2-4-2-6-2m12 6v-4c0-1-.2-1.6-.7-2 3-.4 6-1.6 6-6 0-1.6-.5-2.8-1.5-3.8.2-.8.3-2-.2-3.3-1.4-.1-2.9.7-3.8 1.3a13 13 0 0 0-6 0C8 3.6 6.5 2.8 5 2.9c-.4 1.3-.3 2.5 0 3.3C4 7.2 3.5 8.4 3.5 10c0 4.4 3 5.6 6 6-.5.4-.7 1-.5 2',
  external: 'M6 18 18 6M7 6h11v11',
  help: 'M2 12a10 10 0 1 0 20 0 10 10 0 1 0-20 0M9 9a3 3 0 1 1 4 3q-1 .5-1 2m0 3h.1',
  left: 'm15 6-6 6 6 6', right: 'm9 6 6 6-6 6', close: 'M6 6l12 12M18 6 6 18'
};
const svg = name => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" aria-hidden="true"><path d="${icons[name]}"/></svg>`;
document.querySelectorAll('[data-icon]').forEach(el => el.innerHTML = svg(el.dataset.icon));
$('waves').innerHTML = Array.from({length: 21}, (_, i) =>
  `<path d="M0 ${136+i*2} C100 ${150-i*6} 160 ${15+i*7} 310 ${-14+i*3}" fill="none" stroke="#81eeb8" opacity=".15" stroke-width=".85"/>`).join('');

let study = false, method = 'online', budget = 5, page = 0;
let trace, cacheKey, scores, byBudget, filtered, lastSeed = '27001', renderId = 0;
const aggregated = new Map();
const pageSize = 6;
const toNumber = r => ({ method: r.method, checks: +r.checks, errors: +r.errors, caught: +r.caught });
const forBudget = b => byBudget[budgets.indexOf(b)];
const forMethod = (b, m) => forBudget(b).find(r => r.method === m);
const readScores = (rows, b) => rows.filter(r => +r.budget === b).map(toNumber);
const color = m => colors[m] || '#829c9b';

for (let seed = 27001; seed <= 27010; seed++) $('seed').add(new Option(seed, seed));
$('seed').add(new Option('All 10', 'all'));
for (const b of budgets) {
  const button = document.createElement('button');
  button.textContent = b + '%';
  button.onclick = () => { budget = b; render(); };
  $('budgets').append(button);
}

function changeMode(value) {
  if (study === value) return;
  study = value;
  if (study) {
    lastSeed = $('seed').value;
    $('seed').value = 'all';
    if (method === 'online') method = 'threshold';
  } else {
    $('dataset').selectedIndex = 0;
    $('seed').value = lastSeed;
    method = 'online';
  }
  render();
}

$('live').onclick = () => changeMode(false);
$('pooled').onclick = () => changeMode(true);
$('reset').onclick = () => {
  budget = 5;
  method = study ? 'threshold' : 'online';
  $('filter').selectedIndex = $('dataset').selectedIndex = $('pattern').selectedIndex = 0;
  $('seed').value = study ? 'all' : '27001';
  render();
};
$('model').onchange = () => { method = $('model').value; render(); };
for (const id of ['pattern', 'seed', 'dataset']) $(id).onchange = render;

// Compute all schedules on demand. Yield between traces and discard superseded work.
async function aggregate(pattern, id) {
  if (aggregated.has(pattern)) return aggregated.get(pattern);
  const totals = budgets.map(() => Object.keys(methods).map(method => ({ method, checks: 0, errors: 0, caught: 0 })));
  for (let seed = 27001; seed <= 27010; seed++) {
    $('context').textContent = `Replaying schedule ${seed - 27000} of 10…`;
    await new Promise(done => setTimeout(done, 12));
    if (id !== renderId) return null;
    const rows = simulate(pattern, seed);
    budgets.forEach((b, j) => stats(rows, b).forEach((s, k) => {
      for (const field of ['checks', 'errors', 'caught']) totals[j][k][field] += s[field];
    }));
  }
  aggregated.set(pattern, totals);
  return totals;
}

async function render() {
  const id = ++renderId;
  const pattern = $('pattern').value, seed = $('seed').value, dataset = $('dataset').value;
  const grouped = seed === 'all';
  $('live').setAttribute('aria-pressed', !study);
  $('pooled').setAttribute('aria-pressed', study);
  $('dataset').disabled = !study;
  $('seed').disabled = study;
  $('title').textContent = study ? 'Study results' : 'Verification simulator';
  [...$('budgets').children].forEach((el, i) => el.setAttribute('aria-pressed', budgets[i] === budget));
  const main = document.querySelector('main');
  if (grouped && !study && !aggregated.has(pattern)) {
    for (const panel of document.querySelectorAll('.primary, .secondary')) panel.inert = true;
  }
  main.setAttribute('aria-busy', 'true');
  if (study) {
    byBudget = budgets.map(b => readScores(data.study[dataset].filter(r => r.profile === pattern), b));
  } else if (grouped) {
    const totals = await aggregate(pattern, id);
    if (!totals || id !== renderId) return;
    byBudget = totals;
  } else if (cacheKey !== pattern + seed || !trace || byBudget !== trace.results) {
    const rows = simulate(pattern, +seed);
    byBudget = budgets.map(b => stats(rows, b));
    trace = { rows, results: byBudget };
    cacheKey = pattern + seed;
  }
  main.setAttribute('aria-busy', 'false');
  for (const panel of document.querySelectorAll('.primary, .secondary')) panel.inert = false;
  $('events').hidden = grouped;
  $('pooledReport').hidden = !grouped;
  const count = dataset === 'Intel Lab' ? '282,866' : '8,991';
  $('context').textContent = (study ? 'Saved study' : 'Browser replay') + '  ·  ' + count +
    ' readings  ·  Simulated refresh failures' + (grouped ? '  ·  10 schedules' : '');
  scores = [...forBudget(budget)].sort((a, b) => b.caught - a.caught);
  $('model').replaceChildren(...scores.map(s => new Option(methods[s.method], s.method)));
  $('model').value = method;
  $('badge').hidden = method !== 'online';
  const current = forMethod(budget, method);
  const { checks, errors, caught } = current;
  $('result').innerHTML = `<div class="big">${pct(caught, errors).slice(0, -1)}<span>%</span></div>
    <p>Recall across ${fmt(errors)} incorrect alerts</p>
    <div class="meter"><span style="width:${pct(caught, errors)}"></span></div>
    <div class="resultLine"><span><i class="dot" style="color:#98f5b5"></i><b>${fmt(caught)}</b> caught</span>
    <span><i class="dot" style="color:#ffbb87"></i><b>${fmt(errors - caught)}</b> missed</span></div>
    <div class="facts"><div><span>Precision</span><strong>${pct(caught, checks)}</strong></div>
    <div><span>Checks used</span><strong>${fmt(checks)}</strong></div></div>`;
  const base = forMethod(budget, method === 'ml' ? 'threshold' : 'ml');
  const difference = caught - base.caught;
  const delta = difference ? `${fmt(Math.abs(difference))} ${difference > 0 ? 'more' : 'fewer'} ${Math.abs(difference) === 1 ? 'error' : 'errors'} than` : 'the same number of errors as';
  $('comparison').innerHTML = `${methods[method]} caught <strong class="${difference < 0 ? 'down' : ''}">${delta}</strong> ${methods[base.method]} with ${fmt(checks)} checks.`;
  $('bars').innerHTML = scores.map(({method: m, caught: n}) =>
    `<button class="trackRow" aria-pressed="${method === m}" data-method="${m}">
      <span>${methods[m]}</span><div class="track"><i style="background:${color(m)};width:${pct(n, errors)}"></i></div><b>${pct(n, errors)}</b></button>`).join('');
  $('explain').textContent = hints[method];
  if (grouped) {
    $('pooledBody').innerHTML = scores.map(s => `<tr class="${s.method === method ? 'selected' : ''}">
      <td>${methods[s.method]}</td><td>${fmt(s.caught)}</td><td>${fmt(s.errors - s.caught)}</td>
      <td>${pct(s.caught, s.checks)}</td><td>${pct(s.caught, s.errors)}</td></tr>`).join('');
    $('studyNote').textContent = (study ? 'These six methods are the archived manuscript results. ' : 'Online ML is an exploratory extension on the UCI trace. ') +
      'Ten failure schedules reuse the same readings. Totals count error occurrences, including repeats.';
  } else audit();
  drawChart();
}
$('bars').onclick = event => {
  const button = event.target.closest('button');
  if (!button) return;
  method = button.dataset.method;
  render().then(() => $('bars').querySelector('[aria-pressed=true]').focus({ preventScroll: true }));
};

function drawChart() {
  if (!byBudget) return;
  const container = $('chart'), w = container.clientWidth, h = container.clientHeight;
  if (!w || !h) return;
  const series = [...new Set([method, 'threshold', 'ml', study ? 'hybrid' : 'online'])].slice(0, 3);
  const x = j => 46 + (w - 70) * j / 4;
  const y = value => 14 + (h - 45) * (1 - value);
  const active = budgets.indexOf(budget);
  const coords = m => budgets.map((b, j) => {
    const row = forMethod(b, m);
    return [x(j), y(row.caught / row.errors)];
  });
  $('legend').innerHTML = series.map(m => `<span><i style="border-color:${color(m)}"></i>${methods[m]}</span>`).join('');
  let plot = `<svg viewBox="0 0 ${w} ${h}" aria-hidden="true">
    <defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="${color(method)}" stop-opacity=".15"/><stop offset="1" stop-color="${color(method)}" stop-opacity=".01"/></linearGradient></defs>`;
  for (const n of [0, 25, 50, 75, 100]) {
    plot += `<path d="M42 ${y(n / 100)}H${w - 12}" stroke="#dbe5e2" stroke-dasharray="4 4"/>
      <text text-anchor="end" x="34" y="${y(n / 100) + 4}">${n}%</text>`;
  }
  plot += `<polygon points="${x(0)},${y(0)} ${coords(method).join(' ')} ${x(4)},${y(0)}" fill="url(#shade)"/>
    <path d="M${x(active)} 6V${y(0)}" stroke="#87b5a9" stroke-dasharray="4 4"/>`;
  for (const m of [...series].reverse()) {
    const pts = coords(m), selected = m === method;
    plot += `<polyline points="${pts.join(' ')}" fill="none" stroke="${color(m)}" stroke-width="${selected ? 3 : 2}" stroke-linejoin="round" ${selected ? '' : 'stroke-dasharray="6 4"'}/>`;
    pts.forEach(([cx, cy], j) => {
      if (selected && j === active) plot += `<circle cx="${cx}" cy="${cy}" r="10" fill="${color(m)}" opacity=".15"/>`;
      plot += `<circle cx="${cx}" cy="${cy}" r="${selected ? (j === active ? 5 : 4) : 3}" stroke="${color(m)}" stroke-width="2" fill="${j === active ? color(m) : 'white'}"/>`;
    });
  }
  budgets.forEach((b, j) => {
    if (j === active) plot += `<rect x="${x(j)-20}" y="${h-23}" width="40" height="22" rx="6" fill="#dcf3e9"/>`;
    plot += `<text text-anchor="middle" x="${x(j)}" y="${h-8}" style="${j === active ? 'fill:#00634f;font-weight:700' : ''}">${b}%</text>`;
  });
  container.innerHTML = plot + '</svg><div id="tip" hidden></div>';
  budgets.forEach((b, j) => {
    const el = document.createElement('button');
    const labels = series.map(m => {
      const row = forMethod(b, m);
      return methods[m] + ' ' + pct(row.caught, row.errors);
    });
    const half = (x(1) - x(0)) / 2;
    el.style.left = Math.max(0, x(j) - half) + 'px';
    el.style.right = Math.max(0, w - x(j) - half) + 'px';
    el.setAttribute('aria-label', b + '% budget. ' + labels.join(', '));
    el.setAttribute('aria-pressed', b === budget);
    el.onmouseenter = el.onfocus = () => {
      $('tip').hidden = false;
      $('tip').innerHTML = `<b>${b}% budget</b><br>${labels.join('<br>')}`;
      $('tip').style.left = Math.min(w - $('tip').offsetWidth, Math.max(0, x(j) - 65)) + 'px';
    };
    el.onmouseleave = el.onblur = () => $('tip').hidden = true;
    el.onclick = event => {
      budget = b;
      render().then(() => { if (!event.detail) container.querySelectorAll('button')[j].focus(); });
    };
    container.append(el);
  });
}
new ResizeObserver(drawChart).observe($('chart'));
function outcome(row) {
  if (picked(row, method, budget)) return row.wrong ? 'Caught' : 'Verified';
  return row.wrong ? 'Missed' : 'Unchecked';
}
function audit() {
  page = 0;
  const filter = $('filter').value;
  filtered = trace.rows.filter(row => {
    if (filter === 'all') return true;
    if (filter === 'check') return picked(row, method, budget);
    return outcome(row) === (filter === 'hit' ? 'Caught' : 'Missed');
  });
  showPage();
}
function showPage() {
  const start = page * pageSize, end = Math.min(start + pageSize, filtered.length);
  $('body').innerHTML = filtered.slice(start, end).map(e =>
    `<tr data-index="${e.i}"><td>${e.ts}</td><td>${e.age} h</td><td>${e.a} °C</td><td>${e.b}%</td>
    <td><span class="pill ${outcome(e)}">${outcome(e)}</span></td>
    <td><button aria-label="Inspect ${e.ts}">${svg('right')}</button></td></tr>`).join('');
  $('pages').textContent = end ? `${start + 1}–${end} of ${fmt(filtered.length)} readings` : 'No matching readings';
  $('prev').disabled = page === 0;
  $('next').disabled = end === filtered.length;
  $('csv').disabled = !filtered.length;
}
$('filter').onchange = audit;
$('prev').onclick = () => { page--; showPage(); };
$('next').onclick = () => { page++; showPage(); };

function modal(title, content) {
  $('dialogTitle').textContent = title;
  $('details').innerHTML = content;
  $('modal').showModal();
}
$('close').onclick = () => $('modal').close();
$('modal').onclick = e => {
  if (e.target !== $('modal')) return;
  const box = e.target.getBoundingClientRect();
  if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom) e.target.close();
};
$('guide').onclick = () => modal('How verification works', `
  <h3>1. Replay a sensor history</h3>
  <p>A missed update reuses the previous reading. A heat alert fires above 35 °C. A humidity alert fires at 80% or higher. Brief misses are independent. Bursty misses tend to occur together.</p>
  <h3>2. Rank a batch</h3>
  <p>A 5% budget checks the top five of every 100 readings. A partial batch rounds down. Select a strategy in the ranking or use the dropdown. Select a point on the chart to change the budget.</p>
  <h3>3. Read the results</h3>
  <p>Recall is the share of errors caught. Precision is the share of checks that found an error. The offline audit reveals the source readings after ranking. Open any audit row to see its rank and the actual alert.</p>
  <h3>What the model knows</h3>
  <p>The experimental Online ML model learns from previously delivered readings during each replay. The original ML model uses frozen trees. Both use visible history only. The study tab preserves the six original strategies, including Intel Lab results.</p>
  <h3>Scope</h3>
  <p>This is an offline simulation with artificial misses. No devices are controlled. A schedule changes which updates are lost. Select All 10 to pool outcomes on the same UCI trace.</p>`);

$('body').onclick = event => {
  const tr = event.target.closest('tr');
  if (!tr) return;
  const e = trace.rows[+tr.dataset.index];
  const [, temp, rh] = data.rows[e.i];
  const names = ['Normal', 'Heat', 'Humidity', 'Both'];
  const limit = Math.floor(e.size * budget / 100);
  const cause = e.heat >= e.humidity ? 'heat' : 'humidity';
  const riskText = e.age ? `The larger estimated change risk was for the <b>${cause}</b> alert. The cache was ${e.age} h old. The model uses the time of day, recent movement and distance from each alert boundary.` :
    'This reading was delivered on time. Online ML prioritizes stale readings.';
  modal('Reading details', `<h3>${e.ts} · ${outcome(e)}</h3>
    <table><thead><tr><th>Value</th><th>Cached</th><th>Source</th></tr></thead>
    <tbody><tr><td>Temperature</td><td>${e.a} °C</td><td>${temp} °C</td></tr>
    <tr><td>Humidity</td><td>${e.b}%</td><td>${rh}%</td></tr>
    <tr><td>Alert</td><td>${names[e.code]}</td><td>${names[e.expected]}</td></tr></tbody></table>
    <h3>${methods[method]} ranked this ${e.rank[method] + 1} of ${e.size}</h3>
    <p>${limit} checks were available in this batch. This reading was ${picked(e, method, budget) ? 'selected' : 'outside the quota'}. ${hints[method]}</p>
    <h3>Online ML compared with the original model</h3>
    <p>Online ML rank <b>${e.rank.online + 1}</b> · Original ML rank <b>${e.rank.ml + 1}</b> · Threshold rank <b>${e.rank.threshold + 1}</b></p>
    <p>${riskText} Source values are revealed only during the audit.</p>`);
};

function download(rows, name) {
  const a = document.createElement('a');
  const body = rows.map(row => row.join(',')).join('\r\n');
  a.href = URL.createObjectURL(new Blob([body], {type:'text/csv;charset=utf-8'}));
  a.download = ['VeriSense', $('dataset').value.replaceAll(' ', '-'), $('pattern').value, $('seed').value, budget, name].join('_') + '.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
$('csv').onclick = () => download([
  ['time','age_hours','cached_temperature_C','cached_RH_pct','alert','expected','outcome','rank','batch_size','quota','online_rank','ml_rank','threshold_rank'],
  ...filtered.map(e => [e.ts,e.age,e.a,e.b,e.code,e.expected,outcome(e),e.rank[method]+1,e.size,Math.floor(e.size*budget/100),e.rank.online+1,e.rank.ml+1,e.rank.threshold+1])
], method + '_' + $('filter').value);
$('totals').onclick = () => download([
  ['strategy','budget_pct','checks','errors','caught','missed','recall','precision'],
  ...scores.map(s => [s.method,budget,s.checks,s.errors,s.caught,s.errors-s.caught,pct(s.caught,s.errors),pct(s.caught,s.checks)])
], study ? 'study' : 'replay');
render();
