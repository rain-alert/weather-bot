// דפי האתר האישי: מצב, היסטוריה, דיוק ולמידה, תחזית מול מציאות, פעילות ותקלות. כל דף הוא פונקציה: הנתונים -> HTML
import {esc, bdi, hm, hms, short, dayKey, dayName, ago, store, median, pctl, tgHtml, plainText, chip} from './util.js';
import {REPO} from './config.js';

export const SHORT = {early: 'בדרך', imminent: 'קרוב', now: 'עכשיו'};
const wait = t => `<div class="card"><p class="none">${t}</p></div>`;
const kpi = (v, l, cls = '') => `<div class="kpi"><b class="${cls}">${bdi(v)}</b><span>${esc(l)}</span></div>`;
const mins = v => v == null ? '-' : Math.round(v) + ' דק׳';
const pct = v => v == null ? '-' : Math.round(v * 100) + '%';
const kv = list => `<dl class="kv">${list.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${bdi(v)}</dd></div>`).join('')}</dl>`;
const table = (cap, head, rows) => `<div class="tablewrap"><table class="acc"><caption class="sr">${esc(cap)}</caption><thead><tr>${head.map(h => `<th scope="col">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`;
const at = t => hm(new Date(t));
// טבלה ארוכה: השורות הראשונות גלויות, והשאר בלחיצה
const fold = (key, rows, n, more, draw) => draw(rows.slice(0, n)) + (rows.length > n ? `<details class="older" data-o="${key}"><summary>עוד ${rows.length - n} ${more}</summary>${draw(rows.slice(n))}</details>` : '');

// ------------------------------------------------------------------ מצב
const STATE = {
  now: ['יורד עכשיו', 'יש גשם מעל הבית או ממש לידו', 'now'], imminent: ['מגיע בקרוב', 'הגשם כבר קרוב', 'imminent'], early: ['גשם בדרך', 'יש זמן להתכונן', 'early'],
  stalled: ['הגשם נתקע קרוב', 'הוא נע לאט מאוד, ולכן השעה היא רק הערכה גסה', 'early'], delayed: ['הגשם מתעכב', 'עדיין יש גשם קרוב, אבל כרגע הוא לא מתקדם ישר אלינו', 'early'],
  watch: ['שקט, זיהוי מוקדם', 'מערכת גשם גדולה מתקרבת מהים', 'quiet'], quiet: ['שקט', '', 'quiet'], blind: ['המכ״ם לא זמין', 'כרגע אי אפשר לזהות גשם מתקרב', null]
};
const ORDER = ['quiet', 'early', 'imminent', 'now'];
const DIRS = ['צפון', 'צפון-מזרח', 'מזרח', 'דרום-מזרח', 'דרום', 'דרום-מערב', 'מערב', 'צפון-מערב'];
const LVL = d => d >= 46 ? 'עז מאוד' : d >= 38 ? 'חזק' : d >= 28 ? 'בינוני' : 'קל';
const HOLD = {          // כל סיבה שהבוט כותב. הבדיקה באתר משווה את הרשימה לקוד שלו
  no_rain: 'אין גשם בדרך', low_score: 'יש גשם, אבל לא מספיק ודאי', cooldown: 'כבר נשלחה התראה על הגשם הזה', same_wave: 'אותו גל גשם, כבר נשלחה התראה', old_frame: 'תמונת המכ״ם כבר נותחה',
  same_frame: 'כבר נשלחה התראה על התמונה הזאת', stale_frame: 'תמונת המכ״ם ישנה מדי', drizzle: 'מטפטף, וכבר נאמר שמגיע גשם חזק יותר', stalled: 'הגשם נתקע קרוב, וזה כבר נאמר',
  user_rain: 'דיווחת שכבר יורד', send_failed: 'השליחה לטלגרם נכשלה', dry_run: 'ריצת ניסיון', no_chance: 'באף אחד מ-40 תרחישי התנועה הגשם לא מגיע לבית', backup_unconfirmed: 'רק מכ״ם הגיבוי ראה, מחכה לאישור'
};
const holdText = h => HOLD[h] || h || '-';
const SRC = s => s === 'ims' ? 'השירות המטאורולוגי' : s === 'rainviewer' ? 'RainViewer (גיבוי)' : s || '-';

export function state(D) {
  const s = D.status;
  if (!s) return wait('טוען את מצב הבוט…');
  const age = Math.round((Date.now() - Date.parse(s.updated)) / 60000), stale = age > 25, n = s.now || {state: 'quiet'};
  const [title, sub, step] = stale ? ['הבוט לא מעודכן', `העדכון האחרון היה ${ago(age)}. בדוק את cron-job.org ואת GitHub Actions.`, null] : STATE[n.state] || STATE.quiet;
  const f = [], e = n.eta;
  if (e && e.mid) f.push(['זמן הגעה שנאמר', at(e.mid)], ['הטווח שנאמר', `${at(e.lo)}–${at(e.hi)}`]);
  if (s.stage) f.push(['השלב בפריים האחרון', SHORT[s.stage] || s.stage]);
  if (s.score != null) f.push(['ציון ודאות (0–3)', s.score]);
  if (s.chance != null) f.push(['סיכוי מכויל', pct(s.chance)]);
  if (s.eta) f.push(['לפי המכ״ם', `${s.eta[0]}–${s.eta[1]} דק׳`]);
  if (s.nowcast) f.push(['חיזוי לנקודה', `${pct(s.nowcast.p)} · ${(s.nowcast.eta || []).join('–')} דק׳`]);
  f.push(['הגשם הקרוב ביותר', s.nearest15_km == null ? 'אין בטווח' : s.nearest15_km + ' ק״מ'], ['העוצמה עד 10 ק״מ', s.max_dbz_10km ? `${s.max_dbz_10km} dBZ (${LVL(s.max_dbz_10km)})` : 'אין']);
  if (s.speed) f.push(['מהירות', s.speed + ' קמ״ש']);
  if (s.heading != null) f.push(['מגיע מכיוון', DIRS[Math.floor(((s.heading + 180) % 360 + 22.5) % 360 / 45)]]);
  if (n.told_at) f.push(['ההתראה האחרונה', at(n.told_at) + (n.upd ? `, עודכנה ${at(n.upd)}` : '')]);
  const cur = ORDER.indexOf(step), last = D.rows[D.rows.length - 1];
  let h = fresh(D.site) + `<div class="grid now-grid"><div class="grid"><section class="card hero" data-s="${step || 'stale'}"><p class="state">${esc(title)}</p><p class="stsub">${esc(sub)}</p>` +
    (cur >= 0 ? `<ol class="steps">${['שקט', 'בדרך', 'קרוב', 'עכשיו'].map((x, i) => `<li class="${i === cur ? 'on' : cur > 0 && i > 0 && i < cur ? 'past' : ''}"${i === cur ? ' aria-current="step"' : ''}>${x}</li>`).join('')}</ol>` : '') +
    `<dl class="facts">${f.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${bdi(v)}</dd></div>`).join('')}</dl><p class="meta">נבדק ב-${bdi(at(s.updated))} (${ago(age)})${s.radar ? ` · המכ״ם נמדד ב-${bdi(at(s.radar))}` : ''}${last && !s.stage ? ` · ${esc(holdText(last.hold))}` : ''}</p><button class="btn ghost" type="button" data-report>☔ יורד אצלך? לדווח</button></section>`;
  h += `<section class="card"><h2>כמה קרוב הגשם <span class="sub">שעתיים אחרונות</span></h2>${trend(s.trend || [])}</section></div><div class="grid">`;
  h += `<section class="card"><h2>מקורות המידע</h2><ul class="slist">${sources(s, D.engine)}</ul></section>`;
  h += `<section class="card info"><h2>שלבי ההתראה</h2><dl>
    <div><dt>${chip('זיהוי מוקדם')}</dt><dd>מערכת גדולה, 45 עד 90 דקות מהבית. נשלחת רק אחרי יובש ארוך.</dd></div>
    <div><dt>${chip('בדרך', 'early')}</dt><dd>הגעה בעוד 20 עד 45 דקות.</dd></div>
    <div><dt>${chip('קרוב', 'imminent')}</dt><dd>הגעה בעוד פחות מ-20 דקות.</dd></div>
    <div><dt>${chip('עכשיו', 'now')}</dt><dd>גשם מעל הבית או עד 2.5 ק״מ ממנו.</dd></div></dl></section>${how(D.engine)}</div></div>`;
  return h;
}
// היה בראש האתר הציבורי עד 7.2: מתי הוא התעדכן, לפי הקובץ שהוא עצמו קורא
function fresh(site) {
  const m = site && site.at ? Math.max(0, Math.round((Date.now() - site.at) / 60000)) : null, on = m != null && m <= 25;
  return `<p class="fresh" data-on="${on}"><span class="dot" aria-hidden="true"></span>${!site ? 'האתר הציבורי: בודק…' : m == null ? 'האתר הציבורי: לא הצלחתי לבדוק' : `האתר הציבורי ${on ? 'מעודכן' : 'לא מעודכן'}, ${esc(ago(m))}`}</p>`;
}
const LATE = 6;                  // מנוע התחזית מתעדכן כשיש ריצה חדשה של מודל, בדרך כלל כל 1 עד 3 שעות. מעבר לזה: תקלה
const hours = e => e && e.made ? (Date.now() - e.made) / 3600e3 : null;
function sources(s, engine) {
  const src = s.sources || {}, st = s.src_stats || {};
  const li = (ok, name, v) => `<li><span class="${ok == null ? 'off' : ok ? 'ok' : 'bad'}"></span><b>${esc(name)}</b><span class="v">${v}</span></li>`;
  const r = src.radar, f = src.forecast, g = src.ims;
  let h = li(r && r.ok, 'מכ״ם שנותח עכשיו', `${esc(SRC(s.radar_src))}${r && r.age_min != null ? ` · ${esc(ago(Math.round(r.age_min)))}` : ''}`);
  if (st.ims) h += li(st.ims.ok > .9, 'מכ״ם השירות המטאורולוגי', `ראשי · ענה ב-${esc(pct(st.ims.ok))}${st.ims.lag != null ? ` · התמונה בת ~${esc(Math.round(st.ims.lag))} דק׳ בממוצע` : ''}`);
  if (st.rainviewer) h += li(st.rainviewer.ok > .9, 'RainViewer', `גיבוי · ענה ב-${esc(pct(st.rainviewer.ok))}`);
  if (f) h += li(f.ok, 'תחזית המודלים, 3 שעות', f.ok ? `${esc(f.prob)}% · ${esc(f.mm_3h ?? 0)} מ״מ` : 'לא זמינה');
  for (const [name, x] of Object.entries((g && g.gauges) || {})) h += li(g.ok, `מד גשם ${name}`, `${esc(x.mm_h)} מ״מ בשעה, עד ${esc(x.t.slice(11, 16))}`);
  if (s.ims_down_since) h += li(false, 'המכ״ם הישראלי', `לא עונה מאז ${esc(at(s.ims_down_since))}`);
  const old = hours(engine);
  h += li(old == null ? null : old < LATE, 'מנוע התחזית של האתר הציבורי', old == null ? (engine ? 'לא הצלחתי לבדוק' : 'בודק…') : `חישב ${esc(ago(Math.round(old * 60)))} · ${esc(engine.models)} מודלים${engine.ims ? ' ותחזית השירות המטאורולוגי' : ''}`);
  return h;
}
// המרחק של הגשם הקרוב ביותר מגבעת שמואל. הזמן מימין לשמאל
function trend(tr) {
  const pts = tr.map((p, i) => ({i, t: Date.parse(p.t), v: p.n15})).filter(p => p.v != null);
  if (pts.length < 2) return '<p class="none">אין גשם קרוב בשעתיים האחרונות.</p>';
  const W = innerWidth < 700 ? 340 : 480, H = innerWidth < 700 ? 200 : 230, R = W - 50, top = Math.ceil(Math.max(40, ...pts.map(p => p.v)) / 20) * 20, t0 = Date.parse(tr[0].t), t1 = Math.max(t0 + 1, Date.parse(tr[tr.length - 1].t));
  const x = t => +(R - 8 - (t - t0) / (t1 - t0) * (R - 16)).toFixed(1), y = v => +(H - 28 - v / top * (H - 48)).toFixed(1), runs = [], first = pts[0], last = pts[pts.length - 1];
  const under = pts[Math.max(0, pts.length - 4)].v > last.v && y(last.v) < H - 58;      // כשהגשם מתקרב הקו עובר מעל הנקודה, אז המספר יורד מתחתיה
  pts.forEach((p, k) => { if (k && pts[k - 1].i === p.i - 1) runs[runs.length - 1].push(p); else runs.push([p]); });
  const grid = [0, top / 2, top].map(v => `<line x1="0" x2="${R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)"/><text class="ax rt" x="${R + 8}" y="${y(v) + 4}">${v}${v ? '' : ' ק״מ'}</text>`).join('');
  const times = [t0, (t0 + t1) / 2, t1].map((t, i) => `<text class="ax" x="${x(t)}" y="${H - 6}" text-anchor="${['end', 'middle', 'start'][i]}">${esc(at(t))}</text>`).join(''), curve = r => r.map(p => `${x(p.t)} ${y(p.v)}`).join('L');
  return `<div class="chart"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(`הגשם הקרוב היה במרחק ${Math.round(first.v)} ק״מ ב-${at(first.t)}, ובמרחק ${Math.round(last.v)} ק״מ ב-${at(last.t)}`)}" style="direction:ltr">${grid}${times}` +
    runs.map(r => `<path d="M${x(r[0].t)} ${y(0)}L${curve(r)}L${x(r[r.length - 1].t)} ${y(0)}Z" fill="var(--accent)" opacity=".14"/><path d="M${curve(r)}" fill="none" stroke="var(--accent)" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>`).join('') +
    `<circle cx="${x(last.t)}" cy="${y(last.v)}" r="6.5" fill="var(--accent)" stroke="var(--card)" stroke-width="3"/><text class="rt last" x="${x(last.t) + (under ? 4 : 13)}" y="${y(last.v) + (under ? 26 : -12)}">${Math.round(last.v)} ק״מ</text>` +
    pts.map(p => `<rect x="${x(p.t) - 10}" y="0" width="20" height="${H - 24}" fill="transparent"><title>${esc(at(p.t))}: ${Math.round(p.v)} ק״מ</title></rect>`).join('') + '</svg></div><p class="fc-note">המרחק של הגשם הקרוב ביותר מגבעת שמואל. ככל שהקו יורד, הגשם מתקרב.</p>';
}
// עבר לכאן מהאתר הציבורי ב-27.12, יחד עם גרף המרחק
function how(engine) {
  const pr = engine && engine.proof, link = (u, t) => `<a href="${u}" target="_blank" rel="noopener noreferrer">${t}</a>`, share = (a, b) => bdi(Math.round(a / b * 100) + '%'), day = t => bdi(short(new Date(t + 'T12:00:00')));
  const proof = pr && pr.yes && pr.yes[0] > 100 ? `<p>בבדיקה מ-${day(pr.from)} עד ${day(pr.to)}, בחלונות של 6 שעות ועד 3 ימים מראש: אחרי ״צפוי גשם״ ירד גשם ב-${share(pr.yes[1], pr.yes[0])} מהמקרים, ואחרי ״לא צפוי״ נשאר יבש ב-${share(pr.no[1], pr.no[0])}. ב-${share(pr.maybe[0], pr.yes[0] + pr.maybe[0] + pr.no[0])} מהמקרים התשובה הייתה ״אי-ודאות״.</p>` : '';
  return `<section class="card info"><h2>איך זה עובד</h2>
    <details data-o="how-radar"><summary>ההתראה והמכ״ם</summary>
      <p>כל 5 דקות נבדקת תמונת המכ״ם של השירות המטאורולוגי. כשגשם מתקדם לכיוון גבעת שמואל, יוצאת התראה עם שעת הגעה משוערת.</p>
      <p>תמונת מכ״ם מתפרסמת כמה דקות אחרי שנמדדה, והחישוב מתחשב בזה. מכ״ם יכול להראות גשם שמתאדה לפני שהוא מגיע לקרקע.</p></details>
    <details data-o="how-answer"><summary>איך עונים על ״ירד גשם?״</summary>
      <p>האתר קורא 10 מודלים של מזג אוויר, ובודק מה קרה בעבר כשהם אמרו דבר דומה. הסיכוי מגיע מהשוואה למדידות של 35 תחנות בארץ, ולא מספירה של מודלים: גם כש-8 מתוך 10 מודלים מראים גשם, הוא יורד רק בערך בחצי מהפעמים.</p>${proof}</details>
    <details data-o="how-data"><summary>מאיפה הנתונים, ומה חשוב לדעת</summary>
      <p>המכ״ם, הטמפרטורות והתחזית הרשמית: ${link('https://ims.gov.il', 'השירות המטאורולוגי הישראלי')}. המודלים: ${link('https://open-meteo.com', 'Open-Meteo')}. המפה: OpenFreeMap, © OpenStreetMap. שמות היישובים: ${link('https://github.com/eladnava/pikud-haoref-api', 'pikud-haoref-api')}.</p>
      <p>האתר הוא פרטי, והשירות המטאורולוגי אינו אחראי לחישובים ולתשובות שמופיעים בו. במזג אוויר מסוכן פועלים לפי ההנחיות הרשמיות.</p></details></section>`;
}

// ------------------------------------------------------------------ היסטוריה: כל יום, עם ההודעות שנשלחו והדיווחים
let HF = store.get('histFilter', 'all');
const PIN = {soon: 'early', now: 'now', strong: 'now', update: 'upd', cancel: 'upd', end: 'dry', early: 'upd', system: 'upd'};
export function history(D) {
  const s = D.status || {}, msgs = [...D.msgs.values()].filter(m => m.kind !== 'reply');
  const rep = ((s.learning || {}).user || []).filter(x => x.t && (x.kind === 'rain' || x.kind === 'dry')).map(x => ({t: Date.parse(x.t), type: 'report', kind: x.kind, family: x.src === 'family', pub: x.pub, n: x.n || 1}));
  // רק ימים שכל ההודעות שלהם כבר נטענו. יום חלקי היה נראה כאילו לא נשלחה בו התראה
  const cut = D.done ? '' : D.last ? dayKey(D.last.data().at.toDate()) : '9999', first = Math.min(...msgs.map(m => m.ms));
  const items = msgs.map(m => ({t: m.ms, type: 'msg', m})).concat(rep).map(x => ({...x, day: dayKey(new Date(x.t))}))
    .filter(x => x.day > cut && (HF === 'all' || (HF === 'alerts' ? x.type === 'msg' : x.type === 'report'))).sort((a, b) => b.t - a.t);
  let h = `<div class="card"><h2>היסטוריית התראות</h2><div class="filters"><div class="seg" id="histSeg">${[['all', 'הכל'], ['alerts', 'התראות'], ['reports', 'דיווחי גשם']].map(([k, l]) => `<button type="button" data-f="${k}" aria-pressed="${HF === k}">${l}</button>`).join('')}</div></div>`;
  const days = new Map(); items.forEach(x => { if (!days.has(x.day)) days.set(x.day, []); days.get(x.day).push(x); });
  let i = 0;
  days.forEach((list, k) => {
    const na = list.filter(x => x.type === 'msg').length, nr = list.reduce((n, x) => n + (x.type === 'report' ? x.n : 0), 0);
    h += `<details class="hday" data-o="d${k}"${i++ < 2 ? ' open' : ''}><summary><b>${esc(dayName(new Date(list[0].t)))}</b> <span>${[na && (na === 1 ? 'הודעה אחת' : na + ' הודעות'), nr && (nr === 1 ? 'דיווח אחד' : nr + ' דיווחים')].filter(Boolean).join(' · ')}</span></summary><ul class="tl">`;
    list.forEach(x => {
      const t = bdi(hm(new Date(x.t)));
      if (x.type === 'report') { h += `<li><time>${t}</time><span class="pin ${x.kind}"></span><div class="body">${chip(x.kind === 'rain' ? 'התחיל לרדת' : 'יבש', x.kind)} ${x.pub ? (x.n > 1 ? `${bdi(x.n)} דיווחים מהאתר הציבורי` : 'דיווח מהאתר הציבורי') : x.family ? 'דיווח של המשפחה' : 'הדיווח שלך'}</div></li>`; return; }
      const eta = Array.isArray(x.m.eta) && x.m.stage !== 'now' ? ` · לפי המכ״ם ${bdi(x.m.eta.join('–'))} דק׳` : '';
      h += `<li><time>${t}</time><span class="pin ${PIN[x.m.type] || 'upd'}"></span><div class="body">${esc(plainText(x.m.text).split('\n')[0])}${eta}<details data-o="m${esc(x.m.key)}"><summary>ההודעה המלאה</summary><p>${tgHtml(x.m.text)}</p></details></div></li>`;
    });
    h += '</ul></details>';
  });
  if (!D.done) return h + `${items.length ? '' : '<p class="none">טוען…</p>'}<button type="button" class="chip morebtn" id="histMore"${items.length ? '' : ' hidden'}>ימים קודמים</button></div>`;
  if (!items.length) return h + '<p class="none">אין רשומות להצגה.</p></div>';
  return h + (rep.some(x => x.t < first) && HF !== 'reports' ? `<p class="fc-note">ההודעות עצמן נשמרות מ-${bdi(short(new Date(first)))}. מהימים שלפני כן נשמרו רק הדיווחים.</p>` : '') + '</div>';
}

// ------------------------------------------------------------------ דיוק, ומה הבוט למד
let PANE = store.get('statsPane', 'acc');
export function stats(D) {
  const seg = `<div class="filters"><div class="seg" id="statsSeg">${[['acc', 'דיוק ואיחורים'], ['learn', 'מה למדתי']].map(([k, l]) => `<button type="button" data-p="${k}" aria-pressed="${PANE === k}">${l}</button>`).join('')}</div></div>`;
  return seg + `<div class="grid">${PANE === 'acc' ? accuracy(D) : learned(D)}</div>`;
}
function accuracy(D) {
  const s = D.status, seed = D.seasonSeed || {eras: [], cards: []};
  if (!s) return wait('טוען…');
  const now = s.season || {cards: [], waves: 0}, cards = seed.cards.concat((now.cards || []).map(c => ({...c, v: '5.0'}))).sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
  const warned = cards.filter(c => c.lead != null), errs = cards.filter(c => c.err2 != null), md = (l, k) => median(l.map(c => c[k] == null ? null : Math.abs(c[k])));
  const sum = k => seed.eras.reduce((n, e) => n + e[k], 0) + (now[{wrong_cancels: 'wrong'}[k] || k] || 0), total = seed.eras.reduce((n, e) => n + e.waves, 0) + (now.waves || 0) || cards.length;
  let h = `<section class="card"><h2>דיוק ואיחורים <span class="sub">${total} גלי גשם מאז 29.11</span></h2><div class="kpis">` + kpi(`${warned.length}/${cards.length}`, 'גלים עם התראה מראש') + kpi(mins(md(warned, 'lead')), 'זמן התראה מראש (חציון)') +
    kpi('±' + mins(md(errs, 'err2')), 'טעות השעה בהודעה האחרונה (חציון)') + kpi('±' + mins(md(cards, 'err1')), 'טעות השעה בהודעה הראשונה (חציון)') +
    kpi(errs.length ? pct(errs.filter(c => Math.abs(c.err2) <= 10).length / errs.length) : '-', 'מהגלים בטעות של עד 10 דק׳') + kpi(`${sum('false')}/${sum('alerts')}`, 'התראות שווא') + kpi(sum('repeats'), 'הודעות ״יורד גשם״ כפולות') + kpi(sum('wrong_cancels'), 'ביטולים שגויים') + '</div></section>';
  const live = {v: 'בטא 5 ו-1.0', waves: now.waves || 0, warned: (now.cards || []).filter(c => c.lead != null).length, lead_med: md(now.cards || [], 'lead'), err1_med: md(now.cards || [], 'err1'), err2_med: md(now.cards || [], 'err2'), alerts: now.alerts || 0, false: now.false || 0, repeats: now.repeats || 0, wrong_cancels: now.wrong || 0};
  h += '<section class="card"><h2>השוואה בין גרסאות</h2>' + table('לכל גרסה: כמה גלים הוזהרו, זמן מראש, טעות ושגיאות', ['גרסה', 'הוזהרו', 'מראש', 'טעות ראשונה', 'טעות אחרונה', 'שווא', 'כפילויות', 'ביטולים שגויים'],
    seed.eras.concat(live).reverse().map(e => `<tr><td>${bdi(e.v)}</td>` + (e.waves || e.alerts ? `<td>${bdi(e.warned + '/' + e.waves)}</td><td>${esc(mins(e.lead_med))}</td><td>${esc(mins(e.err1_med))}</td><td>${esc(mins(e.err2_med))}</td><td>${bdi(e.false + '/' + e.alerts)}</td><td>${esc(e.repeats)}</td><td>${esc(e.wrong_cancels)}</td>` : '<td colspan="7">עוד לא ירד גשם מאז העדכון</td>') + '</tr>')) + '</section>';
  const rec = cards.slice(-30), err = rec.filter(c => c.err2 != null), lab = c => short(new Date(c.t)) + ' ' + at(c.t);
  h += `<section class="card"><h2>טעות בזמן ההגעה לפי גל <span class="sub">30 האחרונים. מעל הקו: הגיע מאוחר מהנאמר</span></h2><div class="chart">${bars(err.map(c => c.err2), err.map(lab), {signed: true, title: 'טעות בזמן ההגעה לכל גל, בדקות'})}</div></section>`;
  h += `<section class="card"><h2>כמה זמן מראש הגיעה ההתראה</h2><div class="chart">${bars(rec.map(c => c.lead ?? 0), rec.map(lab), {title: 'כמה דקות לפני הגשם נשלחה התראה, לכל גל'})}</div></section>`;
  const cls = e => e == null ? '' : Math.abs(e) <= 7 ? 'good' : Math.abs(e) <= 15 ? 'mid' : 'bad', said = e => e == null ? '-' : Math.abs(e) < 1 ? 'בזמן' : `${Math.abs(e)} דק׳ ${e > 0 ? 'מאוחר מהנאמר' : 'מוקדם מהנאמר'}`;
  const L = s.learning || {}, ap = L.applied || {}, th = L.thr || {}, u = L.user || [], scale = a => a ? ['s', 'm', 'l'].map(k => '×' + (+a[k]).toFixed(2)).join(' · ') : '-';
  h += '<section class="card"><h2>מה מוחל היום</h2>' + kv([['תיקון הזמן, מערכות (עד 20, 20–45, 45+ דק׳)', scale(ap.system)], ['תיקון הזמן, תאים', scale(ap.cell)], ['סף ״גשם באזור״', th.nearby_dbz != null ? Math.round(th.nearby_dbz) + ' dBZ' : '-'],
    ['סף חיזוי לנקודה', th.solo_p != null ? pct(th.solo_p) : '-'], ['דיווחי גשם שלך / של המשפחה / מהאתר הציבורי', [x => x.src !== 'family', x => x.src === 'family' && !x.pub, x => x.pub].map(f => u.filter(x => x.kind === 'rain' && f(x)).reduce((n, x) => n + (x.n || 1), 0)).join(' / ')]]) + '</section>';
  return h + '<section class="card"><h2>כל הגלים</h2>' + fold('waves', cards.slice().reverse(), 15, 'גלים', rs => table('לכל גל: מתי התחיל, כמה זמן מראש נשלחה התראה, וכמה טעתה השעה', ['התחלת הגשם', 'התראה מראש', 'טעות בהודעה האחרונה', 'גרסה', 'נמדד לפי'],
    rs.map(c => `<tr><td>${esc(dayName(new Date(c.t)))} ${bdi(at(c.t))}</td><td>${c.lead == null ? 'בלי התראה' : bdi(c.lead + ' דק׳')}</td><td class="${cls(c.err2)}">${esc(said(c.err2))}</td><td>${bdi(c.v)}</td><td>${c.by === 'user' ? 'דיווח' : 'מכ״ם 2.5 ק״מ'}</td></tr>`))) + '<p class="fc-note">גל = גשם עד 2.5 ק״מ מהבית אחרי 30 דקות יבשות. התראת שווא = לא ירד גשם עד 30 דקות אחרי סוף הטווח שנאמר.</p></section>';
}
const WHY = {
  good: ['ההתראה והשעה היו נכונות', 'good'], untimed: ['התראה בזמן, בלי שעה מדויקת', 'good'], slowed: ['האט בדרך', 'mid'], stalled: ['היה קרוב והתעכב', 'mid'], faster: ['הגיע מוקדם מהנאמר', 'mid'],
  popup: ['נוצר קרוב, בלי אזהרה', 'bad'], unsent: ['החיזוי ראה, ולא נשלחה התראה', 'bad'], no_data: ['חסרו תמונות מכ״ם', 'mid'], passed: ['עבר ליד ולא ירד כאן', 'bad'], faded: ['נחלש לפני שהגיע', 'bad']
};
const EXAM = {chance: ['הסיכוי לגשם בשעה הקרובה', v => v.toFixed(3)], eta: ['זמן ההגעה', v => v.toFixed(1) + ' דק׳'], band: ['טווח הזמן', v => v.toFixed(1)], thr: ['הסף ל״גשם באזור״', v => v.toFixed(2)]}, WAVES = 10;
function learned(D) {
  const m = D.memory, ev = ((D.memorySeed || {}).events || []).concat((m && m.events) || []);
  if (!ev.length) return wait('הזיכרון עוד לא נטען.');
  const waves = ev.filter(e => e.k === 'wave'), n = {}; ev.forEach(e => { n[e.c] = (n[e.c] || 0) + 1; });
  const order = Object.keys(WHY).filter(k => n[k]).sort((a, b) => n[b] - n[a]), top = Math.max(1, ...order.map(k => n[k]));
  let h = '<section class="card"><h2>הזיכרון של הבוט</h2><div class="kpis">' + kpi(waves.length, 'גלי גשם שנשמרו') + kpi(ev.length - waves.length, 'התראות שווא שנשמרו') + kpi(((m && m.events) || []).length, 'אירועים חדשים מאז 26.12') + '</div></section>';
  h += '<section class="card"><h2>מה קרה בכל אירוע <span class="sub">לפי התחקיר האוטומטי</span></h2><ul class="why">' + order.map(k => `<li><span>${esc(WHY[k][0])}</span><i class="${WHY[k][1]}" style="width:${Math.round(n[k] / top * 100)}%"></i><b>${bdi(n[k])}</b></li>`).join('') + '</ul></section>';
  const ex = (m && m.exam) || {}, on = (m && m.on) || {}, back = (m && m.back) || {};
  const st = (k, x) => on[k] ? ['פעיל', 'good'] : back[k] && x.res === 'wait' ? ['הוחזר לאחור, נבדק מחדש', 'mid'] : x.res === 'pass' ? ['עבר, מחכה לאישור שלך', 'good'] : x.res === 'fail' ? ['עוד לא טוב יותר, נשאר ברקע', 'mid'] : [`נבדק: ${Math.min(x.waves || 0, WAVES)} מתוך ${WAVES} גלים`, ''];
  h += '<section class="card"><h2>המבחן: מה שלמדתי מול מה שאני אומר היום</h2>' + table('לכל דבר שנלמד: הטעות של היום, הטעות של הנלמד והמצב', ['מה', 'טעות היום', 'טעות הנלמד', 'מצב'],
    Object.keys(EXAM).map(k => { const x = ex[k] || {res: 'wait'}, f = v => v == null ? '-' : EXAM[k][1](v), q = st(k, x); return `<tr><td>${esc(EXAM[k][0])}</td><td>${bdi(f(x.now))}</td><td>${bdi(f(x.new))}</td><td class="${q[1]}">${esc(q[0])}</td></tr>`; })) + '<p class="fc-note">שום דבר שנלמד לא משפיע על ההתראות לפני שהוא עבר את המבחן על גלים חדשים ואישרת אותו.</p></section>';
  return h + '<section class="card"><h2>יומן האירועים</h2>' + fold('events', ev.slice().sort((a, b) => Date.parse(b.t) - Date.parse(a.t)), 15, 'אירועים', rs => table('כל אירוע: מתי, מה קרה, כמה זמן מראש וכמה טעתה השעה הראשונה', ['מתי', 'מה קרה', 'התראה מראש', 'טעות בשעה הראשונה'],
    rs.map(e => { const d = new Date(e.t), w = WHY[e.c] || [e.c, '']; return `<tr><td>${esc(dayName(d))} ${bdi(hm(d))}</td><td class="${w[1]}">${e.k === 'false' ? 'שווא: ' : ''}${esc(w[0])}</td><td>${e.k === 'false' ? '-' : e.lead == null ? 'בלי התראה' : bdi(e.lead + ' דק׳')}</td><td>${e.err1 == null ? '-' : bdi(Math.abs(e.err1) + ' דק׳') + (Math.abs(e.err1) < 1 ? '' : e.err1 > 0 ? ' מאוחר' : ' מוקדם')}</td></tr>`; }))) + '</section>';
}
function bars(vals, labels, {signed = false, title}) {
  if (!vals.length) return '<p class="none">אין עדיין מספיק נתונים.</p>';
  const W = innerWidth > 860 ? 900 : 420, H = innerWidth > 860 ? 230 : 190, L = 32, R = 6, Tp = 10, B = 24, top = Math.ceil(Math.max(10, ...vals.map(v => Math.abs(v || 0))) / 10) * 10, lo = signed ? -top : 0;
  const y = v => Tp + (top - v) / (top - lo) * (H - Tp - B), bw = (W - L - R) / vals.length, x = i => L + i * bw, step = Math.ceil(vals.length / 6);
  let g = (signed ? [top, top / 2, 0, -top / 2, -top] : [top, top / 2, 0]).map(t => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--line)"${t === 0 ? ' stroke-width="1.6"' : ''}/><text class="ax" x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t}</text>`).join('');
  vals.forEach((v, i) => {
    if (v == null) return;
    const c = signed ? (Math.abs(v) <= 7 ? 'var(--good)' : Math.abs(v) <= 15 ? 'var(--mid)' : 'var(--bad)') : 'var(--accent)';
    g += `<rect x="${(x(i) + bw * .18).toFixed(1)}" y="${y(Math.max(0, v)).toFixed(1)}" width="${(bw * .64).toFixed(1)}" height="${Math.max(1.5, Math.abs(y(v) - y(0))).toFixed(1)}" rx="3" fill="${c}"><title>${esc(labels[i])}: ${Math.round(v)} דק׳</title></rect>`;
    if (i % step === 0) g += `<text class="ax" x="${(x(i) + bw / 2).toFixed(1)}" y="${H - 6}" text-anchor="middle">${esc(labels[i].split(' ')[0])}</text>`;
  });
  return `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(title)}" style="direction:ltr">${g}</svg>`;
}

// ------------------------------------------------------------------ תחזית מול מציאות (outlook/verify.py)
let LEAD = store.get('verLead', '1'), SPAN = store.get('verSpan', 'all');
const LEADS = {1: 'הערב שלפני', 2: 'יומיים לפני', 3: '3 ימים', 4: '4 ימים', 5: '5 ימים', 6: '6 ימים'};
const mm = v => v == null ? '-' : v < 1 ? (v < .1 ? '0' : 'פחות מ-1') : String(Math.round(v));
const mmRange = (lo, hi) => hi < 1 ? 'פחות מ-1' : lo < 1 ? `עד ${mm(hi)}` : `${mm(lo)}–${mm(hi)}`;
const add = (a, b) => b ? a.map((x, i) => x + b[i]) : a;
const share = (a, n) => n ? pct(a / n) : '-';
export function forecast(D) {
  const v = D.verify;
  if (!v || !v.rows || !v.rows.length) return wait('הבדיקה של התחזיות מול תחנות המדידה תופיע כאן אחרי הריצה הראשונה של מנוע התחזית.');
  const all = v.rows, real = all.filter(r => r.d > v.learned), rows = SPAN === 'real' ? real : SPAN === '30' ? all.slice(-30) : all;
  const day = k => short(new Date(k + 'T12:00:00Z')), one = rows.filter(r => r.site[LEAD]);
  let h = `<div class="filters"><div class="seg" id="verSpan">${[['all', 'כל העונה'], ['30', '30 ימים'], ['real', 'מאז שעלה']].map(([k, l]) => `<button type="button" data-k="${k}" aria-pressed="${SPAN === k}">${l}</button>`).join('')}</div>` +
    `<div class="chips" id="verLead" role="group" aria-label="כמה זמן מראש">${Object.entries(LEADS).map(([k, l]) => `<button type="button" data-k="${k}" aria-pressed="${LEAD === k}">${l}</button>`).join('')}</div></div>`;
  if (!one.length) return h + wait(SPAN === 'real' ? 'עוד לא עבר יום מלא מאז שהכלי עלה. מחר בבוקר יופיע כאן היום הראשון.' : 'אין נתונים לתקופה הזו.');

  // מה האתר אמר: ספירה של חלונות של 6 שעות ב-35 תחנות
  const A = one.reduce((t, r) => add(t, r.site[LEAD].ans), [0, 0, 0, 0, 0, 0]), amt = one.reduce((t, r) => add(t, r.site[LEAD].amt), [0, 0]);
  const n = A.reduce((x, y) => x + y, 0), wet = A[0] + A[2] + A[4];
  h += `<div class="grid"><section class="card"><h2>כמה התשובות של האתר נכונות <span class="sub">${day(one[0].d)} עד ${day(one[one.length - 1].d)}, 35 תחנות מדידה</span></h2><div class="kpis five">` +
    kpi(share(A[0], A[0] + A[1]), `כשנאמר ״צפוי גשם״ באמת ירד (${A[0]} מתוך ${A[0] + A[1]})`, 'good') + kpi(share(A[5], A[4] + A[5]), `כשנאמר ״לא צפוי״ נשאר יבש (${A[5]} מתוך ${A[4] + A[5]})`, 'good') +
    kpi(share(A[4], wet), `מהגשם ירד אחרי שנאמר ״לא צפוי״ (${A[4]} מתוך ${wet})`) + kpi(share(A[2] + A[3], n), `נאמר ״אי-ודאות״, ובהם ירד ב-${share(A[2], A[2] + A[3])}`) + (amt[0] ? kpi(share(amt[1], amt[0]), 'מהפעמים שירד, הכמות הייתה בטווח שנאמר') : '') + '</div>' +
    `<p class="fc-note">כל תחנה נבדקת 4 פעמים ביממה, בחלונות של 6 שעות. ${SPAN === 'real' ? 'הימים האלה לא השתתפו בלמידה של הנוסחה.' : `עד ${day(v.learned)} הנוסחה למדה מהימים האלה, ולכן המבחן האמיתי הוא ״מאז שעלה״.`}</p></section>`;

  // האם 70% באמת אומר 70%
  const rel = one.reduce((t, r) => t.map((x, i) => add(x, r.site[LEAD].rel[i])), v.bins.concat(1).map(() => [0, 0, 0]));
  h += `<section class="card"><h2>האם האחוזים אמיתיים</h2>${reliability(rel)}</section>`;

  // אצלך בבית
  const home = one.filter(r => r.home[LEAD] && r.mm), show = home.filter(r => r.mm[0] >= .2 || r.home[LEAD][0] > 10).reverse();
  const verdict = (p, o) => p >= 70 ? (o ? ['צדק', 'good'] : ['אמר צפוי, ולא ירד', 'bad']) : p <= 10 ? (o ? ['אמר לא צפוי, וירד', 'bad'] : ['צדק', 'good']) : ['אי-ודאות', 'mid'];
  const gauge = x => x >= .2 ? mm(x) : x > .04 ? 'טיפות' : '0', line = r => {
    const [p, lo, , hi] = r.home[LEAD], rain = r.mm[0] >= .2, w = verdict(p, rain);
    const off = !rain || p <= 10 || (r.mm[0] >= lo - .05 && r.mm[0] <= hi + .05) ? '' : r.mm[0] > hi ? ', יותר מהטווח' : ', פחות מהטווח';
    return `<tr><td>${bdi(day(r.d))}</td><td>${bdi(p < 5 ? 'פחות מ-5%' : p > 95 ? 'מעל 95%' : p + '%')}</td><td>${p <= 10 ? '-' : bdi(mmRange(lo, hi))}</td><td>${bdi(gauge(r.mm[0]))}</td><td class="${w[1]}">${w[0]}${off}</td></tr>`;
  };
  const days = rs => table('כל יום: הסיכוי והכמות שנאמרו, והכמות שנמדדה', ['יום', 'סיכוי', 'נאמר (מ״מ)', 'נמדד (מ״מ)', 'תוצאה'], rs.map(line));
  h += `<section class="card tight"><h2>אצלך בבית <span class="sub">מה נאמר ${LEADS[LEAD]}, ומה ירד</span></h2>` + (show.length ? fold('home', show, 14, 'ימים', days) : '<p class="none">לא ירד גשם ולא נחזה גשם בתקופה הזו.</p>') +
    `<p class="fc-note">נמדד: הממוצע של 3 התחנות הקרובות לבית (הכפר הירוק, בית דגן וחוף תל אביב). גשם נספר מ-0.2 מ״מ. ${home.length - show.length ? `עוד ${home.length - show.length} ימים היו יבשים וגם נחזו יבשים.` : ''}</p></section>`;

  // המודלים
  const M = v.order.map((id, i) => ({name: v.names[i], about: v.about[i], t: one.reduce((t, r) => add(t, (r.models[LEAD] || [])[i]), [0, 0, 0, 0, 0, 0, 0])})).filter(x => x.t[0] + x.t[1] + x.t[2] + x.t[3]);
  // הטעות: כמה רחוק היה מה שנאמר ממה שקרה, בריבוע (ציון Brier). מודל אומר רק כן או לא, ולכן כל טעות שלו נספרת במלואה
  const half = rel.slice(v.bins.indexOf(.5) + 1), hit = half.reduce((x, r) => x + r[1], 0), said = half.reduce((x, r) => x + r[0], 0);
  const csi = t => t[0] / Math.max(1, t[0] + t[1] + t[2]), size4 = t => t[0] + t[1] + t[2] + t[3];
  const list = M.map(x => ({...x, e: (x.t[1] + x.t[2]) / size4(x.t)})).concat({name: 'האתר', about: 'השילוב של כולם', t: [hit, wet - hit, said - hit, 0, 0, 0], e: one.reduce((t, r) => t + r.site[LEAD].brier, 0) / n, us: 1})
    .sort((a, b) => a.e - b.e), worst = Math.max(...list.map(x => x.e), .001);
  h += '<section class="card tight"><h2>מי צודק יותר</h2>' + (wet < 20 ? '<p class="none">ירד מעט מדי גשם בתקופה הזו כדי להשוות.</p>' : table('כל מודל: הטעות הממוצעת, כמה מהגשם תפס, כמה מהתחזיות לגשם היו שווא, והכמות ביחס למדידה', ['מודל', 'טעות ממוצעת', 'תפס מהגשם', 'שווא', 'כמות מול מדידה'],
    list.map(x => `<tr${x.us ? ' class="us"' : ''}><td><b>${bdi(x.name)}</b> <small>${esc(x.about)}</small></td><td><span class="meter"><i style="width:${Math.round(x.e / worst * 100)}%"></i></span>${bdi((x.e * 100).toFixed(1))}</td><td>${bdi(share(x.t[0], x.t[0] + x.t[1]))}</td><td>${bdi(share(x.t[2], x.t[0] + x.t[2]))}</td><td>${x.us || x.t[5] < 20 ? '-' : bdi('×' + (x.t[4] / x.t[5]).toFixed(2))}</td></tr>`)) +
    '<p class="fc-note">טעות ממוצעת: 0 = תמיד צדק, 100 = תמיד טעה. נמוך עדיף. באתר, ״תפס״ ו״שווא״ נספרים מסיכוי של 50%. כמות ×1.20 אומר שהמודל נתן 20% יותר ממה שנמדד.</p>') + '</section>';

  // באילו תנאים
  const first = rows.filter(r => r.site['1']), names = [...new Set(first.flatMap(r => Object.keys(r.area)))], zero = k => v.order.map(() => Array(k).fill(0));
  const sum = (key, x, k) => first.reduce((t, r) => (r[key][x] || zero(k)).map((y, i) => add(t[i], y)), zero(k));
  const rank = (T, f, m) => T.map((t, i) => ({n: v.names[i], s: f(t), c: t[0] + t[1]})).filter(x => x.c >= m).sort((a, b) => b.s - a.s).slice(0, 3).map(x => `${bdi(x.n)} ${bdi(Math.round(x.s * 100))}`).join(' · ');
  const area = names.map(a => [a, rank(sum('area', a, 4), csi, 10)]), size = [['0', 'גשם חלש (עד 2 מ״מ ב-6 שעות)'], ['1', 'בינוני (2 עד 10)'], ['2', 'חזק (מעל 10)']].map(([k, l]) => [l, rank(sum('size', k, 2), t => t[0] / Math.max(1, t[0] + t[1]), 10)]);
  h += '<section class="card tight"><h2>באילו תנאים כל מודל טוב <span class="sub">לפי התחזית של הערב שלפני</span></h2>' + table('שלושת המודלים הטובים בכל אזור ובכל עוצמה', ['איפה וכמה', 'שלושת הטובים'],
    area.map(([a, t]) => `<tr><td>${esc(a)}</td><td>${t || 'מעט מדי גשם'}</td></tr>`).concat(size.map(([a, t]) => `<tr><td>${esc(a)}</td><td>${t || 'מעט מדי גשם'}</td></tr>`))) + '<p class="fc-note">באזורים המספר הוא ציון: מכל המקרים שבהם ירד גשם או שנחזה גשם, בכמה אחוזים המודל צדק. בעוצמות הוא כמה אחוזים מהגשם הזה המודל תפס.</p></section></div>';
  return h;
}
function reliability(rel) {
  const P = rel.map(([n, w, p]) => n ? {n, x: p / n, y: w / n} : null).filter(p => p && p.n >= 15);
  if (P.length < 2) return '<p class="none">עוד אין מספיק מקרים.</p>';
  const W = 420, H = 260, L = 40, B = 34, R = 20, x = v => L + v * (W - L - R), y = v => 10 + (1 - v) * (H - B - 10), big = Math.max(...P.map(p => p.n));
  const ticks = [0, .25, .5, .75, 1], c = v => v < .01 ? 'פחות מ-1%' : pct(v);
  const g = ticks.map(t => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--line)"/><text class="ax" x="${L - 6}" y="${y(t) + 4}" text-anchor="end">${t * 100}%</text><text class="ax" x="${x(t)}" y="${H - 16}" text-anchor="middle">${t * 100}%</text>`).join('');
  return `<div class="chart mid-size"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="הסיכוי שנאמר מול מה שקרה: ${esc(P.map(p => `נאמר ${pct(p.x)}, ירד ${pct(p.y)}`).join('; '))}" style="direction:ltr">${g}<line x1="${x(0)}" y1="${y(0)}" x2="${x(1)}" y2="${y(1)}" stroke="var(--mute)" stroke-dasharray="4 5"/>` +
    `<path d="M${P.map(p => `${x(p.x).toFixed(1)} ${y(p.y).toFixed(1)}`).join('L')}" fill="none" stroke="var(--accent)" stroke-width="2"/>${P.map(p => `<circle cx="${x(p.x).toFixed(1)}" cy="${y(p.y).toFixed(1)}" r="${(3 + 6 * Math.sqrt(p.n / big)).toFixed(1)}" fill="var(--accent)" stroke="var(--card)" stroke-width="1.5"><title>נאמר ${c(p.x)}, ירד ב-${c(p.y)} מתוך ${p.n} מקרים</title></circle>`).join('')}` +
    `<text class="ax" x="${(W + L) / 2}" y="${H - 1}" text-anchor="middle">הסיכוי שנאמר</text></svg></div><p class="fc-note">בציר לגובה: בכמה מהמקרים באמת ירד. ככל שהנקודות קרובות לקו המקווקו, האחוזים אמינים יותר. עיגול גדול = יותר מקרים.</p>`;
}

// ------------------------------------------------------------------ פעילות, זמנים ותקלות
const backup = r => !!r.radar && !r.radar_err && r.radar_src !== 'ims';        // הבוט רושם מקור רק כשזה המכ״ם הישראלי
// מה לא היה תקין בבדיקה אחת. [תיאור, חומרה] או null
function fault(r) {
  if (r.radar_err) return ['אין תמונת מכ״ם: ' + r.radar_err, 'bad'];
  if (r.hold === 'send_failed') return ['השליחה לטלגרם נכשלה', 'bad'];
  if (r.delivery === 'maybe') return ['טלגרם לא אישר בזמן', 'mid'];
  const ims = (r.ims_cmp || {}).ims || {}, down = ims.err || ims.stored;
  if (down) return [`המכ״ם הישראלי לא ענה (${String(down).replace(/^הורדה נכשלה \((.*)\)$/, '$1')}). ${backup(r) ? 'הבוט עבר לגיבוי' : 'הבוט השתמש בתמונות ששמר'}`, 'mid'];
  return backup(r) ? ['התמונה של המכ״ם הישראלי איחרה. הבוט עבר לגיבוי', 'mid'] : null;
}
export function activity(D) {
  const R = D.rows;
  if (!R.length) return wait('הפעילות של הבוט תופיע כאן אחרי הבדיקה הבאה שלו.');
  const T = r => Date.parse(r.t), from = Date.now() - 24 * 3600e3, day = R.filter(r => T(r) >= from), an = day.filter(r => r.radar && !r.radar_err && r.hold !== 'old_frame');
  const age = r => (T(r) - Date.parse(r.radar)) / 60000, gaps = [];
  for (let i = 1; i < day.length; i++) { const g = (T(day[i]) - T(day[i - 1])) / 60000; if (g > 11) gaps.push([T(day[i - 1]), T(day[i]), g]); }
  const sent = [...D.msgs.values()].filter(m => m.confirmed === 'yes' && m.storedAt), lag = sent.map(m => Math.max(0, (m.storedAt - m.at) / 1000)).filter(x => x < 3600);
  const proc = sent.filter(m => m.seenAt).map(m => (m.ms - m.seenAt) / 1000).filter(x => x >= -1 && x < 600).map(x => Math.max(0, x)), bad = day.filter(r => r.radar_err), back = an.filter(backup), soon = l => l.length ? '' : '. יימדד בהודעה הבאה';
  let h = '<div class="grid"><section class="card"><h2>24 השעות האחרונות</h2><div class="kpis">' + kpi(day.length, 'בדיקות של הבוט') + kpi(pct(day.length ? 1 - bad.length / day.length : null), 'בדיקות עם תמונת מכ״ם', bad.length ? 'mid' : 'good') +
    kpi(mins(median(an.map(age))), 'גיל תמונת המכ״ם בזמן הניתוח (חציון)') + kpi(gaps.length, 'הפסקות של יותר מ-11 דק׳', gaps.length ? 'bad' : 'good') + kpi(back.length, 'בדיקות על מכ״ם הגיבוי', back.length ? 'mid' : 'good') +
    kpi(proc.length ? Math.round(median(proc)) + ' שנ׳' : '-', 'מתחילת הבדיקה עד אישור טלגרם (חציון)' + soon(proc)) + kpi(lag.length ? (median(lag) < 2 ? 'פחות מ-2 שנ׳' : Math.round(median(lag)) + ' שנ׳') : '-', 'מאישור טלגרם עד האתר הזה (חציון)' + soon(lag)) + '</div>' + strip(day, gaps, from) + '</section>';
  // תקלות: קודם סיכום לפי סוג, ואחריו כל המקרים
  const faults = [], kinds = new Map();
  day.forEach(r => { const w = fault(r); if (w) faults.push({what: w[0], cls: w[1], from: T(r), to: T(r)}); });
  gaps.forEach(g => faults.push({what: 'הבוט לא רץ יותר מ-11 דק׳', cls: 'bad', from: g[0], to: g[1]}));
  if (hours(D.engine) >= LATE) faults.push({what: `מנוע התחזית לא חישב תחזית חדשה יותר מ-${LATE} שעות`, cls: 'bad', from: D.engine.made, to: Date.now()});
  faults.sort((a, b) => b.to - a.to).forEach(f => { const k = kinds.get(f.what) || {...f, n: 0}; k.n++; kinds.set(f.what, k); });
  const when = f => `${esc(dayName(new Date(f.from)))} ${bdi(hm(new Date(f.from)))}${f.to > f.from ? '–' + bdi(hm(new Date(f.to))) : ''}`;
  h += '<section class="card"><h2>תקלות <span class="sub">24 השעות האחרונות</span></h2>' + (faults.length ? table('כל סוג תקלה: כמה פעמים קרה ומתי בפעם האחרונה', ['מה קרה', 'כמה פעמים', 'לאחרונה'], [...kinds.values()].map(k => `<tr><td class="${k.cls}">${esc(k.what)}</td><td>${bdi(k.n)}</td><td>${when(k)}</td></tr>`)) +
    `<details class="older" data-o="faults"><summary>כל המקרים</summary>${table('כל תקלה: מתי ומה קרה', ['מתי', 'מה קרה'], faults.map(f => `<tr><td>${when(f)}</td><td class="${f.cls}">${esc(f.what)}</td></tr>`))}</details>` : '<p class="none">לא היו תקלות.</p>') + '</section>';
  h += '<section class="card"><h2>הבדיקות האחרונות</h2>' + fold('checks', R.slice(-60).reverse(), 15, 'בדיקות', rs => table('כל בדיקה: שעה, תמונת המכ״ם, מה נמצא ומה הוחלט', ['שעה', 'מכ״ם', 'גיל', 'מקור', 'הגשם הקרוב', 'שלב', 'החלטה'], rs.map(r => `<tr><td>${bdi(hms(new Date(r.t)))}</td>` + (r.radar_err ? `<td colspan="6" class="bad">${esc(r.radar_err)}</td>` :
    `<td>${r.radar ? bdi(at(r.radar)) : '-'}</td><td>${r.radar ? esc(mins(age(r))) : '-'}</td><td${backup(r) ? ' class="mid"' : ''}>${!r.radar ? '-' : backup(r) ? 'גיבוי' : 'ראשי'}</td><td>${r.nearest15_km == null ? '-' : bdi(r.nearest15_km + ' ק״מ')}</td><td>${r.stage ? chip(SHORT[r.stage] || r.stage, r.stage) : '-'}</td><td>${r.sent ? '<b class="good">נשלחה התראה</b>' : r.live && !['pending', 'wait'].includes(r.live) ? 'נשלח עדכון' : esc(holdText(r.hold))}</td>`) + '</tr>'))) + '</section>';
  h += `<section class="card"><h2>כלי בקרה</h2><ul class="tools">${TOOLS.map(([u, name, why]) => `<li><a href="${esc(u)}" target="_blank" rel="noopener noreferrer">${esc(name)}</a><span>${esc(why)}</span></li>`).join('')}</ul></section></div>`;
  return h;
}
// הפעולות עצמן נעשות בשירותים שמפעילים את המערכת, ודורשות כניסה לחשבון שלך שם. לאתר הזה אין מפתחות להפעיל אותן
const TOOLS = [
  [REPO + '/actions/workflows/weather.yml', 'להריץ את הבוט עכשיו', 'בדף שנפתח לוחצים Run workflow, ואז על הכפתור הירוק. לרוב אין צורך: הוא רץ לבד כל 5 דקות. כדי לשלוח גם הודעת בדיקה לטלגרם, מסמנים את התיבה לפני הכפתור הירוק.'],
  [REPO + '/actions/workflows/forecast.yml', 'לחשב את התחזית מחדש', 'אותו כפתור, בדף של מנוע התחזית. גם הוא רץ לבד, כל חצי שעה.'],
  [REPO + '/actions', 'כל הריצות והשגיאות', 'היומן המלא של כל ריצה. סימן אדום: ריצה שנכשלה.'],
  ['https://console.cron-job.org/jobs', 'המתזמן של הבוט', 'אם הבוט לא רץ, מתחילים כאן: האם המשימה פעילה, ומה הייתה התשובה האחרונה.'],
  ['https://console.firebase.google.com/project/rain-private/firestore/databases/-default-/usage', 'המסד הפרטי', 'כמה נוצל מהמכסה היומית החינמית.'],
  [REPO + '/blob/main/notes/ARCHITECTURE.md', 'איך המערכת בנויה', 'כל החלקים, מה קורה כשמשהו נופל, ואיך חוזרים לגרסה קודמת.']
];
function strip(day, gaps, from) {
  const W = 720, H = 120, L = 30, now = Date.now(), x = t => L + (t - from) / (now - from) * (W - L - 6), y = m => 10 + Math.min(m, 30) / 30 * 78;
  let g = [0, 10, 20, 30].map(m => `<line x1="${L}" x2="${W - 6}" y1="${y(m)}" y2="${y(m)}" stroke="var(--line)"/><text class="ax" x="${L - 5}" y="${y(m) + 4}" text-anchor="end">${m}</text>`).join('');
  gaps.forEach(q => { g += `<rect x="${x(q[0]).toFixed(1)}" y="10" width="${Math.max(2, x(q[1]) - x(q[0])).toFixed(1)}" height="78" fill="var(--bad)" opacity=".18"/>`; });
  day.forEach(r => { const t = Date.parse(r.t), m = r.radar ? (t - Date.parse(r.radar)) / 60000 : 30, c = r.radar_err ? 'var(--bad)' : r.sent ? 'var(--accent)' : backup(r) ? 'var(--mid)' : 'var(--good)'; g += `<circle cx="${x(t).toFixed(1)}" cy="${y(m).toFixed(1)}" r="${r.sent ? 4.5 : 2.2}" fill="${c}"/>`; });
  for (let i = 0; i <= 6; i++) { const t = from + i / 6 * (now - from); g += `<text class="ax" x="${x(t).toFixed(1)}" y="${H - 6}" text-anchor="${i === 6 ? 'end' : i ? 'middle' : 'start'}">${esc(hm(new Date(t)))}</text>`; }
  return `<div class="chart scrollx"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="גיל תמונת המכ״ם בכל בדיקה ב-24 השעות האחרונות" style="direction:ltr">${g}</svg></div><p class="fc-note">כל נקודה היא בדיקה, והגובה הוא גיל תמונת המכ״ם בדקות. ירוק: תקין. צהוב: מכ״ם הגיבוי. אדום: אין מכ״ם או שהבוט לא רץ. כחול גדול: נשלחה התראה.</p>`;
}

// חיבור הכפתורים אחרי ציור
const seg = (id, set) => { const el = document.getElementById(id); if (el) el.onclick = e => { const b = e.target.closest('button'); if (b) set(b); }; };
export const after = {
  history: (D, redraw) => {
    seg('histSeg', b => { HF = b.dataset.f; store.set('histFilter', HF); redraw(); });
    const b = document.getElementById('histMore');
    if (b) b.onclick = () => { b.disabled = true; b.textContent = 'טוען…'; D.older(200); };
    if (b && document.querySelectorAll('#v-history .hday').length < 3) D.older(200);      // 80 ההודעות הראשונות הן לפעמים פחות מיומיים
  },
  stats: (D, redraw) => seg('statsSeg', b => { PANE = b.dataset.p; store.set('statsPane', PANE); redraw(); }),
  forecast: (D, redraw) => { seg('verSpan', b => { SPAN = b.dataset.k; store.set('verSpan', SPAN); redraw(); }); seg('verLead', b => { LEAD = b.dataset.k; store.set('verLead', LEAD); redraw(); }); }
};
