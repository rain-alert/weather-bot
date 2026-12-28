// נתונים מלאכותיים לבדיקת האתר בדפדפן: תחזית של 10 מודלים לכמה מקומות, וכל מצבי ההתראה. הכול יחסית לשעה now
const fs = require('fs'), path = require('path');
const DOCS = path.join(__dirname, '..', '..', 'docs');
const SPARE = JSON.parse(fs.readFileSync(path.join(DOCS, 'spare.json'), 'utf8'));
const PUSH = 'BP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A8';       // מפתח מהדוגמה שבתקן
const HOUR = 3600e3, TZ = 'Asia/Jerusalem';
const day = new Intl.DateTimeFormat('en-CA', {timeZone: TZ}), clock = new Intl.DateTimeFormat('he-IL', {timeZone: TZ, hour: '2-digit', minute: '2-digit', hour12: false});

// חצות של כל יום, בשעות מאז 1970, גם כשהשעון מתחלף
function midnights(now, n) {
  let h = Math.floor(now / HOUR);
  while (clock.format(h * HOUR) !== '00:00') h--;
  const out = [h];
  while (out.length <= n) { h++; if (clock.format(h * HOUR) === '00:00') out.push(h); }
  return out;
}

// מחר 06:00 עד 18:00 גשם בכל המודלים, מחרתיים 10:00 עד 16:00 בחצי מהם, ביום שאחריו טפטוף אצל שלושה, וכל השאר יבש
function rain(m, h, t0, mid) {
  const at = t0 + h, d = mid.findIndex((x, i) => at >= x && at < mid[i + 1]), k = +clock.format(at * HOUR).slice(0, 2);
  if (d === 1 && k >= 6 && k < 18) return 60 + 25 * (m % 4);
  if (d === 2 && k >= 10 && k < 16 && m % 2) return 45;
  if (d === 3 && k === 12 && m < 3) return 15;
  return 0;
}
const CODE = i => i === 1 ? 1140 : i === 4 ? 1560 : 1250;         // התחזית הרשמית: גשום מחר, וגשם קל ביום יבש לפי כל המודלים
const PLACES = [[58, 'גבעת שמואל', 32.0769, 34.848], [84, 'תל אביב-יפו', 32.08, 34.78], [1, 'ירושלים', 31.778, 35.2], [3, 'חיפה', 32.8, 34.99], [31, 'אילת', 29.55, 34.95]];

function forecast(now, {ageH = 0.2} = {}) {
  const mid = midnights(now, 8), t0 = mid[0], made = Math.floor(now / 1000 - ageH * 3600), hours = Array.from({length: 192}, (_, h) => h);
  const long = m => m % 3 !== 1, row = (m, shift) => hours.map(h => h < 120 || long(m) ? rain(m, h + shift, t0, mid) : null);
  const files = {}, place = ([id, name]) => ({id, name, t0, made, now: Object.fromEntries(SPARE.models.map((m, i) => [m.id, row(i, 0)])), prev: Object.fromEntries(SPARE.models.map((m, i) => [m.id, row(i, 6)])),
    ims: {at: made, h0: t0, d: mid.slice(0, 8).map((x, i) => [day.format((x + 12) * HOUR), 9 + i % 3, 18, CODE(i), 3]), t: hours.map(h => 12 + h % 7), code: hours.map(() => 1250), gust: hours.map(() => 30)}});
  const Rain = require(path.join(DOCS, 'rain.js')), days = mid.slice(0, 8).map((x, i) => [day.format((x + 12) * HOUR), x - t0, mid[i + 1] - t0]);
  PLACES.forEach(p => { files[`p/${p[0]}.json`] = place(p); });
  const sum = p => days.map(([, a, b]) => { const r = Rain.ask(p.now, a, Math.min(b, 192)); return r.p == null ? null : [Math.round(r.p * 1000) / 10, r.q['0.1'], r.q['0.5'], r.q['0.9']]; });
  files['index.json'] = {v: 2, made, t0, hours: 192, days, models: SPARE.models.map(m => ({...m, km: 10, run: made - 4 * 3600})), text: {[days[1][0]]: ['גשם לפרקים מהצפון ועד המרכז.', day.format(now) + ' 17:25:04']}, ims_at: made, cal: Rain.cal,
    proof: {from: '2026-09-24', to: '2026-12-25', stations: 35, leads: [1, 2, 3], yes: [2509, 2143], maybe: [5697, 2013], no: [29486, 29172]},
    places: PLACES.map(p => [...p, sum(files[`p/${p[0]}.json`]), days.map((_, i) => [9, 18, CODE(i)]), 103])};
  files['warn.json'] = {at: made, list: [{level: 2, from: Math.floor(now / 1000) - 600, to: Math.floor(now / 1000) + 7200, text: 'אזהרה כתומה מפני הצפות במישור החוף', regions: [103]}, {level: 1, from: Math.floor(now / 1000) - 600, to: Math.floor(now / 1000) + 7200, text: 'אזהרה צהובה מפני רוחות בנגב', regions: [118]}]};
  return files;
}

// כל המצבים שהבוט יודע לפרסם (rainbot/view.py)
function states(now) {
  const iso = m => new Date(now + m * 60000).toISOString(), t = Math.floor(now / 1000) - 480, eta = (lo, mid, hi, o) => ({lo: iso(lo), mid: iso(mid), hi: iso(hi), close: false, conf: 'high', ...o});
  const pics = t => ({bounds: [[29.44687, 31.76629], [34.5319, 37.86481]], list: Array.from({length: 13}, (_, k) => ({t: t - 300 * (12 - k), file: `radar_${t - 300 * (12 - k)}.png`}))});
  const trend = (a, b) => Array.from({length: 24}, (_, i) => ({t: iso(-120 + 5 * i), n15: a == null ? null : a + (b - a) * i / 23}));
  const base = {updated: iso(-2), radar: iso(-9), radar_src: 'ims', trend: trend(null), frames: pics(t), report: 'web1', push: PUSH};
  const wet = {home_dbz: 34, intensity_trend: 'up', chance: .84, nearest15_km: 17.3, front_km: 16.8, heading: 78, speed: 42, nowcast: {dur: 45}, trend: trend(62, 17)}, told = {told_at: iso(-12), upd: iso(-2)};
  // שם: [הקובץ, הכותרת הצפויה, מילים שחייבות להופיע, מילים שאסור]
  const all = {
    quiet: [{now: {state: 'quiet'}}, 'אין התראת גשם', [], ['בעוד', 'ב-', 'סיכוי']],
    cancelled: [{nearest15_km: 30, trend: trend(12, 30), now: {state: 'quiet', told_at: iso(-50), cancelled_at: iso(-12)}}, 'אין התראת גשם', ['ההתראה בוטלה ב-'], ['בעוד']],
    ended: [{nearest15_km: 22, rain_ended_at: iso(-35), now: {state: 'quiet'}}, 'אין התראת גשם', ['הגשם הפסיק ב-'], ['בעוד']],
    watch: [{nearest15_km: 52, watch: {eta: [60, 85], front_km: 51}, now: {state: 'watch'}}, 'גשם מתקרב מרחוק', ['אם ימשיך כך: '], ['בעוד', 'סיכוי']],
    early: [{...wet, now: {state: 'early', eta: eta(22, 31, 41), ...told}}, 'גשם בדרך', ['בעוד ~31 דק׳', 'סיכוי 85%', 'עוצמה בינוני', 'משך 45 דק׳'], ['לא בטוח', 'גיבוי']],
    maybe: [{...wet, chance: .45, now: {state: 'early', eta: eta(28, 40, 58, {conf: 'low'}), ...told}}, 'ייתכן גשם', ['~40', 'הזמן עוד לא בטוח', 'סיכוי 45%'], []],
    imminent: [{...wet, front_km: 6, now: {state: 'imminent', eta: eta(6, 11, 17), ...told}}, 'הגשם כבר קרוב', ['~11'], []],
    close: [{...wet, front_km: 3, now: {state: 'imminent', eta: eta(1, 4, 8, {close: true}), ...told}}, 'הגשם כבר קרוב', ['~4', 'עלול להתחיל בכל רגע'], []],
    nearby: [{...wet, front_km: 2, now: {state: 'imminent', eta: {nearby: true}, ...told}}, 'הגשם כבר קרוב', ['בכל רגע'], ['בעוד', '~']],
    now: [{...wet, home_dbz: 41, now: {state: 'now', since: iso(-14), ...told}}, 'יורד גשם עכשיו', ['התחיל ב-', 'עוצמה חזק', 'מגמה מתחזק'], ['בעוד', 'סיכוי']],
    stalled: [{...wet, speed: 6, now: {state: 'stalled', eta: eta(20, 45, 80, {conf: 'low'}), ...told}}, 'הגשם נתקע קרוב', ['הערכה גסה', '~45'], []],
    delayed: [{...wet, chance: null, now: {state: 'delayed', told_at: iso(-70), cancelled_at: iso(-8)}}, 'הגשם מתעכב', ['ייתכן שיחלוף ליד'], ['בעוד']],
    blind: [{frames: null, radar: iso(-50), radar_down_since: iso(-46), now: {state: 'blind'}}, 'המכ״ם לא זמין', ['אי אפשר לזהות עכשיו גשם מתקרב'], ['בעוד', 'אין התראת']],
    backup: [{...wet, frames: pics(t - 1500), radar_src: 'rainviewer', now: {state: 'early', eta: eta(22, 31, 41), ...told}}, 'גשם בדרך', ['~31', 'מכ״ם גיבוי: הזמנים פחות מדויקים'], []],
    down: [{frames: null, radar_src: 'rainviewer', ims_down_since: iso(-80), now: {state: 'quiet'}}, 'אין התראת גשם', ['המכ״ם הראשי לא מתעדכן. עובדים עם מכ״ם גיבוי'], ['פחות מדויקים']],
    stale: [{updated: iso(-48), nearest15_km: 12, now: {state: 'early', eta: eta(-20, -10, 0), ...told}}, 'אין נתונים עדכניים', ['לפני 48 דק׳'], ['גשם בדרך', 'בעוד', 'סיכוי']]
  };
  return Object.fromEntries(Object.entries(all).map(([k, [x, ...rest]]) => [k, [{...base, ...x}, ...rest]]));
}
module.exports = {PUSH, forecast, states, midnights, SPARE, PLACES};
