"""Μαθηματικοί τύποι: LaTeX → εξισώσεις Word (OMML) και → απλό κείμενο.

Υποστηρίζει ό,τι χρειάζονται τα μαθήματα του Λυκείου: κλάσματα, δυνάμεις/δείκτες, ρίζες, παρενθέσεις \\left \\right,
ελληνικά γράμματα, σύμβολα (≤ ≥ ≠ ≈ ∞ → ⇒ …), συναρτήσεις (sin, ln, lim…), Σ ∫ ∏ με όρια, διανύσματα και τόνους
(\\vec, \\bar, \\hat), \\text{}, πίνακες/συστήματα (pmatrix, cases, aligned) και χημικούς τύπους \\ce{} (mhchem).
Ό,τι δεν αναγνωρίζεται εμφανίζεται ως κείμενο, ώστε να μη χάνεται τίποτα.
"""
import re
from xml.sax.saxutils import escape

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"

GREEK = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "vartheta": "ϑ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν",
    "xi": "ξ", "pi": "π", "varpi": "ϖ", "rho": "ρ", "varrho": "ϱ", "sigma": "σ", "varsigma": "ς", "tau": "τ",
    "upsilon": "υ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ",
    "Upsilon": "Υ", "Phi": "Φ", "Psi": "Ψ", "Omega": "Ω",
}
SYMBOLS = {
    "cdot": "·", "times": "×", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤", "geq": "≥", "ge": "≥",
    "neq": "≠", "ne": "≠", "approx": "≈", "simeq": "≃", "sim": "∼", "equiv": "≡", "propto": "∝",
    "infty": "∞", "to": "→", "rightarrow": "→", "leftarrow": "←", "Rightarrow": "⇒", "Leftarrow": "⇐",
    "Leftrightarrow": "⇔", "leftrightarrow": "↔", "iff": "⇔", "implies": "⇒", "mapsto": "↦",
    "rightleftharpoons": "⇌", "uparrow": "↑", "downarrow": "↓", "in": "∈", "notin": "∉", "subset": "⊂",
    "subseteq": "⊆", "supset": "⊃", "cup": "∪", "cap": "∩", "emptyset": "∅", "varnothing": "∅",
    "forall": "∀", "exists": "∃", "neg": "¬", "lnot": "¬", "land": "∧", "wedge": "∧", "lor": "∨", "vee": "∨",
    "partial": "∂", "nabla": "∇", "angle": "∠", "perp": "⊥", "parallel": "∥", "degree": "°", "circ": "∘",
    "cdots": "⋯", "ldots": "…", "dots": "…", "vdots": "⋮", "prime": "′", "ell": "ℓ", "hbar": "ℏ",
    "mathbb{R}": "ℝ", "langle": "⟨", "rangle": "⟩", "lfloor": "⌊", "rfloor": "⌋", "lceil": "⌈", "rceil": "⌉",
    "{": "{", "}": "}", "%": "%", "$": "$", "&": "&", "#": "#", "_": "_", ",": " ", ";": " ", ":": " ",
    "!": "", " ": " ", "quad": "  ", "qquad": "    ", "|": "‖", "triangle": "△", "star": "⋆", "ast": "∗",
}
BB = {"R": "ℝ", "N": "ℕ", "Z": "ℤ", "Q": "ℚ", "C": "ℂ"}
FUNCS = {"sin", "cos", "tan", "cot", "sec", "csc", "arcsin", "arccos", "arctan", "sinh", "cosh", "tanh",
         "ln", "log", "exp", "lim", "max", "min", "sup", "inf", "det", "deg", "gcd", "arg", "dim", "ker", "mod"}
NARY = {"sum": "∑", "prod": "∏", "int": "∫", "iint": "∬", "oint": "∮", "bigcup": "⋃", "bigcap": "⋂"}
ACCENTS = {"vec": "\u20d7", "overrightarrow": "\u20d7", "hat": "\u0302", "widehat": "\u0302", "tilde": "\u0303",
           "widetilde": "\u0303", "dot": "\u0307", "ddot": "\u0308"}
BARS = {"bar", "overline", "underline"}
STYLE_CMDS = {"text", "textrm", "mathrm", "operatorname", "mbox", "textbf", "mathbf", "boldsymbol", "mathit",
              "textit", "mathcal", "mathsf", "texttt"}
DELIMS = {"(": "(", ")": ")", "[": "[", "]": "]", "\\{": "{", "\\}": "}", "|": "|", "\\|": "‖", ".": "",
          "\\langle": "⟨", "\\rangle": "⟩", "\\lfloor": "⌊", "\\rfloor": "⌋", "\\lceil": "⌈", "\\rceil": "⌉"}
TOKEN = re.compile(r"\\[a-zA-Z]+\*?|\\.|\d+(?:[.,]\d+)?|\s+|.", re.S)


# =================================================================== ανάλυση
class P:
    def __init__(self, tex):
        self.t = [x for x in TOKEN.findall(tex)]
        self.i = 0

    def peek(self):
        while self.i < len(self.t) and self.t[self.i].isspace():
            self.i += 1
        return self.t[self.i] if self.i < len(self.t) else None

    def next(self):
        tok = self.peek()
        self.i += 1
        return tok

    def raw_group(self):
        """Περιεχόμενο {...} ως ακατέργαστο κείμενο (για \\text, \\ce)."""
        if self.peek() != "{":
            return self.next() or ""
        self.i += 1
        depth, out = 1, []
        while self.i < len(self.t):
            tok = self.t[self.i]
            self.i += 1
            if tok == "{":
                depth += 1
            elif tok == "}":
                depth -= 1
                if depth == 0:
                    break
            out.append(tok)
        return "".join(out)

    def opt_arg(self):
        if self.peek() != "[":
            return None
        self.i += 1
        out = []
        while self.peek() not in (None, "]"):
            out.append(self.atom())
        self.next()
        return [x for x in out if x]

    def group(self):
        """Ένα όρισμα: {λίστα} ή ένα άτομο."""
        if self.peek() == "{":
            self.i += 1
            return self.seq(end="}")
        a = self.atom()
        return [a] if a else []

    def seq(self, end=None, stops=()):
        out = []
        while True:
            tok = self.peek()
            if tok is None:
                return out
            if tok == end:
                self.i += 1
                return out
            if tok in stops:
                return out
            if tok in ("^", "_"):
                self.i += 1
                base = out.pop() if out else ("t", "", "n")
                arg = self.group()
                sub = sup = None
                if tok == "_":
                    sub = arg
                else:
                    sup = arg
                if self.peek() in ("^", "_") and self.peek() != tok:
                    t2 = self.next()
                    if t2 == "_":
                        sub = self.group()
                    else:
                        sup = self.group()
                if base[0] == "nary":
                    out.append(("nary", base[1], sub, sup))
                elif base[0] == "sxx":
                    out.append(("sxx", base[1], sub or base[2], sup or base[3]))
                else:
                    out.append(("sxx", base, sub, sup))
                continue
            a = self.atom()
            if a is not None:
                out.append(a)

    def env(self, name):
        rows, row, cell = [], [], []
        while True:
            tok = self.peek()
            if tok is None:
                break
            if tok == "\\end":
                self.i += 1
                self.raw_group()
                break
            if tok == "&":
                self.i += 1
                row.append(cell)
                cell = []
                continue
            if tok == "\\\\":
                self.i += 1
                row.append(cell)
                rows.append(row)
                row, cell = [], []
                continue
            cell.extend(self.seq(stops=("&", "\\\\", "\\end")))
        if cell or row:
            row.append(cell)
            rows.append(row)
        rows = [r for r in rows if any(c for c in r)]
        if name in ("aligned", "align", "align*", "gathered", "split", "eqnarray"):
            return ("eqarr", [sum(r, []) for r in rows])
        m = ("matrix", rows)
        wrap = {"pmatrix": ("(", ")"), "bmatrix": ("[", "]"), "vmatrix": ("|", "|"), "Bmatrix": ("{", "}"),
                "cases": ("{", ""), "array": ("", "")}.get(name)
        return ("delim", wrap[0], wrap[1], [m]) if wrap and (wrap[0] or wrap[1]) else m

    def atom(self):
        tok = self.next()
        if tok is None or tok == "}":
            return None
        if tok == "{":
            return ("grp", self.seq(end="}"))
        if tok[0].isdigit():
            return ("t", tok, "n")
        if not tok.startswith("\\"):
            if tok.isalpha():
                return ("t", tok, "i" if tok.isascii() else "n")
            return ("t", {"'": "′", "*": "∗", "-": "−"}.get(tok, tok), "n")
        c = tok[1:]
        if c in ("frac", "dfrac", "tfrac", "cfrac"):
            return ("frac", self.group(), self.group())
        if c == "binom":
            return ("delim", "(", ")", [("matrix", [[self.group()], [self.group()]])])
        if c == "sqrt":
            deg = self.opt_arg()
            return ("sqrt", deg, self.group())
        if c in GREEK:
            return ("t", GREEK[c], "i" if c[0].islower() else "n")
        if c == "mathbb":
            v = self.raw_group().strip()
            return ("t", BB.get(v, v), "n")
        if c in SYMBOLS:
            return ("t", SYMBOLS[c], "n")
        if c in FUNCS:
            return ("t", c, "f")
        if c in NARY:
            return ("nary", NARY[c], None, None)
        if c in ACCENTS:
            return ("acc", ACCENTS[c], self.group())
        if c in BARS:
            return ("bar", "bot" if c == "underline" else "top", self.group())
        if c in STYLE_CMDS:
            v = self.raw_group()
            if c in ("text", "textrm", "mbox", "operatorname", "textbf", "texttt"):
                return ("t", v, "b" if c == "textbf" else "n")
            return ("grp", P(v).seq())
        if c == "ce":
            return ("grp", chem(self.raw_group()))
        if c == "left":
            o = self.next() or ""
            body = self.seq(stops=("\\right",))
            self.next()
            cl = self.next() or ""
            return ("delim", DELIMS.get(o, o), DELIMS.get(cl, cl), body)
        if c in ("right", "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "displaystyle",
                 "textstyle", "limits", "nolimits", "middle"):
            return None
        if c == "begin":
            return self.env(self.raw_group())
        if c == "\\":
            return ("t", " ", "n")
        if c in ("{", "}"):
            return ("t", c, "n")
        if c in ("xrightarrow", "overset", "stackrel"):
            top = self.group()
            body = self.group() if c != "xrightarrow" else [("t", "→", "n")]
            return ("sxx", ("grp", body), None, top)
        return ("t", c, "n")


def chem(src):
    """\\ce{...} (mhchem): δείκτες, φορτία, βέλη αντίδρασης."""
    out = []
    s = src.replace("<=>", "⇌").replace("<->", "↔").replace("->", "→").replace("<-", "←")
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "^":
            m = re.match(r"\^\{([^}]*)\}|\^([0-9]*[+\-])", s[i:])
            if m:
                base = out.pop() if out else ("t", "", "n")
                out.append(("sxx", base, None, [("t", m.group(1) or m.group(2), "n")]))
                i += m.end()
                continue
        if ch.isdigit() and out and out[-1][0] == "t" and (out[-1][1][-1:].isalpha() or out[-1][1] == ")"):
            m = re.match(r"\d+", s[i:])
            base = out.pop()
            out.append(("sxx", base, [("t", m.group(0), "n")], None))
            i += m.end()
            continue
        if ch in "+-" and out and out[-1][0] in ("t", "sxx") and i + 1 < len(s) and s[i + 1] in " )}" \
                and not (i > 0 and s[i - 1] == " "):
            base = out.pop()
            out.append(("sxx", base, None, [("t", ch, "n")]))
            i += 1
            continue
        if ch == " ":
            out.append(("t", " ", "n"))
        else:
            m = re.match(r"[A-Z][a-z]?", s[i:])
            if m:
                out.append(("t", m.group(0), "n"))
                i += m.end()
                continue
            out.append(("t", "−" if ch == "-" else ch, "n"))
        i += 1
    return out


def parse(tex):
    return P(tex or "").seq()


# =================================================================== → OMML
def _run(text, style):
    if not text:
        return ""
    rpr = {"n": '<m:rPr><m:sty m:val="p"/></m:rPr>', "f": '<m:rPr><m:sty m:val="p"/></m:rPr>',
           "b": '<m:rPr><m:sty m:val="b"/></m:rPr>'}.get(style, "")
    return f'<m:r>{rpr}<m:t xml:space="preserve">{escape(text)}</m:t></m:r>'


def _e(nodes, tag="m:e"):
    return f"<{tag}>{omml_nodes(nodes)}</{tag}>"


def omml_nodes(nodes):
    out = []
    for n in nodes or []:
        k = n[0]
        if k == "t":
            out.append(_run(n[1], n[2]))
        elif k == "grp":
            out.append(omml_nodes(n[1]))
        elif k == "frac":
            out.append(f"<m:f>{_e(n[1], 'm:num')}{_e(n[2], 'm:den')}</m:f>")
        elif k == "sqrt":
            if n[1]:
                out.append(f"<m:rad>{_e(n[1], 'm:deg')}{_e(n[2])}</m:rad>")
            else:
                out.append(f'<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/>{_e(n[2])}</m:rad>')
        elif k == "sxx":
            base, sub, sup = n[1], n[2], n[3]
            if sub is not None and sup is not None:
                out.append(f"<m:sSubSup>{_e([base])}{_e(sub, 'm:sub')}{_e(sup, 'm:sup')}</m:sSubSup>")
            elif sub is not None:
                out.append(f"<m:sSub>{_e([base])}{_e(sub, 'm:sub')}</m:sSub>")
            else:
                out.append(f"<m:sSup>{_e([base])}{_e(sup, 'm:sup')}</m:sSup>")
        elif k == "nary":
            props = f'<m:naryPr><m:chr m:val="{n[1]}"/>' + \
                    ('<m:subHide m:val="1"/>' if n[2] is None else "") + \
                    ('<m:supHide m:val="1"/>' if n[3] is None else "") + "</m:naryPr>"
            out.append(f"<m:nary>{props}{_e(n[2] or [], 'm:sub')}{_e(n[3] or [], 'm:sup')}<m:e/></m:nary>")
        elif k == "acc":
            out.append(f'<m:acc><m:accPr><m:chr m:val="{n[1]}"/></m:accPr>{_e(n[2])}</m:acc>')
        elif k == "bar":
            out.append(f'<m:bar><m:barPr><m:pos m:val="{n[1]}"/></m:barPr>{_e(n[2])}</m:bar>')
        elif k == "delim":
            out.append(f'<m:d><m:dPr><m:begChr m:val="{escape(n[1])}"/><m:endChr m:val="{escape(n[2])}"/></m:dPr>'
                       f"{_e(n[3])}</m:d>")
        elif k == "matrix":
            cols = max((len(r) for r in n[1]), default=1)
            rows = "".join("<m:mr>" + "".join(_e(c) for c in r) + "<m:e/>" * (cols - len(r)) + "</m:mr>"
                           for r in n[1])
            mpr = (f'<m:mPr><m:mcs><m:mc><m:mcPr><m:count m:val="{cols}"/><m:mcJc m:val="center"/></m:mcPr>'
                   "</m:mc></m:mcs></m:mPr>")
            out.append(f"<m:m>{mpr}{rows}</m:m>")
        elif k == "eqarr":
            out.append("<m:eqArr>" + "".join(_e(r) for r in n[1]) + "</m:eqArr>")
    return "".join(out)


def omml(tex, display=False):
    """XML OMML (με δηλωμένα namespaces) για python-docx."""
    body = f'<m:oMath xmlns:m="{M_NS}" xmlns:w="{W_NS}">{omml_nodes(parse(tex))}</m:oMath>'
    if display:
        return (f'<m:oMathPara xmlns:m="{M_NS}" xmlns:w="{W_NS}"><m:oMathParaPr><m:jc m:val="center"/>'
                f'</m:oMathParaPr>{body}</m:oMathPara>')
    return body


# =================================================================== → απλό κείμενο
def plain_nodes(nodes):
    out = []
    for n in nodes or []:
        k = n[0]
        if k == "t":
            out.append(n[1] + (" " if n[2] == "f" else ""))
        elif k == "grp":
            out.append(plain_nodes(n[1]))
        elif k == "frac":
            a, b = plain_nodes(n[1]), plain_nodes(n[2])
            out.append(f"({a})/({b})" if len(a) > 1 or len(b) > 1 else f"{a}/{b}")
        elif k == "sqrt":
            out.append(("∛" if plain_nodes(n[1] or []) == "3" else "√") + f"({plain_nodes(n[2])})")
        elif k == "sxx":
            s = plain_nodes([n[1]])
            if n[2] is not None:
                s += "_" + plain_nodes(n[2])
            if n[3] is not None:
                s += "^" + plain_nodes(n[3])
            out.append(s)
        elif k == "nary":
            out.append(n[1] + ("_" + plain_nodes(n[2]) if n[2] else "") + ("^" + plain_nodes(n[3]) if n[3] else "") + " ")
        elif k in ("acc", "bar"):
            out.append(plain_nodes(n[2]))
        elif k == "delim":
            out.append(n[1] + plain_nodes(n[3]) + n[2])
        elif k == "matrix":
            out.append("; ".join(", ".join(plain_nodes(c) for c in r) for r in n[1]))
        elif k == "eqarr":
            out.append("; ".join(plain_nodes(r) for r in n[1]))
    return "".join(out)


def plain(tex):
    return plain_nodes(parse(tex))
