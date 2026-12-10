"""4.1.4: מריץ שוב את הלוגים של הבוט החי דרך live.py של עץ קוד מסוים, ומדפיס את רצף ההודעות.

    python scripts/replay_live.py <tree> rows.json 2026-12-08T18:30 2026-12-10T03:00

rows.json = רשימת שורות ה-JSON של הריצות (grep '{"v":' מהלוגים של GitHub Actions, ממוינות לפי t).
ההתראות שנשלחו = כמו בלוג, חוץ מהשערים של 4.1.4 (התראה חוזרת אחרי שני ביטולים, מכ"ם גיבוי לא מאושר).
העדכונים מחושבים מחדש. עם העץ של main זה משחזר בדיוק את העדכונים שנשלחו בפועל (8-10.12)."""
import json, sys, os
from datetime import datetime
tree = sys.argv[1]; sys.path.insert(0, tree)
from rainbot import live, telegram, alerts
import rainbot.main as M
P = datetime.fromisoformat
rows = json.load(open(sys.argv[2]))
a, b = sys.argv[3], sys.argv[4]
seen = set(); st = {}; out = []
for r in rows:
    if not (a <= r['t'] <= b) or 'stage' not in r: continue
    k = (r['t'][:16], r['radar']);
    if k in seen: continue
    seen.add(k)
    now = P(r['t']); rt = P(r['radar']); riso = r['radar']
    for u in r.get('user') or []:
        st.setdefault('learn', {}).setdefault('user', []).append({'t': r['t'], 'kind': u[0]})
    nc = r.get('nc') or None
    res = {'stage': r['stage'], 'src': r['src'] or 'system', 'eta': tuple(r['eta']) if r.get('eta') else None,
           'eta_mid': r.get('eta_mid'), 'score': 0 if r.get('hold') == 'low_score' or r['stage'] is None else 3,
           'min_score': 3, 'nearby': r.get('boost') == 'nearby' and False, 'boost': r.get('boost'),
           'diag': {k2: r.get(k2) for k2 in ('nearest_km', 'nearest15_km', 'max_dbz_4km', 'max_dbz_10km')},
           'nowcast': nc, 'peak_dbz': r.get('max_dbz_10km'), 'watch': r.get('watch'),
           'conf': {'level': {'h': 'high', 'm': 'medium', 'l': 'low'}.get((r.get('conf') or 'm')[0], 'medium'), 'why': []}}
    src = r.get('radar_src') or 'rainviewer'
    if r.get('sent'):
        why = r['sent_why']
        go = True
        if why == 'resumed' and hasattr(live, 'repeated_cancels') and live.repeated_cancels(st, now):
            go = False; out.append((r['t'][5:16], 'BLOCKED resumed'))
        if go and hasattr(M, 'backup_unconfirmed') and M.backup_unconfirmed(res, src, st, riso):
            go = False; out.append((r['t'][5:16], 'BLOCKED backup ' + why))
        if go:
            res['sent_why'] = why
            telegram.LAST.clear(); telegram.LAST.update(id=len(out) + 1, kind='photo')
            st['last_alert'] = r['t']; st['last_stage'] = r['stage']
            live.remember(st, res, now, riso, True)
            out.append((r['t'][5:16], f"ALERT {why}/{r['stage']}"))
            continue
    elif hasattr(M, 'backup_unconfirmed'):
        M.backup_unconfirmed(res, src, st, riso)
    sent = []
    u = live.update(st, res, rt, now, riso, send=lambda _i, txt: sent.append(txt) or 'ok')
    if sent:
        out.append((r['t'][5:16], f"UPD {u}: " + sent[0].split('\n')[0].replace('<b>', '').replace('</b>', '')[:60]))
for t, m in out: print(t, m)
