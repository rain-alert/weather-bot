// המפות: הרקע (OpenFreeMap בעברית) ומפת המכ"ם בעמוד "עכשיו"
'use strict';
const Maps = (() => {
  const loadJs = u => new Promise((ok, bad) => { const s = document.createElement('script'); s.src = u; s.onload = ok; s.onerror = bad; document.head.appendChild(s); });
  let lib = null;
  // הספרייה והסגנון נטענים פעם אחת, רק כשמפה באמת מוצגת
  const vector = () => lib || (lib = (async () => {
    const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = 'vendor/maplibre-gl.css'; document.head.appendChild(css);
    await loadJs('vendor/maplibre-gl.js');
    await loadJs('vendor/leaflet-maplibre-gl.js');
    try { await maplibregl.setRTLTextPlugin(new URL('vendor/mapbox-gl-rtl-text.min.js', location.href).href, false); } catch (e) {}
    return hebrew(await (await fetch('https://tiles.openfreemap.org/styles/liberty')).json());
  })());

  function hebrew(st) {
    // שמות של מקומות: רק ערים, עיירות ויישובים, בעברית. בלי שמות של מדינות, אזורים או שטחים (9.12), ובלי מגיני כבישים
    const okPlace = l => l['source-layer'] !== 'place' || (/(city|town|village)/.test(l.id) && !/(country|state|other|continent)/.test(l.id));
    st.layers = st.layers.filter(l => !/shield/.test(l.id) && (l['source-layer'] !== 'boundary' || l.id === 'boundary_2' || l.id === 'boundary_disputed') && okPlace(l));
    st.layers.forEach(l => { if (l.layout && l.layout['text-field']) l.layout['text-field'] = ['coalesce', ['get', 'name:he'], ['get', 'name']]; });
    // גבולות בינלאומיים בלבד. קטע שבצד אחד שלו ישראל ובצד השני אין מדינה (הקו הירוק וקו עזה) לא מוצג
    const onlyIsr = (x, y) => ['all', ['==', ['get', x], 'ISR'], ['!', ['has', y]]];
    const intl = st.layers.find(l => l.id === 'boundary_2');
    if (intl) intl.filter = ['all', intl.filter, ['!', onlyIsr('adm0_l', 'adm0_r')], ['!', onlyIsr('adm0_r', 'adm0_l')]];
    // רמת הגולן: הקו שישראל מגדירה כגבול עם סוריה, רציף כמו שאר הגבולות, וגם קטע הירמוך. קווים אחרים במחלוקת לא מוצגים
    const golan = st.layers.find(l => l.id === 'boundary_disputed');
    if (golan) {
      golan.filter = ['all', ['!=', ['get', 'maritime'], 1], ['any', ['==', ['get', 'claimed_by'], 'IL'], ['all', ['==', ['get', 'claimed_by'], 'SY'], ['in', 'ישראל', ['coalesce', ['get', 'disputed_name'], '']]]]];
      if (intl) golan.paint = JSON.parse(JSON.stringify(intl.paint));
    }
    // רקע מתחת לגשם, ושמות מעליו
    return {ground: {...st, layers: st.layers.filter(l => l.type !== 'symbol')}, names: {...st, layers: st.layers.filter(l => l.type === 'symbol')}};
  }
  // הקרדיט שהרישיון של המפה מחייב, עם הקישורים. הוא מוצג מתחת לכל מפה
  let credit = '<a href="https://openmaptiles.org" rel="noopener">© OpenMapTiles</a> <a href="https://www.openstreetmap.org/copyright" rel="noopener">© OpenStreetMap</a>';
  // המפה לא נטענה: קו החוף וכמה ערים מקובץ של האתר עצמו (scripts/land.py), בלי לפנות לשרת מפות אחר
  async function plain(map) {
    const {land, cities} = await (await fetch('land.json')).json();
    map.createPane('land').style.zIndex = 210;                                  // מתחת לתמונות המכ"ם
    const ground = L.polygon(land.map(x => [x]), {pane: 'land', stroke: false, fillOpacity: 1, interactive: false}).addTo(map);
    const paint = () => { map.getContainer().style.background = isDark() ? '#0c1420' : '#bfd3f7'; ground.setStyle({fillColor: isDark() ? '#30435c' : '#f6f2ec'}); };
    cities.forEach(([name, lat, lon, sea]) => L.marker([lat, lon], {pane: 'names', interactive: false, keyboard: false, icon: L.divIcon({className: `cityname${sea ? ' sea' : ''}`, iconSize: null, html: esc(name)})}).addTo(map));
    paint();
    addEventListener('themechange', paint);
    credit = 'Natural Earth';
  }

  function create(id, view, zoom, opts) {
    const map = L.map(id, {zoomControl: false, attributionControl: false, minZoom: 6, maxZoom: 11, zoomSnap: .25, keyboard: true, ...opts}).setView(view, zoom);
    L.control.zoom({position: 'topleft', zoomInTitle: 'התקרבות', zoomOutTitle: 'התרחקות', zoomInText: '+', zoomOutText: '−'}).addTo(map);
    map.createPane('names'); map.getPane('names').style.zIndex = 450; map.getPane('names').style.pointerEvents = 'none';
    map.ready = vector().then(st => {
      const g = L.maplibreGL({style: st.ground, interactive: false}).addTo(map), n = L.maplibreGL({style: st.names, interactive: false, pane: 'names'}).addTo(map);
      [g, n].forEach(x => { x.getContainer().classList.add('basemap'); x.getContainer().setAttribute('aria-hidden', 'true'); });     // ציור רקע. לקורא מסך יש את התיאור של המפה עצמה
      // בלילה הסגנון הופך את הצבעים. היבשה והים מקבלים צבעים שההיפוך שלהם הוא כחול-לילה, והים כהה מהיבשה: כך רואים היטב את הגשם
      const ml = g.getMaplibreMap(), find = f => (st.ground.layers.find(f) || {}).id, back = find(l => l.type === 'background'), sea = find(l => l['source-layer'] === 'water' && l.type === 'fill');
      const paint = () => { if (back) ml.setPaintProperty(back, 'background-color', isDark() ? '#b4dcff' : '#f8f4f0'); if (sea) ml.setPaintProperty(sea, 'fill-color', isDark() ? '#eef6ff' : 'rgb(158,189,255)'); };
      if (ml.isStyleLoaded()) paint(); else ml.once('styledata', paint);
      addEventListener('themechange', paint);
    }).catch(e => { console.warn('מפת הרקע לא נטענה', e); return plain(map); });
    return map;
  }
  return {create, credit: () => credit};
})();

// ------------------------------------------------------------------ מפת המכ"ם
(() => {
  const PLAY = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
  const PAUSE = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';
  $('play').innerHTML = PLAY;
  const message = text => { $('mapMsg').textContent = text || ''; $('mapMsg').hidden = !text; $('play').disabled = $('sl').disabled = !!text; };
  if (!window.L) { message('המפה לא נטענה'); return; }
  const at = [HOME.lat, HOME.lon], COUNTRY = [[29.45, 34.2], [33.35, 35.9]], NEAR = 9, map = Maps.create('map', at, NEAR);
  // מעבר בין הסביבה של גבעת שמואל לכל הארץ
  const wide = L.control({position: 'topleft'}), far = () => map.getZoom() < NEAR - 1;
  wide.onAdd = () => {
    const b = L.DomUtil.create('button', 'wide'), name = () => { b.textContent = far() ? 'גבעת שמואל' : 'כל הארץ'; };
    b.type = 'button'; b.dir = 'rtl'; name(); map.on('zoomend', name);
    b.onclick = () => far() ? map.setView(at, NEAR) : map.fitBounds(COUNTRY, {paddingTopLeft: [0, 30], paddingBottomRight: [0, 64]});
    const box = L.DomUtil.create('div', 'mapbtns');
    box.append(fullBtn, b);
    L.DomEvent.disableClickPropagation(box);
    return box;
  };
  // מסך מלא: הכרטיס עצמו נפתח על כל המסך (site.css, .mapfull). סוגרים בכפתור, ב-Escape או ב"חזרה" של הטלפון
  const root = document.documentElement, card = $('map').closest('.mapcard'), fullBtn = L.DomUtil.create('button', 'fullbtn');
  const icon = d => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${d}"/></svg>`;
  const isFull = () => root.classList.contains('mapfull');
  let back = 0;
  function full(on) {
    if (on) back = scrollY;
    card.parentElement.style.minHeight = on ? `${card.parentElement.offsetHeight}px` : '';                     // הדף שמתחת לא קופץ
    root.classList.toggle('mapfull', on);
    // כל מה שמתחת למפה לא נגיש במקלדת ולקורא מסך
    for (let x = card; x !== document.body; x = x.parentElement) [...x.parentElement.children].forEach(y => { if (y !== x && !/^(SCRIPT|DIALOG)$/.test(y.tagName)) y.inert = on; });
    fullBtn.innerHTML = icon(on ? 'M6 6l12 12M18 6 6 18' : 'M14 4h6v6M20 4l-7 7M10 20H4v-6M4 20l7-7');
    fullBtn.setAttribute('aria-label', on ? 'יציאה ממסך מלא' : 'מפת המכ״ם במסך מלא');
    if (!on && back) scrollTo({top: back, behavior: 'instant'});
  }
  fullBtn.type = 'button';
  fullBtn.onclick = () => { if (isFull()) history.back(); else { history.pushState({mapfull: 1}, ''); full(true); } };
  addEventListener('popstate', () => { if (isFull()) full(false); });
  addEventListener('keydown', e => { if (e.key === 'Escape' && isFull()) history.back(); });
  full(false);
  wide.addTo(map);
  L.marker(at, {interactive: false, keyboard: false, icon: L.divIcon({className: 'home', iconSize: [18, 18]})}).addTo(map);
  map.ready.then(() => { $('mapSrc').innerHTML = `<a href="https://ims.gov.il" rel="noopener">השירות המטאורולוגי</a> · <span lang="en" dir="ltr">${Maps.credit()}</span>`; });
  new ResizeObserver(() => map.invalidateSize()).observe($('map'));

  let frames = [], layers = [], now = 0, timer = null, shown = '';
  // "חי" רק כשהתמונה האחרונה באמת חדשה. כשהשירות מפסיק לפרסם כתוב בן כמה היא
  const live = min => { $('h-map').dataset.live = min <= 25; $('mapTag').textContent = min <= 25 ? 'מכ״ם חי' : min < 1e5 ? `מכ״ם ${ago(min)}` : 'מכ״ם'; };
  function show(i) {
    if (!frames.length) return;
    now = i;
    layers.forEach((l, j) => l.setOpacity(j === i ? .85 : 0));
    const d = frames[i].t * 1000, t = hm(new Date(d));
    $('sl').value = i;
    $('sl').setAttribute('aria-valuetext', `תמונה ${i + 1} מתוך ${frames.length}, שעה ${t}`);
    $('mt').innerHTML = bdi(t);
    live(minutesSince(frames[frames.length - 1].t * 1000));
  }
  function clear() { layers.forEach(l => map.removeLayer(l)); frames = []; layers = []; shown = ''; $('mt').innerHTML = bdi('--:--'); live(Infinity); }
  // תמונות השירות המטאורולוגי, עם שעת המדידה של כל אחת
  window.drawRadar = s => {
    const f = s.frames, blind = s.now && s.now.state === 'blind';
    if (!f || !Array.isArray(f.list) || !f.list.length || !f.bounds || blind) {
      clear();
      message('אין כרגע תמונת מכ״ם');
      return;
    }
    const key = f.list.map(x => x.t).join();
    if (key === shown) { show(now); return; }
    const last = !frames.length || now === frames.length - 1, old = layers;
    shown = key; frames = f.list; message('');
    layers = frames.map(x => {
      const l = L.imageOverlay(raw('status', x.file), f.bounds, {opacity: 0, zIndex: 5, className: 'radarimg', interactive: false});
      l.once('error', () => l.setUrl(raw('status', x.file, Math.floor(x.t / 60) % 5e5)));
      return l.addTo(map);
    });
    $('sl').max = frames.length - 1;
    show(last ? frames.length - 1 : Math.min(now, frames.length - 1));
    old.forEach(l => map.removeLayer(l));
  };
  const step = () => { show((now + 1) % frames.length); timer = setTimeout(step, now === frames.length - 1 ? 1800 : Math.min(650, 4800 / frames.length)); };
  const play = on => {
    clearTimeout(timer); timer = on && frames.length ? setTimeout(step, 300) : null;
    $('play').setAttribute('aria-pressed', !!timer);
    $('play').setAttribute('aria-label', timer ? 'עצירת תנועת הגשם' : 'הפעלת תנועת הגשם');
    $('play').innerHTML = timer ? PAUSE : PLAY;
  };
  $('play').onclick = () => play(!timer);
  $('sl').oninput = e => { play(false); show(+e.target.value); };
  if (S) window.drawRadar(S);
})();
