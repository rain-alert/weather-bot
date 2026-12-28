// התראות גשם לטלפון (7.4): הכרטיס הראשון בלשונית "הגדרות". הבוט כותב את המפתח הציבורי ב-public.json (push), ובלעדיו הכרטיס לא מוצג.
// לכבות הכול: PUSH_ENABLED ב-rainbot/config.py. הדף רק כותב למסד, לאוסף push, ולא יכול לקרוא ממנו כלום (private/firestore.rules).
// נשלחים רק הכתובת והמפתחות שהדפדפן יצר להתראות ושעות ההשתקה (כתוב בפרטיות, בחלונית "אודות"), ורק אחרי לחיצה על "הפעלת התראות"
'use strict';
(() => {
  const DB = 'projects/rain-private/databases/(default)/documents', API = `https://firestore.googleapis.com/v1/${DB}:commit`;
  const FIRST = {night: false, shabbat: false, days: '', from: 480, to: 1020};     // from ו-to: דקות מחצות
  const card = $('pushCard'), box = $('pushBox'), msg = $('pushMsg');
  const can = 'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  const home = navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;
  let key = null, saved = store.get('push', null), step = '', work = Promise.resolve(), timer = 0;      // saved: {id, night, shabbat, days, from, to}
  if (saved && typeof saved.id !== 'string') saved = null;

  // ---------------------------------------------------------------- הרישום במסד
  const b64 = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  const bytes = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const idOf = async url => [...new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(url)))].map(x => x.toString(16).padStart(2, '0')).join('');
  const val = v => typeof v === 'boolean' ? {booleanValue: v} : typeof v === 'number' ? {integerValue: String(v)} : {stringValue: v};
  const prefs = () => Object.fromEntries(Object.keys(FIRST).map(k => [k, (saved || FIRST)[k] ?? FIRST[k]]));
  async function commit(write) {
    const stop = new AbortController(), late = setTimeout(() => stop.abort(), 15000);
    try {
      const r = await fetch(API, {method: 'POST', headers: {'content-type': 'application/json'}, body: JSON.stringify({writes: [write]}), signal: stop.signal});
      if (!r.ok) throw Error(r.status);
    } finally { clearTimeout(late); }
  }
  // fresh: טלפון שנרשם עכשיו. הבוט שולח לו הודעת אישור ואז מכבה את הסימון new. לכן שינוי בהגדרות לא נוגע ב-new,
  // אחרת מי שעונה מיד על השאלה על הלילה לא היה מקבל אישור. אם הרישום כבר לא קיים (403) הוא נכתב מחדש כולו
  async function write(sub, fresh) {
    const id = await idOf(sub.endpoint), all = {...prefs(), endpoint: sub.endpoint, p256dh: b64(sub.getKey('p256dh')), auth: b64(sub.getKey('auth')), new: fresh};
    const put = (x, more) => commit({update: {name: `${DB}/push/${id}`, fields: Object.fromEntries(Object.entries(x).map(([k, v]) => [k, val(v)]))}, ...more, updateTransforms: [{fieldPath: 'at', setToServerValue: 'REQUEST_TIME'}]});
    if (fresh) await put(all);
    else {
      const {new: _, ...rest} = all;
      await put(rest, {updateMask: {fieldPaths: Object.keys(rest)}}).catch(e => { if (e.message !== '403') throw e; return put(all); });
    }
    if (saved && saved.id !== id) commit({delete: `${DB}/push/${saved.id}`}).catch(() => {});          // הדפדפן החליף כתובת: הישנה נמחקת
    keep({...prefs(), id});
  }
  const keep = x => { saved = x; store.set('push', x); };

  async function subscribe() {
    await navigator.serviceWorker.register('sw.js', {updateViaCache: 'none'});
    const reg = await navigator.serviceWorker.ready, want = bytes(key);
    let sub = await reg.pushManager.getSubscription();
    const has = sub && sub.options && sub.options.applicationServerKey;
    if (has && b64(has) !== b64(want)) { await sub.unsubscribe(); sub = null; }
    return sub || reg.pushManager.subscribe({userVisibleOnly: true, applicationServerKey: want});
  }
  const current = async () => { const reg = await navigator.serviceWorker.getRegistration(); return reg ? reg.pushManager.getSubscription() : null; };

  // ---------------------------------------------------------------- הכרטיס
  const on = () => !!saved && can && Notification.permission === 'granted';
  const DAYS = ['א׳', 'ב׳', 'ג׳', 'ד׳', 'ה׳', 'ו׳', 'ש׳'], NAMES = ['ראשון', 'שני', 'שלישי', 'רביעי', 'חמישי', 'שישי', 'שבת'];
  const clock = m => `${String(Math.floor(m / 60)).padStart(2, '0')}:${String(m % 60).padStart(2, '0')}`;
  const row = (k, title, note, yes) => `<label class="pref"><span><b>${title}</b><small>${note}</small></span><input type="checkbox" role="switch" data-k="${k}"${yes ? ' checked' : ''}></label>`;
  const SHARE_IC = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 15V3.5M8 7l4-3.8L16 7M7 11H5.5v9.5h13V11H17"/></svg>';
  const VIEWS = {
    off: () => '<p>התראה לפני שגשם מגיע לגבעת שמואל, גם כשהאתר סגור.</p><button class="btn yes" type="button" data-do="on">הפעלת התראות</button><p class="fine">התראה יכולה לטעות, לאחר או לא להגיע.</p>',
    install: () => `<p>באייפון צריך קודם להוסיף את האתר למסך הבית:</p><ol><li>לוחצים על שיתוף ${SHARE_IC}</li><li>בוחרים "הוספה למסך הבית"</li><li>פותחים משם, ונכנסים שוב להגדרות</li></ol>`,
    old: () => '<p>האייפון הזה צריך עדכון: התראות עובדות מ-<bdi>iOS 16.4</bdi>.</p>',
    none: () => '<p>הדפדפן הזה לא תומך בהתראות. אפשר לנסות ב-<bdi>Chrome</bdi>.</p>',
    blocked: () => '<p>ההתראות חסומות. אפשר לאשר אותן בהגדרות של הטלפון או הדפדפן, ואז לחזור לכאן.</p>',
    busy: () => '<p>רגע…</p>',
    night: () => '<h4 tabindex="-1">להשתיק בלילה?</h4><p>בין <bdi>23:00</bdi> ל-<bdi>07:00</bdi></p><div class="two"><button class="btn yes" type="button" data-do="mute">כן, להשתיק</button><button class="btn" type="button" data-do="loud">לא, לשלוח תמיד</button></div>',
    set: () => {
      const p = prefs(), hours = !!p.days;
      return `<p class="good">ההתראות פועלות</p>${row('night', 'השתקה בלילה', '<bdi>23:00–07:00</bdi>', p.night)}${row('shabbat', 'השתקה בשבת', 'מכניסת השבת עד צאתה', p.shabbat)}${row('hours', 'השתקה בשעות קבועות', 'למשל בזמן העבודה', hours)}`
        + `<div class="hoursbox"${hours ? '' : ' hidden'}><div class="wdays" role="group" aria-label="באילו ימים">${DAYS.map((d, i) => `<button type="button" data-day="${i}" aria-label="${NAMES[i]}" aria-pressed="${p.days.includes(i)}">${d}</button>`).join('')}</div>`
        + `<div class="times"><label>מ- <input type="time" data-t="from" value="${clock(p.from)}"></label><label>עד <input type="time" data-t="to" value="${clock(p.to)}"></label></div></div>`
        + '<button class="btn stop" type="button" data-do="off">ביטול ההתראות</button>';
    }
  };
  function to(x, focus) {
    step = card.dataset.step = x;
    box.innerHTML = VIEWS[x]();
    if (focus) (box.querySelector(focus) || $('pushT')).focus({preventScroll: true});
  }
  const say = t => { msg.textContent = t; };
  const start = () => on() ? 'set' : can ? Notification.permission === 'denied' ? 'blocked' : 'off' : ios ? home ? 'old' : 'install' : 'none';

  const NET = 'לא נשמר, אין חיבור. אפשר לנסות שוב';
  async function turnOn() {
    say('');
    const asked = Notification.requestPermission();         // חייב להיות מיד בלחיצה, אחרת האייפון לא שואל
    to('busy');
    if (await asked !== 'granted') return to(start(), 'button');
    try { await write(await subscribe(), true); } catch (e) { to('off', 'button'); return say('ההרשמה לא הצליחה. אפשר לנסות שוב'); }
    to('night', 'h4');
  }
  async function turnOff() {
    const id = saved.id;
    to('busy');
    clearTimeout(timer); timer = 0; await work;              // שמירה שעוד רצה לא תרשום מחדש אחרי הביטול
    try { const sub = await current(); if (sub) await sub.unsubscribe(); } catch (e) { /* הרישום נמחק מהמסד בכל מקרה */ }
    try { await commit({delete: `${DB}/push/${id}`}); } catch (e) { /* הכתובת כבר לא פעילה, והבוט ימחק אותה בשליחה הבאה */ }
    keep(null); to(start(), 'button'); say('ההתראות בוטלו');
  }
  // שינוי נשמר לבד, אחרי רגע בלי לחיצות. עובד גם אם הבוט מחק את הרישום בינתיים (write)
  function change(x) {
    keep({...saved, ...x}); store.set('push_todo', true); say('שומר…');      // מי שסוגר מיד: יישמר בפתיחה הבאה
    clearTimeout(timer); timer = setTimeout(sync, 500);
  }
  function sync() {
    clearTimeout(timer); timer = 0;
    work = work.then(async () => {
      if (!saved) return;
      try { await write(await subscribe(), false); store.set('push_todo', false); if (!timer && step === 'set') say('נשמר'); } catch (e) { store.set('push_todo', true); if (step === 'set') say(NET); }
    });
    return work;
  }

  box.onclick = async e => {
    const act = e.target.closest('[data-do]'), day = e.target.closest('[data-day]');
    if (day) {
      const i = day.dataset.day, p = prefs(), days = p.days.includes(i) ? p.days.replace(i, '') : [...p.days, i].sort().join('');
      day.setAttribute('aria-pressed', days.includes(i));
      if (!days) { box.querySelector('[data-k=hours]').checked = false; box.querySelector('.hoursbox').hidden = true; }
      return change({days});
    }
    if (!act) return;
    if (act.dataset.do === 'on') return turnOn();
    if (act.dataset.do === 'off') return turnOff();
    change({night: act.dataset.do === 'mute'});
    to('set', '[data-k=night]');
  };
  box.onchange = e => {
    const {k, t} = e.target.dataset;
    if (k === 'hours') {
      const yes = e.target.checked, days = yes ? '01234' : '';
      box.querySelector('.hoursbox').hidden = !yes;
      box.querySelectorAll('[data-day]').forEach(b => b.setAttribute('aria-pressed', days.includes(b.dataset.day)));
      change({days});
    } else if (k) change({[k]: e.target.checked});
    else if (t && /^\d\d:\d\d/.test(e.target.value)) { const [h, m] = e.target.value.split(':'); change({[t]: h * 60 + +m}); }
  };
  // בכל כניסה ללשונית מציירים מחדש, חוץ מבאמצע ההרשמה
  SHOW.settings = () => { if (step !== 'busy' && step !== 'night') { if (!timer) say(''); to(start()); } };

  // ---------------------------------------------------------------- בכל פתיחה: הרישום עוד קיים, ובאותה כתובת
  async function check() {
    if (!saved || !can) return;
    if (Notification.permission !== 'granted') { keep(null); return SHOW.settings(); }
    const sub = await current();
    if (!sub || store.get('push_todo', false) || await idOf(sub.endpoint) !== saved.id) await sync();
  }
  if (can) navigator.serviceWorker.addEventListener('message', e => { if (e.data === 'now') { location.hash = 'now'; loadStatus(); } });

  window.drawPush = s => {
    const was = key;
    key = /^[\w-]{87}$/.test(s.push || '') ? s.push : null;
    card.hidden = !key;
    if (key && key !== was) { if (!step) to(start()); check().catch(() => {}); }
  };
  if (S) window.drawPush(S);
})();
