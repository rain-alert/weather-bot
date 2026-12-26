"""הכנת האתר הפרטי: בודק את המפתח, מפרסם את כללי ההרשאה ומאמת שבלי כניסה אי אפשר לקרוא כלום.
רץ מ-.github/workflows/private.yml. לא מדפיס סודות, מייל או פרטי חשבון"""
import gzip
import hashlib
import os
import sys
import tempfile
import uuid
from concurrent.futures import ThreadPoolExecutor

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..")]
from private_bundle import bundle  # noqa: E402
from rainbot.private_store import Store  # noqa: E402

RULES = os.path.join(HERE, "..", "private", "firestore.rules")
SEEDS = {"season_seed": "docs/season.json", "memory_seed": "docs/memory_seed.json"}      # ההיסטוריה עד 26.12
HOST = "https://firebasehosting.googleapis.com/v1beta1"
# הדפדפן מריץ רק קוד מהאתר עצמו ומדבר רק עם Google. הדף לא מופיע במנועי חיפוש ולא נפתח בתוך אתר אחר
CSP = ("default-src 'none'; script-src 'self' https://apis.google.com; style-src 'self' 'unsafe-inline'; font-src 'self'; "
       "img-src 'self' blob: data:; connect-src 'self' https://*.googleapis.com; "
       "frame-src https://{p}.firebaseapp.com https://accounts.google.com; base-uri 'none'; form-action 'self'; frame-ancestors 'none'")
OK = True


def say(good, text):
    global OK
    OK = OK and good is not False
    print({True: "✓", False: "✗", None: "·"}[good], text)


def owner_uid(s):
    """הקוד הפנימי של הבעלים. נקבע פעם אחת, מהחשבון הראשון והיחיד שנכנס עם Google, ונשמר במסד. מאז הוא קבוע:
    כניסה של חשבון אחר לא משנה כלום"""
    saved = (s.get("config/owner") or {}).get("uid")
    if saved:
        say(True, "חשבון הבעלים כבר נקבע")
        return saved
    r = s.call("GET", f"https://identitytoolkit.googleapis.com/v1/projects/{s.project}/accounts:batchGet?maxResults=10")
    if r.status_code != 200:
        say(None, f"רשימת החשבונות: {r.status_code}")
        return None
    google = [u for u in r.json().get("users", [])
              if any(p.get("providerId") == "google.com" for p in u.get("providerUserInfo", []))]
    say(None, f"חשבונות שנכנסו עד עכשיו: {len(google)}")
    if len(google) != 1:
        return None
    s.commit([s.write("config/owner", {"uid": google[0]["localId"]})])
    return google[0]["localId"]


def deploy_rules(s, uid):
    text = open(RULES, encoding="utf-8").read().replace("__OWNER_UID__", uid or "none")
    base = f"https://firebaserules.googleapis.com/v1/projects/{s.project}"
    r = s.call("POST", f"{base}/rulesets", json={"source": {"files": [{"name": "firestore.rules", "content": text}]}})
    if r.status_code != 200:
        return say(False, f"כללי ההרשאה לא נשמרו: {r.status_code} {r.text[:200]}")
    rel = f"projects/{s.project}/releases/cloud.firestore"
    body = {"name": rel, "rulesetName": r.json()["name"]}
    r = s.call("PATCH", f"{base}/releases/cloud.firestore", json={"release": body})
    if r.status_code == 404:
        r = s.call("POST", f"{base}/releases", json=body)
    say(r.status_code == 200, f"כללי ההרשאה פורסמו ({'נעול לחשבון הבעלים' if uid else 'נעול לכולם עד הכניסה הראשונה'})"
        if r.status_code == 200 else f"פרסום הכללים נכשל: {r.status_code} {r.text[:200]}")


def check_access(s, uid):
    """שואל את Google מי מצליח לקרוא לפי הכללים שבתוקף ברגע זה, ומי רשום בכלל. לא יוצר חשבונות ולא מדפיס פרטים"""
    base = "https://firebaserules.googleapis.com/v1"
    live = s.call("GET", f"{base}/projects/{s.project}/releases/cloud.firestore").json()["rulesetName"]

    def ask(who, method="get", path="messages/1", provider="google.com"):
        r = {"path": f"/databases/(default)/documents/{path}", "method": method}
        return dict(r, auth={"uid": who, "token": {"email_verified": True, "firebase": {"sign_in_provider": provider}}}) if who else r
    cases = [("בלי כניסה", "DENY", ask(None)), ("בלי כניסה, רשימה", "DENY", ask(None, "list")),
             ("חשבון Google אחר", "DENY", ask("another-account")), ("חשבון Google אחר, רשימה", "DENY", ask("another-account", "list")),
             ("חשבון Google אחר, המצב", "DENY", ask("another-account", path="state/status")),
             ("חשבון Google אחר, כתיבה", "DENY", ask("another-account", "create"))]
    if uid:
        cases += [("הבעלים", "ALLOW", ask(uid)), ("הבעלים, רשימה", "ALLOW", ask(uid, "list")),
                  ("הבעלים, כתיבה מהדפדפן", "DENY", ask(uid, "update")),
                  ("הקוד של הבעלים בלי כניסה עם Google", "DENY", ask(uid, provider="custom"))]
    r = s.call("POST", f"{base}/{live}:test", json={"testSuite": {"testCases": [{"expectation": e, "request": q} for _, e, q in cases]}})
    if r.status_code != 200:
        say(False, f"בדיקת ההרשאות מול Google: {r.status_code} {r.text[:200]}")
    else:
        for (name, e, _), t in zip(cases, r.json()["testResults"]):
            say(t.get("state") == "SUCCESS", f"{name}: {'נכנס' if e == 'ALLOW' else 'חסום'}" if t.get("state") == "SUCCESS" else f"{name}: לא כמצופה")
    r = s.call("GET", f"https://identitytoolkit.googleapis.com/v1/projects/{s.project}/accounts:batchGet?maxResults=100")
    users = r.json().get("users", []) if r.status_code == 200 else []
    say(None if not users else all(u["localId"] == uid for u in users), f"חשבונות רשומים: {len(users)}, מתוכם של הבעלים: {sum(u['localId'] == uid for u in users)}")
    r = s.call("GET", f"https://identitytoolkit.googleapis.com/admin/v2/projects/{s.project}/config")
    d = r.json() if r.status_code == 200 else {}
    say(None, f"הרשמה של חשבונות חדשים חסומה: {(d.get('client', {}).get('permissions') or {}).get('disabledUserSignup', False)}, "
              f"הסתרת כתובות: {(d.get('emailPrivacyConfig') or {}).get('enableImprovedEmailPrivacy', False)}")


def deploy_site(s):
    """מעלה את האתר ל-Firebase Hosting: גרסה חדשה, רק הקבצים שהשתנו, ואז החלפה בבת אחת"""
    out = bundle(os.path.join(tempfile.mkdtemp(), "site"))
    files, data = {}, {}
    for d, _, names in os.walk(out):
        for n in names:
            p = os.path.join(d, n)
            with open(p, "rb") as f:
                z = gzip.compress(f.read(), 9, mtime=0)
            h = hashlib.sha256(z).hexdigest()
            files["/" + os.path.relpath(p, out)], data[h] = h, z
    head = {"Content-Security-Policy": CSP.format(p=s.project), "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-cache",
            "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
            "Permissions-Policy": "camera=(), microphone=(), geolocation=()"}
    r = s.call("POST", f"{HOST}/sites/{s.project}/versions", json={"config": {"headers": [{"glob": "**", "headers": head}]}})
    if r.status_code != 200:
        return say(None, f"העלאת האתר: {r.status_code} {r.text[:300]}")
    ver = r.json()["name"]
    r = s.call("POST", f"{HOST}/{ver}:populateFiles", json={"files": files})
    r.raise_for_status()
    need, url = r.json().get("uploadRequiredHashes", []), r.json()["uploadUrl"]

    def put(h):
        return s.call("POST", f"{url}/{h}", data=data[h], headers={"Content-Type": "application/octet-stream"}, timeout=60).status_code
    with ThreadPoolExecutor(6) as ex:
        bad = [c for c in ex.map(put, need) if c != 200]
    r = s.call("PATCH", f"{HOST}/{ver}?update_mask=status", json={"status": "FINALIZED"}, timeout=60)
    ok = not bad and r.status_code == 200
    if ok:
        r = s.call("POST", f"{HOST}/sites/{s.project}/releases?versionName={ver}", timeout=60)
        ok = r.status_code == 200
    say(ok, f"האתר עלה: https://{s.project}.web.app ({len(files)} קבצים, {len(need)} חדשים)" if ok else f"העלאת האתר נכשלה: {bad} {r.status_code} {r.text[:200]}")


def upload_seeds(s):
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    s.commit([s.write(f"state/{k}", {"json": open(os.path.join(HERE, "..", p), encoding="utf-8").read(), "at": now})
              for k, p in SEEDS.items()], timeout=30)
    say(True, "ההיסטוריה עד 26.12 במסד הפרטי")


def import_public(s):
    """חד פעמי, עד שהבוט כותב בעצמו: ההודעות והמצב שכבר פורסמו בענף status עוברים למסד הפרטי"""
    from datetime import datetime, timezone

    from rainbot.mirror import Mirror
    if s.get("state/imported"):
        return
    base, now = "https://raw.githubusercontent.com/rain-alert/weather-bot/status/", datetime.now(timezone.utc)
    got = {n: requests.get(base + n + ".json", timeout=20).json() for n in ("status", "messages", "memory")}
    m, n = Mirror(s), 0
    m.snapshot("status", got["status"], now)
    m.snapshot("memory", got["memory"], now)
    while True:
        k = m.catch_up(got["messages"]["messages"])
        if not k or not m.flush(60) or m.fails:
            break
        n += k
    if not m.fails:
        s.commit([s.write("state/imported", {"messages": n, "at": now})])
    say(not m.fails, f"יובאו {n} הודעות שנשלחו בטלגרם עד היום")


def main():
    key = os.environ.get("FIREBASE_KEY", "")
    if not key.strip():
        say(False, "הסוד FIREBASE_KEY ריק או חסר")
        return 1
    try:
        s = Store(key)
        say(s.key.get("type") == "service_account", f"המפתח תקין, פרויקט {s.project}")
        s.token()
        say(True, "Google קיבל את המפתח")
    except Exception as e:   # noqa: BLE001 - רק סוג השגיאה, בלי התוכן
        say(False, f"המפתח לא עובד: {type(e).__name__}")
        return 1
    r = s.call("GET", f"https://firestore.googleapis.com/v1/projects/{s.project}/databases/(default)")
    d = r.json() if r.status_code == 200 else {}
    say(r.status_code == 200, f"מסד הנתונים: {d.get('locationId')} {d.get('type')} {d.get('databaseEdition', '')}"
        if d else f"מסד הנתונים לא נמצא: {r.status_code} {r.text[:200]}")
    r = s.call("GET", f"https://identitytoolkit.googleapis.com/admin/v2/projects/{s.project}/defaultSupportedIdpConfigs")
    idp = [x["name"].split("/")[-1] for x in r.json().get("defaultSupportedIdpConfigs", []) if x.get("enabled")] \
        if r.status_code == 200 else r.status_code
    say("google.com" in idp if isinstance(idp, list) else None, f"כניסה עם Google: {idp}")
    r = s.call("GET", f"https://identitytoolkit.googleapis.com/admin/v2/projects/{s.project}/config")
    say(None, f"כתובות מאושרות לכניסה: {r.json().get('authorizedDomains') if r.status_code == 200 else r.status_code}")
    r = s.call("GET", f"https://firebasehosting.googleapis.com/v1beta1/projects/{s.project}/sites")
    say(None, f"אירוח: {[x['defaultUrl'] for x in r.json().get('sites', [])] if r.status_code == 200 else str(r.status_code) + ' ' + r.text[:160]}")

    probe = f"probe/{uuid.uuid4().hex}"
    try:
        uid = owner_uid(s)
        deploy_rules(s, uid)
        s.commit([s.write(probe, {"x": 1})])
        say(s.get(probe) == {"x": 1}, "הבוט כותב וקורא")
        api = "https://firestore.googleapis.com/v1/" + s.root
        a = requests.get(f"{api}/{probe}", timeout=15)
        b = requests.post(f"{api}:commit", json={"writes": [s.write(probe, {"x": 2})]}, timeout=15)
        c = requests.get(f"{api}/messages", timeout=15)
        say(a.status_code == 403 and b.status_code == 403 and c.status_code == 403,
            f"בלי כניסה: קריאה {a.status_code}, כתיבה {b.status_code}, רשימה {c.status_code} (צריך 403)")
        s.commit([s.drop(probe)])
        check_access(s, uid)
        upload_seeds(s)
        import_public(s)
        deploy_site(s)
    except Exception as e:   # noqa: BLE001
        say(False, f"{type(e).__name__} {str(e)[:200]}")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
