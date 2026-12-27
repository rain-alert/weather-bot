// המפות: רקע אחד לשתיהן (OpenFreeMap בעברית), מפת המכ"ם בעמוד "עכשיו", ומפת הסיכוי לגשם בעמוד "ערים" (cityMap, מצוירת מ-forecast.js)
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
  const E = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_';
  function plain(map) {              // אם המפה הווקטורית לא נטענה: רקע אפור פשוט
    const url = k => `${E}${isDark() ? 'Dark' : 'Light'}_Gray_${k}/MapServer/tile/{z}/{y}/{x}`;
    const a = L.tileLayer(url('Base'), {maxZoom: 19, maxNativeZoom: 16}).addTo(map);
    addEventListener('themechange', () => a.setUrl(url('Base')));
    return '© Esri';
  }

  function create(id, view, zoom, opts) {
    const map = L.map(id, {zoomControl: false, attributionControl: false, minZoom: 6, maxZoom: 11, zoomSnap: .25, keyboard: true, ...opts}).setView(view, zoom);
    L.control.zoom({position: 'topleft', zoomInTitle: 'התקרבות', zoomOutTitle: 'התרחקות', zoomInText: '+', zoomOutText: '−'}).addTo(map);
    map.createPane('names'); map.getPane('names').style.zIndex = 450; map.getPane('names').style.pointerEvents = 'none';
    map.credit = vector().then(st => {
      const g = L.maplibreGL({style: st.ground, interactive: false}).addTo(map), n = L.maplibreGL({style: st.names, interactive: false, pane: 'names'}).addTo(map);
      [g, n].forEach(x => { x.getContainer().classList.add('basemap'); x.getContainer().setAttribute('aria-hidden', 'true'); });     // ציור רקע. לקורא מסך יש את התיאור של המפה עצמה
      // במצב כהה הסגנון הופך את הצבעים. היבשה מקבלת צבע שההיפוך שלו הוא כחול-לילה, ולא חום
      const ml = g.getMaplibreMap(), back = (st.ground.layers.find(l => l.type === 'background') || {}).id, land = back && ml.getStyle ? () => ml.setPaintProperty(back, 'background-color', isDark() ? '#c3e7ff' : '#f8f4f0') : null;
      if (land) { if (ml.isStyleLoaded()) land(); else ml.once('styledata', land); addEventListener('themechange', land); matchMedia('(prefers-color-scheme: dark)').addEventListener('change', land); }
      return 'OpenFreeMap, © OpenStreetMap';
    }).catch(e => { console.warn('מפת הרקע לא נטענה', e); return plain(map) + ', © OpenStreetMap'; });
    return map;
  }
  return {create};
})();

// ------------------------------------------------------------------ מפת המכ"ם
(() => {
  const PLAY = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7z"/></svg>';
  const PAUSE = '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 5h4v14H6zM14 5h4v14h-4z"/></svg>';
  $('play').innerHTML = PLAY;
  const message = text => { $('mapMsg').textContent = text || ''; $('mapMsg').hidden = !text; $('play').disabled = $('sl').disabled = !!text; };
  if (!window.L) { message('המפה לא נטענה. מצב ההתראה ממשיך להתעדכן.'); return; }
  const at = [HOME.lat, HOME.lon], COUNTRY = [[29.45, 34.2], [33.35, 35.9]], NEAR = 9, map = Maps.create('map', at, NEAR);
  // מעבר בין הסביבה של גבעת שמואל לכל הארץ
  const wide = L.control({position: 'topleft'}), far = () => map.getZoom() < NEAR - 1;
  wide.onAdd = () => {
    const b = L.DomUtil.create('button', 'wide'), name = () => { b.textContent = far() ? 'גבעת שמואל' : 'כל הארץ'; $('map').classList.toggle('far', far()); };
    b.type = 'button'; b.dir = 'rtl'; name(); map.on('zoomend', name);
    L.DomEvent.disableClickPropagation(b);
    b.onclick = () => far() ? map.setView(at, NEAR) : map.fitBounds(COUNTRY, {paddingTopLeft: [0, 30], paddingBottomRight: [0, 64]});
    return b;
  };
  wide.addTo(map);
  [10, 20, 30].forEach(k => {
    L.circle(at, {radius: k * 1000, className: 'rg', weight: 1.2, dashArray: '4 6', fill: false, interactive: false}).addTo(map);
    L.marker([at[0] + k / 111.195, at[1]], {interactive: false, keyboard: false, icon: L.divIcon({className: 'ring', html: `<span dir="rtl">${k} ק״מ</span>`, iconSize: [0, 0]})}).addTo(map);
  });
  L.marker(at, {interactive: false, keyboard: false, icon: L.divIcon({className: 'home', iconSize: [18, 18]})}).addTo(map);
  map.credit.then(c => { $('mapSrc').innerHTML = `מכ״ם: השירות המטאורולוגי הישראלי · <span lang="en">${c}</span>`; });
  new ResizeObserver(() => map.invalidateSize()).observe($('map'));

  let frames = [], layers = [], now = 0, timer = null, shown = '';
  // "חי" רק כשהתמונה האחרונה באמת חדשה. כשהשירות מפסיק לפרסם, האחרונות נשארות עם השעה שלהן
  const live = on => { $('h-map').dataset.live = on; $('h-map').lastChild.textContent = on ? 'מכ״ם גשם חי' : 'מכ״ם גשם'; };
  function show(i) {
    if (!frames.length) return;
    now = i;
    layers.forEach((l, j) => l.setOpacity(j === i ? .85 : 0));
    const d = frames[i].t * 1000, t = hm(new Date(d));
    $('sl').value = i;
    $('sl').setAttribute('aria-valuetext', `תמונה ${i + 1} מתוך ${frames.length}, שעה ${t}`);
    $('mt').innerHTML = bdi(t);
    $('frameAge').textContent = `${i === frames.length - 1 ? 'נמדד ' + t + ' · ' : ''}${ago(minutesSince(d))}`;
    live(minutesSince(frames[frames.length - 1].t * 1000) <= 25);
  }
  function clear() { layers.forEach(l => map.removeLayer(l)); frames = []; layers = []; shown = ''; $('frameAge').textContent = ''; $('mt').innerHTML = bdi('--:--'); live(false); }
  // תמונות השירות המטאורולוגי, עם שעת המדידה של כל אחת
  window.drawRadar = s => {
    const f = s.frames, blind = s.now && s.now.state === 'blind';
    if (!f || !Array.isArray(f.list) || !f.list.length || !f.bounds || blind) {
      clear();
      message('תמונת המכ״ם של השירות המטאורולוגי לא זמינה כרגע. המפה תחזור לבד.');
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
