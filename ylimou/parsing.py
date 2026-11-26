"""Ανάγνωση αρχείων ύλης (PDF / Word / TXT / MD) και διάσπαση σε κεφάλαια/ενότητες.

- Word: αν το έγγραφο έχει στυλ επικεφαλίδων, χρησιμοποιούνται μόνο αυτά (με αυτόματη αρίθμηση 1, 1.1, …).
- PDF (π.χ. σχολικά βιβλία): αφαιρούνται σελίδες περιεχομένων, κεφαλίδες/υποσέλιδα και αριθμοί σελίδων,
  και οι ενότητες εντοπίζονται από την αρίθμησή τους (2.1, 2.4.1, «3.4 | Στοίβα», …).
- Θέματα εξετάσεων: κάθε αρχείο γίνεται μία «ενότητα» με το πλήρες κείμενο.
"""
import os
import re
from collections import Counter

HEADING_CHAPTER = re.compile(r"^\s*(ΚΕΦΑΛΑΙΟ|Κεφάλαιο|ΕΝΟΤΗΤΑ|Ενότητα)\s+(\d+)\s*[:.\-–]?\s*(.*)$")
HEADING_NUMBERED = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([Α-ΩΆ-ΏA-Z«\"].{1,110})$")
DOTTED_HEADING = re.compile(r"^\s*(\d{1,2}(?:\.\d{1,2}){1,3})\.?\s*\|?\s*([Α-ΩΆ-ΏA-Z«\"][^\n]{1,110})$")
TOC_LINE = re.compile(r"\.{4,}\s*\d+\s*$|…{2,}\s*\d+\s*$")
TOC_CHAPTER = re.compile(r"^\s*(?:Ενότητα\s+|ΕΝΟΤΗΤΑ\s+|Κεφάλαιο\s+)?(\d{1,2})\.?\s+([^\d.…][^.…]{2,90}?)\s*[.…]{4,}\s*\d+\s*$")
MD_HEADING = re.compile(r"^(#{1,4})\s+(.+)$")


# ================================================================== κοινά
def clean_text(text):
    text = text.replace("­", "")
    text = re.sub(r"(\w)-\n(\w)", r"\1\2", text)          # συλλαβισμός στο τέλος γραμμής
    # συμπίεση κενών μέσα στη γραμμή, αλλά διατήρηση της εσοχής (κώδικας ΓΛΩΣΣΑΣ)
    text = "\n".join(re.match(r"^[ \t]*", l).group(0).replace("\t", "  ") + re.sub(r"[ \t]+", " ", l.strip())
                     for l in text.split("\n"))
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def code_tuple(code):
    return tuple(int(x) for x in code.split(".") if x)


def chunk_text(text, base_title, size=2500):
    paras = [p for p in text.split("\n\n") if p.strip()]
    chunks, buf = [], ""
    for p in paras:
        if len(buf) + len(p) > size and buf:
            chunks.append(buf)
            buf = ""
        buf += p + "\n\n"
    if buf.strip():
        chunks.append(buf)
    return [{"code": str(i + 1), "title": f"{base_title} – Μέρος {i + 1}", "level": 1, "content": c.strip()}
            for i, c in enumerate(chunks)]


# ================================================================== Word
def read_docx(path):
    """Παράγραφοι ΚΑΙ πίνακες με τη σειρά που εμφανίζονται. Επιστρέφει [(kind, text)], kind = h1..h4 | p."""
    import docx
    from docx.table import Table
    from docx.text.paragraph import Paragraph
    d = docx.Document(path)
    out = []
    for el in d.element.body.iterchildren():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag == "p":
            p = Paragraph(el, d)
            style = (p.style.name or "").lower() if p.style is not None else ""
            if style.startswith("toc"):
                continue
            m = re.search(r"(heading|επικεφαλίδα)\s*(\d)", style)
            if m and p.text.strip():
                out.append((f"h{m.group(2)}", p.text.strip()))
            elif style == "title" and p.text.strip():
                out.append(("h1", p.text.strip()))
            else:
                out.append(("p", p.text))
        elif tag == "tbl":
            t = Table(el, d)
            out.append(("p", ""))
            for i, row in enumerate(t.rows):
                cells = [c.text for c in row.cells]
                if len(cells) == 1:
                    out.append(("p", cells[0]))                  # πλαίσιο (π.χ. κώδικας)
                else:
                    out.append(("p", "| " + " | ".join(" ".join(c.split()) for c in cells) + " |"))
                    if i == 0:
                        out.append(("p", "|" + "---|" * len(cells)))
            out.append(("p", ""))
    return out


def split_styled(blocks):
    """Χρησιμοποιεί μόνο τις επικεφαλίδες στυλ Word, με αυτόματη ιεραρχική αρίθμηση."""
    # παράλειψη χειροκίνητου πίνακα περιεχομένων πριν από την πρώτη επικεφαλίδα
    first = next(i for i, b in enumerate(blocks) if b[0].startswith("h"))
    pre = clean_text("\n".join(t for _, t in blocks[:first]))
    sections, counters, cur = [], [0, 0, 0, 0], None
    for kind, text in blocks[first:]:
        if kind.startswith("h"):
            lvl = min(int(kind[1]), 4)
            counters[lvl - 1] += 1
            for j in range(lvl, 4):
                counters[j] = 0
            # κενά ενδιάμεσα επίπεδα (π.χ. h1 -> h3) μετρούν ως 1
            code = ".".join(str(c or 1) for c in counters[:lvl])
            cur = {"code": code, "title": text, "level": lvl, "lines": []}
            sections.append(cur)
        else:
            cur["lines"].append(text)
    result = [{"code": s["code"], "title": s["title"], "level": s["level"],
               "content": clean_text("\n".join(s["lines"]))} for s in sections]
    if pre and len(pre) > 400 and not re.search(r"Περιεχόμενα", pre[:200]):
        result.insert(0, {"code": "", "title": "Εισαγωγή", "level": 1, "content": pre})
    return result


# ================================================================== PDF
def read_pdf_pages(path):
    pages = []
    try:
        import pdfplumber
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                try:
                    pages.append(page.dedupe_chars().extract_text() or "")
                except Exception:  # noqa: BLE001
                    pages.append(page.extract_text() or "")
    except Exception:  # noqa: BLE001
        from pypdf import PdfReader
        pages = [(p.extract_text() or "") for p in PdfReader(path).pages]
    return pages


def _garbled(line):
    toks = line.split()
    if len(toks) < 6:
        return False
    singles = sum(1 for t in toks if len(t) <= 1)
    return singles / len(toks) > 0.45


def clean_pdf_pages(pages):
    """Αφαιρεί περιεχόμενα, επαναλαμβανόμενες κεφαλίδες/υποσέλιδα, αριθμούς σελίδων, «σκουπίδια».
    Επιστρέφει (σελίδες ως λίστες γραμμών, τίτλοι κεφαλαίων από τα περιεχόμενα)."""
    chapters = {}
    lines_per_page = [p.split("\n") for p in pages]
    # σελίδες περιεχομένων
    toc_pages = set()
    for i, ls in enumerate(lines_per_page):
        # σελίδα περιεχομένων ή πίνακας αντιστοίχισης ενοτήτων («1.1 Στοίβα 3.4»)
        if sum(1 for l in ls if TOC_LINE.search(l)) >= 3 or \
                sum(1 for l in ls if re.match(r"^\s*\d+(\.\d+)+\.?\s+\D.*\s\d+(\.\d+)+\s*$", l)) >= 3:
            toc_pages.add(i)
            for l in ls:
                m = TOC_CHAPTER.match(l)
                if m and m.group(1) not in chapters:
                    chapters[m.group(1)] = m.group(2).strip(" -–")
    # γραμμές που επαναλαμβάνονται σε πολλές σελίδες (κεφαλίδες/υποσέλιδα)
    freq = Counter()
    for ls in lines_per_page:
        for l in {l.strip() for l in ls[:3] + ls[-3:] if l.strip()}:
            freq[l] += 1
    limit = max(4, len(pages) * 0.08)
    repeated = {l for l, c in freq.items() if c >= limit and len(l) < 80}
    out = []
    for i, ls in enumerate(lines_per_page):
        if i in toc_pages:
            out.append([])
            continue
        keep = []
        for l in ls:
            s = l.strip()
            if not s or s in repeated:
                keep.append("") if not s else None
                continue
            if re.search(r"\.ind[db]\b|\bANAPTIXI\b|\d{1,2}/\d{1,2}/\d{2,4}\s+\d{1,2}:\d{2}", s):
                continue
            if re.fullmatch(r"[-–]?\s*\d{1,3}\s*[-–]?|[-–]\s*\d+\s*/\s*\d+\s*[-–]", s):
                continue
            if _garbled(s):
                continue
            keep.append(l)
        out.append(keep)
    return out, chapters


def split_pdf(pages, fallback_title):
    page_lines, chapters = clean_pdf_pages(pages)
    found, last = [], ()
    for pi, ls in enumerate(page_lines):
        for li, l in enumerate(ls):
            m = DOTTED_HEADING.match(l)
            if not m:
                continue
            title = m.group(2).strip()
            # γραμμές πινάκων αντιστοίχισης («Στοίβα 3.4») και ασκήσεις δεν είναι τίτλοι
            if re.search(r"\s\d+(\.\d+)+\s*$", title) or title[-1] in ".;:,·" or len(title.split()) > 14:
                continue
            ct = code_tuple(m.group(1))
            if ct <= last:
                continue
            found.append((pi, li, m.group(1), title))
            last = ct
    if len(found) < 3:
        text = clean_text("\n".join("\n".join(ls) for ls in page_lines))
        return split_sections([("p", l) for l in text.split("\n")], fallback_title)

    # κείμενο μεταξύ διαδοχικών τίτλων
    flat, index = [], {}
    for pi, ls in enumerate(page_lines):
        for li, l in enumerate(ls):
            index[(pi, li)] = len(flat)
            flat.append(l)
        flat.append("")
    sections, made_ch = [], set()
    pre = clean_text("\n".join(flat[:index[(found[0][0], found[0][1])]]))
    for k, (pi, li, code, title) in enumerate(found):
        start = index[(pi, li)] + 1
        end = index[(found[k + 1][0], found[k + 1][1])] if k + 1 < len(found) else len(flat)
        ch = code.split(".")[0]
        if ch not in made_ch:
            made_ch.add(ch)
            sections.append({"code": ch, "title": chapters.get(ch, f"Κεφάλαιο {ch}"), "level": 1, "content": ""})
        # τίτλος που συνεχίζει στην επόμενη γραμμή (π.χ. «Αλγόριθμοι + Δομές Δεδομένων =» / «Προγράμματα»)
        body = flat[start:end]
        if body and body[0].strip() and len(body[0].strip()) < 40 and not re.search(r"[.;:]$", title) and \
                (title.endswith(("=", "-", "και", "των", "της", "του")) or (body[0].strip()[:1].islower() and len(title) > 25)):
            title = f"{title} {body[0].strip()}"
            body = body[1:]
        sections.append({"code": code, "title": title, "level": min(code.count(".") + 1, 4),
                         "content": clean_text("\n".join(body))})
    # λίστες (π.χ. «διδακτέα ύλη») δεν χωρίζονται σε μικροσκοπικές ενότητες
    body_secs = [x for x in sections if x["content"]]
    if body_secs and sum(len(x["content"]) for x in body_secs) / len(body_secs) < 300:
        text = clean_text("\n".join("\n".join(ls) for ls in page_lines))
        return [{"code": "", "title": fallback_title, "level": 1, "content": text}]
    return sections


# ================================================================== TXT / MD
def read_text(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        raw = f.read().splitlines()
    out = []
    for l in raw:
        m = MD_HEADING.match(l)
        out.append((f"h{len(m.group(1))}", m.group(2).strip()) if m else ("p", l))
    return out


# ================================================================== γενική διάσπαση (χωρίς στυλ)
def _detect_heading(kind, text):
    t = text.strip()
    if not t:
        return None
    if kind.startswith("h"):
        m = HEADING_NUMBERED.match(t)
        if m:
            return (m.group(1).count(".") + 1, m.group(1), m.group(2).strip())
        return (int(kind[1]), "", t)
    if len(t) > 120:
        return None
    m = HEADING_CHAPTER.match(t)
    if m:
        return (1, m.group(2), (m.group(3) or f"Κεφάλαιο {m.group(2)}").strip())
    m = HEADING_NUMBERED.match(t)
    if m:
        title = m.group(2).strip()
        if title[-1] in ".;:,·" or len(title.split()) > 12 or "." not in m.group(1) and len(title.split()) > 8:
            return None
        if title.lower().startswith(("να ", "δίνεται", "δίνονται", "γράψτε", "γράψε")):
            return None
        return (m.group(1).count(".") + 1, m.group(1), title)
    return None


def split_sections(blocks, fallback_title="Ύλη"):
    sections, current, preamble = [], None, []
    for kind, text in blocks:
        h = _detect_heading(kind, text)
        if h:
            level, code, title = h
            current = {"code": code, "title": title, "level": min(level, 4), "lines": []}
            sections.append(current)
        elif current is None:
            preamble.append(text)
        else:
            current["lines"].append(text)
    result = []
    pre = clean_text("\n".join(preamble))
    if pre and len(pre) > 200:
        result.append({"code": "", "title": "Εισαγωγή", "level": 1, "content": pre})
    for s in sections:
        result.append({"code": s["code"], "title": s["title"], "level": s["level"],
                       "content": clean_text("\n".join(s["lines"]))})
    if not sections:
        full = pre or clean_text("\n".join(t for _, t in blocks))
        result = chunk_text(full, fallback_title)
    return result


# ================================================================== είσοδος
def parse_file(path, display_name=None):
    name = display_name or os.path.basename(path)
    title = os.path.splitext(name)[0]
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return split_pdf(read_pdf_pages(path), title)
    if ext == ".docx":
        blocks = read_docx(path)
        if sum(1 for k, _ in blocks if k.startswith("h")) >= 2:
            return split_styled(blocks)
        return split_sections(blocks, title)
    if ext in (".txt", ".md"):
        return split_sections(read_text(path), title)
    raise ValueError("Υποστηρίζονται αρχεία .pdf, .docx, .txt, .md")


# ================================================================== θέματα εξετάσεων
MONTHS = {"01": "Ιανουαρίου", "02": "Φεβρουαρίου", "03": "Μαρτίου", "04": "Απριλίου", "05": "Μαΐου",
          "06": "Ιουνίου", "07": "Ιουλίου", "08": "Αυγούστου", "09": "Σεπτεμβρίου", "10": "Οκτωβρίου",
          "11": "Νοεμβρίου", "12": "Δεκεμβρίου"}
EXAM_TAGS = [("ΗΜΕΡ-ΕΣΠΕΡ", "Ημερήσια & Εσπερινά"), ("ΗΜΕΡ", "Ημερήσια"), ("ΕΣΠΕΡ", "Εσπερινά"),
             ("Ομογενών", "Ομογενών")]


def exam_title(filename):
    """«2026-06-05-ΗΜΕΡ-ΕΣΠΕΡ.pdf» -> («2026», «5 Ιουνίου 2026 · Ημερήσια & Εσπερινά»)."""
    base = os.path.splitext(os.path.basename(filename))[0]
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[\s-]*(.*)$", base)
    if not m:
        return "", base
    year, mon, day, rest = m.groups()
    kind = next((label for key, label in EXAM_TAGS if key in rest), rest)
    extra = []
    if "Επαν" in rest:
        extra.append("Επαναληπτικές")
    if "Νέο" in rest:
        extra.append("Νέο σύστημα")
    if "Παλαιό" in rest:
        extra.append("Παλαιό σύστημα")
    t = f"{int(day)} {MONTHS.get(mon, mon)} {year} · {kind}" + (f" · {', '.join(extra)}" if extra else "")
    return year, t


def parse_exam(path, display_name=None, text=None):
    """Ένα αρχείο θεμάτων = μία ενότητα με κωδικό το έτος."""
    name = display_name or os.path.basename(path)
    year, title = exam_title(name)
    if text is None:
        ext = os.path.splitext(path)[1].lower()
        if ext == ".pdf":
            text = "\n".join(read_pdf_pages(path))
        elif ext == ".docx":
            text = "\n".join(t for _, t in read_docx(path))
        else:
            text = "\n".join(t for _, t in read_text(path))
    text = re.sub(r"^.*(ΑΡΧΗ|ΤΕΛΟΣ) \d+ΗΣ (ΣΕΛΙΔΑΣ|ΑΠΟ \d+ ΣΕΛΙΔΕΣ).*$", "", text, flags=re.M)
    return [{"code": year, "title": title, "level": 1, "content": clean_text(text)}]
