// דיווח "יורד גשם עכשיו" (7.3): הכפתור בראש העמוד "עכשיו", במקום שבו היה כתוב מתי הנתונים התעדכנו.
// אותו טופס של Google, אותם כללים ואותו מספר מכשיר כמו בדף המשפחה (report.html), עם קוד אחר. הבוט כותב את הקוד ב-public.json
// (report), ובלעדיו הכפתור לא מוצג. לכבות הכל: PUBLIC_REPORT_CODE ב-rainbot/config.py.
// נשלחים רק השעה ומספר אקראי שנשמר בדפדפן (כתוב בפרטיות, בחלונית "אודות")
'use strict';
(() => {
  const FORM = 'https://docs.google.com/forms/d/e/1FAIpQLSfXIKPBJ48RkQ68uSadcXUz1qzMcKLNvUmATQSH7QjJ-BH98A/formResponse', CODE = 'entry.735531851', TIME = 'entry.236629925';
  const GAP = 15 * 60000;                        // דיווח אחד למכשיר כל 15 דקות. גם הבוט בודק את זה (PUBLIC_RATE_MIN)
  const ic = d => `<svg viewBox="0 0 48 48" fill="none" stroke="currentColor" stroke-width="3.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
  const UMBRELLA = ic('<path d="M7 27a17 17 0 0 1 34 0z" fill="currentColor"/><path d="M24 27v11.5a4 4 0 0 1-8 0M24 7v3M9 5v5M39 5v5M31.5 2v3.5M16.5 2v3.5"/>'), DONE = ic('<path d="M10 25.5 20 35.5 39 14.5"/>');
  const dlg = $('repDlg'), go = $('repGo'), sure = $('repSure'), kept = {};
  const read = k => { try { return localStorage.getItem(k) ?? kept[k]; } catch (e) { return kept[k]; } };
  const write = (k, v) => { kept[k] = v; try { localStorage.setItem(k, v); } catch (e) { /* גלישה פרטית: נשמר רק עד שסוגרים */ } };
  let code = null, step = 'ready', timer = 0;     // ready -> sure -> sending -> ready, ועד שעוברות 15 דקות: wait. failed: לא נשלח

  // כמה זמן נשאר עד שאפשר לדווח שוב. שעה עתידית (השעון במכשיר הוחזר אחורה) לא חוסמת
  const left = () => { const x = Number(read('rain_last') || 0) + GAP - Date.now(); return x > 0 && x <= GAP ? x : 0; };
  function device() {
    let id = read('rain_dev');
    if (!id) write('rain_dev', id = Array.from({length: 5}, () => 'abcdefghjkmnpqrstuvwxyz23456789'[Math.floor(Math.random() * 31)]).join(''));
    return id;
  }

  let drawn = '';
  function draw() {
    const wait = left(), last = new Date(Date.now() + wait - GAP), now = wait ? 'wait' : step;
    dlg.dataset.step = now;
    dlg.dataset.wet = !!wait || ((S && S.now) || {}).state === 'now';           // אחרי דיווח, או כשהמכ"ם רואה גשם, יורד גם כאן
    dlg.style.setProperty('--left', (wait / GAP).toFixed(4));
    if (drawn === now) return;
    drawn = now;
    sure.hidden = now !== 'sure'; $('repIn').inert = now === 'sure';
    go.disabled = now === 'wait' || now === 'sending';
    go.innerHTML = now === 'wait' ? `${DONE}<span>נרשם<br>${bdi(hm(last))}</span>` : now === 'sending' ? '<span>שולח…</span>' : `${UMBRELLA}<span>יורד גשם<br>עכשיו</span>`;
    $('repT').textContent = now === 'wait' ? 'תודה!' : 'יורד גשם?';
    $('repMsg').innerHTML = now === 'wait' ? `אפשר לדווח שוב ב-${bdi(hm(new Date(last.getTime() + GAP)))}` : now === 'failed' ? 'לא נשלח, אין חיבור. אפשר לנסות שוב' : '';
  }
  const to = (x, focus) => { step = x; draw(); if (focus) focus.focus({preventScroll: true}); };

  async function send() {
    to('sending', $('repT'));
    const at = Date.now(), stop = new AbortController(), late = setTimeout(() => stop.abort(), 15000);
    try {
      // Google לא מחזיר תשובה שהדף יכול לקרוא (no-cors). אם אין שגיאת רשת, הדיווח הגיע
      await fetch(FORM, {method: 'POST', mode: 'no-cors', body: new URLSearchParams({[CODE]: `${code}.${device()}`, [TIME]: 't' + at}), signal: stop.signal});
      write('rain_last', String(at));
      to('ready', $('repT'));
    } catch (e) { to('failed', go); }
    clearTimeout(late);
  }

  $('tell').onclick = () => {
    const from = $('sky'), sky = $('repSky');     // אותם שמיים ואותה עיר כמו בעמוד עצמו ברגע הזה
    ['--s0', '--s1', '--s2', '--s3'].forEach(k => sky.style.setProperty(k, from.style.getPropertyValue(k)));
    sky.querySelector('.city').innerHTML = from.querySelector('.city').innerHTML;
    step = 'ready'; drawn = ''; draw();
    dlg.showModal();
    clearInterval(timer); timer = setInterval(draw, 1000);
  };
  go.onclick = () => to('sure', $('repQ'));
  $('repYes').onclick = send;
  $('repNo').onclick = () => to('ready', go);
  dlg.addEventListener('cancel', e => { if (step === 'sure') { e.preventDefault(); to('ready', go); } });      // Esc סוגר קודם את השאלה
  dlg.addEventListener('close', () => clearInterval(timer));

  window.drawReport = s => { code = /^[a-z0-9]{4,12}$/i.test(s.report || '') ? s.report : null; $('tell').hidden = !code; };
  if (S) window.drawReport(S);
})();
