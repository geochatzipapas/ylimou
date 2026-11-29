"""Ειδικοί τύποι ερωτήσεων: αριθμητική απάντηση, αντιστοίχιση, συμπλήρωση κενών.

Αποθηκεύονται σε απλό κείμενο ώστε να διορθώνονται εύκολα και από την τράπεζα θεμάτων:

- num   (αριθμητική):  options = ["12.5", "1%", "m/s"]          → τιμή, ανοχή (% ή απόλυτη), μονάδα
- match (αντιστοίχιση): options = ["Α1 => Β1", "Α2 => Β2", "=> περισσευούμενο Β"]
- fill  (κενά):         στο κείμενο της ερώτησης, [[σωστή απάντηση]] ή [[απάντηση|εναλλακτική]]
"""
import random
import re
import unicodedata

BLANK_RE = re.compile(r"\[\[(.+?)\]\]")
GREEK = "αβγδεζηθικλμνξοπρστυφχψω"


# ------------------------------------------------------------------ αριθμοί
NUM_RE = re.compile(r"^([-+]?(?:\d+(?:[.,]\d+)*|[.,]\d+))"
                    r"(?:(?:[·*×x]10\^?\{?([-+]?\d+)\}?)|(?:/(\d+(?:[.,]\d+)?))|(?:[eE]([-+]?\d+)))?")


def _to_float(n):
    if n.count(",") == 1 and "." not in n:
        n = n.replace(",", ".")
    elif "," in n and "." in n:
        n = n.replace(".", "").replace(",", ".") if n.rfind(",") > n.rfind(".") else n.replace(",", "")
    elif n.count(",") > 1:
        n = n.replace(",", "")
    elif n.count(".") > 1:
        n = n.replace(".", "")
    return float(n)


def parse_number(s):
    """«12,5», «-3.2e4», «1/2», «2·10^3», «2×10^-3», «3,5 m/s» → float (ή None)."""
    if s is None:
        return None
    t = re.sub(r"\s+", "", str(s)).replace("−", "-").replace("$", "").replace("\\cdot", "·").replace("\\times", "×")
    m = NUM_RE.match(t)
    if not m:
        return None
    try:
        v = _to_float(m.group(1))
        if m.group(2):
            v *= 10 ** int(m.group(2))
        elif m.group(3):
            d = _to_float(m.group(3))
            v = v / d if d else None
        elif m.group(4):
            v *= 10 ** int(m.group(4))
        return v
    except (ValueError, OverflowError):
        return None


def fmt_number(v):
    if v is None:
        return "—"
    if v == int(v) and abs(v) < 1e15:
        return str(int(v))
    return f"{v:.6g}".replace(".", ",")


def num_spec(q):
    """(τιμή, ανοχή_ως_κείμενο, μονάδα)"""
    o = list(q.get("options") or []) + ["", "", ""]
    return parse_number(o[0]), (o[1] or "1%").strip(), o[2].strip()


def num_ok(q, ans):
    value, tol, _ = num_spec(q)
    got = parse_number(ans)
    if value is None or got is None:
        return False
    if tol.endswith("%"):
        t = abs(value) * (parse_number(tol[:-1]) or 0) / 100
    else:
        t = abs(parse_number(tol) or 0)
    return abs(got - value) <= max(t, 1e-9)


def num_answer_text(q):
    value, tol, unit = num_spec(q)
    t = f"{fmt_number(value)}{(' ' + unit) if unit else ''}"
    return t + (f" (ανοχή ±{tol})" if tol and tol not in ("0", "0%") else "")


# ------------------------------------------------------------------ αντιστοίχιση
def match_spec(q):
    """(ζεύγη [(αριστερό, δεξί)], στήλη Β με σταθερή ανακατεμένη σειρά)"""
    pairs, extra = [], []
    for line in q.get("options") or []:
        if "=>" not in line:
            continue
        a, b = (x.strip() for x in line.split("=>", 1))
        if a and b:
            pairs.append((a, b))
        elif b:
            extra.append(b)
    right = list(dict.fromkeys([b for _, b in pairs] + extra))
    random.Random(q.get("text", "") + "|".join(right)).shuffle(right)
    return pairs, right


def match_key(q):
    """Για κάθε στοιχείο της στήλης Α, η θέση του σωστού στη στήλη Β."""
    pairs, right = match_spec(q)
    return [right.index(b) for _, b in pairs]


def match_answer_text(q):
    pairs, right = match_spec(q)
    return ", ".join(f"{i}→{GREEK[right.index(b)]}" for i, (_, b) in enumerate(pairs, 1))


def match_table_md(q):
    pairs, right = match_spec(q)
    rows = ["| Στήλη Α | Στήλη Β |", "|---|---|"]
    for k in range(max(len(pairs), len(right))):
        a = f"{k + 1}. {pairs[k][0]}" if k < len(pairs) else ""
        b = f"{GREEK[k]}. {right[k]}" if k < len(right) else ""
        rows.append(f"| {a} | {b} |")
    return "\n".join(rows)


# ------------------------------------------------------------------ συμπλήρωση κενών
def blanks(text):
    """Λίστα με τις αποδεκτές απαντήσεις κάθε κενού."""
    return [[a.strip() for a in m.split("|") if a.strip()] for m in BLANK_RE.findall(text or "")]


def blank_text(text, numbered=True):
    """Το κείμενο με κενά «……(1)……» στη θέση των απαντήσεων."""
    n = iter(range(1, 1000))
    return BLANK_RE.sub(lambda m: f"……({next(n)})……" if numbered else "……………", text or "")


def answer_text(text):
    """Το κείμενο με τις σωστές απαντήσεις με έντονα."""
    return BLANK_RE.sub(lambda m: f"**{m.group(1).split('|')[0].strip()}**", text or "")


def norm_word(s):
    s = unicodedata.normalize("NFD", str(s or ""))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    s = re.sub(r"\s+", " ", s).strip().strip(".").upper()
    return s


def blank_ok(accepted, ans):
    if ans is None or str(ans).strip() == "":
        return False
    n = parse_number(ans)
    for a in accepted:
        if norm_word(a) == norm_word(ans):
            return True
        an = parse_number(a)
        if an is not None and n is not None and abs(an - n) <= 1e-9 * max(1, abs(an)):
            return True
    return False


def fill_answer_list(text):
    return ", ".join(f"({i}) {a[0]}" for i, a in enumerate(blanks(text), 1))


def plain_md(text):
    """Κείμενο χωρίς σήμανση (για <option>): οι τύποι γίνονται απλό κείμενο."""
    import mathtex
    t = re.sub(r"\$\$?(.+?)\$\$?", lambda m: mathtex.plain(m.group(1)), str(text or ""))
    return re.sub(r"[*`]", "", t)


# ------------------------------------------------------------------ κοινά
def is_structured(q):
    t = q.get("type")
    if t == "num":
        return num_spec(q)[0] is not None
    if t == "match":
        return bool(match_spec(q)[0])
    if t == "fill":
        return bool(blanks(q.get("text")))
    return False


def from_ai(q, raw):
    """Μετατροπή των πεδίων που επιστρέφει το AI στη μορφή κειμένου της εφαρμογής."""
    t = q["type"]
    if t == "num":
        v = raw.get("value")
        if v is None or parse_number(str(v)) is None:
            q["type"] = "exercise"
            return q
        q["options"] = [str(v), str(raw.get("tolerance") or "1%"), str(raw.get("unit") or "")]
    elif t == "match":
        pairs = raw.get("pairs") or []
        lines = []
        for p in pairs:
            if isinstance(p, (list, tuple)) and len(p) >= 2:
                lines.append(f"{p[0]} => {p[1]}")
            elif isinstance(p, dict):
                a, b = p.get("a") or p.get("left"), p.get("b") or p.get("right")
                if a and b:
                    lines.append(f"{a} => {b}")
        lines += [f"=> {x}" for x in (raw.get("extra") or [])]
        if not lines:
            q["type"] = "short"
        q["options"] = lines
    elif t == "fill" and not BLANK_RE.search(q["text"]):
        q["type"] = "short"
    return q
