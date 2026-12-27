// השמיים שבראש כל עמוד. הם לא קישוט בלבד: הצבע לפי גובה השמש ברגע הזה, הירח בצורה שלו הלילה, העננים לפי התחזית הרשמית,
// חזית הגשם במרחק שהמכ"ם מודד (מגיעה מהים ומתקרבת לעיר), וגשם יורד רק כשיורד גשם.
// העיר צוירה מראש בתלת-ממד בחמישה מצבי אור (scripts/scene). הרחוק בה שקוף למחצה, ולכן האובך מקבל לבד את צבע השמיים
'use strict';
const Scene = (() => {
  const R = Math.PI / 180, clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), ramp = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };

  // ---------------------------------------------------------------- צבע: ערבוב ב-OKLab, כדי שהמעברים יישארו נקיים
  const lin = v => v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4, gam = v => v <= .0031308 ? 12.92 * v : 1.055 * v ** (1 / 2.4) - .055;
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
  const hex = c => '#' + c.map(v => Math.round(clamp(v) * 255).toString(16).padStart(2, '0')).join('');
  function lab(h) {
    const [r, g, b] = rgb(h).map(lin), l = Math.cbrt(.4122214708 * r + .5363325363 * g + .0514459929 * b), m = Math.cbrt(.2119034982 * r + .6806995451 * g + .1073969566 * b), s = Math.cbrt(.0883024619 * r + .2817188376 * g + .6299787005 * b);
    return [.2104542553 * l + .793617785 * m - .0040720468 * s, 1.9779984951 * l - 2.428592205 * m + .4505937099 * s, .0259040371 * l + .7827717662 * m - .808675766 * s];
  }
  function unlab([L, a, b]) {
    const l = (L + .3963377774 * a + .2158037573 * b) ** 3, m = (L - .1055613458 * a - .0638541728 * b) ** 3, s = (L - .0894841775 * a - 1.291485548 * b) ** 3;
    return hex([4.0767416621 * l - 3.3077115913 * m + .2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - .3413193965 * s, -.0041960863 * l - .7034186147 * m + 1.707614701 * s].map(v => gam(clamp(v))));
  }
  const mix = (a, b, t) => { const x = lab(a), y = lab(b); return unlab(x.map((v, i) => v + (y[i] - v) * t)); };
  const lum = h => { const [r, g, b] = rgb(h).map(lin); return .2126 * r + .7152 * g + .0722 * b; };

  // ---------------------------------------------------------------- השמש והירח, בקירוב של דקות
  function sun(t, lat = 32.08, lon = 34.85) {
    const d = new Date(t), n = (d - Date.UTC(d.getUTCFullYear(), 0, 0)) / 864e5, dec = -23.44 * Math.cos(2 * Math.PI / 365.25 * (n + 10)) * R, b = 2 * Math.PI * (n - 81) / 364;
    const eq = 9.87 * Math.sin(2 * b) - 7.53 * Math.cos(b) - 1.5 * Math.sin(b), hour = (((d.getUTCHours() + d.getUTCMinutes() / 60 + lon / 15 + eq / 60 - 12) * 15) % 360 + 540) % 360 - 180;
    return {alt: Math.asin(Math.sin(lat * R) * Math.sin(dec) + Math.cos(lat * R) * Math.cos(dec) * Math.cos(hour * R)) / R, hour};
  }
  const moonAge = t => { const a = (t - Date.UTC(2000, 0, 6, 18, 14)) / 864e5 / 29.530589; return a - Math.floor(a); };        // 0 מולד, 0.5 מלא

  // ---------------------------------------------------------------- הצבעים לפי גובה השמש: למעלה, מאחורי הטקסט, נמוך, באופק
  const SKY = [[-16, '#040918', '#0a1a3d', '#15305f', '#2b4d84'], [-8, '#081330', '#192c60', '#48497f', '#98688a'], [-2, '#162960', '#40447f', '#a4627c', '#f59d6b'], [4, '#1f4488', '#47589b', '#c98a86', '#ffcb93'], [13, '#0f4b95', '#2068b4', '#74aede', '#d3e8f5'], [32, '#0a4390', '#1768bd', '#58a5e5', '#bfe2f8']];
  const DULL = [['#2c3946', '#4a5a6b', '#7d8d9b', '#b4c0c9'], ['#060a12', '#0f1826', '#1a2738', '#2f4056']];                      // מעונן מאוד: ביום, בלילה
  function colors(alt, dull) {
    let i = SKY.findIndex(x => alt < x[0]); if (i < 0) i = SKY.length - 1; i = Math.max(1, i);
    const [a, b] = [SKY[i - 1], SKY[i]], t = clamp((alt - a[0]) / (b[0] - a[0])), dark = ramp(4, -9, alt);
    return [1, 2, 3, 4].map(k => mix(mix(a[k], b[k], t), mix(DULL[0][k - 1], DULL[1][k - 1], dark), clamp(dull)));
  }
  // צבע רקע לשעה בסרט השעות. תמיד כהה מספיק לטקסט לבן (ניגודיות 4.5)
  function tone(t, wet) {
    const {alt} = sun(t), c = colors(alt, wet * .8), k = mix(c[1], c[2], alt > -9 && alt < 9 ? .3 : .12);
    let out = k; for (let i = 0; i < 12 && 1.05 / (lum(out) + .05) < 4.8; i++) out = mix(out, c[0], .16);
    return out;
  }

  // ---------------------------------------------------------------- הציור
  const FILES = {over: [1600, 520], c1: [1100, 480], c2: [900, 400], bank: [1700, 620]}, pics = {}, tinted = {};
  const pic = n => pics[n] || (pics[n] = new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = bad; i.src = `scene/${n}.webp`; }));
  // העננים שמורים כבהירות ושקיפות. הצבע נקבע כאן: צד מוצל וצד מואר
  async function paint(cv, name, dark, light) {
    const key = dark + light; if (tinted[name] === key) return; tinted[name] = key;
    try {
      const i = await pic(name); if (tinted[name] !== key) return;
      const g = cv.getContext('2d'), a = rgb(dark).map(v => v * 255), b = rgb(light).map(v => v * 255); cv.width = i.naturalWidth; cv.height = i.naturalHeight; g.drawImage(i, 0, 0);
      const d = g.getImageData(0, 0, cv.width, cv.height), p = d.data;
      for (let q = 0; q < p.length; q += 4) if (p[q + 3]) { const k = Math.min(1, Math.max(0, (p[q] - 26) / 200)); p[q] = a[0] + (b[0] - a[0]) * k; p[q + 1] = a[1] + (b[1] - a[1]) * k; p[q + 2] = a[2] + (b[2] - a[2]) * k; }
      g.putImageData(d, 0, 0); cv.classList.add('ok');
      const m = cv.nextElementSibling; if (m && m.tagName === 'CANVAS' && m.className.includes('mir')) { m.width = cv.width; m.height = cv.height; m.getContext('2d').drawImage(cv, 0, 0); m.classList.add('ok'); }
    } catch (e) { delete tinted[name]; }
  }
  let el = null, q = null;
  function build(host) {
    el = host; let s = 7; const rnd = () => (s = (s * 16807) % 2147483647) / 2147483647;
    const stars = Array.from({length: 74}, (_, i) => `<circle cx="${Math.round(rnd() * 1600)}" cy="${Math.round(rnd() * 400)}" r="${(.5 + rnd() ** 3 * 1.2).toFixed(2)}" opacity="${(.3 + rnd() * .7).toFixed(2)}"${i % 8 ? '' : ` class="tw" style="animation-delay:-${(rnd() * 6).toFixed(1)}s"`}/>`).join('');
    host.innerHTML = `<svg class="stars" viewBox="0 0 1600 600" preserveAspectRatio="xMidYMin slice">${stars}</svg><i class="orb hi"></i><i class="orb lo"></i><i class="orb moon"></i><canvas class="cu c1"></canvas><canvas class="cu c2"></canvas><canvas class="over"></canvas>` +
      `<div class="bank"><i class="curtain"></i><canvas></canvas><canvas class="mir"></canvas></div><div class="city"></div><i class="fall f1"></i><i class="fall f2"></i>`;
    q = c => host.querySelector(c);
  }
  // תמונת העיר נטענת רק כשהאור הזה באמת נראה
  function city(list) {
    const box = q('.city'), small = matchMedia('(max-width: 760px)').matches, top = list.map(x => x[1] >= .98).lastIndexOf(true);
    list.forEach(([name, o], i) => {
      let im = box.querySelector(`[data-v=${name}]`); const on = o > .02 && i >= top;
      if (on && !im) { im = new Image(); im.alt = ''; im.dataset.v = name; im.decoding = 'async'; im.onload = () => im.classList.add('ok'); im.src = `scene/${name}${small ? '-m' : ''}.webp`; im.style.zIndex = i; box.append(im); }
      if (im) im.style.setProperty('--o', on ? o.toFixed(2) : 0);
    });
  }
  // העמוד כולו בצבע השמיים שלמעלה, והכרטיסים בהירים ממנו במעט
  const page = top => { const st = document.documentElement.style; st.setProperty('--sky', top); st.setProperty('--card', mix(top, '#a9c8f5', .14)); };
  // clouds 0..1 כמה מעונן, km המרחק של הגשם (null = אין), raining = יורד עכשיו, dull = אין נתונים
  function set({t = Date.now(), clouds = 0, km = null, raining = false, dull = 0} = {}) {
    if (!el) return;
    const {alt, hour} = sun(t), near = km == null || raining ? 0 : clamp(1 - km / 80), g = clamp(Math.max(dull, raining ? 1 : Math.max(ramp(.5, 1, clouds) * .8, near * .75))), c = colors(alt, g);
    const night = ramp(1, -9, alt), dusk = ramp(-8, 1, alt) * ramp(13, 5, alt), day = alt > -4, x = day ? clamp(.5 - hour / 150, .05, .95) : 0, st = el.style;
    c.forEach((v, i) => st.setProperty('--s' + i, v)); page(c[0]); document.querySelector('meta[name=theme-color]')?.setAttribute('content', c[0]);
    st.setProperty('--hi', (ramp(9, 15, alt) * (1 - g)).toFixed(2)); st.setProperty('--lo', (dusk * clamp(1 - g * 1.2)).toFixed(2)); st.setProperty('--mo', (ramp(-4, -9, alt) * clamp(1 - g * 1.05)).toFixed(2)); st.setProperty('--st', (night * clamp(1 - g * 1.15)).toFixed(2));
    st.setProperty('--lx', (x * 100).toFixed(1) + '%'); st.setProperty('--ly', (.42 + clamp(alt / 12) * .3).toFixed(2));
    const cu = clamp(raining ? 0 : .25 + clouds * 1.1) * (1 - g * .55);
    st.setProperty('--cu', cu.toFixed(2)); st.setProperty('--ov', ramp(.35, .95, g).toFixed(2)); el.dataset.rain = raining;
    // החזית מגיעה מהים: 80 ק"מ = בקצה השמאלי, מעל העיר = לכל הרוחב
    el.dataset.bank = km != null && !raining; if (km != null) st.setProperty('--bx', (12 + clamp(1 - km / 80) * 84).toFixed(1) + '%');
    const wet = [mix('#2d3945', '#0a1019', night), mix('#647382', '#22303f', night)];
    if (cu > .03) { const a = mix(mix('#8fb4da', '#8a6c92', dusk), '#101d38', night), b = mix(mix('#ffffff', '#ffd4b2', dusk), '#40598a', night); paint(q('.c1'), 'c1', a, b); paint(q('.c2'), 'c2', a, b); }
    if (g > .35) paint(q('.over'), 'over', wet[0], wet[1]);
    st.setProperty('--cv', mix('#55677a', '#111a28', night));
    if (km != null && !raining) paint(q('.bank canvas'), 'bank', mix('#2b3743', '#0b121c', night), mix('#677686', '#2b3a4d', night));
    city([['day', 1], [hour < 0 ? 'dawn' : 'gold', dusk], ['grey', ramp(.3, .85, g)], ['night', night]]);
    if (!day || alt < 0) {
      const a = moonAge(t), k = Math.cos(2 * Math.PI * a), wax = a < .5;                        // הצד המואר: גדל מימין, קטן משמאל
      q('.moon').innerHTML = `<svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="49" class="md"/><path d="M50 1A49 49 0 0 ${wax ? 1 : 0} 50 99A${Math.abs(k * 49).toFixed(1)} 49 0 0 ${(k > 0) === wax ? 0 : 1} 50 1Z" class="ml"/></svg>`;
    }
  }
  return {build, set, sun, moonAge, colors, tone, mix, lum, FILES, get el() { return el; }};
})();
if (typeof module !== 'undefined') module.exports = Scene;
