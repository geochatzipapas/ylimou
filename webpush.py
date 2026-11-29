"""Ειδοποιήσεις push στο κινητό/υπολογιστή (Web Push, χωρίς εξωτερική υπηρεσία).

- Κλειδιά VAPID: δημιουργούνται μία φορά και αποθηκεύονται στη βάση.
- Κρυπτογράφηση μηνύματος: RFC 8291 (aes128gcm), υπογραφή VAPID: RFC 8292 (ES256).
- Χρειάζεται https (ή localhost): οι browsers επιτρέπουν push μόνο σε ασφαλείς διευθύνσεις.
"""
import base64
import hashlib
import hmac
import json
import os
import struct
import threading
import time
from urllib.parse import urlparse

import requests
from flask import Blueprint, Response, current_app, g, jsonify, request, send_from_directory

import db as dbm

try:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    AVAILABLE = True
except ImportError:          # χωρίς τη βιβλιοθήκη η εφαρμογή δουλεύει κανονικά, απλώς χωρίς push
    AVAILABLE = False

bp = Blueprint("push", __name__)


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def unb64u(s):
    s = s.strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


# ------------------------------------------------------------------ κλειδιά VAPID
def _keys(conn=None):
    conn = conn or dbm.get_db()
    row = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM settings WHERE key IN ('vapid_private', 'vapid_public')")}
    if "vapid_private" not in row:
        priv = ec.generate_private_key(ec.SECP256R1())
        pem = priv.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                 serialization.NoEncryption()).decode()
        pub = b64u(priv.public_key().public_bytes(serialization.Encoding.X962,
                                                  serialization.PublicFormat.UncompressedPoint))
        conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('vapid_private', ?)", (pem,))
        conn.execute("INSERT OR REPLACE INTO settings(key, value) VALUES ('vapid_public', ?)", (pub,))
        conn.commit()
        row = {"vapid_private": pem, "vapid_public": pub}
    return serialization.load_pem_private_key(row["vapid_private"].encode(), None), row["vapid_public"]


def vapid_header(endpoint, priv, pub, subject):
    u = urlparse(endpoint)
    header = b64u(json.dumps({"typ": "JWT", "alg": "ES256"}).encode())
    claims = b64u(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(time.time()) + 12 * 3600,
                              "sub": subject}).encode())
    signing = f"{header}.{claims}".encode()
    r, s = decode_dss_signature(priv.sign(signing, ec.ECDSA(hashes.SHA256())))
    sig = r.to_bytes(32, "big") + s.to_bytes(32, "big")
    return f"vapid t={header}.{claims}.{b64u(sig)}, k={pub}"


# ------------------------------------------------------------------ κρυπτογράφηση (RFC 8291)
def _hkdf_extract(salt, ikm):
    return hmac.new(salt, ikm, hashlib.sha256).digest()


def _hkdf_expand(prk, info, length):
    return hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:length]


def encrypt(payload, p256dh, auth, salt=None, server_key=None):
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    server_key = server_key or ec.generate_private_key(ec.SECP256R1())
    as_public = server_key.public_key().public_bytes(serialization.Encoding.X962,
                                                     serialization.PublicFormat.UncompressedPoint)
    ua_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public)
    ecdh = server_key.exchange(ec.ECDH(), ua_key)
    ikm = _hkdf_expand(_hkdf_extract(auth_secret, ecdh), b"WebPush: info\x00" + ua_public + as_public, 32)
    salt = salt or os.urandom(16)
    prk = _hkdf_extract(salt, ikm)
    cek = _hkdf_expand(prk, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf_expand(prk, b"Content-Encoding: nonce\x00", 12)
    cipher = AESGCM(cek).encrypt(nonce, payload + b"\x02", None)
    return salt + struct.pack("!IB", 4096, len(as_public)) + as_public + cipher


def decrypt(body, ua_private, auth):
    """Αντίστροφη πράξη (όπως ο browser) — για τον έλεγχο της υλοποίησης."""
    salt, rs, idlen = body[:16], struct.unpack("!I", body[16:20])[0], body[20]
    as_public = body[21:21 + idlen]
    cipher = body[21 + idlen:]
    ua_public = ua_private.public_key().public_bytes(serialization.Encoding.X962,
                                                     serialization.PublicFormat.UncompressedPoint)
    ecdh = ua_private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ikm = _hkdf_expand(_hkdf_extract(unb64u(auth), ecdh), b"WebPush: info\x00" + ua_public + as_public, 32)
    prk = _hkdf_extract(salt, ikm)
    plain = AESGCM(_hkdf_expand(prk, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
        _hkdf_expand(prk, b"Content-Encoding: nonce\x00", 12), cipher, None)
    return plain.rstrip(b"\x00")[:-1]


# ------------------------------------------------------------------ αποστολή
def _send_all(subs, payload, subject):
    conn = dbm.connect()
    try:
        priv, pub = _keys(conn)
        for s in subs:
            try:
                body = encrypt(json.dumps(payload, ensure_ascii=False).encode(), s["p256dh"], s["auth"])
                r = requests.post(s["endpoint"], data=body, timeout=15, headers={
                    "TTL": "86400", "Urgency": "normal", "Content-Encoding": "aes128gcm",
                    "Content-Type": "application/octet-stream",
                    "Authorization": vapid_header(s["endpoint"], priv, pub, subject)})
                if r.status_code in (404, 410):          # η συνδρομή έληξε ή καταργήθηκε
                    conn.execute("DELETE FROM push_subs WHERE id=?", (s["id"],))
                    conn.commit()
                elif r.status_code >= 400:
                    print(f"[push] {r.status_code}: {r.text[:200]}")
            except Exception as e:  # noqa: BLE001
                print(f"[push] αποτυχία αποστολής: {e}")
    finally:
        conn.close()


def send(user_id, title, body="", link=""):
    """Στέλνει push σε όλες τις συσκευές του χρήστη (στο παρασκήνιο)."""
    if not AVAILABLE or os.environ.get("YLIMOU_NO_PUSH") == "1":
        return
    subs = [dict(r) for r in dbm.get_db().execute("SELECT * FROM push_subs WHERE user_id=?", (user_id,))]
    if not subs:
        return
    s = dbm.get_settings()
    contact = s.get("smtp_from") or s.get("smtp_user") or ""
    if "@" in contact:
        contact = contact[contact.find("<") + 1:].rstrip(">") if "<" in contact else contact
        subject = f"mailto:{contact.strip()}"
    else:
        subject = s.get("public_url") or "mailto:admin@ylimou.app"
    payload = {"title": title, "body": body[:240], "url": link or "/",
               "school": s.get("school_name") or "ΎληΜου"}
    threading.Thread(target=_send_all, args=(subs, payload, subject), daemon=True).start()


# ------------------------------------------------------------------ routes
@bp.get("/push/key")
def key():
    if not AVAILABLE:
        return jsonify({"ok": False, "error": "Λείπει η βιβλιοθήκη cryptography."})
    return jsonify({"ok": True, "key": _keys()[1]})


@bp.post("/push/subscribe")
def subscribe():
    data = request.get_json(silent=True) or {}
    ep, keys = data.get("endpoint", ""), data.get("keys") or {}
    if not ep.startswith("https://") or not keys.get("p256dh") or not keys.get("auth"):
        return jsonify({"ok": False}), 400
    dbm.get_db().execute("""INSERT INTO push_subs(user_id, endpoint, p256dh, auth) VALUES (?,?,?,?)
                            ON CONFLICT(endpoint) DO UPDATE SET user_id=excluded.user_id, p256dh=excluded.p256dh,
                            auth=excluded.auth""", (g.user["id"], ep, keys["p256dh"], keys["auth"]))
    dbm.get_db().commit()
    return jsonify({"ok": True})


@bp.post("/push/unsubscribe")
def unsubscribe():
    ep = (request.get_json(silent=True) or {}).get("endpoint", "")
    dbm.get_db().execute("DELETE FROM push_subs WHERE endpoint=? AND user_id=?", (ep, g.user["id"]))
    dbm.get_db().commit()
    return jsonify({"ok": True})


@bp.post("/push/test")
def test():
    n = dbm.get_db().execute("SELECT COUNT(*) FROM push_subs WHERE user_id=?", (g.user["id"],)).fetchone()[0]
    send(g.user["id"], "Δοκιμή ειδοποίησης ✓", "Οι ειδοποιήσεις στο κινητό λειτουργούν.", "/")
    return jsonify({"ok": True, "devices": n})


@bp.get("/sw.js")
def service_worker():
    """Ο service worker σερβίρεται από τη ρίζα ώστε να καλύπτει όλη την εφαρμογή."""
    resp = send_from_directory(current_app.static_folder, "sw.js", mimetype="application/javascript", max_age=0)
    resp.headers["Cache-Control"] = "no-cache"
    resp.headers["Service-Worker-Allowed"] = "/"
    return resp


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.globals["push_available"] = AVAILABLE
