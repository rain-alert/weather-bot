// האתר האישי. כל הנתונים מגיעים מ-Firestore אחרי כניסה עם Google, והשרת בודק את ההרשאה בכל קריאה
// (private/firestore.rules). בקובץ הזה אין שום מידע פרטי, רק קוד תצוגה
import {initializeApp} from './vendor/firebase-app.js';
import {getAuth, GoogleAuthProvider, signInWithPopup, signOut, onAuthStateChanged, connectAuthEmulator} from './vendor/firebase-auth.js';
import {initializeFirestore, persistentLocalCache, persistentMultipleTabManager, memoryLocalCache, collection, query, where, orderBy, limit,
  startAfter, onSnapshot, doc, getDoc, getDocFromCache, getDocs, terminate, clearIndexedDbPersistence, connectFirestoreEmulator} from './vendor/firebase-firestore.js';
import {FIREBASE, PUBLIC_SITE, FORECAST, publicFile} from './config.js';
import {$, esc, bdi, hm, hms, dayKey, dayName, dayStart, ago, store, median, tgHtml, plainText, chip} from './util.js';
import * as Views from './views.js';
import * as Report from './report.js';

const EMU = window.EMULATOR || null;            // רק בבדיקות מקומיות (private/test)
const app = initializeApp(EMU ? {...FIREBASE, projectId: EMU.project} : FIREBASE);
let db;
try { db = initializeFirestore(app, {localCache: persistentLocalCache({tabManager: persistentMultipleTabManager()})}); }
catch (e) { db = initializeFirestore(app, {localCache: memoryLocalCache()}); }
const auth = getAuth(app);
if (EMU) { connectFirestoreEmulator(db, '127.0.0.1', EMU.firestore); connectAuthEmulator(auth, `http://127.0.0.1:${EMU.auth}`, {disableWarnings: true}); }

// ------------------------------------------------------------------ ניווט
const TABS = [
  ['messages', 'הודעות', '<path d="M21 12a8 8 0 0 1-11.6 7.1L4 20.5l1.4-5A8 8 0 1 1 21 12z"/>'],
  ['state', 'מצב', '<path d="M3 12h4l3-8 4 16 3-8h4"/>'],
  ['history', 'היסטוריה', '<path d="M3 12a9 9 0 1 0 3-6.7"/><path d="M3 4v5h5M12 8v4l3 2"/>'],
  ['stats', 'דיוק', '<path d="M4 20V10M10 20V4M16 20v-7M21 20H3"/>'],
  ['forecast', 'תחזיות', '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M3 10h18M8 3v4M16 3v4"/>'],
  ['activity', 'פעילות', '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>']
];
document.querySelectorAll('[data-nav]').forEach(n => {
  n.innerHTML = TABS.map(([k, label, ic]) => `<a href="#${k}" data-tab="${k}"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ic}</svg><span>${label}</span><i class="cnt" hidden></i></a>`).join('');
});
let TAB = 'messages';
function route() {
  const k = location.hash.slice(1);
  TAB = TABS.some(t => t[0] === k) ? k : 'messages';
  TABS.forEach(([x]) => { $('v-' + x).hidden = x !== TAB; });
  document.querySelectorAll('[data-tab]').forEach(a => a.dataset.tab === TAB ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current'));
  draw(TAB); site();
}
addEventListener('hashchange', () => { route(); scrollTo({top: 0}); });
$('theme').onclick = () => {
  const root = document.documentElement, dark = root.dataset.theme ? root.dataset.theme === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  root.dataset.theme = dark ? 'light' : 'dark';
  try { localStorage.setItem('theme', root.dataset.theme); } catch (e) {}
};

// ------------------------------------------------------------------ כניסה
const show = (inside) => {
  $('gate').hidden = inside; $('app').hidden = !inside; $('bottomNav').hidden = !inside;
  document.querySelector('.top [data-nav]').hidden = !inside;
};
const gate = (text, buttons = [], err = '') => {
  show(false); $('gateTxt').innerHTML = text; $('gateErr').textContent = err;
  $('login').hidden = !buttons.includes('login'); $('other').hidden = !buttons.includes('other');
};
async function login() {
  $('gateErr').textContent = '';
  const p = new GoogleAuthProvider(); p.setCustomParameters({prompt: 'select_account'});
  try { await signInWithPopup(auth, p); } catch (e) {
    const why = {'auth/popup-blocked': 'הדפדפן חסם את חלון הכניסה. אפשר חלונות קופצים לאתר הזה ונסה שוב.', 'auth/popup-closed-by-user': 'חלון הכניסה נסגר לפני הסיום.',
      'auth/cancelled-popup-request': '', 'auth/network-request-failed': 'אין חיבור לאינטרנט.', 'auth/unauthorized-domain': 'הכתובת הזו לא מאושרת לכניסה.'};
    $('gateErr').textContent = why[e.code] ?? `הכניסה לא הצליחה (${e.code || e.message}).`;
  }
}
$('login').onclick = login;
$('other').onclick = async () => { await signOut(auth); login(); };
$('logout').onclick = async () => {
  stopAll(); await signOut(auth);
  try { await terminate(db); await clearIndexedDbPersistence(db); } catch (e) {}   // המידע הפרטי לא נשאר במכשיר אחרי יציאה
  location.reload();
};

let stops = [], retry = null;
const stopAll = () => { stops.forEach(f => f()); stops = []; clearTimeout(retry); };
onAuthStateChanged(auth, user => {
  stopAll(); $('logout').hidden = !user;
  if (!user) return gate('האתר הזה פתוח רק לבעלים שלו.', ['login']);
  check();
});
// השרת מחליט: אם אין הרשאה, הקריאה הראשונה נכשלת והדף לא מציג כלום
async function check() {
  if (!$('app').hidden) return;
  gate('בודק הרשאה…');
  try { await getDoc(doc(db, 'state/status')); show(true); listen(); route(); }
  catch (e) {
    if (e.code === 'permission-denied') {
      gate('נכנסת, אבל לחשבון הזה אין הרשאה.<br>אם זו הכניסה הראשונה שלך, האישור מתבצע עכשיו והדף ייפתח לבד.', ['other']);
    } else gate('אין כרגע חיבור לשרת. מנסה שוב…');
    retry = setTimeout(check, 8000);
  }
}

// ------------------------------------------------------------------ הנתונים החיים
export const D = {msgs: new Map(), reports: [], status: null, memory: null, seasonSeed: null, memorySeed: null, verify: null, engine: null, site: null, rows: [], online: false, done: false, last: null, older: n => Messages.older(n)};
const json = s => { try { return JSON.parse(s.data().json); } catch (e) { return null; } };
const failed = what => e => { console.error(what, e.code || e); if (e.code === 'permission-denied') check(); };
let first = true;
function listen() {
  const late = {includeMetadataChanges: true};
  stops.push(onSnapshot(query(collection(db, 'messages'), orderBy('at', 'desc'), limit(80)), late, s => {
    D.online = !s.metadata.fromCache; liveLine();
    let fresh = 0;
    // יותר מ-80 הודעות מאז החיבור הקודם: מה שכבר נטען לא מתחבר לחדשות. מתחילים מהחדשות, והגלילה משלימה בלי חור באמצע
    const oldest = s.docs[s.docs.length - 1], gap = !s.metadata.fromCache && s.docs.length === 80 && D.msgs.size && !D.msgs.has(oldest.id);
    if (gap) {
      if (!first) fresh = s.docs.filter(d => !D.msgs.has(d.id)).length;
      D.msgs.clear(); D.last = oldest; D.done = false;
      s.docs.forEach(d => D.msgs.set(d.id, read(d)));
    }
    s.docChanges().forEach(c => {
      if (c.type === 'removed') return;             // נדחקה מ-80 האחרונות, לא נמחקה
      const m = read(c.doc);
      if (!first && !D.msgs.has(m.key) && c.type === 'added') fresh++;
      D.msgs.set(m.key, m);
    });
    D.last = D.last || oldest || null;
    if (s.docs.length < 80 && !s.metadata.fromCache) D.done = true;
    if (!s.metadata.fromCache) first = false;
    if (gap || s.docChanges().length) { Messages.changed(fresh); if (TAB === 'history') draw('history'); }
  }, failed('messages')));
  const one = (name, key, tabs) => stops.push(onSnapshot(doc(db, 'state', name), s => {
    if (s.exists()) { D[key] = json(s); if (name === 'status') liveLine(); if (tabs.includes(TAB)) draw(TAB); }
  }, failed(name)));
  one('status', 'status', ['state', 'history', 'stats', 'activity']);
  one('memory', 'memory', ['stats']);
  one('season_seed', 'seasonSeed', ['stats']);
  one('memory_seed', 'memorySeed', ['stats']);
  one('verify', 'verify', ['forecast']);
  stops.push(onSnapshot(query(collection(db, 'rows'), orderBy('at', 'desc'), limit(26)), s => {
    D.rows = s.docs.flatMap(d => (d.data().rows || []).map(x => { try { return JSON.parse(x); } catch (e) { return null; } })).filter(Boolean)
      .sort((a, b) => Date.parse(a.t) - Date.parse(b.t));
    if (TAB === 'activity') draw('activity');
  }, failed('rows')));
  stops.push(Report.listen(l => { D.reports = l; if (TAB === 'messages') draw(TAB); }, failed('reports')));
  const t = setInterval(engine, 10 * 60000), w = setInterval(site, 60000); stops.push(() => { clearInterval(t); clearInterval(w); }); engine();
}
// שתי הקריאות היחידות מחוץ למסד, ורק של קבצים ציבוריים: מתי האתר הציבורי התעדכן (עבר משם לכאן ב-7.3), ומתי התחזית חושבה
async function site() {
  if (TAB !== 'state' || document.hidden) return;
  let at = null;
  try { const r = await fetch(publicFile(Math.floor(Date.now() / 45000) % 5e5), {cache: 'no-store'}); if (r.ok) at = Date.parse((await r.json()).updated) || null; } catch (e) {}
  D.site = {at: at ? Math.max(at, (D.site && D.site.at) || 0) : D.site && D.site.at, failed: !at};
  if (TAB === 'state') draw('state');
}
async function engine() {
  if (D.engine && document.hidden) return;
  try { const x = await (await fetch(FORECAST, {cache: 'no-cache'})).json(); D.engine = {made: x.made * 1000, models: x.models.length, ims: !!x.ims_at, proof: x.proof}; }
  catch (e) { D.engine = D.engine || {}; }
  if (TAB === 'state' || TAB === 'activity') draw(TAB);
}
function read(d) {
  const x = d.data(), at = x.at.toDate();
  return {...x, key: d.id, at, ms: at.getTime(), storedAt: x.stored ? x.stored.toDate() : null, seenAt: x.seen && x.seen.toDate ? x.seen.toDate() : null};
}
function liveLine() {
  const s = D.status, age = s ? Math.round((Date.now() - Date.parse(s.updated)) / 60000) : null, stale = age == null || age > 25;
  document.querySelector('.live').dataset.on = D.online && !stale;
  $('liveTxt').textContent = !D.online ? 'מתחבר…' : stale ? `הבוט לא מעודכן · ${age == null ? '' : ago(age)}` : 'בזמן אמת';
  $('liveTxt').title = s ? `הבדיקה האחרונה של הבוט: ${hm(new Date(s.updated))}` : '';
  if (s) $('ver').innerHTML = `<bdi lang="en">G Weather</bdi> · גרסה ${bdi(s.version || '-')} · <a href="${esc(PUBLIC_SITE)}">האתר הציבורי</a>`;
}
setInterval(liveLine, 20000);

function draw(tab) {
  if (tab === 'messages') return Messages.draw();
  const v = $('v-' + tab), was = new Map([...v.querySelectorAll('details[data-o]')].map(x => [x.dataset.o, x.open]));
  v.innerHTML = Views[tab](D);
  v.querySelectorAll('details[data-o]').forEach(x => { if (was.has(x.dataset.o)) x.open = was.get(x.dataset.o); });      // מה שנפתח נשאר פתוח כשהנתונים מתעדכנים
  if (Views.after[tab]) Views.after[tab](D, () => draw(tab));
}

// ------------------------------------------------------------------ הודעות הטלגרם
const TYPE = {
  soon: ['גשם בדרך', 'early'], now: ['יורד עכשיו', 'now'], strong: ['גשם חזק', 'now'], update: ['עדכון זמן', 'rain'], cancel: ['בוטל', ''],
  end: ['נגמר', 'dry'], early: ['זיהוי מוקדם', ''], reply: ['תשובה לדיווח', ''], system: ['הודעת מערכת', '']
};
const PHOTO_IC = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><rect x="3" y="5" width="18" height="14" rx="3"/><circle cx="12" cy="12" r="3.5"/><path d="M8 5l1.5-2h5L16 5"/></svg>';
const photos = new Map();        // מזהה הודעה -> כתובת מקומית של התמונה, או null כשאין
const PICS_FROM = '2026-12-13', NO_PIC = PHOTO_IC + 'נשלחה עם תמונת מכ״ם (לא נשמרה)';      // להודעות מהיומן, מלפני התאריך הזה, אין תמונות במסד
// רק מה שהשתנה נכתב מחדש. כך תמונות לא מהבהבות, פרטים פתוחים לא נסגרים, ולחיצה לא הולכת לאיבוד כשנכנסת הודעה. parts: מפתח -> HTML
function patch(box, parts) {
  const old = new Map([...box.children].map(x => [x.dataset.k, x]));
  old.forEach((x, k) => { if (!parts.has(k)) x.remove(); });
  let at = box.firstElementChild;
  parts.forEach((h, k) => {
    const x = old.get(k);
    if (x && x.from === h) { if (x === at) at = at.nextElementSibling; else box.insertBefore(x, at); return; }
    const t = document.createElement('template'); t.innerHTML = h;
    const y = t.content.firstElementChild; y.dataset.k = k; y.from = h;
    if (x) { if (x.querySelector('details[open]')) y.querySelector('details').open = true; if (x === at) at = at.nextElementSibling; x.remove(); }
    box.insertBefore(y, at);
  });
}
const Messages = {
  type: 'all', q: '', day: '', found: new Map(), unseen: 0, loading: false, built: false, asked: new Set(),
  seen: store.get('seenMsg', 0), mark: null,
  build() {
    if (this.built) return; this.built = true;
    this.mark = this.seen;                         // מה שהגיע אחרי הביקור הקודם מסומן כחדש
    $('v-messages').innerHTML = `
      <div class="card tgbar">
        <div class="row"><div class="chips" id="types" role="group" aria-label="סינון לפי סוג"></div>
          <button class="iconbtn" id="mfind" type="button" aria-expanded="false" aria-controls="mfindBox" aria-label="חיפוש וסינון לפי תאריך"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/></svg></button></div>
        <div class="find" id="mfindBox">
          <label class="sr" for="mq">חיפוש בהודעות</label><input id="mq" type="search" placeholder="חיפוש בהודעות" autocomplete="off">
          <label class="sr" for="md">תאריך</label><input id="md" type="date" max="${dayKey(new Date())}">
          <button class="btn ghost" id="mclear" type="button" hidden>נקה סינון</button>
        </div>
        <p class="none" id="mcount" role="status"></p>
      </div>
      <div class="chat">
        <div class="chat-head">
          <div class="avatar" aria-hidden="true"><svg viewBox="0 0 32 32"><path d="M16 4C11.5 11 8 15 8 19.5a8 8 0 0 0 16 0C24 15 20.5 11 16 4z" fill="#fff"/></svg></div>
          <div><b>בוט הגשם</b><small id="tgSub"></small></div>
        </div>
        <div class="chat-body" id="chat" role="log" aria-live="polite" aria-label="הודעות הבוט בטלגרם" tabindex="0"></div>
        <button class="jump" id="jump" type="button" hidden></button>
        <div class="chat-foot"><button class="btn" type="button" data-report>☔ דיווח על גשם</button><span>ההודעות מוצגות כפי שטלגרם אישר אותן, ונכנסות לכאן ברגע השליחה.</span></div>
      </div>
      <dialog id="zoom" aria-label="תמונת המכ״ם"><img alt="תמונת המכ״ם שנשלחה עם ההודעה"><form method="dialog"><button class="btn">סגור</button></form></dialog>`;
    $('types').onclick = e => { const b = e.target.closest('button'); if (b) { this.type = b.dataset.k; this.filter(); } };
    let t; $('mq').oninput = e => { clearTimeout(t); t = setTimeout(() => { this.q = e.target.value.trim(); this.filter(); }, 250); };
    $('md').onchange = e => { this.day = e.target.value; this.filter(); };
    $('mclear').onclick = () => { this.type = 'all'; this.q = this.day = $('mq').value = $('md').value = ''; this.filter(); };
    $('mfind').onclick = () => { const o = $('mfindBox').classList.toggle('open'); $('mfind').setAttribute('aria-expanded', o); if (o) $('mq').focus(); };
    $('jump').onclick = () => { const c = $('chat'); c.scrollTop = c.scrollHeight; };
    $('chat').onscroll = () => { if (this.bottom()) { this.unseen = 0; this.jump(); } else if ($('chat').scrollTop < 80 && !this.filtering()) this.older(); };
    $('chat').onclick = e => {
      const im = e.target.closest('img[data-p]'); if (im) { $('zoom').querySelector('img').src = im.src; $('zoom').showModal(); return; }
      const r = e.target.closest('[data-to]'); if (r) { const t2 = document.getElementById('m' + r.dataset.to); if (t2) { t2.scrollIntoView({block: 'center', behavior: 'smooth'}); t2.classList.add('hit'); setTimeout(() => t2.classList.remove('hit'), 1600); } }
      const u = e.target.closest('[data-undo]'); if (u) Report.cancel(u.dataset.undo);
      if (e.target.closest('#more')) this.older();
    };
    // התמונות נטענות רק כשהן נכנסות למסך
    this.io = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { this.io.unobserve(e.target); this.photo(e.target.dataset.load); } }), {root: $('chat'), rootMargin: '300px'});
  },
  filtering() { return this.type !== 'all' || this.q || this.day; },
  bottom() { const c = $('chat'); return c.scrollHeight - c.scrollTop - c.clientHeight < 60; },
  list() {
    let l = [...(this.day ? new Map([...D.msgs, ...this.found]) : D.msgs).values()].sort((a, b) => a.ms - b.ms || (a.id || 0) - (b.id || 0));
    if (this.day) l = l.filter(m => dayKey(m.at) === this.day);
    if (this.type !== 'all') l = l.filter(m => m.type === this.type);
    if (this.q) { const w = this.q.toLowerCase(); l = l.filter(m => plainText(m.text).toLowerCase().includes(w)); }
    return l;
  },
  // סינון עובד על כל ההיסטוריה: תאריך נשלף ישירות, סוג וחיפוש טוענים את מה שעוד לא נטען
  async filter() {
    this.draw(true);
    if (this.day) {
      const a = dayStart(this.day), b = new Date(a.getTime() + 26 * 3600e3);
      try { (await getDocs(query(collection(db, 'messages'), where('at', '>=', a), where('at', '<', b), orderBy('at', 'desc'), limit(300)))).forEach(d => this.found.set(d.id, read(d))); } catch (e) { failed('day')(e); }
      this.draw(true);
    } else if (this.type !== 'all' || this.q) {
      const key = this.type + '|' + this.q;
      for (let i = 0; i < 12 && !D.done && key === this.type + '|' + this.q; i++) await this.older(300);
      this.draw(true);
    }
  },
  // ההודעות הקודמות, מהחדשה לישנה. גם דף ההיסטוריה טוען מכאן
  async older(n = 100) {
    if (this.loading || D.done || !D.last) return;
    this.loading = true;
    let s = null;
    try { s = await getDocs(query(collection(db, 'messages'), orderBy('at', 'desc'), startAfter(D.last), limit(n))); } catch (e) { failed('older')(e); }
    this.loading = false;
    if (!s) { const b = $('histMore'); if (b) { b.disabled = false; b.textContent = 'לא נטען. לנסות שוב'; } return; }
    s.forEach(d => { const m = read(d); D.msgs.set(m.key, m); });
    if (s.docs.length) D.last = s.docs[s.docs.length - 1];
    if (s.docs.length < n) D.done = true;
    if (TAB === 'history' || TAB === 'messages') draw(TAB);
  },
  changed(fresh) {
    const away = TAB !== 'messages' || document.hidden;
    if (fresh) { this.unseen += fresh; if (!away && this.bottom()) this.unseen = 0; }
    document.title = this.unseen ? `(${this.unseen}) הודעות חדשות · G Weather` : 'G Weather · האתר האישי';
    document.querySelectorAll('[data-tab=messages] .cnt').forEach(x => { x.hidden = !this.unseen || TAB === 'messages'; x.textContent = this.unseen; });
    if (TAB === 'messages') this.draw();
  },
  jump() {
    const b = $('jump'); b.hidden = this.bottom() || this.filtering();
    b.innerHTML = this.unseen ? `<b>${bdi(this.unseen)}</b> הודעות חדשות ↓` : '↓ להודעה האחרונה';
  },
  bubble(m) {
    if (m.site) return Report.bubble(m);
    if (m.pub) return `<div class="msg fam"><span class="who">האתר הציבורי</span>☔ יורד גשם${m.n > 1 ? ` · ${bdi(m.n)} דיווחים, האחרון ב-${bdi(hm(new Date(m.last)))}` : ''}<time>${bdi(hm(m.at))}</time></div>`;
    if (m.me) return `<div class="msg ${m.family ? 'fam' : 'me'}"><span class="who">${m.family ? 'משפחה' : 'אתה'}</span>${esc(m.family ? '☔ יורד גשם (כפתור המשפחה)' : m.kind === 'rain' ? 'גשם' : 'יבש')}<time>${bdi(hm(m.at))}</time></div>`;
    const [name, cls] = TYPE[m.type] || TYPE.system, isNew = this.mark && m.ms > this.mark, up = m.reply_to && (D.msgs.get(String(m.reply_to)) || this.found.get(String(m.reply_to)));
    const pic = !m.photo ? '' : m.confirmed === 'log' && dayKey(m.at) < PICS_FROM ? `<div class="photo">${NO_PIC}</div>` : `<div class="shot" data-load="${esc(m.key)}">${PHOTO_IC}טוען תמונה…</div>`;
    const quote = m.reply_to || m.kind === 'update' ? `<button type="button" class="reply" ${up ? `data-to="${esc(up.key)}"` : 'disabled'}>${up ? 'בתשובה ל: ' + esc(plainText(up.text).split('\n')[0].slice(0, 60)) : 'עדכון להתראה הקודמת'}</button>` : '';
    const ok = m.confirmed === 'yes', lag = m.storedAt && ok ? (m.storedAt - m.at) / 1000 : null, t = [];
    if (m.radar) t.push(['תמונת המכ״ם נמדדה', hm(new Date(m.radar))]);
    if (m.seenAt) t.push(['הבוט ניתח', hms(m.seenAt)]);
    t.push([ok ? 'טלגרם אישר' : 'נשלחה', hms(m.at)]);
    if (lag != null && lag < 3600) t.push(['נכנסה לאתר', lag < 2 ? 'תוך פחות מ-2 שנ׳' : `אחרי ${Math.round(lag)} שנ׳`]);
    if (m.stage) t.push(['שלב', Views.SHORT[m.stage] || m.stage]);
    if (Array.isArray(m.eta) && m.stage !== 'now') t.push(['זמן הגעה לפי המכ״ם', `${m.eta[0]}–${m.eta[1]} דק׳`]);
    if (m.src) t.push(['מקור', m.src === 'ims' ? 'השירות המטאורולוגי' : m.src === 'rainviewer' ? 'RainViewer (גיבוי)' : m.src]);
    if (m.id) t.push(['מספר בטלגרם', m.id]);
    if (m.confirmed === 'log') t.push(['מקור ההודעה', 'יומן הבוט, מלפני החיבור לאתר']);
    return `<article class="msg${isNew ? ' new' : ''}" id="m${esc(m.key)}"><div class="mh">${chip(name, cls)}${isNew ? '<span class="tagnew">חדש</span>' : ''}</div>${pic}${quote}${tgHtml(m.text, m.kind === 'reply' && !/<\w/.test(m.text))}` +
      `<details><summary>${m.confirmed === 'no' ? '<span class="mid">טלגרם לא אישר בזמן · </span>' : ''}<span class="dt">פרטים</span> · <time datetime="${m.at.toISOString()}">${bdi(hm(m.at))}</time></summary><dl>${t.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${bdi(v)}</dd></div>`).join('')}</dl></details></article>`;
  },
  draw(reset) {
    this.build();
    const l = this.list(), n = {}, box = $('chat'), stick = reset || !box.childElementCount || this.bottom();
    D.msgs.forEach(m => { n[m.type] = (n[m.type] || 0) + 1; });
    $('types').innerHTML = [['all', 'הכל'], ...Object.keys(TYPE).filter(k => n[k]).map(k => [k, TYPE[k][0]])].map(([k, x]) => `<button type="button" data-k="${k}" aria-pressed="${k === this.type}">${esc(x)}</button>`).join('');
    $('mclear').hidden = !this.filtering();
    // הדיווחים שלך, של המשפחה ומהאתר הציבורי, באותו רצף (סוג ושעה בלבד). דיווח מהאתר הזה מופיע בשעה שנשלח, עם מה שהבוט ענה
    let rep = [];
    if (this.type === 'all' && !this.q && (l.length || D.reports.length)) {
      const from = this.day || !l.length ? 0 : l[0].ms - 3600e3;
      rep = (((D.status || {}).learning || {}).user || []).filter(x => x.t && x.src !== 'site' && (x.kind === 'rain' || x.kind === 'dry')).map(x => ({me: 1, at: new Date(x.t), ms: Date.parse(x.t), kind: x.kind, family: x.src === 'family', pub: x.pub, n: x.n, last: x.last}))
        .concat(D.reports).filter(x => x.ms >= from && (!this.day || dayKey(x.at) === this.day));
    }
    const all = l.concat(rep).sort((a, b) => a.ms - b.ms);
    $('mcount').textContent = this.filtering() ? (l.length ? `${l.length} הודעות מתאימות${D.done || this.day ? '' : ', טוען עוד…'}` : D.done || this.day ? 'אין הודעות שמתאימות לסינון.' : 'מחפש…') : '';
    const parts = new Map(), add = (k, h) => { while (parts.has(k)) k += '+'; parts.set(k, h); };
    let cur = null, line = false;
    if (!D.done && !this.filtering()) add('more', '<button type="button" class="chip morebtn" id="more">הודעות קודמות</button>');
    if (!all.length && !this.filtering()) add('none', '<p class="chat-note">עוד אין הודעות.</p>');
    all.forEach(m => {
      const k = dayKey(m.at);
      if (k !== cur) { add('d' + k, `<div class="chat-day">${esc(dayName(m.at))}</div>`); cur = k; }
      if (!line && this.mark && m.ms > this.mark && !m.me && !this.filtering()) { add('line', '<div class="newline"><span>הודעות חדשות</span></div>'); line = true; }
      add(m.site ? 's' + m.id : m.me ? `r${m.ms}${m.kind}` : 'm' + m.key, this.bubble(m));
    });
    this.keep(() => patch(box, parts), stick);
    this.lazy();
    const last = this.latest();
    $('tgSub').textContent = last ? `הודעה אחרונה ${ago(Math.round((Date.now() - last.ms) / 60000))}` : '';
    this.jump(); this.saw();
  },
  latest() { let b = null; D.msgs.forEach(m => { if (!b || m.ms > b.ms) b = m; }); return b; },
  saw() { const m = this.latest(); if (m && TAB === 'messages' && !document.hidden) { this.seen = m.ms; store.set('seenMsg', m.ms); if (!this.mark) this.mark = m.ms; } },
  // מי שקורא הודעות ישנות: מה שעל המסך נשאר במקום גם כשנוספות הודעות מעליו או מתחתיו. מי שבסוף נשאר בסוף
  keep(change, stick = this.bottom()) {
    const box = $('chat'), y = x => x.getBoundingClientRect().top - box.getBoundingClientRect().top;
    const seen = stick ? null : [...box.querySelectorAll('article.msg')].find(x => y(x) + x.offsetHeight > 0), was = seen && y(seen);
    change();
    const same = seen && document.getElementById(seen.id);
    if (stick) box.scrollTop = box.scrollHeight; else if (same) box.scrollTop += y(same) - was;
  },
  lazy() { $('chat').querySelectorAll('[data-load]').forEach(x => photos.has(x.dataset.load) ? this.show(x) : this.io.observe(x)); },
  async photo(id) {
    if (!id || this.asked.has(id)) return;
    this.asked.add(id);
    const ref = doc(db, 'photos', id), m = D.msgs.get(id);
    let s = null, wait = 0;
    try { s = await getDocFromCache(ref); } catch (e) {}
    if (!s || !s.exists()) try { s = await getDoc(ref); } catch (e) { wait = 8000; }                  // אין חיבור: ננסה שוב
    if (!wait && !s.exists() && m && Date.now() - m.ms < 120000) wait = 1500;                          // התמונה נכתבת רגע אחרי הטקסט
    if (!wait) { const x = s.data(); photos.set(id, x ? URL.createObjectURL(new Blob([x.data.toUint8Array()], {type: x.mime || 'image/png'})) : null); }
    this.asked.delete(id);
    if (wait) setTimeout(() => this.lazy(), wait); else this.lazy();
  },
  // המקום של התמונה שמור מראש, ולכן שום דבר לא זז כשהיא נטענת
  show(el) {
    const url = photos.get(el.dataset.load);
    el.removeAttribute('data-load');
    if (!url) { this.keep(() => { el.className = 'photo'; el.innerHTML = NO_PIC; }); return; }
    const im = new Image();
    im.className = 'pic'; im.dataset.p = ''; im.alt = 'תמונת מכ״ם שנשלחה עם ההודעה'; im.src = url;
    el.replaceChildren(im);
  }
};
// אחרי שליחה: ההודעות, בלי סינון, והדיווח בסוף
Report.setup(db, () => {
  Messages.build();
  if (Messages.filtering()) $('mclear').click();
  if (TAB === 'messages') Messages.draw(true); else location.hash = 'messages';
});
document.addEventListener('visibilitychange', () => { if (!document.hidden && TAB === 'messages' && Messages.built) { if (Messages.bottom()) Messages.unseen = 0; Messages.changed(0); } });
window.privateData = D;          // לבדיקות
