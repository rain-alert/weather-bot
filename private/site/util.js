// עזרים קטנים של האתר האישי: זמנים, ניקוי HTML של טלגרם, שמירה מקומית
export const TZ = 'Asia/Jerusalem';
export const $ = id => document.getElementById(id);
export const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
export const bdi = v => `<bdi>${esc(v)}</bdi>`;
const fmt = o => new Intl.DateTimeFormat('he-IL', {timeZone: TZ, ...o});
const F = {hm: fmt({hour: '2-digit', minute: '2-digit', hour12: false}), hms: fmt({hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false}),
  day: fmt({weekday: 'long', day: 'numeric', month: 'long'}), short: fmt({day: 'numeric', month: 'numeric'})};
const KEY = new Intl.DateTimeFormat('en-CA', {timeZone: TZ});
export const hm = d => F.hm.format(d), hms = d => F.hms.format(d), short = d => F.short.format(d), dayKey = d => KEY.format(d);
export const dayName = d => {
  const k = dayKey(d);
  return k === dayKey(new Date()) ? 'היום' : k === dayKey(new Date(Date.now() - 864e5)) ? 'אתמול' : F.day.format(d);
};
// השעה הזאת בישראל בתאריך הזה, גם בשעון קיץ
export const atTime = (key, time) => {
  for (const off of ['+02:00', '+03:00']) { const d = new Date(`${key}T${time}:00${off}`); if (dayKey(d) === key && hm(d) === time) return d; }
  return new Date(`${key}T${time}:00+02:00`);
};
export const dayStart = key => atTime(key, '00:00');
export const ago = m => m < 1 ? 'עכשיו' : m === 1 ? 'לפני דקה' : m < 60 ? `לפני ${m} דק׳` : m < 1440 ? `לפני ${Math.round(m / 60)} שע׳` : `לפני ${Math.round(m / 1440)} ימים`;
export const store = {
  get(k, d) { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
  set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} }
};
export const median = a => { const s = a.filter(x => x != null && isFinite(x)).sort((x, y) => x - y); return s.length ? s[Math.floor(s.length / 2)] : null; };
export const pctl = (a, q) => { const s = a.filter(x => x != null && isFinite(x)).sort((x, y) => x - y); return s.length ? s[Math.min(s.length - 1, Math.floor(s.length * q))] : null; };
export const chip = (text, cls = '') => `<span class="badge ${cls}">${esc(text)}</span>`;

// מסנן את ה-HTML של טלגרם: רק התגיות שטלגרם עצמו מציג, וקישורים רק ל-http(s)
const TAGS = {B: 'b', STRONG: 'b', I: 'i', EM: 'i', U: 'u', INS: 'u', S: 's', STRIKE: 's', DEL: 's', CODE: 'code', PRE: 'code', BLOCKQUOTE: 'q', 'TG-SPOILER': 'span'};
const parse = t => new DOMParser().parseFromString(`<div>${t}</div>`, 'text/html').body;
export function tgHtml(text, plain) {
  if (plain) return esc(text);
  const walk = n => [...n.childNodes].map(c => {
    if (c.nodeType === 3) return esc(c.textContent);
    if (c.nodeType !== 1) return '';
    const inner = walk(c);
    if (c.tagName === 'A') {
      const h = c.getAttribute('href') || '';
      return /^https?:\/\//i.test(h) ? `<a href="${esc(h)}" target="_blank" rel="noopener noreferrer">${inner}</a>` : inner;
    }
    if (c.tagName === 'BR') return '\n';
    const t = TAGS[c.tagName];
    return t ? `<${t}>${inner}</${t}>` : inner;
  }).join('');
  const b = parse(text);
  return walk(b.firstChild || b);
}
export const plainText = t => (parse(t).textContent || '').trim();
