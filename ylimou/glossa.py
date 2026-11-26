"""Διερμηνέας της ΓΛΩΣΣΑΣ (ψευδογλώσσα του σχολικού βιβλίου Πληροφορικής Γ΄ Λυκείου).

Υποστηρίζει: ΣΤΑΘΕΡΕΣ, ΜΕΤΑΒΛΗΤΕΣ (ΑΚΕΡΑΙΕΣ, ΠΡΑΓΜΑΤΙΚΕΣ, ΧΑΡΑΚΤΗΡΕΣ, ΛΟΓΙΚΕΣ, πίνακες),
ΔΙΑΒΑΣΕ, ΓΡΑΨΕ, ΑΝ / ΑΛΛΙΩΣ_ΑΝ / ΑΛΛΙΩΣ, ΕΠΙΛΕΞΕ / ΠΕΡΙΠΤΩΣΗ, ΟΣΟ, ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ / ΜΕΧΡΙΣ_ΟΤΟΥ,
ΓΙΑ / ΑΠΟ / ΜΕΧΡΙ / ΜΕ_ΒΗΜΑ, ΔΙΑΔΙΚΑΣΙΕΣ (ΚΑΛΕΣΕ, πέρασμα με αντιγραφή εισόδου/εξόδου),
ΣΥΝΑΡΤΗΣΕΙΣ, ενσωματωμένες συναρτήσεις (Α_Μ, Α_Τ, Τ_Ρ, ΗΜ, ΣΥΝ, ΕΦ, Ε, ΛΟΓ), σχόλια με !
και συνέχεια γραμμής με &.

Η εκτέλεση καταγράφει κάθε αλλαγή τιμής, συνθήκη και έξοδο, ώστε να φτιάχνεται πίνακας τιμών.
"""
import math
import re
import unicodedata

MAX_STEPS = 1_000_000
MAX_EVENTS = 3000
MAX_OUTPUT = 5000
MAX_DEPTH = 300

KEYWORDS = {
    "ΠΡΟΓΡΑΜΜΑ", "ΣΤΑΘΕΡΕΣ", "ΜΕΤΑΒΛΗΤΕΣ", "ΑΚΕΡΑΙΕΣ", "ΠΡΑΓΜΑΤΙΚΕΣ", "ΧΑΡΑΚΤΗΡΕΣ", "ΛΟΓΙΚΕΣ",
    "ΑΡΧΗ", "ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ", "ΔΙΑΒΑΣΕ", "ΓΡΑΨΕ", "ΑΝ", "ΤΟΤΕ", "ΑΛΛΙΩΣ_ΑΝ", "ΑΛΛΙΩΣ",
    "ΤΕΛΟΣ_ΑΝ", "ΕΠΙΛΕΞΕ", "ΠΕΡΙΠΤΩΣΗ", "ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ", "ΟΣΟ", "ΕΠΑΝΑΛΑΒΕ", "ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ",
    "ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ", "ΜΕΧΡΙΣ_ΟΤΟΥ", "ΓΙΑ", "ΑΠΟ", "ΜΕΧΡΙ", "ΜΕ_ΒΗΜΑ", "ΚΑΛΕΣΕ", "ΔΙΑΔΙΚΑΣΙΑ",
    "ΤΕΛΟΣ_ΔΙΑΔΙΚΑΣΙΑΣ", "ΣΥΝΑΡΤΗΣΗ", "ΤΕΛΟΣ_ΣΥΝΑΡΤΗΣΗΣ", "ΑΚΕΡΑΙΑ", "ΠΡΑΓΜΑΤΙΚΗ", "ΧΑΡΑΚΤΗΡΑΣ",
    "ΛΟΓΙΚΗ", "ΚΑΙ", "Η", "ΟΧΙ", "DIV", "MOD", "ΑΛΗΘΗΣ", "ΨΕΥΔΗΣ",
}
# λέξεις μετά τις οποίες ακολουθούν εντολές (επιτρέπει εντολή στην ίδια γραμμή)
BREAK_AFTER = {"ΤΟΤΕ", "ΕΠΑΝΑΛΑΒΕ", "ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ", "ΑΛΛΙΩΣ", "ΑΡΧΗ"}
DECL_TYPES = {"ΑΚΕΡΑΙΕΣ": "ΑΚΕΡΑΙΑ", "ΠΡΑΓΜΑΤΙΚΕΣ": "ΠΡΑΓΜΑΤΙΚΗ",
              "ΧΑΡΑΚΤΗΡΕΣ": "ΧΑΡΑΚΤΗΡΑΣ", "ΛΟΓΙΚΕΣ": "ΛΟΓΙΚΗ"}
FUNC_TYPES = {"ΑΚΕΡΑΙΑ", "ΠΡΑΓΜΑΤΙΚΗ", "ΧΑΡΑΚΤΗΡΑΣ", "ΛΟΓΙΚΗ"}
BUILTINS = {"Α_Μ", "Α_Τ", "Τ_Ρ", "ΗΜ", "ΣΥΝ", "ΕΦ", "Ε", "ΛΟΓ"}
QUOTES = {"'": "'", '"': '"', "‘": "’", "’": "’", "“": "”", "«": "»"}


class GlossaError(Exception):
    def __init__(self, msg, line=None):
        super().__init__(msg)
        self.msg, self.line = msg, line


def has_tonos(word):
    return any(unicodedata.category(c) == "Mn" for c in unicodedata.normalize("NFD", word))


def norm(word):
    """Κανονικοποίηση: κεφαλαία χωρίς τόνους (ο έλεγχος λέξεων/ονομάτων δεν κάνει διάκριση)."""
    w = unicodedata.normalize("NFD", word)
    w = "".join(c for c in w if unicodedata.category(c) != "Mn")
    return w.upper()


# =================================================================== LEXER
TOKEN_RE = re.compile(r"""
    (?P<ws>[ \t ]+)
  | (?P<num>\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)
  | (?P<id>[^\W\d]\w*)
  | (?P<op><-|←|<=|>=|<>|\.\.|[-+*/^=<>()\[\],:])
""", re.VERBOSE | re.UNICODE)


def strip_comment(line):
    out, q = [], None
    for ch in line:
        if q:
            out.append(ch)
            if ch == QUOTES[q]:
                q = None
        elif ch in QUOTES:
            q = ch
            out.append(ch)
        elif ch == "!":
            break
        else:
            out.append(ch)
    return "".join(out)


def lex_line(text, lineno, loose=False):
    """Επιστρέφει λίστα tokens (kind, value, line, start, end). kind: NUM STR ID KW OP"""
    toks, i = [], 0
    while i < len(text):
        ch = text[i]
        if ch in QUOTES:
            close = QUOTES[ch]
            j = text.find(close, i + 1)
            if j == -1 and close == "’":
                j = text.find("'", i + 1)
            if j == -1:
                if loose:
                    toks.append(("STR", text[i + 1:], lineno, i, len(text)))
                    break
                raise GlossaError("Δεν κλείνουν τα εισαγωγικά.", lineno)
            toks.append(("STR", text[i + 1:j], lineno, i, j + 1))
            i = j + 1
            continue
        m = TOKEN_RE.match(text, i)
        if not m:
            if loose:
                i += 1
                continue
            raise GlossaError(f"Μη αποδεκτός χαρακτήρας «{ch}».", lineno)
        kind = m.lastgroup
        val = m.group()
        if kind == "num":
            toks.append(("NUM", float(val) if any(c in val for c in ".eE") else int(val), lineno, i, m.end()))
        elif kind == "id":
            n = norm(val)
            # Οι δεσμευμένες λέξεις γράφονται χωρίς τόνο· με τόνο είναι ονόματα (π.χ. μεταβλητή «αρχή»)
            if n in KEYWORDS and not has_tonos(val):
                toks.append(("KW", n, lineno, i, m.end()))
            else:
                toks.append(("ID", val, lineno, i, m.end()))
        elif kind == "op":
            toks.append(("OP", "<-" if val == "←" else val, lineno, i, m.end()))
        i = m.end()
    # συγχώνευση λέξεων με κενό αντί για _  (π.χ. ΜΕ ΒΗΜΑ, ΤΕΛΟΣ ΑΝ, ΑΛΛΙΩΣ ΑΝ)
    merged = []
    for t in toks:
        if merged and t[0] in ("ID", "KW") and merged[-1][0] in ("ID", "KW"):
            p = merged[-1]
            if has_tonos(p[1]) or has_tonos(t[1]):
                merged.append(t)
                continue
            combo = norm(p[1]) + "_" + norm(t[1])
            if combo in KEYWORDS:
                merged[-1] = ("KW", combo, p[2], p[3], t[4])
                continue
        merged.append(t)
    return merged


def tokenize(source):
    raw = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    logical = []  # (lineno, text)
    for n, line in enumerate(raw, 1):
        code = strip_comment(line)
        s = code.lstrip()
        if s.startswith("&") and logical:
            ln, prev = logical[-1]
            logical[-1] = (ln, prev + " " + s[1:])
        else:
            logical.append((n, code))
    tokens = []
    for n, text in logical:
        toks = lex_line(text, n)
        if not toks:
            continue
        for t in toks:
            tokens.append(t[:3])
            if t[0] == "KW" and t[1] in BREAK_AFTER:
                tokens.append(("NL", None, n))
        tokens.append(("NL", None, n))
    tokens.append(("EOF", None, len(raw)))
    return tokens


# =================================================================== PARSER
class Parser:
    def __init__(self, tokens):
        self.t = tokens
        self.i = 0

    # ---------- βοηθητικά
    @property
    def cur(self):
        return self.t[self.i]

    def line(self):
        return self.cur[2]

    def at(self, kind, value=None):
        t = self.cur
        return t[0] == kind and (value is None or t[1] == value)

    def at_kw(self, *words):
        return self.cur[0] == "KW" and self.cur[1] in words

    def advance(self):
        t = self.cur
        self.i += 1
        return t

    def expect(self, kind, value=None, msg=None):
        if not self.at(kind, value):
            if kind == "KW" and self.at("ID") and norm(self.cur[1]) == value:
                raise GlossaError(f"Το «{self.cur[1]}» γράφεται χωρίς τόνο: {value}.", self.line())
            got = self.describe(self.cur)
            raise GlossaError(msg or f"Αναμενόταν «{value or kind}» αλλά βρέθηκε {got}.", self.line())
        return self.advance()

    def expect_kw(self, word):
        return self.expect("KW", word, f"Αναμενόταν «{word}» αλλά βρέθηκε {self.describe(self.cur)}.")

    @staticmethod
    def describe(t):
        if t[0] == "NL":
            return "τέλος γραμμής"
        if t[0] == "EOF":
            return "τέλος προγράμματος"
        if t[0] == "STR":
            return f"το κείμενο '{t[1]}'"
        return f"«{t[1]}»"

    def skip_nl(self):
        while self.at("NL"):
            self.advance()

    def end_line(self):
        if not (self.at("NL") or self.at("EOF")):
            raise GlossaError(f"Περιττό {self.describe(self.cur)} στο τέλος της εντολής.", self.line())
        self.skip_nl()

    def ident(self, what="όνομα"):
        if not self.at("ID"):
            raise GlossaError(f"Αναμενόταν {what} αλλά βρέθηκε {self.describe(self.cur)}.", self.line())
        return self.advance()[1]

    # ---------- πρόγραμμα
    def parse(self):
        self.skip_nl()
        self.expect_kw("ΠΡΟΓΡΑΜΜΑ")
        name = self.ident("όνομα προγράμματος")
        self.end_line()
        consts, decls = self.declarations()
        self.expect_kw("ΑΡΧΗ")
        self.skip_nl()
        body = self.block({"ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ"})
        self.expect_kw("ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ")
        if self.at("ID"):
            self.advance()
        self.end_line()
        subs = {}
        while not self.at("EOF"):
            if self.at_kw("ΔΙΑΔΙΚΑΣΙΑ", "ΣΥΝΑΡΤΗΣΗ"):
                s = self.subprogram()
                if s["norm"] in subs:
                    raise GlossaError(f"Το υποπρόγραμμα «{s['name']}» ορίζεται δύο φορές.", s["line"])
                subs[s["norm"]] = s
            else:
                raise GlossaError(f"Μετά το ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ επιτρέπονται μόνο ΔΙΑΔΙΚΑΣΙΕΣ και "
                                  f"ΣΥΝΑΡΤΗΣΕΙΣ (βρέθηκε {self.describe(self.cur)}).", self.line())
        return {"name": name, "consts": consts, "decls": decls, "body": body, "subs": subs}

    def declarations(self):
        consts, decls = [], []
        self.skip_nl()
        if self.at_kw("ΣΤΑΘΕΡΕΣ"):
            self.advance()
            self.skip_nl()
            while self.at("ID"):
                ln = self.line()
                name = self.advance()[1]
                self.expect("OP", "=", "Στις σταθερές γράφουμε: όνομα = τιμή")
                consts.append((name, self.expr(), ln))
                self.end_line()
        if self.at_kw("ΜΕΤΑΒΛΗΤΕΣ"):
            self.advance()
            self.skip_nl()
            while self.at_kw(*DECL_TYPES):
                ln = self.line()
                typ = DECL_TYPES[self.advance()[1]]
                self.expect("OP", ":", "Μετά τον τύπο χρειάζεται «:»")
                while True:
                    name = self.ident("όνομα μεταβλητής")
                    dims = []
                    if self.at("OP", "["):
                        self.advance()
                        dims.append(self.expr())
                        while self.at("OP", ","):
                            self.advance()
                            dims.append(self.expr())
                        self.expect("OP", "]")
                    decls.append((name, typ, dims, ln))
                    if self.at("OP", ","):
                        self.advance()
                        continue
                    break
                self.end_line()
        if self.at_kw("ΣΤΑΘΕΡΕΣ"):
            raise GlossaError("Οι ΣΤΑΘΕΡΕΣ δηλώνονται πριν από τις ΜΕΤΑΒΛΗΤΕΣ.", self.line())
        return consts, decls

    def subprogram(self):
        ln = self.line()
        kind = self.advance()[1]
        name = self.ident("όνομα υποπρογράμματος")
        params = []
        if self.at("OP", "("):
            self.advance()
            if not self.at("OP", ")"):
                params.append(self.ident("παράμετρος"))
                while self.at("OP", ","):
                    self.advance()
                    params.append(self.ident("παράμετρος"))
            self.expect("OP", ")")
        elif kind == "ΣΥΝΑΡΤΗΣΗ":
            raise GlossaError("Η συνάρτηση χρειάζεται παραμέτρους σε παρενθέσεις.", ln)
        rtype = None
        if kind == "ΣΥΝΑΡΤΗΣΗ":
            self.expect("OP", ":", "Η συνάρτηση δηλώνει τύπο: ΣΥΝΑΡΤΗΣΗ Όνομα(...): ΑΚΕΡΑΙΑ")
            if not self.at_kw(*FUNC_TYPES):
                raise GlossaError("Ο τύπος συνάρτησης είναι ΑΚΕΡΑΙΑ, ΠΡΑΓΜΑΤΙΚΗ, ΧΑΡΑΚΤΗΡΑΣ ή ΛΟΓΙΚΗ.", self.line())
            rtype = self.advance()[1]
        self.end_line()
        consts, decls = self.declarations()
        self.expect_kw("ΑΡΧΗ")
        self.skip_nl()
        end = "ΤΕΛΟΣ_ΔΙΑΔΙΚΑΣΙΑΣ" if kind == "ΔΙΑΔΙΚΑΣΙΑ" else "ΤΕΛΟΣ_ΣΥΝΑΡΤΗΣΗΣ"
        body = self.block({end})
        self.expect_kw(end)
        self.end_line()
        declared = {norm(d[0]) for d in decls}
        for p in params:
            if norm(p) not in declared:
                raise GlossaError(f"Η παράμετρος «{p}» του «{name}» πρέπει να δηλωθεί στις ΜΕΤΑΒΛΗΤΕΣ του.", ln)
        return {"kind": kind, "name": name, "norm": norm(name), "params": params, "rtype": rtype,
                "consts": consts, "decls": decls, "body": body, "line": ln}

    # ---------- εντολές
    def block(self, terminators):
        stmts = []
        self.skip_nl()
        while not (self.at("KW") and self.cur[1] in terminators):
            if self.at("EOF"):
                raise GlossaError(f"Λείπει το «{' ή '.join(sorted(terminators))}».", self.line())
            stmts.append(self.statement())
            self.skip_nl()
        return stmts

    def statement(self):
        ln = self.line()
        t = self.cur
        if t[0] == "ID" and norm(t[1]) in KEYWORDS and has_tonos(t[1]) and not (
                self.t[self.i + 1][0] == "OP" and self.t[self.i + 1][1] in ("<-", "[")):
            raise GlossaError(f"Το «{t[1]}» γράφεται χωρίς τόνο: {norm(t[1])}.", ln)
        if t[0] == "ID":
            target = self.lvalue()
            if not self.at("OP", "<-"):
                if self.at("OP", "="):
                    raise GlossaError("Η εκχώρηση γίνεται με «<-» και όχι με «=».", ln)
                raise GlossaError(f"Αναμενόταν «<-» μετά το «{target[2]}».", ln)
            self.advance()
            e = self.expr()
            self.end_line()
            return ("assign", ln, target, e)
        if t[0] != "KW":
            raise GlossaError(f"Μη αναμενόμενο {self.describe(t)}: εδώ περιμένω εντολή.", ln)
        kw = t[1]
        if kw == "ΔΙΑΒΑΣΕ":
            self.advance()
            targets = [self.lvalue()]
            while self.at("OP", ","):
                self.advance()
                targets.append(self.lvalue())
            self.end_line()
            return ("read", ln, targets)
        if kw == "ΓΡΑΨΕ":
            self.advance()
            items = []
            if not self.at("NL"):
                items.append(self.expr())
                while self.at("OP", ","):
                    self.advance()
                    items.append(self.expr())
            self.end_line()
            return ("write", ln, items)
        if kw == "ΑΝ":
            self.advance()
            branches = []
            cond = self.expr()
            self.expect_kw("ΤΟΤΕ")
            body = self.block({"ΑΛΛΙΩΣ_ΑΝ", "ΑΛΛΙΩΣ", "ΤΕΛΟΣ_ΑΝ"})
            branches.append((cond, body, ln))
            orelse = None
            while self.at_kw("ΑΛΛΙΩΣ_ΑΝ"):
                l2 = self.line()
                self.advance()
                c = self.expr()
                self.expect_kw("ΤΟΤΕ")
                branches.append((c, self.block({"ΑΛΛΙΩΣ_ΑΝ", "ΑΛΛΙΩΣ", "ΤΕΛΟΣ_ΑΝ"}), l2))
            if self.at_kw("ΑΛΛΙΩΣ"):
                self.advance()
                orelse = self.block({"ΤΕΛΟΣ_ΑΝ"})
                if self.at_kw("ΑΛΛΙΩΣ_ΑΝ", "ΑΛΛΙΩΣ"):
                    raise GlossaError("Μετά το ΑΛΛΙΩΣ δεν επιτρέπεται άλλο ΑΛΛΙΩΣ_ΑΝ.", self.line())
            self.expect_kw("ΤΕΛΟΣ_ΑΝ")
            self.end_line()
            return ("if", ln, branches, orelse)
        if kw == "ΕΠΙΛΕΞΕ":
            self.advance()
            subject = self.expr()
            self.end_line()
            cases, default = [], None
            while self.at_kw("ΠΕΡΙΠΤΩΣΗ"):
                l2 = self.line()
                self.advance()
                if self.at_kw("ΑΛΛΙΩΣ"):
                    self.advance()
                    default = self.block({"ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ"})
                    break
                items = [self.case_item()]
                while self.at("OP", ","):
                    self.advance()
                    items.append(self.case_item())
                self.end_line()
                cases.append((items, self.block({"ΠΕΡΙΠΤΩΣΗ", "ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ"}), l2))
            if not cases and default is None:
                raise GlossaError("Η ΕΠΙΛΕΞΕ χρειάζεται τουλάχιστον μία ΠΕΡΙΠΤΩΣΗ.", ln)
            self.expect_kw("ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ")
            self.end_line()
            return ("select", ln, subject, cases, default)
        if kw == "ΟΣΟ":
            self.advance()
            cond = self.expr()
            self.expect_kw("ΕΠΑΝΑΛΑΒΕ")
            body = self.block({"ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ"})
            self.expect_kw("ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ")
            self.end_line()
            return ("while", ln, cond, body)
        if kw == "ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ":
            self.advance()
            body = self.block({"ΜΕΧΡΙΣ_ΟΤΟΥ"})
            l2 = self.line()
            self.expect_kw("ΜΕΧΡΙΣ_ΟΤΟΥ")
            cond = self.expr()
            self.end_line()
            return ("repeat", ln, body, cond, l2)
        if kw == "ΓΙΑ":
            self.advance()
            var = self.lvalue()
            self.expect_kw("ΑΠΟ")
            start = self.expr()
            self.expect_kw("ΜΕΧΡΙ")
            end = self.expr()
            step = None
            if self.at_kw("ΜΕ_ΒΗΜΑ"):
                self.advance()
                step = self.expr()
            self.end_line()
            body = self.block({"ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ"})
            self.expect_kw("ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ")
            self.end_line()
            return ("for", ln, var, start, end, step, body)
        if kw == "ΚΑΛΕΣΕ":
            self.advance()
            name = self.ident("όνομα διαδικασίας")
            args = []
            if self.at("OP", "("):
                self.advance()
                if not self.at("OP", ")"):
                    args.append(self.expr())
                    while self.at("OP", ","):
                        self.advance()
                        args.append(self.expr())
                self.expect("OP", ")")
            self.end_line()
            return ("call", ln, name, norm(name), args)
        raise GlossaError(f"Το «{kw}» δεν μπορεί να ξεκινά εντολή εδώ.", ln)

    def case_item(self):
        if self.at("OP") and self.cur[1] in ("<", ">", "<=", ">=", "=", "<>"):
            op = self.advance()[1]
            return ("cmp", op, self.arith())
        a = self.arith()
        if self.at("OP", ".."):
            self.advance()
            return ("range", a, self.arith())
        return ("eq", a)

    def lvalue(self):
        ln = self.line()
        name = self.ident("μεταβλητή")
        if self.at("OP", "["):
            self.advance()
            idx = [self.expr()]
            while self.at("OP", ","):
                self.advance()
                idx.append(self.expr())
            self.expect("OP", "]")
            return ("idx", norm(name), name, idx, ln)
        return ("var", norm(name), name, ln)

    # ---------- εκφράσεις (προτεραιότητα: ^, πρόσημο, * / DIV MOD, + -, συγκρίσεις, ΟΧΙ, ΚΑΙ, Η)
    def expr(self):
        left = self.and_expr()
        while self.at_kw("Η"):
            self.advance()
            left = ("bin", "Η", left, self.and_expr())
        return left

    def and_expr(self):
        left = self.not_expr()
        while self.at_kw("ΚΑΙ"):
            self.advance()
            left = ("bin", "ΚΑΙ", left, self.not_expr())
        return left

    def not_expr(self):
        if self.at_kw("ΟΧΙ"):
            self.advance()
            return ("un", "ΟΧΙ", self.not_expr())
        return self.comparison()

    def comparison(self):
        left = self.arith()
        if self.at("OP") and self.cur[1] in ("=", "<>", "<", ">", "<=", ">="):
            op = self.advance()[1]
            right = self.arith()
            if self.at("OP") and self.cur[1] in ("=", "<>", "<", ">", "<=", ">="):
                raise GlossaError("Διπλή σύγκριση (π.χ. 1 < x < 5) δεν επιτρέπεται: γράψε 1 < x ΚΑΙ x < 5.", self.line())
            left = ("bin", op, left, right)
        return left

    def arith(self):
        left = self.term()
        while self.at("OP") and self.cur[1] in ("+", "-"):
            op = self.advance()[1]
            left = ("bin", op, left, self.term())
        return left

    def term(self):
        left = self.unary()
        while (self.at("OP") and self.cur[1] in ("*", "/")) or self.at_kw("DIV", "MOD"):
            op = self.advance()[1]
            left = ("bin", op, left, self.unary())
        return left

    def unary(self):
        if self.at("OP") and self.cur[1] in ("-", "+"):
            op = self.advance()[1]
            e = self.unary()
            return ("un", op, e)
        return self.power()

    def power(self):
        base = self.primary()
        if self.at("OP", "^"):
            self.advance()
            return ("bin", "^", base, self.unary())
        return base

    def primary(self):
        t = self.cur
        ln = t[2]
        if t[0] == "NUM":
            self.advance()
            return ("lit", t[1])
        if t[0] == "STR":
            self.advance()
            return ("lit", t[1])
        if t[0] == "KW" and t[1] in ("ΑΛΗΘΗΣ", "ΨΕΥΔΗΣ"):
            self.advance()
            return ("lit", t[1] == "ΑΛΗΘΗΣ")
        if t[0] == "OP" and t[1] == "(":
            self.advance()
            e = self.expr()
            self.expect("OP", ")", "Λείπει η «)».")
            return e
        if t[0] == "ID":
            name = self.advance()[1]
            if self.at("OP", "("):
                self.advance()
                args = []
                if not self.at("OP", ")"):
                    args.append(self.expr())
                    while self.at("OP", ","):
                        self.advance()
                        args.append(self.expr())
                self.expect("OP", ")", "Λείπει η «)».")
                return ("fcall", norm(name), name, args, ln)
            if self.at("OP", "["):
                self.advance()
                idx = [self.expr()]
                while self.at("OP", ","):
                    self.advance()
                    idx.append(self.expr())
                self.expect("OP", "]", "Λείπει η «]».")
                return ("idx", norm(name), name, idx, ln)
            return ("var", norm(name), name, ln)
        raise GlossaError(f"Μη αναμενόμενο {self.describe(t)} στην έκφραση.", ln)


# =================================================================== ΕΚΤΕΛΕΣΗ
def type_of(v):
    if isinstance(v, bool):
        return "ΛΟΓΙΚΗ"
    if isinstance(v, int):
        return "ΑΚΕΡΑΙΑ"
    if isinstance(v, float):
        return "ΠΡΑΓΜΑΤΙΚΗ"
    return "ΧΑΡΑΚΤΗΡΑΣ"


def fmt(v):
    if isinstance(v, bool):
        return "ΑΛΗΘΗΣ" if v else "ΨΕΥΔΗΣ"
    if isinstance(v, float):
        if v == int(v) and abs(v) < 1e15:
            return str(int(v)) + ".0"
        return f"{v:.10g}"
    return str(v)


def is_num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


class Var:
    __slots__ = ("type", "dims", "value", "display", "const")

    def __init__(self, typ, display, dims=None, value=None, const=False):
        self.type, self.display, self.dims, self.const = typ, display, dims, const
        self.value = {} if dims else value


class Frame:
    def __init__(self, name, kind, func=None):
        self.name, self.kind, self.func = name, kind, func
        self.vars = {}


class StepLimit(Exception):
    pass


class Interpreter:
    def __init__(self, program, inputs, trace=True):
        self.p = program
        self.inputs = list(inputs)
        self.output = []
        self.events = []
        self.trace = trace
        self.steps = 0
        self.depth = 0
        self.line = None

    # ---------- καταγραφή
    def ev(self, **kw):
        if self.trace and len(self.events) < MAX_EVENTS:
            kw["line"] = self.line
            self.events.append(kw)

    def out(self, kind, text):
        if len(self.output) >= MAX_OUTPUT:
            raise GlossaError("Πάρα πολλές γραμμές εξόδου (πιθανός ατέρμονας βρόχος).", self.line)
        self.output.append({"t": kind, "text": text})

    def err(self, msg):
        raise GlossaError(msg, self.line)

    # ---------- μεταβλητές
    def setup_frame(self, frame, consts, decls):
        for name, e, ln in consts:
            self.line = ln
            n = norm(name)
            if n in frame.vars:
                self.err(f"Το όνομα «{name}» δηλώνεται δύο φορές.")
            v = self.eval(e, frame)
            frame.vars[n] = Var(type_of(v), name, value=v, const=True)
        for name, typ, dims, ln in decls:
            self.line = ln
            n = norm(name)
            if n in frame.vars:
                self.err(f"Η μεταβλητή «{name}» δηλώνεται δύο φορές.")
            if n in BUILTINS:
                self.err(f"Το «{name}» είναι όνομα ενσωματωμένης συνάρτησης.")
            if n in self.p["subs"] and frame.kind == "program":
                self.err(f"Το «{name}» είναι ήδη όνομα υποπρογράμματος.")
            dvals = []
            for d in dims:
                dv = self.eval(d, frame)
                if not isinstance(dv, int) or isinstance(dv, bool) or dv < 1:
                    self.err(f"Το μέγεθος του πίνακα «{name}» πρέπει να είναι θετικός ακέραιος.")
                dvals.append(dv)
            frame.vars[n] = Var(typ, name, dims=tuple(dvals) or None)

    def lookup(self, frame, n, display):
        var = frame.vars.get(n)
        if var is None:
            if frame.kind == "func" and n == frame.func["norm"]:
                return None
            self.err(f"Η μεταβλητή «{display}» δεν έχει δηλωθεί.")
        return var

    def index(self, var, idx_exprs, frame, display):
        if not var.dims:
            self.err(f"Το «{display}» δεν είναι πίνακας.")
        if len(idx_exprs) != len(var.dims):
            self.err(f"Ο πίνακας «{display}» έχει {len(var.dims)} διάσταση/εις.")
        idx = []
        for e, size in zip(idx_exprs, var.dims):
            v = self.eval(e, frame)
            if not isinstance(v, int) or isinstance(v, bool):
                self.err(f"Ο δείκτης του πίνακα «{display}» πρέπει να είναι ακέραιος.")
            if v < 1 or v > size:
                self.err(f"Ο δείκτης {v} είναι εκτός ορίων για τον πίνακα «{display}» (1..{size}).")
            idx.append(v)
        return tuple(idx)

    def coerce(self, typ, v, display):
        vt = type_of(v)
        if typ == vt:
            return v
        if typ == "ΠΡΑΓΜΑΤΙΚΗ" and vt == "ΑΚΕΡΑΙΑ":
            return float(v)
        self.err(f"Ασυμβατότητα τύπων: η «{display}» είναι {typ} και η τιμή {fmt(v)} είναι {vt}.")

    def assign(self, target, value, frame):
        n, display = target[1], target[2]
        if frame.kind == "func" and n == frame.func["norm"] and target[0] == "var":
            frame.ret = self.coerce(frame.func["rtype"], value, display)
            self.ev(var=display, val=fmt(frame.ret), scope=frame.name)
            return
        var = self.lookup(frame, n, display)
        if var.const:
            self.err(f"Η «{display}» είναι σταθερά και δεν αλλάζει τιμή.")
        value = self.coerce(var.type, value, display)
        if target[0] == "idx":
            idx = self.index(var, target[3], frame, display)
            var.value[idx] = value
            self.ev(var=f"{var.display}[{','.join(map(str, idx))}]", val=fmt(value), scope=frame.name)
        else:
            if var.dims:
                self.err(f"Ο «{display}» είναι πίνακας: χρειάζεται δείκτης.")
            var.value = value
            self.ev(var=var.display, val=fmt(value), scope=frame.name)

    # ---------- εκφράσεις
    def eval(self, e, frame):
        k = e[0]
        if k == "lit":
            return e[1]
        if k == "var":
            n, display = e[1], e[2]
            if frame.kind == "func" and n == frame.func["norm"] and n not in frame.vars:
                if getattr(frame, "ret", None) is None:
                    self.err(f"Η συνάρτηση «{display}» δεν έχει πάρει ακόμη τιμή.")
                return frame.ret
            var = self.lookup(frame, n, display)
            if var.dims:
                self.err(f"Ο «{display}» είναι πίνακας: χρειάζεται δείκτης, π.χ. {display}[1].")
            if var.value is None:
                self.err(f"Η μεταβλητή «{display}» χρησιμοποιείται χωρίς να έχει τιμή.")
            return var.value
        if k == "idx":
            var = self.lookup(frame, e[1], e[2])
            idx = self.index(var, e[3], frame, e[2])
            if idx not in var.value:
                self.err(f"Το στοιχείο {e[2]}[{','.join(map(str, idx))}] δεν έχει τιμή.")
            return var.value[idx]
        if k == "un":
            v = self.eval(e[2], frame)
            if e[1] == "ΟΧΙ":
                if not isinstance(v, bool):
                    self.err("Το ΟΧΙ εφαρμόζεται μόνο σε λογικές τιμές.")
                return not v
            if not is_num(v):
                self.err("Το πρόσημο εφαρμόζεται μόνο σε αριθμούς.")
            return -v if e[1] == "-" else v
        if k == "bin":
            return self.binop(e[1], self.eval(e[2], frame), self.eval(e[3], frame))
        if k == "fcall":
            return self.call_function(e, frame)
        self.err("Άγνωστη έκφραση.")

    def binop(self, op, a, b):
        # Στη ΓΛΩΣΣΑ υπολογίζονται και τα δύο μέλη (χωρίς βραχυκύκλωμα)
        if op in ("ΚΑΙ", "Η"):
            if not (isinstance(a, bool) and isinstance(b, bool)):
                self.err(f"Ο τελεστής {op} θέλει λογικές τιμές.")
            return (a and b) if op == "ΚΑΙ" else (a or b)
        if op in ("=", "<>", "<", ">", "<=", ">="):
            if is_num(a) and is_num(b):
                pass
            elif type_of(a) != type_of(b):
                self.err(f"Δεν συγκρίνονται {type_of(a)} και {type_of(b)} ({fmt(a)} {op} {fmt(b)}).")
            elif isinstance(a, bool) and op not in ("=", "<>"):
                self.err("Οι λογικές τιμές συγκρίνονται μόνο με = και <>.")
            return {"=": a == b, "<>": a != b, "<": a < b, ">": a > b, "<=": a <= b, ">=": a >= b}[op]
        if not (is_num(a) and is_num(b)):
            self.err(f"Ο τελεστής «{op}» εφαρμόζεται μόνο σε αριθμούς ({fmt(a)} {op} {fmt(b)}).")
        if op == "+":
            return a + b
        if op == "-":
            return a - b
        if op == "*":
            return a * b
        if op == "/":
            if b == 0:
                self.err("Διαίρεση με το μηδέν.")
            return a / b
        if op in ("DIV", "MOD"):
            if not (isinstance(a, int) and isinstance(b, int)):
                self.err(f"Το {op} εφαρμόζεται μόνο σε ακέραιους.")
            if b == 0:
                self.err(f"{op} με το μηδέν.")
            q = abs(a) // abs(b) * (1 if (a >= 0) == (b > 0) else -1)
            return q if op == "DIV" else a - q * b
        if op == "^":
            try:
                if isinstance(a, int) and isinstance(b, int) and b >= 0:
                    return a ** b
                if a == 0 and b < 0:
                    self.err("Το μηδέν δεν υψώνεται σε αρνητική δύναμη.")
                r = float(a) ** b
                if isinstance(r, complex):
                    self.err("Αρνητική βάση με μη ακέραιο εκθέτη.")
                return r
            except OverflowError:
                self.err("Υπερχείλιση στη δύναμη.")
        self.err(f"Άγνωστος τελεστής {op}.")

    def builtin(self, n, display, args):
        if len(args) != 1:
            self.err(f"Η {display} παίρνει ένα όρισμα.")
        x = args[0]
        if not is_num(x):
            self.err(f"Η {display} εφαρμόζεται σε αριθμούς.")
        if n == "Α_Μ":
            return math.floor(x)
        if n == "Α_Τ":
            return abs(x)
        if n == "Τ_Ρ":
            if x < 0:
                self.err("Τετραγωνική ρίζα αρνητικού αριθμού.")
            return math.sqrt(x)
        if n == "ΗΜ":
            return math.sin(math.radians(x))
        if n == "ΣΥΝ":
            return math.cos(math.radians(x))
        if n == "ΕΦ":
            if abs(math.cos(math.radians(x))) < 1e-12:
                self.err("Η εφαπτομένη δεν ορίζεται για αυτή τη γωνία.")
            return math.tan(math.radians(x))
        if n == "Ε":
            return math.exp(x)
        if n == "ΛΟΓ":
            if x <= 0:
                self.err("Ο λογάριθμος ορίζεται μόνο για θετικούς.")
            return math.log(x)

    # ---------- υποπρογράμματα
    def bind_args(self, sub, args, caller):
        if len(args) != len(sub["params"]):
            self.err(f"Το «{sub['name']}» θέλει {len(sub['params'])} παραμέτρους, δόθηκαν {len(args)}.")
        frame = Frame(sub["name"], "func" if sub["kind"] == "ΣΥΝΑΡΤΗΣΗ" else "proc", sub)
        frame.ret = None
        saved = self.line
        self.setup_frame(frame, sub["consts"], sub["decls"])
        self.line = saved
        for pname, a in zip(sub["params"], args):
            pv = frame.vars[norm(pname)]
            if a[0] == "var" and caller.vars.get(a[1]) is not None and caller.vars[a[1]].dims:
                src = caller.vars[a[1]]
                if not pv.dims:
                    self.err(f"Η παράμετρος «{pname}» δεν είναι πίνακας, αλλά δόθηκε ο πίνακας «{a[2]}».")
                if pv.type != src.type and not (pv.type == "ΠΡΑΓΜΑΤΙΚΗ" and src.type == "ΑΚΕΡΑΙΑ"):
                    self.err(f"Ο πίνακας «{a[2]}» δεν έχει τον τύπο της παραμέτρου «{pname}».")
                if pv.dims != src.dims:
                    self.err(f"Ο πίνακας «{a[2]}» έχει διαστάσεις {src.dims}, η παράμετρος «{pname}» {pv.dims}.")
                pv.value = {k: (float(v) if pv.type == "ΠΡΑΓΜΑΤΙΚΗ" else v) for k, v in src.value.items()}
            else:
                if pv.dims:
                    self.err(f"Η παράμετρος «{pname}» είναι πίνακας: δώσε όνομα πίνακα.")
                pv.value = self.coerce(pv.type, self.eval(a, caller), pname)
            self.ev(var=pv.display, val="(πίνακας)" if pv.dims else fmt(pv.value), scope=frame.name)
        return frame

    def run_sub(self, sub, frame):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            self.err("Πολύ βαθιά αναδρομή.")
        self.exec_block(sub["body"], frame)
        self.depth -= 1

    def call_function(self, e, frame):
        n, display, arg_exprs = e[1], e[2], e[3]
        if n in BUILTINS:
            return self.builtin(n, display, [self.eval(a, frame) for a in arg_exprs])
        sub = self.p["subs"].get(n)
        if sub is None:
            if n in frame.vars:
                self.err(f"Ο πίνακας «{display}» γράφεται με αγκύλες: {display}[...].")
            self.err(f"Δεν υπάρχει συνάρτηση «{display}».")
        if sub["kind"] != "ΣΥΝΑΡΤΗΣΗ":
            self.err(f"Το «{display}» είναι διαδικασία: καλείται με ΚΑΛΕΣΕ.")
        line = self.line
        f = self.bind_args(sub, arg_exprs, frame)
        self.run_sub(sub, f)
        self.line = line
        if f.ret is None:
            self.err(f"Η συνάρτηση «{display}» τελείωσε χωρίς να πάρει τιμή ({display} <- ...).")
        return f.ret

    def call_procedure(self, st, frame):
        _, ln, display, n, args = st
        sub = self.p["subs"].get(n)
        if sub is None:
            self.err(f"Δεν υπάρχει διαδικασία «{display}».")
        if sub["kind"] != "ΔΙΑΔΙΚΑΣΙΑ":
            self.err(f"Το «{display}» είναι συνάρτηση: χρησιμοποιείται μέσα σε έκφραση, όχι με ΚΑΛΕΣΕ.")
        f = self.bind_args(sub, args, frame)
        self.ev(call=f"ΚΑΛΕΣΕ {sub['name']}", scope=frame.name)
        self.run_sub(sub, f)
        self.line = ln
        # αντιγραφή εξόδου: οι τιμές των παραμέτρων επιστρέφουν στις μεταβλητές του καλούντος
        for pname, a in zip(sub["params"], args):
            pv = f.vars[norm(pname)]
            if a[0] == "var":
                cv = frame.vars.get(a[1])
                if cv is None or cv.const:
                    continue
                if cv.dims:
                    if pv.value != cv.value:
                        cv.value = {k: self.coerce(cv.type, v, cv.display) for k, v in pv.value.items()}
                        self.ev(var=cv.display, val="(άλλαξε ο πίνακας)", scope=frame.name)
                elif pv.value is not None and pv.value != cv.value:
                    self.assign(a, pv.value, frame)
            elif a[0] == "idx" and pv.value is not None:
                var = frame.vars.get(a[1])
                if var is not None and var.dims:
                    idx = self.index(var, a[3], frame, a[2])
                    if var.value.get(idx) != pv.value:
                        self.assign(a, pv.value, frame)

    # ---------- εντολές
    def tick(self):
        self.steps += 1
        if self.steps > MAX_STEPS:
            raise StepLimit()

    def cond(self, e, frame, kind):
        v = self.eval(e, frame)
        if not isinstance(v, bool):
            self.err(f"Η συνθήκη πρέπει να είναι λογική έκφραση (βγήκε {fmt(v)}).")
        self.ev(cond=v, kind=kind, scope=frame.name)
        return v

    def exec_block(self, stmts, frame):
        for st in stmts:
            self.exec(st, frame)

    def exec(self, st, frame):
        self.tick()
        k = st[0]
        self.line = st[1]
        if k == "assign":
            self.assign(st[2], self.eval(st[3], frame), frame)
        elif k == "read":
            if frame.kind == "func":
                self.err("Μια συνάρτηση δεν επιτρέπεται να έχει ΔΙΑΒΑΣΕ.")
            for target in st[2]:
                if not self.inputs:
                    self.err("Τελείωσαν οι τιμές εισόδου. Συμπλήρωσε κι άλλες στο πεδίο «Είσοδος».")
                raw = self.inputs.pop(0)
                var = self.lookup(frame, target[1], target[2])
                val = self.parse_input(raw, var.type, target[2])
                self.out("in", raw)
                self.assign(target, val, frame)
        elif k == "write":
            if frame.kind == "func":
                self.err("Μια συνάρτηση δεν επιτρέπεται να έχει ΓΡΑΨΕ.")
            text = " ".join(fmt(self.eval(e, frame)) for e in st[2])
            self.out("out", text)
            self.ev(out=text, scope=frame.name)
        elif k == "if":
            for cond, body, ln in st[2]:
                self.line = ln
                if self.cond(cond, frame, "ΑΝ"):
                    self.exec_block(body, frame)
                    return
            if st[3] is not None:
                self.exec_block(st[3], frame)
        elif k == "select":
            v = self.eval(st[2], frame)
            for items, body, ln in st[3]:
                self.line = ln
                if any(self.case_match(v, it, frame) for it in items):
                    self.ev(cond=True, kind="ΠΕΡΙΠΤΩΣΗ", scope=frame.name)
                    self.exec_block(body, frame)
                    return
            if st[4] is not None:
                self.exec_block(st[4], frame)
        elif k == "while":
            while True:
                self.line = st[1]
                self.tick()
                if not self.cond(st[2], frame, "ΟΣΟ"):
                    break
                self.exec_block(st[3], frame)
        elif k == "repeat":
            while True:
                self.exec_block(st[2], frame)
                self.line = st[4]
                self.tick()
                if self.cond(st[3], frame, "ΜΕΧΡΙΣ_ΟΤΟΥ"):
                    break
        elif k == "for":
            _, ln, var, start, end, step, body = st
            a = self.eval(start, frame)
            b = self.eval(end, frame)
            s = self.eval(step, frame) if step is not None else 1
            for x, what in ((a, "ΑΠΟ"), (b, "ΜΕΧΡΙ"), (s, "ΜΕ_ΒΗΜΑ")):
                if not is_num(x):
                    self.err(f"Η τιμή στο {what} πρέπει να είναι αριθμός.")
            if s == 0:
                self.err("Το βήμα της ΓΙΑ δεν μπορεί να είναι 0.")
            self.assign(var, a, frame)
            while True:
                self.line = ln
                self.tick()
                cur = self.eval(var, frame)
                ok = cur <= b if s > 0 else cur >= b
                self.ev(cond=ok, kind="ΓΙΑ", scope=frame.name)
                if not ok:
                    break
                self.exec_block(body, frame)
                self.line = ln
                self.assign(var, self.eval(var, frame) + s, frame)
        elif k == "call":
            self.call_procedure(st, frame)

    def case_match(self, v, item, frame):
        if item[0] == "eq":
            return self.binop("=", v, self.eval(item[1], frame))
        if item[0] == "cmp":
            return self.binop(item[1], v, self.eval(item[2], frame))
        lo, hi = self.eval(item[1], frame), self.eval(item[2], frame)
        return self.binop(">=", v, lo) and self.binop("<=", v, hi)

    def parse_input(self, raw, typ, display):
        s = raw.strip()
        try:
            if typ == "ΑΚΕΡΑΙΑ":
                return int(s)
            if typ == "ΠΡΑΓΜΑΤΙΚΗ":
                return float(s.replace(",", "."))
        except ValueError:
            self.err(f"Η τιμή εισόδου «{s}» δεν ταιριάζει με τον τύπο της «{display}» ({typ}).")
        if typ == "ΛΟΓΙΚΗ":
            n = norm(s)
            if n in ("ΑΛΗΘΗΣ", "TRUE"):
                return True
            if n in ("ΨΕΥΔΗΣ", "FALSE"):
                return False
            self.err(f"Η «{display}» είναι ΛΟΓΙΚΗ: δώσε ΑΛΗΘΗΣ ή ΨΕΥΔΗΣ.")
        return s

    def run(self):
        frame = Frame(self.p["name"], "program")
        self.setup_frame(frame, self.p["consts"], self.p["decls"])
        self.main = frame
        self.exec_block(self.p["body"], frame)
        return frame


# =================================================================== API
def split_inputs(text):
    """Τιμές εισόδου: χωρίζονται με κενά, κόμματα ή αλλαγές γραμμής· κείμενο με κενά σε εισαγωγικά."""
    vals = []
    for m in re.finditer(r"'([^']*)'|\"([^\"]*)\"|«([^»]*)»|([^\s,;]+)", text or ""):
        vals.append(next(g for g in m.groups() if g is not None))
    return vals


def check(source):
    try:
        prog = Parser(tokenize(source)).parse()
        return {"ok": True, "message": "Δεν βρέθηκαν συντακτικά λάθη.",
                "subs": [s["name"] for s in prog["subs"].values()]}
    except GlossaError as e:
        return {"ok": False, "error": e.msg, "line": e.line}


def run(source, input_text="", trace=True):
    try:
        prog = Parser(tokenize(source)).parse()
    except GlossaError as e:
        return {"ok": False, "stage": "syntax", "error": e.msg, "line": e.line, "output": [], "events": [],
                "steps": 0, "truncated": False}
    it = Interpreter(prog, split_inputs(input_text), trace)
    result = {"ok": True, "output": it.output, "events": it.events}
    try:
        frame = it.run()
        result["variables"] = [
            {"name": v.display, "type": v.type,
             "value": (fmt(v.value) if v.value is not None else "—") if not v.dims
             else "[" + ", ".join(fmt(v.value.get(k, None)) if k in v.value else "—"
                                  for k in sorted(v.value)[:50]) + "]"}
            for v in frame.vars.values()]
        if it.inputs:
            result["warning"] = f"Περίσσεψαν {len(it.inputs)} τιμές εισόδου που δεν διαβάστηκαν."
    except GlossaError as e:
        result.update(ok=False, stage="runtime", error=e.msg, line=e.line)
    except StepLimit:
        result.update(ok=False, stage="runtime", line=it.line,
                      error=f"Η εκτέλεση σταμάτησε μετά από {MAX_STEPS:,} βήματα (πιθανός ατέρμονας βρόχος).")
    except RecursionError:
        result.update(ok=False, stage="runtime", line=it.line, error="Πολύ βαθιά αναδρομή.")
    result["steps"] = it.steps
    result["truncated"] = len(it.events) >= MAX_EVENTS
    return result


# =================================================================== ΜΟΡΦΟΠΟΙΗΣΗ
OPEN_AFTER = {"ΤΟΤΕ", "ΕΠΑΝΑΛΑΒΕ", "ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ"}


def format_source(source, indent="  "):
    """Κεφαλαία στις δεσμευμένες λέξεις, «<-» για εκχώρηση και σωστή στοίχιση."""
    out, level, in_select = [], 0, []
    for raw in source.replace("\r\n", "\n").split("\n"):
        code = strip_comment(raw)
        comment = raw[len(code):].strip()
        if comment and code.strip():
            comment = " " + comment
        toks = lex_line(code, 0, loose=True)
        # λέξεις-κλειδιά γραμμένες με τόνο (π.χ. «διάβασε», «τότε») -> ΔΙΑΒΑΣΕ, ΤΟΤΕ
        fixed = []
        for i, t in enumerate(toks):
            n = norm(t[1]) if t[0] == "ID" else None
            if n in KEYWORDS:
                nxt = toks[i + 1] if i + 1 < len(toks) else None
                lhs = nxt is not None and nxt[0] == "OP" and nxt[1] in ("<-", "[", "=")
                if (i == 0 and not lhs) or (i == len(toks) - 1 and n in ("ΤΟΤΕ", "ΕΠΑΝΑΛΑΒΕ")) or \
                        (i > 0 and n in ("ΚΑΙ", "Η", "ΟΧΙ", "ΑΠΟ", "ΜΕΧΡΙ", "ΜΕ_ΒΗΜΑ", "DIV", "MOD")):
                    t = ("KW", n) + t[2:]
            fixed.append(t)
        toks = fixed
        # αντικατάσταση λέξεων-κλειδιών με κεφαλαία μορφή
        text = code
        for t in reversed(toks):
            if t[0] == "KW":
                text = text[:t[3]] + t[1] + text[t[4]:]
            elif t[0] == "OP" and code[t[3]:t[4]] == "←":
                text = text[:t[3]] + "<-" + text[t[4]:]
        text = text.strip()
        if text.startswith("&"):
            out.append(indent * (level + 1) + text + comment)
            continue
        first = toks[0][1] if toks and toks[0][0] == "KW" else None
        last = toks[-1][1] if toks and toks[-1][0] == "KW" else None
        kws = [t[1] for t in toks if t[0] == "KW"]

        if first in ("ΠΡΟΓΡΑΜΜΑ", "ΔΙΑΔΙΚΑΣΙΑ", "ΣΥΝΑΡΤΗΣΗ", "ΣΤΑΘΕΡΕΣ", "ΜΕΤΑΒΛΗΤΕΣ", "ΑΡΧΗ",
                     "ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ", "ΤΕΛΟΣ_ΔΙΑΔΙΚΑΣΙΑΣ", "ΤΕΛΟΣ_ΣΥΝΑΡΤΗΣΗΣ"):
            level, in_select = 0, []
            out.append((text + comment) if text else comment.strip())
            if first in ("ΣΤΑΘΕΡΕΣ", "ΜΕΤΑΒΛΗΤΕΣ", "ΑΡΧΗ"):
                level = 1
            continue
        if first in ("ΤΕΛΟΣ_ΑΝ", "ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ", "ΜΕΧΡΙΣ_ΟΤΟΥ"):
            level = max(1, level - 1)
        elif first in ("ΑΛΛΙΩΣ_ΑΝ", "ΑΛΛΙΩΣ"):
            level = max(1, level - 1)
        elif first == "ΠΕΡΙΠΤΩΣΗ":
            level = in_select[-1] + 1 if in_select else max(1, level - 1)
        elif first == "ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ":
            level = in_select.pop() if in_select else max(1, level - 2)

        out.append((indent * level + text + comment) if text else (indent * level + comment.strip() if comment.strip() else ""))

        if first == "ΕΠΙΛΕΞΕ":
            in_select.append(level)
            level += 1
        elif first == "ΠΕΡΙΠΤΩΣΗ":
            level += 1
        elif first in ("ΑΛΛΙΩΣ_ΑΝ", "ΑΛΛΙΩΣ") or last in OPEN_AFTER:
            level += 1
        elif first == "ΓΙΑ" or (first == "ΟΣΟ" and "ΕΠΑΝΑΛΑΒΕ" in kws):
            level += 1
        # μονογραμμικά ΑΝ ... ΤΟΤΕ ... ΤΕΛΟΣ_ΑΝ: καμία αλλαγή
        if "ΤΕΛΟΣ_ΑΝ" in kws and first == "ΑΝ":
            level -= 1 if last in OPEN_AFTER else 0
    return "\n".join(out).rstrip() + "\n"


# =================================================================== ΑΠΟΣΠΑΣΜΑΤΑ
def wrap_fragment(source):
    """Μετατρέπει απόσπασμα κώδικα (χωρίς ΠΡΟΓΡΑΜΜΑ/ΜΕΤΑΒΛΗΤΕΣ) σε πλήρες πρόγραμμα,
    μαντεύοντας τις δηλώσεις μεταβλητών από τη χρήση τους. Ο καθηγητής ελέγχει τους τύπους."""
    lines = source.replace("\r\n", "\n").strip("\n").split("\n")
    names, arrays, types = {}, {}, {}
    for n, raw in enumerate(lines, 1):
        toks = lex_line(strip_comment(raw), n, loose=True)
        for i, t in enumerate(toks):
            if t[0] != "ID":
                continue
            nxt = toks[i + 1] if i + 1 < len(toks) else None
            if nxt and nxt[0] == "OP" and nxt[1] == "(":
                continue                      # κλήση συνάρτησης
            key = norm(t[1])
            if key in BUILTINS:
                continue
            names.setdefault(key, t[1])
            if nxt and nxt[0] == "OP" and nxt[1] == "[":
                depth, commas = 0, 0
                for u in toks[i + 1:]:
                    if u[0] == "OP" and u[1] == "[":
                        depth += 1
                    elif u[0] == "OP" and u[1] == "]":
                        depth -= 1
                        if depth == 0:
                            break
                    elif u[0] == "OP" and u[1] == "," and depth == 1:
                        commas += 1
                arrays[key] = max(arrays.get(key, 1), commas + 1)
            # τύπος από εκχώρηση: όνομα <- έκφραση
            if i == 0 or toks[i - 1][0] == "NL":
                arrow = next((j for j, u in enumerate(toks) if u[0] == "OP" and u[1] == "<-"), None)
                if arrow is not None and i < arrow:
                    rhs = toks[arrow + 1:]
                    if any(u[0] == "STR" for u in rhs):
                        types[key] = "ΧΑΡΑΚΤΗΡΕΣ"
                    elif any(u[0] == "KW" and u[1] in ("ΑΛΗΘΗΣ", "ΨΕΥΔΗΣ") for u in rhs) or \
                            any(u[0] == "OP" and u[1] in ("=", "<>", "<", ">", "<=", ">=") for u in rhs):
                        types[key] = "ΛΟΓΙΚΕΣ"
                    elif any((u[0] == "OP" and u[1] == "/") or (u[0] == "NUM" and isinstance(u[1], float))
                             for u in rhs) and types.get(key) != "ΧΑΡΑΚΤΗΡΕΣ":
                        types[key] = "ΠΡΑΓΜΑΤΙΚΕΣ"
    groups = {}
    for key, disp in names.items():
        item = disp + (f"[{', '.join(['100'] * arrays[key])}]" if key in arrays else "")
        groups.setdefault(types.get(key, "ΑΚΕΡΑΙΕΣ"), []).append(item)
    out = ["ΠΡΟΓΡΑΜΜΑ Απόσπασμα"]
    if groups:
        out.append("ΜΕΤΑΒΛΗΤΕΣ")
        for typ in ("ΑΚΕΡΑΙΕΣ", "ΠΡΑΓΜΑΤΙΚΕΣ", "ΧΑΡΑΚΤΗΡΕΣ", "ΛΟΓΙΚΕΣ"):
            if typ in groups:
                out.append(f"  {typ}: {', '.join(groups[typ])}")
    out.append("ΑΡΧΗ")
    out.extend("  " + l for l in lines)
    out.append("ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ")
    return format_source("\n".join(out))


EXAMPLES = {
    "Μέσος όρος και μέγιστο": ("""ΠΡΟΓΡΑΜΜΑ Βαθμοί
ΣΤΑΘΕΡΕΣ
  Ν = 5
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: i, Σ, max
  ΠΡΑΓΜΑΤΙΚΕΣ: ΜΟ
  ΑΚΕΡΑΙΕΣ: Β[Ν]
ΑΡΧΗ
  Σ <- 0
  ΓΙΑ i ΑΠΟ 1 ΜΕΧΡΙ Ν
    ΔΙΑΒΑΣΕ Β[i]
    Σ <- Σ + Β[i]
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  max <- Β[1]
  ΓΙΑ i ΑΠΟ 2 ΜΕΧΡΙ Ν
    ΑΝ Β[i] > max ΤΟΤΕ
      max <- Β[i]
    ΤΕΛΟΣ_ΑΝ
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΜΟ <- Σ / Ν
  ΓΡΑΨΕ 'Μέσος όρος:', ΜΟ
  ΓΡΑΨΕ 'Μέγιστος:', max
ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ
""", "15 18 12 20 9"),
    "Ταξινόμηση ευθείας ανταλλαγής": ("""ΠΡΟΓΡΑΜΜΑ Φυσαλίδα
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: Α[6], i, j, temp
ΑΡΧΗ
  ΓΙΑ i ΑΠΟ 1 ΜΕΧΡΙ 6
    ΔΙΑΒΑΣΕ Α[i]
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΓΙΑ i ΑΠΟ 2 ΜΕΧΡΙ 6
    ΓΙΑ j ΑΠΟ 6 ΜΕΧΡΙ i ΜΕ_ΒΗΜΑ -1
      ΑΝ Α[j - 1] > Α[j] ΤΟΤΕ
        temp <- Α[j - 1]
        Α[j - 1] <- Α[j]
        Α[j] <- temp
      ΤΕΛΟΣ_ΑΝ
    ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΓΙΑ i ΑΠΟ 1 ΜΕΧΡΙ 6
    ΓΡΑΨΕ Α[i]
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ
""", "7 3 9 1 5 2"),
    "Δυαδική αναζήτηση": ("""ΠΡΟΓΡΑΜΜΑ Δυαδική
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: Π[8], i, x, αρχή, τέλος, μέση, θέση
  ΛΟΓΙΚΕΣ: βρέθηκε
ΑΡΧΗ
  ΓΙΑ i ΑΠΟ 1 ΜΕΧΡΙ 8
    Π[i] <- i * 5
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΔΙΑΒΑΣΕ x
  αρχή <- 1
  τέλος <- 8
  βρέθηκε <- ΨΕΥΔΗΣ
  ΟΣΟ αρχή <= τέλος ΚΑΙ βρέθηκε = ΨΕΥΔΗΣ ΕΠΑΝΑΛΑΒΕ
    μέση <- (αρχή + τέλος) DIV 2
    ΑΝ Π[μέση] = x ΤΟΤΕ
      βρέθηκε <- ΑΛΗΘΗΣ
      θέση <- μέση
    ΑΛΛΙΩΣ_ΑΝ x < Π[μέση] ΤΟΤΕ
      τέλος <- μέση - 1
    ΑΛΛΙΩΣ
      αρχή <- μέση + 1
    ΤΕΛΟΣ_ΑΝ
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΑΝ βρέθηκε ΤΟΤΕ
    ΓΡΑΨΕ 'Βρέθηκε στη θέση', θέση
  ΑΛΛΙΩΣ
    ΓΡΑΨΕ 'Δεν βρέθηκε'
  ΤΕΛΟΣ_ΑΝ
ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ
""", "30"),
    "Συνάρτηση και διαδικασία": ("""ΠΡΟΓΡΑΜΜΑ Υποπρογράμματα
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: α, β
ΑΡΧΗ
  ΔΙΑΒΑΣΕ α, β
  ΓΡΑΨΕ 'ΜΚΔ:', ΜΚΔ(α, β)
  ΚΑΛΕΣΕ Αντιμετάθεση(α, β)
  ΓΡΑΨΕ 'Μετά την αντιμετάθεση:', α, β
ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ

ΣΥΝΑΡΤΗΣΗ ΜΚΔ(χ, ψ): ΑΚΕΡΑΙΑ
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: χ, ψ, υ
ΑΡΧΗ
  ΟΣΟ ψ <> 0 ΕΠΑΝΑΛΑΒΕ
    υ <- χ MOD ψ
    χ <- ψ
    ψ <- υ
  ΤΕΛΟΣ_ΕΠΑΝΑΛΗΨΗΣ
  ΜΚΔ <- χ
ΤΕΛΟΣ_ΣΥΝΑΡΤΗΣΗΣ

ΔΙΑΔΙΚΑΣΙΑ Αντιμετάθεση(κ, λ)
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: κ, λ, τ
ΑΡΧΗ
  τ <- κ
  κ <- λ
  λ <- τ
ΤΕΛΟΣ_ΔΙΑΔΙΚΑΣΙΑΣ
""", "48 18"),
    "ΕΠΙΛΕΞΕ και ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ": ("""ΠΡΟΓΡΑΜΜΑ Μενού
ΜΕΤΑΒΛΗΤΕΣ
  ΑΚΕΡΑΙΕΣ: επιλογή, βαθμός
ΑΡΧΗ
  ΑΡΧΗ_ΕΠΑΝΑΛΗΨΗΣ
    ΔΙΑΒΑΣΕ βαθμός
    ΕΠΙΛΕΞΕ βαθμός
      ΠΕΡΙΠΤΩΣΗ 18..20
        ΓΡΑΨΕ 'Άριστα'
      ΠΕΡΙΠΤΩΣΗ 15..17
        ΓΡΑΨΕ 'Πολύ καλά'
      ΠΕΡΙΠΤΩΣΗ >= 10
        ΓΡΑΨΕ 'Καλά'
      ΠΕΡΙΠΤΩΣΗ ΑΛΛΙΩΣ
        ΓΡΑΨΕ 'Κάτω από τη βάση'
    ΤΕΛΟΣ_ΕΠΙΛΟΓΩΝ
  ΜΕΧΡΙΣ_ΟΤΟΥ βαθμός = 0
ΤΕΛΟΣ_ΠΡΟΓΡΑΜΜΑΤΟΣ
""", "19 12 16 0"),
}
