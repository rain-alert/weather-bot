// בדיקת האתר הציבורי בדפדפן אמיתי, עם נתונים מלאכותיים (fixture.cjs) ובלי אינטרנט: כל מצבי ההתראה, השאלה "האם ירד גשם?",
// התחזית, ההגדרות, הדיווח על גשם, החלפת שעון, צופה מחו"ל, תחזית שלא התעדכנה, וכשאין תחזית בכלל.
//   npm i --no-save playwright && npx playwright install chromium && node tests/site/check.cjs
const {chromium, devices} = require('playwright'), http = require('http'), fs = require('fs'), path = require('path');
const {forecast, states, SPARE, PUSH} = require('./fixture.cjs');
const DOCS = path.join(__dirname, '..', '..', 'docs'), TYPE = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.woff2': 'font/woff2', '.png': 'image/png', '.webp': 'image/webp', '.webmanifest': 'application/manifest+json'};
const PIXEL = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==', 'base64');
const DATA = {};                                            // שם הבדיקה -> {status: {...}, forecast: {...}}
const server = http.createServer((q, r) => {
  const u = decodeURIComponent(q.url.split('?')[0]), m = /^\/data\/([^/]+)\/([^/]+)\/(.+)$/.exec(u);
  const send = (code, type, body) => { r.writeHead(code, {'content-type': type}); r.end(body); };
  if (m) { const x = (DATA[m[1]] || {})[m[2]] || {}; return m[3].endsWith('.png') ? send(200, 'image/png', PIXEL) : x[m[3]] ? send(200, 'application/json', JSON.stringify(x[m[3]])) : send(404, 'text/plain', ''); }
  fs.readFile(path.join(DOCS, u === '/' ? 'index.html' : u), (e, b) => e ? send(404, 'text/plain', '') : send(200, TYPE[path.extname(u)] || 'text/html', b));
});

let bad = 0, good = 0;
const ASKED = new Set();                                    // כל שרת חיצוני שהדף פנה אליו, בכל הבדיקות יחד
const ok = (name, v, info = '') => { if (v) good++; else { bad++; console.log('✗', name, info); } };
const text = (p, s) => p.textContent(s).then(t => t.replace(/\s+/g, ' ').trim());
const seen = (p, s) => p.innerText(s).then(t => t.replace(/\s+/g, ' ').trim());          // רק מה שמוצג

(async () => {
  await new Promise(done => server.listen(0, '127.0.0.1', done));
  const base = `http://127.0.0.1:${server.address().port}/`, browser = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {});
  let n = 0;
  async function open(hash, {now = Date.now(), data, phone = true, zone = 'Asia/Jerusalem', meteo = null, missing = false, dark = false} = {}) {
    const key = 't' + n++;
    DATA[key] = {status: {'public.json': states(now).quiet[0]}, forecast: forecast(now), ...data};
    const c = await browser.newContext({...(phone ? devices['iPhone 13'] : {viewport: {width: 1280, height: 900}}), locale: 'he-IL', timezoneId: zone, colorScheme: dark ? 'dark' : 'light'}), p = await c.newPage(), errs = [];
    p.setDefaultTimeout(8000);
    p.data = DATA[key];
    await p.clock.install({time: now});
    await p.addInitScript(`window.DATA_BASE = '/data/${key}/'`);
    await p.route(u => !u.href.startsWith(base) && !u.href.startsWith('data:') && !u.href.startsWith('blob:'), r => { const u = new URL(r.request().url()); ASKED.add(u.host); return meteo && u.host === 'api.open-meteo.com' ? r.fulfill({json: meteo(u)}) : r.abort(); });
    p.on('pageerror', e => errs.push(e.message));
    p.on('console', m => { if (m.type() === 'error' && (m.location().url || base).startsWith(base) && !(missing && m.text().includes('404'))) errs.push(m.text()); });
    await p.goto(base + hash);
    await p.waitForFunction(() => !document.querySelector('.view:not([hidden])').innerText.includes('טוען'));
    p.end = async name => { ok(`${name}: בלי שגיאות`, !errs.length, errs.slice(0, 3).join(' | ')); ok(`${name}: בלי גלישה לרוחב`, await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await c.close(); };
    return p;
  }

  const tests = {
    async states() {
      const now = Date.now(), all = Object.entries(states(now));
      await Promise.all([0, 1, 2].map(async w => {
        for (const [name, [s, title, must, never]] of all.filter((_, i) => i % 3 === w)) {
          const p = await open('', {now, data: {status: {'public.json': s}}, phone: w !== 1}), hero = await seen(p, '#hero');
          ok(`${name}: כותרת`, await text(p, '#stateTitle') === title, await text(p, '#stateTitle'));
          must.forEach(x => ok(`${name}: כתוב "${x}"`, hero.includes(x), hero));
          never.forEach(x => ok(`${name}: לא כתוב "${x}"`, !hero.includes(x), hero));
          ok(`${name}: מפה`, await p.$eval('#mapMsg', x => x.hidden) !== ['blind', 'down'].includes(name));
          ok(`${name}: "חי" רק כשהתמונה חדשה`, (await text(p, '#mapTag') === 'מכ״ם חי') !== ['blind', 'backup', 'down'].includes(name), await text(p, '#mapTag'));
          ok(`${name}: בלי מרחק ובלי אזהרות`, !/ק״מ|אזהרה/.test(await seen(p, 'main')), await seen(p, 'main'));
          await p.end(name);
        }
      }));
    },
    async radar() {
      const now = Date.now(), list = states(now).quiet[0].frames.list, p = await open('', {now, phone: false}), hm = t => new Intl.DateTimeFormat('he-IL', {timeZone: 'Asia/Jerusalem', hour: '2-digit', minute: '2-digit', hour12: false}).format(t * 1000);
      const shown = () => p.$$eval('.radarimg', x => x.filter(i => +i.style.opacity > .5).map(i => i.src.split('/').pop()));
      ok('מכ״ם: התמונה האחרונה מוצגת', (await shown()).join() === list.at(-1).file && (await text(p, '#mt')) === hm(list.at(-1).t), await shown());
      await p.$eval('#sl', x => { x.value = 0; x.dispatchEvent(new Event('input')); });
      ok('מכ״ם: הזזה לתמונה הראשונה', (await shown()).join() === list[0].file && (await text(p, '#mt')) === hm(list[0].t) && (await p.getAttribute('#sl', 'aria-valuetext')) === `תמונה 1 מתוך 13, שעה ${hm(list[0].t)}`, await p.getAttribute('#sl', 'aria-valuetext'));
      const size = () => p.$eval('.radarimg', x => x.getBoundingClientRect().width), near = await size();
      await p.click('.wide'); await p.waitForTimeout(700);
      ok('מכ״ם: כל הארץ', await size() < near * .6 && (await text(p, '.wide')) === 'גבעת שמואל', [near, await size()]);
      const [box, img] = await p.evaluate(() => ['#map', '.radarimg'].map(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.top, r.bottom]; }));
      ok('מכ״ם: אילת והגולן על המפה', img[0] < box[1] && img[1] > box[0], [box, img]);
      await p.click('.wide'); await p.waitForTimeout(700);
      ok('מכ״ם: חזרה לגבעת שמואל', Math.abs(await size() - near) < 1);
      const full = () => p.evaluate(() => { const r = document.querySelector('.mapcard').getBoundingClientRect(); return [r.x, r.y, r.width, r.height].join() === [0, 0, innerWidth, innerHeight].join() && document.getElementById('hero').inert; }), before = await p.$eval('#map', x => x.offsetHeight);
      await p.click('.fullbtn'); ok('מכ״ם: מסך מלא', await full());
      await p.click('.fullbtn'); await p.waitForFunction(() => !document.querySelector('.mapfull')); ok('מכ״ם: יציאה בכפתור', !(await full()) && await p.$eval('#map', x => x.offsetHeight) === before && !(await p.$('[inert]')));
      await p.click('.fullbtn'); await p.goBack(); ok('מכ״ם: "חזרה" סוגרת את המסך המלא ונשארת בדף', !(await full()) && await p.isVisible('#hero'));
      await p.click('.fullbtn'); await p.keyboard.press('Escape'); await p.waitForFunction(() => !document.querySelector('.mapfull')); ok('מכ״ם: Escape סוגר', !(await full()));
      await p.click('#play'); await p.clock.runFor(3000);
      ok('מכ״ם: התנועה רצה', (await shown()).join() !== list[0].file && await p.getAttribute('#play', 'aria-pressed') === 'true');
      await p.end('מכ״ם');
    },
    async ask() {
      const p = await open('#ask'), day = n => p.click(`#askDays button:nth-child(${n})`), tiles = () => text(p, '.verdict .facts');
      await day(2);
      ok('מחר: צפוי', await text(p, '.vt') === 'צפוי גשם');
      ok('מחר: השעות והכמות', /כמות[\d–~]+ מ״מ/.test(await tiles()) && (await tiles()).includes('06:00–18:00'), await tiles());
      ok('מחר: כל המודלים', (await tiles()).includes('10 מתוך 10') && (await tiles()).includes('אי-ודאותנמוכה'), await tiles());
      ok('מחר: 24 שעות', (await p.$$('#askOut .h')).length === 24);
      ok('מחר: השעות נגללו לגשם', await p.$eval('#askOut .hours', x => { const a = x.getBoundingClientRect(), b = x.querySelector('.h.rain').getBoundingClientRect(); return b.left >= a.left && b.right <= a.right; }));
      await p.click('[data-h=night]');
      ok('לילה חוצה חצות', (await text(p, '.vq')).includes('22:00–06:00') && (await p.$$eval('.ml li', x => x.length)) === 10, await text(p, '.vq'));
      ok('לילה יבש', await text(p, '.vt') === 'לא צפוי גשם');
      await day(3); await p.click('[data-h=exact]'); await p.selectOption('#askA', '10'); await p.selectOption('#askB', '16');
      ok('חצי מהמודלים: אי-ודאות', await text(p, '.vt') === 'קיימת אי-ודאות' && /5 מתוך 10\s*חלוקים/.test(await tiles()) && (await tiles()).includes('כמות, אם יירד'), await tiles());
      const pct = +(/(\d+)%/.exec(await text(p, '.gauge b')) || [])[1];
      ok('הסיכוי הוא לא חלק המודלים', pct >= 15 && pct <= 45, pct);
      const url = p.url(), said = await text(p, '.verdict');
      await p.reload(); await p.waitForSelector('.verdict');
      ok('הכתובת שומרת את השאלה', p.url() === url && await text(p, '.verdict') === said, p.url());
      await day(4); await p.click('[data-h=all]');
      ok('טפטוף אצל שלושה מודלים: לא צפוי', await text(p, '.vt') === 'לא צפוי גשם' && /3 מתוך 10\s*טפטוף בלבד/.test(await tiles()) && (await tiles()).includes('אי-ודאותנמוכה'), await tiles());
      await day(5);
      ok('יום יבש', await text(p, '.vt') === 'לא צפוי גשם' && /0 מתוך 10\s*מסכימים/.test(await tiles()), await tiles());
      ok('יום שהתחזית הרשמית אומרת בו אחרת', (await tiles()).includes('השירות המטאורולוגיגשם קל'), await tiles());
      await p.click('#v-ask [data-place]'); await p.fill('#placeQ', 'תל אביב'); await p.click('#placeRes button');
      await p.waitForFunction(() => document.querySelector('#v-ask [data-place]').textContent.includes('תל אביב') && document.querySelector('.vt'));
      ok('המקום נשמר', (await p.evaluate(() => localStorage.getItem('place'))).includes('תל אביב'));
      await p.end('השאלה');
    },
    // המכ"ם קודם לתחזית: גשם שיורד או קרוב לגבעת שמואל כתוב גם על התשובה ועל השעה הנוכחית, ורק שם
    async radarFirst() {
      const now = Date.now(), status = k => ({now, data: {status: {'public.json': states(now)[k][0]}}}), rainNow = (p, s) => p.$eval(`${s} .h img`, x => x.src.endsWith('/rain.webp'));
      const p = await open('#ask', status('quiet'));
      ok('שקט: רק התחזית', await text(p, '.vt') === 'לא צפוי גשם' && !(await p.$('.radar')) && !(await rainNow(p, '#askOut')));
      p.data.status['public.json'] = states(now + 60000).early[0]; await p.clock.runFor(60000); await p.waitForSelector('.radar');
      ok('גשם בדרך: כתוב על התשובה', await text(p, '.radar') === 'מכ״ם: גשם בדרך' && await text(p, '.vt') === 'לא צפוי גשם' && await p.getAttribute('.radar', 'href') === '#now', await text(p, '.verdict'));
      await p.click('#askDays button:nth-child(4)');
      ok('גשם בדרך: לא בימים אחרים', !(await p.$('.radar')));
      await p.click('#askDays button:nth-child(1)');
      p.data.status['public.json'] = states(now + 120000).now[0]; await p.clock.runFor(60000); await p.waitForFunction(() => document.querySelector('.vt')?.textContent === 'יורד גשם עכשיו');
      ok('יורד גשם: זו התשובה', !(await p.$('.gauge')) && !(await p.$('.radar')) && await rainNow(p, '#askOut') && await p.getAttribute('#sky', 'data-rain') === 'true' && !(await text(p, '.verdict')).includes('לא צפוי'), await text(p, '.verdict'));
      await p.evaluate(() => { location.hash = 'now'; }); await p.waitForSelector('#v-now:not([hidden])');
      ok('יורד גשם: גם בעמוד הראשי', await rainNow(p, '#nextHours') && !(await p.isVisible('#wxNow span')));
      await p.end('המכ״ם קודם');
      const q = await open('#ask?p=1', status('now'));
      await q.waitForFunction(() => document.querySelector('#v-ask [data-place]').textContent.includes('ירושלים') && document.querySelector('.vt'));
      ok('יורד גשם בגבעת שמואל: לא נוגע לירושלים', await text(q, '.vt') === 'לא צפוי גשם' && !(await q.$('.radar')) && !(await rainNow(q, '#askOut')));
      await q.end('ירושלים');
    },
    async links() {
      const p = await open('#ask?p=1&n=' + encodeURIComponent('<img src=x onerror=alert(1)>') + '&h=8-20'), place = q => text(q, '#v-ask [data-place]');
      await p.waitForFunction(() => document.querySelector('#v-ask [data-place]').textContent.includes('ירושלים'));
      ok('שם לא מוכר בקישור נדחה', await place(p) === 'ירושלים' && !(await p.$('#v-ask [data-place] img')));
      ok('קישור לא משנה את המקום השמור', !(await p.evaluate(() => localStorage.getItem('place'))));
      await p.end('קישור');
      const q = await open('#ask?p=777&d=1999-01-01&h=55-3');
      ok('קישור שבור', await place(q) === 'גבעת שמואל' && (await text(q, '.vq')).startsWith('היום'), await text(q, '.vq'));
      await q.end('קישור שבור');
    },
    async afternoon() {                                      // 14:30: הבוקר עבר, הצהריים מעכשיו
      const p = await open('#ask', {now: Date.parse('2026-12-27T14:30:00+02:00')});
      ok('הבוקר עבר', await p.isDisabled('[data-h=morning]') && !(await p.isDisabled('[data-h=noon]')));
      await p.click('[data-h=noon]');
      ok('צהריים מהשעה הנוכחית', (await text(p, '.vq')).includes('14:00–17:00'), await text(p, '.vq'));
      await p.end('אחר הצהריים');
      const q = await open('#ask', {now: Date.parse('2026-12-27T23:58:30+02:00')});
      ok('דקה לפני חצות', (await text(q, '.vq')).includes('היום, 27.12'));
      await q.clock.runFor(120000);
      ok('אחרי חצות היום התחלף', (await text(q, '.vq')).startsWith('היום, 28.12') && (await q.getAttribute('#askDays button', 'data-d')) === '2026-12-28', await text(q, '.vq'));
      await q.end('חצות');
    },
    async clockChange() {
      for (const [name, now, i, bars] of [['לשעון קיץ', '2027-03-25T12:00:00+02:00', 2, 23], ['לשעון חורף', '2027-10-30T12:00:00+03:00', 2, 25]]) {
        const p = await open('#ask', {now: Date.parse(now)});
        await p.click(`#askDays button:nth-child(${i})`);
        ok(`מעבר ${name}: ${bars} שעות`, (await p.$$('#askOut .h')).length === bars, (await p.$$('#askOut .h')).length);
        ok(`מעבר ${name}: הגשם באותן שעות`, (await text(p, '.verdict .facts')).includes('06:00–18:00'), await text(p, '.verdict .facts'));
        await p.click('[data-h=morning]');
        ok(`מעבר ${name}: בוקר`, (await p.$$('#askOut .h')).length === 6 && await text(p, '.vt') === 'צפוי גשם');
        ok(`מעבר ${name}: 7 ימים`, new Set(await p.$$eval('#askDays button', x => x.map(y => y.dataset.d))).size === 7);
        await p.end(name);
      }
    },
    async abroad() {
      const now = Date.parse('2026-12-27T14:30:00+02:00'), p = await open('#ask', {now, zone: 'America/New_York'});
      ok('בחו"ל: שעון ישראל', (await text(p, '.vq')).includes('היום, 27.12'));
      await p.click('[data-h=noon]');
      ok('בחו"ל: שעות', (await text(p, '.vq')).includes('14:00–17:00'));
      await p.end('חו"ל');
    },
    async forecastView() {
      const p = await open('#forecast', {phone: false}), detail = () => text(p, '.day[data-open=true] .dfacts');
      ok('7 ימים', (await p.$$('.day')).length === 7);
      ok('השבוע במשפט אחד', await text(p, '#fcSay') === 'גשם מחר', await text(p, '#fcSay'));
      ok('סיכוי מוצג רק כשהוא 10% ומעלה', await p.$$eval('.day .dp', x => x.map(y => y.innerText.trim() !== '' && !y.querySelector('.sr')).join()) === 'false,true,true,false,false,false,false');
      const odd = [];
      for (let i = 1; i <= 7; i++) {                         // פותחים כל יום וסוגרים אותו
        await p.click(`.day:nth-child(${i}) > button`);
        odd.push((/השירות המטאורולוגי(.*)/.exec(await detail()) || [])[1] || '');
        if (i === 2) ok('יום נפתח', (await p.$$('.day[data-open=true] .hours .h')).length === 24 && /06:00–18:00/.test(await detail()) && (await detail()).includes('משבי רוח30 קמ״ש'), await detail());
        await p.click(`.day:nth-child(${i}) > button`);
      }
      ok('כשהתחזית הרשמית אומרת אחרת זה כתוב, ורק אז', odd.join('|') === '||||גשם קל||', odd.join('|'));
      ok('הימים נסגרו', !(await p.$('.day[data-open=true]')) && !(await p.$('.day .hours')));
      await p.click('[data-o=fc-models] summary');
      const cells = await p.$$eval('#fcOut .cmp tbody tr', x => x.map(r => [...r.cells].slice(1).map(c => c.innerText)));
      ok('טבלת המודלים', cells.length === 10 && cells.every(r => +r[1] > 0) && cells[0][2] === '0' && +cells[1][2] === 3, JSON.stringify(cells.slice(0, 2)));
      ok('מודל שלא מגיע רחוק', cells[1][6] === '-' && cells[0][6] === '0');
      await p.end('תחזית');
    },
    async settings() {
      const now = Date.now(), p = await open('#settings', {now});
      ok('הגדרות: הסדר', /^הגדרות התראות גשם .*המקום לתחזית גבעת שמואל אודות ותנאי שימוש$/.test(await seen(p, '#v-settings')), await seen(p, '#v-settings'));
      await p.click('.setrow [data-place]'); await p.fill('#placeQ', 'תל אביב'); await p.click('#placeRes button');
      ok('הגדרות: המקום הוחלף', /תל אביב/.test(await text(p, '.setrow [data-place]')) && await p.evaluate(() => JSON.parse(localStorage.getItem('place')).name.includes('תל אביב')), await text(p, '.setrow [data-place]'));
      await p.click('.setrow[data-about]'); ok('הגדרות: אודות', await p.isVisible('#aboutDlg')); await p.click('#aboutDlg [data-close]');
      await p.evaluate(() => { location.hash = 'cities'; }); ok('קישור ישן לערים: עכשיו', await p.waitForSelector('#v-now:not([hidden])').then(() => true, () => false));
      await p.end('הגדרות');
    },
    async home() {
      const p = await open('');
      ok('הטמפרטורה עכשיו', /^\d+° בהיר מקסימום ↑18° מינימום ↓9°$/.test(await seen(p, '#wxNow')), await seen(p, '#wxNow'));
      const off = await p.evaluate(() => { const n = document.querySelector('#wxNow b bdi').firstChild, g = document.createRange(), s = document.querySelector('.status').getBoundingClientRect(); g.setStart(n, 0); g.setEnd(n, n.length - 1); const r = g.getBoundingClientRect(); return (r.left + r.right) / 2 - (s.left + s.right) / 2; });
      ok('הטמפרטורה: הספרות באמצע, סימן המעלות לא מזיז אותן', Math.abs(off) < 6, off);
      ok('הגשם הבא', /^מחר\s?\d+%/.test(await text(p, '#nextRain')) && (await p.$$('.week .wd')).length === 7, await text(p, '#nextRain'));
      ok('24 שעות', (await p.$$('#nextHours .h')).length === 24);
      await p.click('#play'); await p.waitForTimeout(900); await p.click('#play');
      await p.fill('#sl', '0');
      ok('סרגל המכ"ם', (await p.getAttribute('#sl', 'aria-valuetext')).startsWith('תמונה 1 מתוך 13'));
      // כל מד גשם מוביל לתשובה של אותו יום, עם אותו סיכוי
      const week = await p.$$eval('.week .wd', x => x.map(a => [a.getAttribute('href'), a.querySelector('b').textContent]));
      for (const [href, chance] of week) {
        await p.evaluate(h => { location.hash = h; }, href);
        await p.waitForFunction(d => location.hash.includes(d) && document.querySelector('.gauge'), /d=([\d-]+)/.exec(href)[1]);
        ok(`${href}: אותו סיכוי`, (await text(p, '.gauge b')).endsWith(chance), `${chance} / ${await text(p, '.gauge b')}`);
      }
      await p.end('עכשיו');
    },
    // כמו אפליקציית מזג אוויר: סדר העמודים, מעט מילים, ובלי מה שעבר לאתר האישי (27.12)
    async slim() {
      const p = await open('');
      for (const nav of ['.bottom', '.top']) ok(`סדר העמודים ${nav}`, (await p.$$eval(`${nav} [data-tab]`, x => x.map(a => a.textContent))).join() === 'עכשיו,תחזית,ירד גשם?,הגדרות');
      for (const [h, most] of [['now', 175], ['forecast', 140], ['ask', 150], ['settings', 60]]) {
        await p.evaluate(x => { location.hash = x; }, h); await p.waitForFunction(x => !document.getElementById('v-' + x).hidden, h);
        const t = await seen(p, 'main'), n = t.split(' ').length;
        ok(`${h}: עד ${most} מילים`, n <= most, n);
        ok(`${h}: בלי אזהרות, בלי מרחק הגשם ובלי הסברים`, !/אזהר|כמה קרוב|איך זה עובד|ק״מ/.test(await p.textContent('main')), t.slice(0, 200));
      }
      await p.end('מעט מילים');
    },
    // מה שהרישיונות דורשים, וההבהרה שתחזית יכולה לטעות. הפירוט: notes/ARCHITECTURE.md, "מה חייב להישאר כתוב"
    async credits() {
      const p = await open(''), foot = await seen(p, 'footer');
      ok('תחתית: המקורות, והשירות אינו אחראי ואינו צד לפרסום', /השירות המטאורולוגי \(אינו אחראי למידע ואינו צד לפרסומו\).*Open-Meteo/.test(foot), foot);
      ok('תחתית: השם, הגרסה והקישור לתנאים', /^\s*G Weather [\d.]+ · אודות ותנאי שימוש/.test(foot), foot);
      await p.click('#about');
      const t = await seen(p, '#aboutDlg'), links = await p.$$eval('#aboutDlg a', x => x.map(a => a.href));
      for (const x of ['אתר פרטי, ולא שירות רשמי', 'עלול להיות שגוי, חסר או מאוחר', 'השימוש באחריותך בלבד', 'חוץ מדיווח על גשם ומהרשמה להתראות, האתר לא אוסף מידע', 'גם התראה יכולה לטעות, לאחר או לא להגיע', 'בהרשמה להתראות נשמרים אצל Google כתובת ומפתחות שהדפדפן יצר בשביל ההתראות, ושעות ההשתקה שבחרת, בלי שם ובלי מיקום. כשמבטלים הם נמחקים', 'Apple, Google, Mozilla או Microsoft', 'דרך Google Forms, ומשמש רק לשיפור ההתראות', 'השעה ומזהה אקראי שנשמר בדפדפן, בלי שם ובלי מיקום', 'כתובת IP', 'בדיווח ובהתראות גם Google', 'השירות אינו אחראי למידע או לשימוש בו, ואינו צד לפרסומו', 'ECMWF, DWD, NOAA, Météo-France, ECCC, CMA', 'Met Office, © Crown copyright', 'ברישיון CC BY-SA 4.0']) ok(`אודות: ${x}`, t.includes(x), t);
      for (const x of ['https://ims.gov.il', 'https://www.oref.org.il', 'https://www.rainviewer.com', 'https://open-meteo.com', 'licenses/by/4.0', 'licenses/by-sa/4.0', 'https://openfreemap.org', 'https://openmaptiles.org', 'https://www.openstreetmap.org/copyright', 'pikud-haoref-api', 'LICENSE']) ok(`אודות: קישור ל-${x}`, links.some(l => l.includes(x)), links.join(' '));
      ok('אודות: קובץ הרישיון קיים', (await p.request.get(links.find(l => l.endsWith('.LICENSE')))).ok());
      await p.click('#aboutDlg [data-close]');
      ok('אודות: נסגר', !(await p.isVisible('#aboutDlg')));
      for (const f of ['index.html', 'map.js']) ok(`המפה: הקרדיט המלא ב-${f}`, /openmaptiles\.org" rel="noopener">© OpenMapTiles<\/a> <a href="https:\/\/www\.openstreetmap\.org\/copyright" rel="noopener">© OpenStreetMap/.test(fs.readFileSync(path.join(DOCS, f), 'utf8')));
      // בלי שרת המפות: קו החוף של האתר עצמו, ובשום מקרה לא מפה של חברה אחרת
      await p.waitForSelector('.cityname');
      ok('מפת הגיבוי: יבשה, ערים ומכ״ם', (await p.$$('#map .leaflet-land-pane path')).length === 1 && (await p.$$('#map .cityname')).length === 6 && (await p.$$('.radarimg')).length === 13);
      ok('מפת הגיבוי: הקרדיט שלה', /השירות המטאורולוגי · Natural Earth/.test(await seen(p, '#mapSrc')), await seen(p, '#mapSrc'));
      await p.end('קרדיטים');
    },
    // התראות גשם בהגדרות: הרשמה, השאלה על הלילה, הגדרות, ביטול. הדפדפן של הבדיקה לא מחובר לשרת התראות, ולכן ההרשמה עצמה מדומה
    async push() {
      const API = 'https://firestore.googleapis.com/v1/projects/rain-private/databases/(default)/documents:commit', now = Date.parse('2026-12-28T20:00:00+02:00');
      const fake = o => {
        const st = window.PUSH_FAKE = {asked: 0, url: null, ...JSON.parse(sessionStorage.getItem('fake') || JSON.stringify(o))}, save = () => sessionStorage.setItem('fake', JSON.stringify(st));
        const raw = n => Uint8Array.from({length: n}, (_, i) => i + 4).buffer, sub = () => st.url && {endpoint: st.url, options: {applicationServerKey: st.key ? Uint8Array.from(st.key).buffer : null}, getKey: k => raw(k === 'auth' ? 16 : 65), unsubscribe: async () => { st.url = null; save(); return true; }};
        window.Notification = class { static get permission() { return st.perm; } static async requestPermission() { st.asked++; st.perm = st.answer; save(); return st.perm; } };
        PushManager.prototype.getSubscription = async () => sub();
        PushManager.prototype.subscribe = async x => { if (!x.userVisibleOnly) throw Error('userVisibleOnly'); st.key = [...x.applicationServerKey]; st.url = 'https://web.push.apple.com/' + (st.next || 'phone-one'); save(); return sub(); };
      };
      const visit = async (o, name) => {
        const p = await open('#settings', {now, data: {status: {'public.json': states(now).quiet[0]}}, ...o.page});
        p.sent = []; p.net = true; p.docs = new Set();
        await p.route('https://firestore.googleapis.com/**', r => {                 // כמו המסד: עדכון חלקי של רישום שלא קיים נדחה
          const w = r.request().postDataJSON().writes[0]; if (!p.net) { p.sent.push([r.request().url(), w]); return r.abort(); }
          if (w.updateMask && !p.docs.has(w.update.name)) return r.fulfill({status: 403, json: {}});
          p.sent.push([r.request().url(), w]); w.delete ? p.docs.delete(w.delete) : p.docs.add(w.update.name); return r.fulfill({json: {}});
        });
        if (o.fake) { await p.addInitScript(fake, {perm: 'default', answer: 'granted', ...o.fake}); await p.reload(); await p.waitForSelector('#pushCard'); }
        p.at = async (x, what) => ok(`${name}: ${what}`, await p.waitForFunction(y => document.getElementById('pushCard').dataset.step === y, x).then(() => true, () => false), await p.getAttribute('#pushCard', 'data-step'));
        p.saved = async n => { for (let i = 0; i < 40 && p.sent.length < n; i++) { await p.clock.runFor(100); await new Promise(r => setTimeout(r, 25)); } return p.sent.length; };
        return p;
      };
      const flat = w => Object.fromEntries(Object.entries(w.update.fields).map(([k, v]) => [k, Object.values(v)[0]])), sha = x => require('crypto').createHash('sha256').update(x).digest('hex');
      await Promise.all([
        (async () => {
          const p = await visit({fake: {}}, 'התראות');
          await p.at('off', 'עוד לא נרשם');
          ok('התראות: לא שואלים ולא שולחים לפני לחיצה', !p.sent.length && await p.evaluate(() => !PUSH_FAKE.asked) && !(await p.evaluate(() => navigator.serviceWorker.getRegistration())));
          await p.click('[data-do=on]'); await p.at('night', 'שאלה על הלילה');
          const [[url, w]] = p.sent, f = flat(w), {p256dh, auth, ...rest} = f, id = sha('https://web.push.apple.com/phone-one');
          ok('התראות: נרשם במקום הנכון', p.sent.length === 1 && url === API && w.update.name.endsWith('/push/' + id) && !w.updateMask && JSON.stringify(w.updateTransforms) === '[{"fieldPath":"at","setToServerValue":"REQUEST_TIME"}]', JSON.stringify(w));
          ok('התראות: רק מה שכתוב בפרטיות', JSON.stringify(rest) === JSON.stringify({night: false, shabbat: false, days: '', from: '480', to: '1020', endpoint: 'https://web.push.apple.com/phone-one', new: true}) && p256dh.length === 87 && auth.length === 22, JSON.stringify(f));
          ok('התראות: המפתח של הבוט', await p.evaluate(k => btoa(String.fromCharCode(...PUSH_FAKE.key)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '') === k, PUSH));
          await p.click('[data-do=mute]'); await p.at('set', 'הגדרות'); await p.saved(2);
          ok('התראות: השתקה בלילה נשמרה, והודעת האישור עדיין תישלח', p.sent.length === 2 && flat(p.sent[1][1]).night === true && !('new' in flat(p.sent[1][1])) && p.sent[1][1].updateMask.fieldPaths.length === 8 && !p.sent[1][1].updateMask.fieldPaths.includes('new') && await p.isChecked('[data-k=night]'), JSON.stringify(p.sent[1]));
          await p.check('[data-k=shabbat]'); await p.check('[data-k=hours]'); await p.click('[data-day="0"]'); await p.fill('[data-t=from]', '07:30'); await p.fill('[data-t=to]', '16:15'); for (let n = 3; n < 9 && flat(p.sent.at(-1)[1]).to !== '975'; n++) await p.saved(n);
          const s = flat(p.sent.at(-1)[1]); ok('התראות: שבת, ימים ושעות', s.shabbat === true && s.days === '1234' && s.from === '450' && s.to === '975', JSON.stringify(s));
          for (const w of [320, 375, 430]) {
            await p.setViewportSize({width: w, height: 700});
            const out = await p.evaluate(() => { const box = document.getElementById('pushCard').getBoundingClientRect(); return [...document.querySelectorAll('#pushCard *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.left < box.left - 1 || r.right > box.right + 1); }).length + ' ' + [...document.querySelectorAll('.pref')].filter(e => e.scrollHeight > e.clientHeight + 1).length; });
            ok(`התראות: רוחב ${w}`, out === '0 0', out);
          }
          ok('התראות: כתוב שנשמר', await p.waitForFunction(() => document.getElementById('pushMsg').textContent === 'נשמר').then(() => true, () => false));
          await p.click('.bottom [data-tab=now]'); await p.click('.bottom [data-tab=settings]'); await p.at('set', 'גם אחרי מעבר לשונית');
          p.sent.length = 0; await p.reload(); await p.waitForSelector('#pushCard'); await p.at('set', 'נשמר אחרי טעינה');
          ok('התראות: ההגדרות נשמרו', await p.inputValue('[data-t=from]') === '07:30' && await p.isChecked('[data-k=shabbat]') && await p.getAttribute('[data-day="0"]', 'aria-pressed') === 'false' && !p.sent.length, JSON.stringify(p.sent));
          p.net = false; await p.uncheck('[data-k=shabbat]'); await p.saved(1);
          ok('התראות: אין חיבור', await p.waitForFunction(() => document.getElementById('pushMsg').textContent.startsWith('לא נשמר')).then(() => true, () => false));
          p.net = true; p.sent.length = 0; await p.reload(); await p.waitForSelector('#pushCard'); await p.saved(1);
          ok('התראות: מה שלא נשמר נשלח בפתיחה הבאה', p.sent.length === 1 && flat(p.sent[0][1]).shabbat === false, JSON.stringify(p.sent));
          await p.evaluate(() => { PUSH_FAKE.url = 'https://web.push.apple.com/phone-two'; sessionStorage.setItem('fake', JSON.stringify(PUSH_FAKE)); });
          p.sent.length = 0; await p.reload(); await p.waitForSelector('#pushCard'); await p.saved(2);
          ok('התראות: הכתובת התחלפה, והישנה נמחקה', p.sent[0][1].update.name.endsWith(sha('https://web.push.apple.com/phone-two')) && !p.sent[0][1].updateMask && flat(p.sent[0][1]).new === false && p.sent[1][1].delete.endsWith(id), JSON.stringify(p.sent));
          p.sent.length = 0; await p.click('[data-do=off]'); await p.at('off', 'בוטל');
          ok('התראות: הרישום נמחק', p.sent.length === 1 && p.sent[0][1].delete.endsWith('/push/' + sha('https://web.push.apple.com/phone-two')) && await p.evaluate(() => PUSH_FAKE.url === null && localStorage.getItem('push') === 'null'), JSON.stringify(p.sent));
          const x = states(now + 5 * 60000).quiet[0]; delete x.push; p.data.status['public.json'] = x; await p.clock.setSystemTime(now + 5 * 60000); await p.clock.runFor(60000);
          ok('התראות: הבוט כיבה, והכרטיס נעלם', await p.waitForSelector('#pushCard', {state: 'hidden'}).then(() => true, () => false));
          await p.end('התראות');
        })(),
        (async () => {
          const p = await visit({fake: {answer: 'denied'}, page: {phone: false}}, 'סירוב');
          await p.click('[data-do=on]'); await p.at('blocked', 'מסביר איך לאשר'); ok('סירוב: לא נשלח כלום', !p.sent.length);
          await p.end('סירוב');
          const q = await visit({fake: {}, page: {phone: false}}, 'אין חיבור'); q.net = false;
          await q.click('[data-do=on]'); await q.at('off', 'אפשר לנסות שוב'); ok('אין חיבור: לא מסומן כפעיל', (await seen(q, '#pushMsg')).startsWith('ההרשמה לא הצליחה') && await q.evaluate(() => !JSON.parse(localStorage.getItem('push'))));
          await q.end('אין חיבור');
        })(),
        (async () => {                                       // אייפון בספארי, לפני שהוסיפו למסך הבית: אין שם התראות בכלל
          const p = await visit({}, 'אייפון');
          await p.addInitScript(() => { delete window.PushManager; delete window.Notification; }); await p.reload(); await p.waitForSelector('#pushCard'); await p.at('install', 'הסבר על מסך הבית');
          ok('אייפון: השלבים', /שיתוף.*הוספה למסך הבית.*נכנסים שוב להגדרות/.test(await seen(p, '#pushBox')), await seen(p, '#pushBox'));
          await p.end('אייפון');
        })(),
        (async () => {                                       // מה שרץ בטלפון כשהאתר סגור: ההתראה עצמה, כמו שהבוט בונה אותה
          const full = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {channel: 'chromium'});      // הדפדפן המלא: בגרסה הקלה אין התראות
          const c = await full.newContext(), p = await c.newPage(), cdp = await c.newCDPSession(p);
          await c.grantPermissions(['notifications'], {origin: base.slice(0, -1)});
          await p.route(u => !u.href.startsWith(base), r => r.abort());
          const reg = new Promise(done => cdp.on('ServiceWorker.workerRegistrationUpdated', e => e.registrations[0] && done(e.registrations[0].registrationId)));
          await cdp.send('ServiceWorker.enable'); await p.goto(base);
          await p.evaluate(() => navigator.serviceWorker.register('sw.js').then(() => navigator.serviceWorker.ready));
          const data = JSON.stringify({web_push: 8030, notification: {title: 'גשם בעוד כ-25 דקות', body: 'בגבעת שמואל, בסביבות 20:51', navigate: 'https://rain-alert.github.io/weather-bot/#now', lang: 'he', dir: 'rtl', tag: 'rain'}});
          const got = async (d, n) => { await cdp.send('ServiceWorker.deliverPushMessage', {origin: base.slice(0, -1), registrationId: await reg, data: d}); for (let i = 0; i < 40; i++) { const x = await p.evaluate(() => navigator.serviceWorker.ready.then(r => r.getNotifications()).then(l => l.map(n => [n.title, n.body, n.tag, n.dir]))); if (JSON.stringify(x).includes(n)) return x; await p.waitForTimeout(50); } return null; };
          ok('התראה: מוצגת כמו שנשלחה', JSON.stringify(await got(data, '20:51')) === JSON.stringify([['גשם בעוד כ-25 דקות', 'בגבעת שמואל, בסביבות 20:51', 'rain', 'rtl']]));
          const next = await got(data.replace('20:51', '21:10'), '21:10'); ok('התראה: חדשה מחליפה ישנה', next && next.length === 1, JSON.stringify(next));
          await full.close();
        })()
      ]);
    },
    // הכפתור "דיווח": רק כשהבוט קורא את הדיווחים. קודם שואלים, נשלח רק מה שכתוב ב"פרטיות", ואז חסימה ל-15 דקות
    async report() {
      const now = Date.parse('2026-12-28T18:00:00+02:00'), MIN = 60000, family = fs.readFileSync(path.join(DOCS, 'report.html'), 'utf8');
      const [form, code, time] = ['FORM_ACTION', 'ENTRY_CODE', 'ENTRY_TIME'].map(k => new RegExp(`${k} = '([^']+)'`).exec(family)[1]), step = p => p.getAttribute('#repDlg', 'data-step');
      const visit = async (o, name) => {
        const p = await open('', {now, data: {status: {'public.json': states(now).quiet[0]}}, ...o}); p.sent = []; p.net = true;
        await p.route('https://docs.google.com/**', r => { p.sent.push([r.request().method(), r.request().url(), Object.fromEntries(new URLSearchParams(r.request().postData()))]); return p.net ? r.fulfill({status: 200, body: ''}) : r.abort(); });
        p.at = async (x, what) => ok(`${name}: ${what}`, await p.waitForFunction(y => document.getElementById('repDlg').dataset.step === y, x).then(() => true, () => false), await step(p));
        return p;
      };
      await Promise.all([
        (async () => {
          const p = await visit({}, 'דיווח');
          ok('דיווח: הכפתור במקום סימון העדכון', await seen(p, '#tell') === 'דיווח' && !(await seen(p, '.top')).includes('לפני'), await seen(p, '.top'));
          for (const h of ['forecast', 'ask', 'settings']) { await p.click(`.bottom [data-tab=${h}]`); await p.waitForSelector(`#v-${h}:not([hidden])`); ok(`דיווח: לא בעמוד ${h}`, !(await p.isVisible('#tell'))); }
          await p.click('.bottom [data-tab=now]'); await p.click('#tell');
          const t = await seen(p, '#repDlg');
          for (const x of ['גבעת שמואל', 'יורד גשם?', 'יורד גשם עכשיו', 'רק מתוך גבעת שמואל, ורק כשממש יורד', 'בלי שם ובלי מיקום']) ok(`דיווח: כתוב "${x}"`, t.includes(x), t);
          ok('דיווח: אותם שמיים ואותה עיר', await p.evaluate(() => document.querySelector('#repSky .city img[src]') && ['--s0', '--s3'].every(k => document.getElementById('repSky').style.getPropertyValue(k) === document.getElementById('sky').style.getPropertyValue(k))));
          await p.click('#repGo'); await p.at('sure', 'קודם שואלים');
          ok('דיווח: השאלה', (await seen(p, '#repSure')).startsWith('בטוחים שיורד גשם? ממש יורד אצלכם עכשיו, בגבעת שמואל'), await seen(p, '#repSure'));
          await p.click('#repNo'); await p.at('ready', 'ביטול חוזר לכפתור');
          ok('דיווח: בלי אישור לא נשלח כלום', !p.sent.length);
          p.net = false; await p.click('#repGo'); await p.click('#repYes'); await p.at('failed', 'אין חיבור');
          ok('דיווח: אין חיבור, אפשר לנסות שוב', (await seen(p, '#repMsg')).startsWith('לא נשלח') && await p.isEnabled('#repGo') && await p.evaluate(() => !localStorage.getItem('rain_last')));
          p.net = true; p.sent.length = 0; await p.click('#repGo'); await p.click('#repYes'); await p.at('wait', 'נשלח');
          const [[how, url, body]] = p.sent, at = +(body[time] || '').slice(1), id = body[code];
          ok('דיווח: פעם אחת, לאותו טופס כמו המשפחה', p.sent.length === 1 && how === 'POST' && url === form, JSON.stringify(p.sent));
          ok('דיווח: רק הקוד, מזהה אקראי והשעה', Object.keys(body).length === 2 && /^web1\.[a-z2-9]{5}$/.test(id) && at >= now && at < now + 2 * MIN, JSON.stringify(body));
          ok('דיווח: נרשם', /תודה! נרשם 18:0\d אפשר לדווח שוב ב-18:1\d/.test(await seen(p, '#repIn')) && !(await p.isEnabled('#repGo')), await seen(p, '#repIn'));
          await p.click('#repDlg [data-close]'); ok('דיווח: נסגר', !(await p.isVisible('#repDlg')));
          await p.reload(); await p.click('#tell'); await p.at('wait', 'חסום גם אחרי טעינה מחדש');
          await p.clock.setSystemTime(at + 14.5 * MIN); await p.clock.runFor(2000); ok('דיווח: חסום גם אחרי 14 דקות', await step(p) === 'wait' && !(await p.isEnabled('#repGo')));
          await p.clock.setSystemTime(at + 15 * MIN); await p.clock.runFor(2000); await p.at('ready', 'אפשר שוב אחרי 15 דקות');
          await p.click('#repGo'); await p.click('#repYes'); await p.at('wait', 'דיווח שני');
          ok('דיווח: אותו מכשיר', p.sent.length === 2 && p.sent[1][2][code] === id, JSON.stringify(p.sent));
          await p.click('#repDlg [data-close]');
          const s = states(at + 20 * MIN).quiet[0]; delete s.report; p.data.status['public.json'] = s;
          await p.clock.setSystemTime(at + 20 * MIN); await p.clock.runFor(60000);
          ok('דיווח: הבוט כיבה, והכפתור נעלם', await p.waitForSelector('#tell', {state: 'hidden'}).then(() => true, () => false));
          await p.end('דיווח');
        })(),
        (async () => {                                       // מחשב, רק מקלדת. והמכ"ם רואה גשם
          const p = await visit({phone: false, data: {status: {'public.json': states(now).now[0]}}}, 'דיווח במקלדת'), key = k => p.keyboard.press(k), focus = () => p.evaluate(() => document.activeElement.id);
          ok('דיווח במחשב: הכפתור', await seen(p, '#tell') === 'דיווח על גשם', await seen(p, '#tell'));
          await p.focus('#tell'); await key('Enter');
          ok('מקלדת: מתחילים בכפתור', await focus() === 'repGo', await focus());
          await key('Enter'); await p.at('sure', 'השאלה'); ok('מקלדת: Enter פעמיים לא שולח', await focus() === 'repQ', await focus());
          await key('Enter'); await key('Escape'); await p.at('ready', 'Esc סוגר רק את השאלה'); ok('מקלדת: החלון פתוח, ולא נשלח', await p.isVisible('#repGo') && !p.sent.length);
          await key('Enter'); await key('Tab'); ok('מקלדת: קודם "כן"', await focus() === 'repYes', await focus());
          await key('Enter'); await p.at('wait', 'נשלח'); ok('מקלדת: המיקוד על התודה', await focus() === 'repT' && p.sent.length === 1, await focus());
          await key('Escape'); ok('מקלדת: Esc סוגר', !(await p.isVisible('#repDlg')) && await focus() === 'tell', await focus());
          await p.end('דיווח במקלדת');
        })(),
        (async () => {                                       // דפדפן שלא נותן לשמור, ודיווח מדף המשפחה באותו טלפון
          const p = await visit({}, 'בלי אחסון');
          await p.evaluate(() => Object.defineProperty(window, 'localStorage', {get() { throw new Error('חסום'); }}));
          await p.click('#tell'); await p.click('#repGo'); await p.click('#repYes'); await p.at('wait', 'נשלח');
          await p.click('#repDlg [data-close]'); await p.click('#tell'); ok('בלי אחסון: חסום עד שסוגרים את הדף', await step(p) === 'wait' && p.sent.length === 1);
          await p.end('בלי אחסון');
          const q = await visit({}, 'דף המשפחה');
          await q.evaluate(t => { localStorage.setItem('rain_last', String(t)); localStorage.setItem('rain_dev', 'abc23'); }, now - 5 * MIN);
          await q.click('#tell'); await q.at('wait', 'דיווח שם נספר גם כאן');
          await q.evaluate(t => localStorage.setItem('rain_last', String(t)), now + 300 * MIN); await q.clock.runFor(2000); await q.at('ready', 'שעה עתידית לא חוסמת');
          await q.click('#repGo'); await q.click('#repYes'); await q.at('wait', 'נשלח');
          ok('דף המשפחה: אותו מזהה מכשיר', q.sent[0][2][code] === 'web1.abc23', JSON.stringify(q.sent));
          await q.end('דף המשפחה');
        })()]);
    },
    async oldForecast() {                                    // המנוע לא התעדכן: עוברים לקריאה ישירה, ואם גם היא נכשלת אומרים שהתחזית ישנה
      const now = Date.now(), old = {status: {'public.json': states(now).quiet[0]}, forecast: forecast(now, {ageH: 20})}, f = forecast(now), mine = f['p/58.json'];
      const meteo = u => { const time = Array.from({length: 216}, (_, i) => (mine.t0 - 24 + i) * 3600), h = {time}; ok('קריאה ישירה: כל המודלים', u.searchParams.get('models') === SPARE.models.map(m => m.api).join());
        SPARE.models.forEach(m => { h['precipitation_' + m.api] = time.map((_, i) => i <= 24 ? 0 : mine.now[m.id][i - 25] == null ? null : mine.now[m.id][i - 25] / 100); }); return {hourly: h}; };
      const p = await open('#ask', {data: old, meteo});
      await p.click('#askDays button:nth-child(2)');
      ok('קריאה ישירה', await text(p, '.vt') === 'צפוי גשם' && (await text(p, '.verdict .facts')).includes('06:00–18:00') && !(await p.$('.old')), await text(p, '.verdict'));
      await p.end('קריאה ישירה');
      const q = await open('#ask', {data: old});
      ok('תחזית ישנה מסומנת', (await text(q, '.verdict')).includes('לא התעדכנה 20 שעות'), await text(q, '.verdict'));
      await q.end('תחזית ישנה');
      const r = await open('', {data: {forecast: {}}, missing: true});
      ok('אין תחזית: ההתראה ממשיכה', (await text(r, '#stateTitle')) === 'אין התראת גשם' && (await text(r, '#nextRain')).includes('לא נטענה'));
      await r.end('אין תחזית');
      const z = await open('', {data: {status: {}}, missing: true});
      ok('אין מצב: אומרים שאין', (await text(z, '#stateTitle')) === 'אין חיבור' && (await p.isClosed() || true));
      await z.end('אין מצב');
    },
    // השמיים אומרים אמת: גשם יורד רק כשיורד גשם, החזית מופיעה רק כשהמכ"ם רואה גשם, והעיר באור של השעה
    async scene() {
      const look = p => p.evaluate(() => { const s = document.getElementById('sky'); return {rain: s.dataset.rain, bank: s.dataset.bank, front: parseFloat(s.style.getPropertyValue('--bx')), moon: +s.style.getPropertyValue('--mo'), night: document.documentElement.dataset.night, city: [...s.querySelectorAll('.city img')].filter(i => +i.style.getPropertyValue('--o') > .5).map(i => i.dataset.v).pop()}; });
      for (const [hour, city] of [['12:00', 'day'], ['16:25', 'gold'], ['21:00', 'night'], ['06:45', 'dawn']]) {
        const p = await open('', {now: Date.parse(`2026-12-28T${hour}:00+02:00`), phone: hour > '16'}), x = await look(p);
        ok(`השעה ${hour}: האור`, x.city === city && x.rain === 'false' && x.bank === 'false', JSON.stringify(x));
        ok(`השעה ${hour}: תמונת העיר נטענה`, await p.waitForFunction(c => { const i = document.querySelector(`.city [data-v=${c}]`); return i && i.complete && i.naturalWidth > 1000; }, city).then(() => true, () => false));
        ok(`השעה ${hour}: ירח ומפה כהה רק בלילה`, x.moon > 0 === (city === 'night') && x.night === String(city === 'night'), `${x.moon} ${x.night}`);
        await p.end(`השעה ${hour}`);
      }
      const now = Date.now(), all = states(now), seen = {};
      for (const k of ['quiet', 'early', 'imminent', 'now', 'stale']) { const p = await open('', {now, data: {status: {'public.json': all[k][0]}}}); seen[k] = await look(p); await p.end('שמיים, ' + k); }
      ok('חזית רק כשיש גשם קרוב', seen.quiet.bank === 'false' && seen.early.bank === 'true' && seen.now.bank === 'false' && seen.stale.bank === 'false', JSON.stringify(seen));
      ok('החזית מתקרבת עם הגשם', seen.imminent.front > seen.early.front, JSON.stringify(seen));
      ok('גשם יורד רק כשיורד', ['quiet', 'early', 'imminent', 'stale'].every(k => seen[k].rain === 'false') && seen.now.rain === 'true', JSON.stringify(seen));
      const p = await open('#ask');
      await p.click('#askDays button:nth-child(2)');
      ok('עמוד השאלה: השמיים של התשובה', (await look(p)).rain === 'true');
      await p.click('.bottom [data-tab=now]'); await p.waitForFunction(() => document.querySelector('#v-now #sky') && document.getElementById('sky').dataset.rain === 'false').catch(() => {});
      ok('בחזרה לעכשיו: השמיים של עכשיו', (await look(p)).rain === 'false' && await p.evaluate(() => document.querySelector('#v-now #sky') != null));
      await p.end('שמיים בין עמודים');
    },
    // כל עמוד בכמה רוחבים
    async layout() {
      const p = await open('', {phone: false});
      for (const w of [360, 412, 600, 768, 920, 1024, 1440, 1920]) {
        await p.setViewportSize({width: w, height: 800});
        for (const h of ['#now', '#forecast', '#ask', '#settings']) {
          await p.evaluate(x => { location.hash = x; }, h); await p.waitForTimeout(330);
          const out = await p.evaluate(() => [document.documentElement.scrollWidth - document.documentElement.clientWidth, [...document.querySelectorAll('.view:not([hidden]) :is(h2, h3, button, select, .eta, .wx, .verdict, .mapcard, .wd, .cl li)')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.left < -1 || r.right > innerWidth + 1) && !e.closest('.hours, .tablewrap, .leaflet-container'); }).map(e => e.className || e.tagName).slice(0, 3)]);
          ok(`רוחב ${w} ${h}`, out[0] <= 0 && !out[1].length, JSON.stringify(out));
        }
      }
      await p.end('רוחבים');
    }
  };
  const only = process.argv.slice(2), t0 = Date.now();
  await Promise.all(Object.entries(tests).filter(([k]) => !only.length || only.includes(k)).map(([k, f]) => f().catch(e => { bad++; console.log('✗', k, e.message.split('\n').slice(0, 24).join(' | ')); })));
  ok('בלי דיווח, הדף פונה רק לחברות שכתובות ב"פרטיות"', [...ASKED].every(h => ['tiles.openfreemap.org', 'api.open-meteo.com'].includes(h)), [...ASKED].join());
  console.log(`${good} בדיקות עברו, ${bad} נכשלו, ${Math.round((Date.now() - t0) / 1000)} שניות`);
  await browser.close(); server.close();
  process.exit(bad ? 1 : 0);
})();
