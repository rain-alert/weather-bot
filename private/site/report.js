// דיווח "ירד אצלי גשם": עכשיו, לפני כמה דקות, או בשעה מסוימת ביממה האחרונה. הדף יוצר מסמך ב-reports, הבוט קורא אותו בבדיקה
// הבאה (rainbot/site_reports.py) וכותב בו מה הוא עשה איתו. מה מותר לדפדפן ליצור: private/firestore.rules
import {collection, doc, limit, onSnapshot, orderBy, query, serverTimestamp, setDoc, Timestamp} from './vendor/firebase-firestore.js';
import {$, atTime, bdi, dayKey, dayName, esc, hm} from './util.js';

const CANCEL_H = 12;          // כמו UNDO_MAX_H בבוט
const RESULT = {
  onset: 'נקלט כתחילת הגשם', radar_already: 'נקלט. המכ״ם ראה את הגשם הזה, והשעה שלך נשמרה', continued: 'נקלט. זה אותו גשם שכבר דווח',
  saved: 'נקלט במדד הדיוק ובזיכרון של הבוט', undone: 'בוטל', late: 'לא נקלט: עברו יותר מיומיים', failed: 'לא נקלט בגלל תקלה'
};
const MODES = [['now', 'עכשיו'], ['ago', 'לפני כמה דקות'], ['hour', 'בשעה מסוימת']];
let db, sent;

// המסך של הדיווח. onSent נקרא כשנשלח דיווח
export function setup(database, onSent) {
  db = database; sent = onSent;
  const d = document.createElement('dialog');
  d.id = 'rep'; d.className = 'rep'; d.setAttribute('aria-labelledby', 'repT');
  d.innerHTML = `<form method="dialog"><h2 id="repT">מתי התחיל לרדת אצלך?</h2>
    <div class="when" role="radiogroup" aria-labelledby="repT">${MODES.map(([k, l]) => `<label><input type="radio" name="when" value="${k}"><span>${l}</span></label>`).join('')}</div>
    <p data-on="ago"><label for="repM">לפני כמה דקות</label><select id="repM"><option value="5" data-about>בערך 5 דקות</option><optgroup label="בדיוק">${
      Array.from({length: 60}, (_, i) => `<option value="${i + 1}">${i ? i + 1 + ' דקות' : 'דקה אחת'}</option>`).join('')}</optgroup></select></p>
    <p data-on="hour"><label for="repH">השעה שבה התחיל</label><input id="repH" type="time" required></p>
    <p class="sum" id="repS" role="status"></p><p class="err" id="repE" role="alert"></p>
    <p class="act"><button class="btn" id="repGo" type="submit">שליחה</button><button class="btn ghost" id="repX" type="button">סגירה</button></p></form>`;
  document.body.append(d);
  d.querySelector('form').onsubmit = e => { e.preventDefault(); send(); };
  d.oninput = show;
  $('repX').onclick = () => d.close();
  d.onclick = e => { if (e.target === d) d.close(); };                       // לחיצה מחוץ לחלון
  document.addEventListener('click', e => { if (e.target.closest('[data-report]')) open(); });
  setInterval(() => { if (d.open) show(); }, 5000);
}

function open(error = '') {
  if (!error) { document.querySelector('[name=when][value=now]').checked = true; $('repM').selectedIndex = 0; $('repH').value = hm(new Date()); }
  $('repE').textContent = error;
  show();
  if (!$('rep').open) $('rep').showModal();
}

// מה נבחר: {mode, about, t}. שעה שעוד לא הגיעה היום היא של אתמול
function chosen() {
  const mode = document.querySelector('[name=when]:checked').value, now = new Date();
  if (mode === 'now') return {mode, about: false, t: now};
  if (mode === 'ago') return {mode, about: 'about' in $('repM').selectedOptions[0].dataset, t: new Date(now - $('repM').value * 60000)};
  const h = $('repH').value, today = h && atTime(dayKey(now), h);
  return {mode, about: false, t: h ? today <= now ? today : atTime(dayKey(new Date(now - 864e5)), h) : null};
}
const when = (t, about, from) => `${dayKey(t) === dayKey(from) ? '' : dayName(t) + ' '}${about ? 'בערך ' : ''}ב-${bdi(hm(t))}`;

function show() {
  const c = chosen();
  document.querySelectorAll('#rep [data-on]').forEach(x => { x.hidden = x.dataset.on !== c.mode; });
  $('repH').disabled = c.mode !== 'hour';
  $('repS').innerHTML = !c.t ? '' : c.mode === 'now' ? `יורד עכשיו, ${bdi(hm(c.t))}` : `התחיל לרדת ${dayKey(c.t) === dayKey(new Date()) ? 'היום ' : ''}${when(c.t, c.about, new Date())}`;
}

function send() {
  const {mode, about, t} = chosen();
  if (!t) return;
  write({kind: 'rain', t: Timestamp.fromDate(t), mode, about})
    .catch(e => { console.error('report', e.code || e); open('הדיווח לא התקבל. אם השעון בטלפון לא מדויק, צריך לתקן אותו ולשלוח שוב.'); });
  $('rep').close(); sent();
}
const write = d => setDoc(doc(collection(db, 'reports')), {...d, at: serverTimestamp(), done: false});
export const cancel = id => write({kind: 'undo', of: id}).catch(e => console.error('undo', e.code || e));

// הדיווחים האחרונים, מהישן לחדש. מתעדכן מיד כשנשלח דיווח, כשהשרת קיבל אותו וכשהבוט ענה
export function listen(changed, failed) {
  return onSnapshot(query(collection(db, 'reports'), orderBy('at', 'desc'), limit(80)), {includeMetadataChanges: true}, s => {
    const all = s.docs.map(x => ({id: x.id, waits: x.metadata.hasPendingWrites, ...x.data({serverTimestamps: 'estimate'})})), undo = new Map(all.filter(x => x.kind === 'undo' && !x.done).map(x => [x.of, x]));
    // עד שהשרת עונה השעה מעוגלת למטה לשנייה שלמה. בלי ההשלמה, דיווח חדש היה מופיע לפני דיווח מאותה שנייה
    changed(all.filter(x => x.kind === 'rain').map(x => ({...x, site: 1, me: 1, t: x.t.toDate(), at: x.at.toDate(), ms: x.at.toMillis() + (x.waits ? 999 : 0), undo: undo.has(x.id), waits: x.waits || !!(undo.get(x.id) || {}).waits})).reverse());
  }, failed);
}

export function bubble(r) {
  const state = r.undo ? 'מבטל…' : r.result ? RESULT[r.result] || 'נקלט' : r.waits ? 'שולח…' : 'נשלח. הבוט יקלוט אותו בבדיקה הבאה, תוך כ-5 דקות';
  const can = !r.waits && !r.undo && !['undone', 'late', 'failed'].includes(r.result) && Date.now() - r.ms < CANCEL_H * 3600e3;
  return `<div class="msg me${r.result === 'undone' ? ' off' : ''}"><span class="who">אתה</span>☔ ${r.mode === 'now' ? 'יורד גשם עכשיו' : `התחיל לרדת ${when(r.t, r.about, r.at)}`}` +
    `<small class="got">${esc(state)}</small><span class="end">${can ? `<button type="button" data-undo="${esc(r.id)}">ביטול</button>` : ''}<time>${bdi(hm(r.at))}</time></span></div>`;
}
