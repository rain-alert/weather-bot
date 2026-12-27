// התחזית: הנתונים של מנוע התחזית (הענף forecast), והלשוניות "ירד גשם?", "תחזית" ו"ערים".
// כל תשובה מחושבת כאן מהמודלים עצמם עם rain.js. שעות = מספר השעות מאז 1970, כדי ששעון קיץ וחצות לא יבלבלו
'use strict';

// ------------------------------------------------------------------ זמנים
const nowH = () => Math.floor(Date.now() / HOUR);
const clock = h => hm(new Date(h * HOUR));
const until = h => clock(h) === '00:00' ? 'חצות' : clock(h), toHour = h => clock(h) === '00:00' ? 'לחצות' : `ל-${clock(h)}`;
function dayStart(key) {                                   // חצות בישראל, גם בשעון קיץ
  for (const off of ['+02:00', '+03:00']) { const d = new Date(`${key}T00:00:00${off}`); if (dayKey(d) === key && hm(d) === '00:00') return d / HOUR; }
  return new Date(`${key}T00:00:00+02:00`) / HOUR;
}
const DAYS = 7;
function days() {                                          // היום ועוד 6 ימים: זה הטווח שנבדק מול המדידות
  const t = dayStart(dayKey(new Date())), keys = Array.from({length: DAYS + 1}, (_, i) => dayKey(new Date((t + 24 * i + 12) * HOUR)));
  return keys.slice(0, DAYS).map((key, i) => {
    const noon = new Date((dayStart(key) + 12) * HOUR);
    return {key, i, a: dayStart(key), b: dayStart(keys[i + 1]), name: i === 0 ? 'היום' : i === 1 ? 'מחר' : F.weekday.format(noon), short: F.short.format(noon)};
  });
}
const inDay = d => d.i === 0 ? 'היום' : d.i === 1 ? 'מחר' : `ב${d.name}`;
function atHour(day, h) {                                  // השעה h על השעון ביום הזה. מעל 24 = למחרת
  const base = day.a + h, want = ((h % 24) + 24) % 24;
  return [0, -1, 1].map(x => base + x).find(x => +clock(x).slice(0, 2) === want) ?? base;
}

// ------------------------------------------------------------------ נתונים
const OLD_H = 12;                                          // תחזית ישנה מזה: עוברים לקריאה ישירה של אותם מודלים
const Fc = {ix: null, p: null, home: null, warn: null, loc: store.get('place', {id: HOME.id, name: HOME.name}), failed: false};
const files = new Map();
const tooOld = p => Date.now() / 1000 - p.made > OLD_H * 3600;
async function placeFile(id) {
  const hit = files.get(id);
  if (hit && Date.now() - hit.at < 9 * 60000) return hit.p;
  let p = await getJson('forecast', `p/${id}.json`);
  if (!p || tooOld(p)) p = await direct(id) || p;
  if (p) files.set(id, {at: Date.now(), p});
  return p || (hit && hit.p) || null;
}
// גיבוי: אם המנוע לא התעדכן, אותם 10 מודלים ישירות מ-Open-Meteo, באותה נוסחה. בלי הטמפרטורות הרשמיות
let spare = null;
async function direct(id) {
  const place = Fc.ix && Fc.ix.places.find(x => x[0] === id) || (id === HOME.id ? [id, HOME.name, HOME.lat, HOME.lon] : null);
  if (!place) return null;
  try {
    spare = spare || await (await fetch('spare.json')).json();
    const r = await fetch('https://api.open-meteo.com/v1/forecast?' + new URLSearchParams({latitude: place[2], longitude: place[3], hourly: 'precipitation', models: spare.models.map(m => m.api).join(),
      forecast_days: DAYS + 1, timezone: 'GMT', timeformat: 'unixtime', cell_selection: 'nearest', past_days: 1}));
    if (!r.ok) return null;
    const h = (await r.json()).hourly, t0 = dayStart(dayKey(new Date())), from = h.time.findIndex(t => t / 3600 === t0 + 1), now = {};
    // ב-Open-Meteo הערך של 15:00 הוא הגשם שירד בין 14:00 ל-15:00
    spare.models.forEach(m => { const v = h['precipitation_' + m.api]; if (from >= 0 && v && v.some(x => x != null)) now[m.id] = v.slice(from).map(x => x == null ? null : Math.round(x * 100)); });
    return Object.keys(now).length ? {id, name: place[1], t0, made: Math.floor(Date.now() / 1000), now, prev: null, direct: true} : null;
  } catch (e) { return null; }
}
const models = () => (Fc.ix && Fc.ix.models) || (spare && spare.models) || [];

// התשובה לשעות [a, b)
function ask(p, a, b) {
  const z = p.t0, move = l => l.map(([x, y]) => [x + z, y + z]), today = dayStart(dayKey(new Date()));
  const r = Rain.ask(p.now, a - z, b - z, {prev: p.prev, daysAhead: Math.max(0, Math.floor((a - today) / 24))});
  if (r.p == null) return r;
  r.hours.forEach(h => { h.h += z; });
  r.spans = move(r.spans);
  r.models.forEach(m => { if (m.hours) m.hours = move(m.hours); });
  return r;
}
const memo = new Map();
function week(p) {                                         // תשובה לכל יום. היום נספר מהשעה הנוכחית
  const k = `${p.id}|${p.made}|${nowH()}`;
  if (!memo.has(k)) { if (memo.size > 20) memo.clear(); memo.set(k, days().map(d => { const a = Math.max(d.a, nowH()); return {...d, from: a, r: ask(p, a, d.b)}; })); }
  return memo.get(k);
}

// ------------------------------------------------------------------ מזג האוויר לפי השירות המטאורולוגי
const WX = Object.fromEntries(['sun', 'moon', 'part', 'partn', 'cloud', 'fog', 'wind', 'drizzle', 'rain', 'heavy', 'storm', 'snow'].map(n => [n, `<img class="wx-i" src="wx/${n}.webp" alt="" width="132" height="132" decoding="async">`]));
const CLOUDY = {sun: .08, moon: .08, part: .45, partn: .45, wind: .4, cloud: .8, fog: .75, drizzle: .85, rain: 1, heavy: 1, storm: 1, snow: 1};     // כמה עננים מצוירים בשמיים
const CODE = {
  1250: ['sun', 'בהיר'], 1220: ['part', 'מעונן חלקית'], 1230: ['cloud', 'מעונן'], 1570: ['fog', 'אובך'], 1010: ['fog', 'סופות חול'], 1160: ['fog', 'ערפל'], 1310: ['sun', 'חם'],
  1580: ['sun', 'חם מאוד'], 1270: ['sun', 'הביל'], 1320: ['part', 'קר'], 1590: ['part', 'קר מאוד'], 1300: ['part', 'קרה'], 1260: ['wind', 'רוחות חזקות'],
  1530: ['drizzle', 'ייתכן גשם', 1], 1540: ['drizzle', 'ייתכן גשם', 1], 1560: ['drizzle', 'גשם קל', 2], 1140: ['rain', 'גשום', 2], 1020: ['storm', 'סופות רעמים', 2], 1510: ['storm', 'סוער', 2],
  1080: ['snow', 'שלג וגשם', 2], 1070: ['snow', 'שלג קל', 2], 1060: ['snow', 'שלג', 2]
};
// הסמל מתאים תמיד לתשובה של האתר. כשהתחזית הרשמית אומרת אחרת, זה כתוב במילים
function look(code, answer) {
  const c = CODE[code], wet = c ? c[2] || 0 : 0;
  if (answer === 'yes') return wet === 2 ? c : ['rain', 'גשום'];
  if (answer === 'no') return c && !wet ? c : c ? ['cloud', 'מעונן'] : null;
  return c || ['drizzle', 'ייתכן גשם'];
}
const official = (p, key) => ((p.ims && p.ims.d) || []).find(d => d[0] === key) || null;       // [תאריך, מינימום, מקסימום, קוד, UV]
function clash(code, answer) {                             // התחזית הרשמית אומרת משהו אחר מהתשובה
  const c = CODE[code];
  return c && ((answer === 'no' && c[2] === 2) || (answer === 'yes' && !c[2])) ? c[1] : null;
}
// הקובץ של השירות מתחיל מהשעה הבאה, ולכן בשעה הנוכחית לוקחים אותה
const hourly = (p, name, h) => { const x = p.ims, v = x && x[name]; return v ? v[h - x.h0] ?? (h === x.h0 - 1 ? v[0] : null) ?? null : null; };
function isNight(h, lat = 32, lon = 35) {                  // זריחה ושקיעה בקירוב של דקות, מספיק לסמל
  const d = new Date(h * HOUR), n = (d - Date.UTC(d.getUTCFullYear(), 0, 0)) / 864e5, r = Math.PI / 180, dec = -23.44 * Math.cos(2 * Math.PI / 365 * (n + 10)) * r;
  const half = Math.acos(-Math.tan(lat * r) * Math.tan(dec)) / r / 15, noon = 12 - lon / 15, x = d.getUTCHours() + .5;
  return x < noon - half || x > noon + half;
}

// ------------------------------------------------------------------ ניסוח
const ANSWER = {yes: ['צפוי גשם', 'צפוי גשם'], no: ['לא צפוי גשם', 'לא צפוי'], maybe: ['קיימת אי-ודאות', 'אי-ודאות']};
const MARK = {
  yes: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M7 13.5a4.7 4.7 0 1 1 1.5-9.1A5.6 5.6 0 0 1 19.2 7a3.8 3.8 0 0 1-1 6.5z"/><path d="m8.5 17-1.3 3M13 17l-1.3 3M17.5 17l-1.3 3"/></svg>',
  no: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
  maybe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" aria-hidden="true"><path d="M8.5 9a3.5 3.5 0 1 1 5.2 3.1c-1.1.6-1.7 1.2-1.7 2.4M12 18.5v.1"/></svg>'
};
const chipOf = (a, short = 1) => `<span class="ans ${a}">${MARK[a]}${ANSWER[a][short]}</span>`;
const pc = p => bdi(Rain.pct(p));
const tiny = p => p == null ? '-' : p < .05 ? 'לא צפוי' : p >= .95 ? bdi('95%+') : pc(p);
const DOUBT = {low: 'נמוכה', medium: 'בינונית', high: 'גבוהה'}, AGREE = {high: ['גבוהה', 'המודלים מסכימים'], most: ['בינונית', 'רוב המודלים מסכימים'], split: ['נמוכה', 'המודלים חלוקים']};
function spanText(r, a, b) {                               // השעות שבהן הגשם סביר
  const s = [];
  r.spans.forEach(x => { const l = s[s.length - 1]; if (l && x[0] - l[1] <= 1) l[1] = x[1]; else s.push([...x]); });
  if (!s.length) return null;
  if (s.length === 1 && s[0][0] <= a && s[0][1] >= b && b - a > 1) return 'לאורך כל השעות';
  if (s.length > 3) return `לסירוגין, בין ${clock(s[0][0])} ${toHour(s[s.length - 1][1])}`;
  return s.map(([x, y]) => `${clock(x)} עד ${until(y)}`).join(', ');
}
function sentence(r) {
  if (r.answer === 'no') return r.p <= .05 ? `הסיכוי לגשם ${pc(r.p)}.` : `הסיכוי לגשם נמוך: ${pc(r.p)}.`;
  if (r.answer === 'yes') return `הסיכוי לגשם ${pc(r.p)}. הכמות הצפויה: ${Rain.range(r.q)}.`;
  return `הסיכוי לגשם ${pc(r.p)}. אי אפשר להבטיח גשם, ואי אפשר לשלול אותו.`;
}
function changeText(c, r) {
  if (!c) return null;
  const up = c.dir > 0;
  if (c.answer !== r.answer) return `אתמול התשובה הייתה ״${ANSWER[c.answer][0]}״ (${Rain.pct(c.p)}), והיום ״${ANSWER[r.answer][0]}״ (${Rain.pct(r.p)}).`;
  if (Math.abs(c.p - r.p) >= .1) return `הסיכוי ${up ? 'עלה' : 'ירד'} מאתמול: ${Rain.pct(c.p)} לפני, ${Rain.pct(r.p)} עכשיו.`;
  if (c.big) return `הכמות הצפויה ${r.q['0.5'] > c.mid ? 'עלתה' : 'ירדה'} מאתמול: ${Rain.mmRound(c.mid)} מ״מ לפני, ${Rain.mmRound(r.q['0.5'])} מ״מ עכשיו (הערך האמצעי).`;
  return null;
}
const madeText = p => `${p.direct ? 'נקרא ישירות מהמודלים' : 'חושב'} ב-${bdi(hm(new Date(p.made * 1000)))}${dayKey(new Date(p.made * 1000)) === dayKey(new Date()) ? '' : ' ב-' + F.short.format(new Date(p.made * 1000))}`;
const oldNote = p => tooOld(p) ? `<p class="old">התחזית לא התעדכנה כבר ${Math.round((Date.now() / 1000 - p.made) / 3600)} שעות, וייתכן שהיא כבר השתנתה.</p>` : '';
function newestRun() { const t = Math.max(0, ...models().map(m => m.run || 0)); return t ? `הריצה החדשה ביותר של מודל: ${F.short.format(new Date(t * 1000))} בשעה ${hm(new Date(t * 1000))}` : ''; }

// ------------------------------------------------------------------ תרשימים
const inner = () => { const w = document.documentElement.clientWidth; return Math.min(1328, w) - 2 * Math.min(56, Math.max(18, w * .036)); };
// עמודה לכל פרק זמן: גובה = הסיכוי. מעבר עכבר או נגיעה מציגים את המספרים
function bars(list, {every = 1, mark, title, h = 150, days: split = false}) {
  // הזמן רץ מימין לשמאל, כמו השעות והימים בשאר הדף
  const W = Math.round(Math.max(inner(), list.length * 12 + 40)), R = W - 40, B = 24, T = 8, bw = R / list.length, y = p => T + (1 - p) * (h - T - B), gap = Math.max(Math.min(8, bw * .3), bw - 64), n = x => +x.toFixed(1);
  let g = [0, .5, 1].map(p => `<line x1="0" x2="${R}" y1="${y(p)}" y2="${y(p)}" stroke="var(--line)"/><text class="ax" x="${R + 6}" y="${y(p) + 4}">${p * 100}%</text>`).join('');
  list.forEach((x, i) => {
    const right = R - i * bw, left = right - bw, top = Math.min(y(0) - 2, y(x.p ?? 0)), r = Math.min(3, (y(0) - top) / 2, (bw - gap) / 2);
    if (split && x.label && i) g += `<line x1="${n(right)}" x2="${n(right)}" y1="${T}" y2="${y(0) + 6}" stroke="var(--mute)" opacity=".35"/>`;
    if (x.p != null) g += `<path d="M${n(left + gap / 2)} ${y(0)}V${n(top + r)}q0-${n(r)} ${n(r)}-${n(r)}h${n(bw - gap - 2 * r)}q${n(r)} 0 ${n(r)} ${n(r)}V${y(0)}z" fill="var(--water2)" opacity="${x.p >= mark ? 1 : .38}"/>`;
    if (x.label && (split || i % every === 0)) g += `<text class="ax" x="${n(split ? right - 4 : right - bw / 2)}" y="${h - 6}" text-anchor="${split ? 'end' : 'middle'}">${esc(x.label)}</text>`;
    g += `<rect class="hit" x="${n(left)}" y="${T}" width="${n(bw)}" height="${h - T - B}" fill="transparent" data-tip="${esc(x.tip)}"/>`;
  });
  return `<div class="chart scroll" tabindex="0" role="group" aria-label="${esc(title)}"><svg viewBox="0 0 ${W} ${h}" aria-hidden="true" style="direction:ltr;width:${W}px">${g}</svg></div>`;
}
// חלונית המספרים של כל התרשימים
const tip = document.body.appendChild(Object.assign(document.createElement('div'), {className: 'tip', hidden: true}));
document.addEventListener('pointerover', e => {
  const t = e.target.closest && e.target.closest('[data-tip]');
  tip.hidden = !t;
  if (!t) return;
  tip.textContent = t.dataset.tip;
  const r = t.getBoundingClientRect(), w = tip.offsetWidth;
  tip.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + 'px';
  tip.style.top = Math.max(8, r.top - tip.offsetHeight - 6) + 'px';
});
addEventListener('scroll', () => { tip.hidden = true; }, {passive: true, capture: true});

// השעות על רקע צבע השמיים של כל שעה: לילה, זריחה, יום, שקיעה. גובה העמודה למטה = הסיכוי לגשם
function hoursStrip(p, a, b) {
  const list = [];
  for (let h = a; h < b; h++) {
    const f = Rain.features(p.now, h - p.t0, h - p.t0 + 1), q = Rain.chance(f), t = hourly(p, 't', h), code = hourly(p, 'code', h), wet = CODE[code] ? CODE[code][2] : 0;
    let ic = CODE[code] ? CODE[code][0] : null;
    if (q >= .35) ic = wet === 2 && ic !== 'drizzle' ? ic : f.mm >= 4 ? 'heavy' : f.mm >= .5 ? 'rain' : 'drizzle';
    else if (wet) ic = q >= .1 ? 'drizzle' : 'cloud';
    if (isNight(h)) ic = ic === 'sun' ? 'moon' : ic === 'part' ? 'partn' : ic;
    list.push({h, q, t, ic, key: dayKey(new Date(h * HOUR)), wet: q >= .35 ? 1 : ic && CLOUDY[ic] > .7 ? .35 : 0});
  }
  const at = i => list[Math.max(0, Math.min(list.length - 1, i))].wet;                   // בלי פסים: מצב השמיים מתחלף ברכות משעה לשעה
  list.forEach((x, i) => { x.c = Scene.tone((x.h + .5) * HOUR, (at(i - 2) + 2 * at(i - 1) + 3 * at(i) + 2 * at(i + 1) + at(i + 2)) / 9); });
  const cols = list.map((x, i) => {
    const l = list[i - 1] || x, n = list[i + 1] || x, new_ = l.key !== x.key;
    return `${new_ ? `<div class="hsep" style="--c:${x.c}"><span>${esc(days().find(d => d.key === x.key)?.name || '')}</span></div>` : ''}<div class="h${x.q >= .35 ? ' rain' : ''}" style="background:linear-gradient(to left,${Scene.mix(l.c, x.c, .5)},${x.c},${Scene.mix(x.c, n.c, .5)})"><span>${x.h === nowH() ? 'עכשיו' : bdi(clock(x.h))}</span>${x.ic ? WX[x.ic] : '<span class="wx-i"></span>'}<b>${x.t == null ? '-' : bdi(Math.round(x.t) + '°')}</b><span class="p">${x.q >= .1 ? pc(x.q) : ''}<i style="height:${Math.round((x.q || 0) * 62)}px"></i></span></div>`;
  }).join('');
  return `<div class="hours" tabindex="0" role="group" aria-label="תחזית לפי שעות: טמפרטורה וסיכוי לגשם"><div class="hrow" style="background:linear-gradient(to left,${list[0]?.c} 50%,${list[list.length - 1]?.c} 50%)">${cols}</div></div>`;
}
const tube = (p, inner = '') => `<span class="tube" aria-hidden="true"><u style="height:${p == null ? 0 : Math.max(3, Math.round(p * 100))}%"></u>${inner}</span>`;       // מד גשם מזכוכית: גובה המים = הסיכוי

// ------------------------------------------------------------------ עכשיו: הגשם הבא, השעות הקרובות, הטמפרטורה והאזהרות
function drawNext(p) {
  const w = week(p), ok = w.filter(d => d.r.p != null), yes = ok.find(d => d.r.answer === 'yes'), top = ok.reduce((m, d) => !m || d.r.p > m.r.p ? d : m, null);
  let head, sub;
  if (!top) { $('nextRain').innerHTML = NO_DATA; return; }
  if (yes) {
    const before = ok.filter(d => d.i < yes.i && d.r.answer === 'maybe'), hrs = spanText(yes.r, yes.from, yes.b);
    head = `<b>${esc(yes.i < 2 ? yes.name : `${yes.name}, ${yes.short}`)}</b>${chipOf('yes')}<span class="nr-p">${pc(yes.r.p)}</span>`;
    sub = `${Rain.range(yes.r.q)}. ${hrs ? `השעות הסבירות: ${hrs}.` : 'השעות המדויקות עוד לא ברורות.'}${before.length ? ` לפני כן אי-ודאות ${before.map(d => `${inDay(d)} (${Rain.pct(d.r.p)})`).join(' ו')}.` : yes.i ? ' לפני כן לא צפוי גשם.' : ''}`;
  } else if (top.r.answer === 'maybe') {
    head = `<b>אין גשם בטוח בשבוע הקרוב</b>${chipOf('maybe')}`;
    sub = `הסיכוי הגבוה ביותר: ${inDay(top)}, ${Rain.pct(top.r.p)}. התחזית מתחדדת ככל שמתקרבים.`;
  } else {
    head = `<b>לא צפוי גשם בשבוע הקרוב</b>${chipOf('no')}`;
    sub = 'כל המודלים כמעט יבשים בכל אחד מהימים.';
  }
  $('nextRain').innerHTML = `${oldNote(p)}<div class="nr"><div><p class="nr-head">${head}</p><p class="nr-sub">${sub}</p></div><div class="nr-week"><div class="week">` + w.map(d => {
    const o = official(p, d.key), l = d.r.p == null ? null : look(o && o[3], d.r.answer);
    return `<a class="wd ${d.r.answer || ''}" href="${askHref(p, d.key)}"><span class="dn">${esc(d.i < 2 ? d.name : d.name.replace('יום ', ''))}</span><small>${esc(d.short)}</small>${l ? WX[l[0]] : ''}<span class="wt">${o && o[2] != null ? `${bdi(o[2] + '°')} <small>${bdi(o[1] + '°')}</small>` : ''}</span>${tube(d.r.p)}<b>${tiny(d.r.p)}</b></a>`;
  }).join('') + `</div><p class="key">ככל שיש יותר מים, הסיכוי לגשם גבוה יותר</p></div></div>`;
}
// השאלות שנשאלות הכי הרבה, עם התשובה כבר לידן
function drawQuick(p) {
  const all = days(), h = +clock(nowH()).slice(0, 2), sat = all.find(d => d.i > 1 && d.name.includes('שבת'));
  const list = [h < 20 && ['הערב', all[0], 'evening'], h < 17 ? null : ['הלילה', all[0], 'night'], ['מחר בבוקר', all[1], 'morning'], ['מחר בצהריים', all[1], 'noon'], ['מחר בערב', all[1], 'evening'], sat && ['בשבת', sat, 'all']].filter(Boolean).slice(0, 5);
  $('quick').innerHTML = list.map(([name, d, k]) => {
    const [, , h1, h2] = RANGES.find(x => x[0] === k), a = Math.max(atHour(d, h1), nowH()), b = atHour(d, h2), r = ask(p, a, b);
    return r.p == null ? '' : `<a class="qq" href="${askHref(p, d.key, k)}"><span class="qn">${name}<small>${k === 'all' ? esc(d.short) + ', כל היום' : `${clock(a)} עד ${until(b)}`}</small></span>${chipOf(r.answer)}<b>${tiny(r.p) === 'לא צפוי' ? bdi('<5%') : tiny(r.p)}</b></a>`;
  }).join('');
}
function drawHome(p) {                                     // מזג האוויר עכשיו, תמיד בגבעת שמואל
  const h = nowH(), t = hourly(p, 't', h), c = CODE[hourly(p, 'code', h)], fresh = c && p.ims && Date.now() / 1000 - p.ims.at <= 12 * 3600;
  Sky.clouds = fresh ? CLOUDY[c[0]] : .2;
  drawSky();
  $('wxNow').innerHTML = fresh && t != null ? `<b>${bdi(Math.round(t) + '°')}</b><span class="skyword">${esc(c[1])}</span>` : '';
}
const WARN_FRESH_H = 3;
function drawWarnings() {
  const w = Fc.warn, now = Date.now() / 1000;
  if (!w || now - w.at > WARN_FRESH_H * 3600) { $('warnings').innerHTML = ''; return; }
  const region = id => { const x = Fc.ix && Fc.ix.places.find(q => q[0] === id); return x ? x[6] : null; };
  const live = w.list.filter(x => x.to > now && x.from < now + 48 * 3600), here = [region(Fc.loc.id), region(HOME.id)].filter(Boolean);
  const mine = live.filter(x => x.regions.some(r => here.includes(r))), rest = live.filter(x => !mine.includes(x));
  const item = x => `<li class="w${x.level}">${WARN_IC}<span>${esc(x.text)}</span></li>`;
  const src = `לפי השירות המטאורולוגי, נכון ל-${bdi(hm(new Date(w.at * 1000)))}. <a href="https://ims.gov.il/he/warnings" rel="noopener">לאתר הרשמי</a>`;
  $('warnings').innerHTML = live.length ? `<section class="warnbox" aria-label="אזהרות השירות המטאורולוגי">${mine.length ? `<ul>${mine.map(item).join('')}</ul>` : ''}` +
    `<div class="rest">${rest.length ? `<details><summary>${mine.length ? 'עוד אזהרות באזורים אחרים' : 'אזהרות באזורים אחרים בארץ'} (${rest.length})</summary><ul>${rest.map(item).join('')}</ul></details>` : ''}<span>${src}</span></div></section>` : '';
}
const WARN_IC = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4 2.8 19.5h18.4z"/><path d="M12 10v4.5M12 17v.1"/></svg>';
const NO_DATA = '<p class="none">התחזית לא נטענה כרגע. הדף ימשיך לנסות לבד.</p>';

// ------------------------------------------------------------------ האם ירד גשם?
const RANGES = [['all', 'כל היום', 0, 24], ['morning', 'בוקר', 6, 12], ['noon', 'צהריים', 12, 17], ['evening', 'ערב', 17, 22], ['night', 'לילה', 22, 30]];
const Q = {day: null, range: 'all', a: 8, b: 18};
const askHref = (p, key, range) => `#ask?p=${p.id}${p.id === Fc.loc.id && Fc.loc.name !== p.name ? '&n=' + encodeURIComponent(Fc.loc.name) : ''}&d=${key}${range ? '&h=' + range : ''}`;
function asked() {
  const all = days(), d = all.find(x => x.key === Q.day) || all[0], r = RANGES.find(x => x[0] === Q.range), [h1, h2] = r ? [r[2], r[3]] : [Q.a, Q.b];
  const a = atHour(d, h1), b = atHour(d, h2), from = Math.max(a, nowH());
  const hours = r && r[0] === 'all' ? (d.i ? 'כל היום' : 'מעכשיו עד חצות') : `${r ? r[1] + ', ' : ''}${clock(from)} עד ${until(b)}${h2 > 24 ? ' למחרת' : ''}`;
  return {d, a, b, from, past: b <= nowH(), hours, when: d.i < 2 ? `${d.name}, ${d.short}` : `${d.name}, ${d.short}`};
}
SHOW.ask = async q => {
  const id = +q.get('p'), d = q.get('d'), h = q.get('h'), exact = /^(\d{1,2})-(\d{1,2})$/.exec(h || '');
  if (d && days().some(x => x.key === d)) Q.day = d;
  if (RANGES.some(r => r[0] === h)) Q.range = h;
  else if (exact && +exact[1] < 24 && +exact[2] > +exact[1] && +exact[2] <= +exact[1] + 24) { Q.range = 'exact'; Q.a = +exact[1]; Q.b = +exact[2]; }
  if (id && (id !== Fc.loc.id || q.get('n'))) await openLink(id, q.get('n'));
  drawAsk();
};
function syncLink() {                                      // הכתובת תמיד מתארת את השאלה, כדי שאפשר יהיה לשלוח אותה
  if (TAB !== 'ask' || !Fc.p) return;
  const w = asked();
  history.replaceState(null, '', askHref(Fc.p, w.d.key, Q.range === 'exact' ? `${Q.a}-${Q.b}` : Q.range));
}
function drawAsk() {
  const all = days(), w = asked(), press = (on, attr, text, off) => `<button type="button" class="pick" ${attr} aria-pressed="${on}"${off ? ' disabled' : ''}>${text}</button>`;
  $('askDays').innerHTML = all.map(d => press(d.key === w.d.key, `data-d="${d.key}"`, `<b>${esc(d.i < 2 ? d.name : d.name.replace('יום ', ''))}</b><small>${esc(d.short)}</small>`)).join('');
  $('askHours').innerHTML = RANGES.map(([k, l, , b]) => press(Q.range === k, `data-h="${k}"`, k === 'all' && !w.d.i ? 'מעכשיו עד חצות' : l, atHour(w.d, b) <= nowH())).join('') + press(Q.range === 'exact', 'data-h="exact"', 'שעות אחרות');
  $('askExact').hidden = Q.range !== 'exact';
  const opt = (n, sel) => `<option value="${n}"${n === sel ? ' selected' : ''}>${String(n % 24).padStart(2, '0')}:00${n >= 24 ? (n === 24 ? ' (חצות)' : ' למחרת') : ''}</option>`;
  $('askA').innerHTML = Array.from({length: 24}, (_, i) => opt(i, Q.a)).join('');
  $('askB').innerHTML = Array.from({length: 24}, (_, i) => opt(Q.a + 1 + i, Q.b)).join('');
  const p = Fc.p;
  const put = (top, rest = '') => { $('askTop').innerHTML = top; $('askOut').innerHTML = rest; $('askOut').parentElement.hidden = !rest; };
  Sky.asked = null;
  if (!p) { put(Fc.failed ? NO_DATA : '<p class="none">טוען תחזית…</p>'); drawSky(); return; }
  syncLink();
  if (w.past) { put('<section class="verdict maybe"><h3 class="vt">השעות האלה כבר עברו</h3><p class="vs">אפשר לבחור שעות אחרות או יום אחר.</p></section>'); drawSky(); return; }
  const r = ask(p, w.from, w.b), o = official(p, w.d.key), sky = look(o && o[3], r.answer || 'maybe');
  // השמיים בשעה ששואלים עליה: עכשיו אם היא כבר התחילה, אחרת באמצע החלון, וליום שלם בצהריים
  Sky.asked = {t: w.from === nowH() ? Date.now() : (w.b - w.from > 13 ? w.d.a + 13 : (w.from + w.b) / 2) * HOUR, raining: r.answer === 'yes', clouds: r.answer === 'maybe' ? .9 : sky ? CLOUDY[sky[0]] : .2};
  drawSky();
  if (r.p == null) put(`<section class="verdict maybe"><p class="vq">${esc(Fc.loc.name)} · ${esc(w.when)} · ${esc(w.hours)}</p><h3 class="vt">אין מספיק נתונים</h3><p class="vs">רק ${r.n} מודלים מגיעים לשעות האלה, ולכן אין תשובה שאפשר לסמוך עליה.</p></section>`);
  else put(...answerHtml(p, w, r));
}
function answerHtml(p, w, r) {                             // [התשובה, הפירוט]
  const hrs = spanText(r, w.from, w.b), a = r.agree, some = r.p > .05, id2 = new Map(models().map(m => [m.id, m])), fact = (k, v) => `<div><dt>${k}</dt><dd>${v}</dd></div>`, sec = (title, sub, body) => `<section class="sec"><h2>${title}${sub ? ` <span class="sub">${sub}</span>` : ''}</h2>${body}</section>`;
  const answer = `<section class="verdict ${r.answer}"><p class="vq">${esc(Fc.loc.name)} · ${esc(w.when)} · ${esc(w.hours)}</p><div><h3 class="vt">${ANSWER[r.answer][0]}</h3><p class="vs${r.answer === 'maybe' ? '' : ' sr'}">${r.answer === 'maybe' ? '<span class="sr">' + `הסיכוי לגשם ${pc(r.p)}. ` + '</span>אי אפשר להבטיח גשם, ואי אפשר לשלול אותו.' : sentence(r)}</p></div><p class="gauge" aria-hidden="true"><small>הסיכוי לגשם</small><b>${pc(r.p)}</b>${tube(r.p)}</p>${oldNote(p)}<dl class="facts">` +
    (r.answer === 'no' ? '' : fact(r.answer === 'yes' ? 'כמות צפויה' : 'כמות, אם יירד', Rain.range(r.q)) + fact('השעות הסבירות', hrs || 'עוד לא ברורות')) +
    fact('הסכמה בין המודלים', AGREE[a.level][0]) + fact('אי-ודאות בתשובה', DOUBT[r.doubt]) + `</dl><p class="meta"><span>${[madeText(p), newestRun()].filter(Boolean).join(' · ')}</span><button type="button" class="share" id="share">שיתוף</button></p></section>`;
  let when = '', much = '';
  if (some) {
    const n = r.hours.length, every = n <= 8 ? 1 : n <= 14 ? 2 : 3;
    when = sec('באילו שעות', 'הסיכוי לגשם בכל שעה', bars(r.hours.map(x => ({p: x.p, label: clock(x.h), tip: `${clock(x.h)} עד ${until(x.h + 1)}: ${x.p == null ? 'אין מספיק מודלים' : Rain.pct(x.p)}${x.mm >= .1 ? `, ממוצע המודלים ${x.mm.toFixed(1)} מ״מ` : ''}`})),
      {every, mark: Rain.cal.hour, h: 220, title: `הסיכוי לגשם בכל שעה. ${hrs ? 'השעות הסבירות: ' + hrs : 'אף שעה לא בולטת'}`}) +
      `<p class="fc-note">${hrs ? 'העמודות הכהות הן השעות הסבירות. בבדיקה מול מדידות, ב-8 מכל 10 שעות כאלה ירד גשם באותה שעה או בשעה שלידה.' : 'אף שעה לא בולטת: הגשם יכול לרדת, אבל המודלים לא מסכימים מתי.'}</p>`);
  }
  if (r.p >= .1) {
    much = sec('כמה גשם יכול לרדת', '', `<ul class="hb">` + [['1', 'יותר ממ״מ אחד'], ['5', 'יותר מ-5 מ״מ'], ['10', 'יותר מ-10 מ״מ'], ['20', 'יותר מ-20 מ״מ']].map(([k, l]) => `<li><span>${l}</span><i><u style="width:${Math.round(r.ex[k] * 100)}%"></u></i><b>${pc(r.ex[k])}</b></li>`).join('') +
      `</ul><p class="fc-note">אם יירד גשם, הערך האמצעי הוא ${Rain.middle(r.q)}. ב-8 מכל 10 מקרים הכמות שנמדדה הייתה ${Rain.range(r.q)}. בגשם מקומי יכול להיות הבדל גדול גם בין שכונות.</p>`);
  }
  const top = Math.max(1, ...r.models.map(m => m.mm || 0)), on = r.models.filter(m => m.mm != null).sort((x, y) => y.mm - x.mm), off = r.models.filter(m => m.mm == null);
  const amount = v => v < .1 ? 'יבש' : v < 1 ? 'פחות ממ״מ' : `${Math.round(v)} מ״מ`;
  const each = sec('מה אומר כל מודל', `${a.wet} מתוך ${a.n} מראים גשם`, `<ul class="ml">` + on.map(m => {
    const x = id2.get(m.id) || {name: m.id, about: ''}, s = m.hours.length > 2 ? 'לסירוגין' : m.hours.map(([u, v]) => bdi(`${clock(u)}–${clock(v)}`)).join(' ');
    return `<li${m.mm < .1 ? ' class="dry"' : ''}><span class="mn"><b>${bdi(x.name)}</b><small>${esc(x.about)}</small></span><i><u style="width:${m.mm < .1 ? 0 : Math.max(2, Math.round(m.mm / top * 100))}%"></u></i><b class="mv">${amount(m.mm)}</b><small class="mh">${m.mm < .1 ? '' : s}</small></li>`;
  }).join('') + `</ul><p class="fc-note">${off.length ? `לא מגיעים לשעות האלה: ${off.map(m => bdi((id2.get(m.id) || {}).name || m.id)).join(', ')}. ` : ''}מספר המודלים הוא לא הסיכוי. גם כש-8 מתוך 10 מראים גשם, הוא יורד בערך בחצי מהפעמים, ולכן הסיכוי מחושב מהשוואה למדידות.</p>`);

  // כמה אפשר לסמוך על זה
  const li = [], o = official(p, w.d.key), odd = o && w.b <= w.d.b && w.b - w.a >= 12 ? clash(o[3], r.answer) : null, ch = changeText(r.change, r), pr = Fc.ix && Fc.ix.proof;
  if (w.from - nowH() < 2 && Fc.loc.id === HOME.id) li.push('לשעתיים הקרובות המכ״ם מדויק יותר מכל תחזית. <a href="#now">למכ״ם החי</a>');
  // כמה מודלים מראים טפטוף והתשובה בכל זאת ״לא צפוי״: מסבירים למה, אחרת ״הסכמה נמוכה״ ליד ״אי-ודאות נמוכה״ נראה כמו סתירה
  const tiny = a.wet > 0 && Math.max(...r.models.map(m => m.mm || 0)) < 1, dry = r.answer === 'no' && a.level !== 'high';
  li.push(`<b>${AGREE[a.level][1]}.</b> ${a.wet} מתוך ${a.n} מראים גשם${tiny ? ', פחות ממ״מ אחד' : a.amounts ? ', אבל הם חלוקים לגבי הכמות' : ''}.`);
  li.push(`<b>אי-ודאות ${DOUBT[r.doubt]}.</b> ${r.doubt === 'low' ? dry ? 'בבדיקה מול מדידות, כשרק חלק מהמודלים הראו גשם כזה, כמעט תמיד נשאר יבש.' : 'במצבים כאלה התשובה כמעט תמיד נכונה.' : r.doubt === 'medium' ? 'רוב הסיכויים שהתשובה נכונה, אבל שינוי אפשרי.' : 'התחזית מתחדדת ככל שמתקרבים. כדאי לבדוק שוב.'}${w.d.i >= 5 ? ' זה עוד רחוק, ותחזית ל-5 ימים ומעלה פחות מדויקת.' : ''}`);
  if (r.change) li.push(`<b>לעומת אתמול:</b> ${ch ? esc(ch) : 'אין שינוי משמעותי.'}`);
  if (o && CODE[o[3]]) li.push(`<b>התחזית הרשמית ליום הזה:</b> ${esc(CODE[o[3]][1])}${odd ? '. שימו לב, היא שונה מהתשובה כאן' : ''}.`);
  if (pr && pr.yes && pr.yes[0] > 100) li.push(`<b>בבדיקה מול ${pr.stations} תחנות מדידה:</b> אחרי ״צפוי גשם״ ירד גשם ב-${bdi(Math.round(pr.yes[1] / pr.yes[0] * 100) + '%')} מהמקרים, ואחרי ״לא צפוי״ נשאר יבש ב-${bdi(Math.round(pr.no[1] / pr.no[0] * 100) + '%')}.`);
  return [answer, `${when}<div class="cols">${each}<div class="stack">${much}${sec('כמה אפשר לסמוך על זה', '', `<ul class="trust">${li.map(x => `<li>${x}</li>`).join('')}</ul>`)}</div></div>`];
}
// בטלפון התשובה מתחת לבחירה. אם היא לא נראית, גוללים אליה
function reveal() {
  const v = document.querySelector('#askTop .vt'), low = v && v.getBoundingClientRect().bottom - innerHeight + 110;
  if (low > 0) scrollBy({top: low + 40, behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'});
}
$('askDays').onclick = e => { const b = e.target.closest('[data-d]'); if (!b) return; Q.day = b.dataset.d; if (asked().past) Q.range = 'all'; drawAsk(); $('askDays').querySelector('[aria-pressed=true]').focus({preventScroll: true}); reveal(); };
$('askHours').onclick = e => { const b = e.target.closest('[data-h]'); if (!b) return; Q.range = b.dataset.h; drawAsk(); $('askHours').querySelector('[aria-pressed=true]').focus({preventScroll: true}); reveal(); };
$('askA').onchange = e => { const len = Q.b - Q.a; Q.a = +e.target.value; Q.b = Q.a + len; drawAsk(); $('askA').focus({preventScroll: true}); reveal(); };
$('askB').onchange = e => { Q.b = +e.target.value; drawAsk(); $('askB').focus({preventScroll: true}); reveal(); };
$('askTop').onclick = async e => {
  if (e.target.id !== 'share') return;
  const w = asked(), r = ask(Fc.p, w.from, w.b), text = `${Fc.loc.name}, ${w.when}, ${w.hours}: ${ANSWER[r.answer][0]}. ${sentence(r).replace(/<[^>]+>/g, '')}`;
  try {
    if (navigator.share) await navigator.share({title: 'האם ירד גשם?', text, url: location.href});
    else { await navigator.clipboard.writeText(`${text}\n${location.href}`); e.target.textContent = 'הועתק'; setTimeout(() => { e.target.textContent = 'שיתוף'; }, 2000); }
  } catch (err) { /* ביטול של השיתוף */ }
};

// ------------------------------------------------------------------ תחזית לשבוע
const CHEV = '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
const opened = new Set();
SHOW.forecast = () => drawForecast();
function dayMax(p, name, a, b) { let m = null; for (let h = a; h < b; h++) { const v = hourly(p, name, h); if (v != null && (m == null || v > m)) m = v; } return m; }
function dayDetail(p, d) {
  const r = d.r, hrs = r.p == null ? null : spanText(r, d.from, d.b), gust = dayMax(p, 'gust', d.from, d.b), o = official(p, d.key), li = [];
  if (r.p != null && r.answer !== 'no') li.push(['השעות הסבירות', hrs || 'עוד לא ברורות']);
  if (r.p != null) li.push(['מודלים שמראים גשם', `${r.agree.wet} מתוך ${r.agree.n}`], ['אי-ודאות', DOUBT[r.doubt]]);
  if (gust != null) li.push(['משבי רוח', `עד ${gust} קמ״ש`]);
  if (o && CODE[o[3]]) li.push(['התחזית הרשמית', CODE[o[3]][1]]);
  return `${hoursStrip(p, d.from, d.b)}<dl class="dfacts">${li.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl><a class="btn wide" href="${askHref(p, d.key)}">לתשובה המלאה: כמה, מתי ומה אומר כל מודל</a>`;
}
function drawForecast() {
  const p = Fc.p;
  if (!p) { $('fcOut').innerHTML = Fc.failed ? NO_DATA : '<p class="none">טוען תחזית…</p>'; return; }
  const w = week(p), text = (Fc.ix && Fc.ix.text) || {}, words = w.filter(d => text[d.key]);
  // טווח הטמפרטורות של כל יום על סולם אחד לכל השבוע
  const ts = w.map(d => official(p, d.key)).filter(o => o && o[2] != null), lo = Math.min(...ts.map(o => o[1])), hi = Math.max(...ts.map(o => o[2])), at = v => (v - lo) / Math.max(1, hi - lo) * 100;
  const rows = w.map(d => {
    const o = official(p, d.key), r = d.r, l = r.p == null ? null : look(o && o[3], r.answer), on = opened.has(d.key), has = o && o[2] != null, odd = o && d.b - d.from >= 12 ? clash(o[3], r.answer) : null, left = has ? 100 - at(o[2]) : 0, width = has ? Math.max(6, at(o[2]) - at(o[1])) : 0;
    return `<div class="day" data-open="${on}"><button type="button" data-day="${d.key}" aria-expanded="${on}"><span class="dn"><b>${esc(d.name)}</b><small>${esc(d.short)}</small></span><span class="ic">${l ? WX[l[0]] : ''}<small>${l ? esc(l[1]) : ''}</small></span>` +
      `<span class="rng">${has ? `<span>${bdi(o[1] + '°')}</span><i aria-hidden="true"><u style="left:${left.toFixed(0)}%;width:${width.toFixed(0)}%;background-size:${(1e4 / width).toFixed(0)}% 100%;background-position:${width >= 99 ? 0 : (left / (100 - width) * 100).toFixed(0)}% 0"></u></i><b>${bdi(o[2] + '°')}</b>` : ''}</span>` +
      `<span class="rainbar"><span class="rb1">${r.answer ? chipOf(r.answer) : 'אין מספיק מודלים'}<b>${r.p == null ? '' : pc(r.p)}</b></span><span class="track"><span class="fill" style="width:${Math.round((r.p || 0) * 100)}%"></span></span>${r.p != null && r.answer !== 'no' ? `<small>${r.answer === 'maybe' ? 'אם יירד: ' : ''}${Rain.range(r.q)}</small>` : ''}${odd ? `<small>התחזית הרשמית: ${esc(odd)}</small>` : ''}</span>${CHEV}</button>` +
      `<div class="detail"${on ? '' : ' hidden'}>${on ? dayDetail(p, d) : ''}</div></div>`;
  }).join('');
  const wetDays = w.filter(d => d.r.answer === 'yes'), unsure = w.filter(d => d.r.answer === 'maybe'), and = l => l.map(inDay).join(', ').replace(/, ([^,]*)$/, ' ו$1');
  $('fcSay').textContent = [wetDays.length ? `צפוי גשם ${and(wetDays)}.` : 'אין יום שבו הגשם בטוח.', unsure.length ? `אי-ודאות ${and(unsure)}.` : ''].filter(Boolean).join(' ');
  const say = d => `<h3>${esc(d.i < 2 ? `${d.name}, ${d.short}` : `${d.name}, ${d.short}`)}</h3><p>${esc(text[d.key][0])}</p>`;
  const wrote = words.length && text[words[0].key][1] ? new Date(text[words[0].key][1].replace(' ', 'T')) : null;
  const moved = w.map(d => [d, d.r.change && d.r.change.big ? changeText(d.r.change, d.r) : null]).filter(x => x[1]);
  // הסיכוי לכל 3 שעות, מהחלון של עכשיו ועד סוף השבוע
  const steps = [];
  w.forEach(d => {
    for (let h = d.a; h < d.b; h += 3) {
      const e = Math.min(h + 3, d.b);
      if (e <= nowH()) continue;
      const f = Rain.features(p.now, Math.max(h, nowH()) - p.t0, e - p.t0), q = Rain.chance(f), first = !steps.length || steps[steps.length - 1].key !== d.key;
      steps.push({key: d.key, p: q, label: first ? (d.i < 2 ? d.name : d.name.replace('יום ', '')) : '', tip: `${d.i < 2 ? d.name : d.name}, ${clock(Math.max(h, nowH()))} עד ${until(e)}: ${q == null ? 'אין מספיק מודלים' : Rain.pct(q)}`});
    }
  });
  const cell = v => v == null ? '<td class="off">-</td>' : v < .1 ? '<td class="zero">0</td>' : `<td class="hi">${v < 1 ? bdi('<1') : Math.round(v)}</td>`;
  const table = `<div class="tablewrap" tabindex="0" role="group" aria-label="כמה גשם מראה כל מודל בכל יום"><table class="cmp"><thead><tr><th scope="col">מ״מ ביום</th>${w.map(d => `<th scope="col">${esc(d.i < 2 ? d.name : d.name.replace('יום ', ''))}<small>${esc(d.short)}</small></th>`).join('')}</tr></thead><tbody>` +
    models().map(m => `<tr><th scope="row">${bdi(m.name)}<small>${esc(m.about)}</small></th>${w.map(d => { const x = (d.r.models || []).find(q => q.id === m.id); return cell(x ? x.mm : null); }).join('')}</tr>`).join('') +
    `</tbody><tfoot><tr><th scope="row">מראים גשם</th>${w.map(d => `<td>${d.r.agree ? bdi(`${d.r.agree.wet}/${d.r.agree.n}`) : '-'}</td>`).join('')}</tr><tr><th scope="row">הסיכוי לגשם</th>${w.map(d => `<td><b>${d.r.p == null ? '-' : tiny(d.r.p)}</b></td>`).join('')}</tr></tfoot></table></div>`;
  const sec = (cls, title, sub, body) => `<section class="sec ${cls}"><h2>${title}${sub ? ` <span class="sub">${sub}</span>` : ''}</h2>${body}</section>`;
  $('fcOut').innerHTML = sec('f-days', 'יום אחרי יום', 'לחיצה על יום פותחת את השעות', `${oldNote(p)}<div class="days">${rows}</div><p class="fc-note">${madeText(p)}. טמפרטורה ורוח: השירות המטאורולוגי הישראלי${p.ims && p.ims.of ? `, לפי ${esc(p.ims.of)}` : ''}.</p>`) +
    `<div class="stack">${words.length ? sec('words', 'התחזית הרשמית במילים', 'לכל הארץ', `${words.slice(0, 2).map(say).join('')}${words.length > 2 ? `<details><summary>הימים הבאים</summary>${words.slice(2).map(say).join('')}</details>` : ''}<p class="fc-note">השירות המטאורולוגי הישראלי${wrote ? `, נכתב ב-${F.short.format(wrote)} בשעה ${bdi(text[words[0].key][1].slice(11, 16))}` : ''}.</p>`) : ''}` +
    sec('', 'מה השתנה מאתמול', '', !p.prev ? '<p class="none">אין כרגע השוואה לתחזית של אתמול.</p>' : moved.length ? `<ul class="trust">${moved.map(([d, t]) => `<li><b>${esc(d.i < 2 ? d.name : `${d.name}, ${d.short}`)}.</b> ${esc(t)}</li>`).join('')}</ul>` : '<p class="none">אין שינוי משמעותי. המודלים אומרים בערך מה שאמרו לפני יממה.</p>') + '</div>' +
    sec('f-wide', 'מתי הגשם, לאורך השבוע', 'הסיכוי בכל 3 שעות', `${bars(steps, {mark: .7, days: true, h: 220, title: 'הסיכוי לגשם בכל 3 שעות לאורך השבוע'})}<p class="fc-note">עמודה כהה: צפוי גשם. עמודה בהירה: הסיכוי נמוך יותר, או שהמודלים לא מסכימים.</p>`) +
    sec('f-wide', 'מה אומר כל מודל', 'כמות הגשם בכל יום', `${table}<p class="fc-note">${newestRun() ? newestRun() + '. ' : ''}0 = המודל לא מראה גשם, - = הוא לא מגיע ליום הזה. הסיכוי לא מחושב לפי מספר המודלים אלא לפי מה שקרה בעבר כשהם אמרו דבר דומה.</p>`);
}
$('fcOut').onclick = e => {
  const b = e.target.closest('[data-day]');
  if (!b) return;
  const k = b.dataset.day, box = b.parentElement, on = !opened.has(k), d = week(Fc.p).find(x => x.key === k);
  if (on) opened.add(k); else opened.delete(k);
  box.dataset.open = on; b.setAttribute('aria-expanded', on);
  const det = box.querySelector('.detail');
  det.innerHTML = on ? dayDetail(Fc.p, d) : ''; det.hidden = !on;
};

// ------------------------------------------------------------------ ערים: מפה והשוואה
const MAIN = [27, 3, 50, 40, 33, 7, 84, 58, 1, 6, 8, 76, 31], SCALE = [[.1, 'עד 10%'], [.3, 'עד 30%'], [.5, 'עד 50%'], [.7, 'עד 70%'], [2, 'מעל 70%, צפוי גשם']];
const City = {day: null, map: null, dots: [], more: store.get('cities', [])};
const step = p => p <= .1 ? 0 : SCALE.findIndex(x => p < x[0]);
SHOW.cities = () => { drawCities(); if (City.map) setTimeout(() => City.map.invalidateSize(), 50); };
function cityDay() {
  const all = days(), ix = Fc.ix, d = all.find(x => x.key === City.day) || all[ix && all[0].b - nowH() <= 3 ? 1 : 0];
  return {all, d, i: ix ? ix.days.findIndex(x => x[0] === d.key) : -1};
}
function drawCities() {
  const {all, d, i} = cityDay(), ix = Fc.ix;
  $('cityDays').innerHTML = all.map(x => `<button type="button" class="pick" data-d="${x.key}" aria-pressed="${x.key === d.key}"><b>${esc(x.i < 2 ? x.name : x.name.replace('יום ', ''))}</b><small>${esc(x.short)}</small></button>`).join('');
  $('cityWhen').textContent = `הסיכוי לגשם לפי מקום, ${d.i ? `${inDay(d)}, ${d.short}` : 'היום עד חצות'}`;
  if (!ix || i < 0 || tooOld(ix)) { $('cityList').innerHTML = ix && tooOld(ix) ? '<p class="none">התחזית לכל הארץ לא מתעדכנת כרגע, ולכן היא לא מוצגת. הדף ימשיך לנסות לבד.</p>' : Fc.failed ? NO_DATA : '<p class="none">טוען תחזית…</p>'; dots([], d); return; }
  const at = x => { const v = x[4][i], t = x[5][i]; return {id: x[0], name: x[1], lat: x[2], lon: x[3], p: v ? v[0] / 100 : null, q: v ? {'0.1': v[1], '0.5': v[2], '0.9': v[3]} : null, t}; };
  const by = new Map(ix.places.map(x => [x[0], x])), pick = [...MAIN.map(id => ({id})), ...City.more.filter(c => !MAIN.includes(c.id) || c.name)];
  const mark = p => `<i class="sw s${step(p)}"></i>`;
  $('cityList').innerHTML = `<ul class="cl">` + pick.filter(c => by.has(c.id)).map(c => {
    const x = at(by.get(c.id)), name = c.name || x.name, a = Rain.answer(x.p);
    return `<li><a href="${cityHref(c, x, d.key)}"><b class="cn">${esc(name)}</b><small class="ct">${x.t && x.t[1] != null ? bdi(`${x.t[0]}°–${x.t[1]}°`) : ''}</small><span class="cb"><span class="track"><span class="fill s${x.p == null ? 0 : step(x.p)}" style="width:${Math.round((x.p || 0) * 100)}%"></span></span></span><b class="cp">${x.p == null ? '-' : tiny(x.p)}</b><small class="cq">${x.p == null ? 'אין מספיק מודלים' : a === 'no' ? '' : `${a === 'maybe' ? 'אם יירד: ' : ''}${Rain.range(x.q)}`}</small></a>${c.name ? `<button type="button" class="rm" data-rm="${esc(c.name)}" aria-label="הסרת ${esc(name)} מההשוואה">×</button>` : ''}</li>`;
  }).join('') + `</ul><details class="wk"><summary>כל השבוע בטבלה אחת</summary><div class="tablewrap" tabindex="0" role="group" aria-label="הסיכוי לגשם בכל עיר ובכל יום"><table class="cmp"><thead><tr><th scope="col">סיכוי</th>${all.map(x => `<th scope="col">${esc(x.i < 2 ? x.name : x.name.replace('יום ', ''))}<small>${esc(x.short)}</small></th>`).join('')}</tr></thead><tbody>` +
    pick.filter(c => by.has(c.id)).map(c => { const x = by.get(c.id); return `<tr><th scope="row">${esc(c.name || x[1])}</th>${all.map(z => { const k = ix.days.findIndex(q => q[0] === z.key), v = k < 0 ? null : x[4][k]; return v ? `<td>${mark(v[0] / 100)}${v[0] < 5 ? bdi('<5%') : v[0] >= 95 ? bdi('95%+') : pc(v[0] / 100)}</td>` : '<td class="off">-</td>'; }).join('')}</tr>`; }).join('') +
    `</tbody></table></div></details><p class="fc-note">חושב ב-${bdi(hm(new Date(ix.made * 1000)))}. לחיצה על עיר פותחת את התשובה המלאה.</p>`;
  dots(ix.places.map(at), d);
}
const cityHref = (c, x, key) => `#ask?p=${x.id}${c.name && c.name !== x.name ? '&n=' + encodeURIComponent(c.name) : ''}&d=${key}&h=all`;
function dots(list, d) {
  $('cityLegend').innerHTML = `<span class="lg">${SCALE.map((x, k) => `<span><i class="sw s${k}"></i>${esc(x[1])}</span>`).join('')}</span><span id="citySrc">OpenFreeMap, © OpenStreetMap</span>`;
  if (!window.L) return;
  if (!City.map) {
    City.map = Maps.create('cityMap', [31.45, 35.05], 7, {zoomSnap: .25, minZoom: 6, maxZoom: 11});
    City.map.fitBounds([[29.45, 34.3], [33.35, 35.9]]);
    City.map.credit.then(c => { if ($('citySrc')) $('citySrc').textContent = c; });
    City.map.on('zoomend', () => place());
    new ResizeObserver(() => City.map.invalidateSize()).observe($('cityMap'));
  }
  City.dots.forEach(x => x.remove());
  City.dots = list.filter(x => x.p != null).map(x => {
    const m = L.circleMarker([x.lat, x.lon], {radius: 7, weight: 1.5, className: `cdot s${step(x.p)}`, bubblingMouseEvents: false});
    const a = Rain.answer(x.p);
    m.bindPopup(() => `<div class="cpop"><b>${esc(x.name)}</b><span>${esc(d.i < 2 ? d.name : `${d.name}, ${d.short}`)}</span>${chipOf(a)}<p>${a === 'no' ? 'הסיכוי לגשם' : 'סיכוי'} ${pc(x.p)}${a === 'no' ? '' : `, ${a === 'maybe' ? 'אם יירד: ' : ''}${Rain.range(x.q)}`}${x.t && x.t[1] != null ? `. ${bdi(`${x.t[0]}°–${x.t[1]}°`)}` : ''}</p><a href="${cityHref({}, x, d.key)}">לתשובה המלאה</a></div>`, {closeButton: false, autoPanPadding: [12, 12]});
    m.bindTooltip(`${esc(x.name)}: ${esc(Rain.pct(x.p))}`, {direction: 'top', offset: [0, -6]});
    m.main = MAIN.includes(x.id);
    return m;
  });
  place();
}
// נקודות שהיו מסתירות זו את זו מוצגות רק כשמתקרבים. הערים הגדולות קודם
function place() {
  const kept = [];
  [...City.dots].sort((x, y) => y.main - x.main).forEach(m => {
    const q = City.map.latLngToLayerPoint(m.getLatLng()), ok = m.isPopupOpen() || kept.every(k => k.distanceTo(q) >= 15);
    if (ok) { kept.push(q); if (!City.map.hasLayer(m)) m.addTo(City.map); } else m.remove();
  });
}
$('cityDays').onclick = e => { const b = e.target.closest('[data-d]'); if (!b) return; City.day = b.dataset.d; drawCities(); $('cityDays').querySelector('[aria-pressed=true]').focus(); };
$('cityList').onclick = e => { const b = e.target.closest('[data-rm]'); if (!b) return; City.more = City.more.filter(c => c.name !== b.dataset.rm); store.set('cities', City.more); drawCities(); $('cityAdd').focus(); };

// ------------------------------------------------------------------ בחירת מקום
const PIN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="M12 22s7-6.2 7-12a7 7 0 0 0-14 0c0 5.8 7 12 7 12z"/><circle cx="12" cy="10" r="2.5"/></svg>';
const norm = t => t.replace(/["'׳״`]/g, '').replace(/[-־–,()]/g, ' ').replace(/קריי?ת/g, 'קרית').replace(/יי/g, 'י').replace(/וו/g, 'ו').replace(/\s+/g, ' ').trim();
const POPULAR = ['גבעת שמואל', 'תל אביב', 'ירושלים', 'חיפה', 'באר שבע', 'פתח תקווה', 'נתניה', 'אשדוד', 'ראשון לציון', 'טבריה', 'צפת', 'אילת'];
let TOWNS = null, forCity = false, found = [];
async function towns() {                                   // [שם, נקודת התחזית הקרובה, ק"מ]: נקודות התחזית עצמן, ועוד כל שאר היישובים
  if (TOWNS) return TOWNS;
  let more = null;
  try { const r = await fetch('towns.json?v=6.0'); if (r.ok) more = await r.json(); } catch (e) { /* נשארים עם נקודות התחזית עצמן */ }
  const points = Fc.ix ? Fc.ix.places.map(x => [x[1], x[0], 0]) : [[HOME.name, HOME.id, 0]], have = new Set(points.map(x => x[1]));
  const all = [...points, ...(more || []).filter(t => have.has(t[1]))].map(([name, id, km]) => ({name, id, km, key: norm(name)}));
  if (more && Fc.ix) TOWNS = all;
  return all;
}
function find(all, text) {
  const q = norm(text);
  if (!q) return POPULAR.map(n => all.find(t => t.name === n)).filter(Boolean);
  const rank = t => t.key === q ? 0 : t.key.startsWith(q) ? 1 : t.key.includes(' ' + q) ? 2 : t.key.includes(q) ? 3 : 9;
  return all.map(t => [rank(t), t]).filter(x => x[0] < 9).sort((x, y) => x[0] - y[0] || x[1].name.length - y[1].name.length || x[1].name.localeCompare(y[1].name, 'he')).slice(0, 12).map(x => x[1]);
}
async function drawPlaces() {
  const q = $('placeQ').value, all = await towns();
  if (q !== $('placeQ').value) return;
  found = find(all, q);
  const point = t => { const x = Fc.ix && Fc.ix.places.find(z => z[0] === t.id); return t.km >= 1 && x ? `לפי נקודת התחזית של ${x[1]}, ${Math.round(t.km)} ק״מ` : ''; };
  $('placeMsg').textContent = found.length ? '' : 'לא נמצא יישוב בשם הזה. אפשר לנסות יישוב סמוך.';
  $('placeRes').innerHTML = found.map((t, i) => `<li><button type="button" data-i="${i}"${!forCity && t.name === Fc.loc.name ? ' aria-current="true"' : ''}><b>${esc(t.name)}</b>${point(t) ? ` <small>${esc(point(t))}</small>` : ''}</button></li>`).join('');
}
function openPlaces(city) {
  forCity = city;
  $('dlgT').textContent = city ? 'הוספת עיר להשוואה' : 'בחירת מקום';
  $('placeQ').value = ''; $('placeMsg').textContent = ''; $('placeMe').hidden = city;
  $('placeDlg').showModal();
  if (matchMedia('(pointer: fine)').matches) $('placeQ').focus(); else $('dlgClose').focus();
  drawPlaces();
}
async function choose(t) {
  $('placeDlg').close();
  if (forCity) { City.more = [...City.more.filter(c => c.name !== t.name), {id: t.id, name: t.name}].slice(-8); store.set('cities', City.more); drawCities(); return; }
  const x = Fc.ix && Fc.ix.places.find(z => z[0] === t.id);
  await setPlace({id: t.id, name: t.name, at: x ? [x[2], x[3]] : undefined}, true);
}
async function setPlace(loc, keep) {
  Fc.loc = loc; Fc.p = files.has(loc.id) ? files.get(loc.id).p : null;
  if (keep) store.set('place', loc);
  drawAll();
  const p = await placeFile(loc.id);
  if (Fc.loc !== loc) return;                              // בינתיים נבחר מקום אחר
  Fc.p = p; Fc.failed = !p;
  drawAll();
}
async function openLink(id, name) {                        // קישור ששותף: השם מתקבל רק אם הוא ברשימת היישובים
  await ready;
  const x = Fc.ix && Fc.ix.places.find(z => z[0] === id);
  if (!x) return;
  const known = name && (await towns()).some(t => t.id === id && t.name === name) ? name : x[1];
  if (id !== Fc.loc.id || known !== Fc.loc.name) await setPlace({id, name: known, at: [x[2], x[3]]}, false);
}
document.addEventListener('click', e => { if (e.target.closest('[data-place]')) openPlaces(false); });
$('cityAdd').onclick = () => openPlaces(true);
$('dlgClose').onclick = () => $('placeDlg').close();
$('placeDlg').onclick = e => { if (e.target === $('placeDlg')) $('placeDlg').close(); };
$('placeQ').oninput = drawPlaces;
$('placeQ').onkeydown = e => { if (e.key === 'Enter' && found.length) { e.preventDefault(); choose(found[0]); } };
$('placeRes').onclick = e => { const b = e.target.closest('[data-i]'); if (b) choose(found[+b.dataset.i]); };
$('placeMe').onclick = () => {
  if (!navigator.geolocation || !Fc.ix) { $('placeMsg').textContent = 'הדפדפן לא מאפשר זיהוי מיקום. אפשר לחפש יישוב.'; return; }
  $('placeMsg').textContent = 'מאתר…';
  navigator.geolocation.getCurrentPosition(g => {
    // המיקום משמש רק כאן, למציאת הנקודה הקרובה. הוא לא נשלח ולא נשמר
    const a = L.latLng(g.coords.latitude, g.coords.longitude), [x, m] = Fc.ix.places.map(z => [z, a.distanceTo([z[2], z[3]])]).sort((u, v) => u[1] - v[1])[0];
    if (m > 30000) { $('placeMsg').textContent = 'המיקום מחוץ לאזור שהתחזית מכסה. אפשר לחפש יישוב.'; return; }
    choose({id: x[0], name: x[1], km: m / 1000});
  }, () => { $('placeMsg').textContent = 'לא התקבל מיקום. אפשר לחפש יישוב.'; }, {timeout: 10000, maximumAge: 600000});
};

// ------------------------------------------------------------------ טעינה ורענון
let drawnHour = 0, fcAt = 0, fcBusy = false;
function drawAll() {
  drawnHour = nowH();
  document.querySelectorAll('[data-place]').forEach(b => { b.innerHTML = `${PIN}<span>${esc(Fc.loc.name)}</span>`; b.setAttribute('aria-label', `המקום: ${Fc.loc.name}. שינוי מקום`); });
  document.querySelectorAll('[data-placename]').forEach(x => { x.textContent = Fc.loc.name; });
  const p = Fc.p, empty = Fc.failed ? NO_DATA : '<p class="none">טוען תחזית…</p>';
  if (p) { drawNext(p); drawQuick(p); $('nextHours').innerHTML = hoursStrip(p, nowH(), nowH() + 24); } else $('nextRain').innerHTML = $('nextHours').innerHTML = empty;
  if (Fc.home) drawHome(Fc.home);
  drawWarnings();
  const pr = Fc.ix && Fc.ix.proof;
  if (pr && pr.yes && pr.yes[0] > 100) {
    const all = pr.yes[0] + pr.maybe[0] + pr.no[0], pct = (a, b) => bdi(Math.round(a / b * 100) + '%'), d = t => F.short.format(new Date(t + 'T12:00:00'));
    $('proofTxt').innerHTML = `בבדיקה מ-${bdi(d(pr.from))} עד ${bdi(d(pr.to))}, בחלונות של 6 שעות ועד 3 ימים מראש: אחרי ״צפוי גשם״ ירד גשם ב-${pct(pr.yes[1], pr.yes[0])} מהמקרים, ואחרי ״לא צפוי״ נשאר יבש ב-${pct(pr.no[1], pr.no[0])}. ב-${pct(pr.maybe[0], all)} מהמקרים התשובה הייתה ״אי-ודאות״.`;
  }
  if (TAB === 'ask' && document.activeElement?.tagName !== 'SELECT') drawAsk();
  if (TAB === 'forecast') drawForecast();
  if (TAB === 'cities') drawCities();
}
async function loadForecast() {
  if (fcBusy) return;
  fcBusy = true; fcAt = Date.now();
  try {
    const [ix, warn] = await Promise.all([getJson('forecast', 'index.json'), getJson('forecast', 'warn.json')]);
    if (ix && ix.places && (!Fc.ix || ix.made >= Fc.ix.made)) Fc.ix = ix;
    if (warn && (!Fc.warn || warn.at >= Fc.warn.at)) Fc.warn = warn;
    if (Fc.ix && !Fc.ix.places.some(x => x[0] === Fc.loc.id)) { Fc.loc = {id: HOME.id, name: HOME.name}; store.set('place', Fc.loc); }
    const loc = Fc.loc, [p, home] = await Promise.all([placeFile(loc.id), placeFile(HOME.id)]);
    if (home) Fc.home = home;
    if (Fc.loc === loc && p) Fc.p = p;
    Fc.failed = !Fc.p;
  } finally { fcBusy = false; }
  drawAll();
}
drawAll();
const ready = loadForecast();
setInterval(() => {
  if (document.hidden) return;
  if (Date.now() - fcAt > (Fc.failed ? 60000 : 600000)) loadForecast();
  else if (nowH() !== drawnHour) drawAll();                // השעה התחלפה: מה שכבר עבר יורד מהמסך
}, 15000);
document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - fcAt > 600000) loadForecast(); });
let wide = innerWidth, wider = 0;                          // סיבוב הטלפון או שינוי חלון: התרשימים מצוירים לפי הרוחב
addEventListener('resize', () => { if (Math.abs(innerWidth - wide) < 24) return; clearTimeout(wider); wider = setTimeout(() => { wide = innerWidth; drawTrend(TREND); drawAll(); }, 250); });
route();
