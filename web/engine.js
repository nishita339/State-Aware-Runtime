// The original six methods and the exploratory online model share identical quotas.
const methods = {
  random: 'Random', stale_random: 'Random stale', oldest: 'Oldest first',
  threshold: 'Threshold', ml: 'ML model', hybrid: 'Hybrid', online: 'Online ML'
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

function rankRows(rows, schedule, profile) {
  const online = new OnlineRanker();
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
    const risk = online.step(i, +ts.slice(11, 13), first, age ? null : { a, b, code });
    out.push({ i, ts, a, b, age, code, ml, threshold, ...risk, tie: schedule.tie[i],
      random: 0, stale_random: +(age > 0), oldest: age, rank: {} });
  }
  for (let i = 0; i < out.length; i += 100) {
    const batch = out.slice(i, i + 100);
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

function simulate(profile, seed) {
  const out = rankRows(data.rows, data.schedules[seed - 27001], profile);
  // Entire selection order is fixed before opening the audit data.
  out.forEach((e, i) => {
    e.expected = alertCode(...data.rows[i].slice(1));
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
