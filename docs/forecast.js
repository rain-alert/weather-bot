// התחזית: הנתונים של מנוע התחזית (הענף forecast), השעות והשבוע בעמוד "עכשיו", והלשוניות "תחזית", "ירד גשם?" ו"ערים".
// כל תשובה מחושבת כאן מהמודלים עצמם עם rain.js. שעות = מספר השעות מאז 1970, כדי ששעון קיץ וחצות לא יבלבלו
'use strict';

// ------------------------------------------------------------------ זמנים
const nowH = () => Math.floor(Date.now() / HOUR);
const clock = h => hm(new Date(h * HOUR));
const span = (a, b) => bdi(`${clock(a)}–${clock(b) === '00:00' ? '24:00' : clock(b)}`);
function dayStart(key) {                                   // חצות בישראל, גם בשעון קיץ
  for (const off of ['+02:00', '+03:00']) { const d = new Date(`${key}T00:00:00${off}`); if (dayKey(d) === key && hm(d) === '00:00') return d / HOUR; }
  return new Date(`${key}T00:00:00+02:00`) / HOUR;
}
const DAYS = 7;
function days() {                                          // היום ועוד 6 ימים: זה הטווח שנבדק מול המדידות
  const t = dayStart(dayKey(new Date())), keys = Array.from({length: DAYS + 1}, (_, i) => dayKey(new Date((t + 24 * i + 12) * HOUR)));
  return keys.slice(0, DAYS).map((key, i) => {
    const noon = new Date((dayStart(key) + 12) * HOUR);
    const name = i === 0 ? 'היום' : i === 1 ? 'מחר' : F.weekday.format(noon);
    return {key, i, a: dayStart(key), b: dayStart(keys[i + 1]), name, short: name.replace('יום ', ''), date: F.short.format(noon)};
  });
}
const inDay = d => d.i === 0 ? 'היום' : d.i === 1 ? 'מחר' : `ב${d.name}`;
function atHour(day, h) {                                  // השעה h על השעון ביום הזה. מעל 24 = למחרת
  const base = day.a + h, want = ((h % 24) + 24) % 24;
  return [0, -1, 1].map(x => base + x).find(x => +clock(x).slice(0, 2) === want) ?? base;
}

// ------------------------------------------------------------------ נתונים
const OLD_H = 12;                                          // תחזית ישנה מזה: עוברים לקריאה ישירה של אותם מודלים
const Fc = {ix: null, p: null, home: null, loc: store.get('place', {id: HOME.id, name: HOME.name}), failed: false};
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
const ANSWER = {yes: 'צפוי גשם', no: 'לא צפוי גשם', maybe: 'קיימת אי-ודאות'};
const DOUBT = {low: 'נמוכה', medium: 'בינונית', high: 'גבוהה'}, AGREE = {high: 'מסכימים', most: 'רובם מסכימים', split: 'חלוקים'};
const pc = p => p == null ? '-' : bdi(p < .05 ? '<5%' : p >= .95 ? '95%+' : Rain.pct(p));
function mm(q) {                                           // הטווח שבו נמצאו 8 מכל 10 מדידות
  const lo = Rain.mmRound(q['0.1']), hi = Rain.mmRound(q['0.9']);
  return hi < 1 ? 'פחות ממ״מ' : lo < 1 ? `עד ${hi} מ״מ` : `${bdi(lo === hi ? '~' + hi : `${lo}–${hi}`)} מ״מ`;
}
function spanText(r, a, b) {                               // השעות שבהן הגשם סביר
  const s = [];
  r.spans.forEach(x => { const l = s[s.length - 1]; if (l && x[0] - l[1] <= 1) l[1] = x[1]; else s.push([...x]); });
  if (!s.length) return 'לא ברור מתי';
  if (s.length === 1 && s[0][0] <= a && s[0][1] >= b && b - a > 1) return 'כל השעות';
  return s.length > 2 ? 'לסירוגין' : s.map(x => span(...x)).join(' ');
}
function changed(r) {                                      // רק שינוי גדול מאתמול: [מה היה, עלה או ירד]
  const c = r.change;
  return !c || !c.big ? null : Math.abs(c.p - r.p) >= .1 || c.answer !== r.answer ? [pc(c.p), c.dir > 0] : [`${Rain.mmRound(c.mid)} מ״מ`, c.dir > 0];
}
const facts = (cls, list) => `<dl class="${cls}">${list.map(([k, v, more]) => `<div><dt>${k}</dt><dd>${v}${more ? `<small>${more}</small>` : ''}</dd></div>`).join('')}</dl>`;
const wetModels = r => ['מודלים עם גשם', `${r.agree.wet} מתוך ${r.agree.n}`, r.answer === 'no' && r.agree.wet && Math.max(...r.models.map(m => m.mm || 0)) < 1 ? 'טפטוף בלבד' : r.agree.amounts ? 'חלוקים בכמות' : AGREE[r.agree.level]];
const yesterday = r => { const c = changed(r); return c ? [['אתמול אמרו', c[0], c[1] ? 'עלה' : 'ירד']] : []; };
const madeText = p => `עודכן ב-${bdi(hm(new Date(p.made * 1000)))}${dayKey(new Date(p.made * 1000)) === dayKey(new Date()) ? '' : `, ${bdi(F.short.format(new Date(p.made * 1000)))}`}`;
const oldNote = p => tooOld(p) ? `<p class="old">התחזית לא התעדכנה ${Math.round((Date.now() / 1000 - p.made) / 3600)} שעות</p>` : '';
const SHARE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 14.5V3.5M8 7l4-3.6L16 7"/><path d="M7 11H5.5v9h13v-9H17"/></svg>';
const CHEV = '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>';
const opened = new Set(), fold = (key, title, body) => `<details class="card fold" data-o="${key}"${opened.has(key) ? ' open' : ''}><summary>${title}${CHEV}</summary>${body}</details>`;
document.addEventListener('toggle', e => { const k = e.target.dataset && e.target.dataset.o; if (k) opened[e.target.open ? 'add' : 'delete'](k); }, true);

// המכ"ם קודם לתחזית: גשם שכבר יורד או קרוב לגבעת שמואל מופיע גם בשעה הנוכחית וגם על התשובה, כדי שהמסכים לא יסתרו זה את זה
const radar = p => p.id === HOME.id && ['now', 'imminent', 'early'].includes(document.body.dataset.s) ? document.body.dataset.s : null;

// השעות על רקע צבע השמיים של כל שעה: לילה, זריחה, יום, שקיעה. גובה העמודה למטה = הסיכוי לגשם
function hoursStrip(p, a, b) {
  const list = [];
  for (let h = a; h < b; h++) {
    const f = Rain.features(p.now, h - p.t0, h - p.t0 + 1), falls = h === nowH() && radar(p) === 'now', q = falls ? 0 : Rain.chance(f), t = hourly(p, 't', h), code = hourly(p, 'code', h), wet = CODE[code] ? CODE[code][2] : 0;
    let ic = CODE[code] ? CODE[code][0] : null;
    if (falls) ic = 'rain';
    else if (q >= .35) ic = wet === 2 && ic !== 'drizzle' ? ic : f.mm >= 4 ? 'heavy' : f.mm >= .5 ? 'rain' : 'drizzle';
    else if (wet) ic = q >= .1 ? 'drizzle' : 'cloud';
    if (isNight(h)) ic = ic === 'sun' ? 'moon' : ic === 'part' ? 'partn' : ic;
    list.push({h, q, t, ic, key: dayKey(new Date(h * HOUR)), wet: falls || q >= .35 ? 1 : ic && CLOUDY[ic] > .7 ? .35 : 0});
  }
  const at = i => list[Math.max(0, Math.min(list.length - 1, i))].wet;                   // בלי פסים: מצב השמיים מתחלף ברכות משעה לשעה
  list.forEach((x, i) => { x.c = Scene.tone((x.h + .5) * HOUR, (at(i - 2) + 2 * at(i - 1) + 3 * at(i) + 2 * at(i + 1) + at(i + 2)) / 9); });
  const cols = list.map((x, i) => {
    const l = list[i - 1] || x, n = list[i + 1] || x, new_ = l.key !== x.key;
    return `${new_ ? `<div class="hsep" style="--c:${x.c}"><span>${esc(days().find(d => d.key === x.key)?.short || '')}</span></div>` : ''}<div class="h${x.q >= .35 ? ' rain' : ''}" style="background:linear-gradient(to left,${Scene.mix(l.c, x.c, .5)},${x.c},${Scene.mix(x.c, n.c, .5)})"><span>${x.h === nowH() ? 'עכשיו' : bdi(clock(x.h))}</span>${x.ic ? WX[x.ic] : '<span class="wx-i"></span>'}<b>${x.t == null ? '' : bdi(Math.round(x.t) + '°')}</b><span class="p">${x.q >= .1 ? pc(x.q) : ''}<i style="height:${Math.round((x.q || 0) * 44)}px"></i></span></div>`;
  }).join('');
  return `<div class="hours${list.some(x => x.q >= .1) ? '' : ' dry'}" tabindex="0" role="group" aria-label="תחזית לפי שעות: טמפרטורה וסיכוי לגשם"><div class="hrow" style="background:linear-gradient(to left,${list[0]?.c} 50%,${list[list.length - 1]?.c} 50%)">${cols}</div></div>`;
}
// סרט שמתחיל לפני הגשם נגלל לשעה שבה הוא מתחיל
function toRain(box) { box.querySelectorAll('.hours').forEach(x => { const h = x.querySelector('.rain'); if (h) x.scrollLeft = Math.min(0, h.offsetLeft + 1.5 * h.offsetWidth - x.clientWidth); }); }
const tube = (p, inner = '') => `<span class="tube" aria-hidden="true"><u style="height:${p == null ? 0 : Math.max(3, Math.round(p * 100))}%"></u>${inner}</span>`;       // מד גשם מזכוכית: גובה המים = הסיכוי

// ------------------------------------------------------------------ עכשיו: תמיד גבעת שמואל
const NO_DATA = '<p class="none">התחזית לא נטענה. מנסים שוב…</p>';
function drawHome(p) {
  const h = nowH(), t = hourly(p, 't', h), c = CODE[hourly(p, 'code', h)], o = official(p, dayKey(new Date())), fresh = c && t != null && Date.now() / 1000 - p.ims.at <= 12 * 3600;
  Sky.clouds = fresh ? CLOUDY[c[0]] : .2;
  drawSky();
  $('wxNow').innerHTML = !fresh ? '' : `<b>${bdi(Math.round(t) + '°')}</b><span>${esc(c[1])}</span>${o && o[2] != null ? `<small><span class="sr">מקסימום </span>${bdi('↑' + o[2] + '°')} <span class="sr">מינימום </span>${bdi('↓' + o[1] + '°')}</small>` : ''}`;
  $('nextHours').innerHTML = hoursStrip(p, h, h + 24);
  drawNext(p);
}
function drawNext(p) {                                     // הגשם הבא, ושבעה מדי גשם: גובה המים הוא הסיכוי
  const w = week(p), ok = w.filter(d => d.r.p != null), yes = ok.find(d => d.r.answer === 'yes'), top = ok.reduce((m, d) => !m || d.r.p > m.r.p ? d : m, null);
  if (!top) { $('nextRain').innerHTML = NO_DATA; return; }
  const from = yes && yes.r.spans.length && yes.r.spans[0][0] > yes.from ? `, ${bdi(clock(yes.r.spans[0][0]))}` : '';
  $('nextRain').innerHTML = `${oldNote(p)}<p class="nr">${yes ? `<b>${esc(yes.name)}${from}</b><span>${pc(yes.r.p)} · ${mm(yes.r.q)}</span>` : top.r.answer === 'maybe' ? `<b>אולי ${esc(inDay(top))}</b><span>${pc(top.r.p)}</span>` : '<b>לא צפוי השבוע</b>'}</p><div class="week">` +
    w.map(d => `<a class="wd ${d.r.answer || ''}" href="${askHref(p, d.key)}"><span>${esc(d.short)}</span>${tube(d.r.p)}<b>${pc(d.r.p)}</b></a>`).join('') + '</div>';
}

// ------------------------------------------------------------------ האם ירד גשם?
const RANGES = [['all', 'כל היום', 0, 24], ['morning', 'בוקר', 6, 12], ['noon', 'צהריים', 12, 17], ['evening', 'ערב', 17, 22], ['night', 'לילה', 22, 30]];
const CLOCK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/></svg>';
const Q = {day: null, range: 'all', a: 8, b: 18};
const askHref = (p, key, range) => `#ask?p=${p.id}${p.id === Fc.loc.id && Fc.loc.name !== p.name ? '&n=' + encodeURIComponent(Fc.loc.name) : ''}&d=${key}${range ? '&h=' + range : ''}`;
function asked() {
  const all = days(), d = all.find(x => x.key === Q.day) || all[0], r = RANGES.find(x => x[0] === Q.range), [h1, h2] = r ? [r[2], r[3]] : [Q.a, Q.b];
  const a = atHour(d, h1), b = atHour(d, h2), from = Math.max(a, nowH());
  return {d, a, b, from, past: b <= nowH(), hours: r && r[0] === 'all' && d.i ? 'כל היום' : span(from, b), when: `${d.name}, ${d.date}`};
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
const dayPicks = (all, key) => all.map(d => `<button type="button" data-d="${d.key}" aria-pressed="${d.key === key}">${esc(d.short)}</button>`).join('');
function drawAsk() {
  const all = days(), w = asked(), press = (k, label, more = '') => `<button type="button" data-h="${k}" aria-pressed="${Q.range === k}"${more}>${label}</button>`;
  $('askDays').innerHTML = dayPicks(all, w.d.key);
  $('askHours').innerHTML = RANGES.map(([k, l, , b]) => press(k, l, atHour(w.d, b) <= nowH() ? ' disabled' : '')).join('') + press('exact', CLOCK, ' aria-label="שעות אחרות"');
  $('askExact').hidden = Q.range !== 'exact';
  const opt = (n, sel) => `<option value="${n}"${n === sel ? ' selected' : ''}>${n === 24 ? '24:00' : String(n % 24).padStart(2, '0') + ':00'}${n > 24 ? ' למחרת' : ''}</option>`;
  $('askA').innerHTML = Array.from({length: 24}, (_, i) => opt(i, Q.a)).join('');
  $('askB').innerHTML = Array.from({length: 24}, (_, i) => opt(Q.a + 1 + i, Q.b)).join('');
  const p = Fc.p, put = (top, rest = '') => { $('askTop').innerHTML = top; $('askOut').innerHTML = rest; }, note = (title, sub = '') => put(`<section class="card verdict maybe"><h3 class="vt">${title}</h3>${sub && `<p class="vq">${sub}</p>`}</section>`);
  Sky.asked = null;
  if (!p) { put(Fc.failed ? NO_DATA : '<p class="none">טוען…</p>'); drawSky(); return; }
  syncLink();
  if (w.past) { note('השעות האלה כבר עברו'); drawSky(); return; }
  const r = ask(p, w.from, w.b), o = official(p, w.d.key), sky = look(o && o[3], r.answer || 'maybe');
  // השמיים בשעה ששואלים עליה: עכשיו אם היא כבר התחילה, אחרת באמצע החלון, וליום שלם בצהריים
  const rains = falling(p, w);
  Sky.asked = {t: w.from === nowH() ? Date.now() : (w.b - w.from > 13 ? w.d.a + 13 : (w.from + w.b) / 2) * HOUR, raining: rains || r.answer === 'yes', clouds: r.answer === 'maybe' ? .9 : sky ? CLOUDY[sky[0]] : .2};
  drawSky();
  if (r.p == null) note('אין מספיק נתונים', `${esc(w.when)} · ${w.hours}`);
  else { put(...answerHtml(p, w, r)); toRain($('askOut')); }
}
const falling = (p, w) => w.from === nowH() && radar(p) === 'now';      // שואלים על עכשיו, ועכשיו יורד גשם: זו התשובה, גם אם המודלים לא ראו אותו
function answerHtml(p, w, r) {                             // [התשובה, השעות והמודלים]
  // התחזית הרשמית מתייחסת ליום שלם, ולכן משווים אליה רק תשובה של יום
  const o = official(p, w.d.key), odd = o && w.b <= w.d.b && w.b - w.a >= 12 ? clash(o[3], r.answer) : null;
  const rains = falling(p, w), near = !rains && w.from - nowH() < 2 && radar(p) ? `<a class="radar" href="#now"><i data-tone="${radar(p)}"></i>מכ״ם: ${esc(STATE_TITLE)}</a>` : '';
  const answer = `<section class="card verdict ${rains ? 'yes' : r.answer}">${near}<div><h3 class="vt">${rains ? STATE.now[0] : ANSWER[r.answer]}</h3><p class="vq">${esc(w.when)} · ${w.hours}</p></div>${rains ? '' : `<p class="gauge">${tube(r.p)}<b><span class="sr">הסיכוי לגשם </span>${pc(r.p)}</b></p>`}${oldNote(p)}` +
    facts('facts', [...(r.answer === 'no' ? [] : [[r.answer === 'yes' ? 'כמות' : 'כמות, אם יירד', mm(r.q)], ['שעות', spanText(r, w.from, w.b)]]), wetModels(r), ...(rains ? [] : [['אי-ודאות', DOUBT[r.doubt]]]), ...yesterday(r), ...(odd ? [['השירות המטאורולוגי', esc(odd)]] : [])]) +
    `<p class="meta"><span>${madeText(p)}</span><button type="button" class="iconbtn" id="share" aria-label="שיתוף">${SHARE}</button></p></section>`;
  const id2 = new Map(models().map(m => [m.id, m])), top = Math.max(1, ...r.models.map(m => m.mm || 0));
  const list = [...r.models].sort((x, y) => (y.mm ?? -1) - (x.mm ?? -1)).map(m => `<li${m.mm >= .1 ? '' : ' class="dry"'}><span>${bdi((id2.get(m.id) || {}).name || m.id)}</span><i><u style="width:${m.mm >= .1 ? Math.max(2, Math.round(m.mm / top * 100)) : 0}%"></u></i><b>${m.mm == null ? '-' : m.mm < .1 ? 'יבש' : m.mm < 1 ? `${bdi('<1')} מ״מ` : `${Math.round(m.mm)} מ״מ`}</b></li>`).join('');
  return [answer, `<section class="card strip" aria-label="לפי שעות">${hoursStrip(p, w.from, w.b)}</section>${fold('ask-models', 'השוואת מודלים', `<ul class="ml">${list}</ul>`)}`];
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
  const b = e.target.closest('#share');
  if (!b) return;
  const w = asked(), r = ask(Fc.p, w.from, w.b), text = `${Fc.loc.name}, ${w.when}, ${w.hours}: ${falling(Fc.p, w) ? STATE.now[0] : `${ANSWER[r.answer]} (${pc(r.p)}${r.answer === 'yes' ? `, ${mm(r.q)}` : ''})`}`.replace(/<[^>]+>/g, '');
  try {
    if (navigator.share) await navigator.share({title: 'ירד גשם?', text, url: location.href});
    else { await navigator.clipboard.writeText(`${text}\n${location.href}`); b.previousElementSibling.textContent = 'הקישור הועתק'; }
  } catch (err) { /* ביטול של השיתוף */ }
};

// ------------------------------------------------------------------ תחזית לשבוע
SHOW.forecast = () => drawForecast();
function headline(w) {                                     // הגשם של השבוע במשפט אחד: "גשם ממחר עד רביעי"
  const at = d => d.i < 2 ? d.name : `ב${d.name}`, i = w.findIndex(d => d.r.answer === 'yes'), top = w.filter(d => d.r.answer === 'maybe').sort((x, y) => y.r.p - x.r.p)[0];
  if (i < 0) return top ? `אולי גשם ${at(top)}` : w.some(d => d.r.answer) ? 'לא צפוי גשם השבוע' : 'אין מספיק נתונים';
  let j = i;
  while (w[j + 1] && w[j + 1].r.answer === 'yes') j++;
  return j === i ? `גשם ${at(w[i])}` : j === i + 1 ? `גשם ${at(w[i])} ו${at(w[j])}` : `גשם מ${w[i].short} עד ${w[j].short}`;
}
const dayTop = (p, name, d) => Math.max(0, ...Array.from({length: d.b - d.from}, (_, i) => hourly(p, name, d.from + i) ?? 0));
function dayDetail(p, d) {
  const r = d.r, gust = dayTop(p, 'gust', d), o = official(p, d.key), odd = o && d.b - d.from >= 12 ? clash(o[3], r.answer) : null;
  return hoursStrip(p, d.from, d.b) + facts('dfacts', [...(r.p == null ? [] : [...(r.answer === 'no' ? [] : [[r.answer === 'yes' ? 'כמות' : 'כמות, אם יירד', mm(r.q)], ['שעות', spanText(r, d.from, d.b)]]), wetModels(r), ['אי-ודאות', DOUBT[r.doubt]]]),
    ...(gust ? [['משבי רוח', `${gust} קמ״ש`]] : []), ...(r.p == null ? [] : yesterday(r)), ...(odd ? [['השירות המטאורולוגי', esc(odd)]] : [])]);
}
function drawForecast() {
  const p = Fc.p;
  if (!p) { $('fcSay').textContent = Fc.failed ? 'אין תחזית כרגע' : 'טוען…'; $('fcOut').innerHTML = Fc.failed ? NO_DATA : '<p class="none">טוען…</p>'; return; }
  const w = week(p), h = nowH();
  // טווח הטמפרטורות של כל יום על סולם אחד לכל השבוע
  const ts = w.map(d => official(p, d.key)).filter(o => o && o[2] != null), lo = Math.min(...ts.map(o => o[1])), hi = Math.max(...ts.map(o => o[2])), at = v => (v - lo) / Math.max(1, hi - lo) * 100;
  const rows = w.map(d => {
    const o = official(p, d.key), r = d.r, l = r.p == null ? null : look(o && o[3], r.answer), on = opened.has(d.key), has = o && o[2] != null, left = has ? 100 - at(o[2]) : 0, width = has ? Math.max(8, at(o[2]) - at(o[1])) : 0;
    return `<li class="day" data-open="${on}"><button type="button" data-day="${d.key}" aria-expanded="${on}"><b class="dn">${esc(d.short)}</b><span class="ic">${l ? `${WX[l[0]]}<span class="sr">${esc(l[1])}</span>` : ''}</span><b class="dp">${r.p == null ? '-' : r.p >= .1 ? pc(r.p) : `<span class="sr">${pc(r.p)}</span>`}</b>` +
      `<span class="rng">${has ? `<span>${bdi(o[1] + '°')}</span><i aria-hidden="true"><u style="left:${left.toFixed(0)}%;width:${width.toFixed(0)}%;background-size:${(1e4 / width).toFixed(0)}% 100%;background-position:${width >= 99 ? 0 : (left / (100 - width) * 100).toFixed(0)}% 0"></u></i><b>${bdi(o[2] + '°')}</b>` : ''}</span>${CHEV}</button><div class="detail"${on ? '' : ' hidden'}>${on ? dayDetail(p, d) : ''}</div></li>`;
  }).join('');
  const cell = v => v == null ? '<td class="off">-</td>' : v < .1 ? '<td class="off">0</td>' : `<td class="hi">${v < 1 ? bdi('<1') : Math.round(v)}</td>`;
  const table = `<div class="tablewrap" tabindex="0" role="group" aria-label="כמה גשם מראה כל מודל בכל יום"><table class="cmp"><thead><tr><th scope="col">מ״מ</th>${w.map(d => `<th scope="col">${esc(d.short)}</th>`).join('')}</tr></thead><tbody>` +
    models().map(m => `<tr><th scope="row">${bdi(m.name)}</th>${w.map(d => { const x = (d.r.models || []).find(q => q.id === m.id); return cell(x ? x.mm : null); }).join('')}</tr>`).join('') + '</tbody></table></div>';
  $('fcSay').textContent = headline(w);
  $('fcOut').innerHTML = `${oldNote(p)}<section class="card strip" aria-label="24 השעות הקרובות">${hoursStrip(p, h, h + 24)}</section><section class="card" aria-label="השבוע"><ul class="days">${rows}</ul></section>${fold('fc-models', 'השוואת מודלים', table)}<p class="upd">${madeText(p)}</p>`;
}
$('fcOut').onclick = e => {
  const b = e.target.closest('[data-day]');
  if (!b) return;
  const k = b.dataset.day, box = b.parentElement, on = !opened.has(k), d = week(Fc.p).find(x => x.key === k);
  if (on) opened.add(k); else opened.delete(k);
  box.dataset.open = on; b.setAttribute('aria-expanded', on);
  const det = box.querySelector('.detail');
  det.innerHTML = on ? dayDetail(Fc.p, d) : ''; det.hidden = !on; toRain(det);
};

// ------------------------------------------------------------------ ערים: מפה והשוואה
const MAIN = [27, 3, 50, 40, 33, 7, 84, 58, 1, 6, 8, 76, 31], SCALE = [.1, .3, .5, .7, 2];
const City = {day: null, map: null, dots: [], more: store.get('cities', [])};
const step = p => p <= .1 ? 0 : SCALE.findIndex(x => p < x);
SHOW.cities = () => { drawCities(); if (City.map) setTimeout(() => City.map.invalidateSize(), 50); };
function cityDay() {
  const all = days(), ix = Fc.ix, d = all.find(x => x.key === City.day) || all[ix && all[0].b - nowH() <= 3 ? 1 : 0];
  return {all, d, i: ix ? ix.days.findIndex(x => x[0] === d.key) : -1};
}
function drawCities() {
  const {all, d, i} = cityDay(), ix = Fc.ix;
  $('cityDays').innerHTML = dayPicks(all, d.key);
  if (!ix || i < 0 || tooOld(ix)) { $('cityList').innerHTML = ix && tooOld(ix) ? '<p class="none">התחזית לא מתעדכנת כרגע, ולכן היא לא מוצגת</p>' : Fc.failed ? NO_DATA : '<p class="none">טוען…</p>'; dots([], d); return; }
  const at = x => { const v = x[4][i], t = x[5][i]; return {id: x[0], name: x[1], lat: x[2], lon: x[3], p: v ? v[0] / 100 : null, q: v ? {'0.1': v[1], '0.5': v[2], '0.9': v[3]} : null, t}; };
  const by = new Map(ix.places.map(x => [x[0], x])), pick = [...MAIN.map(id => ({id})), ...City.more.filter(c => !MAIN.includes(c.id) || c.name)];
  $('cityList').innerHTML = '<ul class="cl">' + pick.filter(c => by.has(c.id)).map(c => {
    const x = at(by.get(c.id)), name = c.name || x.name, a = Rain.answer(x.p), l = a && look(x.t && x.t[2], a);
    return `<li><a href="${cityHref(c, x, d.key)}"><b>${esc(name)}</b><span class="ic">${l ? `${WX[l[0]]}<span class="sr">${esc(l[1])}</span>` : ''}</span><b class="dp">${x.p == null ? '-' : x.p >= .1 ? pc(x.p) : `<span class="sr">${pc(x.p)}</span>`}</b><span class="ct">${x.t && x.t[1] != null ? bdi(x.t[1] + '°') : ''}</span></a>${c.name ? `<button type="button" class="rm" data-rm="${esc(c.name)}" aria-label="הסרת ${esc(name)}">×</button>` : ''}</li>`;
  }).join('') + `</ul><button type="button" class="add" id="cityAdd">+ הוספת עיר</button>`;
  dots(ix.places.map(at), d);
}
const cityHref = (c, x, key) => `#ask?p=${x.id}${c.name && c.name !== x.name ? '&n=' + encodeURIComponent(c.name) : ''}&d=${key}&h=all`;
function dots(list, d) {
  $('cityLegend').innerHTML = `<span class="lg">סיכוי ${SCALE.map((x, k) => `<i class="sw s${k}"></i>${x < 1 ? `<bdi>${x * 100}%</bdi>` : ''}`).join('')}</span><span id="citySrc" lang="en">OpenFreeMap © OpenStreetMap</span>`;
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
    m.bindPopup(() => `<a class="cpop" href="${cityHref({}, x, d.key)}"><b>${esc(x.name)}</b><span>${pc(x.p)}${Rain.answer(x.p) === 'no' ? '' : ` · ${mm(x.q)}`}</span></a>`, {closeButton: false, autoPanPadding: [12, 12]});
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
$('cityDays').onclick = e => { const b = e.target.closest('[data-d]'); if (!b) return; City.day = b.dataset.d; drawCities(); $('cityDays').querySelector('[aria-pressed=true]').focus({preventScroll: true}); };
$('cityList').onclick = e => { if (e.target.id === 'cityAdd') { openPlaces(true); return; } const b = e.target.closest('[data-rm]'); if (!b) return; City.more = City.more.filter(c => c.name !== b.dataset.rm); store.set('cities', City.more); drawCities(); $('cityAdd').focus(); };

// ------------------------------------------------------------------ בחירת מקום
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
  const point = t => { const x = Fc.ix && Fc.ix.places.find(z => z[0] === t.id); return t.km >= 1 && x ? `לפי ${x[1]}, ${Math.round(t.km)} ק״מ` : ''; };
  $('placeMsg').textContent = found.length ? '' : 'לא נמצא. אפשר לנסות יישוב סמוך';
  $('placeRes').innerHTML = found.map((t, i) => `<li><button type="button" data-i="${i}"${!forCity && t.name === Fc.loc.name ? ' aria-current="true"' : ''}><b>${esc(t.name)}</b>${point(t) ? ` <small>${esc(point(t))}</small>` : ''}</button></li>`).join('');
}
function openPlaces(city) {
  forCity = city;
  $('dlgT').textContent = city ? 'הוספת עיר' : 'בחירת מקום';
  $('placeQ').value = ''; $('placeMsg').textContent = ''; $('placeMe').hidden = city;
  $('placeDlg').showModal();
  if (matchMedia('(pointer: fine)').matches) $('placeQ').focus(); else $('placeDlg').querySelector('[data-close]').focus();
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
$('about').onclick = () => $('aboutDlg').showModal();
document.querySelectorAll('dialog').forEach(d => { d.onclick = e => { if (e.target === d || e.target.closest('[data-close]')) d.close(); }; });
$('placeQ').oninput = drawPlaces;
$('placeQ').onkeydown = e => { if (e.key === 'Enter' && found.length) { e.preventDefault(); choose(found[0]); } };
$('placeRes').onclick = e => { const b = e.target.closest('[data-i]'); if (b) choose(found[+b.dataset.i]); };
$('placeMe').onclick = () => {
  if (!navigator.geolocation || !Fc.ix) { $('placeMsg').textContent = 'אין גישה למיקום. אפשר לחפש יישוב'; return; }
  $('placeMsg').textContent = 'מאתר…';
  navigator.geolocation.getCurrentPosition(g => {
    // המיקום משמש רק כאן, למציאת הנקודה הקרובה. הוא לא נשלח ולא נשמר
    const a = L.latLng(g.coords.latitude, g.coords.longitude), [x, m] = Fc.ix.places.map(z => [z, a.distanceTo([z[2], z[3]])]).sort((u, v) => u[1] - v[1])[0];
    if (m > 30000) { $('placeMsg').textContent = 'המיקום מחוץ לאזור התחזית. אפשר לחפש יישוב'; return; }
    choose({id: x[0], name: x[1], km: m / 1000});
  }, () => { $('placeMsg').textContent = 'לא התקבל מיקום. אפשר לחפש יישוב'; }, {timeout: 10000, maximumAge: 600000});
};

// ------------------------------------------------------------------ טעינה ורענון
let drawnHour = 0, fcAt = 0, fcBusy = false;
function drawAll() {
  drawnHour = nowH();
  document.querySelectorAll('[data-place]').forEach(b => { b.innerHTML = `${esc(Fc.loc.name)}${CHEV}`; b.setAttribute('aria-label', `המקום: ${Fc.loc.name}. שינוי מקום`); });
  if (Fc.home) drawHome(Fc.home); else $('nextRain').innerHTML = $('nextHours').innerHTML = Fc.failed ? NO_DATA : '<p class="none">טוען…</p>';
  if (TAB === 'ask' && document.activeElement?.tagName !== 'SELECT') drawAsk();
  if (TAB === 'forecast') drawForecast();
  if (TAB === 'cities') drawCities();
}
async function loadForecast() {
  if (fcBusy) return;
  fcBusy = true; fcAt = Date.now();
  try {
    const ix = await getJson('forecast', 'index.json');
    if (ix && ix.places && (!Fc.ix || ix.made >= Fc.ix.made)) Fc.ix = ix;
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
route();
