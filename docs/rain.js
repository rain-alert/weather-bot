// חישובי הגשם של האתר: אותן נוסחאות בדיוק כמו outlook/calib.py, ובדיקה אוטומטית משווה ביניהן (tests/test_rain_js.py).
// אין כאן גישה לדף. נכנסות תחזיות של מודלים (מאיות מ"מ לשעה, null = המודל לא מגיע לשעה), ויוצאת תשובה
'use strict';
const Rain = (() => {
  // הקבועים שנלמדו מהמדידות, בדיוק כמו ב-outlook/calib.json (הבדיקה האוטומטית משווה). הם כאן ולא בקובץ התחזית, כדי שהחישוב והמספרים שלו יתחלפו תמיד יחד
  let C = {
    coef: [-5.3399, 3.2066, 2.0599],
    kx: [0, 0.004, 0.008, 0.014, 0.022, 0.035, 0.055, 0.08, 0.12, 0.18, 0.25, 0.35, 0.45, 0.55, 0.65, 0.75, 0.85, 0.93, 1],
    ky: [0.0, 0.0007, 0.0037, 0.016, 0.031, 0.0539, 0.0802, 0.1122, 0.1625, 0.2345, 0.2938, 0.3517, 0.4327, 0.5033, 0.5993, 0.7173, 0.8546, 0.9492, 1.0],
    q: {'0.1': [0.2682, 0.5911, -0.2276], '0.25': [0.2329, 0.9784, -0.2975], '0.5': [0.391, 1.177, -0.2356], '0.75': [0.8205, 1.3972, -0.2729], '0.9': [1.4526, 1.6353, -0.4079]},
    ex: {'1': [-5.7335, 0.001, 1.4529, 2.3939, 1.4927], '5': [-6.8564, 0.4883, 1.1199, 1.8649, 1.0853], '10': [-7.6875, 0.5697, 0.9919, 1.4416, 1.0749], '20': [-8.7188, 0.8691, 1.9989, -0.4502, 0.8308]},
    yes: 0.7, no: 0.1, hour: 0.3, near: 3, min_models: 5, max_day: 6
  };
  const sig = z => 1 / (1 + Math.exp(-Math.min(30, Math.max(-30, z))));
  function interp(x, X, Y) {
    if (x <= X[0]) return Y[0];
    for (let i = 1; i < X.length; i++) if (x <= X[i]) return Y[i - 1] + (Y[i] - Y[i - 1]) * (x - X[i - 1]) / (X[i] - X[i - 1]);
    return Y[Y.length - 1];
  }

  // מה המודלים אומרים על השעות [a, b). נספרים רק מודלים שמכסים את כל החלון
  function features(mm, a, b) {
    const who = [], each = [];
    let lg = 0, wet = 0, near = 0, sum = 0;
    if (b > a) for (const id of Object.keys(mm)) {
      const v = mm[id];
      let s = 0, top = 0, ok = b <= v.length;
      for (let h = a; ok && h < b; h++) { if (v[h] == null) ok = false; else s += v[h]; }
      if (!ok) continue;
      for (let h = Math.max(0, a - C.near); h < Math.min(v.length, b + C.near); h++) if (v[h] > top) top = v[h];
      who.push(id); each.push(s / 100);
      lg += Math.log1p(4 * s / 100); wet += s >= 10; near += top >= 10; sum += s / 100;
    }
    const n = who.length;
    return n ? {n, lg: lg / n, wet: wet / n, near: near / n, mm: sum / n, each, who} : {n: 0, each, who};
  }
  const chance = f => f.n < C.min_models ? null
    : interp(sig(C.coef[0] + C.coef[1] * Math.sqrt(Math.max(0, f.lg)) + C.coef[2] * f.near), C.kx, C.ky);
  const byNum = o => Object.keys(o).sort((x, y) => x - y);
  // כמה יירד אם יירד: אחוזון -> מ"מ
  function amount(f) {
    const s = Math.sqrt(Math.max(0, f.mm)), out = {};
    let last = 0;
    for (const k of byNum(C.q)) { const c = C.q[k]; last = Math.max(last, Math.max(0, c[0] + c[1] * s + c[2] * f.lg) ** 2); out[k] = last; }
    return out;
  }
  // הסיכוי ליותר מ-1, 5, 10 ו-20 מ"מ. אף פעם לא יותר מהסיכוי לגשם עצמו
  function exceed(f, p) {
    const x = [1, f.lg, f.wet, f.near, Math.sqrt(Math.max(0, f.mm))], out = {};
    let top = p == null ? 1 : p;
    for (const k of byNum(C.ex)) { top = Math.min(top, sig(C.ex[k].reduce((t, c, i) => t + c * x[i], 0))); out[k] = top; }
    return out;
  }
  const answer = p => p == null ? null : p >= C.yes ? 'yes' : p <= C.no ? 'no' : 'maybe';

  // הסכמה: כמה מודלים מראים גשם. זו לא ההסתברות: גם כשחצי מהמודלים מראים גשם, הוא יורד בערך ברבע מהמקרים
  function agree(f) {
    const wet = f.each.filter(x => x >= .1), s = f.wet;
    const level = s >= .9 || s <= .1 ? 'high' : s >= .75 || s <= .25 ? 'most' : 'split';
    const w = [...wet].sort((x, y) => x - y), lo = w[Math.floor(w.length * .2)], hi = w[Math.ceil(w.length * .8) - 1];
    return {level, wet: wet.length, n: f.n, amounts: w.length >= 4 && hi >= 5 && hi >= 4 * Math.max(lo, .5)};
  }
  // רמת אי הוודאות: לפי המרחק מ-0% ומ-100%, וברמה אחת יותר מהיום החמישי והלאה
  function doubt(p, daysAhead) {
    const k = p >= .85 || p <= .05 ? 0 : p >= C.yes || p <= C.no ? 1 : 2;
    return ['low', 'medium', 'high'][Math.min(2, k + (daysAhead >= 5 ? 1 : 0))];
  }
  const spans = (hours, keep) => {
    const out = [];
    for (const x of hours) if (keep(x)) { const l = out[out.length - 1]; if (l && l[1] === x.h) l[1] = x.h + 1; else out.push([x.h, x.h + 1]); }
    return out;
  };

  // התשובה המלאה לחלון שעות. prev = מה המודלים אמרו יממה קודם
  function ask(mm, a, b, {prev = null, daysAhead = 0} = {}) {
    const f = features(mm, a, b), p = chance(f);
    if (p == null) return {n: f.n, p: null, answer: null};
    const hours = [];
    for (let h = a; h < b; h++) { const g = features(mm, h, h + 1); hours.push({h, p: chance(g), mm: g.n ? g.mm : null}); }
    const models = Object.keys(mm).map(id => {
      const i = f.who.indexOf(id);
      return {id, mm: i < 0 ? null : f.each[i], hours: i < 0 ? null : spans(mm[id].slice(a, b).map((v, k) => ({h: a + k, v})), x => x.v >= 10)};
    });
    const out = {n: f.n, p, answer: answer(p), q: amount(f), ex: exceed(f, p), mean: f.mm, hours, spans: spans(hours, x => x.p != null && x.p >= C.hour),
      models, agree: agree(f), doubt: doubt(p, daysAhead), change: null};
    if (prev) {
      const g = features(prev, a, b), p0 = chance(g);
      if (p0 != null) {
        const m0 = amount(g)['0.5'], m1 = out.q['0.5'], more = Math.max(m0, m1), less = Math.max(.5, Math.min(m0, m1));
        const big = out.answer !== answer(p0) || Math.abs(p - p0) >= .25 || (out.answer === 'yes' && more - less >= 10 && more >= 2 * less);
        out.change = {p: p0, answer: answer(p0), mid: m0, big, dir: Math.abs(p - p0) >= .05 ? Math.sign(p - p0) : big ? Math.sign(m1 - m0) : 0};
      }
    }
    return out;
  }

  // --- איך כותבים מספרים: בלי דיוק שאין ---
  // העיגול לא חוצה את הסף: 68% הוא עוד אי-ודאות, ולכן נכתב 65% ולא 70%
  const pct = p => {
    if (p < .05) return 'פחות מ-5%';
    if (p >= .95) return 'מעל 95%';
    const r = Math.round(p * 20) * 5;
    return `${answer(p) === 'maybe' ? Math.min(C.yes * 100 - 5, Math.max(C.no * 100 + 5, r)) : r}%`;
  };
  const mmRound = x => x < 1 ? 0 : x < 20 ? Math.round(x) : Math.round(x / 5) * 5;
  function range(q) {
    const lo = mmRound(q['0.1']), hi = mmRound(q['0.9']);
    return hi < 1 ? 'פחות ממ״מ אחד' : lo < 1 ? `עד ${hi} מ״מ` : lo === hi ? `בערך ${hi} מ״מ` : `${lo} עד ${hi} מ״מ`;
  }
  const middle = q => { const m = mmRound(q['0.5']); return m < 1 ? 'פחות ממ״מ' : `${m} מ״מ`; };

  const api = {use(cal) { C = cal; return api; }, get cal() { return C; }, features, chance, amount, exceed, answer, agree, doubt, ask, pct, range, middle, mmRound};
  return api;
})();
if (typeof module !== 'undefined') module.exports = Rain;
