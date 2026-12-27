// האתר הציבורי: מצב ההתראה לגבעת שמואל, ניווט והשמיים. המפה ב-map.js, התחזית ב-forecast.js, הנוסחה ב-rain.js.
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
  ['forecast', 'תחזית', '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>'],
  ['ask', 'ירד גשם?', '<path d="M4 13a8 8 0 0 1 16 0z"/><path d="M12 13v5.5a2 2 0 0 1-4 0M12 3v2"/>'],
  ['cities', 'ערים', '<path d="M9 4 3 6.5v13.5l6-2.5 6 2.5 6-2.5V4l-6 2.5z"/><path d="M9 4v13.5M15 6.5V20"/>']
];
document.querySelectorAll('[data-nav]').forEach(n => {
  n.innerHTML = TABS.map(([k, label, ic]) => `<a href="#${k}" data-tab="${k}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ic}</svg><span>${label}</span></a>`).join('');
});
let TAB = 'now', STATE_TITLE = '';
const SITE = 'גשם בגבעת שמואל', TITLES = {forecast: 'תחזית לשבוע', ask: 'ירד גשם?', cities: 'גשם בכל הארץ'};
const setTitle = () => { document.title = `${TAB === 'now' ? STATE_TITLE : TITLES[TAB]}${TAB === 'now' && !STATE_TITLE ? '' : ' · '}${SITE}`; };
let S = null;                          // הקובץ האחרון של הבוט
const SHOW = {};                       // מה כל לשונית מציירת כשנכנסים אליה
function route() {
  const [k, q] = (location.hash || '#now').slice(1).split('?');
  TAB = TABS.some(t => t[0] === k) ? k : 'now';
  TABS.forEach(([t]) => { $('v-' + t).hidden = t !== TAB; });
  $('v-' + TAB).querySelector('[data-hero]').prepend($('sky'));   // ציור אחד של השמיים, שעובר לראש העמוד המוצג
  document.body.dataset.tab = TAB;
  document.querySelectorAll('a[data-tab]').forEach(a => { if (a.dataset.tab === TAB) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current'); });
  setTitle();
  if (SHOW[TAB]) SHOW[TAB](new URLSearchParams(q || ''));
  drawSky();
}
addEventListener('hashchange', () => { const was = TAB; route(); if (was !== TAB) scrollTo({top: 0}); });

const solid = () => { $('top').dataset.solid = scrollY > 24; };
addEventListener('scroll', solid, {passive: true}); solid();

// ------------------------------------------------------------------ השמיים
// מראים את הרגע הזה, ובעמוד "ירד גשם?" את השעה ששואלים עליה. forecast.js ממלא כאן את מצב העננים ואת השאלה
const Sky = {clouds: .2, asked: null, night: null};
const isDark = () => Scene.sun(Date.now()).alt < -4;          // המפות בהירות ביום וכהות בלילה
function drawSky() {
  if (isDark() !== Sky.night) { Sky.night = isDark(); document.documentElement.dataset.night = Sky.night; dispatchEvent(new Event('themechange')); }
  if (TAB === 'ask' && Sky.asked) { Scene.set(Sky.asked); return; }
  const live = S && minutesSince(Date.parse(S.updated)) <= 25 && (S.now || {}).state !== 'blind', raining = !!live && (S.now || {}).state === 'now', km = live && !raining ? S.front_km ?? S.nearest15_km : null;
  Scene.set({clouds: Sky.clouds, raining, km: km != null && km <= 80 ? km : null, dull: S && !live ? .55 : 0});
}
setInterval(() => { if (!document.hidden) drawSky(); }, 60000);

// ------------------------------------------------------------------ מצב ההתראה
// המצב שהבוט קבע -> [כותרת, משפט, הצבע]. כמה שפחות מילים: מה קורה, ובעוד כמה זמן
const STATE = {
  now: ['יורד גשם עכשיו', '', 'now'],
  imminent: ['הגשם כבר קרוב', '', 'imminent'],
  early: ['גשם בדרך', '', 'early'],
  stalled: ['הגשם נתקע קרוב', 'הזמן הוא הערכה גסה', 'early'],
  delayed: ['הגשם מתעכב', 'ייתכן שיחלוף ליד', 'early'],
  watch: ['גשם מתקרב מרחוק', '', 'quiet'],
  quiet: ['אין התראת גשם', '', 'quiet'],
  blind: ['המכ״ם לא זמין', 'אי אפשר לזהות עכשיו גשם מתקרב', 'stale']
};
const strength = d => d >= 46 ? 'עז מאוד' : d >= 38 ? 'חזק' : d >= 28 ? 'בינוני' : 'קל';
const range = (a, b) => bdi(`${hm(new Date(a))}–${hm(new Date(b))}`);

let said = null;
function setState(tone, title, sub) {
  document.body.dataset.s = tone;
  $('stateTitle').textContent = STATE_TITLE = title;
  $('stateSub').innerHTML = sub;
  setTitle();
  const key = tone + title;                       // קורא מסך שומע רק שינוי של מצב, לא כל רענון
  if (said !== null && said !== key) $('announce').textContent = `${title}. ${$('stateSub').textContent}`;
  if (said !== key && window.drawAll) drawAll();   // גם התחזית מראה את מה שהמכ"ם רואה עכשיו
  said = key;
}

// 4.1: זמן ההגעה כספירה לאחור, לפי ההתראה האחרונה שנשלחה. מתעדכן לבד כל 15 שניות
let ETA = null;
function drawEta() {
  $('etaRow').hidden = !ETA;
  if (!ETA) return;
  const t = ETA.nearby ? null : {mid: Date.parse(ETA.mid), lo: Date.parse(ETA.lo), hi: Date.parse(ETA.hi)}, left = x => Math.max(0, Math.round((x - Date.now()) / 60000)), mid = t ? left(t.mid) : 0;
  $('eta').innerHTML = mid <= 1 ? 'בכל רגע' : `<small>בעוד</small> ${bdi('~' + mid)} <small>דק׳</small>`;
  $('etaAt').innerHTML = !t ? '' : ETA.close ? 'עלול להתחיל בכל רגע' : left(t.hi) - left(t.lo) < 5 ? `בסביבות ${bdi(hm(new Date(t.mid)))}` : range(t.lo, t.hi);
}
setInterval(drawEta, 15000);

function renderNow(s) {
  const age = minutesSince(Date.parse(s.updated)), n = s.now || {}, at = t => bdi(hm(new Date(t))), st = STATE[n.state] ? n.state : 'quiet', backup = s.radar_src === 'rainviewer' || !!s.ims_down_since;
  let f = [];
  let [title, sub, tone] = STATE[st];
  ETA = null;
  // בלי נתונים עדכניים לא מציגים מצב ישן כאילו הוא נכון
  if (age > 25) [title, sub, tone] = ['אין נתונים עדכניים', `העדכון האחרון ${ago(age)}`, 'stale'];
  else if (st === 'watch' && Array.isArray((s.watch || {}).eta)) {
    const base = s.radar ? Date.parse(s.radar) : Date.now();
    sub = `אם ימשיך כך: ${range(...s.watch.eta.map(x => Math.max(Date.now(), base + x * 60000)))}`;
  } else if (tone === 'quiet') {                  // מה קרה בשעות האחרונות: הדבר האחרון בלבד
    const last = [[s.rain_ended_at, 'הגשם הפסיק ב-'], [n.cancelled_at, 'ההתראה בוטלה ב-']].filter(x => x[0] && Date.now() - Date.parse(x[0]) < 3 * HOUR).sort((x, y) => Date.parse(y[0]) - Date.parse(x[0]))[0];
    if (last) sub = last[1] + at(last[0]);
  } else if (tone !== 'stale') {
    const dur = s.nowcast && s.nowcast.dur;
    if (s.chance != null && s.chance < .75 && (st === 'early' || st === 'imminent')) title = 'ייתכן גשם';
    ETA = n.eta && (n.eta.nearby || n.eta.mid) ? n.eta : null;
    if (st === 'now' && n.since) sub = `התחיל ב-${at(n.since)}`;
    else if (!sub && ETA && ETA.conf === 'low' && !backup) sub = 'הזמן עוד לא בטוח';
    if (st !== 'now' && s.chance != null) f.push(['סיכוי', Math.round(s.chance * 20) * 5 + '%']);
    if (s.home_dbz) f.push(['עוצמה', strength(s.home_dbz)]);
    if (st === 'now' && s.intensity_trend) f.push(['מגמה', {up: 'מתחזק', down: 'נחלש', steady: 'יציב'}[s.intensity_trend]]);
    if (st !== 'now' && dur) f.push(['משך', dur >= 60 ? 'מעל שעה' : `${Math.max(5, Math.round(dur / 5) * 5)} דק׳`]);
  }
  f = f.filter(x => x[1]);
  setState(tone, title, sub);
  $('liveTxt').innerHTML = tone === 'stale' ? 'לא מעודכן' : `<span class="sr">עודכן </span>${ago(age)}`;
  $('facts').innerHTML = f.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
  $('facts').hidden = f.length < 2;
  $('warn').hidden = tone === 'stale' || !backup;
  $('warn').textContent = ETA ? 'מכ״ם גיבוי: הזמנים פחות מדויקים' : 'המכ״ם הראשי לא מתעדכן. עובדים עם מכ״ם גיבוי';
  drawEta();
  drawSky();
  if (window.drawRadar) window.drawRadar(s);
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
  $('liveTxt').textContent = 'לא מעודכן';
  setState('stale', 'אין חיבור', 'מנסים שוב…');
}
setInterval(() => { if (!document.hidden && Date.now() - loadedAt > 40000) loadStatus(); }, 10000);
document.addEventListener('visibilitychange', () => { if (!document.hidden && Date.now() - loadedAt > 20000) loadStatus(); });
Scene.build($('sky'));
// forecast.js נטען אחרון ומפעיל את route()
loadStatus();
