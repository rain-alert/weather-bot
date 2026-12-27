// האתר הציבורי: מצב ההתראה לגבעת שמואל, ניווט, וערכת נושא. המפה ב-map.js, התחזית ב-forecast.js, הנוסחה ב-rain.js.
// הדף מציג את המצב כמו שהבוט קבע אותו (now), ולא מרכיב מצב משלו: כך הוא תמיד זהה להתראה שנשלחה
'use strict';

// ------------------------------------------------------------------ עזרים
const HOME = {id: 58, name: 'גבעת שמואל', lat: 32.078, lon: 34.847};
const TZ = 'Asia/Jerusalem', HOUR = 3600e3;
const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const bdi = v => `<bdi>${esc(v)}</bdi>`;
const fmt = o => new Intl.DateTimeFormat('he-IL', {timeZone: TZ, ...o});
const F = {hm: fmt({hour: '2-digit', minute: '2-digit', hour12: false}), short: fmt({day: 'numeric', month: 'numeric'}), weekday: fmt({weekday: 'long'})};
const KEY = new Intl.DateTimeFormat('en-CA', {timeZone: TZ});
const hm = d => F.hm.format(d), dayKey = d => KEY.format(d);
const ago = m => m < 1 ? 'עכשיו' : m === 1 ? 'לפני דקה' : m < 90 ? `לפני ${m} דק׳` : m < 1440 ? `לפני ${Math.round(m / 60)} שע׳` : `לפני ${Math.round(m / 1440)} ימים`;
const minutesSince = t => Math.max(0, Math.round((Date.now() - t) / 60000));
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
};

// הקבצים של הבוט ושל מנוע התחזית נמצאים בענפים status ו-forecast. GitHub שומר כל כתובת ל-5 דקות ומתעלם ממה שאחרי סימן
// השאלה, אבל שם הריפו באותיות אחרות הוא כתובת אחרת, ולכן מביא את הקובץ של עכשיו. key קובע אילו אותיות גדולות
const REPO = location.hostname.endsWith('.github.io') ? `${location.hostname.split('.')[0]}/${location.pathname.split('/')[1] || 'weather-bot'}` : 'rain-alert/weather-bot';
const SLOT = 45000;
function raw(branch, path, key = 0) {
  if (window.DATA_BASE) return `${window.DATA_BASE}${branch}/${path}`;            // בדיקות מקומיות
  return `https://raw.githubusercontent.com/${REPO.replace(/[a-z]/g, c => { const up = key % 2; key = Math.floor(key / 2); return up ? c.toUpperCase() : c; })}/${branch}/${path}`;
}
async function getJson(branch, path) {
  for (const key of [Math.floor(Date.now() / SLOT) % 5e5, 0]) {
    try {
      const r = await fetch(raw(branch, path, key), {cache: 'no-store'});
      if (r.ok) return await r.json();
    } catch (e) { /* ננסה את הכתובת הרגילה */ }
  }
  return null;
}

// ------------------------------------------------------------------ ניווט
const TABS = [
  ['now', 'עכשיו', '<path d="M12 3C8.5 8.5 6 11.8 6 15a6 6 0 0 0 12 0c0-3.2-2.5-6.5-6-12z"/>'],
  ['ask', 'ירד גשם?', '<path d="M4 13a8 8 0 0 1 16 0z"/><path d="M12 13v5.5a2 2 0 0 1-4 0M12 3v2"/>'],
  ['forecast', 'תחזית', '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>'],
  ['cities', 'ערים', '<path d="M9 4 3 6.5v13.5l6-2.5 6 2.5 6-2.5V4l-6 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>']
];
document.querySelectorAll('[data-nav]').forEach(n => {
  n.innerHTML = TABS.map(([k, label, ic]) => `<a href="#${k}" data-tab="${k}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ic}</svg><span>${label}</span></a>`).join('');
});
let TAB = 'now', STATE_TITLE = '';
const SITE = 'גשם בגבעת שמואל', TITLES = {ask: 'האם ירד גשם?', forecast: 'תחזית לשבוע', cities: 'גשם בכל הארץ'};
const setTitle = () => { document.title = `${TAB === 'now' ? STATE_TITLE : TITLES[TAB]}${TAB === 'now' && !STATE_TITLE ? '' : ' · '}${SITE}`; };
let S = null;                          // הקובץ האחרון של הבוט
const SHOW = {};                       // מה כל לשונית מציירת כשנכנסים אליה
function route() {
  const [k, q] = (location.hash || '#now').slice(1).split('?');
  TAB = TABS.some(t => t[0] === k) ? k : 'now';
  TABS.forEach(([t]) => { $('v-' + t).hidden = t !== TAB; });
  $('v-' + TAB).querySelector('[data-hero]').prepend($('sky'));   // ציור אחד של השמיים, שעובר לראש העמוד המוצג
  document.querySelectorAll('[data-tab]').forEach(a => { if (a.dataset.tab === TAB) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  setTitle();
  if (SHOW[TAB]) SHOW[TAB](new URLSearchParams(q || ''));
  drawSky();
}
addEventListener('hashchange', () => { const was = TAB; route(); if (was !== TAB) scrollTo({top: 0}); });

const solid = () => { $('top').dataset.solid = scrollY > 24; };
addEventListener('scroll', solid, {passive: true}); solid();

// ------------------------------------------------------------------ השמיים
// מראים את הרגע הזה, ובעמוד "ירד גשם?" את השעה ששואלים עליה. forecast.js ממלא כאן את מצב העננים ואת השאלה
const Sky = {clouds: .2, asked: null};
function drawSky() {
  if (TAB === 'ask' && Sky.asked) { Scene.set(Sky.asked); return; }
  const live = S && minutesSince(Date.parse(S.updated)) <= 25 && (S.now || {}).state !== 'blind', raining = !!live && (S.now || {}).state === 'now', km = live && !raining ? S.front_km ?? S.nearest15_km : null;
  Scene.set({clouds: Sky.clouds, raining, km: km != null && km <= 80 ? km : null, dull: S && !live ? .55 : 0});
}
setInterval(() => { if (!document.hidden) drawSky(); }, 60000);

const isDark = () => document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
$('theme').onclick = () => {
  const next = isDark() ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('theme', next); } catch (e) {}
  dispatchEvent(new Event('themechange'));
};

// ------------------------------------------------------------------ מצב ההתראה
// המצב שהבוט קבע -> [כותרת, משפט, הצבע]
const STATE = {
  now: ['יורד גשם עכשיו', 'יש גשם מעל גבעת שמואל או ממש לידה', 'now'],
  imminent: ['הגשם כבר קרוב', 'כדאי להתארגן', 'imminent'],
  early: ['גשם בדרך', 'יש זמן להתכונן', 'early'],
  stalled: ['הגשם נתקע קרוב', 'הוא נע לאט מאוד, ולכן שעת ההגעה היא רק הערכה גסה', 'early'],
  delayed: ['הגשם מתעכב', 'עדיין יש גשם קרוב, אבל כרגע הוא לא מתקדם ישר לכאן. ייתכן שיחלוף ליד', 'early'],
  watch: ['מערכת גשם מתקרבת מרחוק', '', 'quiet'],
  quiet: ['אין התראת גשם', '', 'quiet'],
  blind: ['המכ״ם לא זמין', '', 'stale']
};
const CONF = {high: 'ביטחון בזמן: גבוה', medium: 'ביטחון בזמן: בינוני', low: 'ביטחון בזמן: נמוך'};
const DIRS = ['צפון', 'צפון-מזרח', 'מזרח', 'דרום-מזרח', 'דרום', 'דרום-מערב', 'מערב', 'צפון-מערב'];
const strength = d => d >= 46 ? 'עז מאוד' : d >= 38 ? 'חזק' : d >= 28 ? 'בינוני' : 'קל';
const line = p => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round">${p}</svg>`;
const ICON = {
  quiet: line('<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>'),
  night: line('<path d="M20 14.2A8.2 8.2 0 1 1 9.8 4 6.6 6.6 0 0 0 20 14.2z" stroke-linejoin="round"/>'),
  early: line('<path d="M7 17a5 5 0 1 1 1.6-9.7A6 6 0 0 1 20 10a4 4 0 0 1-1 7.9H7z"/>'),
  imminent: line('<path d="M7 14a5 5 0 1 1 1.6-9.7A6 6 0 0 1 20 7a4 4 0 0 1-1 7H7z"/><path d="M9 18l-1 2M14 18l-1 2"/>'),
  now: line('<path d="M7 13a5 5 0 1 1 1.6-9.7A6 6 0 0 1 20 6a4 4 0 0 1-1 7H7z"/><path d="M8 16l-1.5 3M12 16l-1.5 3M16 16l-1.5 3M10 20l-.7 1.5M14 20l-.7 1.5"/>'),
  stale: line('<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>')
};

let said = null;
function setState(tone, title, sub) {
  document.body.dataset.s = tone;
  $('stateTitle').textContent = STATE_TITLE = title;
  $('stateSub').textContent = sub;
  $('glyph').innerHTML = ICON[tone === 'quiet' && Scene.sun(Date.now()).alt < -1 ? 'night' : tone];
  setTitle();
  const key = tone + title;                       // קורא מסך שומע רק שינוי של מצב, לא כל רענון
  if (said !== null && said !== key) $('announce').textContent = `${title}. ${sub}`;
  said = key;
}

// 4.1: זמן ההגעה כספירה לאחור, לפי ההתראה האחרונה שנשלחה. מתעדכן לבד כל 15 שניות
let ETA = null;
function drawEta() {
  $('etaRow').hidden = !ETA;
  const n = (S && S.now) || {};
  $('sentLine').hidden = !ETA || !n.told_at;
  if (!ETA) return;
  if (ETA.nearby) {
    $('eta').innerHTML = 'בכל רגע';
    $('etaAt').innerHTML = 'גשם באזור<b>עלול להגיע בכל רגע</b>';
  } else {
    const at = {mid: Date.parse(ETA.mid), lo: Date.parse(ETA.lo), hi: Date.parse(ETA.hi)}, left = t => Math.max(0, Math.round((t - Date.now()) / 60000));
    const mid = left(at.mid), narrow = left(at.hi) - left(at.lo) < 5, time = t => bdi(hm(new Date(t)));
    $('eta').innerHTML = mid <= 1 ? '<span class="lbl">הגשם מגיע</span>בכל רגע' : `<span class="lbl">הגשם מגיע בעוד</span>${bdi('~' + mid)}<small>דק׳</small>`;
    $('etaAt').innerHTML = (ETA.close ? '<b>עלול להתחיל בכל רגע</b>גשם עד 4 ק״מ מכאן · ' : '') +
      `זמן הגעה משוער<b>${narrow ? 'סביב ' + time(at.mid) : `בין ${time(at.lo)} ל-${time(at.hi)}`}</b>` + (CONF[ETA.conf] ? `<span class="conf">${CONF[ETA.conf]}</span>` : '');
  }
  $('sentLine').textContent = n.told_at ? `ההתראה יצאה ב-${hm(new Date(n.told_at))}${n.upd ? ` ועודכנה ב-${hm(new Date(n.upd))}` : ''}` : '';
}
setInterval(drawEta, 15000);

function renderNow(s) {
  ETA = null;
  const age = minutesSince(Date.parse(s.updated)), stale = age > 25, n = s.now || {}, at = t => hm(new Date(t));
  const st = STATE[n.state] ? n.state : 'quiet', [title, sub, tone] = STATE[st], f = [];
  $('liveTxt').textContent = stale ? `לא מעודכן · ${ago(age)}` : `עודכן ${ago(age)}`;
  if (stale) {
    // בלי נתונים עדכניים לא מציגים מצב ישן כאילו הוא נכון
    setState('stale', 'אין נתונים עדכניים', `העדכון האחרון היה ${ago(age)}, ולכן אי אפשר לדעת מה המצב עכשיו. הדף ימשיך לנסות לבד.`);
  } else if (st === 'blind') {
    setState('stale', title, `אין תמונת מכ״ם${s.radar_down_since ? ' מאז ' + at(s.radar_down_since) : ''}, ולכן כרגע אי אפשר לזהות גשם מתקרב. הבדיקות ימשיכו לבד כשהמכ״ם יחזור.`);
  } else if (tone === 'quiet') {
    const w = s.watch, notes = [];
    let text = s.nearest15_km == null ? 'המכ״ם לא רואה גשם עד 80 ק״מ מכאן.' : `הגשם הקרוב ביותר במרחק ${Math.round(s.nearest15_km)} ק״מ.`;
    if (s.rain_ended_at && Date.now() - Date.parse(s.rain_ended_at) < 3 * HOUR) notes.push(`הגשם הפסיק ב-${at(s.rain_ended_at)}.`);
    if (n.cancelled_at) notes.push(`ההתראה מ-${at(n.told_at)} בוטלה ב-${at(n.cancelled_at)}.`);
    if (st === 'watch' && w && Array.isArray(w.eta)) {
      const base = s.radar ? Date.parse(s.radar) : Date.now(), [lo, hi] = w.eta.map(x => at(Math.max(Date.now(), base + x * 60000)));
      text = `אם היא תמשיך כך, הגשם יגיע בין ${lo} ל-${hi}.`;
      if (w.peak_dbz) f.push(['עוצמה', strength(w.peak_dbz)]);
      if (w.front_km != null) f.push(['מרחק', Math.round(w.front_km) + ' ק״מ']);
    }
    setState('quiet', title, [text, ...notes].join(' '));
  } else {
    const maybe = s.chance != null && s.chance < .75 && (st === 'early' || st === 'imminent');
    setState(tone, maybe ? 'ייתכן גשם' : title, sub + (st === 'now' && n.since ? `. התחיל ב-${at(n.since)}` : ''));
    ETA = n.eta && (n.eta.nearby || n.eta.mid) ? n.eta : null;
    if (st !== 'now' && s.chance != null) f.push(['סיכוי שיירד כאן', Math.round(s.chance * 20) * 5 + '%']);
    if (s.home_dbz) f.push(['עוצמה', strength(s.home_dbz)]);
    const trend = {up: 'מתחזק', down: 'נחלש', steady: 'יציב'}[s.intensity_trend];
    if (trend) f.push(['מגמה', trend]);
    if (st !== 'now') {
      const km = s.front_km ?? s.nearest15_km, dur = s.nowcast && s.nowcast.dur;
      if (km != null) f.push(['מרחק', Math.round(km) + ' ק״מ']);
      const kmh = s.speed ? s.speed + ' קמ״ש' : '';
      if (s.heading != null) f.push(['מגיע מכיוון', DIRS[Math.floor(((s.heading + 180) % 360 + 22.5) % 360 / 45)], kmh]);
      else if (kmh) f.push(['מהירות', kmh]);
      if (dur) f.push(['משך צפוי', dur >= 60 ? 'יותר משעה' : 'כ-' + Math.max(5, Math.round(dur / 5) * 5) + ' דק׳']);
    }
  }
  $('facts').innerHTML = f.map(([k, v, more]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}${more ? ` <small>${esc(more)}</small>` : ''}</dd></div>`).join('');
  $('facts').hidden = !f.length;
  $('warn').hidden = stale || st === 'blind' || !(s.radar_src === 'rainviewer' || s.ims_down_since);
  $('warn').textContent = `המכ״ם הראשי לא מתעדכן כרגע. הזיהוי ממשיך עם מכ״ם גיבוי${ETA ? ', וזמני ההגעה פחות מדויקים' : ''}.`;
  $('foot').innerHTML = `נבדק ב-${bdi(at(s.updated))}${s.radar ? ` · תמונת מכ״ם מ-${bdi(at(s.radar))} (${esc(ago(minutesSince(Date.parse(s.radar))))})` : ''}`;
  drawEta();
  drawSky();
  if (window.drawRadar) window.drawRadar(s);
  TREND = stale ? [] : s.trend || [];
  drawTrend(TREND);
}

// המרחק של הגשם הקרוב בשעתיים האחרונות. מוצג רק כשיש גשם קרוב
let TREND = [];
SHOW.now = () => drawTrend(TREND);
function drawTrend(tr) {
  const pts = tr.map((p, i) => ({i, t: Date.parse(p.t), v: p.n15})).filter(p => p.v != null);
  $('trendBox').hidden = pts.length < 2;
  if (pts.length < 2) return;
  const W = Math.round($('trend').clientWidth || 720), H = W < 600 ? 210 : 270, R = W - 48, top = Math.ceil(Math.max(40, ...pts.map(p => p.v)) / 20) * 20, t0 = Date.parse(tr[0].t), t1 = Math.max(t0 + 1, Date.parse(tr[tr.length - 1].t));
  const x = t => +(R - 8 - (t - t0) / (t1 - t0) * (R - 16)).toFixed(1), y = v => +(H - 30 - v / top * (H - 48)).toFixed(1);         // הזמן מימין לשמאל, כמו בשאר הדף
  const runs = [];
  pts.forEach((p, k) => { if (k && pts[k - 1].i === p.i - 1) runs[runs.length - 1].push(p); else runs.push([p]); });
  const grid = [0, top / 2, top].map(v => `<line x1="0" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text class="ax rt" x="${R + 8}" y="${y(v) + 4}">${v}${v ? '' : ' ק״מ'}</text>`).join('');
  const times = [t0, (t0 + t1) / 2, t1].map((t, i) => `<text class="ax" x="${x(t)}" y="${H - 6}" text-anchor="${['end', 'middle', 'start'][i]}">${esc(hm(new Date(t)))}</text>`).join('');
  const first = pts[0], last = pts[pts.length - 1], curve = r => r.map(p => `${x(p.t)} ${y(p.v)}`).join('L');
  $('trend').innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`הגשם הקרוב היה במרחק ${Math.round(first.v)} ק״מ ב-${hm(new Date(first.t))}, ובמרחק ${Math.round(last.v)} ק״מ ב-${hm(new Date(last.t))}`)}" style="direction:ltr">${grid}${times}` +
    runs.map(r => `<path d="M${x(r[0].t)} ${y(0)}L${curve(r)}L${x(r[r.length - 1].t)} ${y(0)}Z" fill="var(--water)" opacity=".18"/><path d="M${curve(r)}" fill="none" stroke="var(--water2)" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>`).join('') +
    pts.map(p => `<rect x="${x(p.t) - 12}" y="0" width="24" height="${H - 24}" fill="transparent" data-tip="${esc(hm(new Date(p.t)))}: ${Math.round(p.v)} ק״מ"/>`).join('') +
    `<circle cx="${x(last.t)}" cy="${y(last.v)}" r="7" fill="var(--water2)" stroke="var(--paper)" stroke-width="3"/><text class="rt" x="${x(last.t) + 14}" y="${y(last.v) - 12}" font-size="17" font-weight="700" fill="var(--ink)">${Math.round(last.v)} ק״מ</text></svg>`;
}

// ------------------------------------------------------------------ טעינה ורענון
let loadedAt = 0, busy = false;
async function loadStatus() {
  if (busy) return;
  busy = true; loadedAt = Date.now();
  const s = await getJson('status', 'public.json');
  busy = false;
  // קובץ ישן מהמטמון לא מחליף מצב חדש שכבר מוצג
  if (s && (!S || Date.parse(s.updated) >= Date.parse(S.updated))) S = s;
  if (S) return renderNow(S);
  $('liveTxt').textContent = 'אין חיבור';
  setState('stale', 'אין חיבור', 'מצב ההתראה לא נטען. הדף ימשיך לנסות לבד.');
}
setInterval(() => { if (!document.hidden && Date.now() - loadedAt > 40000) loadStatus(); }, 10000);
document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - loadedAt > 20000) loadStatus(); });
Scene.build($('sky'));
// forecast.js נטען אחרון ומפעיל את route()
loadStatus();
