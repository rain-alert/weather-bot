"""האתר הפרטי: כתיבה ל-Firestore עם מפתח השירות (הסוד FIREBASE_KEY).

הכלל הראשון כאן: ההתראות לטלגרם לא תלויות בזה בשום צורה. כל קריאה מוגבלת בזמן, כל כשל נבלע, ובלי הסוד
או בלי הספרייה google-auth הכול פשוט כבוי והבוט עובד כרגיל"""
import base64
import json
import math
import os
import threading
import time
from datetime import datetime, timezone

import requests

SCOPE = "https://www.googleapis.com/auth/cloud-platform"
API = "https://firestore.googleapis.com/v1"
TIMEOUT = (4, 8)
MAX_DOC = 1_000_000      # Firestore מגביל מסמך ל-1 MiB


def encode(v):
    """ערך של Python -> ערך של Firestore"""
    if v is None or (isinstance(v, float) and not math.isfinite(v)):
        return {"nullValue": None}
    if isinstance(v, bool):
        return {"booleanValue": v}
    if isinstance(v, int):
        return {"integerValue": str(v)}
    if isinstance(v, float):
        return {"doubleValue": v}
    if isinstance(v, bytes):
        return {"bytesValue": base64.b64encode(v).decode()}
    if isinstance(v, datetime):
        return {"timestampValue": v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}
    if isinstance(v, (list, tuple)):
        return {"arrayValue": {"values": [encode(x) for x in v]}}
    if isinstance(v, dict):
        return {"mapValue": {"fields": {str(k): encode(x) for k, x in v.items()}}}
    return {"stringValue": str(v)}


def decode(v):
    """ערך של Firestore -> ערך של Python"""
    k, x = next(iter(v.items()))
    if k == "integerValue":
        return int(x)
    if k == "bytesValue":
        return base64.b64decode(x)
    if k == "timestampValue":
        return datetime.fromisoformat(x.replace("Z", "+00:00"))
    if k == "arrayValue":
        return [decode(i) for i in x.get("values", [])]
    if k == "mapValue":
        return {n: decode(i) for n, i in x.get("fields", {}).items()}
    return x


def _fields(doc):
    return {k: decode(v) for k, v in doc.get("fields", {}).items()}


class Store:
    """חיבור אחד לריצה. emulator = כתובת של אמולטור מקומי (לבדיקות), ואז אין צורך במפתח"""

    def __init__(self, key=None, project=None, emulator=None, session=None):
        self.key = json.loads(key) if isinstance(key, str) and key.strip() else key
        self.project = project or (self.key or {}).get("project_id")
        self.base = f"http://{emulator}/v1" if emulator else API
        self.emulator = emulator
        self.http = session or requests.Session()
        self._token, self._until, self._lock = None, 0, threading.Lock()

    @property
    def root(self):
        return f"projects/{self.project}/databases/(default)/documents"

    def token(self):
        """אסימון גישה של Google, תקף לשעה"""
        if self.emulator:
            return "owner"
        with self._lock:
            if self._token and time.time() < self._until:
                return self._token
            from google.auth.transport.requests import Request
            from google.oauth2 import service_account
            cred = service_account.Credentials.from_service_account_info(self.key, scopes=[SCOPE])
            cred.refresh(Request(session=self.http))
            self._token, self._until = cred.token, time.time() + 3000
            return self._token

    def call(self, method, url, timeout=TIMEOUT, **kw):
        head = {"Authorization": f"Bearer {self.token()}", **kw.pop("headers", {})}
        return self.http.request(method, url, headers=head, timeout=timeout, **kw)

    # --- פעולות על מסמכים ---

    def write(self, path, data, merge=False):
        """כתיבה (מלאה, או רק השדות שניתנו כש-merge)"""
        w = {"update": {"name": f"{self.root}/{path}", "fields": {k: encode(v) for k, v in data.items()}}}
        if merge:
            w["updateMask"] = {"fieldPaths": [f"`{k}`" for k in data]}
        return w

    def stamped(self, path, data, field, merge=False):
        """כתיבה שבה השרת רושם בשדה הזה את רגע הכתיבה"""
        return {**self.write(path, data, merge), "updateTransforms": [
            {"fieldPath": field, "setToServerValue": "REQUEST_TIME"}]}

    def append(self, path, field, items):
        """הוספה לסוף רשימה בלי לקרוא אותה קודם"""
        return {"transform": {"document": f"{self.root}/{path}", "fieldTransforms": [
            {"fieldPath": field, "appendMissingElements": {"values": [encode(x) for x in items]}}]}}

    def drop(self, path):
        return {"delete": f"{self.root}/{path}"}

    def commit(self, writes, timeout=TIMEOUT):
        """כל הכתיבות יחד, הכול או כלום"""
        r = self.call("POST", f"{self.base}/{self.root}:commit", json={"writes": writes}, timeout=timeout)
        if r.status_code != 200:
            raise RuntimeError(f"Firestore {r.status_code}: {r.text[:200]}")
        return r.json()

    def get(self, path):
        r = self.call("GET", f"{self.base}/{self.root}/{path}")
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return _fields(r.json())

    def find(self, collection, field, value, limit=30):
        """המסמכים שהשדה הזה בהם שווה לערך: [(מזהה, מסמך)]"""
        query = {"from": [{"collectionId": collection}], "limit": limit,
                 "where": {"fieldFilter": {"field": {"fieldPath": field}, "op": "EQUAL", "value": encode(value)}}}
        r = self.call("POST", f"{self.base}/{self.root}:runQuery", json={"structuredQuery": query})
        r.raise_for_status()
        return [(x["document"]["name"].rsplit("/", 1)[1], _fields(x["document"])) for x in r.json() if x.get("document")]

    def all(self, collection, cap):
        """כל המסמכים באוסף, עד cap: [(מזהה, מסמך)]"""
        out, page = [], None
        while len(out) < cap:
            r = self.call("GET", f"{self.base}/{self.root}/{collection}", params={"pageSize": 300, **({"pageToken": page} if page else {})})
            r.raise_for_status()
            d = r.json()
            out += [(x["name"].rsplit("/", 1)[1], _fields(x)) for x in d.get("documents", [])]
            page = d.get("nextPageToken")
            if not page:
                break
        return out[:cap]


def from_env(env=os.environ):
    """החיבור לפי משתני הסביבה, או None כשהאתר הפרטי לא מוגדר"""
    emu, key = env.get("FIRESTORE_EMULATOR_HOST"), env.get("FIREBASE_KEY")
    try:
        if emu:
            return Store(project=env.get("FIREBASE_PROJECT", "demo-rain"), emulator=emu)
        return Store(key) if key and key.strip() else None
    except (ValueError, TypeError, AttributeError) as e:
        print(f"האתר הפרטי: המפתח לא תקין ({type(e).__name__}), ממשיכים בלעדיו")
        return None
