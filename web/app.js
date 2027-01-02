'use strict';
const $ = id => document.getElementById(id);
const fmt = n => Number(n).toLocaleString('en-US');
const pct = (x, y) => y ? (x * 100 / y).toFixed(2) + '%' : '—';
const colors = { ensemble: '#00795e', online: '#7065cd', ml: '#387fb8', threshold: '#ce791e', hybrid: '#337ba3' };
const hints = {
  ensemble: 'Blends Online ML with a forecast of temperature and humidity. The forecast gains weight as more pairs of readings arrive.',
  online: 'Learns from pairs of delivered readings. It estimates how likely a heat or humidity alert is to change during a missed refresh.',
  ml: 'The original gradient boosting model uses 16 features from cached readings and visible history.',
  threshold: 'Prioritizes stale readings nearest 35 °C or 80% relative humidity.',
  hybrid: 'Adds the ranks from the original ML model and threshold rule. A lower sum comes first.',
  oldest: 'Checks the longest stretches without a successful refresh first.',
  random: 'Shuffles all readings within each batch using the schedule’s tie order.',
  stale_random: 'Checks stale readings first, breaking ties at random.'
};
const icons = {
  moon: 'M21 14A9 9 0 0 1 10 3a9.5 9.5 0 1 0 11 11Z',
  sun: 'M7 12a5 5 0 1 0 10 0 5 5 0 1 0-10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1 1m12 12 1 1M5 19l1-1M18 6l1-1',
  layers: 'M2 7l10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5',
  upload: 'M12 16V3m-5 5 5-5 5 5M4 15v5h16v-5',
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

let custom = null, priorDataset = 0, width = 100, view = 1, selected = 0, chartStart = 0;
let activeTrace, lastWidth = 100;
const selectedData = () => !study && $('dataset').value === 'custom' && custom ? custom : data;
let study = false, method = 'ensemble', budget = 5, page = 0;
let trace, cacheKey, scores, byBudget, filtered, lastSeed = '27001', renderId = 0;
const aggregated = new Map();
const pageSize = 6;
const toNumber = r => ({ method: r.method, checks: +r.checks, errors: +r.errors, caught: +r.caught });
const forBudget = b => byBudget[budgets.indexOf(b)];
const forMethod = (b, m) => forBudget(b).find(r => r.method === m);
const readScores = (rows, b) => rows.filter(r => +r.budget === b).map(toNumber);
const color = m => (document.body.classList.contains('dark') ?
  ({ ensemble: '#5be5af', online: '#b6a7ff', ml: '#71b7ff', threshold: '#ffc57c', hybrid: '#60bed8' })[m] :
  colors[m]) || '#829c9b';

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
  if (value) {
    priorDataset = $('dataset').selectedIndex;
    lastSeed = $('seed').value;
    lastWidth = width;
    $('windowSize').value = '100';
    $('seed').value = 'all';
    $('dataset').selectedIndex = 0;
    method = 'threshold';
  } else {
    $('dataset').selectedIndex = custom ? priorDataset : 0;
    $('seed').value = lastSeed;
    $('windowSize').value = lastWidth;
    method = 'ensemble';
  }
  study = value;
  render();
}

$('live').onclick = () => changeMode(false);
$('pooled').onclick = () => changeMode(true);
$('reset').onclick = () => {
  budget = 5;
  method = study ? 'threshold' : 'ensemble';
  $('windowSize').value = '100';
  view = 1;
  activeTrace = null;
  $('filter').selectedIndex = $('dataset').selectedIndex = $('pattern').selectedIndex = 0;
  $('seed').value = study ? 'all' : '27001';
  render();
};
$('model').onchange = () => { method = $('model').value; render(); };
for (const id of ['pattern', 'seed', 'dataset', 'windowSize']) $(id).onchange = render;

// Compute all schedules on demand. Yield between traces and discard superseded work.
async function aggregate(pattern, id, key, source, span) {
  if (aggregated.has(key)) return aggregated.get(key);
  const totals = budgets.map(() => Object.keys(methods).map(method => ({ method, checks: 0, errors: 0, caught: 0 })));
  for (let seed = 27001; seed <= 27010; seed++) {
    $('context').textContent = `Replaying schedule ${seed - 27000} of 10…`;
    await new Promise(done => setTimeout(done, 12));
    if (id !== renderId) return null;
    const rows = simulate(pattern, seed, span, source);
    budgets.forEach((b, j) => stats(rows, b).forEach((s, k) => {
      for (const field of ['checks', 'errors', 'caught']) totals[j][k][field] += s[field];
    }));
  }
  aggregated.set(key, totals);
  return totals;
}

async function render() {
  const id = ++renderId;
  const pattern = $('pattern').value, seed = $('seed').value, dataset = $('dataset').value;
  const grouped = seed === 'all';
  width = Number($('windowSize').value);
  const source = selectedData(), key = [pattern, width, dataset].join('-');
  const customActive = source !== data;
  $('import').hidden = study;
  $('windowSize').disabled = study;
  $('removeFile').hidden = !custom || study;
  $('dataset').options[1].hidden = !study;
  $('dataset').options[1].disabled = !study;
  $('dataset').options[2].hidden = study || !custom;
  $('dataset').options[2].disabled = study || !custom;
  $('live').setAttribute('aria-pressed', !study);
  $('pooled').setAttribute('aria-pressed', study);
  $('dataset').disabled = !study && !custom;
  $('seed').disabled = study;
  $('title').textContent = study ? 'Study results' : 'Verification simulator';
  [...$('budgets').children].forEach((el, i) => el.setAttribute('aria-pressed', budgets[i] === budget));
  const main = document.querySelector('main');
  if (grouped && !study && !aggregated.has(key)) {
    for (const panel of document.querySelectorAll('.primary, .secondary, #signal')) panel.inert = true;
  }
  main.setAttribute('aria-busy', 'true');
  if (study) {
    byBudget = budgets.map(b => readScores(data.study[dataset].filter(r => r.profile === pattern), b));
  } else if (grouped) {
    const totals = await aggregate(pattern, id, key, source, width);
    if (!totals || id !== renderId) return;
    byBudget = totals;
  } else if (cacheKey !== key + seed || !trace || byBudget !== trace.results) {
    const rows = simulate(pattern, +seed, width, source);
    byBudget = budgets.map(b => stats(rows, b));
    trace = { rows, results: byBudget };
    cacheKey = key + seed;
  }
  main.setAttribute('aria-busy', 'false');
  for (const panel of document.querySelectorAll('.primary, .secondary, #signal')) panel.inert = false;
  $('signal').hidden = grouped;
  $('events').hidden = grouped;
  $('pooledReport').hidden = !grouped;
  const count = dataset === 'Intel Lab' ? '282,866' : fmt(source.rows.length);
  $('context').textContent = (study ? 'Saved study' : customActive ? 'Local CSV' : 'UCI replay') + '  ·  ' + count +
    ' readings  ·  Simulated refresh failures' + (grouped ? '  ·  10 schedules' : '');
  $('latency').textContent = study ? 'Archived comparison · Six original strategies' :
    `${width} readings per window   ·   ${medianWait(source, width)} h median wait for review   ·   Offline replay`;
  scores = [...forBudget(budget)].sort((a, b) => b.caught - a.caught);
  $('model').replaceChildren(...scores.map(s => new Option(methods[s.method], s.method)));
  $('model').value = method;
  $('badge').hidden = !['online','ensemble'].includes(method);
  const current = forMethod(budget, method);
  const { checks, errors, caught } = current;
  $('result').innerHTML = `<div class="big">${errors ? pct(caught, errors).slice(0, -1) + '<span>%</span>' : '—'}</div>
    <p>${errors ? 'Recall across ' + fmt(errors) + ' incorrect alerts' : 'No alert errors in this replay'}</p>
    <div class="meter" ${errors ? "" : "hidden"}><span style="width:${pct(caught, errors)}"></span></div>
    <div class="resultLine"><span><i class="dot" style="color:#98f5b5"></i><b>${fmt(caught)}</b> caught</span>
    <span><i class="dot" style="color:#ffbb87"></i><b>${fmt(errors - caught)}</b> missed</span></div>
    <div class="facts"><div><span>Precision</span><strong>${pct(caught, checks)}</strong></div>
    <div><span>Checks used</span><strong>${fmt(checks)}</strong></div></div>`;
  const base = forMethod(budget, study ? (method === 'ml' ? 'threshold' : 'ml') :
    (method === 'ensemble' ? 'online' : 'ensemble'));
  const difference = caught - base.caught;
  const delta = difference ? `${fmt(Math.abs(difference))} ${difference > 0 ? 'more' : 'fewer'} ${Math.abs(difference) === 1 ? 'error' : 'errors'} than` : 'the same number of errors as';
  $('comparison').innerHTML = `${methods[method]} caught <strong class="${difference < 0 ? 'down' : ''}">${delta}</strong> ${methods[base.method]} with ${fmt(checks)} checks.`;
  $('bars').innerHTML = scores.map(({method: m, caught: n}) =>
    `<button class="trackRow" aria-pressed="${method === m}" data-method="${m}">
      <span>${methods[m]}</span><div class="track"><i style="background:${color(m)};width:${errors ? pct(n, errors) : "0%"}"></i></div><b>${pct(n, errors)}</b></button>`).join('');
  $('explain').textContent = hints[method];
  if (grouped) {
    $('pooledBody').innerHTML = scores.map(s => `<tr class="${s.method === method ? 'selected' : ''}">
      <td>${methods[s.method]}</td><td>${fmt(s.caught)}</td><td>${fmt(s.errors - s.caught)}</td>
      <td>${pct(s.caught, s.checks)}</td><td>${pct(s.caught, s.errors)}</td></tr>`).join('');
    $('studyNote').textContent = (study ? 'These six methods are the archived manuscript results. ' : 'Ensemble and Online ML are experimental. ') +
      'Ten failure schedules reuse the same readings. Totals count error occurrences, including repeats.';
  } else { audit(); refreshSignal(); }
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
  if (!forBudget(budget)[0].errors) {
    $('legend').replaceChildren();
    container.innerHTML = '<p class="noChart">All cached alerts match the source. Recall is undefined because there were no errors.</p>';
    return;
  }
  const series = [...new Set([method, ...(study ? ['threshold','ml','hybrid'] : ['ensemble','online','threshold'])])].slice(0, 3);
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
  $('pages').textContent = end ? `${start + 1}–${end} of ${fmt(filtered.length)} readings` : 'No matching readings · try All readings';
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
  <p>A 5% budget checks the top five of every 100 readings or the top 25 of every 500. Longer windows delay review. A partial batch rounds down. Select a strategy in the ranking or use the dropdown. Select a point on the chart to change the budget.</p>
  <h3>3. Read the results</h3>
  <p>Recall is the share of errors caught. Precision is the share of checks that found an error. The offline audit reveals the source readings after ranking. Open any audit row to see its rank and the actual alert.</p>
  <h3>What the model knows</h3>
  <p>Online ML learns from delivered readings. Ensemble also forecasts temperature and humidity up to eight hours ahead. Inspect any point in Signal explorer for the actual score breakdown. The original ML model uses frozen trees. All models use visible history only. The study tab preserves the six original strategies, including Intel Lab results.</p>
  <h3>Scope</h3>
  <p>This is an offline simulation with artificial misses. No devices are controlled. A schedule changes which updates are lost. Select All 10 to pool outcomes on the same trace. Import a single hourly sensor CSV to try your own data. Timings show the median interval from each timestamp until the last reading of its review window.</p>`);

$('body').onclick = event => {
  const tr = event.target.closest('tr');
  if (!tr) return;
  inspectReading(trace.rows[+tr.dataset.index]);
};

function inspectReading(e) {
  locate(e.i);
  const [, temp, rh] = selectedData().rows[e.i];
  const names = ['Normal', 'Heat', 'Humidity', 'Both'];
  const limit = Math.floor(e.size * budget / 100);
  const cause = e.heat >= e.humidity ? 'heat' : 'humidity';
  const riskText = e.age ? `Online ML estimated a higher change risk for the <b>${cause}</b> alert. The cache was ${e.age} h old. The model uses the time of day, recent movement and distance from each alert boundary.` :
    'This reading was delivered on time. Online ML prioritizes stale readings.';
  modal('Reading details', `<h3>${e.ts} · ${outcome(e)}</h3>
    <table><thead><tr><th>Value</th><th>Cached</th><th>Source</th></tr></thead>
    <tbody><tr><td>Temperature</td><td>${e.a} °C</td><td>${temp} °C</td></tr>
    <tr><td>Humidity</td><td>${e.b}%</td><td>${rh}%</td></tr>
    <tr><td>Alert</td><td>${names[e.code]}</td><td>${names[e.expected]}</td></tr></tbody></table>
    <h3>${methods[method]} ranked this ${e.rank[method] + 1} of ${e.size}</h3>
    <p>${limit} checks were available in this batch. This reading was ${picked(e, method, budget) ? 'selected' : 'outside the quota'}. ${hints[method]}</p>
    ${explainForecast(e)}
    <h3>Rank comparison</h3>
    <p>Ensemble <b>${e.rank.ensemble + 1}</b> · Online ML rank <b>${e.rank.online + 1}</b> · Original ML rank <b>${e.rank.ml + 1}</b> · Threshold rank <b>${e.rank.threshold + 1}</b></p>
    <p>${riskText} Source values are revealed only during the audit.</p>`);
};

function download(rows, name) {
  const a = document.createElement('a');
  const body = rows.map(row => row.join(',')).join('\r\n');
  a.href = URL.createObjectURL(new Blob([body], {type:'text/csv;charset=utf-8'}));
  a.download = ['VeriSense', $('dataset').value.replaceAll(' ', '-'), $('pattern').value, $('seed').value, width, budget, name].join('_') + '.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 5000);
}
$('csv').onclick = () => download([
  ['time','age_hours','cached_temperature_C','cached_RH_pct','alert','expected','outcome','rank','batch_size','quota','online_rank','ml_rank','threshold_rank','ensemble_rank','online_score','ensemble_score','forecast_weight','window'],
  ...filtered.map(e => [e.ts,e.age,e.a,e.b,e.code,e.expected,outcome(e),e.rank[method]+1,e.size,Math.floor(e.size*budget/100),e.rank.online+1,e.rank.ml+1,e.rank.threshold+1,e.rank.ensemble+1,e.age?e.online:"",e.age?e.ensemble:"",e.forecast?.weight||0,width])
], method + '_' + $('filter').value);
$('totals').onclick = () => download([
  ['strategy','window','budget_pct','checks','errors','caught','missed','recall','precision'],
  ...scores.map(s => [s.method,width,budget,s.checks,s.errors,s.caught,s.errors-s.caught,pct(s.caught,s.errors),pct(s.caught,s.checks)])
], study ? 'study' : 'replay');

// Calculate delay from the recorded timestamps. A cached median belongs to one
// trace and window width, independent of the ranking or the miss schedule.
const delays = new WeakMap();
function medianWait(source, span) {
  if (!delays.has(source)) delays.set(source, new Map());
  const cache = delays.get(source);
  if (!cache.has(span)) {
    const times = source.rows.map(([stamp]) => Date.parse(stamp.replace(' ', 'T') + 'Z'));
    const waits = times.map((t, i) =>
      (times[Math.min(times.length, (Math.floor(i / span) + 1) * span) - 1] - t) / 36e5
    ).sort((a,b) => a - b);
    cache.set(span, (waits[Math.floor((waits.length-1)/2)] + waits[Math.floor(waits.length/2)]) / 2);
  }
  return cache.get(span);
}

function explainForecast(row) {
  if (!row.age) return '<h3>Fresh reading</h3><p>The ensemble checks stale readings first.</p>';
  const f = row.forecast;
  if (!f || !f.weight) return '<h3>Online ML only</h3><p>No trained forecast is available for this time gap. The ensemble uses the Online ML score alone.</p>';
  return `<h3>Why this ensemble score?</h3>
    <p>Based on ${fmt(f.pairs)} earlier pairs ${row.age} h apart, the forecast estimated ${f.temp.toFixed(1)} °C and ${f.rh.toFixed(1)}% humidity. The model learned only from delivered readings.</p>
    <div class="formula">
      <span>Online ML<br><b>${row.online.toFixed(3)}</b> × ${(1-f.weight).toFixed(2)}</span>
      <b>+</b><span>Forecast<br><b>${f.score.toFixed(3)}</b> × ${f.weight.toFixed(2)}</span>
      <b>=</b><span>Ensemble<br><b>${row.ensemble.toFixed(3)}</b></span>
    </div><p>Scores rank the chance of an alert change. They are uncalibrated. Numbers are rounded.</p>`;
}

const sampleCount = () => $('timeline').clientWidth < 460 ? 24 : 60;
function locate(i, center = true) {
  if (!trace || $('signal').hidden) return;
  selected = Math.min(trace.rows.length - 1, Math.max(i, 0));
  const n = sampleCount();
  if (center || selected < chartStart || selected >= chartStart + n) {
    chartStart = Math.min(Math.max(0, trace.rows.length - n), Math.max(0, selected - Math.floor(n / 2)));
  }
  $('cursor').value = selected;
  paintSignal();
}
function refreshSignal() {
  const list = trace.rows;
  if (activeTrace !== list) {
    activeTrace = list;
    $('cursor').max = list.length - 1;
    const e = list.find(row => row.wrong && picked(row, method, budget)) || list.find(row => row.wrong);
    if (e) view = ((e.code ^ e.expected) & 1) ? 1 : 2;
    locate(e ? e.i : Math.floor(list.length / 2));
  } else paintSignal();
}
$('cursor').oninput = () => locate(+$('cursor').value, false);
$('earlier').onclick = () => locate(selected - sampleCount());
$('later').onclick = () => locate(selected + sampleCount());
$('tempMode').onclick = () => { view = 1; paintSignal(); };
$('rhMode').onclick = () => { view = 2; paintSignal(); };
const mismatch = e => ((e.code ^ e.expected) & view) !== 0;
$('jump').onclick = () => {
  const next = trace.rows.find(e => e.i > selected && mismatch(e)) || trace.rows.find(mismatch);
  if (next) locate(next.i);
};
$('inspector').onclick = e => {
  if (e.target.closest('button')) inspectReading(trace.rows[selected]);
};
$('timeline').onclick = event => {
  const plot = $('timeline').getBoundingClientRect();
  const index = Math.round((event.clientX - plot.left - 43) * (sampleCount() - 1) / (plot.width - 68));
  locate(chartStart + Math.min(sampleCount() - 1, Math.max(0, index)), false);
};
function paintSignal() {
  const w = $('timeline').clientWidth;
  if (!trace || !w || $('signal').hidden) return;
  const list = trace.rows;
  const rows = list.slice(chartStart, chartStart + sampleCount());
  const sensor = selectedData().rows;
  const temp = view === 1, unit = temp ? ' °C' : '%';
  const boundary = temp ? 35 : 80;
  const measured = e => sensor[e.i][view];
  const cached = e => temp ? e.a : e.b;
  const values = [...rows.map(measured), ...rows.map(cached), boundary];
  const lo = Math.floor(Math.min(...values)) - 1, hi = Math.ceil(Math.max(...values)) + 1;
  const X = i => 43 + (i - chartStart) / (rows.length - 1) * (w - 68);
  const Y = v => 10 + (hi - v) / (hi - lo) * 127;
  const row = list[selected];
  const stroke = (get, className) => {
    const d = rows.map((r, k) => {
      const gap = k === 0 || Date.parse(r.ts.replace(' ','T')+'Z') - Date.parse(rows[k-1].ts.replace(' ','T')+'Z') !== 36e5;
      return (gap ? 'M' : 'L') + X(r.i) + ' ' + Y(get(r));
    }).join(' ');
    return `<path class="${className}" d="${d}" fill="none" stroke-linejoin="round" stroke-linecap="round"/>`;
  };
  let plot = `<svg viewBox="0 0 ${w} 172" aria-hidden="true">`;
  for (const v of [lo, (lo + hi) / 2, hi]) {
    plot += `<path d="M43 ${Y(v)}H${w-24}" stroke="var(--line)" stroke-dasharray="4 4"/>
      <text x="36" text-anchor="end" y="${Y(v)+4}">${v}</text>`;
  }
  plot += `<path d="M43 ${Y(boundary)}H${w-24}" class="limit"/>`;
  plot += stroke(measured, 'source') + stroke(cached, 'cache');
  for (const e of rows.filter(mismatch)) {
    plot += `<circle cx="${X(e.i)}" cy="${Y(measured(e))}" r="4.5" class="mismatch"/>`;
  }
  const nLabels = w < 450 ? 2 : (w < 650 ? 3 : 5);
  for (let i = 0; i < nLabels; i++) {
    const r = rows[Math.round(i * (rows.length - 1) / (nLabels - 1))];
    const anchor = !i ? 'start' : i === nLabels - 1 ? 'end' : 'middle';
    plot += `<text x="${X(r.i)}" text-anchor="${anchor}" y="162">${r.ts.slice(5)}</text>`;
  }
  plot += `<path d="M${X(selected)} 5V143" stroke="var(--muted)" stroke-dasharray="3 3"/>
    <circle cx="${X(selected)}" cy="${Y(measured(row))}" r="8" class="marker"/>
    <circle cx="${X(selected)}" cy="${Y(cached(row))}" r="4" class="cacheDot"/></svg>`;
  $('timeline').innerHTML = plot;
  $('tempMode').setAttribute('aria-pressed', temp);
  $('rhMode').setAttribute('aria-pressed', !temp);
  $('jump').disabled = !list.some(mismatch);
  $('earlier').disabled = selected === 0;
  $('later').disabled = selected === list.length - 1;
  $('cursor').setAttribute('aria-valuetext', row.ts);
  const rank = row.rank[method] + 1, limit = Math.floor(row.size * budget / 100);
  $('inspector').innerHTML = `<div class="line"><b>${row.ts}</b><span class="pill ${outcome(row)}">${outcome(row)}</span></div>
    <div class="pair"><div>Source<strong>${measured(row)}${unit}</strong></div>
    <div>Cached<strong>${cached(row)}${unit}</strong></div></div>
    <p>Boundary ${boundary}${unit} · Cache age ${row.age} h</p>
    <p>${methods[method]} rank <b>${rank}</b> · ${limit} checks</p>
    <button id="detailsButton">Inspect decision ${svg('right')}</button>`;
}
new ResizeObserver(() => locate(selected)).observe($('timeline'));

// Keep the field values local. Only validated canonical timestamps and
// numeric fields are shown in the audit or exported to a CSV.
function loadSource(value) {
  custom = value;
  aggregated.clear();
  cacheKey = null;
  activeTrace = null;
  trace = null;
  $('dataset').selectedIndex = value ? 2 : 0;
  $('seed').value = '27001';
  $('filter').selectedIndex = 0;
  method = 'ensemble';
  render();
}
$('removeFile').onclick = () => loadSource(null);
$('import').onclick = () => {
  $('file').value = '';
  $('fileError').textContent = '';
  $('importDialog').showModal();
};
$('template').onclick = () => {
  const link = document.createElement('a');
  const lines = ['timestamp,temperature,humidity'];
  for (let i = 0; i < 240; i++) {
    const stamp = new Date(Date.UTC(2026, 6, 1, i)).toISOString().slice(0, 16).replace('T', ' ');
    const a = (34 + Math.sin(i / 3) * 4).toFixed(1), b = (72 + Math.cos(i / 5) * 14).toFixed(1);
    lines.push([stamp, a, b].join(','));
  }
  link.download = 'VeriSense-example.csv';
  link.href = URL.createObjectURL(new Blob([lines.join('\r\n')], {type:'text/csv'}));
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
};
let uploadId = 0;
$('cancelFile').onclick = () => $('importDialog').close();
$('importDialog').onclose = () => { uploadId++; $('file').value = ''; };
async function readFile(file) {
  if (!file) return;
  const id = ++uploadId;
  try {
    if (file.size > 2000000) throw new Error('Choose a CSV smaller than 2 MB.');
    const text = await file.text();
    if (id !== uploadId || !$('importDialog').open) return;
    const local = sensorCSV(text);
    $('importDialog').close();
    loadSource(local);
  } catch (e) {
    $('fileError').textContent = e.message;
    $('file').value = '';
  }
}
$('file').onchange = () => readFile($('file').files[0]);
$('dropZone').ondragover = e => e.preventDefault();
$('dropZone').ondrop = e => { e.preventDefault(); readFile(e.dataTransfer.files[0]); };
$('theme').onclick = () => {
  const dark = document.body.classList.toggle('dark');
  $('theme').setAttribute('aria-pressed', dark);
  $('theme').innerHTML = svg(dark ? 'sun' : 'moon');
  render();
};
render();
