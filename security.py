"""Ασφάλεια: προστασία CSRF, όριο αποτυχημένων συνδέσεων, headers ασφαλείας, λειτουργία πίσω από proxy/HTTPS."""
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque

from flask import abort, render_template, request, session
from markupsafe import Markup

# ------------------------------------------------------------------ CSRF
FORM_RE = re.compile(r"(<form\b[^>]*\bmethod=[\"']?post[\"']?[^>]*>)", re.I)


def csrf_token():
    tok = session.get("_csrf")
    if not tok:
        tok = secrets.token_urlsafe(32)
        session["_csrf"] = tok
    return tok


def _check_csrf():
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if request.endpoint in ("static", "health"):
        return
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    tok = session.get("_csrf")
    if not tok or not sent or not secrets.compare_digest(sent, tok):
        abort(400, description="csrf")


def _inject(resp):
    """Προσθέτει αυτόματα το κρυφό πεδίο CSRF σε κάθε φόρμα POST και το meta για τα fetch()."""
    if resp.mimetype != "text/html" or resp.direct_passthrough:
        return resp
    html = resp.get_data(as_text=True)
    if "<form" not in html and "</head>" not in html:
        return resp
    tok = csrf_token()
    field = f'<input type="hidden" name="csrf_token" value="{tok}">'
    html = FORM_RE.sub(lambda m: m.group(1) + field, html)
    html = html.replace("</head>", f'<meta name="csrf-token" content="{tok}">\n</head>', 1)
    resp.set_data(html)
    return resp


# ------------------------------------------------------------------ όριο προσπαθειών
_lock = threading.Lock()
_hits = defaultdict(deque)


def too_many(key, limit, window):
    """True αν ο key έχει ξεπεράσει τις `limit` καταγραφές στα τελευταία `window` δευτερόλεπτα."""
    now = time.time()
    with _lock:
        q = _hits[key]
        while q and q[0] < now - window:
            q.popleft()
        return len(q) >= limit


def hit(key):
    with _lock:
        _hits[key].append(time.time())


def clear(key):
    with _lock:
        _hits.pop(key, None)


def client_ip():
    return request.remote_addr or "?"


# ------------------------------------------------------------------ headers
def _headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=()")
    if request.is_secure:
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000")
    return resp


def init_app(app):
    if os.environ.get("YLIMOU_PROXY") == "1":
        # πίσω από reverse proxy (Caddy/nginx/Cloudflare): σωστή IP και https
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    if os.environ.get("YLIMOU_HTTPS") == "1":
        app.config["SESSION_COOKIE_SECURE"] = True
    app.before_request(_check_csrf)
    app.after_request(_inject)
    app.after_request(_headers)
    app.jinja_env.globals["csrf_token"] = lambda: Markup(csrf_token())

    @app.errorhandler(400)
    def bad_request(e):
        if getattr(e, "description", "") == "csrf":
            return render_template("auth/csrf.html"), 400
        return e

    @app.route("/health")
    def health():
        return {"status": "ok"}
