"""נתונים מהמסד הפרטי לניתוח, מוצפנים כך שרק מי שביקש יכול לפתוח.

הריפו והריצות ב-GitHub פתוחים לכל אחד, ולכן שום דבר פרטי לא יוצא מהמסד גלוי. מי שמנתח יוצר אצלו זוג מפתחות ומפעיל את
private-export.yml עם החלק הציבורי. הקובץ המוצפן מגיע לענף export, ורק המפתח הפרטי, שלא יצא מהמחשב שלו, פותח אותו.

    python scripts/private_export.py key                           יוצר מפתח ומדפיס את החלק הציבורי (לשדה key של ההפעלה)
    python scripts/private_export.py open data.bin out.json        פותח קובץ שהתקבל
    python scripts/private_export.py pack 2026-12-28 2026-12-30    ב-GitHub: קורא מהמסד ומצפין ל-export/data.bin

out.json: {"rows": [שורה לכל ניתוח], "messages": [...], "photos": {הודעה: התמונה שנשלחה איתה, או null כשהיא לא נשמרה},
"state": {"status", "memory", ...}, "frames": {שם: npz}}"""
import base64
import gzip
import json
import os
import sys
from datetime import datetime, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
KEY = os.path.expanduser("~/.rain-export.pem")


def _oaep():
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import padding
    return padding.OAEP(padding.MGF1(hashes.SHA256()), hashes.SHA256(), None)


def new_key(path=KEY):
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
        f.write(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    return base64.b64encode(key.public_key().public_bytes(ser.Encoding.DER, ser.PublicFormat.SubjectPublicKeyInfo)).decode()


def seal(data, public):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.serialization import load_der_public_key
    once, nonce = AESGCM.generate_key(256), os.urandom(12)
    head = load_der_public_key(base64.b64decode(public, validate=True)).encrypt(once, _oaep())
    return len(head).to_bytes(2, "big") + head + nonce + AESGCM(once).encrypt(nonce, gzip.compress(data), None)


def unseal(blob, path=KEY):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.serialization import load_pem_private_key
    with open(path, "rb") as f:
        key = load_pem_private_key(f.read(), None)
    n = 2 + int.from_bytes(blob[:2], "big")
    return gzip.decompress(AESGCM(key.decrypt(blob[2:n], _oaep())).decrypt(blob[n:n + 12], blob[n + 12:], None))


def docs(store, name, field=None, start=None, end=None):
    """המסמכים של אוסף, לפי שם או לפי טווח של שדה זמן, מהישן לחדש"""
    from rainbot.private_store import decode, encode
    q = {"from": [{"collectionId": name}]}
    if field:
        lim = lambda op, v: {"fieldFilter": {"field": {"fieldPath": field}, "op": op, "value": encode(v)}}
        q.update(where={"compositeFilter": {"op": "AND", "filters": [lim("GREATER_THAN_OR_EQUAL", start), lim("LESS_THAN", end)]}},
                 orderBy=[{"field": {"fieldPath": field}}])
    r = store.call("POST", f"{store.base}/{store.root}:runQuery", json={"structuredQuery": q}, timeout=(5, 60))
    r.raise_for_status()
    return [(d["document"]["name"].split("/")[-1], {k: decode(v) for k, v in d["document"].get("fields", {}).items()})
            for d in r.json() if d.get("document")]


def collect(store, start, end):
    plain = lambda x: base64.b64encode(x).decode() if isinstance(x, bytes) else x.isoformat() if isinstance(x, datetime) else str(x)
    said = docs(store, "messages", "at", start, end)
    out = {"rows": [json.loads(line) for _, d in docs(store, "rows", "at", start, end) for line in d.get("rows", [])],
           "messages": [{"doc": k, **d} for k, d in said],
           "photos": {k: store.get(f"photos/{k}") for k, d in said if d.get("photo")},
           "state": {k: json.loads(d["json"]) if "json" in d else json.loads(gzip.decompress(d["gz"])) for k, d in docs(store, "state") if "json" in d or "gz" in d},
           "frames": {d["name"]: d["data"] for _, d in docs(store, "frames", "at", start, end)}}
    return json.dumps(out, ensure_ascii=False, default=plain).encode()


def main(argv):
    what, *rest = argv or ["help"]
    if what == "key":
        print(new_key())
    elif what == "open":
        with open(rest[0], "rb") as f, open(rest[1], "wb") as g:
            g.write(unseal(f.read()))
    elif what == "pack":
        from rainbot.config import TZ
        from rainbot.private_store import from_env
        a, b = (datetime.fromisoformat(x).replace(tzinfo=TZ) for x in (rest + rest)[:2])
        data = collect(from_env(), a, b + timedelta(days=1))
        os.makedirs("export", exist_ok=True)
        with open("export/data.bin", "wb") as f:
            f.write(seal(data, os.environ["EXPORT_KEY"]))
        print(f"נארז ומוצפן: {len(data) // 1024} KB")
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
