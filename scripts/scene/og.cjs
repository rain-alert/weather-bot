// תמונת השיתוף של האתר (docs/og.jpg), מהשמיים ומהעיר של האתר עצמו: node scripts/scene/og.cjs
const {chromium} = require('playwright'), http = require('http'), fs = require('fs'), path = require('path');
const DOCS = path.join(__dirname, '..', '..', 'docs'), TYPE = {'.js': 'text/javascript', '.css': 'text/css', '.woff2': 'font/woff2', '.webp': 'image/webp'};
const PAGE = `<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><link rel="stylesheet" href="vendor/fonts/rubik.css"><link rel="stylesheet" href="site.css"><style>
body{width:1200px;height:630px;overflow:hidden;color:#fff}.sky{position:absolute;inset:0;--strip:266px}.t{position:absolute;inset-inline-start:72px;top:64px}
b{display:block;font-size:118px;font-weight:800;line-height:1;letter-spacing:-.035em}p{font-size:37px;margin-top:22px;font-weight:500}.sky .city{height:266px}.orb.lo{display:none}</style>
<div class="sky" id="sky"></div><div class="t"><b>האם ירד גשם?</b><p>מכ״ם חי ותחזית לכל יישוב בישראל</p></div><script src="scene.js"></script>
<script>Scene.build(document.getElementById('sky')); Scene.set({t: Date.parse('2026-12-27T16:20:00+02:00'), clouds: .3, km: 48});</script>`;
const server = http.createServer((q, r) => {
  const u = decodeURIComponent(q.url.split('?')[0]);
  if (u === '/') { r.writeHead(200, {'content-type': 'text/html'}); return r.end(PAGE); }
  fs.readFile(path.join(DOCS, u), (e, b) => { r.writeHead(e ? 404 : 200, {'content-type': TYPE[path.extname(u)] || 'application/octet-stream'}); r.end(b); });
}).listen(0, '127.0.0.1', async () => {
  const b = await chromium.launch(), p = await b.newPage({viewport: {width: 1200, height: 630}, reducedMotion: 'reduce'});
  await p.goto(`http://127.0.0.1:${server.address().port}/`);
  await p.waitForFunction(() => document.querySelector('.city img.ok') && document.querySelector('.bank canvas.ok'));
  await p.waitForTimeout(1500);
  await p.screenshot({path: path.join(DOCS, 'og.jpg'), type: 'jpeg', quality: 86});
  await b.close(); server.close();
});
