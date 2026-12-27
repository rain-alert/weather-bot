// האתר האישי האמיתי, אחרי כל העלאה: נפתח, מראה רק את דף הכניסה, וכפתור הכניסה מגיע ל-Google. בלי להיכנס ובלי סודות. רץ מ-private.yml
const {chromium} = require('playwright'), fs = require('fs'), path = require('path');
const SITE = path.join(__dirname, '..', 'site'), PROJECT = /projectId: '([^']+)'/.exec(fs.readFileSync(path.join(SITE, 'config.js'), 'utf8'))[1];
const URL_ = process.argv[2] || `https://${PROJECT}.web.app/`, LOCAL = !URL_.startsWith('https:');
let bad = 0;
const ok = (name, v, info = '') => { if (!v) bad++; console.log(v ? '✓' : '✗', name, v ? '' : info); };

(async () => {
  const browser = await chromium.launch(process.env.CHROMIUM ? {executablePath: process.env.CHROMIUM} : {}), p = await browser.newPage({locale: 'he-IL'}), errs = [];
  p.setDefaultTimeout(20000);
  p.on('pageerror', e => errs.push(e.message));
  p.on('console', m => { if (m.type() === 'error') errs.push(m.text()); });
  p.on('response', r => { if (r.status() >= 400) errs.push(`${r.status()} ${r.url().split('?')[0]}`); });
  const h = (await p.goto(URL_)).headers();
  ok('כותרות האבטחה', /script-src 'self'/.test(h['content-security-policy']) && h['x-frame-options'] === 'DENY' && /noindex/.test(h['x-robots-tag']), JSON.stringify(h).slice(0, 300));
  await p.waitForSelector('#login', {state: 'visible'});
  const seen = (await p.innerText('body')).replace(/\s+/g, ' ').trim(), views = await p.$$eval('.view', v => v.map(x => x.textContent.trim()).join(''));
  ok('בלי כניסה רואים רק את דף הכניסה', !views && !(await p.isVisible('#app')) && !(await p.isVisible('[data-nav]')) && seen.length < 250, `${seen.length} ${views.length}`);
  const live = await (await p.request.get(URL_ + 'private.js')).text();
  ok('הקוד באתר הוא הקוד שבריפו', live === fs.readFileSync(path.join(SITE, 'private.js'), 'utf8'), live.length);
  ok('בלי שגיאות', !errs.length, errs.slice(0, 3).join(' | '));
  if (!LOCAL) {
    let to = '';
    for (let i = 0; i < 2 && !to.startsWith('https://accounts.google.com/'); i++) {
      const [w] = await Promise.all([p.waitForEvent('popup'), p.click('#login')]);
      await w.waitForURL(/^https:\/\/accounts\.google\.com\//, {timeout: 20000}).catch(() => {});
      to = w.url();
      await w.close();
      await p.waitForSelector('#login', {state: 'visible'});
    }
    // אותה הרשאה נכתבת בשתי צורות: email או .../auth/userinfo.email
    const scope = (new URL(to).searchParams.get('scope') || '').split(/\s+/).filter(Boolean).map(x => x.replace(/^https:\/\/www\.googleapis\.com\/auth\/userinfo\./, '')).sort().join(' ');
    ok('כפתור הכניסה פותח את Google, ומבקש רק שם, כתובת ותמונה', to.startsWith('https://accounts.google.com/') && scope === 'email openid profile', `${to.split('?')[0]} ${scope}`);
  }
  await browser.close();
  process.exit(bad ? 1 : 0);
})().catch(e => { console.log('✗', e.message.split('\n')[0]); process.exit(1); });
