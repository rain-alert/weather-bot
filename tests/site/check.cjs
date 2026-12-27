// בדיקת האתר הציבורי בדפדפן אמיתי, עם נתונים מלאכותיים (fixture.cjs) ובלי אינטרנט: כל מצבי ההתראה, השאלה "האם ירד גשם?",
// התחזית, הערים, החלפת שעון, צופה מחו"ל, תחזית שלא התעדכנה, וכשאין תחזית בכלל.
//   npm i --no-save playwright && npx playwright install chromium && node tests/site/check.cjs
const {chromium, devices} = require('playwright'), http = require('http'), fs = require('fs'), path = require('path');
const {forecast, states, SPARE} = require('./fixture.cjs');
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
    async cities() {
      const p = await open('#cities', {phone: false});
      await p.click('#cityDays button:nth-child(2)');
      // תל אביב וגבעת שמואל כמעט באותה נקודה, ולכן על כל הארץ רואים רק אחת מהן
      ok('5 ערים', (await p.$$('.cl li')).length === 5 && (await p.$$('path.cdot')).length === 4);
      ok('סיכוי גבוה מחר', (await p.$$('path.cdot.s4')).length === 4 && (await text(p, '.cl li')).includes('95%+'), await text(p, '.cl li'));
      await p.locator('path.cdot').first().click({force: true});
      ok('נקודה על המפה נפתחת', /95%\+ · [\d–~]+ מ״מ/.test(await text(p, '.cpop')), await text(p, '.cpop'));
      await p.click('#cityAdd'); await p.fill('#placeQ', 'יפו'); await p.click('#placeRes button');
      ok('עיר נוספה', (await p.$$('.cl li')).length === 6);
      await p.click('.cl .rm');
      ok('עיר הוסרה', (await p.$$('.cl li')).length === 5);
      await p.click('.cl li:first-child a');
      await p.waitForSelector('#v-ask:not([hidden]) .verdict');
      ok('מעיר לתשובה', (await text(p, '.vq')).startsWith('מחר'));
      await p.end('ערים');
    },
    async home() {
      const p = await open('');
      ok('הטמפרטורה עכשיו', /^\d+° בהיר מקסימום ↑18° מינימום ↓9°$/.test(await seen(p, '#wxNow')), await seen(p, '#wxNow'));
      ok('הגשם הבא', (await text(p, '#nextRain')).startsWith('מחר, 06:00') && (await p.$$('.week .wd')).length === 7, await text(p, '#nextRain'));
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
      for (const nav of ['.bottom', '.top']) ok(`סדר העמודים ${nav}`, (await p.$$eval(`${nav} [data-tab]`, x => x.map(a => a.textContent))).join() === 'עכשיו,תחזית,ירד גשם?,ערים');
      for (const [h, most] of [['now', 175], ['forecast', 140], ['ask', 150], ['cities', 100]]) {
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
      ok('תחתית: המקורות, והשירות אינו אחראי ואינו צד לפרסום', /השירות המטאורולוגי הישראלי \(אינו אחראי למידע ואינו צד לפרסומו\).*Open-Meteo/.test(foot), foot);
      ok('תחתית: ייתכנו טעויות', foot.includes('לא רשמי. ייתכנו טעויות, והשימוש באחריותך'), foot);
      await p.click('#about');
      const t = await seen(p, '#aboutDlg'), links = await p.$$eval('#aboutDlg a', x => x.map(a => a.href));
      for (const x of ['ולא שירות רשמי', 'השימוש באחריותך בלבד', 'לא אוסף מידע', 'כתובת IP', 'השירות אינו אחראי למידע או לשימוש בו, ואינו צד לפרסומו', 'ECMWF, DWD, NOAA, Météo-France, ECCC, CMA', 'Met Office, © Crown copyright', 'ברישיון CC BY-SA 4.0']) ok(`אודות: ${x}`, t.includes(x), t);
      for (const x of ['https://ims.gov.il', 'https://www.oref.org.il', 'https://www.rainviewer.com', 'https://open-meteo.com', 'licenses/by/4.0', 'licenses/by-sa/4.0', 'https://openfreemap.org', 'https://openmaptiles.org', 'https://www.openstreetmap.org/copyright', 'pikud-haoref-api', 'LICENSE']) ok(`אודות: קישור ל-${x}`, links.some(l => l.includes(x)), links.join(' '));
      ok('אודות: קובץ הרישיון קיים', (await p.request.get(links.find(l => l.endsWith('.LICENSE')))).ok());
      await p.click('#aboutDlg [data-close]');
      ok('אודות: נסגר', !(await p.isVisible('#aboutDlg')));
      for (const f of ['index.html', 'map.js']) ok(`המפה: הקרדיט המלא ב-${f}`, /openmaptiles\.org" rel="noopener">© OpenMapTiles<\/a> <a href="https:\/\/www\.openstreetmap\.org\/copyright" rel="noopener">© OpenStreetMap/.test(fs.readFileSync(path.join(DOCS, f), 'utf8')));
      // בלי שרת המפות: קו החוף של האתר עצמו, ובשום מקרה לא מפה של חברה אחרת
      await p.waitForSelector('.cityname');
      ok('מפת הגיבוי: יבשה, ערים ומכ״ם', (await p.$$('#map .leaflet-land-pane path')).length === 1 && (await p.$$('#map .cityname')).length === 6 && (await p.$$('.radarimg')).length === 13);
      ok('מפת הגיבוי: הקרדיט שלה', /השירות המטאורולוגי · Natural Earth/.test(await seen(p, '#mapSrc')), await seen(p, '#mapSrc'));
      await p.evaluate(() => { location.hash = 'cities'; }); await p.waitForSelector('#cityMap .cityname');
      ok('ערים: הקרדיט של מפת הגיבוי', (await seen(p, '#citySrc')) === 'Natural Earth' && (await p.$$('#cityMap .cdot')).length === 4, await seen(p, '#citySrc'));
      await p.end('קרדיטים');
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
        for (const h of ['#now', '#forecast', '#ask', '#cities']) {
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
  ok('הדף פונה רק לחברות שכתובות ב"פרטיות"', [...ASKED].every(h => ['tiles.openfreemap.org', 'api.open-meteo.com'].includes(h)), [...ASKED].join());
  console.log(`${good} בדיקות עברו, ${bad} נכשלו, ${Math.round((Date.now() - t0) / 1000)} שניות`);
  await browser.close(); server.close();
  process.exit(bad ? 1 : 0);
})();
