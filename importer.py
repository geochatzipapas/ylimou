"""Μαζική εισαγωγή μαθητών και γονέων από Excel (ή CSV).

Βήματα: πρότυπο Excel → ανέβασμα → προεπισκόπηση (τι θα δημιουργηθεί, τι υπάρχει ήδη, λάθη) → επιβεβαίωση →
εκτυπώσιμα φύλλα με τα στοιχεία σύνδεσης (οι κωδικοί φαίνονται μόνο μία φορά).
"""
import csv
import io
import json
import os
import re
import secrets
import unicodedata

from flask import Blueprint, flash, redirect, render_template, request, send_file, session, url_for

import auth
from db import DATA_DIR, get_db, get_settings

bp = Blueprint("imp", __name__)
TMP = os.path.join(DATA_DIR, "uploads", "imports")
COLUMNS = ["Ονοματεπώνυμο μαθητή", "Τμήματα", "Email μαθητή", "Τηλέφωνο μαθητή",
           "Γονέας 1 – ονοματεπώνυμο", "Γονέας 1 – email", "Γονέας 1 – τηλέφωνο",
           "Γονέας 2 – ονοματεπώνυμο", "Γονέας 2 – email", "Γονέας 2 – τηλέφωνο"]
KEYS = ["name", "classes", "email", "phone", "p1", "p1_email", "p1_phone", "p2", "p2_email", "p2_phone"]
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def db():
    return get_db()


def norm(s):
    s = unicodedata.normalize("NFD", str(s or ""))
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip().upper()


def all_classes():
    return db().execute("""SELECT c.id, c.name, s.name AS subject_name FROM classes c
                           JOIN subjects s ON s.id=c.subject_id ORDER BY s.name, c.name""").fetchall()


def class_labels():
    return [f"{c['subject_name']} · {c['name']}" for c in all_classes()]


# ------------------------------------------------------------------ πρότυπο
@bp.route("/eisagogi/protypo.xlsx")
def template():
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    wb = Workbook()
    ws = wb.active
    ws.title = "Μαθητές"
    ws.append(COLUMNS)
    labels = class_labels()
    ex = labels[0] if labels else "Πληροφορική · Γ1"
    ws.append(["Μαρία Παπαδοπούλου", ex, "", "", "Ελένη Παπαδοπούλου", "eleni@example.gr", "6900000000", "", "", ""])
    ws.append(["Νίκος Γεωργίου", ex, "", "", "Γιώργος Γεωργίου", "", "6911111111", "Άννα Γεωργίου", "", ""])
    head = PatternFill("solid", fgColor="2F5D50")
    for i, cell in enumerate(ws[1], 1):
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head
        cell.alignment = Alignment(wrap_text=True, vertical="center")
        ws.column_dimensions[cell.column_letter].width = 30 if i in (1, 2, 5, 8) else 22
    for row in ws.iter_rows(min_row=2, max_row=3):
        for cell in row:
            cell.font = Font(italic=True, color="888888")
    ws.row_dimensions[1].height = 34
    ws.freeze_panes = "A2"
    ref = wb.create_sheet("Τμήματα")
    ref.append(["Υπάρχοντα τμήματα (γράψε στη στήλη «Τμήματα» ακριβώς έτσι· πολλά τμήματα με κόμμα)"])
    ref["A1"].font = Font(bold=True)
    for lab in labels:
        ref.append([lab])
    ref.column_dimensions["A"].width = 60
    if labels:
        dv = DataValidation(type="list", formula1=f"='Τμήματα'!$A$2:$A${len(labels) + 1}", allow_blank=True,
                            showErrorMessage=False)
        dv.add("B2:B1000")
        ws.add_data_validation(dv)
    info = wb.create_sheet("Οδηγίες")
    for line in ["Μία γραμμή ανά μαθητή. Οι γραμμές-παραδείγματα (γκρι) διάγραψέ τες.",
                 "Υποχρεωτικό μόνο το ονοματεπώνυμο μαθητή.",
                 "Τμήματα: από το φύλλο «Τμήματα». Για πολλά τμήματα χώρισέ τα με κόμμα.",
                 "Γονείς: προαιρετικοί. Το email χρησιμοποιείται για ειδοποιήσεις.",
                 "Αν ο μαθητής υπάρχει ήδη (ίδιο ονοματεπώνυμο), γίνεται μόνο εγγραφή στα νέα τμήματα.",
                 "Οι κωδικοί δημιουργούνται αυτόματα και αλλάζουν στην πρώτη σύνδεση."]:
        info.append([line])
    info.column_dimensions["A"].width = 100
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return send_file(buf, as_attachment=True, download_name="ylimou_mathites.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


# ------------------------------------------------------------------ ανάγνωση
def read_rows(f):
    name = (f.filename or "").lower()
    data = f.read()
    if name.endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb["Μαθητές"] if "Μαθητές" in wb.sheetnames else wb.worksheets[0]
        rows = [["" if v is None else str(v).strip() for v in r] for r in ws.iter_rows(values_only=True)]
    elif name.endswith((".csv", ".txt")):
        text = data.decode("utf-8-sig", errors="replace")
        try:
            dialect = csv.Sniffer().sniff(text[:4000], delimiters=";,\t")
        except csv.Error:
            dialect = csv.excel
        rows = [[c.strip() for c in r] for r in csv.reader(io.StringIO(text), dialect)]
    else:
        raise ValueError("Ανέβασε αρχείο Excel (.xlsx) ή CSV.")
    rows = [r for r in rows if any(c for c in r)]
    if not rows:
        raise ValueError("Το αρχείο είναι άδειο.")
    if norm(rows[0][0]).startswith("ΟΝΟΜΑΤΕΠΩΝΥΜΟ") or "ΜΑΘΗΤ" in norm(rows[0][0]):
        rows = rows[1:]
    return [dict(zip(KEYS, (r + [""] * len(KEYS))[:len(KEYS)])) for r in rows]


def plan(rows):
    """Τι θα γίνει για κάθε γραμμή — χωρίς να αλλάξει τίποτα στη βάση."""
    classes = all_classes()
    by_label = {norm(f"{c['subject_name']} · {c['name']}"): c for c in classes}
    by_name = {}
    for c in classes:
        by_name.setdefault(norm(c["name"]), []).append(c)
    students = {norm(r["full_name"]): r for r in db().execute("SELECT id, full_name FROM users WHERE role='student'")}
    seen, out = set(), []
    examples = {"ΜΑΡΙΑ ΠΑΠΑΔΟΠΟΥΛΟΥ", "ΝΙΚΟΣ ΓΕΩΡΓΙΟΥ"}
    for i, r in enumerate(rows, 2):
        item = {"row": i, **r, "errors": [], "warnings": [], "class_ids": [], "class_names": []}
        name = re.sub(r"\s+", " ", r["name"]).strip()
        item["name"] = name
        if not name:
            item["errors"].append("λείπει το ονοματεπώνυμο")
        elif len(name.split()) < 2:
            item["errors"].append("γράψε όνομα και επώνυμο")
        if norm(name) in seen:
            item["errors"].append("διπλή γραμμή στο αρχείο")
        seen.add(norm(name))
        if norm(name) in examples and r["p1_email"] in ("eleni@example.gr", ""):
            item["warnings"].append("μοιάζει με γραμμή-παράδειγμα του προτύπου")
        for part in [p for p in re.split(r"[,;\n]", r["classes"] or "") if p.strip()]:
            c = by_label.get(norm(part))
            if not c:
                opts = by_name.get(norm(part.split("·")[-1]), [])
                c = opts[0] if len(opts) == 1 else None
                if len(opts) > 1:
                    item["errors"].append(f"το τμήμα «{part.strip()}» υπάρχει σε πολλά μαθήματα· γράψε «Μάθημα · Τμήμα»")
                    continue
            if c:
                item["class_ids"].append(c["id"])
                item["class_names"].append(f"{c['subject_name']} · {c['name']}")
            else:
                item["errors"].append(f"δεν βρέθηκε τμήμα «{part.strip()}»")
        for k in ("email", "p1_email", "p2_email"):
            if r[k] and not EMAIL_RE.match(r[k]):
                item["errors"].append(f"μη έγκυρο email «{r[k]}»")
        existing = students.get(norm(name))
        item["existing_id"] = existing["id"] if existing else None
        item["parents"] = []
        for p in ("p1", "p2"):
            if r[p].strip():
                pname = re.sub(r"\s+", " ", r[p]).strip()
                ex = None
                if existing:
                    ex = db().execute("""SELECT u.id FROM parent_links pl JOIN users u ON u.id=pl.parent_id
                                         WHERE pl.student_id=?""", (existing["id"],)).fetchall()
                    ex = next((x["id"] for x in ex if norm(db().execute(
                        "SELECT full_name FROM users WHERE id=?", (x["id"],)).fetchone()[0]) == norm(pname)), None)
                if not ex and r[f"{p}_email"]:      # αδέρφια: ίδιος γονέας με το ίδιο email
                    row = db().execute("SELECT id, full_name FROM users WHERE role='parent' AND lower(email)=lower(?)",
                                       (r[f"{p}_email"],)).fetchone()
                    if row and norm(row["full_name"]) == norm(pname):
                        ex = row["id"]
                item["parents"].append({"name": pname, "email": r[f"{p}_email"], "phone": r[f"{p}_phone"],
                                        "existing_id": ex})
        out.append(item)
    return out


@bp.route("/eisagogi", methods=["GET", "POST"])
def index():
    if request.method == "POST":
        f = request.files.get("file")
        if not f or not f.filename:
            flash("Διάλεξε αρχείο.", "error")
            return redirect(url_for("imp.index"))
        try:
            items = plan(read_rows(f))
        except ValueError as e:
            flash(str(e), "error")
            return redirect(url_for("imp.index"))
        except Exception as e:  # noqa: BLE001
            flash(f"Δεν διαβάστηκε το αρχείο: {e}", "error")
            return redirect(url_for("imp.index"))
        os.makedirs(TMP, exist_ok=True)
        token = secrets.token_hex(12)
        with open(os.path.join(TMP, f"{token}.json"), "w", encoding="utf-8") as fh:
            json.dump(items, fh, ensure_ascii=False)
        session["import_token"] = token
        return redirect(url_for("imp.preview"))
    return render_template("imp/index.html", labels=class_labels())


def _load():
    token = session.get("import_token", "")
    path = os.path.join(TMP, f"{token}.json")
    if not re.fullmatch(r"[0-9a-f]{24}", token or "") or not os.path.exists(path):
        return None, None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh), path


@bp.route("/eisagogi/proepiskopisi")
def preview():
    items, _ = _load()
    if items is None:
        return redirect(url_for("imp.index"))
    ok = [i for i in items if not i["errors"]]
    stats = {"rows": len(items), "ok": len(ok), "errors": len(items) - len(ok),
             "new_students": sum(1 for i in ok if not i["existing_id"]),
             "new_parents": sum(1 for i in ok for p in i["parents"] if not p["existing_id"]),
             "enroll": sum(len(i["class_ids"]) for i in ok)}
    return render_template("imp/preview.html", items=items, stats=stats)


@bp.post("/eisagogi/ektelesi")
def run():
    import privacy
    items, path = _load()
    if items is None:
        return redirect(url_for("imp.index"))
    creds, n_new, n_enr = [], 0, 0
    parent_cache = {}
    for it in items:
        if it["errors"]:
            continue
        sid = it["existing_id"]
        if not sid:
            sid, username, pw = auth.create_user("student", it["name"], email=it["email"], phone=it["phone"])
            creds.append({"role": "Μαθητής", "name": it["name"], "username": username, "password": pw,
                          "for": ", ".join(it["class_names"])})
            n_new += 1
        for cid in it["class_ids"]:
            n_enr += db().execute("INSERT OR IGNORE INTO enrollments(class_id, student_id) VALUES (?,?)",
                                  (cid, sid)).rowcount
        for p in it["parents"]:
            key = (norm(p["name"]), (p["email"] or "").lower())
            pid = p["existing_id"] or parent_cache.get(key)
            if not pid:
                pid, username, pw = auth.create_user("parent", p["name"], email=p["email"], phone=p["phone"])
                parent_cache[key] = pid
                creds.append({"role": "Γονέας", "name": p["name"], "username": username, "password": pw,
                              "for": it["name"]})
            elif p["existing_id"] is None:      # ίδιος γονέας για αδέρφια μέσα στο ίδιο αρχείο
                for c in creds:
                    if c["role"] == "Γονέας" and norm(c["name"]) == key[0] and it["name"] not in c["for"]:
                        c["for"] += f", {it['name']}"
            db().execute("INSERT OR IGNORE INTO parent_links(parent_id, student_id) VALUES (?,?)", (pid, sid))
    privacy.log("μαζική εισαγωγή", "import", None,
                f"{n_new} νέοι μαθητές, {sum(1 for c in creds if c['role'] == 'Γονέας')} γονείς, {n_enr} εγγραφές")
    db().commit()
    try:
        os.remove(path)
    except OSError:
        pass
    session.pop("import_token", None)
    from school import base_url
    return render_template("imp/credentials.html", creds=creds, login_url=f"{base_url()}/login",
                           school=get_settings().get("school_name") or "ΎληΜου", n_enr=n_enr)


def init_app(app):
    app.register_blueprint(bp)
