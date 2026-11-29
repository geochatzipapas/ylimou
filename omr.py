"""Διόρθωση έντυπου φύλλου απαντήσεων από φωτογραφία (OMR).

- Για κάθε μαθητή τυπώνεται φύλλο A4 με 4 μαύρα τετράγωνα στις γωνίες, QR (τεστ + μαθητής) και κυκλάκια για τις
  ερωτήσεις Σωστό/Λάθος και πολλαπλής επιλογής του τεστ.
- Ο καθηγητής φωτογραφίζει τα φύλλα (ή ανεβάζει σκαναρισμένο PDF). Η εφαρμογή ισιώνει την εικόνα με βάση τα 4
  τετράγωνα, διαβάζει το QR, ελέγχει ποια κυκλάκια είναι μαυρισμένα και περνά τις απαντήσεις στο τεστ.
- Οι υπόλοιπες ερωτήσεις (ανάπτυξης κ.λπ.) διορθώνονται από τον καθηγητή όπως στα online τεστ.
"""
import io
import json
import os
from datetime import datetime

from flask import Blueprint, abort, flash, redirect, render_template, request, send_file, url_for

import qr as qrgen
from db import DATA_DIR, get_db, get_settings

try:
    import cv2
    import numpy as np
    AVAILABLE = True
except ImportError:
    AVAILABLE = False

bp = Blueprint("omr", __name__)
OMR_DIR = os.path.join(DATA_DIR, "uploads", "omr")

# ---- γεωμετρία φύλλου (mm, A4)
W_MM, H_MM = 210.0, 297.0
MARK = 8.0                                   # πλευρά τετραγώνου
MARKS = [(14.0, 14.0), (196.0, 14.0), (14.0, 283.0), (196.0, 283.0)]    # κέντρα: πάνω-αρ., πάνω-δεξ., κάτω-αρ., κάτω-δεξ.
QR_BOX = (163.0, 22.0, 28.0)                 # x, y, πλευρά
TOP = 72.0
ROW_H = 8.2
ROWS_PER_COL = 24
COL_X = [22.0, 113.0]
BUBBLE_R = 2.9
OPT_X0, OPT_DX = 20.0, 9.5                   # από την αρχή της στήλης
PX = 8                                       # px ανά mm στην ισιωμένη εικόνα
LETTERS = "αβγδε"


def db():
    return get_db()


def sheet_questions(questions):
    """Ερωτήσεις που μπαίνουν στο φύλλο: Σ/Λ και πολλαπλής επιλογής (έως 5 επιλογές)."""
    return [q for q in questions if q["type"] == "tf" or (q["type"] == "mc" and 2 <= len(q["options"]) <= 5)]


def layout(questions):
    """[(label, [(τιμή απάντησης, γράμμα, x_mm, y_mm)])] — ίδια συνάρτηση για εκτύπωση και ανάγνωση."""
    out = []
    for i, q in enumerate(sheet_questions(questions)):
        col, row = divmod(i, ROWS_PER_COL)
        if col >= len(COL_X):
            break
        x0, y = COL_X[col], TOP + row * ROW_H
        opts = [("Σ", "Σ"), ("Λ", "Λ")] if q["type"] == "tf" else \
               [(str(k), LETTERS[k]) for k in range(len(q["options"]))]
        out.append((q["label"], [(v, letter, x0 + OPT_X0 + k * OPT_DX, y) for k, (v, letter) in enumerate(opts)]))
    return out


def qr_payload(quiz_id, student_id):
    return f"YLM1|{quiz_id}|{student_id}"


def parse_payload(text):
    try:
        tag, qz, sid = text.strip().split("|")
        if tag == "YLM1":
            return int(qz), int(sid)
    except (ValueError, AttributeError):
        pass
    return None


# ================================================================== εκτύπωση
def sheet_svg(quiz, student, class_name, school):
    questions = json.loads(quiz["questions"])
    lay = layout(questions)
    other = [q["label"] for q in questions if q["label"] not in {L for L, _ in lay}]
    p = []
    for cx, cy in MARKS:
        p.append(f'<rect x="{cx - MARK / 2}" y="{cy - MARK / 2}" width="{MARK}" height="{MARK}" fill="#000"/>')
    qx, qy, qs = QR_BOX
    qsvg = qrgen.svg(qr_payload(quiz["id"], student["id"]), size=1000, border=3)
    inner = qsvg[qsvg.index(">") + 1:qsvg.rindex("</svg>")]
    vb = qsvg.split('viewBox="')[1].split('"')[0].split()
    p.append(f'<svg x="{qx}" y="{qy}" width="{qs}" height="{qs}" viewBox="{" ".join(vb)}">{inner}</svg>')
    esc = lambda s: (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))  # noqa: E731
    p.append(f'<text x="22" y="28" font-size="4.2" font-weight="700">{esc(school)}</text>')
    p.append(f'<text x="22" y="36" font-size="5.5" font-weight="700">{esc(quiz["title"])}</text>')
    p.append(f'<text x="22" y="45" font-size="4.6">Μαθητής/τρια: <tspan font-weight="700">{esc(student["full_name"])}</tspan></text>')
    p.append(f'<text x="22" y="52" font-size="3.6" fill="#444">{esc(class_name)} · Ημ/νία: ____________</text>')
    p.append('<text x="22" y="61" font-size="3.3" fill="#333">Μαύρισε <tspan font-weight="700">εντελώς</tspan> ένα '
             'κυκλάκι ανά ερώτηση με στυλό ή μαρκαδόρο. Για διόρθωση: σβήσε καλά ή ζήτα νέο φύλλο.</text>')
    p.append('<text x="22" y="66" font-size="3.3" fill="#333">Μη διπλώνεις το φύλλο και μη γράφεις πάνω στα μαύρα '
             'τετράγωνα και στο QR.</text>')
    for L, opts in lay:
        y = opts[0][3]
        x0 = opts[0][2] - OPT_X0
        p.append(f'<text x="{x0}" y="{y + 1.4}" font-size="3.8" font-weight="700">{esc(L)}.</text>')
        for _v, letter, x, yy in opts:
            p.append(f'<circle cx="{x}" cy="{yy}" r="{BUBBLE_R}" fill="none" stroke="#000" stroke-width="0.35"/>')
            p.append(f'<text x="{x}" y="{yy + 1.1}" font-size="3" text-anchor="middle" fill="#9a9a9a">{letter}</text>')
    if other:
        y = TOP + (min(len(lay), ROWS_PER_COL)) * ROW_H + 4
        p.append(f'<text x="22" y="{min(y, 275)}" font-size="3.6">Οι ερωτήσεις {esc(", ".join(other))} απαντώνται '
                 f'στην κόλλα/στο τετράδιο.</text>')
    p.append(f'<text x="105" y="291" font-size="2.6" text-anchor="middle" fill="#777">ΎληΜου · φύλλο απαντήσεων · '
             f'{quiz["id"]}/{student["id"]}</text>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W_MM} {H_MM}" width="{W_MM}mm" height="{H_MM}mm" '
            f'font-family="Arial, Helvetica, sans-serif">{"".join(p)}</svg>')


# ================================================================== ανάγνωση
class OMRError(Exception):
    pass


def _find_marks(gray):
    h, w = gray.shape
    blur = cv2.GaussianBlur(gray, (5, 5), 0)
    _, th = cv2.threshold(blur, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    contours, _ = cv2.findContours(th, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    area_img = h * w
    cands = []
    for c in contours:
        a = cv2.contourArea(c)
        if not (area_img * 0.00015 < a < area_img * 0.01):
            continue
        x, y, cw, ch = cv2.boundingRect(c)
        if not (0.6 < cw / ch < 1.6):
            continue
        hull = cv2.convexHull(c)
        if a / max(cv2.contourArea(hull), 1) < 0.85:
            continue
        approx = cv2.approxPolyDP(c, 0.06 * cv2.arcLength(c, True), True)
        if len(approx) != 4:
            continue
        mask = np.zeros_like(gray)
        cv2.drawContours(mask, [c], -1, 255, -1)
        if cv2.mean(th, mask=mask)[0] < 200:             # πρέπει να είναι γεμάτο
            continue
        m = cv2.moments(c)
        cands.append((m["m10"] / m["m00"], m["m01"] / m["m00"], a))
    if len(cands) < 4:
        raise OMRError("Δεν βρέθηκαν τα 4 μαύρα τετράγωνα των γωνιών. Φωτογράφισε όλο το φύλλο, ίσια και με καλό φως.")
    corners = [(0, 0), (w, 0), (0, h), (w, h)]
    chosen = []
    for cx, cy in corners:
        best = min(cands, key=lambda p: (p[0] - cx) ** 2 + (p[1] - cy) ** 2)
        chosen.append(best)
    if len({(round(x), round(y)) for x, y, _ in chosen}) < 4:
        raise OMRError("Τα τετράγωνα των γωνιών δεν αναγνωρίστηκαν σωστά.")
    areas = [a for _, _, a in chosen]
    if max(areas) > 4 * min(areas):
        raise OMRError("Τα τετράγωνα των γωνιών δεν αναγνωρίστηκαν σωστά (πολύ διαφορετικά μεγέθη).")
    return np.float32([(x, y) for x, y, _ in chosen])


def _warp(gray):
    src = _find_marks(gray)
    dst = np.float32([(x * PX, y * PX) for x, y in MARKS])
    M = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(gray, M, (int(W_MM * PX), int(H_MM * PX)), flags=cv2.INTER_LINEAR,
                               borderValue=255)


def _read_qr(warped):
    qx, qy, qs = QR_BOX
    pad = 6
    crop = warped[int((qy - pad) * PX):int((qy + qs + pad) * PX), int((qx - pad) * PX):int((qx + qs + pad) * PX)]
    det = cv2.QRCodeDetector()
    for img in (crop, cv2.threshold(crop, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1],
                cv2.resize(crop, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)):
        text, _, _ = det.detectAndDecode(img)
        if text:
            return text
    return None


def read_sheet(image_bytes):
    """Επιστρέφει (quiz_id, student_id, ισιωμένη εικόνα σε τόνους του γκρι)."""
    arr = np.frombuffer(image_bytes, np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise OMRError("Το αρχείο δεν είναι εικόνα.")
    scale = 2600 / max(img.shape)
    if scale < 1:
        img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    warped = _warp(img)
    for attempt in (warped, cv2.rotate(warped, cv2.ROTATE_180)):       # και ανάποδη φωτογραφία
        text = _read_qr(attempt)
        ids = parse_payload(text) if text else None
        if ids:
            return ids[0], ids[1], attempt
    raise OMRError("Δεν διαβάστηκε το QR του φύλλου. Φωτογράφισε πιο κοντά/πιο καθαρά.")


def bubbles(warped, questions):
    """{label: απάντηση} και πληροφορίες για αβέβαιες περιπτώσεις."""
    norm = cv2.GaussianBlur(warped, (3, 3), 0)
    # φωτεινότητα χαρτιού: τοπικό υπόβαθρο για ανομοιόμορφο φωτισμό
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(BUBBLE_R * PX * 5) | 1,) * 2)
    bg = cv2.GaussianBlur(cv2.dilate(norm, k), (0, 0), BUBBLE_R * PX)      # «χαρτί» χωρίς τα σημάδια
    flat = cv2.divide(norm, bg, scale=255)
    r_in = int(BUBBLE_R * PX * 0.72)
    yy, xx = np.ogrid[-r_in:r_in + 1, -r_in:r_in + 1]
    disk = (xx * xx + yy * yy) <= r_in * r_in
    answers, flags, fills = {}, {}, {}
    for label, opts in layout(questions):
        vals = []
        for v, _letter, x, y in opts:
            cx, cy = int(x * PX), int(y * PX)
            patch = flat[cy - r_in:cy + r_in + 1, cx - r_in:cx + r_in + 1]
            dark = float(np.mean(patch[disk] < 150)) if patch.shape == disk.shape else 0.0
            vals.append((dark, v))
        fills[label] = [round(d, 2) for d, _ in vals]
        ranked = sorted(vals, reverse=True)
        best, second = ranked[0], ranked[1] if len(ranked) > 1 else (0, None)
        if best[0] >= 0.42 and second[0] >= 0.42:
            flags[label] = "περισσότερα από ένα"
        elif best[0] >= 0.42 and best[0] - second[0] >= 0.2:
            answers[label] = best[1]
        elif best[0] >= 0.25:
            flags[label] = "αμυδρό σημάδι"
        # αλλιώς: κενό
    return answers, flags, fills


def images_from_upload(f):
    """Εικόνες από ένα ανεβασμένο αρχείο: φωτογραφία ή σκαναρισμένο PDF (μία εικόνα ανά σελίδα)."""
    data = f.read()
    name = (f.filename or "").lower()
    if name.endswith(".pdf") or data[:4] == b"%PDF":
        from pypdf import PdfReader
        out = []
        for i, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
            imgs = list(page.images)
            if not imgs:
                out.append((f"{f.filename} σελ. {i}", None))
                continue
            big = max(imgs, key=lambda im: len(im.data))
            out.append((f"{f.filename} σελ. {i}", big.data))
        return out
    return [(f.filename, data)]


def apply(quiz, sid, answers, warped):
    """Περνά τις απαντήσεις του φύλλου στο τεστ (δημιουργεί/ενημερώνει την προσπάθεια) και διορθώνει."""
    import quiz as qzmod
    now = datetime.now().replace(microsecond=0).isoformat()
    att = db().execute("SELECT * FROM quiz_attempts WHERE quiz_id=? AND student_id=?", (quiz["id"], sid)).fetchone()
    if att:
        merged = json.loads(att["answers"] or "{}")
        merged.update(answers)
        db().execute("UPDATE quiz_attempts SET answers=?, submitted=COALESCE(submitted, ?), status='submitted' "
                     "WHERE id=?", (json.dumps(merged, ensure_ascii=False), now, att["id"]))
        aid = att["id"]
    else:
        aid = db().execute("""INSERT INTO quiz_attempts(quiz_id, student_id, started, submitted, answers, status)
                              VALUES (?,?,?,?,?, 'submitted')""",
                           (quiz["id"], sid, now, now, json.dumps(answers, ensure_ascii=False))).lastrowid
    os.makedirs(OMR_DIR, exist_ok=True)
    small = cv2.resize(warped, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    cv2.imwrite(os.path.join(OMR_DIR, f"{aid}.jpg"), small, [cv2.IMWRITE_JPEG_QUALITY, 70])
    status, score = qzmod.finalize(quiz, aid)
    return aid, status, score


def ensure_assessment(quiz):
    """Τα έντυπα τεστ περνούν κι αυτά στο βαθμολόγιο."""
    if quiz["assessment_id"]:
        return quiz
    import quiz as qzmod
    total = qzmod.total_points(json.loads(quiz["questions"])) or 100
    aid = db().execute("INSERT INTO assessments(class_id, title, kind, max_value, date) VALUES (?,?,?,?,?)",
                       (quiz["class_id"], quiz["title"], "τεστ", total, datetime.now().date().isoformat())).lastrowid
    db().execute("UPDATE quizzes SET assessment_id=? WHERE id=?", (aid, quiz["id"]))
    return db().execute("SELECT * FROM quizzes WHERE id=?", (quiz["id"],)).fetchone()


# ================================================================== σελίδες
def _quiz(cid, qzid):
    from school import own_class, q1
    c = own_class(cid)
    return c, q1("SELECT * FROM quizzes WHERE id=? AND class_id=? AND owner_id IS NULL", qzid, cid)


@bp.route("/tmima/<int:cid>/tests/<int:qzid>/omr", methods=["GET", "POST"])
def index(cid, qzid):
    from school import class_students
    c, qz = _quiz(cid, qzid)
    questions = json.loads(qz["questions"])
    on_sheet = layout(questions)
    results = []
    if request.method == "POST":
        if not AVAILABLE:
            flash("Λείπει η βιβλιοθήκη OpenCV (opencv-python-headless). Τρέξε ξανά το run.bat / run.sh.", "error")
            return redirect(url_for("omr.index", cid=cid, qzid=qzid))
        enrolled = {s["id"]: s for s in class_students(cid)}
        qz = ensure_assessment(qz)
        for f in request.files.getlist("photos"):
            for name, data in images_from_upload(f):
                item = {"file": name}
                try:
                    if data is None:
                        raise OMRError("Η σελίδα του PDF δεν περιέχει εικόνα.")
                    qid, sid, warped = read_sheet(data)
                    if qid != qz["id"]:
                        raise OMRError("Το φύλλο ανήκει σε άλλο τεστ.")
                    if sid not in enrolled:
                        raise OMRError("Ο μαθητής του φύλλου δεν είναι στο τμήμα.")
                    answers, flags, _ = bubbles(warped, questions)
                    aid, status, score = apply(qz, sid, answers, warped)
                    item.update(ok=True, student=enrolled[sid]["full_name"], aid=aid, status=status, score=score,
                                n=len(answers), blank=len(on_sheet) - len(answers) - len(flags), flags=flags)
                except OMRError as e:
                    item.update(ok=False, error=str(e))
                except Exception as e:  # noqa: BLE001
                    item.update(ok=False, error=f"Σφάλμα επεξεργασίας: {e}")
                results.append(item)
        import privacy
        privacy.log("διόρθωση από φωτογραφία", "quiz", qz["id"],
                    f"{qz['title']}: {sum(1 for r in results if r['ok'])}/{len(results)} φύλλα")
        db().commit()
    return render_template("omr/index.html", c=c, qz=qz, n_sheet=len(on_sheet), n_total=len(questions),
                           results=results, available=AVAILABLE, students=class_students(cid))


@bp.route("/tmima/<int:cid>/tests/<int:qzid>/omr/sheets")
def sheets(cid, qzid):
    from school import class_students
    c, qz = _quiz(cid, qzid)
    only = request.args.get("sid", type=int)
    students = [s for s in class_students(cid) if not only or s["id"] == only]
    school = get_settings().get("school_name") or "Φροντιστήριο"
    svgs = [sheet_svg(qz, s, f"{c['subject_name']} · {c['name']}", school) for s in students]
    return render_template("omr/sheets.html", svgs=svgs, qz=qz)


@bp.route("/omr/image/<int:aid>.jpg")
def image(aid):
    from school import own_class
    a = db().execute("""SELECT a.id, q.class_id FROM quiz_attempts a JOIN quizzes q ON q.id=a.quiz_id
                        WHERE a.id=?""", (aid,)).fetchone()
    if not a:
        abort(404)
    own_class(a["class_id"])
    path = os.path.join(OMR_DIR, f"{aid}.jpg")
    if not os.path.exists(path):
        abort(404)
    return send_file(path, mimetype="image/jpeg")


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.globals["omr_image_exists"] = lambda aid: os.path.exists(os.path.join(OMR_DIR, f"{aid}.jpg"))
