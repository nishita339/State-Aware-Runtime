// The original six methods and two exploratory models share identical quotas.
const methods = {
  random: 'Random', stale_random: 'Random stale', oldest: 'Oldest first',
  threshold: 'Threshold', ml: 'ML model', hybrid: 'Hybrid', online: 'Online ML', ensemble: 'Ensemble'
};
const budgets = [1, 2, 5, 10, 20];

function predict(x) {
  let z = data.base;
  for (const tree of data.trees) {
    let node = tree[0];
    while (node[2]) node = tree[x[node[0]] <= node[1] ? node[2] : node[3]];
    z += node[4];
  }
  return 1 / (1 + Math.exp(-z));
}
function alertCode(a, b) {
  return +(a > 35) + 2 * (b >= 80);
}

// Online logistic regression for each alert bit. Distance is scaled in units
// of typical hourly motion. Positive direction means moving toward a crossing.
class CrossingModel {
  constructor(bit, boundary, scale) {
    this.bit = bit;
    this.boundary = boundary;
    this.scale = scale;
    this.weights = [-0.3, -1.8, 0, 0.5, 0.35, 0, 0, 0, 0];
    this.squares = this.weights.map(() => 1);
  }

  estimate(start, endHour, age, target = null) {
    const active = +(!!(start.code & this.bit));
    const direction = active ? -1 : 1;
    const value = this.bit === 1 ? start.a : start.b;
    const velocity = this.bit === 1 ? start.dt : start.dh;
    const distance = Math.abs(value - this.boundary) / (this.scale * Math.sqrt(age));
    const radians = Math.PI / 12;
    const mid = (endHour - age / 2) * radians;
    const x = [
      1, Math.min(distance, 9), Math.log(age), active,
      direction * Math.tanh(velocity / this.scale),
      direction * Math.cos(mid), direction * Math.sin(mid),
      Math.cos(endHour * radians), Math.sin(endHour * radians)
    ];
    let z = 0;
    for (let i = 0; i < x.length; i++) z += x[i] * this.weights[i];
    const p = 1 / (1 + Math.exp(-z));
    if (target !== null) {
      const crossed = +!!((start.code ^ target) & this.bit);
      for (let i = 0; i < x.length; i++) {
        const gradient = (crossed - p) * x[i];
        this.squares[i] += gradient * gradient;
        this.weights[i] += 0.14 * gradient / Math.sqrt(this.squares[i]);
      }
    }
    return p;
  }
}

class OnlineRanker {
  constructor() {
    this.heat = new CrossingModel(1, 35, 1.6);
    this.humidity = new CrossingModel(2, 80, 5);
    this.history = new Map();
    this.latest = null;
  }

  // Takes only the delivered reading or null. Never learns from audit labels.
  step(i, hour, first, delivered) {
    if (first) {
      this.history.clear();
      this.latest = null;
    }
    this.history.delete(i - 13);
    if (delivered) {
      const { a, b, code } = delivered;
      for (const lag of [1, 2, 4, 8, 12]) {
        const past = this.history.get(i - lag);
        if (!past) continue;
        this.heat.estimate(past, hour, lag, code);
        this.humidity.estimate(past, hour, lag, code);
      }
      const prev = this.latest;
      const dt = prev ? (a - prev.a) / (i - prev.i) : 0;
      const dh = prev ? (b - prev.b) / (i - prev.i) : 0;
      this.latest = { i, a, b, code, dt, dh };
      this.history.set(i, this.latest);
      return { online: -Infinity, heat: 0, humidity: 0 };
    }
    const age = i - this.latest.i;
    const heat = this.heat.estimate(this.latest, hour, age);
    const humidity = this.humidity.estimate(this.latest, hour, age);
    return { online: heat + humidity - heat * humidity, heat, humidity };
  }
}

// Recursive least squares for one of eight forecast horizons. The two outputs
// share a 17-dimensional inverse covariance matrix. Update only at delivery.
class Horizon {
  constructor(lag) {
    this.inverse = new Float64Array(17 * 17);
    for (let i = 0; i < 17; i++) this.inverse[i * 18] = 1 / 8;
    this.projected = new Float64Array(17);
    this.weights = [new Float64Array(17), new Float64Array(17)];
    this.variance = [1.6 ** 2 * lag, 25 * lag];
    this.local = Array.from({length: 8}, () => [...this.variance]);
    this.count = 0;
  }

  dot(w, x) {
    let sum = 0;
    for (let i = 0; i < 17; i++) sum += w[i] * x[i];
    return sum;
  }

  update({x, a, b}, delivered, hour) {
    const P = this.inverse, px = this.projected;
    for (let i = 0; i < 17; i++) {
      let v = 0;
      for (let j = 0; j < 17; j++) v += P[17 * i + j] * x[j];
      px[i] = v;
    }
    const den = .997 + this.dot(px, x);
    const local = this.local[Math.floor(hour / 3)];
    for (let k = 0; k < 2; k++) {
      const weights = this.weights[k];
      const error = (k ? delivered.b - b : delivered.a - a) - this.dot(weights, x);
      for (let i = 0; i < 17; i++) weights[i] += error * px[i] / den;
      this.variance[k] += .02 * (Math.min(9 * this.variance[k], error ** 2) - this.variance[k]);
      local[k] += .08 * (Math.min(9 * this.variance[k], error ** 2) - local[k]);
    }
    for (let i = 0; i < 17; i++) {
      for (let j = 0; j < 17; j++) {
        const k = i * 17 + j;
        P[k] = (P[k] - px[i] * px[j] / den) / .997;
      }
    }
    this.count++;
  }

  predict({x, a, b}, hour) {
    const local = this.local[Math.floor(hour / 3)];
    const flip = (k, delta, active, floor) => {
      const sd = Math.max(floor, Math.sqrt(.3 * this.variance[k] + .7 * local[k]));
      const z = 1.7 * delta * (active ? -1 : 1) / sd;
      return 1 / (1 + Math.exp(Math.min(40, Math.max(-40, z))));
    };
    const temp = a + this.dot(this.weights[0], x);
    const rh = b + this.dot(this.weights[1], x);
    const heat = flip(0, 35 - temp, a > 35, .2);
    const humid = flip(1, 80 - rh, b >= 80, .5);
    return { temp, rh, heat, humid, score: heat + humid - heat * humid,
      weight: .7 * Math.min(1, this.count / 80), pairs: this.count };
  }
}

class Ensemble {
  constructor() {
    this.online = new OnlineRanker();
    this.models = Array.from({length: 8}, (_, i) => new Horizon(i + 1));
    this.history = new Map();
  }

  step(i, hour, first, delivered) {
    const base = this.online.step(i, hour, first, delivered);
    if (first) this.history.clear();
    this.history.delete(i - 25);
    if (!delivered) {
      const age = i - this.online.latest.i;
      if (age > 8) return {...base, ensemble: base.online};
      const forecast = this.models[age - 1].predict(this.history.get(i - age), hour);
      const ensemble = (1 - forecast.weight) * base.online + forecast.weight * forecast.score;
      return {...base, ensemble, forecast};
    }
    this.models.forEach((model, k) => {
      const past = this.history.get(i - k - 1);
      if (past) model.update(past, delivered, hour);
    });
    const { a, b, dt, dh } = this.online.latest;
    let at = 0, ah = 0;
    for (const row of this.history.values()) { at += row.a; ah += row.b; }
    at = this.history.size ? at / this.history.size : a;
    ah = this.history.size ? ah / this.history.size : b;
    const phase = hour * Math.PI / 12, sin = Math.sin(phase), cos = Math.cos(phase);
    const s2 = Math.sin(2 * phase), c2 = Math.cos(2 * phase);
    const t = (a - 18) / 12, h = (b - 50) / 25, mean = (at - 18) / 12;
    const x = [1, sin, cos, s2, c2, t, h, Math.tanh(dt / 2), Math.tanh(dh / 6),
      t * sin, t * cos, h * sin, h * cos, Math.tanh((a - at) / 6), Math.tanh((b - ah) / 20),
      mean * c2, mean * s2];
    this.history.set(i, {x, a, b});
    return {...base, ensemble: -Infinity};
  }
}

function rankRows(rows, schedule, profile, width = 100) {
  if (![100, 500].includes(width)) throw new Error('Unknown window size');
  const model = new Ensemble();
  const out = [];
  let history = [], ja = 0, jb = 0, lastTime;
  for (let i = 0; i < rows.length; i++) {
    const ts = rows[i][0];
    const time = Date.parse(ts.replace(' ', 'T') + 'Z');
    const first = time - lastTime !== 3600000;
    lastTime = time;
    const src = schedule[profile][i], age = i - src;
    const [, a, b] = rows[src];
    const code = alertCode(a, b), prev = out[i - 1];
    if (first) {
      history = [];
      ja = jb = 0;
    } else if (!age) {
      ja = Math.abs(a - prev.a);
      jb = Math.abs(b - prev.b);
    }
    history.push([+(age > 0), +(!first && (a !== prev.a || b !== prev.b)), +(!first && code !== prev.code)]);
    if (history.length > 5) history.shift();
    const counts = [0, 1, 2].map(k => history.reduce((sum, h) => sum + h[k], 0));
    const ml = predict([1, 0, 0, age, a, b, code, ja, jb, ...counts, Math.abs(a - 35.5), Math.abs(b - 79.5), 0, 0]);
    const threshold = age ? -Math.min(Math.abs(a - 35), Math.abs(b - 80)) : -Infinity;
    const risk = model.step(i, +ts.slice(11, 13), first, age ? null : { a, b, code });
    out.push({ i, ts, a, b, age, code, ml, threshold, ...risk, tie: schedule.tie[i],
      random: 0, stale_random: +(age > 0), oldest: age, rank: {} });
  }
  for (let i = 0; i < out.length; i += width) {
    const batch = out.slice(i, i + width);
    for (const method of Object.keys(methods)) {
      if (method === 'hybrid') batch.forEach(e => e.hybrid = -e.rank.ml - e.rank.threshold);
      batch.sort((a, b) => b[method] - a[method] || a.tie - b.tie);
      batch.forEach((e, j) => {
        e.rank[method] = j;
        e.size = batch.length;
      });
    }
  }
  return out;
}

function simulate(profile, seed, width = 100, dataset = data) {
  const out = rankRows(dataset.rows, dataset.schedules[seed - 27001], profile, width);
  // Entire selection order is fixed before opening the audit data.
  out.forEach((e, i) => {
    e.expected = alertCode(...dataset.rows[i].slice(1));
    e.wrong = e.code !== e.expected;
  });
  return out;
}

const picked = (e, method, budget) => e.rank[method] < Math.floor(e.size * budget / 100);
function stats(out, budget) {
  const errors = out.filter(e => e.wrong).length;
  return Object.keys(methods).map(method => {
    const chosen = out.filter(e => picked(e, method, budget));
    return { method, checks: chosen.length, errors, caught: chosen.filter(e => e.wrong).length };
  });
}

// Numeric CSVs are parsed locally. Accept ordinary quoted fields and CRLF,
// but reject embedded newlines, invalid clocks and multiple samples per hour.
function sensorCSV(text) {
  const lines = text.replace(/^\uFEFF/, '').trim().split(/\r?\n/);
  if (lines.length < 101 || lines.length > 20001) {
    throw new Error('Provide 100 to 20,000 hourly readings plus a header.');
  }
  const fields = line => line.split(',').map(v => v.trim().replace(/^"([^"]*)"$/, '$1').trim());
  const header = fields(lines[0]).map(v => v.toLowerCase());
  const names = [['timestamp','time','datetime'], ['temperature','temperature_c','temp','t'], ['humidity','rh','rh_pct']];
  const columns = names.map(keys => header.findIndex(v => keys.includes(v)));
  if (columns.includes(-1) || names.some(keys => header.filter(v => keys.includes(v)).length !== 1)) {
    throw new Error('Expected one timestamp, temperature and humidity column.');
  }
  const rows = [], starts = [];
  let lastTime, contiguous = 0;
  const number = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$/;
  for (let i = 1; i < lines.length; i++) {
    const parts = fields(lines[i]);
    const error = s => { throw new Error(`Line ${i+1} · ${s}`); };
    if (parts.length !== header.length) error('Column count differs from the header.');
    const [stamp, temperature, humidity] = columns.map(k => parts[k]);
    const match = stamp.match(/^(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d)(?::00)?Z?$/);
    if (!match) error('Use YYYY-MM-DD HH:MM or an ISO timestamp in UTC.');
    const iso = match[1] + 'T' + match[2] + ':00.000Z';
    const time = Date.parse(iso);
    if (!Number.isFinite(time) || new Date(time).toISOString() !== iso) error('Invalid date or time.');
    if (i > 1 && (time <= lastTime || (time - lastTime) % 3600000 !== 0)) {
      error('Use ascending hourly timestamps with no duplicates. Whole-hour gaps are allowed.');
    }
    const fresh = i === 1 || time - lastTime !== 3600000;
    if (!fresh) contiguous++;
    lastTime = time;
    if (!number.test(temperature) || +temperature < -100 || +temperature > 100) error('Temperature must be between -100 and 100 °C.');
    if (!number.test(humidity) || +humidity < 0 || +humidity > 100) error('Humidity must be between 0 and 100%.');
    starts.push(fresh);
    rows.push([match[1] + ' ' + match[2], +temperature, +humidity]);
  }
  if (!contiguous) throw new Error('No consecutive hourly readings found.');
  return { rows, schedules: Array.from({length:10}, (_, k) => makeSchedule(starts, 27001 + k)) };
}

// Shared random draws for both failure patterns. A separate tie permutation
// gives every strategy the same deterministic ordering of equal scores.
function makeSchedule(starts, seed) {
  function rng(s) {
    return () => {
      s = (Math.imul(s, 1664525) + 1013904223) >>> 0;
      return s / 4294967296;
    };
  }
  const random = rng(seed), tieDraw = rng(seed + 100000);
  const tie = starts.map((_, i) => i);
  for (let i = tie.length - 1; i > 0; i--) {
    const j = Math.floor(tieDraw() * (i + 1));
    [tie[i], tie[j]] = [tie[j], tie[i]];
  }
  const brief = [], bursty = [];
  for (let i = 0; i < starts.length; i++) {
    const u = random();
    brief.push(!starts[i] && u < .24 ? brief[i-1] : i);
    const rate = bursty[i-1] < i-1 ? .72 : .17;
    bursty.push(!starts[i] && u < rate ? bursty[i-1] : i);
  }
  return { tie, brief, bursty };
}
