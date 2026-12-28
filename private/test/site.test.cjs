// האתר האישי בדפדפן אמיתי, מול מסד וכניסה מקומיים (האמולטורים של Firebase), עם אותם כללים ואותן כותרות אבטחה כמו באתר האמיתי.
// הנתונים נכתבים דרך הקוד של הבוט (seed.py). רץ מתוך: npm run site
const {chromium, devices} = require('playwright'), {execFileSync, spawn} = require('child_process'), http = require('http'), fs = require('fs'), os = require('os'), path = require('path');
const ROOT = path.join(__dirname, '..', '..'), FS = 8080, AUTH = 9099, PROJECT = 'demo-rain', py = (...a) => execFileSync('python3', a, {cwd: ROOT, encoding: 'utf8', env: {...process.env, FIRESTORE_EMULATOR_HOST: `127.0.0.1:${FS}`, FIREBASE_PROJECT: PROJECT}});
const TYPE = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.png': 'image/png'};
let bad = 0, good = 0;
const ok = (name, v, info = '') => { if (v) good++; else { bad++; console.log('✗', name, info); } };
const text = (p, s) => p.innerText(s).then(t => t.replace(/\s+/g, ' ').trim());
const rules = uid => fetch(`http://127.0.0.1:${FS}/emulator/v1/projects/${PROJECT}:securityRules`, {method: 'PUT', headers: {'content-type': 'application/json'},
  body: JSON.stringify({rules: {files: [{name: 'firestore.rules', content: fs.readFileSync(path.join(__dirname, '..', 'firestore.rules'), 'utf8').replaceAll('__OWNER_UID__', uid)}]}})}).then(r => { if (!r.ok) throw Error('rules ' + r.status); });

(async () => {
  // כל סיבה שהבוט כותב כשהוא לא שולח מופיעה באתר במילים, ולא בשם שלה בקוד
  const source = f => fs.readFileSync(path.join(ROOT, f), 'utf8'), said = source('private/site/views.js').match(/HOLD = \{([\s\S]*?)\n\};/)[1];
  const holds = new Set(['main', 'alerts'].flatMap(f => [...source(`rainbot/${f}.py`).matchAll(/(?:False, |"hold"\] = |"hold": |else \(None, )"([a-z_]+)"(?!:)/g)].map(m => m[1])));
  ok('לכל סיבה יש מילים', holds.size >= 12 && [...holds].every(k => new RegExp(`\\b${k}: '`).test(said)), [...holds].filter(k => !new RegExp(`\\b${k}: '`).test(said)).join(' ') || holds.size);
  await rules('none');
  const seed = JSON.parse(py('private/test/seed.py', 'fill')), dir = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'site-')), 'site');
  py('scripts/private_bundle.py', dir);
  const csp = py('-c', "import sys; sys.path[:0] = ['scripts']; import private_setup; print(private_setup.CSP.format(p='demo-rain'))").trim().replace("connect-src 'self'", "connect-src 'self' http://127.0.0.1:*");
  const server = http.createServer((q, r) => fs.readFile(path.join(dir, q.url.split('?')[0] === '/' ? 'index.html' : decodeURIComponent(q.url.split('?')[0])), (e, b) => {
    r.writeHead(e ? 404 : 200, {'content-type': TYPE[path.extname(q.url.split('?')[0])] || 'text/html', 'content-security-policy': csp}); r.end(e ? '' : b);
  }));
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const url = `http://127.0.0.1:${server.address().port}/`, browser = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {});
  async function open(sub, opt = {}) {
    const c = await browser.newContext({...(opt.phone ? devices['iPhone 13'] : {viewport: {width: 1200, height: 900}}), locale: 'he-IL', timezoneId: 'Asia/Jerusalem', colorScheme: opt.dark ? 'dark' : 'light'}), p = await c.newPage(), errs = [];
    p.setDefaultTimeout(10000);
    await p.addInitScript(e => { window.EMULATOR = e; }, {project: PROJECT, firestore: FS, auth: AUTH});
    await p.route(u => /^http/.test(u.protocol) && u.hostname !== '127.0.0.1', r => r.abort());      // הקוד של חלון הכניסה של Google: לא צריך אותו כאן
    await p.route('https://raw.githubusercontent.com/**', r => r.fulfill({headers: {'access-control-allow-origin': '*'}, json: /\/rain-alert\/weather-bot\/status\/public\.json$/i.test(r.request().url()) ? {updated: new Date(Date.now() - 3 * 60000).toISOString()} : {made: Math.round(Date.now() / 1000) - 25 * 60, models: Array(10).fill({}), ims_at: 1,
      proof: {from: '2026-10-13', to: '2026-12-26', yes: [200, 170], maybe: [100, 40], no: [700, 693]}}}));
    p.on('pageerror', e => errs.push(e.message));
    p.on('console', m => { if (m.type() === 'error' && (m.location().url || url).startsWith('http://127.') && !(opt.stranger && /permission|403/i.test(m.text())) && !/ERR_INTERNET_DISCONNECTED|cleardot\.gif/.test(m.text())) errs.push(m.text()); });
    p.end = async name => { ok(`${name}: בלי שגיאות`, !errs.length, errs.slice(0, 3).join(' | ')); await c.close(); };
    p.uid = null;
    await p.goto(url + (opt.hash || ''));
    await p.waitForSelector('#login:not([hidden])');
    ok('לפני כניסה: רק כפתור כניסה', await p.isHidden('#app') && !(await p.innerHTML('#app')).includes('msg'));
    // כניסה עם Google מול האמולטור, במקום החלון של Google
    if (sub) p.uid = await p.evaluate(async s => {
      const A = await import('/vendor/firebase-auth.js'), F = await import('/vendor/firebase-app.js');
      return (await A.signInWithCredential(A.getAuth(F.getApp()), A.GoogleAuthProvider.credential(JSON.stringify({sub: s, email: s + '@example.com', email_verified: true})))).user.uid;
    }, sub);
    return p;
  }
  const inside = p => p.waitForSelector('#app:not([hidden])', {timeout: 20000});
  const bubbles = p => p.$$eval('#chat .msg', x => x.length);
  const wide = p => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth);

  // --- הרשאות: חשבון שלא אושר לא רואה כלום, והדף נפתח לבד כשהבעלים נקבע
  let p = await open('owner', {stranger: true});
  await p.waitForFunction(() => document.getElementById('gateTxt').innerText.includes('אין הרשאה'));
  ok('לפני שנקבע בעלים: נעול', await p.isHidden('#app') && !(await p.content()).includes('גבעת שמואל'));
  await rules(p.uid);
  await inside(p);
  ok('אחרי שנקבע: נפתח לבד', true);
  await p.end('כניסה ראשונה');
  p = await open('someone-else', {stranger: true});
  await p.waitForFunction(() => document.getElementById('gateTxt').innerText.includes('אין הרשאה'));
  ok('חשבון אחר: לא רואה כלום', await p.isHidden('#app') && !(await p.content()).includes('גבעת שמואל'));
  await p.end('חשבון אחר');

  // --- ההודעות
  p = await open('owner'); await inside(p);
  await p.waitForFunction(() => document.querySelectorAll('#chat .msg').length >= 80);
  ok('80 ההודעות האחרונות', await p.$$eval('#chat article.msg', x => x.length) === 80, await bubbles(p));
  const web = await p.$$eval('#chat .msg.fam', x => x.map(i => i.innerText.replace(/\s+/g, ' ').trim()));
  ok('הדיווחים מהאתר הציבורי: בועה אחת לגשם, בנפרד מהמשפחה', web.filter(t => /^האתר הציבורי ?☔ יורד גשם · 3 דיווחים, האחרון ב-\d\d:\d\d ?\d\d:\d\d$/.test(t)).length === 1 && web.filter(t => t.startsWith('משפחה')).length === 1, web.join('|'));
  ok('נגלל להודעה האחרונה', await p.$eval('#chat', c => c.scrollHeight - c.scrollTop - c.clientHeight < 60));
  const times = await p.$$eval('#chat article.msg time', x => x.map(t => Date.parse(t.getAttribute('datetime'))));
  ok('סדר כרונולוגי', times.every((t, i) => !i || t >= times[i - 1]));
  ok('פרטי ההודעה', (await p.$eval('#chat article.msg:last-child', x => x.querySelector('dl').textContent)).includes('טלגרם אישר'));
  await p.waitForFunction(() => document.querySelectorAll('#chat img.pic').length > 0);
  await p.$$eval('#chat img.pic', x => x[x.length - 1].scrollIntoView({block: 'center'}));
  await p.locator('#chat img.pic').last().click();
  const zoomed = () => p.waitForFunction(() => { const d = document.getElementById('zoom'); return d.open && d.querySelector('img').naturalWidth === 900; }, null, {timeout: 4000}).then(() => true, () => false);
  ok('הגדלת תמונה', await zoomed(), await p.$eval('#zoom', d => `open ${d.open}, ${d.querySelector('img').src.slice(0, 5)} ${d.querySelector('img').naturalWidth}`));
  await p.keyboard.press('Escape');
  ok('סגירת התמונה', !await p.$eval('#zoom', d => d.open));
  ok('עדכון מקושר להתראה', await p.$$eval('#chat .reply[data-to]', x => x.length) > 0);
  await p.$eval('#chat', c => { c.scrollTop = 0; });
  await p.waitForFunction(n => document.querySelectorAll('#chat article.msg').length === n, seed.messages);
  ok('גלילה למעלה טוענת את כל הישנות', !await p.$('#more'));
  const code = await p.$eval('#m999', x => x.innerHTML);
  ok('קוד בתוך הודעה לא רץ', code.includes('<b>מודגש</b>') && !/onerror|<script|javascript:/i.test(code) && !await p.evaluate(() => window.HACKED), code.slice(0, 200));

  // --- סינון וחיפוש
  await p.click('#types [data-k=cancel]');
  await p.waitForFunction(() => /הודעות מתאימות$/.test(document.getElementById('mcount').textContent));
  ok('סינון לפי סוג', await bubbles(p) > 0 && await p.$$eval('#chat .mh .badge', x => x.every(b => b.textContent === 'בוטל')));
  await p.click('#mclear');
  await p.fill('#mq', 'מודגש');
  await p.waitForFunction(() => document.querySelectorAll('#chat .msg').length === 1);
  ok('חיפוש', (await text(p, '#mcount')).startsWith('1 '));
  await p.fill('#mq', 'אין מילה כזאת');
  await p.waitForFunction(() => document.getElementById('mcount').textContent === 'אין הודעות שמתאימות לסינון.');
  await p.click('#mclear');
  const day = seed.last.slice(0, 10);
  await p.fill('#md', day);
  await p.waitForFunction(() => /הודעות מתאימות$/.test(document.getElementById('mcount').textContent));
  ok('סינון לפי תאריך', await p.$$eval('#chat article.msg time', (x, d) => x.length > 0 && x.every(t => new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Jerusalem'}).format(new Date(t.getAttribute('datetime'))) === d), day));
  await p.click('#mclear');
  await p.waitForFunction(n => document.querySelectorAll('#chat article.msg').length === n, seed.messages);

  // --- הודעה חדשה, בזמן שהדף פתוח
  const live = () => { const c = spawn('python3', ['private/test/seed.py', 'send'], {cwd: ROOT, env: {...process.env, FIRESTORE_EMULATOR_HOST: `127.0.0.1:${FS}`, FIREBASE_PROJECT: PROJECT}}); return new Promise(done => c.stdout.once('data', d => done(+d))); };
  await p.evaluate(() => { new MutationObserver(() => { if (document.getElementById('m5001') && !window.CAME) window.CAME = Date.now(); }).observe(document.getElementById('chat'), {childList: true, subtree: true}); });
  const sent = await live();
  await p.waitForSelector('#m5002');
  const took = await p.evaluate(() => window.CAME) - sent;
  ok('הודעה חדשה מופיעה תוך פחות משנייה', took < 1000, took + ' ms');
  ok('מסומנת כחדשה, מתחת לקו', await p.$eval('#m5001', x => x.classList.contains('new') && !!x.querySelector('.tagnew')) && !!await p.$('.newline'));
  ok('העדכון מקושר אליה', await p.$eval('#m5002 .reply', x => x.dataset.to === '5001'));
  await p.waitForFunction(() => document.querySelector('#m5001 img.pic'));
  ok('הדף נגלל אליה', await p.$eval('#chat', c => c.scrollHeight - c.scrollTop - c.clientHeight < 60));
  console.log(`הודעה חדשה הופיעה בדף ${took} אלפיות שנייה אחרי שטלגרם אישר`);

  // --- הודעה שנכנסת באמצע קריאה: התמונה והפרטים שנפתחו נשארים, שום דבר לא זז, והלחיצה לא הולכת לאיבוד
  const push = (id, n = 1) => py('-c', `import sys; sys.path[:0] = ['.', 'private/test']; import seed; from datetime import datetime, timedelta; m = seed.mirror.start(); t = datetime.now(seed.config.TZ)\nfor i in range(${n}): m.push({'t': (t + timedelta(milliseconds=i)).isoformat(), 'kind': 'alert', 'id': ${id} + i, 'text': '☔ <b>יורד גשם עכשיו</b>'})\nm.flush(30)`);
  const old = await p.evaluateHandle(() => [...document.querySelectorAll('#chat article.msg')].filter(x => x.querySelector('.shot')).at(-6));
  const tall = await old.evaluate(x => { x.scrollIntoView({block: 'center'}); return x.offsetHeight; });
  await p.waitForFunction(x => { const i = x.querySelector('img.pic'); return i && i.complete && i.naturalWidth; }, old);
  await old.evaluate(x => { x.querySelector('details').open = true; });
  const place = () => old.evaluate(x => [x.isConnected && Math.round(x.getBoundingClientRect().top), x.isConnected && x.querySelector('details').open].join()), spot = await place(), im = await (await old.$('img.pic')).boundingBox();
  ok('המקום של התמונה שמור לפני שהיא נטענת', tall === await old.evaluate(x => { x.querySelector('details').open = false; const h = x.offsetHeight; x.querySelector('details').open = true; return h; }), tall);
  await p.mouse.move(im.x + im.width / 2, im.y + im.height / 2); await p.mouse.down();
  push(5050);
  await p.waitForSelector('#m5050');
  ok('הודעה חדשה לא מזיזה את מה שקוראים', await place() === spot, `${spot} -> ${await place()}`);
  await p.mouse.up();
  ok('לחיצה בזמן שנכנסת הודעה', await zoomed());
  await p.keyboard.press('Escape');

  // --- שאר הדפים, מצב כהה, יציאה
  const PAGES = {state: ['גשם בדרך', 'מכ״ם השירות המטאורולוגי', 'שלבי ההתראה', 'כמה קרוב הגשם', 'איך זה עובד', 'חישב לפני 25 דק׳ · 10 מודלים ותחזית השירות המטאורולוגי'], history: ['היסטוריית התראות', 'הודעות'], stats: ['גלים עם התראה מראש', 'השוואה בין גרסאות', 'כל הגלים'],
    activity: ['בדיקות של הבוט', 'מאישור טלגרם עד האתר הזה', 'לא ענה (ConnectTimeout). הבוט עבר לגיבוי', 'איחרה. הבוט עבר לגיבוי', 'לא ענה (ConnectTimeout). הבוט השתמש בתמונות ששמר', 'כלי בקרה', 'להריץ את הבוט עכשיו']};
  for (const [k, words] of Object.entries(PAGES)) {
    await p.click(`.top [data-tab=${k}]`);
    await p.waitForFunction(x => !document.getElementById('v-' + x).hidden && !document.getElementById('v-' + x).innerText.includes('טוען'), k);
    const t = await text(p, '#v-' + k);
    words.forEach(w => ok(`${k}: כתוב "${w}"`, t.includes(w), t.slice(0, 300)));
    ok(`${k}: בלי NaN או undefined`, !/NaN|undefined|null|Invalid/.test(t), (t.match(/.{30}(NaN|undefined|null|Invalid).{20}/) || [])[0]);
  }
  // גרף המרחק וההסברים, שעברו לכאן מהאתר הציבורי
  const G = await p.$eval('#v-state .chart svg', x => ({name: x.getAttribute('aria-label'), lines: x.querySelectorAll('path[fill=none]').length, dots: x.querySelectorAll('title').length, last: x.querySelector('.last').textContent}));
  ok('מצב: גרף המרחק, עם הפסקה במקום שלא נמדד', /^הגשם הקרוב היה במרחק 63 ק״מ ב-\d\d:\d\d, ובמרחק 17 ק״מ ב-\d\d:\d\d$/.test(G.name) && G.lines === 2 && G.dots === 22 && G.last === '17 ק״מ', JSON.stringify(G));
  ok('מצב: איך זה עובד, עם תוצאות הבדיקה', await p.$$eval('#v-state .info details', x => x.length === 3 && !x.some(d => d.open) && /ירד גשם ב-85% מהמקרים.*נשאר יבש ב-99%.*ב-10% מהמקרים/s.test(x[1].textContent)));
  await p.click('.top [data-tab=state]'); await p.waitForFunction(() => /האתר הציבורי מעודכן, לפני 3 דק׳/.test(document.querySelector('.fresh').innerText));
  const FR = await p.evaluate(async () => { const V = await import('/views.js'), D = window.privateData, x = site => { const t = document.createElement('template'); t.innerHTML = V.state({...D, site}); const f = t.content.querySelector('.fresh'); return `${f.dataset.on} ${f.textContent}`; };
    return [x({at: Date.now() - 40 * 60000}), x({at: null, failed: true}), x(null)].join(' | '); });
  ok('מצב: מתי האתר הציבורי התעדכן', FR === 'false האתר הציבורי לא מעודכן, לפני 40 דק׳ | false האתר הציבורי: לא הצלחתי לבדוק | false האתר הציבורי: בודק…', FR);
  const src = await p.$$eval('#v-activity details[data-o=checks]', x => [...x[0].parentElement.querySelectorAll('tbody tr')].slice(0, 3).map(r => r.children[3].textContent));
  ok('פעילות: מקור המכ״ם בכל בדיקה', src.join() === 'ראשי,גיבוי,גיבוי', src.join());
  ok('פעילות: מנוע תחזית שנעצר מופיע כתקלה', await p.evaluate(async () => { const V = await import('/views.js'), D = window.privateData, x = h => V.activity({...D, engine: {made: Date.now() - h * 3600e3, models: 10}}).includes('מנוע התחזית לא חישב'); return x(7) && !x(5); }));

  // --- היסטוריה: כל ההודעות והדיווחים, רק ימים שלמים, ומה שנפתח נשאר פתוח כשמגיעה הודעה
  await p.click('.top [data-tab=history]');
  const H = await p.evaluate(async () => {
    const V = await import('/views.js'), D = window.privateData, iso = new Intl.DateTimeFormat('en-CA', {timeZone: 'Asia/Jerusalem'}), msgs = [...D.msgs.values()].filter(m => m.kind !== 'reply');
    const days = h => { const t = document.createElement('template'); t.innerHTML = h; return [...t.content.querySelectorAll('.hday')].map(x => [x.dataset.o.slice(1), x.querySelectorAll('.tl li').length]); };
    const cut = [...new Set(msgs.map(m => iso.format(m.at)))].sort().at(-2), part = V.history({...D, done: false, last: {data: () => ({at: {toDate: () => new Date(cut + 'T10:00:00Z')}})}});
    return {want: msgs.length + D.status.learning.user.length, shown: days(V.history(D)).reduce((a, x) => a + x[1], 0), cut, part: days(part).map(x => x[0]), more: part.includes('histMore')};
  });
  ok('היסטוריה: כל ההודעות והדיווחים', H.shown === H.want, JSON.stringify(H));
  ok('היסטוריה: הלחיצות מהאתר הציבורי בשורה אחת', (await p.$$eval('#v-history .tl li', x => x.map(i => i.innerText.replace(/\s+/g, ' ')).filter(t => t.includes('האתר הציבורי')))).join('|').replace(/^\d\d:\d\d /, '') === 'התחיל לרדת 3 דיווחים מהאתר הציבורי');
  ok('היסטוריה: יום שנטען חלקית לא מוצג', H.part.length > 0 && H.part.every(d => d > H.cut) && H.more, JSON.stringify(H));
  await p.$eval('#v-history .hday:last-of-type', x => { x.open = true; });
  push(5100);
  await p.waitForSelector('#v-history [data-o=m5100]', {state: 'attached'});
  ok('היסטוריה: יום שנפתח נשאר פתוח', await p.$eval('#v-history .hday:last-of-type', x => x.open));

  await p.click('.top [data-tab=stats]'); await p.click('#statsSeg [data-p=learn]');
  ok('מה למדתי', (await text(p, '#v-stats')).length > 200);
  await p.click('#theme');
  ok('מצב כהה', await p.evaluate(() => document.documentElement.dataset.theme) === 'dark' && await p.evaluate(() => { const c = getComputedStyle(document.body).backgroundColor.match(/\d+/g).map(Number); return c[0] + c[1] + c[2] < 200; }));
  await Promise.all([p.waitForEvent('load'), p.click('#logout')]); await p.waitForSelector('#login:not([hidden])');
  ok('אחרי יציאה: לא נשאר מידע במכשיר', await p.isHidden('#app') && !(await p.content()).includes('גבעת שמואל') &&
    await p.evaluate(async () => !(await indexedDB.databases()).some(d => /firestore/.test(d.name))), await p.evaluate(async () => JSON.stringify(await indexedDB.databases())));
  await p.end('הדף הראשי');

  // --- טלפון: הודעה שמגיעה כשנמצאים בדף אחר, ושום דבר לא גולש לרוחב
  p = await open('owner', {phone: true, dark: true, hash: '#state'}); await inside(p);
  await p.waitForFunction(() => !document.getElementById('v-state').innerText.includes('טוען'));
  await p.waitForFunction(() => window.privateData.msgs.size >= 80 && window.privateData.online);
  await rules(p.uid);
  push(6001);
  await p.waitForFunction(() => { const c = document.querySelector('.bottom [data-tab=messages] .cnt'); return c && !c.hidden && c.textContent === '1'; });
  ok('כותרת הדף סופרת הודעות חדשות', (await p.title()).startsWith('(1)'));
  for (const k of ['messages', 'state', 'history', 'stats', 'forecast', 'activity']) {
    await p.evaluate(x => { location.hash = x; }, k); await p.waitForTimeout(250);
    ok(`טלפון, ${k}: בלי גלישה לרוחב`, await wide(p));
    if (k === 'messages') ok('טלפון: רק ההודעות נגללות, לא הדף', await p.evaluate(() => document.documentElement.scrollHeight <= innerHeight));
  }

  // --- החיבור נפל, ובינתיים נשלחו יותר הודעות ממה שנטען בבת אחת: הכול מופיע, בלי חור באמצע
  await p.evaluate(() => { location.hash = 'messages'; });
  await p.context().setOffline(true);
  push(7000, 90);
  await p.context().setOffline(false);
  await p.waitForFunction(() => window.privateData.msgs.has('7089'), null, {timeout: 60000});
  ok('אחרי ניתוק: מתחילים מהחדשות', await p.evaluate(() => !window.privateData.msgs.has('7000') && window.privateData.msgs.size === 80));
  for (let i = 0; i < 5 && await p.$('#more'); i++) { await p.click('#more'); await p.waitForTimeout(400); }
  const ids = await p.evaluate(() => [...window.privateData.msgs.keys()].map(Number));
  ok('אחרי ניתוק: כל ההודעות', !await p.$('#more') && ids.length === seed.messages + 95 && Array.from({length: 90}, (_, i) => 7000 + i).every(x => ids.includes(x)), ids.length);
  await p.end('טלפון');

  // --- דיווח על גשם: הדף יוצר, השרת מאשר, הבוט קורא ועונה (הקוד האמיתי שלו), והתשובה מופיעה בלי לרענן
  p = await open('owner', {phone: true}); await inside(p);
  const memo = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'bot-')), 'state.json'), bot = () => JSON.parse(py('private/test/seed.py', 'reports', memo)).join();
  const last = () => p.$eval('#chat', c => { const x = [...c.querySelectorAll('.msg.me')].at(-1); return x ? x.innerText.replace(/\s+/g, ' ') : ''; });
  const says = w => p.waitForFunction(x => { const m = [...document.querySelectorAll('#chat .msg.me')].at(-1); return m && m.innerText.includes(x); }, w).then(() => true, () => false);
  const docs = () => p.evaluate(() => window.privateData.reports.map(r => ({mode: r.mode, about: r.about, min: (r.ms - r.t) / 60000, t: +r.t})));
  const pick = async (mode, from = '.chat-foot') => { await p.click(from + ' [data-report]'); await p.click(`.when label:has([value=${mode}])`); };
  await pick('now');
  ok('דיווח: שלוש אפשרויות, ובלי תפריט כשיורד עכשיו', await p.$$eval('.when label', x => x.map(l => l.innerText.trim()).join()) === 'עכשיו,לפני כמה דקות,בשעה מסוימת' && await p.isHidden('#repM') && await p.isHidden('#repH'));
  await p.click('#repGo');
  ok('דיווח על עכשיו נשלח ומופיע בהודעות', await says('נשלח. הבוט יקלוט') && (await last()).includes('יורד גשם עכשיו'), await last());
  ok('הדיווח בתוך המסך', await p.$eval('#chat', c => c.scrollHeight - c.scrollTop - c.clientHeight < 60));
  ok('הבוט קלט אותו, והדף מראה את זה', bot() === 'onset' && await says('נקלט כתחילת הגשם'), await last());
  await pick('ago');
  const menu = await p.$$eval('#repM option', x => x.map(o => o.textContent));
  ok('תפריט הדקות: בערך 5, ואז כל דקה עד שעה', menu.length === 61 && menu[0] === 'בערך 5 דקות' && menu[1] === 'דקה אחת' && menu[60] === '60 דקות' && await p.$eval('#repM', x => x.selectedIndex) === 0, menu.slice(0, 3).join());
  ok('כתוב מה יירשם', /^התחיל לרדת (היום|אתמול) בערך ב-\d\d:\d\d$/.test(await text(p, '#repS')), await text(p, '#repS'));
  await p.click('#repGo'); await says('בערך ב-');
  await pick('ago'); await p.selectOption('#repM', {index: 12}); await p.click('#repGo');
  await p.waitForFunction(() => window.privateData.reports.length === 3 && window.privateData.reports.every(r => !r.waits));
  let R = await docs();
  ok('לפני בערך 5 דקות, ולפני 12 דקות בדיוק', R[1].about && Math.abs(R[1].min - 5) < .5 && !R[2].about && Math.abs(R[2].min - 12) < .5, JSON.stringify(R));
  const lines = () => p.$$eval('#chat .msg.me .got', x => x.map(m => m.textContent).join(' | '));
  ok('שעה מוקדמת יותר מתקנת את ההתחלה', bot() === 'onset,onset' && await says('נקלט כתחילת הגשם'), await last());
  ok('אותו גשם לא נספר שלוש פעמים', JSON.parse(fs.readFileSync(memo, 'utf8')).learn.events.length === 1 && await p.waitForFunction(() => [...document.querySelectorAll('#chat .got')].filter(x => x.textContent.includes('אותו גשם')).length === 2).then(() => true, () => false), await lines());
  // שעה מסוימת: היום, ושעה שעוד לא הגיעה היום היא של אתמול
  const at = m => p.evaluate(x => new Intl.DateTimeFormat('he-IL', {timeZone: 'Asia/Jerusalem', hour: '2-digit', minute: '2-digit', hour12: false}).format(new Date(Date.now() - x * 60000)), m);
  for (const [m, want] of [[200, 200], [-15, 1425]]) {
    await pick('hour'); await p.fill('#repH', await at(m)); await p.click('#repGo');
    await p.waitForFunction(n => window.privateData.reports.length === n && window.privateData.reports.every(r => !r.waits), m > 0 ? 4 : 5);
    R = await docs();
    ok(`בשעה מסוימת, לפני ${want} דקות`, Math.abs(R.at(-1).min - want) < 1.6 && R.at(-1).mode === 'hour', JSON.stringify(R.at(-1)));
  }
  ok('יום אחר כתוב במילים', /התחיל לרדת (אתמול|יום .+) ב-/.test(await last()), await last());
  ok('שעות ישנות נשמרות לזיכרון', bot() === 'saved,saved' && await says('נקלט במדד הדיוק'), await last());
  // ביטול, מהדף ומטלגרם
  await p.$$eval('#chat [data-undo]', x => x.at(-1).click());
  ok('ביטול נשלח', await says('מבטל…') && await p.waitForFunction(() => window.privateData.reports.every(r => !r.waits)).then(() => true, () => false), await last());
  const gone = bot();
  ok('ביטול נקלט', gone === 'undone' && await says('בוטל') && !await p.$$eval('#chat .msg.me', x => !!x.at(-1).querySelector('button')), `${gone} ${await last()}`);
  // מדף אחר, ובלי חיבור
  await p.evaluate(() => { location.hash = 'state'; }); await p.waitForSelector('#v-state [data-report]');
  await p.context().setOffline(true);
  await pick('now', '#v-state'); await p.click('#repGo');
  ok('נשלח מדף אחר: חוזרים להודעות. בלי חיבור: ממתין', await says('שולח…') && await p.isVisible('#v-messages'), await last());
  await p.context().setOffline(false);
  ok('כשהחיבור חוזר הדיווח יוצא', await p.waitForFunction(() => window.privateData.reports.every(r => !r.waits), null, {timeout: 60000}).then(() => says('נשלח.')), await last());
  await p.click('#types [data-k=now]'); await pick('now'); await p.keyboard.press('Escape');
  ok('חלון שנסגר לא שולח', !await p.$eval('#rep', d => d.open) && (await docs()).length === 6);
  await pick('now');
  ok('טלפון, חלון הדיווח: בלי גלישה לרוחב', await wide(p) && await p.$eval('#rep', d => d.scrollWidth <= d.clientWidth && d.getBoundingClientRect().left >= 0));
  await p.click('#repGo');
  ok('אחרי שליחה הסינון מתנקה והדיווח נראה', await says('יורד גשם עכשיו') && await p.$eval('#types [data-k=all]', x => x.getAttribute('aria-pressed') === 'true'));
  await p.end('דיווח');
  p = await open('owner', {stranger: true}); await inside(p);
  await p.evaluate(() => { const R = Date; window.Date = class extends R { constructor(...a) { if (a.length) super(...a); else super(R.now() + 600000); } static now() { return R.now() + 600000; } }; });
  await p.click('.chat-foot [data-report]'); await p.click('#repGo');
  ok('דיווח שהשרת דחה: כתוב למה', await p.waitForFunction(() => document.getElementById('rep').open && document.getElementById('repE').textContent.includes('השעון')).then(() => true, () => false));
  await p.end('דיווח שנדחה');
  await browser.close(); server.close();
  console.log(`${good} בדיקות עברו, ${bad} נכשלו`);
  process.exit(bad ? 1 : 0);
})().catch(e => { console.log('✗ הבדיקה נעצרה:', e.message.split('\n').slice(0, 6).join('\n')); process.exit(1); });
