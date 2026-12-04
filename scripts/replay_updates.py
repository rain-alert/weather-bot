"""3.5: מריץ שוב לוגים של הבוט החי (history.jsonl) דרך ההחלטות והעדכונים של הגרסה הנוכחית, ומשווה למה
שנשלח ונערך בפועל: כמה הודעות לפני כל גשם, וכמה טעו ההודעה הראשונה והאחרונה.

    python scripts/replay_updates.py state/history.jsonl [עוד קבצים] [-v]

הגשם "האמיתי": דיווח "גשם" שלך (onset) או 20+ dBZ עד 4 ק"מ אחרי 30 דקות יבשות. בלי דיווחים שלך באמצע
(הם לא משוחזרים), ושיא הגשם מוערך לפי 10 ק"מ, אז ההחלטות לא זהות ב-100% לבוט החי"""
import json, os, sys, statistics as stt
from datetime import datetime, timedelta
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot import alerts, live, stability, telegram  # noqa: E402
P = datetime.fromisoformat
rows = {}
for f in [a for a in sys.argv[1:] if not a.startswith('-')]:
    for l in open(f):
        try: e = json.loads(l)
        except Exception: continue
        if 'radar' not in e: continue
        rows[e['t']] = e
R = [rows[k] for k in sorted(rows)]

def mk(e):
    nc = e.get('nc') or {}
    eta = tuple(e['eta']) if e.get('eta') else None
    mid = None
    if e['stage'] in ('early', 'imminent') and eta:
        mid = nc.get('eta_mid') if (e['src'] == 'system' and nc.get('eta_mid') is not None and (nc.get('p') or 0) >= 0.5) else sum(eta) / 2
    q = e['stage'] is not None and e.get('hold') != 'low_score'
    sp = e.get('speed')
    m = {'vx': sp or 0, 'vy': 0, 'speed': sp or 0} if sp else None
    return {'stage': e['stage'], 'src': e['src'] or 'system', 'eta': eta, 'eta_mid': mid,
            'score': 3 if q else 0, 'min_score': 1, 'nearby': eta == (0, 60), 'motion': m, 'motion_used': m,
            'diag': {'max_dbz_4km': e.get('max_dbz_4km')}, 'nowcast': nc or None, 'peak_dbz': e.get('max_dbz_10km'),
            'watch': e.get('watch'), 'front_km': e.get('nearest_km') or 5, 'cell': None, 'trend': e.get('trend')}

# ---- truth: onset = first frame 20+ dBZ within 4 km after 30 dry minutes, or user rain report
onsets = []
dry_since = None; wet = False
for e in R:
    rt = P(e['radar'])
    w = (e.get('max_dbz_4km') or 0) >= 20
    if w and not wet and dry_since and rt - dry_since >= timedelta(minutes=30):
        onsets.append(rt - timedelta(minutes=2.5))
    if w: wet = True; dry_since = None
    else:
        if wet or dry_since is None: dry_since = rt
        wet = False
users = []
for e in R:
    us = e.get('user') or []
    for u in us:
        s = json.dumps(u, ensure_ascii=False)
        if 'onset' in s:
            users.append(P(e['t']))
onsets = sorted(set(onsets))
# merge user onsets (replace radar onset within 30 min by user time)
for ut in users:
    near = [o for o in onsets if abs((o - ut).total_seconds()) <= 1800]
    for o in near: onsets.remove(o)
    onsets.append(ut)
onsets.sort()

def next_onset(t):
    for o in onsets:
        if o >= t - timedelta(minutes=5): return o
    return None

# ---- 3.4 actual
act = {'ring': 0, 'edit': 0, 'by': {}}
shown34 = None; errs34 = []; lead34 = []
first_alert_for = {}
for e in R:
    t = P(e['t'])
    if e.get('sent'):
        act['ring'] += 1; act['by'][e['sent_why']] = act['by'].get(e['sent_why'], 0) + 1
    if e.get('live') == 'edit': act['edit'] += 1

# ---- 3.5 replay
def sim():
    st = {}
    out = {'ring': 0, 'alerts': 0, 'updates': 0, 'by': {}, 'log': []}
    shown = None; last_radar = None
    for e in R:
        if e['radar'] == last_radar: continue
        last_radar = e['radar']
        t = P(e['t']); rt = P(e['radar']); riso = e['radar']
        r = mk(e)
        stability.track(st, r, rt)
        sent = False
        if r['stage'] and r['score'] >= r['min_score']:
            go, why = alerts.send_decision(st, r['stage'], t, riso, r['peak_dbz'], r['diag']['max_dbz_4km'])
            if not go and live.resume(st, t, why) and not r['nearby']:
                go, why = True, 'resumed'
            if go and r['stage'] != 'now' and (t - rt).total_seconds() / 60 > 15:
                go, why = False, 'stale'
            if go:
                sent = True; r['sent_why'] = why
                out['alerts'] += 1; out['by'][why] = out['by'].get(why, 0) + 1
                telegram.LAST.clear(); telegram.LAST.update(id=out['alerts'], kind='photo')
                live.remember(st, r, t, riso, True)
                arr = live._arrival(r, t, riso)
                out['log'].append((t, 'ALERT:' + why + ':' + r['stage'], arr[0] if arr else None))
        if not sent:
            a = live.update(st, r, rt + (t - rt), t, riso, send=lambda *_: 'ok')
            if a not in (None, 'pending', 'wait'):
                out['updates'] += 1; out['by']['upd_' + a] = out['by'].get('upd_' + a, 0) + 1
                lv = st.get('live') or {}
                out['log'].append((t, 'UPD:' + a, P(lv['arr']) if lv.get('arr') and a not in ('cancel', 'close') else None))
        alerts.update_state(st, r, t, rt, sent)
    out['ring'] = out['alerts'] + out['updates']
    return out

o = sim()
print('onsets', [x.strftime('%d %H:%M') for x in onsets])
print('3.4 actual: ringing', act['ring'], 'silent edits', act['edit'], act['by'])
print('3.5 replay: ringing', o['ring'], '(alerts', o['alerts'], '+ updates', o['updates'], ')', o['by'])

# accuracy: announced arrival vs onset, sampled each frame between first approach message and onset
def acc(log, name=''):
    errs = []; first = []; rows = []
    evs = sorted(log, key=lambda x: x[0])
    prev = None
    for on in onsets:
        lo = max(on - timedelta(minutes=120), (prev + timedelta(minutes=20)) if prev else on - timedelta(minutes=120))
        prev = on
        msgs = [x for x in evs if lo <= x[0] < on - timedelta(minutes=2) and (x[1].startswith('ALERT') and 'now' not in x[1] or x[1].startswith('UPD'))]
        f = [x for x in msgs if x[2]]
        if not f:
            rows.append((on, None, None, len(msgs))); continue
        fe = (on - f[0][2]).total_seconds() / 60; le = (on - f[-1][2]).total_seconds() / 60
        first.append(abs(fe)); errs.append(abs(le))
        rows.append((on, round(fe), round(le), len(msgs)))
    return first, errs, rows
f35, l35, r35 = acc(o['log'])
# 3.4 log equivalent: alerts sent (approach) + edits change shown arrival
log34 = []
for e in R:
    t = P(e['t'])
    if (e.get('sent') and e['stage'] in ('early', 'imminent')) or e.get('live') == 'edit':
        r = mk(e)
        arr = live._arrival(r, t, e['radar'])
        log34.append((t, ('ALERT:' if e.get('sent') else 'UPD:') + str(e.get('sent_why')), arr[0] if arr else None))
f34, l34, r34 = acc(log34)
md = lambda x: round(stt.median(x), 1) if x else None
print('first message abs err: 3.4', md(f34), 'n', len(f34), '| 3.5', md(f35), 'n', len(f35))
print('last message before onset abs err: 3.4', md(l34), '| 3.5', md(l35))
print('onset      | 3.4 first/last err, msgs | 3.5 first/last err, msgs   (err + = rain later than said)')
for a, b in zip(r34, r35):
    print(a[0].strftime('%d %H:%M'), '|', a[1:], '|', b[1:])
if '-v' in sys.argv:
    for x in o['log']:
        print(x[0].strftime('%d %H:%M'), x[1], x[2].strftime('%H:%M') if x[2] else '')
