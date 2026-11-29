"""Δίδακτρα και πληρωμές: μηνιαίες χρεώσεις ανά τμήμα, πληρωμές με αριθμό απόδειξης, υπόλοιπα, υπενθυμίσεις.

Τα οικονομικά τα βλέπει μόνο ο διαχειριστής (ο ιδιοκτήτης του φροντιστηρίου) και ο κάθε γονέας για τα παιδιά του.
"""
from datetime import date

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from db import get_db, get_settings
from school import my_children, notify, parents_of, q1

bp = Blueprint("fin", __name__)
METHODS = ["μετρητά", "κάρτα", "τραπεζική κατάθεση", "IRIS", "άλλο"]
MONTHS = ["Ιανουάριος", "Φεβρουάριος", "Μάρτιος", "Απρίλιος", "Μάιος", "Ιούνιος", "Ιούλιος", "Αύγουστος",
          "Σεπτέμβριος", "Οκτώβριος", "Νοέμβριος", "Δεκέμβριος"]


def db():
    return get_db()


def money(v):
    """1234.5 → «1.234,50 €»"""
    v = v or 0
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("−" if v < 0 else "") + s + " €"


def month_label(period):
    try:
        y, m = period.split("-")
        return f"{MONTHS[int(m) - 1]} {y}"
    except (ValueError, IndexError, AttributeError):
        return period or ""


def parse_amount(v):
    try:
        return round(float(str(v).replace("€", "").replace(" ", "").replace(",", ".")), 2)
    except ValueError:
        return None


def balances(student_ids=None):
    """{student_id: {"charged", "paid", "balance", "last_paid"}}"""
    out = {}
    for r in db().execute("SELECT student_id, SUM(amount) s FROM charges GROUP BY student_id"):
        out.setdefault(r["student_id"], {"charged": 0, "paid": 0, "last_paid": None})["charged"] = r["s"] or 0
    for r in db().execute("SELECT student_id, SUM(amount) s, MAX(paid_on) last FROM payments GROUP BY student_id"):
        d = out.setdefault(r["student_id"], {"charged": 0, "paid": 0, "last_paid": None})
        d["paid"], d["last_paid"] = r["s"] or 0, r["last"]
    for d in out.values():
        d["balance"] = round(d["charged"] - d["paid"], 2)
    if student_ids is not None:
        return {sid: out.get(sid, {"charged": 0, "paid": 0, "balance": 0, "last_paid": None}) for sid in student_ids}
    return out


def student_fees(sid):
    """Τα τμήματα του μαθητή με το μηνιαίο ποσό (ειδικό ποσό μαθητή ή του τμήματος)."""
    return db().execute("""SELECT c.id, c.name, c.fee AS class_fee, e.fee AS own_fee, s.name AS subject_name,
                                  COALESCE(e.fee, c.fee) AS fee
                           FROM enrollments e JOIN classes c ON c.id=e.class_id JOIN subjects s ON s.id=c.subject_id
                           WHERE e.student_id=? ORDER BY s.name""", (sid,)).fetchall()


def ledger(sid):
    charges = db().execute("""SELECT ch.*, c.name AS class_name FROM charges ch LEFT JOIN classes c ON c.id=ch.class_id
                              WHERE ch.student_id=? ORDER BY COALESCE(ch.due, ch.created) DESC, ch.id DESC""",
                           (sid,)).fetchall()
    payments = db().execute("SELECT * FROM payments WHERE student_id=? ORDER BY paid_on DESC, id DESC",
                            (sid,)).fetchall()
    return charges, payments


def _student(sid):
    st = q1("SELECT * FROM users WHERE id=? AND role='student'", sid)
    return st


# ================================================================== διαχειριστής
@bp.route("/oikonomika")
def index():
    students = db().execute("""SELECT u.*, (SELECT GROUP_CONCAT(c.name, ', ') FROM enrollments e
                               JOIN classes c ON c.id=e.class_id WHERE e.student_id=u.id) AS classes
                               FROM users u WHERE u.role='student' AND u.active=1 ORDER BY u.full_name""").fetchall()
    bal = balances([s["id"] for s in students])
    only_debt = request.args.get("debt") == "1"
    if only_debt:
        students = [s for s in students if bal[s["id"]]["balance"] > 0]
    classes = db().execute("""SELECT c.*, s.name AS subject_name, u.full_name AS teacher_name,
                              (SELECT COUNT(*) FROM enrollments e WHERE e.class_id=c.id) AS n
                              FROM classes c JOIN subjects s ON s.id=c.subject_id LEFT JOIN users u ON u.id=c.teacher_id
                              ORDER BY s.name, c.name""").fetchall()
    year = date.today().year if date.today().month >= 9 else date.today().year - 1
    start = f"{year}-09-01"
    kpi = {
        "charged": db().execute("SELECT COALESCE(SUM(amount),0) FROM charges WHERE COALESCE(due, created) >= ?",
                                (start,)).fetchone()[0],
        "paid": db().execute("SELECT COALESCE(SUM(amount),0) FROM payments WHERE paid_on >= ?", (start,)).fetchone()[0],
        "debt": sum(max(0, b["balance"]) for b in balances().values()),
        "debtors": sum(1 for b in balances().values() if b["balance"] > 0),
        "year": f"{year}-{str(year + 1)[2:]}",
    }
    # είσπραξη ανά μήνα για γράφημα
    by_month = [{"label": MONTHS[int(r["m"][5:]) - 1][:3], "value": round(r["s"], 2)} for r in db().execute(
        """SELECT substr(paid_on,1,7) m, SUM(amount) s FROM payments WHERE paid_on >= ?
           GROUP BY m ORDER BY m""", (start,))]
    return render_template("fin/index.html", students=students, bal=bal, classes=classes, kpi=kpi, money=money,
                           only_debt=only_debt, this_month=date.today().strftime("%Y-%m"),
                           due_default=date.today().replace(day=10).isoformat(), by_month=by_month)


@bp.post("/oikonomika/fees")
def class_fees():
    for k, v in request.form.items():
        if k.startswith("fee_"):
            amt = parse_amount(v) if v.strip() else None
            db().execute("UPDATE classes SET fee=? WHERE id=?", (amt, int(k[4:])))
    db().commit()
    flash("Τα μηνιαία δίδακτρα αποθηκεύτηκαν.", "ok")
    return redirect(url_for("fin.index"))


@bp.post("/oikonomika/bill")
def bill_month():
    """Μηνιαία χρέωση: για κάθε εγγραφή σε τμήμα με δίδακτρα, μία χρέωση τον μήνα (χωρίς διπλοεγγραφές)."""
    period = request.form.get("period") or date.today().strftime("%Y-%m")
    due = request.form.get("due") or None
    n = skipped = 0
    rows = db().execute("""SELECT e.student_id, c.id AS class_id, c.name, s.name AS subject_name,
                                  COALESCE(e.fee, c.fee) AS fee
                           FROM enrollments e JOIN classes c ON c.id=e.class_id JOIN subjects s ON s.id=c.subject_id
                           JOIN users u ON u.id=e.student_id WHERE u.active=1""").fetchall()
    for r in rows:
        if not r["fee"] or r["fee"] <= 0:
            continue
        cur = db().execute("""INSERT OR IGNORE INTO charges(student_id, class_id, period, title, amount, due)
                              VALUES (?,?,?,?,?,?)""",
                           (r["student_id"], r["class_id"], period,
                            f"Δίδακτρα {month_label(period)} – {r['subject_name']} ({r['name']})", r["fee"], due))
        n += cur.rowcount
        skipped += 1 - cur.rowcount
    db().commit()
    flash(f"Δημιουργήθηκαν {n} χρεώσεις για {month_label(period)}."
          + (f" {skipped} υπήρχαν ήδη και παραλείφθηκαν." if skipped else ""), "ok")
    return redirect(url_for("fin.index"))


@bp.route("/oikonomika/mathitis/<int:sid>", methods=["GET", "POST"])
def student(sid):
    st = _student(sid)
    if request.method == "POST":
        act = request.form.get("act")
        if act == "charge":
            amt = parse_amount(request.form.get("amount"))
            title = request.form.get("title", "").strip()
            if not amt or not title:
                flash("Γράψε περιγραφή και ποσό.", "error")
            else:
                import privacy
                privacy.log("χρέωση", "student", sid, f"{st['full_name']}: {title} {money(amt)}")
                db().execute("INSERT INTO charges(student_id, class_id, title, amount, due) VALUES (?,?,?,?,?)",
                             (sid, request.form.get("class_id", type=int), title, amt,
                              request.form.get("due") or None))
                flash("Η χρέωση προστέθηκε.", "ok")
        elif act == "payment":
            amt = parse_amount(request.form.get("amount"))
            if not amt or amt <= 0:
                flash("Γράψε ποσό πληρωμής.", "error")
            else:
                no = (db().execute("SELECT MAX(receipt_no) FROM payments").fetchone()[0] or 0) + 1
                pid = db().execute("""INSERT INTO payments(student_id, amount, paid_on, method, note, receipt_no,
                                      created_by) VALUES (?,?,?,?,?,?,?)""",
                                   (sid, amt, request.form.get("paid_on") or date.today().isoformat(),
                                    request.form.get("method", "μετρητά"), request.form.get("note", "").strip(), no,
                                    g.user["id"])).lastrowid
                import privacy
                privacy.log("πληρωμή", "student", sid, f"{st['full_name']}: {money(amt)} (απόδειξη {no})")
                for p in parents_of(sid):
                    notify(p["id"], f"Πληρωμή {money(amt)} καταχωρίστηκε",
                           f"{st['full_name']} · απόδειξη αρ. {no}", url_for("fin.parent_receipt", pid=pid),
                           email=False)
                flash(f"Η πληρωμή καταχωρίστηκε (απόδειξη αρ. {no}).", "ok")
                db().commit()
                return redirect(url_for("fin.student", sid=sid, receipt=pid))
        elif act == "del_charge":
            import privacy
            ch = db().execute("SELECT * FROM charges WHERE id=? AND student_id=?", (request.form.get("id", type=int), sid)).fetchone()
            if ch:
                privacy.log("διαγραφή χρέωσης", "student", sid, f"{st['full_name']}: {ch['title']} {money(ch['amount'])}")
            db().execute("DELETE FROM charges WHERE id=? AND student_id=?", (request.form.get("id", type=int), sid))
            flash("Η χρέωση διαγράφηκε.", "ok")
        elif act == "del_payment":
            import privacy
            pm = db().execute("SELECT * FROM payments WHERE id=? AND student_id=?", (request.form.get("id", type=int), sid)).fetchone()
            if pm:
                privacy.log("διαγραφή πληρωμής", "student", sid,
                            f"{st['full_name']}: {money(pm['amount'])} (απόδειξη {pm['receipt_no']})")
            db().execute("DELETE FROM payments WHERE id=? AND student_id=?", (request.form.get("id", type=int), sid))
            flash("Η πληρωμή διαγράφηκε.", "ok")
        elif act == "fees":
            for k, v in request.form.items():
                if k.startswith("fee_"):
                    db().execute("UPDATE enrollments SET fee=? WHERE class_id=? AND student_id=?",
                                 (parse_amount(v) if v.strip() else None, int(k[4:]), sid))
            flash("Τα ποσά του μαθητή αποθηκεύτηκαν.", "ok")
        elif act == "remind":
            n = remind(sid)
            flash(f"Στάλθηκε υπενθύμιση σε {n} γονείς." if n else "Δεν υπάρχει οφειλή ή συνδεδεμένος γονέας.",
                  "ok" if n else "error")
        db().commit()
        return redirect(url_for("fin.student", sid=sid))
    charges, payments = ledger(sid)
    return render_template("fin/student.html", st=st, charges=charges, payments=payments, money=money,
                           b=balances([sid])[sid], fees=student_fees(sid), METHODS=METHODS,
                           parents=parents_of(sid), today=date.today().isoformat(),
                           new_receipt=request.args.get("receipt", type=int), month_label=month_label)


def remind(sid):
    b = balances([sid])[sid]
    if b["balance"] <= 0:
        return 0
    st = db().execute("SELECT full_name FROM users WHERE id=?", (sid,)).fetchone()
    school = get_settings().get("school_name") or "το φροντιστήριο"
    n = 0
    for p in parents_of(sid):
        notify(p["id"], f"Υπενθύμιση διδάκτρων: {st['full_name']}",
               f"Το υπόλοιπο για τον/την {st['full_name']} είναι {money(b['balance'])}. "
               f"Για οποιαδήποτε απορία επικοινωνήστε με {school}. Αν έχετε ήδη πληρώσει, αγνοήστε το μήνυμα.",
               url_for("fin.parent_fees", sid=sid), email=True)
        n += 1
    return n


@bp.post("/oikonomika/remind")
def remind_all():
    n = 0
    for sid, b in balances().items():
        if b["balance"] > 0:
            n += remind(sid)
    db().commit()
    flash(f"Στάλθηκαν {n} υπενθυμίσεις σε γονείς με οφειλή.", "ok")
    return redirect(url_for("fin.index"))


@bp.route("/oikonomika/apodeixi/<int:pid>")
def receipt(pid):
    return _receipt(pid)


def _receipt(pid):
    p = q1("""SELECT p.*, u.full_name AS student_name, cb.full_name AS cashier FROM payments p
              JOIN users u ON u.id=p.student_id LEFT JOIN users cb ON cb.id=p.created_by WHERE p.id=?""", pid)
    parents = parents_of(p["student_id"])
    return render_template("fin/receipt.html", p=p, parents=parents, money=money, s=get_settings(),
                           b=balances([p["student_id"]])[p["student_id"]])


# ================================================================== γονέας
def _my_child(sid):
    if sid not in {k["id"] for k in my_children()}:
        abort(403)


@bp.route("/parent/child/<int:sid>/fees")
def parent_fees(sid):
    _my_child(sid)
    kids = my_children()
    child = next(k for k in kids if k["id"] == sid)
    charges, payments = ledger(sid)
    return render_template("fin/parent.html", child=child, kids=kids, charges=charges, payments=payments,
                           b=balances([sid])[sid], money=money, fees=student_fees(sid))


@bp.route("/parent/receipt/<int:pid>")
def parent_receipt(pid):
    p = q1("SELECT student_id FROM payments WHERE id=?", pid)
    _my_child(p["student_id"])
    return _receipt(pid)


def init_app(app):
    app.register_blueprint(bp)
    app.jinja_env.globals["fin_money"] = money
