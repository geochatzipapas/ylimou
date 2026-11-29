"""Δημιουργεί βάση demo με φανταστικά δεδομένα (φροντιστήριο, τμήματα, μαθητές, γονείς, βαθμούς, τεστ…).

Χρήση (από τον φάκελο της εφαρμογής):
    python tools/demo.py            # δημιουργεί τον φάκελο demo/
    YLIMOU_DATA=demo python app.py  # (Windows: set YLIMOU_DATA=demo  και μετά  python app.py)

Λογαριασμοί (κωδικός demo123): nikos (διαχειριστής/καθηγητής), anna (καθηγήτρια),
alexandra (μαθήτρια), g.eleni (γονέας).
"""
import json
import os
import random
import shutil
import sys
from datetime import date, datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "demo"))
if os.path.exists(os.path.join(DEMO, "ylimou.db")):
    if input(f"Υπάρχει ήδη βάση demo στο {DEMO}. Αντικατάσταση; [ν/Ο] ").strip().lower() not in ("ν", "n", "y", "ναι"):
        sys.exit(0)
    for f in os.listdir(DEMO):
        p = os.path.join(DEMO, f)
        shutil.rmtree(p) if os.path.isdir(p) else os.remove(p)
os.makedirs(DEMO, exist_ok=True)
os.environ.update(YLIMOU_DATA=DEMO, YLIMOU_DB=os.path.join(DEMO, "ylimou.db"), YLIMOU_NO_BACKUP="1", YLIMOU_NO_PUSH="1")
sys.path.insert(0, ROOT)
from werkzeug.security import generate_password_hash  # noqa: E402

from app import app  # noqa: E402
import ai  # noqa: E402
import auth  # noqa: E402
import db as D  # noqa: E402
import generator as gen  # noqa: E402
import quiz as Q  # noqa: E402

R = random.Random(2026)
TODAY = date.today()
YEAR = TODAY.year if TODAY.month >= 9 else TODAY.year - 1

STUDENTS = ["Αλεξάνδρα Μιχαηλίδου", "Άγγελος Κωνσταντίνου", "Βασιλική Παπαδάκη", "Γιώργος Σταματόπουλος",
            "Δανάη Νικολάου", "Ευάγγελος Ραφαηλίδης", "Ηλέκτρα Γεωργίου", "Θοδωρής Αντωνίου", "Ιφιγένεια Λαμπράκη",
            "Κωνσταντίνος Μαυρίδης", "Λυδία Χριστοδούλου", "Μάριος Οικονόμου", "Νεφέλη Σαρρή", "Παναγιώτης Δήμου"]
PARENT_FIRST = ["Ελένη", "Δημήτρης", "Μαρία", "Νίκος", "Σοφία", "Κώστας", "Αικατερίνη", "Γιάννης", "Χριστίνα",
                "Στέλιος", "Ευτυχία", "Θανάσης", "Βάσω", "Σπύρος"]


def fem(surname, first):
    """Επώνυμο γονέα με βάση το φύλο του γονέα (απλοποιημένο)."""
    female = first[-1] in "αη" or first in ("Βάσω",)
    if female:
        for a, b in (("ος", "ου"), ("ης", "η"), ("ας", "α")):
            if surname.endswith(a):
                return surname[:-2] + b
        return surname
    for a, b in (("ου", "ος"), ("ίδου", "ίδης"), ("άκη", "άκης"), ("αρρή", "αρρής")):
        if surname.endswith(a) and a != "ου":
            return surname[:-len(a)] + b
    if surname.endswith("ου") and surname not in ("Κωνσταντίνου", "Νικολάου", "Γεωργίου", "Αντωνίου", "Χριστοδούλου",
                                                  "Οικονόμου", "Δήμου"):
        return surname[:-2] + "ος"
    return surname


with app.app_context():
    c = D.get_db()
    S = {r["slug"]: r["id"] for r in c.execute("SELECT id, slug FROM subjects")}
    for k, v in {"school_name": "Φροντιστήριο «Γνώση»", "public_url": "https://ylimou.example.gr",
                 "school_address": "Ερμού 25, Αθήνα", "school_phone": "210 1234567", "school_email": "info@gnosi.example.gr",
                 "gemini_key": "demo", "ai_primary": "gemini", "require_consent": "1", "jitsi_mode": "public"}.items():
        c.execute("INSERT OR REPLACE INTO settings(key, value) VALUES (?,?)", (k, v))
    t1, _, _ = auth.create_user("teacher", "Νίκος Αλεξίου", "nikos", "demo123", "nikos@gnosi.example.gr", is_admin=1, must_change=0)
    t2, _, _ = auth.create_user("teacher", "Άννα Βλάχου", "anna", "demo123", "anna@gnosi.example.gr", must_change=0)
    c.execute("INSERT OR IGNORE INTO teacher_subjects(teacher_id, subject_id) VALUES (?,?)", (t1, S["pliroforiki"]))
    c.execute("INSERT OR IGNORE INTO teacher_subjects(teacher_id, subject_id) VALUES (?,?)", (t1, S["mathimatika"]))
    c.execute("INSERT OR IGNORE INTO teacher_subjects(teacher_id, subject_id) VALUES (?,?)", (t2, S["fysiki"]))

    classes = {}
    for key, subj, name, teacher, fee in (("pli", "pliroforiki", "Γ1 Πληροφορική", t1, 90),
                                          ("mat", "mathimatika", "Γ1 Μαθηματικά", t1, 90),
                                          ("fys", "fysiki", "Γ2 Θετική", t2, 85)):
        classes[key] = c.execute("INSERT INTO classes(subject_id, name, teacher_id, join_code, fee) VALUES (?,?,?,?,?)",
                                 (S[subj], name, teacher, f"GN{R.randint(1000, 9999)}", fee)).lastrowid

    skill, sids, pids = {}, [], {}
    for i, name in enumerate(STUDENTS):
        sid, _, _ = auth.create_user("student", name, password="demo123")
        c.execute("UPDATE users SET must_change=0, last_login=? WHERE id=?", (datetime.now().isoformat(), sid))
        sids.append(sid)
        skill[sid] = R.uniform(11, 19)
        surname = name.split()[1]
        pname = f"{PARENT_FIRST[i]} {fem(surname, PARENT_FIRST[i])}"
        pid, _, _ = auth.create_user("parent", pname, password="demo123", email=f"parent{i}@example.gr")
        c.execute("UPDATE users SET must_change=0 WHERE id=?", (pid,))
        c.execute("INSERT INTO parent_links(parent_id, student_id) VALUES (?,?)", (pid, sid))
        pids[sid] = pid
        enrol = ["pli", "mat"] if i < 10 else ["mat"]
        if i % 3 != 2:
            enrol.append("fys")
        for k in enrol:
            c.execute("INSERT INTO enrollments(class_id, student_id) VALUES (?,?)", (classes[k], sid))
        for uid in (sid, pid):
            c.execute("INSERT INTO consents(user_id, version, accepted, ip) VALUES (?,?,?,?)",
                      (uid, "1", f"{YEAR}-09-10T18:00:00", "127.0.0.1"))
    # η «πρωταγωνίστρια» των screenshots μαθητή/γονέα
    star, star_parent = sids[0], pids[sids[0]]
    c.execute("UPDATE users SET username='alexandra' WHERE id=?", (star,))
    c.execute("UPDATE users SET username='g.eleni' WHERE id=?", (star_parent,))
    skill[star] = 15.5

    def members(k):
        return [r[0] for r in c.execute("SELECT student_id FROM enrollments WHERE class_id=?", (classes[k],))]

    # ---- πρόγραμμα
    for k, slots in {"pli": [(0, "17:00", "18:30", "Αίθουσα 2"), (3, "17:00", "18:30", "Αίθουσα 2")],
                     "mat": [(1, "16:00", "17:30", "Αίθουσα 1"), (4, "16:00", "17:30", "Αίθουσα 1")],
                     "fys": [(2, "18:00", "19:30", "Εργαστήριο"), (5, "10:00", "11:30", "Εργαστήριο")]}.items():
        for wd, a, b, room in slots:
            c.execute("INSERT INTO schedule(class_id, weekday, start, end, room) VALUES (?,?,?,?,?)",
                      (classes[k], wd, a, b, room))
    # ---- μαθήματα & παρουσίες
    topics = {"pli": ["Αλγόριθμοι – εισαγωγή", "Δομή επιλογής", "Δομές επανάληψης", "ΟΣΟ…ΕΠΑΝΑΛΑΒΕ", "Πίνακες",
                      "Ταξινόμηση φυσαλίδας", "Δυαδική αναζήτηση", "Υποπρογράμματα"],
              "mat": ["Συναρτήσεις", "Όρια", "Συνέχεια", "Παράγωγοι", "Κανόνας de l'Hospital", "Μονοτονία"],
              "fys": ["Κρούσεις", "Ορμή", "Ταλαντώσεις", "Κύματα", "Doppler", "Στερεό σώμα"]}
    day = date(YEAR, 9, 15)
    while day < TODAY:
        for k, cid in classes.items():
            wds = [r[0] for r in c.execute("SELECT weekday FROM schedule WHERE class_id=?", (cid,))]
            if day.weekday() in wds:
                lid = c.execute("INSERT INTO lessons(class_id, date, hours, topic) VALUES (?,?,?,?)",
                                (cid, day.isoformat(), 1.5, R.choice(topics[k]))).lastrowid
                for sid in members(k):
                    roll = R.random()
                    st = "απών" if roll < 0.05 else "καθυστέρηση" if roll < 0.08 else "δικαιολογημένη" if roll < 0.1 else "παρών"
                    c.execute("INSERT INTO attendance(lesson_id, student_id, status, notified) VALUES (?,?,?,1)",
                              (lid, sid, st))
        day += timedelta(days=1)
    # ---- βαθμολόγιο
    plan = [("Διαγνωστικό τεστ", "τεστ", 20, 20), ("Διαγώνισμα Κεφ. 1–2", "διαγώνισμα", 100, 38),
            ("Προφορική εξέταση", "προφορικό", 20, 52), ("Τεστ επανάληψης", "τεστ", 20, 66)]
    for k, cid in classes.items():
        for title, kind, mx, off in plan:
            d = date(YEAR, 9, 20) + timedelta(days=off)
            if d >= TODAY:
                continue
            aid = c.execute("INSERT INTO assessments(class_id, title, kind, max_value, date) VALUES (?,?,?,?,?)",
                            (cid, title, kind, mx, d.isoformat())).lastrowid
            for sid in members(k):
                g20 = max(6, min(20, R.gauss(skill[sid] + off / 40, 1.6)))
                val = round(g20 / 20 * mx * 2) / 2
                c.execute("INSERT INTO grades(class_id, student_id, assessment_id, value) VALUES (?,?,?,?)",
                          (cid, sid, aid, val))
    # ---- μελλοντικά διαγωνίσματα (ημερολόγιο, με μία «φορτωμένη» εβδομάδα)
    nxt = TODAY + timedelta(days=7 - TODAY.weekday() + 7)
    for k, title, off in (("pli", "Διαγώνισμα Πινάκων", 0), ("mat", "Διαγώνισμα Παραγώγων", 1),
                          ("fys", "Διαγώνισμα Ταλαντώσεων", 3), ("pli", "Τεστ υποπρογραμμάτων", 9),
                          ("mat", "Τεστ ορίων", 15), ("fys", "Διαγώνισμα Κυμάτων", 22)):
        c.execute("INSERT INTO assessments(class_id, title, kind, max_value, date) VALUES (?,?,?,?,?)",
                  (classes[k], title, "τεστ" if title.startswith("Τεστ") else "διαγώνισμα", 100,
                   (nxt + timedelta(days=off)).isoformat()))
    a_id = c.execute("INSERT INTO assignments(class_id, title, description, due, max_grade) VALUES (?,?,?,?,?)",
                     (classes["pli"], "Ασκήσεις πινάκων σελ. 112", "Λύσε τις ασκήσεις 3, 5 και 8.",
                      (TODAY + timedelta(days=5)).isoformat(), 20)).lastrowid
    # ---- αξιολόγηση Α΄ τριμήνου
    comments = ["Πολύ καλή συμμετοχή και σταθερή πρόοδος.", "Καλή κατανόηση· χρειάζεται περισσότερη εξάσκηση στις ασκήσεις.",
                "Συνεπής και μεθοδική εργασία.", "Να δίνει μεγαλύτερη προσοχή στη διατύπωση των αλγορίθμων."]
    for k, cid in classes.items():
        for sid in members(k):
            b = int(round((skill[sid] - 9) / 2.2))
            vals = [max(2, min(5, b + R.choice((-1, 0, 0, 1)))) for _ in range(4)]
            c.execute("""INSERT INTO evaluations(class_id, student_id, period, participation, consistency,
                         understanding, progress, comment) VALUES (?,?,?,?,?,?,?,?)""",
                      (cid, sid, "Α΄ Τρίμηνο", *vals, R.choice(comments)))
    c.commit()

    # ---- ύλη Φυσικής (ενότητες)
    mat = c.execute("INSERT INTO materials(subject_id, filename) VALUES (?,?)", (S["fysiki"], "Φυσική Γ΄ – Σημειώσεις καθηγητή.docx")).lastrowid
    for o, (code, title) in enumerate((("1", "Κρούσεις και ορμή"), ("2", "Ενέργεια και μονάδες"), ("3", "Απλή αρμονική ταλάντωση"),
                                       ("4", "Κύματα"), ("5", "Στερεό σώμα"))):
        c.execute("INSERT INTO sections(subject_id, material_id, code, title, content, level, ord) VALUES (?,?,?,?,?,1,?)",
                  (S["fysiki"], mat, code, title, f"Θεωρία για {title}.", o))
    # ---- έγγραφα: διαγώνισμα Φυσικής με τύπους και νέους τύπους ερωτήσεων
    RAW = r'''{"themes": [
 {"name": "ΘΕΜΑ Α", "questions": [
  {"type": "mc", "text": "Η κινητική ενέργεια σώματος μάζας $m$ με ταχύτητα $v$ είναι:", "options": ["$mv$", "$\frac{1}{2}mv^2$", "$mv^2$", "$2mv$"], "answer": "β. $\frac{1}{2}mv^2$", "points": 5, "section": "1"},
  {"type": "tf", "text": "Στην πλαστική κρούση διατηρείται η κινητική ενέργεια του συστήματος.", "answer": "Λάθος. Διατηρείται μόνο η ορμή.", "points": 5, "section": "1"},
  {"type": "fill", "text": "Η μονάδα της ορμής στο S.I. είναι το [[kg·m/s|kgm/s]] και της δύναμης το [[Newton|N]].", "answer": "", "points": 5, "section": "1"},
  {"type": "match", "text": "Αντιστοίχισε κάθε μέγεθος με τη μονάδα του.", "pairs": [["Δύναμη", "N"], ["Ενέργεια", "J"], ["Ισχύς", "W"], ["Συχνότητα", "Hz"]], "extra": ["Pa"], "answer": "", "points": 10, "section": "2"}]},
 {"name": "ΘΕΜΑ Β", "questions": [
  {"type": "num", "text": "Σώμα μάζας $m=2\,kg$ κινείται με $v=3\,m/s$. Πόση είναι η κινητική του ενέργεια;", "value": 9, "tolerance": "1%", "unit": "J", "answer": "$$E_k=\frac{1}{2}mv^2=\frac{1}{2}\cdot 2\cdot 3^2=9\,J$$", "points": 15, "section": "2"},
  {"type": "num", "text": "Ταλαντωτής με $k=100\,N/m$ και $m=1\,kg$. Βρες την κυκλική συχνότητα $\omega$.", "value": 10, "tolerance": "1%", "unit": "rad/s", "answer": "$$\omega=\sqrt{\frac{k}{m}}=\sqrt{100}=10\,rad/s$$", "points": 15, "section": "3"}]},
 {"name": "ΘΕΜΑ Γ", "questions": [
  {"type": "exercise", "text": "Δύο σφαίρες $m_1=1\,kg$ και $m_2=3\,kg$ συγκρούονται μετωπικά και πλαστικά. Η $m_1$ κινείται με $v_1=8\,m/s$ και η $m_2$ είναι ακίνητη. Να βρεθούν η κοινή ταχύτητα και η απώλεια κινητικής ενέργειας.", "answer": "Από διατήρηση ορμής: $$m_1v_1=(m_1+m_2)V \\Rightarrow V=\frac{1\cdot 8}{4}=2\,m/s$$ Απώλεια: $$\Delta K=\frac{1}{2}m_1v_1^2-\frac{1}{2}(m_1+m_2)V^2=32-8=24\,J$$", "points": 45, "section": "1"}]}]}'''
    exam = gen._exam_from_json(ai.parse_json(RAW), {"difficulty": "μέτρια"})
    subj_f = dict(c.execute("SELECT * FROM subjects WHERE id=?", (S["fysiki"],)).fetchone())
    sett = D.get_settings()
    opts = {"title": "Διαγώνισμα Φυσικής – Κρούσεις & Ταλαντώσεις", "duration": "180"}
    md = gen.exam_to_md(exam, subj_f, sett, opts, class_name="Γ2 Θετική")
    amd = gen.answers_to_md(exam, subj_f, opts)
    doc_f = c.execute("""INSERT INTO documents(subject_id, class_id, kind, title, content, engine, data, created_by)
                         VALUES (?,?,?,?,?,?,?,?)""", (S["fysiki"], classes["fys"], "exam", opts["title"], md, "Gemini",
                                                       json.dumps(exam, ensure_ascii=False), t2)).lastrowid
    c.execute("""INSERT INTO documents(subject_id, class_id, kind, title, content, engine, created_by)
                 VALUES (?,?,?,?,?,?,?)""", (S["fysiki"], classes["fys"], "answers", "Λύσεις – " + opts["title"], amd,
                                             "Gemini", t2))
    for th in exam["themes"]:
        for q in th["questions"]:
            c.execute("INSERT INTO questions(subject_id, qtype, text, options, answer, points) VALUES (?,?,?,?,?,?)",
                      (S["fysiki"], q["type"], q["text"], "\n".join(q["options"]), q["answer"], q["points"]))
    notes = r"""## Ορμή και κρούσεις

**Ορμή** ενός σώματος λέγεται το διανυσματικό μέγεθος $\vec{p}=m\vec{v}$, με μονάδα στο S.I. το $kg\cdot m/s$.

### Αρχή διατήρησης της ορμής

Σε **μονωμένο σύστημα** η ολική ορμή διατηρείται:

$$\vec{p}_{\text{πριν}}=\vec{p}_{\text{μετά}} \;\Rightarrow\; m_1\vec{v}_1+m_2\vec{v}_2=m_1\vec{v}_1'+m_2\vec{v}_2'$$

### Είδη κρούσεων

| Κρούση | Ορμή | Κινητική ενέργεια |
|---|---|---|
| Ελαστική | διατηρείται | διατηρείται |
| Πλαστική | διατηρείται | **δεν** διατηρείται |

Στην **ελαστική κεντρική κρούση** με ακίνητο το δεύτερο σώμα:

$$v_1'=\frac{m_1-m_2}{m_1+m_2}\,v_1 \qquad v_2'=\frac{2m_1}{m_1+m_2}\,v_1$$

> 💡 Αν $m_1=m_2$, τα σώματα **ανταλλάσσουν ταχύτητες**.

## Απλή αρμονική ταλάντωση

- Απομάκρυνση: $x=A\,\eta\mu(\omega t+\varphi_0)$
- Περίοδος: $T=2\pi\sqrt{\frac{m}{D}}$
- Ενέργεια: $E=\frac{1}{2}DA^2$
"""
    c.execute("""INSERT INTO documents(subject_id, class_id, kind, title, content, engine, created_by)
                 VALUES (?,?,?,?,?,?,?)""", (S["fysiki"], classes["fys"], "notes", "Σημειώσεις: Ορμή, κρούσεις, ταλαντώσεις",
                                             notes, "Gemini", t2))
    # ---- online τεστ Φυσικής (δημοσιευμένο, με προσπάθειες)
    qs = Q.build_questions(exam, False)
    qz = c.execute("""INSERT INTO quizzes(class_id, title, instructions, questions, duration_min, show_results, published,
                      opens, closes) VALUES (?,?,?,?,?,?,?,?,?)""",
                   (classes["fys"], "Online τεστ: Κρούσεις & Ταλαντώσεις", "Καλή επιτυχία!",
                    json.dumps(qs, ensure_ascii=False), 45, "submit", 1,
                    (TODAY - timedelta(days=3)).isoformat() + "T15:00", (TODAY + timedelta(days=2)).isoformat() + "T22:00")).lastrowid
    aid = c.execute("INSERT INTO assessments(class_id, title, kind, max_value, date) VALUES (?,?,?,?,?)",
                    (classes["fys"], "Online τεστ: Κρούσεις & Ταλαντώσεις", "τεστ", Q.total_points(qs),
                     (TODAY - timedelta(days=1)).isoformat())).lastrowid
    c.execute("UPDATE quizzes SET assessment_id=? WHERE id=?", (aid, qz))
    import qtypes
    quiz_row = c.execute("SELECT * FROM quizzes WHERE id=?", (qz,)).fetchone()
    for sid in members("fys"):
        good = (skill[sid] - 8) / 12 if sid != star else 0.55
        ans = {}
        for q in qs:
            ok = R.random() < good
            if q["type"] == "tf":
                ans[q["label"]] = q["key"] if ok else ("Σ" if q["key"] == "Λ" else "Λ")
            elif q["type"] == "mc":
                ans[q["label"]] = str(q["key"] if ok else (q["key"] + 1) % 4)
            elif q["type"] == "fill":
                ans[q["label"]] = [b[0] if R.random() < good else "—" for b in qtypes.blanks(q["text"])]
            elif q["type"] == "match":
                key = qtypes.match_key(q)
                ans[q["label"]] = [str(k if R.random() < good + .1 else (k + 1) % 5) for k in key]
            elif q["type"] == "num":
                v = qtypes.num_spec(q)[0]
                ans[q["label"]] = str(v if ok else v * 1.5).replace(".", ",")
            else:
                ans[q["label"]] = "Από τη διατήρηση της ορμής V = 2 m/s, απώλεια 24 J."
        at = c.execute("""INSERT INTO quiz_attempts(quiz_id, student_id, started, submitted, answers, status)
                          VALUES (?,?,?,?,?, 'submitted')""",
                       (qz, sid, (TODAY - timedelta(days=1)).isoformat() + "T18:05:00",
                        (TODAY - timedelta(days=1)).isoformat() + "T18:41:00", json.dumps(ans, ensure_ascii=False))).lastrowid
        res, score, pending = Q.grade_attempt(quiz_row, c.execute("SELECT * FROM quiz_attempts WHERE id=?", (at,)).fetchone())
        if R.random() < 0.7:     # ο καθηγητής διόρθωσε και το Γ1
            res["Γ1"]["manual"] = round(R.uniform(25, 45))
            score = round(score + res["Γ1"]["manual"], 1)
            status = "graded"
            c.execute("INSERT INTO grades(class_id, student_id, assessment_id, value) VALUES (?,?,?,?)",
                      (classes["fys"], sid, aid, score))
        else:
            status = "submitted"
        c.execute("UPDATE quiz_attempts SET results=?, score=?, status=? WHERE id=?",
                  (json.dumps(res, ensure_ascii=False), score, status, at))
    # ---- online τεστ Πληροφορικής με ερώτηση ΓΛΩΣΣΑΣ (αυτόματος έλεγχος)
    pex = {"themes": [
        {"name": "ΘΕΜΑ Α", "questions": [
            {"type": "tf", "text": "Η εντολή ΟΣΟ…ΕΠΑΝΑΛΑΒΕ μπορεί να μην εκτελεστεί καμία φορά.", "answer": "Σωστό", "points": 10},
            {"type": "mc", "text": "Ποιος τελεστής δίνει το υπόλοιπο της ακέραιας διαίρεσης;", "options": ["DIV", "MOD", "/", "^"],
             "answer": "β", "points": 10}]},
        {"name": "ΘΕΜΑ Β", "questions": [
            {"type": "exercise", "text": "Γράψε πρόγραμμα που διαβάζει θετικούς αριθμούς μέχρι να δοθεί το 0 και εμφανίζει το άθροισμα και τον μεγαλύτερο.",
             "answer": "```\nΠΡΟΓΡΑΜΜΑ Μέγιστος\nΜΕΤΑΒΛΗΤΕΣ\n  ΠΡΑΓΜΑΤΙΚΕΣ: x, Σ, max\nΑΡΧΗ\n  Σ <- 0\n  max <- 0\n  ΔΙΑΒΑΣΕ x\n  ΟΣΟ x <> 0 ΕΠΑΝΑΛΑΒΕ\n    Σ <- Σ + x\n    ΑΝ x > max ΤΟΤΕ\n      max <- x\n    ΤΕΛΟΣ_ΑΝ\n    ΔΙΑΒΑΣΕ x\n  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ\n  ΓΡΑΨΕ Σ, max\nΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ\n```",
             "points": 80}]}]}
    pqs = Q.build_questions(pex, True)
    for q in pqs:
        if q.get("code"):
            q["tests"] = [{"input": "5 3 8 0"}, {"input": "7 0"}, {"input": "2.5 9 1 0"}]
            Q.compute_expected(q)
    c.execute("""INSERT INTO quizzes(class_id, title, questions, duration_min, show_results, published, opens, closes)
                 VALUES (?,?,?,?,?,?,?,?)""", (classes["pli"], "Τεστ: Δομές επανάληψης", json.dumps(pqs, ensure_ascii=False),
                                              40, "submit", 1, (TODAY - timedelta(days=1)).isoformat() + "T08:00",
                                              (TODAY + timedelta(days=4)).isoformat() + "T22:00"))
    # ---- πρόγραμμα ΓΛΩΣΣΑΣ αποθηκευμένο
    c.execute("INSERT INTO glossa_programs(title, code, user_id) VALUES (?,?,?)",
              ("Μέγιστος & άθροισμα", pqs[2]["answer"].strip("`\n"), t1))
    # ---- ανακοινώσεις, μηνύματα
    c.execute("INSERT INTO announcements(class_id, author_id, title, body, audience, pinned, created) VALUES (?,?,?,?,?,?,?)",
              (classes["pli"], t1, "Επαναληπτικό μάθημα το Σάββατο", "Το Σάββατο 10:00–12:00 επαναληπτικό στους **πίνακες**. Φέρτε το τετράδιο ασκήσεων.",
               "all", 1, datetime.now().isoformat(timespec="seconds")))
    c.execute("INSERT INTO announcements(class_id, author_id, title, body, audience, pinned, created) VALUES (?,?,?,?,?,?,?)",
              (classes["fys"], t2, "Νέες σημειώσεις", "Ανέβηκαν σημειώσεις για ορμή και ταλαντώσεις στο Υλικό.", "students", 0,
               (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")))
    th = c.execute("INSERT INTO threads(teacher_id, parent_id, student_id, subject, updated) VALUES (?,?,?,?,?)",
                   (t1, star_parent, star, "Πρόοδος στην Πληροφορική", datetime.now().isoformat(timespec="seconds"))).lastrowid
    for who, body, mins in ((star_parent, "Καλησπέρα κύριε Αλεξίου, πώς τα πάει η Αλεξάνδρα στους αλγορίθμους;", 300),
                            (t1, "Καλησπέρα! Πολύ καλά: στο τελευταίο τεστ πήρε 18. Θα της πρότεινα λίγη ακόμα εξάσκηση στους πίνακες — μπορεί να κάνει εξάσκηση από τα λάθη της μέσα από την εφαρμογή.", 120),
                            (star_parent, "Ευχαριστώ πολύ, θα το δούμε μαζί!", 30)):
        c.execute("INSERT INTO messages(thread_id, sender_id, body, created, read) VALUES (?,?,?,?,1)",
                  (th, who, body, (datetime.now() - timedelta(minutes=mins)).isoformat(timespec="seconds")))
    # ---- οικονομικά: Σεπτέμβριος–Νοέμβριος
    MONTHS = ["Σεπτέμβριος", "Οκτώβριος", "Νοέμβριος", "Δεκέμβριος"]
    rno = 0
    for mi, m in enumerate((9, 10, 11)):
        period = f"{YEAR}-{m:02d}"
        if period > TODAY.strftime("%Y-%m"):
            break
        for k, cid in classes.items():
            fee = c.execute("SELECT fee FROM classes WHERE id=?", (cid,)).fetchone()[0]
            for sid in members(k):
                c.execute("""INSERT INTO charges(student_id, class_id, period, title, amount, due) VALUES (?,?,?,?,?,?)""",
                          (sid, cid, period, f"Δίδακτρα {MONTHS[mi]} {YEAR} – " + c.execute("SELECT name FROM classes WHERE id=?", (cid,)).fetchone()[0], fee, f"{period}-10"))
    for sid in sids:
        total = c.execute("SELECT SUM(amount) FROM charges WHERE student_id=?", (sid,)).fetchone()[0] or 0
        months_paid = 3 if R.random() < 0.7 else 2
        per_month = total / 3
        for mi in range(months_paid):
            rno += 1
            c.execute("""INSERT INTO payments(student_id, amount, paid_on, method, note, receipt_no, created_by)
                         VALUES (?,?,?,?,?,?,?)""", (sid, round(per_month, 2), f"{YEAR}-{9 + mi:02d}-{R.randint(3, 12):02d}",
                                                    R.choice(["μετρητά", "κάρτα", "IRIS", "τραπεζική κατάθεση"]),
                                                    MONTHS[mi], rno, t1))
    # ---- βιντεοκλήσεις
    import meet
    tomorrow = TODAY + timedelta(days=1)
    for kind, cid, title, when, dur, par, stu in (
            ("lesson", classes["pli"], "Online επανάληψη: Πίνακες", f"{tomorrow}T18:00", 90, None, None),
            ("parents", classes["pli"], "Ενημέρωση γονέων – Α΄ τρίμηνο", f"{TODAY + timedelta(days=3)}T20:00", 45, None, None),
            ("parent", classes["pli"], "Συνάντηση για Αλεξάνδρα Μιχαηλίδου", f"{TODAY + timedelta(days=2)}T19:30", 20, star_parent, star)):
        c.execute("""INSERT INTO meetings(kind, class_id, parent_id, student_id, title, room, starts, duration, created_by)
                     VALUES (?,?,?,?,?,?,?,?,?)""", (kind, cid, par, stu, title, meet.new_room(), when, dur, t1))
    past = c.execute("""INSERT INTO meetings(kind, class_id, title, room, starts, duration, created_by, started_at, ended_at)
                        VALUES ('lesson',?,?,?,?,?,?,?,?)""",
                     (classes["mat"], "Online μάθημα: Παράγωγοι", meet.new_room(), f"{TODAY - timedelta(days=4)}T17:00", 60, t1,
                      f"{TODAY - timedelta(days=4)}T17:00:00", f"{TODAY - timedelta(days=4)}T18:02:00")).lastrowid
    for sid in members("mat")[:9]:
        c.execute("INSERT INTO meeting_joins(meeting_id, user_id, joined, left_at) VALUES (?,?,?,?)",
                  (past, sid, f"{TODAY - timedelta(days=4)}T17:0{R.randint(0, 9)}:00", f"{TODAY - timedelta(days=4)}T18:01:00"))
    # ---- έλεγχος προόδου Α΄ τριμήνου (δημοσιευμένος για την «πρωταγωνίστρια»)
    c.execute("""INSERT INTO reports(student_id, label, start, end, general, published, created_by) VALUES (?,?,?,?,?,?,?)""",
              (star, f"Α΄ Τρίμηνο {YEAR}-{str(YEAR + 1)[2:]}", f"{YEAR}-09-01", f"{YEAR}-11-30",
               "Πολύ καλό τρίμηνο με σταθερή παρουσία και ανοδική πορεία, ιδιαίτερα στην Πληροφορική. Στα Μαθηματικά "
               "χρειάζεται περισσότερη εξάσκηση σε ασκήσεις παραγώγων. Προτείνουμε 2–3 εξασκήσεις την εβδομάδα μέσα από την εφαρμογή.",
               TODAY.isoformat(), t1))
    # ---- εξάσκηση της «πρωταγωνίστριας» (ιστορικό, στη Φυσική)
    auto = [q for q in qs if q["type"] in ("tf", "mc", "fill", "match", "num")]
    for i, sc in enumerate((3, 4, 5, 5)):
        pq = c.execute("""INSERT INTO quizzes(class_id, title, questions, show_results, published, owner_id, created)
                          VALUES (?,?,?,?,1,?,?)""", (classes["fys"], f"Εξάσκηση {(TODAY - timedelta(days=10 - 3 * i)):%d/%m} · 3, 1",
                                                      json.dumps(auto, ensure_ascii=False), "submit", star,
                                                      (TODAY - timedelta(days=10 - 3 * i)).isoformat() + " 19:00:00")).lastrowid
        c.execute("""INSERT INTO quiz_attempts(quiz_id, student_id, started, submitted, answers, results, score, status)
                     VALUES (?,?,?,?, '{}', '{}', ?, 'graded')""", (pq, star, TODAY.isoformat(), TODAY.isoformat(), sc))
    # ---- έντυπο τεστ θεωρίας (για το φύλλο απαντήσεων)
    theory = []
    tf_txt = ["Η ΓΛΩΣΣΑ είναι γλώσσα υψηλού επιπέδου.", "Ο βρόχος ΟΣΟ εκτελείται τουλάχιστον μία φορά.",
              "Η δυαδική αναζήτηση απαιτεί ταξινομημένο πίνακα.", "Μια συνάρτηση επιστρέφει πάντα μία τιμή.",
              "Η ΜΕΧΡΙΣ_ΟΤΟΥ ελέγχει τη συνθήκη στην αρχή.", "Ο πίνακας είναι στατική δομή δεδομένων.",
              "Η ταξινόμηση φυσαλίδας είναι η ταχύτερη μέθοδος.", "Οι παράμετροι μιας διαδικασίας είναι προαιρετικές."]
    for i, t in enumerate(tf_txt):
        theory.append({"type": "tf", "text": t, "answer": "Σωστό" if i % 3 != 1 else "Λάθος", "points": 3, "section": ""})
    for i in range(10):
        theory.append({"type": "mc", "text": f"Ερώτηση πολλαπλής επιλογής {i + 1}", "options": ["α", "β", "γ", "δ"],
                       "answer": "αβγδ"[i % 4], "points": 4, "section": ""})
    tq = Q.build_questions({"themes": [{"name": "ΘΕΜΑ Α", "questions": theory}]}, False)
    c.execute("INSERT INTO quizzes(class_id, title, questions, show_results) VALUES (?,?,?,?)",
              (classes["pli"], "Τεστ θεωρίας – Κεφ. 2 (έντυπο)", json.dumps(tq, ensure_ascii=False), "submit"))
    c.execute("""INSERT INTO documents(subject_id, class_id, kind, title, content, engine, created_by) VALUES (?,?,?,?,?,?,?)""",
              (S["pliroforiki"], classes["pli"], "notes", "Σημειώσεις: Δομές επανάληψης",
               "## Δομές επανάληψης\n\n- ΟΣΟ…ΕΠΑΝΑΛΑΒΕ\n- ΜΕΧΡΙΣ_ΟΤΟΥ\n- ΓΙΑ…ΑΠΟ…ΜΕΧΡΙ", "Gemini", t1))
    c.commit()
    print(f"Έτοιμο: {DEMO}\nΞεκίνα με YLIMOU_DATA={DEMO} και σύνδεση ως nikos / demo123.")
