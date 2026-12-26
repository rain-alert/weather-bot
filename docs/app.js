// 5.0: האתר מציג את המצב שהבוט קבע (status.now) ולא מרכיב אותו בעצמו. הסטטיסטיקה מהמדד הרשמי (season).
// 4.1: עכשיו, תחזית, טלגרם, היסטוריה וסטטיסטיקה (נעולה). הספריות והפונטים אצלנו, ב-vendor/
'use strict';

// ------------------------------------------------------------------ כתובות ועזרים
// לפי כתובת האתר (<משתמש>.github.io/<ריפו>), כך שהחלפת שם המשתמש או הריפו לא שוברת את האתר
const GH = location.hostname.endsWith('.github.io')
  ? [location.hostname.split('.')[0], location.pathname.split('/')[1] || 'weather-bot']
  : ['rain-alert', 'weather-bot'];
const STATUS_BASE = window.STATUS_BASE_OVERRIDE || `https://raw.githubusercontent.com/${GH[0]}/${GH[1]}/status/`;
const STATUS_URL = STATUS_BASE + 'status.json';
const BASEMAP_DEFAULT = 'hecolor';  // heclean | hecolor | sat | gray | hot | street | osm
const MSG_URL = STATUS_BASE + 'messages.json';
const MEM_URL = STATUS_BASE + 'memory.json';
const HOME = {name: 'גבעת שמואל', lat: 32.078, lon: 34.847};
const T = [HOME.lat, HOME.lon];
const TZ = 'Asia/Jerusalem';
const $ = id => document.getElementById(id);
const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const bdi = v => `<bdi>${esc(v)}</bdi>`;
const hm = d => new Intl.DateTimeFormat('he-IL', {timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: false}).format(d);
const dayKey = d => new Intl.DateTimeFormat('en-CA', {timeZone: TZ}).format(d);
const dayName = d => {
  const k = dayKey(d), today = dayKey(new Date()), y = dayKey(new Date(Date.now() - 864e5));
  return k === today ? 'היום' : k === y ? 'אתמול' : new Intl.DateTimeFormat('he-IL', {timeZone: TZ, weekday: 'long', day: 'numeric', month: 'long'}).format(d);
};
const ago = m => m < 1 ? 'עכשיו' : m === 1 ? 'לפני דקה' : m < 60 ? `לפני ${m} דק׳` : m < 1440 ? `לפני ${Math.round(m / 60)} שע׳` : `לפני ${Math.round(m / 1440)} ימים`;
const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
};
const median = a => { const s = a.filter(x => x != null && isFinite(x)).sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : null; };

// המצב שהבוט קבע -> [כותרת, משפט, השלב בסרגל]
const STATE = {
  now: ['יורד עכשיו', 'יש גשם מעל הגבעה או ממש לידה', 'now'],
  imminent: ['מגיע בקרוב', 'הגשם כבר קרוב, כדאי להתארגן', 'imminent'],
  early: ['גשם בדרך', 'יש זמן להתכונן', 'early'],
  stalled: ['הגשם נתקע קרוב', 'הוא נע לאט מאוד, ולכן השעה היא רק הערכה גסה. תגיע הודעה כשהוא יתקרב עד 4 ק״מ או יתחיל לרדת.', 'early'],
  delayed: ['הגשם מתעכב', 'עדיין יש גשם קרוב, אבל כרגע הוא לא מתקדם ישר אלינו. ייתכן שיחלוף ליד.', 'early'],
  watch: ['שקט, זיהוי מוקדם', '', 'quiet'],
  quiet: ['שקט', '', 'quiet'],
  blind: ['המכ״ם לא זמין', '', null]
};
const SHORT = {early: 'בדרך', imminent: 'קרוב', now: 'עכשיו'};
const ORDER = ['quiet', 'early', 'imminent', 'now'];
const CONF = {high: 'ביטחון בזמן: גבוה', medium: 'ביטחון בזמן: בינוני', low: 'ביטחון בזמן: נמוך'};
const DIRS = ['צפון', 'צפון-מזרח', 'מזרח', 'דרום-מזרח', 'דרום', 'דרום-מערב', 'מערב', 'צפון-מערב'];
const lvl = d => d >= 46 ? 'עז מאוד' : d >= 38 ? 'חזק' : d >= 28 ? 'בינוני' : 'קל';
const conf = s => s >= 3 ? 'גבוהה' : s === 2 ? 'בינונית' : 'נמוכה';

const ICON = {
  quiet: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  early: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M7 17a5 5 0 1 1 1.6-9.7A6 6 0 0 1 20 10a4 4 0 0 1-1 7.9H7z"/></svg>',
  imminent: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M7 14a5 5 0 1 1 1.6-9.7A6 6 0 0 1 20 7a4 4 0 0 1-1 7H7z"/><path d="M9 18l-1 2M14 18l-1 2"/></svg>',
  now: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M7 13a5 5 0 1 1 1.6-9.7A6 6 0 0 1 20 6a4 4 0 0 1-1 7H7z"/><path d="M8 16l-1.5 3M12 16l-1.5 3M16 16l-1.5 3M10 20l-.7 1.5M14 20l-.7 1.5"/></svg>',
  stale: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>'
};
const PLAY = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
const PAUSE = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';

// ------------------------------------------------------------------ ניווט בין הלשוניות (לפי #)
const TABS = [
  ['now', 'עכשיו', '<path d="M12 3C8.5 8.5 6 11.8 6 15a6 6 0 0 0 12 0c0-3.2-2.5-6.5-6-12z"/>'],
  ['forecast', 'תחזית', '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>'],
  ['history', 'היסטוריה', '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5M12 8v4l3 2"/>'],
  ['stats', 'אישי', '<rect x="5" y="11" width="14" height="10" rx="2.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>']
];
document.querySelectorAll('[data-nav]').forEach(n => {
  n.innerHTML = TABS.map(([k, label, ic]) => `<a href="#${k}" data-tab="${k}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ic}</svg><span>${label}</span></a>`).join('');
});
let TAB = 'now';
function route() {
  const k = (location.hash || '#now').slice(1);
  TAB = TABS.some(t => t[0] === k) ? k : 'now';
  TABS.forEach(([k2]) => { $('v-' + k2).hidden = k2 !== TAB; });
  document.querySelectorAll('[data-tab]').forEach(a => {
    if (a.dataset.tab === TAB) a.setAttribute('aria-current', 'page'); else a.removeAttribute('aria-current');
  });
  if (TAB === 'now' && window.radarResize) window.radarResize();
  if (TAB === 'forecast') Forecast.show();
  if (TAB === 'history') loadMessages();
  if (TAB === 'stats') Stats.show();
}
addEventListener('hashchange', () => { route(); scrollTo({top: 0}); });

// ערכת נושא: מחליף בין בהיר לכהה ושומר את הבחירה
$('theme').onclick = () => {
  const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  const next = dark ? 'light' : 'dark';
  document.documentElement.dataset.theme = next;
  try { localStorage.setItem('theme', next); } catch (e) {}
  if (window.basemapTheme) window.basemapTheme();
};

// ------------------------------------------------------------------ מצב הבוט (status.json)
let S = null, lastAnnounce = null;
function announce(key, text) {
  if (key === lastAnnounce) return;
  if (lastAnnounce !== null) $('announce').textContent = text;
  lastAnnounce = key;
}
function setState(st, title, sub) {
  document.body.dataset.s = st;
  $('stateTitle').textContent = title;
  $('stateSub').textContent = sub;
  $('glyph').innerHTML = ICON[st] || ICON.quiet;
  const cur = ORDER.indexOf(st);
  $('steps').querySelectorAll('li').forEach((li, i) => {
    li.className = i === cur ? 'on' : (cur > 0 && i > 0 && i < cur ? 'past' : '');
    if (i === cur) li.setAttribute('aria-current', 'step'); else li.removeAttribute('aria-current');
  });
  $('steps').hidden = cur < 0;
  document.title = `${title} · גשם בגבעת שמואל`;
  announce(st + '|' + title, `${title}. ${sub}`);
}

let lastLoad = 0;
async function loadStatus() {
  lastLoad = Date.now();
  try {
    const r = await fetch(STATUS_URL + '?t=' + Date.now(), {cache: 'no-store'});
    if (!r.ok) throw 0;
    S = await r.json();
    renderNow(S);
  } catch (e) {
    $('srcLine').textContent = 'אין חיבור';
    $('etaRow').hidden = $('facts').hidden = true;
    $('liveTxt').textContent = 'אין חיבור';
    setState('stale', 'אין נתוני בוט', 'הבוט עוד לא פרסם מצב. בדוק שהריצה האחרונה ב-GitHub Actions הצליחה.');
    return;
  }
  if (TAB === 'history') loadMessages();
  if (TAB === 'stats') Stats.show();
}

const facts = list => list.map(f => `<div><dt>${esc(f[0])}</dt><dd>${esc(f[1])}</dd></div>`).join('');

// זמן ההגעה מ-status.now: אותו זמן בדיוק כמו בהודעה או בעדכון האחרון בטלגרם
function etaOf(e) {
  if (!e) return null;
  if (e.nearby) return {nearby: true};
  return e.mid ? {mid: Date.parse(e.mid), lo: Date.parse(e.lo), hi: Date.parse(e.hi), close: e.close, conf: e.conf} : null;
}

// 4.1: זמן ההגעה כספירה לאחור חיה (מתעדכנת כל 15 שניות, בלי לחכות לבוט), לפי ההתראה האחרונה שנשלחה
let ETA = null;
function drawEta() {
  if (!ETA) { $('etaRow').hidden = $('sentLine').hidden = true; return; }
  if (ETA.nearby) {
    $('eta').innerHTML = 'בכל רגע';
    $('etaAt').innerHTML = 'גשם באזור<b>עלול להגיע בכל רגע</b>';
  } else {
    const left = t => Math.max(0, Math.round((t - Date.now()) / 60000));
    const mid = left(ETA.mid), narrow = left(ETA.hi) - left(ETA.lo) < 5;
    $('eta').innerHTML = mid <= 1 ? '<span class="lbl">הגשם מגיע</span>בכל רגע'
      : `<span class="lbl">הגשם מגיע בעוד</span>${bdi('~' + mid)}<small>דק׳</small>`;
    $('etaAt').innerHTML = (ETA.close ? '<b>עלול להתחיל בכל רגע</b>גשם עד 4 ק״מ מכאן · ' : '') +
      `זמן הגעה משוער<b>${narrow ? 'סביב ' + bdi(hm(new Date(ETA.mid))) : 'בין ' + bdi(hm(new Date(ETA.lo))) + ' ל-' + bdi(hm(new Date(ETA.hi)))}</b>` +
      (ETA.conf ? `<span class="conf">${esc(CONF[ETA.conf] || '')}</span>` : '');
  }
  $('etaRow').hidden = false;
  // מתי נשלחה ההתראה בטלגרם, כדי שיהיה ברור שזו אותה התראה שקיבלת לטלפון
  const n = (S && S.now) || {};
  $('sentLine').textContent = n.told_at ? `התראה נשלחה לטלגרם ב-${hm(new Date(n.told_at))}${n.upd ? ` · עודכן ב-${hm(new Date(n.upd))}` : ''} · הספירה מתעדכנת לבד` : '';
  $('sentLine').hidden = !n.told_at;
}
setInterval(drawEta, 15000);

// בקובץ מצב של 4.2 (עד הריצה הראשונה של 5.0) אין now
const nowOf = s => s.now || {state: s.stage || (s.radar_down_since ? 'blind' : 'quiet')};
function renderNow(s) {
  ETA = null;
  const age = Math.max(0, Math.round((Date.now() - Date.parse(s.updated)) / 60000)), stale = age > 25;
  const n = nowOf(s), st = STATE[n.state] ? n.state : 'quiet', [title, sub, step] = STATE[st];
  const fc = s.sources && s.sources.forecast, at = t => hm(new Date(t));
  $('liveTxt').textContent = stale ? `לא מעודכן · ${ago(age)}` : `עודכן ${ago(age)}`;
  $('srcLine').textContent = stale ? 'לא מעודכן' : (s.src === 'cell' ? 'תא גשם מקומי' : s.src === 'system' ? 'מערכת גשם מהים' : 'הבוט פעיל');
  const f = [], fcFact = () => { if (fc && fc.ok && fc.prob != null) f.push(['סיכוי לגשם, 3 שעות', fc.prob + '%']); };
  if (stale) {
    // בלי נתונים עדכניים לא מציגים מצב ישן כאילו הוא נכון
    setState('stale', 'הבוט לא מעודכן', `העדכון האחרון היה ${ago(age)}, ולכן אי אפשר לדעת מה המצב עכשיו. בדוק את cron-job.org ואת GitHub Actions.`);
  } else if (st === 'blind') {
    setState('stale', title, `אין תמונת מכ״ם${s.radar_down_since ? ' מאז ' + at(s.radar_down_since) : ''}, ולכן כרגע אי אפשר לזהות גשם מתקרב. הבוט ימשיך לבד כשהמכ״ם יחזור.`);
    fcFact();
  } else if (st === 'quiet' || st === 'watch') {
    const w = s.watch, ended = s.rain_ended_at && Date.now() - Date.parse(s.rain_ended_at) < 3 * 3600e3 ? ` הגשם הפסיק ב-${at(s.rain_ended_at)}.` : '';
    const cx = n.cancelled_at ? ` ההתראה מ-${at(n.told_at)} בוטלה ב-${at(n.cancelled_at)}.` : '';
    let text = (s.nearest15_km == null ? 'אין גשם בטווח הסריקה.' : `אין התראה. הגשם הקרוב ביותר במרחק ${Math.round(s.nearest15_km)} ק״מ.`) + ended + cx;
    if (st === 'watch' && w && Array.isArray(w.eta)) {
      const base = s.radar ? Date.parse(s.radar) : Date.now(), [lo, hi] = w.eta.map(x => Math.max(Date.now(), base + x * 60000));
      text = `מערכת גשם גדולה מתקרבת מהים. אם תמשיך כך, תגיע בין ${hm(new Date(lo))} ל-${hm(new Date(hi))}.`;
      f.push(['עוצמה', w.peak_dbz ? lvl(w.peak_dbz) : '-'], ['מרחק', w.front_km == null ? '-' : Math.round(w.front_km) + ' ק״מ']);
    }
    setState('quiet', title, text);
    fcFact();
    if (fc && fc.ok && fc.next_rain) f.push(['גשם צפוי בתחזית', at(fc.next_rain)]);
  } else {
    const maybe = s.chance != null && s.chance < .6 && (st === 'early' || st === 'imminent');
    setState(step, maybe ? 'ייתכן גשם' : title, sub + (st === 'now' && n.since ? `. התחיל ב-${at(n.since)}` : ''));
    ETA = etaOf(n.eta);
    if (s.home_dbz) f.push(['עוצמה', lvl(s.home_dbz)]);
    const TR = {up: 'מתחזק', down: 'נחלש', steady: 'יציב'};
    if (TR[s.intensity_trend]) f.push(['מגמה', TR[s.intensity_trend]]);
    if (st !== 'now') {
      if (s.chance != null) f.push(['סיכוי שיירד אצלך', Math.round(s.chance * 20) * 5 + '%']);
      const km = s.front_km ?? s.nearest15_km, dur = s.nowcast && s.nowcast.dur;
      if (km != null) f.push(['מרחק', Math.round(km) + ' ק״מ']);
      if (s.heading != null) f.push(['מגיע מכיוון', DIRS[Math.floor(((s.heading + 180) % 360 + 22.5) % 360 / 45)]]);
      if (s.speed) f.push(['מהירות', s.speed + ' קמ״ש']);
      if (dur && s.stage) f.push(['משך צפוי', dur >= 60 ? 'יותר משעה' : 'כ-' + Math.max(5, Math.round(dur / 5) * 5) + ' דק׳']);
    }
    if (s.score != null) f.push(['ודאות', maybe ? conf(Math.min(s.score, 2)) : conf(s.score)]);
    fcFact();
  }
  $('facts').innerHTML = facts(f);
  $('facts').hidden = !f.length;
  const warn = !stale && s.ims_down_since && st !== 'blind' ? `המכ״ם הישראלי לא עונה מאז ${at(s.ims_down_since)}. הבוט עובד עם מכ״ם הגיבוי, וזמני ההגעה פחות מדויקים.` : '';
  $('warn').textContent = warn; $('warn').hidden = !warn;
  renderSources(s);
  const rAge = s.radar ? Math.max(0, Math.round((Date.now() - Date.parse(s.radar)) / 60000)) : null;
  const rSrc = s.radar_src === 'rainviewer' ? ' (RainViewer, גיבוי)' : s.radar_src === 'ims' ? ' (השירות המטאורולוגי)' : '';
  $('foot').innerHTML = `עודכן ב-${bdi(hm(new Date(s.updated)))}${s.radar ? ` · תמונת מכ״ם${esc(rSrc)} נמדדה ב-${bdi(hm(new Date(s.radar)))} (${esc(ago(rAge))})` : ''}`;
  $('ver').innerHTML = `בוט התראות גשם · גרסה ${bdi(s.version || '-')}` +
    (s.family && s.family.reports ? ` · דיווחי משפחה: ${bdi(s.family.reports)}` : '');
  drawEta();
  if (window.radarFromStatus) window.radarFromStatus(s);
  drawTrend(s.trend || []);
}

function renderSources(s) {
  const src = s.sources;
  if (!src || typeof src !== 'object') { $('srcs').hidden = true; return; }
  const row = (name, o, val) => {
    const st = o == null ? 'off' : o.ok ? 'ok' : 'bad';
    const txt = o == null ? 'לא מחובר' : o.ok ? 'תקין' : 'לא זמין';
    return `<li><span class="${st}" aria-hidden="true"></span><b>${esc(name)}</b><span class="sr">: ${txt}</span><span class="v">${o && o.ok ? val : esc(txt)}</span></li>`;
  };
  const r = src.radar, f = src.forecast, i = src.ims;
  let h = '';
  if ('radar' in src) h += row('מכ״ם גשם', r, r && r.age_min != null ? `תמונה ${esc(ago(Math.round(r.age_min)))}` : 'תקין');
  if ('forecast' in src) h += row('תחזית מזג אוויר', f, f && f.prob != null ? `${esc(f.prob)}% לגשם${f.mm_3h ? ` · ${esc(f.mm_3h)} מ״מ` : ''}` : 'תקין');
  if (i && i.gauges) {
    for (const [name, g] of Object.entries(i.gauges)) h += row(`מד גשם ${name}`, i, `${esc(g.mm_h)} מ״מ בשעה עד ${esc(g.t.slice(11, 16))}`);
  } else if (i) h += row('תחנת השירות המטאורולוגי', i, i ? `${i.station ? esc(i.station) + ' · ' : ''}${esc(i.mm_10min ?? 0)} מ״מ ב-10 דק׳` : '');
  const st = s.src_stats;
  if (st) {
    const pct = v => v == null ? '-' : Math.round(v * 100) + '%';
    if (st.ims) h += `<li><span class="${st.ims.ok > .9 ? 'ok' : 'bad'}" aria-hidden="true"></span><b>מכ״ם השירות המטאורולוגי</b><span class="v">ראשי · זמין ${esc(pct(st.ims.ok))}</span></li>`;
    if (st.rainviewer) h += `<li><span class="${st.rainviewer.ok > .9 ? 'ok' : 'bad'}" aria-hidden="true"></span><b>RainViewer</b><span class="v">גיבוי בלבד · זמין ${esc(pct(st.rainviewer.ok))}</span></li>`;
  }
  $('slist').innerHTML = h; $('srcs').hidden = !h;
}

function drawTrend(tr) {
  const pts = tr.filter(p => p.n15 != null);
  if (pts.length < 2) {
    $('trend').innerHTML = '<p class="none">אין גשם קרוב בשעתיים האחרונות. כשיתקרב גשם, יופיע כאן גרף של המרחק שלו מהגבעה.</p>';
    return;
  }
  const W = 400, H = 150, L = 34, R = 6, Tp = 8, B = 22, max = Math.ceil(Math.max(40, ...pts.map(p => p.n15)) / 20) * 20;
  const x = i => L + i / (tr.length - 1) * (W - L - R), y = v => Tp + v / max * (H - Tp - B);
  let d = '', area = '', seg = [];
  const flush = () => { if (seg.length > 1) area += `M${seg[0][0]} ${Tp}L${seg.map(p => p.join(' ')).join('L')}L${seg[seg.length - 1][0]} ${Tp}Z`; seg = []; };
  tr.forEach((p, i) => {
    if (p.n15 == null) { flush(); return; }
    const px = x(i).toFixed(1), py = y(p.n15).toFixed(1);
    d += `${seg.length ? 'L' : 'M'}${px} ${py} `; seg.push([px, py]);
  });
  flush();
  const grid = [0, max / 2, max].map(v => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text class="ax" x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`).join('');
  const tl = [0, Math.floor((tr.length - 1) / 2), tr.length - 1].map(i => `<text class="ax" x="${x(i)}" y="${H - 4}" text-anchor="middle">${esc(hm(new Date(tr[i].t)))}</text>`).join('');
  const first = pts[0], last = pts[pts.length - 1];
  const label = `מרחק הגשם הקרוב לגבעה: כעת ${Math.round(last.n15)} ק״מ, בתחילת התקופה ${Math.round(first.n15)} ק״מ (${hm(new Date(first.t))}).`;
  $('trend').innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}" style="direction:ltr">
    <defs><linearGradient id="ag" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="var(--accent)" stop-opacity=".35"/><stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>
    ${grid}${tl}<path d="${area}" fill="url(#ag)"/><path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2.5" stroke-linejoin="round"/>
    <circle cx="${x(tr.lastIndexOf(last))}" cy="${y(last.n15)}" r="4.5" fill="var(--accent)" stroke="var(--card)" stroke-width="2"/></svg>
    <div class="legend"><span><i></i>מרחק בק״מ. למעלה = קרוב לגבעה</span></div>`;
}

// ------------------------------------------------------------------ טלגרם: ההודעות כפי שנשלחו
// מסנן את ה-HTML של טלגרם: רק התגיות שטלגרם עצמו מציג, וקישורים רק ל-http(s)
const TG_TAGS = {B: 'b', STRONG: 'b', I: 'i', EM: 'i', U: 'u', INS: 'u', S: 's', STRIKE: 's', DEL: 's', CODE: 'code', PRE: 'code', BLOCKQUOTE: 'q', 'TG-SPOILER': 'span'};
function tgHtml(text, plain) {
  if (plain) return esc(text);
  const doc = new DOMParser().parseFromString(`<div>${text}</div>`, 'text/html');
  const walk = n => [...n.childNodes].map(c => {
    if (c.nodeType === 3) return esc(c.textContent);
    if (c.nodeType !== 1) return '';
    const inner = walk(c);
    if (c.tagName === 'A') {
      const h = c.getAttribute('href') || '';
      return /^https?:\/\//i.test(h) ? `<a href="${esc(h)}" target="_blank" rel="noopener">${inner}</a>` : inner;
    }
    if (c.tagName === 'BR') return '\n';
    const t = TG_TAGS[c.tagName];
    return t ? `<${t}>${inner}</${t}>` : inner;
  }).join('');
  return walk(doc.body.firstChild || doc.body);
}
const firstLine = t => (new DOMParser().parseFromString(`<div>${t}</div>`, 'text/html').body.textContent || '').trim().split('\n')[0];

let MSGS = null, msgsAt = 0;
async function loadMessages() {
  if (Date.now() - msgsAt > 50000) {
    try {
      const r = await fetch(MSG_URL + '?t=' + Date.now(), {cache: 'no-store'});
      if (r.ok) { MSGS = (await r.json()).messages || []; msgsAt = Date.now(); }
    } catch (e) {}
  }
  if (TAB === 'stats' && Stats.ok) renderChat();
  if (TAB === 'history') renderHistory();
}
const botMsgs = () => MSGS || (S && S.messages) || [];

// דיווחי הגשם שלך ושל המשפחה (מהלמידה של הבוט: סוג ושעה בלבד, בלי שמות)
function reports() {
  const u = (S && S.learning && S.learning.user) || [];
  return u.filter(x => x && x.t && (x.kind === 'rain' || x.kind === 'dry'))
    .map(x => ({t: x.t, type: 'report', kind: x.kind, family: x.src === 'family'}));
}

const PHOTO_IC = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><circle cx="12" cy="12" r="3.5"/><path d="M8 5l1.5-2h5L16 5"/></svg>';
function bubble(m) {
  const d = new Date(m.t);
  if (m.type === 'report') {
    const txt = m.family ? '☔ יורד גשם (כפתור המשפחה)' : m.kind === 'rain' ? 'גשם' : 'יבש';
    return `<div class="msg ${m.family ? 'fam' : 'me'}"><span class="who">${m.family ? 'משפחה' : 'אתה'}</span>${esc(txt)}<time datetime="${esc(m.t)}">${bdi(hm(d))}</time></div>`;
  }
  const quote = m.kind === 'update' ? '<span class="reply">עדכון להתראה הקודמת</span>' : '';
  const photo = m.photo ? `<span class="photo">${PHOTO_IC}תמונת מכ״ם</span>` : '';
  return `<div class="msg">${photo}${quote}${tgHtml(m.text, m.kind === 'reply')}<time datetime="${esc(m.t)}">${bdi(hm(d))}</time></div>`;
}

function renderChat() {
  const bm = botMsgs(), rep = reports();
  const since = bm.length ? Date.parse(bm[0].t) - 6 * 3600e3 : Date.now() - 3 * 864e5;
  const all = bm.map(m => ({...m, type: 'bot'})).concat(rep.filter(r => Date.parse(r.t) >= since))
    .sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
  const box = $('chat'), atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  let h = '', cur = null;
  if (!bm.length) h += '<p class="chat-note">ההודעות של הבוט יופיעו כאן החל מההתראה הבאה. הבוט מתחיל לשמור את הטקסט שלהן מגרסה 4.1.</p>';
  all.forEach(m => {
    const k = dayKey(new Date(m.t));
    if (k !== cur) { h += `<div class="chat-day">${esc(dayName(new Date(m.t)))}</div>`; cur = k; }
    h += bubble(m);
  });
  const key = h.length + '|' + all.length;
  if (box.dataset.key !== key) {
    box.innerHTML = h; box.dataset.key = key;
    if (atBottom || !box.dataset.seen) { box.scrollTop = box.scrollHeight; box.dataset.seen = 1; }
  }
  const last = bm[bm.length - 1];
  $('tgSub').textContent = last ? `הודעה אחרונה ${ago(Math.round((Date.now() - Date.parse(last.t)) / 60000))}` : 'עוד אין הודעות שמורות';
}


// ------------------------------------------------------------------ היסטוריית התראות (בלי נתוני איחור)
let HF = store.get('histFilter', 'all');
function renderHistory() {
  const seg = $('histSeg');
  seg.innerHTML = [['all', 'הכל'], ['alerts', 'התראות'], ['reports', 'דיווחי גשם']]
    .map(([k, l]) => `<button type="button" data-f="${k}" aria-pressed="${HF === k}">${l}</button>`).join('');
  seg.onclick = e => { const b = e.target.closest('button'); if (!b) return; HF = b.dataset.f; store.set('histFilter', HF); renderHistory(); };
  const bm = botMsgs().filter(m => m.kind !== 'reply');
  const used = new Set();
  const items = [];
  ((S && S.alerts) || []).forEach(a => {
    const ta = Date.parse(a.t);
    let best = -1, bd = 180e3;
    bm.forEach((m, i) => { const dd = Math.abs(Date.parse(m.t) - ta); if (!used.has(i) && m.kind === 'alert' && dd <= bd) { bd = dd; best = i; } });
    if (best >= 0) used.add(best);
    items.push({t: a.t, type: 'alert', stage: a.stage, src: a.src, eta: a.eta, text: best >= 0 ? bm[best].text : null});
  });
  bm.forEach((m, i) => { if (!used.has(i)) items.push({t: m.t, type: 'msg', kind: m.kind, text: m.text}); });
  reports().forEach(r => items.push(r));
  const show = items.filter(x => HF === 'all' || (HF === 'alerts' ? x.type !== 'report' : x.type === 'report'))
    .sort((a, b) => Date.parse(b.t) - Date.parse(a.t));
  if (!show.length) { $('hist').innerHTML = '<p class="none">אין עדיין רשומות.</p>'; return; }
  const byDay = new Map();
  show.forEach(x => { const k = dayKey(new Date(x.t)); if (!byDay.has(k)) byDay.set(k, []); byDay.get(k).push(x); });
  let h = '';
  byDay.forEach(list => {
    const d = new Date(list[0].t), na = list.filter(x => x.type !== 'report').length, nr = list.length - na;
    h += `<h3 class="hday">${esc(dayName(d))} <span>${[na ? na + ' הודעות והתראות' : '', nr ? nr + ' דיווחים' : ''].filter(Boolean).join(' · ')}</span></h3><ul class="tl">`;
    list.forEach(x => {
      const t = bdi(hm(new Date(x.t)));
      if (x.type === 'report') {
        h += `<li><time>${t}</time><span class="pin ${x.kind}" aria-hidden="true"></span><div class="body"><span class="badge ${x.kind}">${x.kind === 'rain' ? 'התחיל לרדת' : 'יבש'}</span>${x.family ? 'דיווח של המשפחה' : 'הדיווח שלך'}</div></li>`;
      } else if (x.type === 'alert') {
        const st = SHORT[x.stage] ? x.stage : '';
        const eta = Array.isArray(x.eta) && x.stage !== 'now' ? ` · לפי המכ״ם בעוד ${bdi(x.eta[0] + '–' + x.eta[1])} דק׳` : '';
        h += `<li><time>${t}</time><span class="pin ${st}" aria-hidden="true"></span><div class="body"><span class="badge ${st}">${esc(SHORT[x.stage] || x.stage)}</span>${x.src === 'cell' ? 'תא גשם מקומי' : 'מערכת גשם מהים'}${eta}` +
          (x.text ? `<details><summary>ההודעה בטלגרם</summary><p>${tgHtml(x.text)}</p></details>` : '') + '</div></li>';
      } else {
        h += `<li><time>${t}</time><span class="pin msg" aria-hidden="true"></span><div class="body">${x.kind === 'update' ? '<span class="badge">עדכון</span>' : ''}${esc(firstLine(x.text))}` +
          `<details><summary>ההודעה המלאה</summary><p>${tgHtml(x.text)}</p></details></div></li>`;
      }
    });
    h += '</ul>';
  });
  if (!MSGS || !MSGS.length) h += '<p class="fc-note">התראות ישנות מופיעות לפי מה שהבוט שמר (15 האחרונות). מגרסה 4.1 נשמר גם הטקסט המלא של כל הודעה.</p>';
  $('hist').innerHTML = h;
}

// ------------------------------------------------------------------ תחזית (Open-Meteo, ישירות מהדפדפן)
const WX = {
  sun: '<svg viewBox="0 0 48 48"><circle cx="24" cy="24" r="9" fill="#fbbf24"/><g stroke="#fbbf24" stroke-width="3" stroke-linecap="round"><path d="M24 5v5M24 38v5M5 24h5M38 24h5M10.6 10.6l3.5 3.5M33.9 33.9l3.5 3.5M10.6 37.4l3.5-3.5M33.9 14.1l3.5-3.5"/></g></svg>',
  moon: '<svg viewBox="0 0 48 48"><path d="M30 8a16 16 0 1 0 10 26A14 14 0 0 1 30 8z" fill="#cbd5e1"/></svg>',
  part: '<svg viewBox="0 0 48 48"><circle cx="18" cy="17" r="7.5" fill="#fbbf24"/><g stroke="#fbbf24" stroke-width="2.6" stroke-linecap="round"><path d="M18 3.5v3.5M4.5 17H8M8.5 7.5l2.4 2.4M27.5 7.5l-2.4 2.4"/></g><path d="M15 38a8 8 0 0 1 1.3-15.9A10 10 0 0 1 35 24a7 7 0 0 1-1 14z" fill="#e2e8f0" stroke="#94a3b8" stroke-width="1.5"/></svg>',
  cloud: '<svg viewBox="0 0 48 48"><path d="M13 37a9 9 0 0 1 1.5-17.9A11.5 11.5 0 0 1 36 21.5 7.8 7.8 0 0 1 35 37z" fill="#cbd5e1" stroke="#94a3b8" stroke-width="1.5"/></svg>',
  fog: '<svg viewBox="0 0 48 48"><path d="M13 30a8 8 0 0 1 1.3-15.9A10 10 0 0 1 33 16a7 7 0 0 1-1 14z" fill="#cbd5e1"/><g stroke="#94a3b8" stroke-width="3" stroke-linecap="round"><path d="M8 35h32M12 41h24"/></g></svg>',
  drizzle: '<svg viewBox="0 0 48 48"><path d="M13 31a8.5 8.5 0 0 1 1.4-16.9A11 11 0 0 1 35 16a7.5 7.5 0 0 1-1 15z" fill="#cbd5e1" stroke="#94a3b8" stroke-width="1.5"/><g fill="#3b82f6"><circle cx="17" cy="38" r="1.8"/><circle cx="25" cy="41" r="1.8"/><circle cx="32" cy="37" r="1.8"/></g></svg>',
  rain: '<svg viewBox="0 0 48 48"><path d="M13 29a8.5 8.5 0 0 1 1.4-16.9A11 11 0 0 1 35 14a7.5 7.5 0 0 1-1 15z" fill="#94a3b8"/><g stroke="#2563eb" stroke-width="3" stroke-linecap="round"><path d="M17 34l-2 5M25 34l-2 5M33 34l-2 5"/></g></svg>',
  heavy: '<svg viewBox="0 0 48 48"><path d="M13 27a8.5 8.5 0 0 1 1.4-16.9A11 11 0 0 1 35 12a7.5 7.5 0 0 1-1 15z" fill="#64748b"/><g stroke="#1d4ed8" stroke-width="3" stroke-linecap="round"><path d="M15 31l-3 7M22 31l-3 7M29 31l-3 7M36 31l-3 7M18 40l-1.5 4M26 40l-1.5 4M33 40l-1.5 4"/></g></svg>',
  storm: '<svg viewBox="0 0 48 48"><path d="M13 27a8.5 8.5 0 0 1 1.4-16.9A11 11 0 0 1 35 12a7.5 7.5 0 0 1-1 15z" fill="#475569"/><path d="M25 26l-6 10h5l-3 9 9-12h-5l3-7z" fill="#facc15"/><g stroke="#2563eb" stroke-width="3" stroke-linecap="round"><path d="M14 31l-2 5M36 31l-2 5"/></g></svg>',
  snow: '<svg viewBox="0 0 48 48"><path d="M13 29a8.5 8.5 0 0 1 1.4-16.9A11 11 0 0 1 35 14a7.5 7.5 0 0 1-1 15z" fill="#cbd5e1"/><g fill="#93c5fd"><circle cx="17" cy="36" r="2.3"/><circle cx="25" cy="40" r="2.3"/><circle cx="33" cy="36" r="2.3"/></g></svg>'
};
function wx(code, day = 1) {
  const c = +code;
  if (c === 0 || c === 1) return [day ? WX.sun : WX.moon, c === 0 ? 'בהיר' : 'בהיר בעיקר'];
  if (c === 2) return [WX.part, 'מעונן חלקית'];
  if (c === 3) return [WX.cloud, 'מעונן'];
  if (c === 45 || c === 48) return [WX.fog, 'ערפל'];
  if (c >= 51 && c <= 57) return [WX.drizzle, 'טפטוף'];
  if (c === 61 || c === 80) return [WX.rain, 'גשם קל'];
  if (c === 63 || c === 81 || c === 66) return [WX.rain, 'גשם'];
  if (c === 65 || c === 82 || c === 67) return [WX.heavy, 'גשם חזק'];
  if (c >= 71 && c <= 77 || c === 85 || c === 86) return [WX.snow, 'שלג'];
  if (c >= 95) return [WX.storm, 'סופת רעמים'];
  return [WX.cloud, ''];
}
const MODELS = [['best_match', 'משולב'], ['ecmwf_ifs025', 'ECMWF'], ['gfs_seamless', 'GFS'], ['icon_seamless', 'ICON'], ['compare', 'השוואה']];
const MODEL_NOTE = {
  best_match: 'משולב: Open-Meteo בוחר לכל שעה את המודל המדויק ביותר לאזור.',
  ecmwf_ifs025: 'ECMWF: המודל האירופי, בדרך כלל החזק ביותר לימים 3 עד 7.',
  gfs_seamless: 'GFS: המודל האמריקאי.',
  icon_seamless: 'ICON: המודל הגרמני, ברזולוציה גבוהה לטווח קצר.',
  compare: 'השוואה: הימים לפי התחזית המשולבת, ומתחת כמות הגשם שכל מודל צופה.'
};
const FC = {
  loc: store.get('fcLoc', HOME), model: store.get('fcModel', 'best_match'), days: store.get('fcDays', 5),
  cache: new Map(), open: null
};
async function omFetch(loc, model, days) {
  const key = [loc.lat, loc.lon, model, days].join('|'), hit = FC.cache.get(key);
  if (hit && Date.now() - hit.at < 15 * 60e3) return hit.data;
  const p = new URLSearchParams({
    latitude: loc.lat, longitude: loc.lon, timezone: TZ, forecast_days: days,
    daily: 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,wind_speed_10m_max,precipitation_hours',
    hourly: 'temperature_2m,precipitation_probability,precipitation,weather_code,is_day',
    current: 'temperature_2m,weather_code,is_day,relative_humidity_2m,wind_speed_10m'
  });
  if (model !== 'best_match') p.set('models', model);
  const r = await fetch('https://api.open-meteo.com/v1/forecast?' + p);
  if (!r.ok) throw new Error('forecast ' + r.status);
  const data = await r.json();
  FC.cache.set(key, {at: Date.now(), data});
  return data;
}
async function omCompare(loc, days) {
  const key = [loc.lat, loc.lon, 'cmp', days].join('|'), hit = FC.cache.get(key);
  if (hit && Date.now() - hit.at < 15 * 60e3) return hit.data;
  const p = new URLSearchParams({latitude: loc.lat, longitude: loc.lon, timezone: TZ, forecast_days: days,
    daily: 'precipitation_sum', models: 'ecmwf_ifs025,gfs_seamless,icon_seamless'});
  const r = await fetch('https://api.open-meteo.com/v1/forecast?' + p);
  if (!r.ok) throw new Error('compare ' + r.status);
  const data = await r.json();
  FC.cache.set(key, {at: Date.now(), data});
  return data;
}
const dayLabel = iso => {
  const d = new Date(iso + 'T12:00:00'), k = iso, today = dayKey(new Date()), tm = dayKey(new Date(Date.now() + 864e5));
  return [k === today ? 'היום' : k === tm ? 'מחר' : new Intl.DateTimeFormat('he-IL', {weekday: 'long'}).format(d).replace(/^יום /, ''),
          new Intl.DateTimeFormat('he-IL', {day: 'numeric', month: 'numeric'}).format(d)];
};
const num = (v, dg = 0) => v == null || !isFinite(v) ? '-' : (+v).toFixed(dg);
const mm = v => v == null ? '-' : v < 0.05 ? '0' : v < 10 ? (+v).toFixed(1) : Math.round(v);

function hoursHtml(h, from, to) {
  let out = '';
  for (let i = from; i < to && i < h.time.length; i++) {
    const p = h.precipitation_probability ? h.precipitation_probability[i] : null, r = h.precipitation ? h.precipitation[i] : null;
    const [ic, lbl] = wx(h.weather_code[i], h.is_day ? h.is_day[i] : 1);
    const wet = (r != null && r >= 0.1) || (p != null && p >= 50);
    out += `<div class="h${wet ? ' rain' : ''}"><span>${esc(h.time[i].slice(11, 16))}</span><span aria-hidden="true">${ic}</span><span class="sr">${esc(lbl)}</span>` +
      `<b>${num(h.temperature_2m[i])}°</b><span class="p">${p == null ? (r ? mm(r) + ' מ״מ' : '&nbsp;') : p + '%'}</span></div>`;
  }
  return out;
}

const Forecast = {
  inited: false,
  init() {
    if (this.inited) return; this.inited = true;
    const seg = (el, opts, cur, cb) => {
      el.innerHTML = opts.map(([k, l]) => `<button type="button" data-k="${k}" aria-pressed="${String(k) === String(cur)}">${l}</button>`).join('');
      el.onclick = e => { const b = e.target.closest('button'); if (!b) return; el.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', x === b)); cb(b.dataset.k); };
    };
    seg($('modelSeg'), MODELS, FC.model, k => { FC.model = k; store.set('fcModel', k); this.render(); });
    seg($('daysSeg'), [[3, '3'], [5, '5'], [7, '7']], FC.days, k => { FC.days = +k; store.set('fcDays', +k); this.render(); });
    $('locBtn').onclick = () => { const open = $('locPanel').hidden; $('locPanel').hidden = !open; $('locBtn').setAttribute('aria-expanded', open); if (open) $('locQ').focus(); };
    const setLoc = loc => { FC.loc = loc; store.set('fcLoc', loc); $('locPanel').hidden = true; $('locBtn').setAttribute('aria-expanded', false); $('locRes').innerHTML = ''; this.render(); };
    $('locHome').onclick = () => setLoc(HOME);
    $('locMe').onclick = () => {
      if (!navigator.geolocation) { $('locRes').innerHTML = '<li class="none">הדפדפן לא תומך במיקום.</li>'; return; }
      $('locRes').innerHTML = '<li class="none">מאתר מיקום…</li>';
      navigator.geolocation.getCurrentPosition(
        p => setLoc({name: 'המיקום שלי', lat: +p.coords.latitude.toFixed(3), lon: +p.coords.longitude.toFixed(3)}),
        () => { $('locRes').innerHTML = '<li class="none">לא התקבלה הרשאה למיקום.</li>'; }, {timeout: 10000});
    };
    $('locForm').onsubmit = async e => {
      e.preventDefault();
      const q = $('locQ').value.trim(); if (!q) return;
      $('locRes').innerHTML = '<li class="none">מחפש…</li>';
      try {
        const r = await (await fetch('https://geocoding-api.open-meteo.com/v1/search?' + new URLSearchParams({name: q, count: 6, language: 'he'}))).json();
        const res = r.results || [];
        $('locRes').innerHTML = res.length ? res.map((x, i) => `<li><button type="button" data-i="${i}">${esc(x.name)} <small>${esc([x.admin1, x.country].filter(Boolean).join(', '))}</small></button></li>`).join('')
          : '<li class="none">לא נמצא מקום בשם הזה.</li>';
        $('locRes').onclick = ev => { const b = ev.target.closest('button[data-i]'); if (b) { const x = res[+b.dataset.i]; setLoc({name: x.name, lat: x.latitude, lon: x.longitude}); } };
      } catch (err) { $('locRes').innerHTML = '<li class="none">החיפוש נכשל. נסה שוב.</li>'; }
    };
  },
  show() { this.init(); this.render(); },
  async render() {
    $('locName').textContent = FC.loc.name;
    $('fcDaysLbl').textContent = `ל-${FC.days} ימים`;
    const model = FC.model === 'compare' ? 'best_match' : FC.model;
    let d;
    try { d = await omFetch(FC.loc, model, FC.days); } catch (e) {
      $('days').innerHTML = '<p class="none">התחזית לא נטענה כרגע. ננסה שוב בעוד רגע.</p>'; setTimeout(() => TAB === 'forecast' && this.render(), 30000); return;
    }
    const dl = d.daily, h = d.hourly;
    $('days').innerHTML = dl.time.map((iso, i) => {
      const [n1, n2] = dayLabel(iso), [ic, lbl] = wx(dl.weather_code[i]);
      const p = dl.precipitation_probability_max ? dl.precipitation_probability_max[i] : null, r = dl.precipitation_sum[i];
      const pct = p != null ? p : Math.min(100, (r || 0) * 10);
      const open = FC.open === iso;
      return `<div class="day" data-open="${open}"><button type="button" data-d="${iso}" aria-expanded="${open}" aria-controls="dd-${iso}">
        <span class="dn"><b>${esc(n1)}</b><small>${esc(n2)}</small></span>
        <span class="ic" aria-hidden="true">${ic}</span>
        <span class="tmp"><b>${num(dl.temperature_2m_max[i])}°</b> <span>/ ${num(dl.temperature_2m_min[i])}°</span><small>${esc(lbl)}</small></span>
        <span class="rainbar"><span>${p != null ? `<b>${p}%</b> סיכוי · ` : ''}${mm(r)} מ״מ${dl.wind_speed_10m_max ? ` · רוח ${num(dl.wind_speed_10m_max[i])} קמ״ש` : ''}</span><span class="track"><span class="fill" style="width:${pct}%"></span></span></span>
        <svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg>
      </button><div class="detail" id="dd-${iso}" ${open ? '' : 'hidden'}><div class="hours">${open ? hoursHtml(h, iso === dayKey(new Date()) ? Math.max(i * 24, nowHourIdx(h)) : i * 24, i * 24 + 24) : ''}</div></div></div>`;
    }).join('');
    $('days').onclick = e => {
      const b = e.target.closest('button[data-d]'); if (!b) return;
      FC.open = FC.open === b.dataset.d ? null : b.dataset.d; this.render();
    };
    $('fcNote').innerHTML = `${esc(MODEL_NOTE[FC.model] || '')} תחזית: <a href="https://open-meteo.com" lang="en">Open-Meteo</a>. הבחירות נשמרות במכשיר הזה. התחזית לא משפיעה על ההתראות של הבוט.`;
    if (FC.model === 'compare') {
      try {
        const c = await omCompare(FC.loc, FC.days), cd = c.daily;
        const ms = [['ecmwf_ifs025', 'ECMWF'], ['gfs_seamless', 'GFS'], ['icon_seamless', 'ICON']];
        $('cmp').innerHTML = `<thead><tr><th scope="col">יום</th>${ms.map(m => `<th scope="col">${m[1]}</th>`).join('')}</tr></thead><tbody>` +
          cd.time.map((iso, i) => {
            const vals = ms.map(m => (cd['precipitation_sum_' + m[0]] || [])[i]), mx = Math.max(...vals.map(v => v || 0));
            return `<tr><td>${esc(dayLabel(iso).join(' '))}</td>${vals.map(v => `<td class="${mx > 0.2 && v === mx ? 'hi' : ''}">${mm(v)}</td>`).join('')}</tr>`;
          }).join('') + '</tbody>';
        $('cmpWrap').hidden = false;
      } catch (e) { $('cmpWrap').hidden = true; }
    } else $('cmpWrap').hidden = true;
  }
};

function nowHourIdx(h) {
  const k = new Intl.DateTimeFormat('sv-SE', {timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', hour12: false}).format(new Date()).replace(' ', 'T').slice(0, 13);
  const i = h.time.findIndex(t => t.slice(0, 13) === k);
  return i < 0 ? 0 : i;
}

// תצוגה מקדימה בעמוד הראשי: טמפרטורה עכשיו ו-12 השעות הקרובות, תמיד לגבעת שמואל
async function loadNextHours() {
  try {
    const d = await omFetch(HOME, 'best_match', 2), h = d.hourly;
    const i0 = nowHourIdx(h);
    $('nextHours').innerHTML = hoursHtml(h, i0, i0 + 12);
    $('nextLoc').textContent = 'גבעת שמואל';
    const c = d.current;
    if (c) {
      const [ic, lbl] = wx(c.weather_code, c.is_day);
      $('wxNow').innerHTML = `<span aria-hidden="true">${ic}</span><span><b>${num(c.temperature_2m)}°</b> ${esc(lbl)}</span>`;
    }
  } catch (e) {
    $('nextHours').innerHTML = '<p class="none">התחזית לא נטענה כרגע.</p>';
  }
}

// ------------------------------------------------------------------ סטטיסטיקה: דיוק ואיחורים (נעול)
// זה מסך נעילה בלבד, לא אבטחה: האתר סטטי והנתונים עצמם ציבוריים בריפו. בקוד נשמר רק גיבוב של הקוד
const PIN_HASH = '6e28014c979610ea2f7a5c47094f9ac6475a5e8c88e8bd830807d02cd2640d56';
async function sha256(t) {
  const data = new TextEncoder().encode(t);
  if (window.crypto && crypto.subtle) {
    const b = await crypto.subtle.digest('SHA-256', data);
    return [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');
  }
  return sha256js(data);   // דפדפן בלי crypto.subtle (למשל http): מימוש קצר
}
function sha256js(bytes) {
  const K = [], H = [], isP = n => { for (let i = 2; i * i <= n; i++) if (n % i === 0) return false; return true; };
  const frac = x => ((x - Math.floor(x)) * 2 ** 32) >>> 0;
  for (let n = 2, c = 0; c < 64; n++) if (isP(n)) { if (c < 8) H[c] = frac(Math.sqrt(n)); K[c++] = frac(Math.cbrt(n)); }
  const l = bytes.length, words = new Uint32Array(((l + 9 + 63) >> 6) << 4);
  bytes.forEach((b, i) => { words[i >> 2] |= b << (24 - (i % 4) * 8); });
  words[l >> 2] |= 0x80 << (24 - (l % 4) * 8);
  words[words.length - 1] = l * 8;
  const r = (x, n) => (x >>> n) | (x << (32 - n)), w = new Uint32Array(64);
  for (let o = 0; o < words.length; o += 16) {
    for (let i = 0; i < 64; i++) w[i] = i < 16 ? words[o + i] : (r(w[i - 2], 17) ^ r(w[i - 2], 19) ^ (w[i - 2] >>> 10)) + w[i - 7] + (r(w[i - 15], 7) ^ r(w[i - 15], 18) ^ (w[i - 15] >>> 3)) + w[i - 16];
    let [a, b, c, d, e, f, g, h] = H;
    for (let i = 0; i < 64; i++) {
      const t1 = (h + (r(e, 6) ^ r(e, 11) ^ r(e, 25)) + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
      const t2 = ((r(a, 2) ^ r(a, 13) ^ r(a, 22)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
      [h, g, f, e, d, c, b, a] = [g, f, e, (d + t1) >>> 0, c, b, a, (t1 + t2) >>> 0];
    }
    [a, b, c, d, e, f, g, h].forEach((v, i) => { H[i] = (H[i] + v) >>> 0; });
  }
  return H.map(x => x.toString(16).padStart(8, '0')).join('');
}
const Stats = {
  ok: (() => { try { return sessionStorage.getItem('statsOk') === '1'; } catch (e) { return false; } })(),
  show() {
    $('lock').hidden = this.ok; $('privArea').hidden = !this.ok;
    const pane = store.get('privPane', 'stats');
    $('stats').hidden = pane !== 'stats'; $('tgPanel').hidden = pane !== 'tg'; $('learnPanel').hidden = pane !== 'learn';
    $('privSeg').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', b.dataset.p === pane));
    $('privSeg').onclick = e => { const b = e.target.closest('button'); if (!b) return; store.set('privPane', b.dataset.p); this.show(); };
    if (this.ok && pane === 'tg') loadMessages();
    if (this.ok && pane === 'learn') Learned.render();
    if (!this.ok) {
      $('lockForm').onsubmit = async e => {
        e.preventDefault();
        let good = false;
        try { good = await sha256('rain-alert-stats:' + $('pin').value.trim()) === PIN_HASH; } catch (err) {}
        if (!good) { $('pinErr').textContent = 'קוד שגוי'; $('pin').select(); return; }
        this.ok = true; try { sessionStorage.setItem('statsOk', '1'); } catch (err) {}
        $('pinErr').textContent = ''; this.show();
      };
      return;
    }
    if (S) this.render(S);
  },
  async season() {
    if (!this.seed) try { this.seed = await (await fetch('season.json')).json(); } catch (e) { this.seed = null; }
    return this.seed;
  },
  async render(s) {
    // 5.0: המדד הרשמי. הגלים עד 26.12 ב-season.json, ומאז מה שהבוט צובר ב-status.season
    const seed = await this.season() || {eras: [], cards: []}, now = s.season || {cards: [], waves: 0};
    const cards = seed.cards.concat((now.cards || []).map(c => ({...c, v: '5.0'}))).sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
    const warned = cards.filter(c => c.lead != null), errs = cards.filter(c => c.err2 != null);
    const sum = k => seed.eras.reduce((n, e) => n + e[k], 0) + (now[{wrong_cancels: 'wrong'}[k] || k] || 0);
    const total = (seed.eras.reduce((n, e) => n + e.waves, 0) + (now.waves || 0)) || cards.length;
    const md = (list, k) => median(list.map(c => c[k] == null ? null : Math.abs(c[k])));
    const kpi = (v, l) => `<div class="kpi"><b>${bdi(v)}</b><span>${esc(l)}</span></div>`;
    const mins = v => v == null ? '-' : v + ' דק׳';
    let h = `<section class="card"><h2>דיוק ואיחורים <span class="sub">${total} גלי גשם מאז 29.11</span><button class="btn ghost" type="button" id="lockAgain" style="margin-inline-start:auto;font-size:.8rem;padding:5px 11px">נעל</button></h2><div class="kpis">` +
      kpi(`${warned.length}/${cards.length}`, 'גלים עם התראה מראש') +
      kpi(mins(md(warned, 'lead')), 'זמן התראה מראש (חציון)') +
      kpi('±' + mins(md(errs, 'err2')), 'טעות השעה בהודעה האחרונה (חציון)') +
      kpi('±' + mins(md(cards, 'err1')), 'טעות השעה בהודעה הראשונה (חציון)') +
      kpi(errs.length ? Math.round(errs.filter(c => Math.abs(c.err2) <= 10).length / errs.length * 100) + '%' : '-', 'מהגלים בטעות של עד 10 דק׳') +
      kpi(`${sum('false')}/${sum('alerts')}`, 'התראות שווא') +
      kpi(sum('repeats'), 'הודעות ״יורד גשם״ כפולות') +
      kpi(sum('wrong_cancels'), 'ביטולים שגויים') + '</div></section>';
    const live = {v: '5.0', waves: now.waves || 0, warned: (now.cards || []).filter(c => c.lead != null).length, lead_med: md(now.cards || [], 'lead'), err1_med: md(now.cards || [], 'err1'),
      err2_med: md(now.cards || [], 'err2'), alerts: now.alerts || 0, false: now.false || 0, repeats: now.repeats || 0, wrong_cancels: now.wrong || 0};
    h += `<section class="card"><h2>השוואה בין גרסאות</h2><div class="tablewrap"><table class="acc"><caption class="sr">לכל גרסה: כמה גלים הוזהרו, זמן מראש, טעות, ושגיאות</caption>
      <thead><tr><th scope="col">גרסה</th><th scope="col">הוזהרו</th><th scope="col">מראש</th><th scope="col">טעות ראשונה</th><th scope="col">טעות אחרונה</th><th scope="col">שווא</th><th scope="col">כפילויות</th><th scope="col">ביטולים שגויים</th></tr></thead><tbody>` +
      seed.eras.concat(live).reverse().map(e => `<tr><td>${bdi(e.v)}</td>` + (e.waves || e.alerts ? `<td>${bdi(e.warned + '/' + e.waves)}</td><td>${esc(mins(e.lead_med))}</td><td>${esc(mins(e.err1_med))}</td><td>${esc(mins(e.err2_med))}</td><td>${bdi(e.false + '/' + e.alerts)}</td><td>${esc(e.repeats)}</td><td>${esc(e.wrong_cancels)}</td>`
        : '<td colspan="7">עוד לא ירד גשם מאז העדכון</td>') + '</tr>').join('') + '</tbody></table></div></section>';
    const recent = cards.slice(-30);
    h += `<section class="card"><h2>טעות בזמן ההגעה לפי גל <span class="sub">30 האחרונים. מעל הקו: הגשם הגיע מאוחר מהנאמר. מתחת: מוקדם</span></h2><div class="chart">${errChart(recent.filter(c => c.err2 != null))}</div></section>`;
    h += `<section class="card"><h2>כמה זמן מראש הגיעה ההתראה <span class="sub">30 הגלים האחרונים</span></h2><div class="chart">${leadChart(recent)}</div></section>`;
    const cls = e => e == null ? '' : Math.abs(e) <= 7 ? 'good' : Math.abs(e) <= 15 ? 'mid' : 'bad';
    const said = e => e == null ? '-' : Math.abs(e) < 1 ? 'בזמן' : `${Math.abs(e)} דק׳ ${e > 0 ? 'מאוחר מהנאמר' : 'מוקדם מהנאמר'}`;
    h += `<section class="card"><h2>כל הגלים</h2><div class="tablewrap"><table class="acc"><caption class="sr">לכל גל: מתי התחיל, כמה זמן מראש נשלחה התראה, וכמה טעה זמן ההגעה</caption>
      <thead><tr><th scope="col">התחלת הגשם</th><th scope="col">התראה מראש</th><th scope="col">טעות בהודעה האחרונה</th><th scope="col">גרסה</th><th scope="col">נמדד לפי</th></tr></thead><tbody>` +
      cards.slice().reverse().map(c => {
        const d = new Date(c.t);
        return `<tr><td>${esc(dayName(d))} ${bdi(hm(d))}</td><td>${c.lead == null ? 'בלי התראה' : bdi(c.lead + ' דק׳')}</td><td class="${cls(c.err2)}">${esc(said(c.err2))}</td><td>${bdi(c.v)}</td><td>${c.by === 'user' ? 'דיווח' : 'מכ״ם 2.5 ק״מ'}</td></tr>`;
      }).join('') + '</tbody></table></div></section>';
    const st = s.src_stats || {}, L = s.learning || {}, u = L.user || [], ap = L.applied || {}, th = L.thr || {};
    const kv = list => `<dl class="kv">${list.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${bdi(v)}</dd></div>`).join('')}</dl>`;
    const scale = a => a ? ['s', 'm', 'l'].map(k => '×' + (+a[k]).toFixed(2)).join(' · ') : '-';
    h += `<section class="card"><h2>איחור הנתונים והלמידה</h2>` + kv([
      ['מכ״ם השירות: מגיע אחרי המדידה', st.ims && st.ims.lag != null ? '~' + Math.round(st.ims.lag) + ' דק׳' : '-'],
      ['מכ״ם השירות: עונה', st.ims && st.ims.ok != null ? Math.round(st.ims.ok * 100) + '% מהבדיקות' : '-'],
      ['גיל תמונת המכ״ם עכשיו', s.age_min != null ? Math.round(s.age_min) + ' דק׳' : '-'],
      ['דיווחי גשם שלך / של המשפחה', ['', 'family'].map(k => u.filter(x => x.kind === 'rain' && (x.src === 'family') === !!k).length).join(' / ')],
      ['תיקון הזמן שמוחל, מערכות (עד 20, 20–45, 45+ דק׳)', scale(ap.system)],
      ['תיקון הזמן שמוחל, תאים (עד 20, 20–45, 45+ דק׳)', scale(ap.cell)],
      ['סף ״גשם באזור״ שנלמד', th.nearby_dbz != null ? Math.round(th.nearby_dbz) + ' dBZ' : '-'],
      ['סף חיזוי לנקודה שנלמד', th.solo_p != null ? Math.round(th.solo_p * 100) + '%' : '-']
    ]) + '<p class="fc-note">גל = גשם עד 2.5 ק״מ מהבית אחרי 30 דקות יבשות. התראת שווא = לא ירד גשם עד 30 דקות אחרי סוף הטווח שנאמר. זה מסך נעילה, לא הצפנה: הנתונים האלה נמצאים גם בקובץ המצב הציבורי. אין בהם שמות או מיקומים.</p></section>';
    $('stats').innerHTML = h;
    $('lockAgain').onclick = () => { this.ok = false; try { sessionStorage.removeItem('statsOk'); } catch (e) {} $('pin').value = ''; this.show(); };
  }
};
// ------------------------------------------------------------------ מה למדתי (5.1): זיכרון האירועים, הסיבות והמבחן
const WHY = {
  good: ['ההתראה והשעה היו נכונות', 'good'], untimed: ['התראה בזמן, בלי שעה מדויקת', 'good'],
  slowed: ['האט בדרך', 'mid'], stalled: ['היה קרוב והתעכב', 'mid'], faster: ['הגיע מוקדם מהנאמר', 'mid'],
  popup: ['נוצר קרוב, בלי אזהרה', 'bad'], unsent: ['החיזוי ראה, ולא נשלחה התראה', 'bad'], no_data: ['חסרו תמונות מכ״ם', 'mid'],
  passed: ['עבר ליד ולא ירד כאן', 'bad'], faded: ['נחלש לפני שהגיע', 'bad']
};
const EXAM = {
  chance: ['הסיכוי לגשם בשעה הקרובה', v => v.toFixed(3)], eta: ['זמן ההגעה', v => v.toFixed(1) + ' דק׳'],
  band: ['טווח הזמן', v => v.toFixed(1)], thr: ['הסף ל״גשם באזור״', v => v.toFixed(2)]
};
const EXAM_WAVES = 10;
const Learned = {
  async get(url) { try { const r = await fetch(url, {cache: 'no-store'}); return r.ok ? await r.json() : null; } catch (e) { return null; } },
  async render() {
    if (!this.seed) this.seed = await this.get('memory_seed.json');
    const m = await this.get(MEM_URL + '?t=' + Date.now());
    if (!this.seed && !m) { $('learnPanel').innerHTML = '<section class="card"><p class="none">הזיכרון לא נטען כרגע.</p></section>'; return; }
    const ev = ((this.seed && this.seed.events) || []).concat((m && m.events) || []);
    const waves = ev.filter(e => e.k === 'wave'), n = {};
    ev.forEach(e => { n[e.c] = (n[e.c] || 0) + 1; });
    const kpi = (v, l) => `<div class="kpi"><b>${bdi(v)}</b><span>${esc(l)}</span></div>`;
    let h = '<section class="card"><h2>הזיכרון של הבוט</h2><div class="kpis">' + kpi(waves.length, 'גלי גשם שנשמרו') +
      kpi(ev.length - waves.length, 'התראות שווא שנשמרו') + kpi(((m && m.events) || []).length, 'אירועים חדשים מאז 26.12') + '</div></section>';
    const order = Object.keys(WHY).filter(k => n[k]).sort((a, b) => n[b] - n[a]), top = Math.max(1, ...order.map(k => n[k]));
    h += '<section class="card"><h2>מה קרה בכל אירוע <span class="sub">לפי התחקיר האוטומטי</span></h2><ul class="why">' +
      order.map(k => `<li><span>${esc(WHY[k][0])}</span><i class="${WHY[k][1]}" style="width:${Math.round(n[k] / top * 100)}%"></i><b>${bdi(n[k])}</b></li>`).join('') + '</ul></section>';
    const ex = (m && m.exam) || {}, on = (m && m.on) || {}, back = (m && m.back) || {};
    const st = (k, x) => on[k] ? ['פעיל', 'good'] : back[k] && x.res === 'wait' ? ['הוחזר לאחור, נבדק מחדש', 'mid']
      : x.res === 'pass' ? ['עבר, מחכה לאישור שלך', 'good'] : x.res === 'fail' ? ['עוד לא טוב יותר, נשאר ברקע', 'mid'] : [`נבדק: ${Math.min(x.waves || 0, EXAM_WAVES)} מתוך ${EXAM_WAVES} גלים`, ''];
    h += `<section class="card"><h2>המבחן: מה שלמדתי מול מה שאני אומר היום</h2><div class="tablewrap"><table class="acc"><caption class="sr">לכל דבר שנלמד: הטעות של היום, הטעות של הנלמד, והמצב</caption>
      <thead><tr><th scope="col">מה</th><th scope="col">טעות היום</th><th scope="col">טעות הנלמד</th><th scope="col">מצב</th></tr></thead><tbody>` +
      Object.keys(EXAM).map(k => { const x = ex[k] || {res: 'wait'}, f = v => v == null ? '-' : EXAM[k][1](v), s = st(k, x);
        return `<tr><td>${esc(EXAM[k][0])}</td><td>${bdi(f(x.now))}</td><td>${bdi(f(x.new))}</td><td class="${s[1]}">${esc(s[0])}</td></tr>`; }).join('') +
      '</tbody></table></div><p class="fc-note">טעות נמוכה עדיפה. שום דבר שנלמד לא משפיע על ההתראות לפני שהוא עבר את המבחן על גלים חדשים ואישרת אותו.</p></section>';
    h += `<section class="card"><h2>יומן האירועים</h2><div class="tablewrap"><table class="acc"><caption class="sr">כל אירוע: מתי, מה קרה, כמה זמן מראש וכמה טעתה השעה הראשונה</caption>
      <thead><tr><th scope="col">מתי</th><th scope="col">מה קרה</th><th scope="col">התראה מראש</th><th scope="col">טעות בשעה הראשונה</th></tr></thead><tbody>` +
      ev.slice().sort((a, b) => Date.parse(b.t) - Date.parse(a.t)).slice(0, 80).map(e => { const d = new Date(e.t), w = WHY[e.c] || [e.c, ''];
        return `<tr><td>${esc(dayName(d))} ${bdi(hm(d))}</td><td class="${w[1]}">${e.k === 'false' ? 'שווא: ' : ''}${esc(w[0])}</td><td>${e.k === 'false' ? '-' : e.lead == null ? 'בלי התראה' : bdi(e.lead + ' דק׳')}</td><td>${e.err1 == null ? '-' : bdi(Math.abs(e.err1) + ' דק׳') + (Math.abs(e.err1) < 1 ? '' : e.err1 > 0 ? ' מאוחר' : ' מוקדם')}</td></tr>`; }).join('') +
      '</tbody></table></div></section>';
    $('learnPanel').innerHTML = h;
  }
};
function barChart(vals, labels, {signed: sg = false, unit = 'דק׳', color = 'var(--accent)', title}) {
  if (!vals.length) return '<p class="none">אין עדיין מספיק נתונים.</p>';
  const W = 420, H = 190, L = 32, R = 6, Tp = 10, B = 24;
  const mx = Math.max(10, ...vals.map(v => Math.abs(v || 0))), top = Math.ceil(mx / 10) * 10;
  const lo = sg ? -top : 0, y = v => Tp + (top - v) / (top - lo) * (H - Tp - B);
  const bw = (W - L - R) / vals.length, x = i => L + i * bw;
  const ticks = sg ? [top, top / 2, 0, -top / 2, -top] : [top, top / 2, 0];
  let g = ticks.map(t => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--line)"${t === 0 ? ' stroke-width="1.6"' : ''}/><text class="ax" x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t}</text>`).join('');
  const step = Math.ceil(vals.length / 6);
  vals.forEach((v, i) => {
    if (v == null) return;
    const c = sg ? (Math.abs(v) <= 7 ? 'var(--good)' : Math.abs(v) <= 15 ? 'var(--mid)' : 'var(--bad)') : color;
    const y0 = y(Math.max(0, v)), hgt = Math.max(1.5, Math.abs(y(v) - y(0)));
    g += `<rect x="${(x(i) + bw * .18).toFixed(1)}" y="${y0.toFixed(1)}" width="${(bw * .64).toFixed(1)}" height="${hgt.toFixed(1)}" rx="3" fill="${c}"><title>${esc(labels[i])}: ${Math.round(v)} ${unit}</title></rect>`;
    if (i % step === 0) g += `<text class="ax" x="${(x(i) + bw / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle">${esc(labels[i].split(' ')[0])}</text>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}" style="direction:ltr">${g}</svg>`;
}
const evLabel = e => { const d = new Date(e.t); return new Intl.DateTimeFormat('he-IL', {timeZone: TZ, day: 'numeric', month: 'numeric'}).format(d) + ' ' + hm(d); };
const errChart = errs => barChart(errs.map(e => e.err2), errs.map(evLabel), {signed: true, title: 'טעות בזמן ההגעה לכל גל, בדקות'});
const leadChart = ev => barChart(ev.map(e => e.lead ?? 0), ev.map(evLabel), {title: 'כמה דקות לפני הגשם נשלחה התראה, לכל גל'});

// ------------------------------------------------------------------ מכ״ם
function initMap() {
  $('play').innerHTML = PLAY;
  if (!window.L) {
    $('map').setAttribute('aria-label', 'מפת המכ״ם לא נטענה');
    $('map').innerHTML = '<p class="none" style="padding:16px">מפת המכ״ם לא נטענה. מצב ההתראה ממשיך להתעדכן.</p>';
    $('play').disabled = $('sl').disabled = true;
    return;
  }
  const map = L.map('map', {zoomControl: false, attributionControl: false, minZoom: 6, maxZoom: 11, keyboard: true}).setView(T, 9);
  L.control.zoom({position: 'topleft', zoomInTitle: 'התקרב', zoomOutTitle: 'התרחק', zoomInText: '+', zoomOutText: '−'}).addTo(map);
  // 4.1.5: מפת רקע. אפשר לנסות אחרת עם ?bm=heclean|hecolor|sat|gray|hot|street|osm בכתובת
  // heclean/hecolor: מפות וקטוריות של OpenFreeMap עם שמות בעברית (MapLibre), השמות מצוירים מעל הגשם
  const E = 'https://server.arcgisonline.com/ArcGIS/rest/services/';
  const BASEMAPS = {
    heclean: {vector: 'positron', attr: 'OpenFreeMap'},
    hecolor: {vector: 'liberty', attr: 'OpenFreeMap'},
    sat: {base: [E + 'World_Imagery/MapServer/tile/{z}/{y}/{x}'], labels: [E + 'Reference/World_Boundaries_and_Places/MapServer/tile/{z}/{y}/{x}'], attr: '© Esri', max: 19, nofilter: true},
    gray: {base: [E + 'Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}', E + 'Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}'], labels: [E + 'Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}', E + 'Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}'], attr: '© Esri', max: 16},
    hot: {base: ['https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png'], attr: 'Humanitarian OSM', max: 19},
    street: {base: [E + 'World_Street_Map/MapServer/tile/{z}/{y}/{x}'], attr: '© Esri', max: 19},
    osm: {base: ['https://tile.openstreetmap.org/{z}/{x}/{y}.png'], attr: '', max: 19}
  };
  const bmKey = (new URLSearchParams(location.search).get('bm') || '').toLowerCase();
  let BM = BASEMAPS[bmKey] || BASEMAPS[BASEMAP_DEFAULT];
  const setAttr = () => { window.BASEMAP_ATTR = ['<span lang="en">© OpenStreetMap</span>', BM.attr && `<span lang="en">${BM.attr}</span>`].filter(Boolean).join(' '); };
  setAttr();
  map.createPane('labels'); map.getPane('labels').style.zIndex = 450; map.getPane('labels').style.pointerEvents = 'none';
  const isDark = () => document.documentElement.dataset.theme ? document.documentElement.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  let baseL = null, labL = null;
  const rasterBase = () => {
    const native = BM.base.length > 1, pick = a => a[native && isDark() ? 1 : 0], cls = native || BM.nofilter ? 'basemap-native' : 'basemap';
    baseL = L.tileLayer(pick(BM.base), {maxZoom: 19, maxNativeZoom: BM.max, className: cls}).addTo(map);
    labL = BM.labels ? L.tileLayer(pick(BM.labels), {maxZoom: 19, maxNativeZoom: BM.max, pane: 'labels', className: cls}).addTo(map) : null;
    window.basemapTheme = () => { if (!native) return; baseL.setUrl(pick(BM.base)); if (labL) labL.setUrl(pick(BM.labels)); };
  };
  const loadJs = u => new Promise((ok, bad) => { const sc = document.createElement('script'); sc.src = u; sc.onload = ok; sc.onerror = bad; document.head.appendChild(sc); });
  async function vectorBase() {
    const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'vendor/maplibre-gl.css'; document.head.appendChild(css);
    await loadJs('vendor/maplibre-gl.js');
    await loadJs('vendor/leaflet-maplibre-gl.js');
    try { await maplibregl.setRTLTextPlugin(new URL('vendor/mapbox-gl-rtl-text.min.js', location.href).href, false); } catch (e) {}
    const st = await (await fetch('https://tiles.openfreemap.org/styles/' + BM.vector)).json();
    const he = ['coalesce', ['get', 'name:he'], ['get', 'name']];
    // בלי מגיני כבישים ובלי קווי גבול (גם הקו הירוק)
    // גבולות: רק גבולות בינלאומיים (boundary_2), בלי גבולות פנימיים ובלי קווים שנויים במחלוקת
    // שמות של מקומות: רק ערים, עיירות ויישובים. בלי שמות של מדינות, אזורים או שטחים (9.12)
    const okPlace = l => l['source-layer'] !== 'place' || (/(city|town|village)/.test(l.id) && !/(country|state|other|continent)/.test(l.id));
    st.layers = st.layers.filter(l => !/shield/.test(l.id) && (l['source-layer'] !== 'boundary' || l.id === 'boundary_2' || l.id === 'boundary_disputed') && okPlace(l));
    st.layers.forEach(l => { if (l.layout && l.layout['text-field']) l.layout['text-field'] = he; });
    // בלי הקו הירוק וקו עזה: אלה קטעי גבול שבצד אחד שלהם ישראל ובצד השני אין מדינה (adm0). גבולות עם מדינות שכנות נשארים
    const onlyIsr = (x, y) => ['all', ['==', ['get', x], 'ISR'], ['!', ['has', y]]];
    st.layers.forEach(l => { if (l.id === 'boundary_2') l.filter = ['all', l.filter, ['!', onlyIsr('adm0_l', 'adm0_r')], ['!', onlyIsr('adm0_r', 'adm0_l')]]; });
    // הגבול ברמת הגולן: הקו שישראל מגדירה כגבול עם סוריה (claimed_by IL), בקו רציף כמו שאר הגבולות. וגם קטע הירמוך (גבול ישראל-ירדן מתחת לגולן, שבנתונים מסומן כטענה של סוריה). קווים אחרים במחלוקת לא מוצגים
    const b2 = st.layers.find(l => l.id === 'boundary_2');
    st.layers.forEach(l => { if (l.id === 'boundary_disputed') { l.filter = ['all', ['!=', ['get', 'maritime'], 1], ['any', ['==', ['get', 'claimed_by'], 'IL'], ['all', ['==', ['get', 'claimed_by'], 'SY'], ['in', 'ישראל', ['coalesce', ['get', 'disputed_name'], '']]]]]; if (b2) l.paint = JSON.parse(JSON.stringify(b2.paint)); } });
    const sym = l => l.type === 'symbol';
    // שכבה אחת לרקע (מתחת לגשם) ושכבה שנייה רק לשמות (מעל הגשם)
    const ground = {...st, layers: st.layers.filter(l => !sym(l))}, names = {...st, layers: st.layers.filter(sym)};
    const g = L.maplibreGL({style: ground, interactive: false}).addTo(map);
    const n = L.maplibreGL({style: names, interactive: false, pane: 'labels'}).addTo(map);
    [g, n].forEach(x => x.getContainer().classList.add('basemap'));
    window.basemapTheme = () => {};
  }
  if (BM.vector) vectorBase().catch(e => { console.error(e); BM = BASEMAPS.gray; setAttr(); rasterBase(); if (S && window.radarFromStatus) { frKeyReset(); window.radarFromStatus(S); } });
  else rasterBase();
  matchMedia('(prefers-color-scheme: dark)').addEventListener && matchMedia('(prefers-color-scheme: dark)').addEventListener('change', () => window.basemapTheme && window.basemapTheme());
  [10, 20, 30].forEach(k => {
    L.circle(T, {radius: k * 1000, color: getComputedStyle(document.documentElement).getPropertyValue('--ringc').trim() || '#516a80', weight: 1.2, dashArray: '4 6', fill: false, interactive: false}).addTo(map);
    L.marker([T[0] + k / 111.195, T[1]], {interactive: false, keyboard: false, icon: L.divIcon({className: 'ring', html: '<span dir="rtl">' + k + ' ק״מ</span>', iconSize: [0, 0]})}).addTo(map);
  });
  L.marker(T, {interactive: false, keyboard: false, icon: L.divIcon({className: 'home', iconSize: [18, 18]})}).addTo(map);
  window.radarResize = () => setTimeout(() => map.invalidateSize(), 50);
  let fr = [], ly = [], ix = 0, tm = null, frKey = null, rvMode = false;
  const frKeyReset = () => { frKey = null; };
  const show = i => {
    if (!fr.length) return;
    ix = i; ly.forEach((l, j) => l.setOpacity(j === i ? (rvMode ? .8 : .85) : 0)); $('sl').value = i;
    const d = new Date(fr[i].time * 1000), t = hm(d), m = Math.max(0, Math.round((Date.now() - d) / 60000));
    $('mt').innerHTML = bdi(t);
    $('frameAge').textContent = (i === fr.length - 1 ? `נמדד ${t} · ${ago(m)}` : `${ago(m)}`) + (rvMode ? ' · RainViewer (גיבוי)' : '');
    $('sl').setAttribute('aria-valuetext', `פריים ${i + 1} מתוך ${fr.length}, שעה ${t}`);
  };
  const setLayers = (frames, layers) => {
    const keep = fr.length ? ix : null;
    ly.forEach(l => map.removeLayer(l)); fr = frames; ly = layers;
    $('sl').max = Math.max(0, fr.length - 1); show(keep === null ? fr.length - 1 : Math.min(keep, fr.length - 1));
  };
  // 4.0: המכ״ם שהבוט עצמו ניתח (מכ״ם השירות המטאורולוגי), עם זמני המדידה. RainViewer רק כשאין שכבות מהבוט
  window.radarFromStatus = s => {
    const f = s && s.frames;
    if (!f || !Array.isArray(f.list) || !f.list.length || !f.bounds) { if (!fr.length) loadRainViewer(); return; }
    const key = f.list.map(x => x.t).join(',');
    if (key === frKey) return;
    frKey = key; rvMode = false;
    const bust = '?t=' + f.list[f.list.length - 1].t;
    setLayers(f.list.map(x => ({time: x.t})),
              f.list.map(x => L.imageOverlay(STATUS_BASE + x.file + bust, f.bounds, {opacity: 0, zIndex: 5, className: 'radarimg', interactive: false}).addTo(map)));
    $('mapSrc').innerHTML = (f.src === 'rainviewer' ? 'RainViewer (גיבוי, מכ״ם השירות לא זמין)' : 'מכ״ם השירות המטאורולוגי, כפי שהבוט רואה אותו') + ' · ' + window.BASEMAP_ATTR;
  };
  async function loadRainViewer() {
    try {
      const d = await (await fetch('https://api.rainviewer.com/public/weather-maps.json', {cache: 'no-store'})).json();
      if (frKey) return;
      rvMode = true;
      setLayers(d.radar.past, d.radar.past.map(f => L.tileLayer(`${d.host}${f.path}/256/{z}/{x}/{y}/2/1_0.png`, {opacity: 0, maxNativeZoom: 7, maxZoom: 11, zIndex: 5}).addTo(map)));
      $('mapSrc').innerHTML = '<a href="https://www.rainviewer.com" lang="en">Weather data by Rain Viewer</a> (גיבוי) · ' + window.BASEMAP_ATTR;
    } catch (e) { setTimeout(() => { if (!frKey) loadRainViewer(); }, 60000); }
  }
  const setPlaying = on => {
    $('play').setAttribute('aria-pressed', on);
    $('play').setAttribute('aria-label', on ? 'עצור את ההנפשה' : 'הפעל הנפשה של פריימי המכ״ם');
    $('play').innerHTML = on ? PAUSE : PLAY;
  };
  const step = () => { show((ix + 1) % fr.length); tm = setTimeout(step, ix === fr.length - 1 ? 1800 : 650); };
  $('play').onclick = () => { if (!fr.length) return; if (tm) { clearTimeout(tm); tm = null; setPlaying(false); } else { setPlaying(true); tm = setTimeout(step, 300); } };
  $('sl').oninput = e => { if (tm) $('play').click(); show(+e.target.value); };
  if (S) window.radarFromStatus(S);
}

// ------------------------------------------------------------------ התחלה
route();
loadStatus();
// כל דקה, וכל 30 שניות כשיש התראה פעילה
setInterval(() => { if (!(S && S.stage) || Date.now() - lastLoad > 55000) loadStatus(); }, 30000);
loadNextHours();
setInterval(loadNextHours, 15 * 60000);
try { initMap(); } catch (e) { console.error(e); }
