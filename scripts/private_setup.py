"""הכנת האתר הפרטי: בודק את המפתח, מפרסם את כללי ההרשאה ומאמת שבלי כניסה אי אפשר לקרוא כלום.
רץ מ-.github/workflows/private.yml. לא מדפיס סודות, מייל או פרטי חשבון"""
import json
import os
import sys
import uuid

import requests

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from rainbot.private_store import Store  # noqa: E402

HERE = os.path.dirname(__file__)
RULES = os.path.join(HERE, "..", "private", "firestore.rules")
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
        deploy_rules(s, owner_uid(s))
        s.commit([s.write(probe, {"x": 1})])
        say(s.get(probe) == {"x": 1}, "הבוט כותב וקורא")
        api = "https://firestore.googleapis.com/v1/" + s.root
        a = requests.get(f"{api}/{probe}", timeout=15)
        b = requests.post(f"{api}:commit", json={"writes": [s.write(probe, {"x": 2})]}, timeout=15)
        c = requests.get(f"{api}/messages", timeout=15)
        say(a.status_code == 403 and b.status_code == 403 and c.status_code == 403,
            f"בלי כניסה: קריאה {a.status_code}, כתיבה {b.status_code}, רשימה {c.status_code} (צריך 403)")
        s.commit([s.drop(probe)])
    except Exception as e:   # noqa: BLE001
        say(False, f"בדיקת הכתיבה: {type(e).__name__} {str(e)[:200]}")
    return 0 if OK else 1


if __name__ == "__main__":
    sys.exit(main())
