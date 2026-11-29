"""Παραγωγή σημειώσεων, ύλης διαγωνίσματος, διαγωνισμάτων και λύσεων."""
import copy
import random
import re
from datetime import date

import ai
import catalog
import qtypes

QTYPES = {
    "tf": "Σωστό / Λάθος",
    "mc": "Πολλαπλής επιλογής",
    "fill": "Συμπλήρωση κενών",
    "match": "Αντιστοίχιση",
    "num": "Αριθμητική απάντηση",
    "short": "Σύντομης απάντησης",
    "open": "Ανάπτυξης",
    "exercise": "Άσκηση / Πρόβλημα",
}

STRUCTURES = {
    "panellinies": ("Πανελλαδικών (δομή του μαθήματος)",
                    "4 θέματα (ΘΕΜΑ Α, Β, Γ, Δ), σύνολο 100 μονάδες. Α: θεωρία (Σωστό/Λάθος, πολλαπλής "
                    "επιλογής, ορισμοί). Β: κατανόηση και σύντομη ανάπτυξη. Γ: εφαρμογή/άσκηση. "
                    "Δ: σύνθετο πρόβλημα που συνδυάζει έννοιες."),
    "test": ("Σύντομο τεστ (2 θέματα)",
             "2 θέματα (ΘΕΜΑ Α θεωρία, ΘΕΜΑ Β εφαρμογή), σύνολο 100 μονάδες, για 15-30 λεπτά."),
    "theory": ("Μόνο θεωρία (3 θέματα)",
               "3 θέματα μόνο θεωρίας (Σωστό/Λάθος, πολλαπλής επιλογής, ορισμοί, ανάπτυξης), σύνολο 100 μονάδες."),
}

NOTE_STYLES = {
    "brief": ("Συνοπτικές σημειώσεις",
              "συνοπτικές σημειώσεις: για κάθε ενότητα τις βασικές έννοιες σε κουκκίδες, τους ορισμούς "
              "με **έντονα** τους όρους, και ό,τι πρέπει οπωσδήποτε να θυμάται ο μαθητής."),
    "detailed": ("Αναλυτικές σημειώσεις",
                 "αναλυτικές σημειώσεις: επεξήγηση κάθε έννοιας με απλά λόγια, παραδείγματα από την ύλη, "
                 "και στο τέλος κάθε ενότητας ένα πλαίσιο «Να θυμάσαι»."),
    "review": ("Φύλλο επανάληψης",
               "φύλλο επανάληψης 1-2 σελίδων: ορισμοί, κανόνες/τύποι, συχνά λάθη μαθητών, και στο τέλος "
               "8-10 ερωτήσεις αυτοαξιολόγησης με σύντομες απαντήσεις."),
}

GREEK_LETTERS = "αβγδεζηθ"

MATH_HINT = ("Μαθηματικοί, φυσικοί και χημικοί τύποι (όπου υπάρχουν) γράφονται σε LaTeX: μέσα στο κείμενο με $...$ "
             "(π.χ. $\\frac{1}{2}mv^2$, $x^2$, $\\sqrt{\\Delta}$), μεγάλοι τύποι σε δική τους γραμμή με $$...$$, χημικοί τύποι "
             "και αντιδράσεις με $\\ce{...}$ (π.χ. $\\ce{H2SO4}$, $\\ce{2H2 + O2 -> 2H2O}$). Μη χρησιμοποιείς το $ για "
             "νόμισμα· γράψε € ή «ευρώ». Ο κώδικας προγραμμάτων ΔΕΝ γράφεται σε LaTeX.")

QTYPE_SPEC = """Τύποι ερωτήσεων (πεδίο "type"):
- "tf": Σωστό/Λάθος. "answer": "Σωστό" ή "Λάθος" και αιτιολόγηση.
- "mc": πολλαπλής επιλογής. "options": 4 επιλογές χωρίς γράμμα, "answer": το γράμμα (α, β, γ, δ) και η επιλογή.
- "fill": συμπλήρωση κενών. Στο "text" κάθε κενό γράφεται ως [[σωστή απάντηση]] (εναλλακτικές με |, π.χ.
  [[DIV|div]]). 2-6 κενά, με απαντήσεις 1-3 λέξεων ή αριθμούς.
- "match": αντιστοίχιση. "pairs": [["στοιχείο στήλης Α", "αντίστοιχο στήλης Β"], ...] (4-6 ζεύγη, σωστή
  αντιστοίχιση), προαιρετικά "extra": ["1-2 στοιχεία της στήλης Β που περισσεύουν"].
- "num": πρόβλημα με ΕΝΑ τελικό αριθμητικό αποτέλεσμα. "value": ο αριθμός (π.χ. 12.5), "tolerance": αποδεκτή
  απόκλιση (π.χ. "1%" ή "0.01"), "unit": μονάδα μέτρησης ή "", "answer": πλήρης λύση βήμα-βήμα.
- "short", "open", "exercise": σύντομη απάντηση, ανάπτυξη, άσκηση/πρόβλημα με πλήρη λύση στο "answer".
Σε μαθήματα με ασκήσεις (Μαθηματικά, Φυσική, Χημεία, Οικονομία) προτίμησε "num" όταν το ζητούμενο είναι ένας
αριθμός. Χρησιμοποίησε "match" και "fill" όπου ταιριάζουν στο θέμα θεωρίας."""


# ------------------------------------------------------------------ βοηθητικά
def section_label(s):
    return f"{s['code']} {s['title']}".strip()


def build_material(sections, max_chars):
    parts, total = [], 0
    per = max(800, max_chars // max(1, len(sections)))
    for s in sections:
        body = s["content"]
        if total + len(body) > max_chars:
            body = body[:per] + " […]"
        src = s.get("source") if hasattr(s, "get") else None
        parts.append(f"### {section_label(s)}" + (f"  [πηγή: {src}]" if src else "") + f"\n{body}")
        total += len(body)
    return "\n\n".join(parts)


def group_sections(sections, max_chars):
    groups, cur, size = [], [], 0
    for s in sections:
        l = len(s["content"])
        if cur and size + l > max_chars:
            groups.append(cur)
            cur, size = [], 0
        cur.append(s)
        size += l
    if cur:
        groups.append(cur)
    return groups


def _engine(settings, used):
    return ", ".join(dict.fromkeys(ai.model_label(settings, p) for p in used))


def _ensure_ai(settings, prefer):
    if not ai.chain(settings, prefer):
        raise ai.AIError("Δεν έχει ρυθμιστεί AI. Βάλε κλειδί Gemini ή Grok στις Ρυθμίσεις.")


# ------------------------------------------------------------------ σημειώσεις
def gen_notes(settings, subject, sections, style="brief", extra="", prefer=None):
    _ensure_ai(settings, prefer)
    label, instr = NOTE_STYLES.get(style, NOTE_STYLES["brief"])
    title = f"{label} – {subject['name']}"
    max_chars = int(settings.get("max_chars") or 60000)
    out, used = [f"# {title}"], []
    for grp in group_sections(sections, max_chars):
        prompt = (f"Μάθημα: {subject['name']} {subject['grade'] or ''}\n"
                  f"Γράψε {instr}\n"
                  f"{catalog.notes_hint(subject['slug'])}\n"
                  "Δομή: μία επικεφαλίδα ## για κάθε ενότητα (με τον κωδικό της), ### για υποενότητες. "
                  "Μορφή: Markdown (#, ##, ###, -, 1., **έντονα**, πίνακες με |, ``` για κώδικα). "
                  "Μην βάλεις τίτλο εγγράφου ούτε εισαγωγικά σχόλια.\n"
                  f"{MATH_HINT}\n"
                  f"{('Επιπλέον οδηγίες καθηγητή: ' + extra) if extra else ''}\n\n"
                  f"ΥΛΗ:\n{build_material(grp, max_chars)}")
        text, p = ai.ask(settings, prompt, prefer=prefer)
        out.append(_strip_fences(text))
        used.append(p)
    return "\n\n".join(out), _engine(settings, used)


def _strip_fences(text):
    """Αφαιρεί περιτύλιγμα ```markdown ... ``` που βάζουν μερικά μοντέλα."""
    t = text.strip()
    m = re.match(r"^```(?:markdown|md)?\s*\n(.*)\n```$", t, re.S)
    return m.group(1).strip() if m else t


# ------------------------------------------------------------------ ύλη διαγωνίσματος
def gen_syllabus(settings, subject, sections, class_name="", exam_date="", extra="", prefer=None):
    _ensure_ai(settings, prefer)
    lines = [f"# Ύλη διαγωνίσματος – {subject['name']}"]
    meta = []
    if subject["grade"]:
        meta.append(f"**Τάξη:** {subject['grade']}")
    if class_name:
        meta.append(f"**Τμήμα:** {class_name}")
    if exam_date:
        meta.append(f"**Ημερομηνία:** {exam_date}")
    if meta:
        lines.append(" · ".join(meta))
    # Η λίστα ενοτήτων γράφεται πάντα από την εφαρμογή, ώστε να είναι ακριβής
    lines.append("## Εξεταστέα ύλη")
    for s in sections:
        indent = "  " * (max(1, s["level"]) - 1)
        lines.append(f"{indent}- **{s['code']}** {s['title']}" if s["code"] else f"{indent}- {s['title']}")

    max_chars = int(settings.get("max_chars") or 60000)
    profile = catalog.exam_profile(subject["slug"]) or STRUCTURES["panellinies"][1]
    prompt = f"""Μάθημα: {subject['name']} {subject['grade'] or ''}
Γράψε ανακοίνωση ύλης διαγωνίσματος για μαθητές και γονείς, με βάση την ύλη που ακολουθεί.
Η λίστα των ενοτήτων υπάρχει ήδη, οπότε ΜΗΝ την ξαναγράψεις. Γράψε ΜΟΝΟ τα εξής, σε Markdown:
## Τι περιλαμβάνει κάθε ενότητα
Για κάθε ενότητα: ### με κωδικό και τίτλο, και 2-4 κουκκίδες με τις βασικές έννοιες, τους ορισμούς,
τις αποδείξεις ή τα είδη ασκήσεων που πρέπει να ξέρει ο μαθητής.
## Μορφή του διαγωνίσματος
Σύντομα, με βάση αυτή τη δομή: {profile}
## Συμβουλές μελέτης
3-5 πρακτικές συμβουλές για αυτή την ύλη (π.χ. τι να προσέξουν, συνηθισμένα λάθη).
Ύφος φιλικό αλλά σοβαρό. Χωρίς τίτλο εγγράφου και χωρίς χαιρετισμούς.
{MATH_HINT}
{('Οδηγίες καθηγητή: ' + extra) if extra else ''}

ΥΛΗ:
{build_material(sections, max_chars)}"""
    text, p = ai.ask(settings, prompt, prefer=prefer)
    lines.append(_strip_fences(text))
    lines.append(f"*{settings.get('school_name') or ''}*")
    return "\n\n".join(lines), _engine(settings, [p])


# ------------------------------------------------------------------ πραγματικά θέματα εξετάσεων
def _norm_words(text):
    import glossa
    return {w for w in re.findall(r"\w{5,}", glossa.norm(text))}


STOP = {"ΑΣΚΗΣΕΙΣ", "ΑΣΚΗΣΗ", "ΕΡΩΤΗΣΕΙΣ", "ΘΕΩΡΙΑ", "ΠΑΡΑΔΕΙΓΜΑΤΑ", "ΕΠΙΠΛΕΟΝ", "ΣΥΜΒΟΥΛΕΣ", "ΥΠΟΔΕΙΞΕΙΣ",
        "ΔΡΑΣΤΗΡΙΟΤΗΤΕΣ", "ΑΠΟΤΕΛΕΣΜΑΤΑ", "ΠΡΟΣΔΟΚΩΜΕΝΑ", "ΑΥΤΟΑΞΙΟΛΟΓΗΣΗΣ", "ΚΕΦΑΛΑΙΟ", "ΣΥΝΟΠΤΙΚΗ",
        "ΕΝΟΤΗΤΑ", "ΜΕΡΟΣ", "ΕΠΙΠΕΔΟ", "ΒΑΣΙΚΕΣ", "ΕΝΝΟΙΕΣ"}


def pick_past(sections, past, n=2, min_year=None):
    """Διαλέγει τα πιο σχετικά (και πρόσφατα) θέματα εξετάσεων για τις επιλεγμένες ενότητες.
    past: [{"year", "title", "content"}]"""
    terms = set()
    for s in sections:
        terms |= _norm_words(s["title"])
    terms -= STOP
    scored = []
    for p in past:
        try:
            y = int(p["year"] or 0)
        except ValueError:
            y = 0
        if min_year and y and y < min_year:
            continue
        words = _norm_words(p["content"])
        scored.append((len(terms & words), y, p))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [p for _, _, p in scored[:n]]


def _past_block(exams, per=7000):
    return "\n\n".join(f"=== {p['title']} ===\n{p['content'][:per]}" for p in exams)


def gen_exam_from_past(settings, subject, sections, opts, past, prefer=None):
    """Διαγώνισμα αποκλειστικά με πραγματικά θέματα εξετάσεων που καλύπτονται από την επιλεγμένη ύλη."""
    _ensure_ai(settings, prefer)
    chosen = pick_past(sections, past, n=8)
    if not chosen:
        raise ai.AIError("Δεν υπάρχουν θέματα εξετάσεων γι' αυτό το μάθημα.")
    structure = STRUCTURES.get(opts.get("structure"), STRUCTURES["panellinies"])
    profile = catalog.exam_profile(subject["slug"])
    if opts.get("structure", "panellinies") == "panellinies" and profile:
        structure = (structure[0], profile)
    titles = "\n".join(f"- {section_label(s)}" for s in sections)
    prompt = f"""Μάθημα: {subject['name']}
Σύνθεσε διαγώνισμα με δομή: {structure[1]}
ΧΡΗΣΙΜΟΠΟΙΗΣΕ ΜΟΝΟ ΑΥΤΟΥΣΙΑ θέματα/ερωτήματα από τα πραγματικά θέματα εξετάσεων που ακολουθούν, και ΜΟΝΟ όσα
καλύπτονται από την επιλεγμένη ύλη. Μπορείς να προσαρμόσεις την αρίθμηση και τις μονάδες ώστε να αθροίζουν 100.
Στο τέλος κάθε εκφώνησης γράψε την πηγή σε παρένθεση, π.χ. «(Πανελλαδικές 2019)».
Δώσε πλήρη, σωστή λύση για κάθε ερώτημα (για προγράμματα: πλήρης κώδικας μέσα σε ```).
Δυσκολία: {opts.get('difficulty', 'μέτρια')}.
{('Οδηγίες καθηγητή: ' + opts['extra']) if opts.get('extra') else ''}

{MATH_HINT}
{QTYPE_SPEC}

Επιστρέφεις ΜΟΝΟ JSON:
{{"themes": [{{"name": "ΘΕΜΑ Α", "instructions": "", "questions": [{{"type": "tf|mc|fill|match|num|short|open|exercise",
  "text": "εκφώνηση (πηγή)", "options": [], "answer": "πλήρης λύση", "points": 5, "section": "κωδικός ενότητας"}}]}}]}}

ΕΠΙΛΕΓΜΕΝΗ ΥΛΗ (ενότητες):
{titles}

ΠΡΑΓΜΑΤΙΚΑ ΘΕΜΑΤΑ ΕΞΕΤΑΣΕΩΝ:
{_past_block(chosen, 6000)}"""

    def parse(text):
        exam = _exam_from_json(ai.parse_json(text), opts)
        if not exam["themes"]:
            raise ValueError("δεν περιείχε ερωτήσεις")
        return exam

    exam, p = ai.ask(settings, prompt, want_json=True, prefer=prefer, parse=parse)
    _fix_points(exam)
    return exam, p


# ------------------------------------------------------------------ διαγωνίσματα
def gen_exam(settings, subject, sections, opts, avoid=(), prefer=None, past=None):
    _ensure_ai(settings, prefer)
    structure = STRUCTURES.get(opts.get("structure"), STRUCTURES["panellinies"])
    profile = catalog.exam_profile(subject["slug"])
    if opts.get("structure", "panellinies") == "panellinies" and profile:
        structure = (structure[0], profile)
    max_chars = int(settings.get("max_chars") or 60000)
    style = ""
    if past:
        refs = pick_past(sections, past, n=2, min_year=2016)
        if refs:
            style = ("\nΠΡΟΤΥΠΑ: πραγματικά θέματα Πανελλαδικών. Ακολούθησε το ύφος, τη διατύπωση, τη βαθμολόγηση "
                     "και τη δυσκολία τους, αλλά ΜΗΝ αντιγράψεις ερωτήσεις.\n" + _past_block(refs) + "\n")
    avoid_txt = ""
    if avoid:
        avoid_txt = ("Μην επαναλάβεις αυτές τις ερωτήσεις που έχουν ήδη δοθεί:\n"
                     + "\n".join(f"- {a[:160]}" for a in list(avoid)[:40]) + "\n")
    prompt = f"""Μάθημα: {subject['name']} {subject['grade'] or ''}
Φτιάξε διαγώνισμα με δομή: {structure[1]}
Δυσκολία: {opts.get('difficulty', 'μέτρια')}. Διάρκεια: {opts.get('duration', '')} λεπτά.
Αν το μάθημα έχει ασκήσεις (μαθηματικά, φυσική, χημεία, οικονομία, προγραμματισμός/ΓΛΩΣΣΑ), δώσε πλήρη λύση
βήμα-βήμα. Κώδικας γράφεται μέσα σε ``` στο text ή στο answer.
{('Οδηγίες καθηγητή: ' + opts['extra']) if opts.get('extra') else ''}
{avoid_txt}
{MATH_HINT}
{QTYPE_SPEC}

Επέστρεψε ΜΟΝΟ JSON με τη μορφή:
{{"themes": [{{"name": "ΘΕΜΑ Α", "instructions": "οδηγία για όλο το θέμα",
  "questions": [{{"type": "tf|mc|fill|match|num|short|open|exercise", "text": "εκφώνηση",
     "options": ["μόνο για mc"], "pairs": [["μόνο", "για match"]], "value": "μόνο για num",
     "answer": "πλήρης σωστή απάντηση/λύση", "points": 5, "section": "κωδικός ενότητας από την ύλη"}}]}}]}}
Οι μονάδες όλων των ερωτήσεων να αθροίζουν 100.
{style}
ΥΛΗ:
{build_material(sections, max_chars)}"""

    def parse(text):
        exam = _exam_from_json(ai.parse_json(text), opts)
        if not exam["themes"]:
            raise ValueError("δεν περιείχε ερωτήσεις")
        return exam

    exam, p = ai.ask(settings, prompt, want_json=True, prefer=prefer, parse=parse)
    _fix_points(exam)
    return exam, p


def _exam_from_json(data, opts):
    exam = {"themes": []}
    for th in data.get("themes", []) if isinstance(data, dict) else []:
        qs = []
        for q in th.get("questions", []):
            if not isinstance(q, dict) or not q.get("text"):
                continue
            try:
                pts = int(float(q.get("points") or 0))
            except (TypeError, ValueError):
                pts = 0
            qtype = q.get("type") if q.get("type") in QTYPES else "short"
            item = {
                "type": qtype,
                "text": str(q.get("text")).strip(),
                "options": [str(o) for o in (q.get("options") or [])] if qtype == "mc" else [],
                "answer": str(q.get("answer") or "").strip(),
                "points": pts,
                "section": str(q.get("section") or ""),
                "difficulty": opts.get("difficulty", "μέτρια"),
            }
            qs.append(qtypes.from_ai(item, q))
        if qs:
            exam["themes"].append({"name": th.get("name") or f"ΘΕΜΑ {len(exam['themes']) + 1}",
                                   "instructions": th.get("instructions") or "", "questions": qs})
    return exam


def _fix_points(exam):
    total = sum(q["points"] for t in exam["themes"] for q in t["questions"])
    if total != 100:
        _distribute_points(exam["themes"])


def _labels(exam):
    out = {}
    for i, th in enumerate(exam["themes"]):
        L = _theme_letter(th, i)
        for j, q in enumerate(th["questions"], 1):
            out[f"{L}{j}"] = q
    return out


def review_exam(settings, subject, sections, exam, author):
    """Το δεύτερο AI ελέγχει τις λύσεις και διορθώνει όσες είναι λάθος.
    Επιστρέφει (σημειώσεις ελέγχου σε markdown, πάροχος) ή (None, None) αν δεν υπάρχει δεύτερο AI."""
    others = [p for p in ai.chain(settings) if p != author]
    if not others:
        return None, None
    labels = _labels(exam)
    items = []
    for lab, q in labels.items():
        opts = ("\nΕπιλογές: " + " | ".join(f"{GREEK_LETTERS[k]}. {o}" for k, o in enumerate(q["options"]))
                if q["options"] and q["type"] == "mc" else "")
        if q["type"] in ("num", "match") and qtypes.is_structured(q):
            opts = "\nΚλειδί: " + (qtypes.num_answer_text(q) if q["type"] == "num" else
                                     "; ".join(o for o in q["options"]))
        items.append(f"[{lab}] ({QTYPES[q['type']]}, {q['points']} μον.)\nΕκφώνηση: {q['text']}{opts}\n"
                     f"Προτεινόμενη λύση: {q['answer']}")
    max_chars = int(settings.get("max_chars") or 60000)
    prompt = f"""Μάθημα: {subject['name']}. Είσαι ο δεύτερος καθηγητής που ελέγχει ένα διαγώνισμα πριν δοθεί.
Έλεγξε ΚΑΘΕ λύση: είναι σωστή, πλήρης και σύμφωνη με την ύλη; Είναι σαφής η εκφώνηση;
Για Σωστό/Λάθος και πολλαπλής επιλογής έλεγξε ότι η απάντηση είναι η σωστή. Στις ασκήσεις ξανακάνε τις πράξεις.
Στις αριθμητικές ερωτήσεις έλεγξε και το «Κλειδί» (τελικό αποτέλεσμα)· αν είναι λάθος δώσε "corrected_value".
Στις αντιστοιχίσεις έλεγξε ότι κάθε ζεύγος του κλειδιού είναι σωστό.
{MATH_HINT}
Επέστρεψε ΜΟΝΟ JSON:
{{"reviews": [{{"id": "Α1", "ok": true, "problem": "", "corrected_answer": "", "corrected_value": null}}],
  "summary": "1-2 προτάσεις για τη συνολική ποιότητα και την ισορροπία του διαγωνίσματος"}}
Όταν "ok" είναι false, γράψε στο "problem" τι φταίει και στο "corrected_answer" την πλήρη σωστή λύση.

ΔΙΑΓΩΝΙΣΜΑ:
{chr(10).join(items)}

ΥΛΗ:
{build_material(sections, max_chars // 2)}"""

    def parse(text):
        data = ai.parse_json(text)
        if not isinstance(data, dict) or not isinstance(data.get("reviews"), list):
            raise ValueError("λείπει η λίστα reviews")
        return data

    data, p = ai.ask(settings, prompt, want_json=True, prefer=others[0], exclude=(author,), parse=parse)
    notes = []
    for r in data["reviews"]:
        if not isinstance(r, dict):
            continue
        lab = str(r.get("id", "")).strip().upper().replace(" ", "")
        lab = lab.translate(str.maketrans("ABEZHIKMNOPTYX", "ΑΒΕΖΗΙΚΜΝΟΡΤΥΧ"))  # λατινικά -> ελληνικά
        q = labels.get(lab)
        if q is None or r.get("ok", True) is True:
            continue
        fixed = str(r.get("corrected_answer") or "").strip()
        cv = qtypes.parse_number(r.get("corrected_value")) if r.get("corrected_value") not in (None, "") else None
        if cv is not None and q["type"] == "num" and q["options"]:
            q["options"][0] = qtypes.fmt_number(cv).replace(",", ".")
            fixed = fixed or q["answer"]
        notes.append(f"- **{lab}**: {str(r.get('problem') or '').strip()}" + (" *(η λύση διορθώθηκε)*" if fixed else ""))
        if fixed:
            q["answer"] = fixed
    md = ["## Έλεγχος από δεύτερο AI", f"*{ai.model_label(settings, p)}*"]
    if data.get("summary"):
        md.append(str(data["summary"]))
    md.append("\n".join(notes) if notes else "Δεν βρέθηκαν λάθη στις λύσεις.")
    return "\n\n".join(md), p


CODE_RE = re.compile(r"```[^\n]*\n(.*?)```", re.S)


def check_glossa_code(settings, exam, prefer=None):
    """Πληροφορική: ελέγχει με τον διερμηνέα ότι ο κώδικας των λύσεων είναι έγκυρη ΓΛΩΣΣΑ
    και ζητά από το AI διόρθωση όπου βρεθεί λάθος. Επιστρέφει σημειώσεις σε markdown."""
    import glossa
    notes = []
    for lab, q in _labels(exam).items():
        for block in CODE_RE.findall(q["answer"]):
            if not re.search(r"^\s*ΠΡΟΓΡΑΜΜΑ\b", block, re.M):
                continue
            res = glossa.check(block)
            if res["ok"]:
                notes.append(f"- **{lab}**: ο κώδικας της λύσης ελέγχθηκε, χωρίς συντακτικά λάθη ✓")
                continue
            prompt = (f"Το παρακάτω πρόγραμμα σε ΓΛΩΣΣΑ (σχολικό βιβλίο Πληροφορικής) έχει λάθος στη γραμμή "
                      f"{res['line']}: «{res['error']}». Διόρθωσέ το χωρίς να αλλάξεις τη λογική του. "
                      "Δεσμευμένες λέξεις με κεφαλαία χωρίς τόνους, εκχώρηση με <-. "
                      f"Επέστρεψε ΜΟΝΟ τον κώδικα.\n\n```\n{block}```")
            try:
                fixed, _ = ai.ask(settings, prompt, prefer=prefer)
                fixed = _strip_fences(re.sub(r"^```[^\n]*\n|```\s*$", "", fixed.strip()))
                if glossa.check(fixed)["ok"]:
                    q["answer"] = q["answer"].replace(block, fixed.rstrip() + "\n")
                    notes.append(f"- **{lab}**: διορθώθηκε συντακτικό λάθος στον κώδικα ({res['error']})")
                    continue
            except ai.AIError:
                pass
            notes.append(f"- **{lab}**: ⚠ ο κώδικας έχει λάθος στη γραμμή {res['line']}: {res['error']} "
                         "(έλεγξέ τον στον editor)")
    if not notes:
        return None
    return "## Έλεγχος κώδικα ΓΛΩΣΣΑΣ\n\n" + "\n".join(notes)


def _distribute_points(themes, total=100):
    if not themes:
        return
    per_theme = total // len(themes)
    for i, th in enumerate(themes):
        budget = per_theme + (total - per_theme * len(themes) if i == len(themes) - 1 else 0)
        n = len(th["questions"])
        base, rem = divmod(budget, n)
        for j, q in enumerate(th["questions"]):
            q["points"] = base + (1 if j < rem else 0)


def exam_from_bank(rows, opts):
    """Δημιουργεί διαγώνισμα από ερωτήσεις της τράπεζας (rows: sqlite Rows)."""
    order = ["tf", "mc", "fill", "match", "num", "short", "open", "exercise"]
    buckets = {}
    for r in rows:
        buckets.setdefault(r["qtype"], []).append(r)
    for b in buckets.values():
        random.shuffle(b)
    groups = [("Θεωρία", ["tf", "mc", "fill", "match"], 8), ("Σύντομες απαντήσεις", ["short"], 4),
              ("Ανάπτυξη", ["open"], 2), ("Ασκήσεις", ["num", "exercise"], 3)]
    themes = []
    for _name, types, limit in groups:
        qs = []
        for t in types:
            for r in buckets.get(t, []):
                if len(qs) >= limit:
                    break
                qs.append({"id": r["id"], "type": r["qtype"], "text": r["text"],
                           "options": [o for o in (r["options"] or "").split("\n") if o],
                           "answer": r["answer"] or "", "points": r["points"] or 0,
                           "section": "", "difficulty": r["difficulty"]})
        if qs:
            themes.append({"name": f"ΘΕΜΑ {'ΑΒΓΔ'[len(themes)]}", "instructions": "", "questions": qs})
    if themes and sum(q["points"] for t in themes for q in t["questions"]) != 100:
        _distribute_points(themes)
    return {"themes": themes}


def make_version(exam, seed):
    """Εκδοχή του διαγωνίσματος με ανακατεμένη σειρά ερωτήσεων και επιλογών."""
    rnd = random.Random(seed)
    ex = copy.deepcopy(exam)
    for th in ex["themes"]:
        rnd.shuffle(th["questions"])
        for q in th["questions"]:
            if q["type"] == "mc" and q["options"]:
                correct = _mc_correct_text(q)
                rnd.shuffle(q["options"])
                if correct:
                    idx = next((i for i, o in enumerate(q["options"]) if o.strip() == correct.strip()), None)
                    if idx is not None:
                        q["answer"] = f"{GREEK_LETTERS[idx]}. {q['options'][idx]}"
    return ex


def _mc_correct_text(q):
    ans = q["answer"].strip()
    m = re.match(r"^\(?([α-θa-h])[\).\s]", ans, re.I)
    if m:
        letter = m.group(1).lower()
        idx = GREEK_LETTERS.find(letter) if letter in GREEK_LETTERS else "abcdefgh".find(letter)
        if 0 <= idx < len(q["options"]):
            return q["options"][idx]
    for o in q["options"]:
        if o.strip() and o.strip() in ans:
            return o
    return None


def _join(label, text):
    """Αν το κείμενο έχει κώδικα/πολλές γραμμές, μπαίνει κάτω από την ετικέτα."""
    if "```" in text or "\n" in text:
        return f"{label}\n\n{text}"
    return f"{label} {text}"


def _theme_letter(th, i):
    name = th["name"].strip().split()
    return name[-1] if name and len(name[-1]) <= 2 else str(i + 1)


def exam_to_md(exam, subject, settings, opts, class_name="", version=""):
    title = opts.get("title") or f"Διαγώνισμα – {subject['name']}"
    out = [f"# {title}{(' – Ομάδα ' + version) if version else ''}"]
    meta = [f"**{settings.get('school_name') or ''}**"]
    if subject["grade"]:
        meta.append(f"**Τάξη:** {subject['grade']}")
    if class_name:
        meta.append(f"**Τμήμα:** {class_name}")
    meta.append(f"**Ημερομηνία:** {opts.get('exam_date') or date.today().strftime('%d/%m/%Y')}")
    if opts.get("duration"):
        meta.append(f"**Διάρκεια:** {opts['duration']}'")
    out.append(" · ".join(meta))
    out.append("**Ονοματεπώνυμο:** ________________________________")
    for i, th in enumerate(exam["themes"]):
        L = _theme_letter(th, i)
        pts = sum(q["points"] for q in th["questions"])
        out.append(f"## {th['name']}" + (f" ({pts} μονάδες)" if pts else ""))
        if th.get("instructions"):
            out.append(f"*{th['instructions']}*")
        for j, q in enumerate(th["questions"], 1):
            label = f"**{L}{j}.**"
            p = f" *(μον. {q['points']})*" if q["points"] else ""
            if q["type"] == "fill" and qtypes.blanks(q["text"]):
                out.append(_join(f"{label}{p}", qtypes.blank_text(q["text"])))
            else:
                out.append(_join(f"{label}{p}", q["text"]))
            if q["type"] == "mc":
                out.append("\n".join(f"- {GREEK_LETTERS[k]}. {o}" for k, o in enumerate(q["options"])))
            elif q["type"] == "match" and qtypes.is_structured(q):
                out.append(qtypes.match_table_md(q))
            elif q["type"] == "num" and qtypes.is_structured(q):
                unit = qtypes.num_spec(q)[2]
                out.append(f"*Αποτέλεσμα:* ____________{(' ' + unit) if unit else ''}")
    out.append("*Καλή επιτυχία!*")
    return "\n\n".join(out)


def _answer_md(q):
    """Η απάντηση μαζί με το «κλειδί» των ειδικών τύπων (αντιστοίχιση, κενά, αριθμητική)."""
    ans = q["answer"] or ""
    if not qtypes.is_structured(q):
        return ans or "—"
    if q["type"] == "match":
        key = f"**Αντιστοίχιση:** {qtypes.match_answer_text(q)}"
    elif q["type"] == "fill":
        key = qtypes.answer_text(q["text"])
    else:
        key = f"**Αποτέλεσμα:** {qtypes.num_answer_text(q)}"
    return key + (f"\n\n{ans}" if ans and ans.strip() not in key else "")


def answers_to_md(exam, subject, opts, version="", notes=()):
    title = opts.get("title") or f"Διαγώνισμα – {subject['name']}"
    out = [f"# Απαντήσεις: {title}{(' – Ομάδα ' + version) if version else ''}"]
    for i, th in enumerate(exam["themes"]):
        L = _theme_letter(th, i)
        out.append(f"## {th['name']}")
        for j, q in enumerate(th["questions"], 1):
            p = f" *(μον. {q['points']})*" if q["points"] else ""
            out.append(_join(f"**{L}{j}.**{p}", _answer_md(q)))
    out.extend(n for n in notes if n)
    return "\n\n".join(out)
