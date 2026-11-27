"""Convert the PayGuard report markdown files into Word documents.

The two reports live in reports/markdown/*.md and are built with plain
python-docx so the result opens cleanly in Word, LibreOffice or Google Docs:
A4 pages, styled headings, real Word tables, shaded code/diagram blocks and a
footer with page numbers.

Usage (from the payguard folder, with the virtual environment active):
    python scripts/build_reports_docx.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

ROOT = Path(__file__).resolve().parent.parent
MD_DIR = ROOT / "reports" / "markdown"
OUT_DIR = ROOT / "reports" / "docx"

BODY_FONT = "Calibri"
HEAD_FONT = "Cambria"
MONO_FONT = "Consolas"
ACCENT = RGBColor(0x1F, 0x3A, 0x5F)
MUTED = RGBColor(0x60, 0x60, 0x60)

INLINE = re.compile(r"(\*\*.+?\*\*|\*[^*\n]+?\*|`[^`\n]+?`)")
HEAD_RE = re.compile(r"^(#{1,3})\s+(.*)$")
LIST_RE = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")
SEP_ROW = re.compile(r"^\|[\s:\-|]+\|?$")
HARD_RULE = re.compile(r"^-{3,}$")

SOURCE_LABELS = {
    "payguard_team_runbook.md": ("PayGuard Team Runbook", "PayGuard_Team_Runbook_and_Demo_Script.docx"),
    "payguard_final_report.md": ("PayGuard Final Report", "PayGuard_Final_Year_Report.docx"),
}


# --------------------------------------------------------------------------- #
# low-level document helpers
# --------------------------------------------------------------------------- #
def set_font(run, name):
    """Set a run font for every script Word might pick."""
    run.font.name = name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        rfonts.set(qn(attr), name)


def shade_paragraph(par, fill):
    ppr = par._p.get_or_add_pPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    ppr.append(shd)


def border_paragraph(par, color="C9CED6"):
    ppr = par._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    for side in ("top", "left", "bottom", "right"):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "6")
        el.set(qn("w:space"), "4")
        el.set(qn("w:color"), color)
        borders.append(el)
    ppr.append(borders)


def shade_cell(cell, fill):
    tcpr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tcpr.append(shd)


def repeat_header(row):
    trpr = row._tr.get_or_add_trPr()
    el = OxmlElement("w:tblHeader")
    el.set(qn("w:val"), "true")
    trpr.append(el)


def add_page_number(par):
    run = par.add_run()
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)
    return run


def setup_document(footer_text):
    doc = Document()

    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.2)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.2)
    section.footer_distance = Cm(1.1)

    normal = doc.styles["Normal"]
    normal.font.name = BODY_FONT
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(6)
    normal.paragraph_format.line_spacing = 1.15

    for style_name, size, before in (("Heading 1", 20, 0), ("Heading 2", 15, 14), ("Heading 3", 12.5, 10)):
        st = doc.styles[style_name]
        st.font.name = HEAD_FONT
        st.font.size = Pt(size)
        st.font.bold = True
        st.font.color.rgb = ACCENT
        st.paragraph_format.space_before = Pt(before)
        st.paragraph_format.space_after = Pt(6)
        st.paragraph_format.keep_with_next = True
        rpr = st.element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = OxmlElement("w:rFonts")
            rpr.insert(0, rfonts)
        for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rfonts.set(qn(attr), HEAD_FONT)

    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    label = footer.add_run(f"{footer_text}   |   page ")
    label.font.size = Pt(8)
    label.font.color.rgb = MUTED
    num = add_page_number(footer)
    num.font.size = Pt(8)
    num.font.color.rgb = MUTED

    return doc


def add_inline(par, text, size=None, color=None):
    """Render **bold**, *italic* and `code` spans into a paragraph."""
    for part in INLINE.split(text):
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = par.add_run(part[2:-2])
            run.bold = True
            if size:
                run.font.size = size
            if color:
                run.font.color.rgb = color
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = par.add_run(part[1:-1])
            set_font(run, MONO_FONT)
            run.font.size = Pt(9.5)
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = par.add_run(part[1:-1])
            run.italic = True
            if size:
                run.font.size = size
            if color:
                run.font.color.rgb = color
        else:
            run = par.add_run(part)
            if size:
                run.font.size = size
            if color:
                run.font.color.rgb = color
    return par


# --------------------------------------------------------------------------- #
# block renderers
# --------------------------------------------------------------------------- #
def render_code_block(doc, lines, i):
    block = []
    while i < len(lines) and not lines[i].strip().startswith("```"):
        block.append(lines[i].rstrip("\n"))
        i += 1
    i += 1  # closing fence

    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.space_before = Pt(6)
    pf.space_after = Pt(10)
    pf.line_spacing = 1.0
    pf.left_indent = Cm(0.25)
    pf.right_indent = Cm(0.1)
    shade_paragraph(par, "F4F5F7")
    border_paragraph(par)
    for n, line in enumerate(block):
        if n:
            par.add_run().add_break()
        run = par.add_run(line if line.strip() else " ")
        set_font(run, MONO_FONT)
        run.font.size = Pt(8.5)
    return i


def render_table(doc, lines, i):
    raw = []
    while i < len(lines) and lines[i].strip().startswith("|"):
        raw.append(lines[i].strip())
        i += 1

    rows = []
    for line in raw:
        if SEP_ROW.match(line):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        rows.append(cells)
    if not rows:
        return i

    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=0, cols=ncols)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    for r_index, cells in enumerate(rows):
        cells = cells + [""] * (ncols - len(cells))
        row = table.add_row()
        for c_index, text in enumerate(cells):
            cell = row.cells[c_index]
            cell.text = ""
            par = cell.paragraphs[0]
            par.paragraph_format.space_after = Pt(2)
            par.paragraph_format.space_before = Pt(2)
            par.paragraph_format.line_spacing = 1.0
            add_inline(par, text, size=Pt(9))
            if r_index == 0:
                shade_cell(cell, "E4E9F2")
                for run in par.runs:
                    run.bold = True
        if r_index == 0:
            repeat_header(row)

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_after = Pt(4)
    spacer.paragraph_format.line_spacing = 1.0
    return i


def render_list_item(doc, line, marker):
    indent = len(marker.group(1))
    bullet = marker.group(2)
    text = marker.group(3)

    if text.startswith("[ ] "):
        prefix = "\u2610 "
        text = text[4:]
    elif text.startswith("[x] ") or text.startswith("[X] "):
        prefix = "\u2611 "
        text = text[4:]
    elif bullet in ("-", "*", "+"):
        prefix = "\u2022 "
    else:
        prefix = bullet + " "

    par = doc.add_paragraph()
    pf = par.paragraph_format
    pf.left_indent = Cm(0.7 + 0.55 * (indent // 2))
    pf.first_line_indent = Cm(-0.55)
    pf.space_after = Pt(3)
    pf.line_spacing = 1.12
    par.add_run(prefix)
    add_inline(par, text)
    return par


# --------------------------------------------------------------------------- #
# main markdown walk
# --------------------------------------------------------------------------- #
def build(md_path: Path, docx_path: Path, footer_text: str):
    doc = setup_document(footer_text)
    lines = md_path.read_text(encoding="utf-8").splitlines()

    i = 0
    started = False
    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        if not stripped:
            i += 1
            continue

        if stripped.startswith("```"):
            i = render_code_block(doc, lines, i + 1)
            started = True
            continue

        if stripped.startswith("|"):
            i = render_table(doc, lines, i)
            started = True
            continue

        heading = HEAD_RE.match(stripped)
        if heading:
            level = len(heading.group(1))
            text = heading.group(2)
            if level == 1 and not started:
                par = doc.add_paragraph(style="Heading 1")
                par.alignment = WD_ALIGN_PARAGRAPH.CENTER
                par.paragraph_format.space_after = Pt(10)
                add_inline(par, text, size=Pt(20), color=ACCENT)
            else:
                par = doc.add_paragraph(style=f"Heading {level}")
                add_inline(par, text, size=Pt({1: 20, 2: 15, 3: 12.5}[level]), color=ACCENT)
            started = True
            i += 1
            continue

        if HARD_RULE.match(stripped):
            doc.add_page_break()
            started = True
            i += 1
            continue

        if stripped.startswith(">"):
            quote_lines = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                quote_lines.append(lines[i].strip().lstrip(">").strip())
                i += 1
            par = doc.add_paragraph()
            par.paragraph_format.left_indent = Cm(0.6)
            par.paragraph_format.space_before = Pt(6)
            par.paragraph_format.space_after = Pt(8)
            shade_paragraph(par, "FFF6E5")
            add_inline(par, " ".join(q for q in quote_lines if q))
            for run in par.runs:
                run.italic = True
                run.font.size = Pt(10)
            started = True
            continue

        marker = LIST_RE.match(line)
        if marker:
            render_list_item(doc, line, marker)
            started = True
            i += 1
            continue

        # regular paragraph: join following plain lines
        chunk = [stripped]
        i += 1
        while i < len(lines):
            nxt = lines[i].strip()
            if (not nxt or nxt.startswith(("```", "|", "#", ">"))
                    or HARD_RULE.match(nxt) or LIST_RE.match(lines[i])):
                break
            chunk.append(nxt)
            i += 1
        par = doc.add_paragraph()
        par.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        add_inline(par, " ".join(chunk))
        started = True

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    doc.core_properties.title = footer_text
    doc.core_properties.author = "PayGuard project team"
    doc.save(docx_path)
    return docx_path


def main(argv):
    wanted = argv[1:] if len(argv) > 1 else None
    built = []
    for name, (footer, out_name) in SOURCE_LABELS.items():
        if wanted and name not in wanted:
            continue
        md_path = MD_DIR / name
        if not md_path.exists():
            raise SystemExit(f"missing markdown source: {md_path}")
        out = build(md_path, OUT_DIR / out_name, footer)
        built.append(out)
        print(f"wrote {out}")
    if not built:
        raise SystemExit("nothing to build")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
