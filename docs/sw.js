// התראות גשם (7.4). הקובץ הזה רץ בטלפון גם כשהאתר סגור, ועושה רק שני דברים: מציג התראה שהגיעה, ופותח את האתר בלחיצה עליה.
// הוא לא שומר דפים ולא מתערב בטעינת האתר. מה כתוב בהתראה נקבע בבוט (rainbot/push.py)
'use strict';
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));

self.addEventListener('push', e => {
  if (!e.data && e.notification) return;                   // אייפון חדש: הטלפון מציג את ההתראה בעצמו
  let n = {};
  try { n = e.data.json().notification || {}; } catch (x) { /* חייבים להציג משהו, אחרת הטלפון מבטל את ההרשאה */ }
  e.waitUntil(self.registration.showNotification(n.title || 'גשם בגבעת שמואל', {
    body: n.body || '', lang: 'he', dir: 'rtl', tag: n.tag || 'rain', renotify: true,        // התראה חדשה מחליפה את הקודמת
    icon: 'icons/icon-192.png', badge: 'icons/badge-96.png'
  }));
});

self.addEventListener('notificationclick', e => {
  e.notification.close();
  const url = new URL('./#now', self.registration.scope).href;
  e.waitUntil(self.clients.matchAll({type: 'window', includeUncontrolled: true}).then(async list => {
    const open = list.find(c => !c.url.includes('report.html'));
    if (!open) return self.clients.openWindow(url);
    await open.focus();
    open.postMessage('now');
  }));
});
