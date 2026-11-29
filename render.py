"""Μετατροπή του απλού Markdown της εφαρμογής σε HTML και σε Word (.docx)."""
import html
import io
import re

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import parse_xml
from docx.shared import Pt, RGBColor, Cm

import mathtex


# ------------------------------------------------------------------ ανάλυση σε blocks
def parse_blocks(md):
    lines = (md or "").replace("\r\n", "\n").split("\n")
    blocks, para, i = [], [], 0

    def flush():
        if para:
            blocks.append(("p", " ".join(x.strip() for x in para)))
            para.clear()

    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if s.startswith("$$") or s.startswith("\\["):
            # τύπος σε δική του γραμμή: $$ ... $$ ή \[ ... \]
            flush()
            close = "$$" if s.startswith("$$") else "\\]"
            body = s[2:]
            while close not in body and i + 1 < len(lines):
                i += 1
                body += "\n" + lines[i]
            tex, _, rest = body.partition(close)
            blocks.append(("math", tex.strip()))
            if rest.strip():
                para.append(rest)
        elif s.startswith("```"):
            flush()
            code = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code.append(lines[i])
                i += 1
            blocks.append(("code", "\n".join(code)))
        elif not s:
            flush()
        elif re.match(r"^#{1,4}\s", s):
            flush()
            level = len(s.split()[0])
            blocks.append((f"h{level}", s[level:].strip()))
        elif s.startswith("|"):
            flush()
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                r = lines[i].strip().strip("|")
                if not re.match(r"^[\s:\-|]+$", r):
                    rows.append([c.strip() for c in r.split("|")])
                i += 1
            blocks.append(("table", rows))
            continue
        elif re.match(r"^\s*[-*•]\s+", line):
            flush()
            indent = (len(line) - len(line.lstrip())) // 2
            blocks.append(("li", (indent, re.sub(r"^\s*[-*•]\s+", "", line))))
        elif re.match(r"^\s*\d+[.)]\s+", line):
            flush()
            m = re.match(r"^\s*(\d+)[.)]\s+(.*)$", line)
            blocks.append(("ol", (int(m.group(1)), m.group(2))))
        elif re.match(r"^-{3,}$", s):
            flush()
            blocks.append(("hr", ""))
        elif not para and blocks and blocks[-1][0] in ("li", "ol") and line[:1] in (" ", "\t"):
            # συνέχεια του προηγούμενου στοιχείου λίστας (γραμμή με εσοχή)
            kind, (a, text) = blocks[-1]
            blocks[-1] = (kind, (a, text + " " + s))
        else:
            para.append(line)
        i += 1
    flush()
    return blocks


# Μαθηματικά: $...$ (όχι «5$» ή «$ 5»), \(...\), $$...$$ μέσα σε γραμμή
MATH_RE = r"\$\$[^$]+\$\$|\$[^$\s](?:[^$\n]*?[^$\s\\])?\$(?!\d)|\\\(.+?\\\)"
INLINE = re.compile(r"(" + MATH_RE + r"|`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)")


def _math_tex(part):
    if part.startswith("$$"):
        return part[2:-2]
    if part.startswith("$"):
        return part[1:-1]
    return part[2:-2]


def inline_parts(text):
    """[(text, style)] όπου style ∈ {'', 'b', 'i', 'code'}"""
    out = []
    for part in INLINE.split(text):
        if not part:
            continue
        if re.fullmatch(MATH_RE, part, re.S):
            out.append((_math_tex(part).strip(), "math"))
        elif part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append((part[1:-1], "code"))
        elif part.startswith("**") and part.endswith("**") and len(part) > 4:
            out.append((part[2:-2], "b"))
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            out.append((part[1:-1], "i"))
        else:
            out.append((part, ""))
    return out


# ------------------------------------------------------------------ HTML
def inline_html(text):
    tags = {"b": "strong", "i": "em", "code": "code"}
    out = []
    for t, s in inline_parts(text):
        if s == "math":
            out.append(math_html(t))
        else:
            out.append(f"<{tags[s]}>{html.escape(t)}</{tags[s]}>" if s else html.escape(t))
    return "".join(out)


def math_html(tex, display=False):
    """Ο τύπος σχεδιάζεται στον browser με KaTeX· μέχρι τότε (ή χωρίς JS) φαίνεται ως απλό κείμενο."""
    tag = "div" if display else "span"
    return (f'<{tag} class="math{" display" if display else ""}" data-tex="{html.escape(tex)}">'
            f"{html.escape(mathtex.plain(tex))}</{tag}>")


def to_html(md):
    out, list_open = [], None
    for kind, val in parse_blocks(md):
        want = "ul" if kind == "li" else "ol" if kind == "ol" else None
        if list_open and list_open != want:
            out.append(f"</{list_open}>")
            list_open = None
        if want and not list_open:
            out.append(f"<{want}>")
            list_open = want
        if kind in ("h1", "h2", "h3", "h4"):
            out.append(f"<{kind}>{inline_html(val)}</{kind}>")
        elif kind == "p":
            out.append(f"<p>{inline_html(val)}</p>")
        elif kind == "code":
            out.append(f"<pre><code>{html.escape(val)}</code></pre>")
        elif kind == "math":
            out.append(math_html(val, display=True))
        elif kind == "li":
            indent, text = val
            out.append(f'<li style="margin-left:{indent * 1.2}em">{inline_html(text)}</li>')
        elif kind == "ol":
            out.append(f"<li value=\"{val[0]}\">{inline_html(val[1])}</li>")
        elif kind == "table":
            rows = "".join(
                "<tr>" + "".join(f"<{'th' if r == 0 else 'td'}>{inline_html(c)}</{'th' if r == 0 else 'td'}>"
                                 for c in row) + "</tr>"
                for r, row in enumerate(val))
            out.append(f"<table>{rows}</table>")
        elif kind == "hr":
            out.append("<hr>")
    if list_open:
        out.append(f"</{list_open}>")
    return "\n".join(out)


# ------------------------------------------------------------------ Word
def add_math(paragraph, tex, display=False):
    try:
        paragraph._p.append(parse_xml(mathtex.omml(tex, display)))
    except Exception:          # σε κάθε περίπτωση να μη χαθεί ο τύπος
        paragraph.add_run(mathtex.plain(tex)).italic = True


def _runs(paragraph, text, base_bold=False):
    for t, s in inline_parts(text):
        if s == "math":
            add_math(paragraph, t)
            continue
        run = paragraph.add_run(t)
        run.bold = base_bold or s == "b"
        run.italic = s == "i"
        if s == "code":
            run.font.name = "Consolas"


def to_docx(md, school_name=""):
    doc = Document()
    sec = doc.sections[0]
    sec.left_margin = sec.right_margin = Cm(2)
    sec.top_margin = sec.bottom_margin = Cm(1.8)
    st = doc.styles["Normal"]
    st.font.name = "Calibri"
    st.font.size = Pt(11)
    if school_name:
        hp = sec.header.paragraphs[0]
        hp.text = school_name
        hp.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        for r in hp.runs:
            r.font.size = Pt(9)
            r.font.color.rgb = RGBColor(0x66, 0x66, 0x66)

    for kind, val in parse_blocks(md):
        if kind in ("h1", "h2", "h3", "h4"):
            level = int(kind[1])
            h = doc.add_heading(level=min(level, 3) if level > 1 else 0)
            _runs(h, val)
            if level == 1:
                h.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif kind == "p":
            _runs(doc.add_paragraph(), val)
        elif kind == "math":
            add_math(doc.add_paragraph(), val, display=True)
        elif kind == "code":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.8)
            r = p.add_run(val)
            r.font.name = "Consolas"
            r.font.size = Pt(10)
        elif kind == "li":
            indent, text = val
            p = doc.add_paragraph(style="List Bullet" if indent == 0 else "List Bullet 2")
            _runs(p, text)
        elif kind == "ol":
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.6)
            _runs(p, f"{val[0]}. {val[1]}")
        elif kind == "table" and val:
            cols = max(len(r) for r in val)
            t = doc.add_table(rows=len(val), cols=cols)
            t.style = "Table Grid"
            for ri, row in enumerate(val):
                for ci, c in enumerate(row):
                    cell = t.cell(ri, ci)
                    cell.text = ""
                    _runs(cell.paragraphs[0], c, base_bold=ri == 0)
        elif kind == "hr":
            doc.add_paragraph("_" * 60)
    buf = io.BytesIO()
    doc.save(buf)
    buf.seek(0)
    return buf
