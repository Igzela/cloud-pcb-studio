#!/usr/bin/env python3
"""Export graduation design Markdown documents to formatted academic DOCX files.

Converts:
  - 01_开题报告.md -> docs/docx/01_开题报告.docx
  - 02_文献综述.md -> docs/docx/02_文献综述.docx
  - 03_外文翻译.md -> docs/docx/03_外文翻译.docx
  - 04_毕业设计论文.md -> docs/docx/04_毕业设计论文.docx

Uses python-docx with CJK font fallback (Microsoft YaHei / SimSun / Noto Serif CJK SC),
bordered tables with shaded headers, embedded high-res figures with captions,
running header/footer with page numbers, and clean A4 academic margins.
"""

from __future__ import annotations

import pathlib
import re
import sys
from typing import List, Tuple

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Inches, Pt, RGBColor

DOCS_DIR = pathlib.Path(__file__).resolve().parent
OUT_DIR = DOCS_DIR / "docx"

TARGETS: List[Tuple[str, str, str]] = [
    ("01_开题报告.md", "01_开题报告.docx", "长春理工大学本科毕业设计开题报告"),
    ("02_文献综述.md", "02_文献综述.docx", "基于 STM32 的盆栽自动浇水系统设计 — 文献综述"),
    ("03_外文翻译.md", "03_外文翻译.docx", "基于 STM32 的盆栽自动浇水系统设计 — 外文翻译"),
    ("04_毕业设计论文.md", "04_毕业设计论文.docx", "长春理工大学本科毕业设计论文"),
]

# Academic palette
COLOR_PRIMARY = RGBColor(0x1B, 0x36, 0x5D)   # Deep navy
COLOR_ACCENT = RGBColor(0x2B, 0x6C, 0xB0)    # Steel blue
COLOR_TEXT = RGBColor(0x1F, 0x29, 0x37)      # Charcoal body
COLOR_MUTED = RGBColor(0x5A, 0x65, 0x77)     # Captions / headers
COLOR_CODE = RGBColor(0x0F, 0x4C, 0x5C)

HEADER_BG = "1B365D"
ALT_ROW_BG = "F4F7FA"
BORDER_COLOR = "CBD5E1"
CODE_BG = "F1F5F9"
QUOTE_BG = "EFF6FF"
QUOTE_BORDER = "2B6CB0"


def set_run_font(
    run,
    latin_font: str = "Times New Roman",
    cjk_font: str = "Noto Serif CJK SC",
    size_pt: float = 10.5,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = COLOR_TEXT,
) -> None:
    run.font.name = latin_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = color
    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), latin_font)
    rfonts.set(qn("w:hAnsi"), latin_font)
    rfonts.set(qn("w:eastAsia"), cjk_font)
    rfonts.set(qn("w:cs"), latin_font)


def set_cell_shading(cell, fill_hex: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def set_cell_margins(cell, top=80, bottom=80, left=110, right=110) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def set_table_borders(table, color: str = BORDER_COLOR, sz: str = "4") -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="8" w:space="0" w:color="{HEADER_BG}"/>'
        f'  <w:bottom w:val="single" w:sz="8" w:space="0" w:color="{HEADER_BG}"/>'
        f'  <w:left w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:right w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:insideH w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'  <w:insideV w:val="single" w:sz="{sz}" w:space="0" w:color="{color}"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def set_paragraph_shading(paragraph, fill_hex: str, left_border_hex: str | None = None) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    pPr.append(shd)
    if left_border_hex:
        pBdr = parse_xml(
            f'<w:pBdr {nsdecls("w")}>'
            f'  <w:left w:val="single" w:sz="18" w:space="8" w:color="{left_border_hex}"/>'
            f'</w:pBdr>'
        )
        pPr.append(pBdr)


def set_paragraph_bottom_border(paragraph, color: str = "CBD5E1", sz: str = "6") -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="4" w:color="{color}"/>'
        f'</w:pBdr>'
    )
    pPr.append(pBdr)


def add_page_number_field(paragraph) -> None:
    run1 = paragraph.add_run("— ")
    set_run_font(run1, size_pt=9, color=COLOR_MUTED)
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), "PAGE")
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = "1"
    r.append(t)
    fld.append(r)
    paragraph._p.append(fld)
    run2 = paragraph.add_run(" —")
    set_run_font(run2, size_pt=9, color=COLOR_MUTED)


def configure_document(doc: Document, header_text: str) -> None:
    section = doc.sections[0]
    section.page_width = Cm(21.0)
    section.page_height = Cm(29.7)
    section.top_margin = Cm(2.4)
    section.bottom_margin = Cm(2.2)
    section.left_margin = Cm(2.5)
    section.right_margin = Cm(2.5)
    section.header_distance = Cm(1.3)
    section.footer_distance = Cm(1.2)
    section.different_first_page_header_footer = True

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = COLOR_TEXT
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), "Times New Roman")
    rfonts.set(qn("w:hAnsi"), "Times New Roman")
    rfonts.set(qn("w:eastAsia"), "Noto Serif CJK SC")

    # Configure running header / footer (subsequent pages)
    hdr = section.header
    hp = hdr.paragraphs[0]
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hrun = hp.add_run(header_text)
    set_run_font(hrun, cjk_font="Noto Sans CJK SC", size_pt=9, color=COLOR_MUTED)
    set_paragraph_bottom_border(hp, color="CBD5E1", sz="4")

    ftr = section.footer
    fp = ftr.paragraphs[0]
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    add_page_number_field(fp)

    # First page footer subtle page number disabled for cover feel on thesis
    if "论文" in header_text:
        fp0 = section.first_page_footer.paragraphs[0]
        fp0.text = ""
    else:
        fp0 = section.first_page_footer.paragraphs[0]
        fp0.alignment = WD_ALIGN_PARAGRAPH.CENTER
        add_page_number_field(fp0)

    # Heading styles
    for level, (sz, cjk, color) in {
        "Heading 1": (16, "Noto Sans CJK SC", COLOR_PRIMARY),
        "Heading 2": (13.5, "Noto Sans CJK SC", COLOR_PRIMARY),
        "Heading 3": (12, "Noto Sans CJK SC", COLOR_ACCENT),
        "Heading 4": (11, "Noto Sans CJK SC", COLOR_TEXT),
    }.items():
        st = doc.styles[level]
        st.font.name = "Arial"
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = color
        srpr = st.element.get_or_add_rPr()
        srfonts = srpr.find(qn("w:rFonts"))
        if srfonts is None:
            srfonts = OxmlElement("w:rFonts")
            srpr.insert(0, srfonts)
        srfonts.set(qn("w:ascii"), "Arial")
        srfonts.set(qn("w:hAnsi"), "Arial")
        srfonts.set(qn("w:eastAsia"), cjk)


INLINE_TOKEN_RE = re.compile(
    r"(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*|\$[^$]+\$|\[[^\]]+\]\([^)]+\))"
)


def clean_latex_math(expr: str) -> str:
    """Convert simple LaTeX math snippets to clean Unicode for Word prose."""
    s = expr.strip()
    replacements = [
        (r"\\times", "×"),
        (r"\\cdot", "·"),
        (r"\\pm", "±"),
        (r"\\le", "≤"),
        (r"\\ge", "≥"),
        (r"\\approx", "≈"),
        (r"\\neq", "≠"),
        (r"\\infty", "∞"),
        (r"\\Omega", "Ω"),
        (r"\\mu", "μ"),
        (r"\\varepsilon", "ε"),
        (r"\\sigma", "σ"),
        (r"\\theta", "θ"),
        (r"\\tau", "τ"),
        (r"\\Delta", "Δ"),
        (r"\\sum", "∑"),
        (r"\\sqrt", "√"),
        (r"\\text\{([^}]*)\}", r"\1"),
        (r"\\mathrm\{([^}]*)\}", r"\1"),
        (r"\\widehat\{([^}]*)\}", r"\1̂"),
        (r"\\hat\{([^}]*)\}", r"\1̂"),
        (r"\\bar\{([^}]*)\}", r"\1̄"),
        (r"\\tag\{([^}]*)\}", r"  (\1)"),
        (r"\\quad", "  "),
        (r"\\;", " "),
        (r"\\,", " "),
        (r"\\ ", " "),
        (r"\\%", "%"),
        (r"\\left", ""),
        (r"\\right", ""),
    ]
    for pat, rep in replacements:
        s = re.sub(pat, rep, s)
    # Simplify \frac{a}{b} -> (a)/(b)
    for _ in range(4):
        s_new = re.sub(r"\\frac\{([^{}]+)\}\{([^{}]+)\}", r"(\1)/(\2)", s)
        if s_new == s:
            break
        s = s_new
    s = s.replace("{", "").replace("}", "")
    return s


def add_rich_runs(
    paragraph,
    text: str,
    base_size: float = 10.5,
    base_color: RGBColor = COLOR_TEXT,
    base_bold: bool = False,
    cjk_font: str = "Noto Serif CJK SC",
    latin_font: str = "Times New Roman",
) -> None:
    parts = INLINE_TOKEN_RE.split(text)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**") and len(part) > 4:
            run = paragraph.add_run(part[2:-2])
            set_run_font(run, latin_font, cjk_font, base_size, bold=True, color=base_color)
        elif part.startswith("`") and part.endswith("`") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            set_run_font(run, "DejaVu Sans Mono", "Noto Sans Mono CJK SC", max(base_size - 1.0, 8.0), bold=base_bold, color=COLOR_CODE)
        elif part.startswith("*") and part.endswith("*") and len(part) > 2:
            run = paragraph.add_run(part[1:-1])
            set_run_font(run, latin_font, cjk_font, base_size, bold=base_bold, italic=True, color=base_color)
        elif part.startswith("$") and part.endswith("$") and len(part) > 2:
            run = paragraph.add_run(clean_latex_math(part[1:-1]))
            set_run_font(run, "Times New Roman", cjk_font, base_size, bold=base_bold, italic=True, color=base_color)
        elif part.startswith("[") and "](" in part and part.endswith(")"):
            m = re.match(r"^\[([^\]]+)\]\(([^)]+)\)$", part)
            if m:
                label = m.group(1)
                run = paragraph.add_run(label)
                set_run_font(run, latin_font, cjk_font, base_size, bold=base_bold, color=COLOR_ACCENT)
            else:
                run = paragraph.add_run(part)
                set_run_font(run, latin_font, cjk_font, base_size, bold=base_bold, color=base_color)
        else:
            run = paragraph.add_run(part)
            set_run_font(run, latin_font, cjk_font, base_size, bold=base_bold, color=base_color)


def is_table_sep(line: str) -> bool:
    s = line.strip()
    if not ("|" in s and "-" in s):
        return False
    return bool(re.match(r"^\|?(\s*:?-{2,}:?\s*\|)+\s*:?-{2,}:?\s*\|?$", s))


def split_table_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def parse_alignments(sep_line: str) -> List[WD_ALIGN_PARAGRAPH]:
    aligns: List[WD_ALIGN_PARAGRAPH] = []
    for cell in split_table_row(sep_line):
        c = cell.strip()
        if c.startswith(":") and c.endswith(":"):
            aligns.append(WD_ALIGN_PARAGRAPH.CENTER)
        elif c.endswith(":"):
            aligns.append(WD_ALIGN_PARAGRAPH.RIGHT)
        else:
            aligns.append(WD_ALIGN_PARAGRAPH.LEFT)
    return aligns


def add_table(doc: Document, rows: List[List[str]], aligns: List[WD_ALIGN_PARAGRAPH]) -> None:
    if not rows:
        return
    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=ncols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    set_table_borders(table)

    # Set repeat table header
    hdr_trPr = table.rows[0]._tr.get_or_add_trPr()
    hdr_trPr.append(OxmlElement("w:tblHeader"))

    for ri, row in enumerate(rows):
        tr = table.rows[ri]
        # Prevent row split across pages
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        for ci in range(ncols):
            txt = row[ci] if ci < len(row) else ""
            cell = tr.cells[ci]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_margins(cell, top=65, bottom=65, left=90, right=90)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            p.alignment = aligns[ci] if ci < len(aligns) else WD_ALIGN_PARAGRAPH.LEFT
            if ri == 0:
                set_cell_shading(cell, HEADER_BG)
                add_rich_runs(
                    p,
                    txt.replace("**", ""),
                    base_size=9.5,
                    base_color=RGBColor(0xFF, 0xFF, 0xFF),
                    base_bold=True,
                    cjk_font="Noto Sans CJK SC",
                    latin_font="Arial",
                )
            else:
                if ri % 2 == 0:
                    set_cell_shading(cell, ALT_ROW_BG)
                add_rich_runs(
                    p,
                    txt,
                    base_size=9.0,
                    base_color=COLOR_TEXT,
                    cjk_font="Noto Sans CJK SC",
                    latin_font="Times New Roman",
                )

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)


def add_figure(doc: Document, md_path: pathlib.Path, alt: str, img_ref: str) -> None:
    clean_ref = img_ref.split()[0].strip()
    img_path = (md_path.parent / clean_ref).resolve()
    if not img_path.exists():
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(f"[图件缺失: {clean_ref}]")
        set_run_font(r, size_pt=9.5, color=RGBColor(0xDC, 0x26, 0x26))
        return

    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(6)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.keep_with_next = True
    run = p_img.add_run()
    # Fit nicely inside 16 cm printable width
    run.add_picture(str(img_path), width=Inches(5.9))

    if alt.strip():
        p_cap = doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_before = Pt(2)
        p_cap.paragraph_format.space_after = Pt(8)
        add_rich_runs(
            p_cap,
            alt.strip(),
            base_size=9.5,
            base_color=COLOR_MUTED,
            base_bold=True,
            cjk_font="Noto Sans CJK SC",
            latin_font="Arial",
        )


def convert_markdown_to_docx(md_path: pathlib.Path, docx_path: pathlib.Path, header_text: str) -> None:
    text = md_path.read_text(encoding="utf-8")
    lines = text.splitlines()
    doc = Document()
    configure_document(doc, header_text)

    i = 0
    first_h1_seen = False
    is_thesis = "论文" in md_path.name
    in_code = False
    code_lang = ""
    code_buf: List[str] = []

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Fenced code block
        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_lang = stripped[3:].strip()
                code_buf = []
            else:
                in_code = False
                if code_buf:
                    p = doc.add_paragraph()
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(6)
                    p.paragraph_format.left_indent = Cm(0.4)
                    p.paragraph_format.right_indent = Cm(0.4)
                    p.paragraph_format.line_spacing = 1.1
                    set_paragraph_shading(p, CODE_BG, left_border_hex=BORDER_COLOR)
                    label = f"[{code_lang}] " if code_lang else ""
                    r = p.add_run(label + "\n".join(code_buf))
                    set_run_font(r, "DejaVu Sans Mono", "Noto Sans Mono CJK SC", 8.2, color=COLOR_TEXT)
                code_buf = []
            i += 1
            continue

        if in_code:
            code_buf.append(line)
            i += 1
            continue

        # Display math $$...$$
        if stripped.startswith("$$"):
            math_lines = [stripped]
            if not (stripped.endswith("$$") and len(stripped) > 4):
                i += 1
                while i < len(lines):
                    math_lines.append(lines[i].strip())
                    if lines[i].strip().endswith("$$"):
                        break
                    i += 1
            joined = " ".join(math_lines).strip()
            if joined.startswith("$$"):
                joined = joined[2:]
            if joined.endswith("$$"):
                joined = joined[:-2]
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(5)
            p.paragraph_format.space_after = Pt(5)
            r = p.add_run(clean_latex_math(joined))
            set_run_font(r, "Times New Roman", "Noto Serif CJK SC", 10.5, italic=True, color=COLOR_PRIMARY)
            i += 1
            continue

        # Blank line
        if not stripped:
            i += 1
            continue

        # Horizontal rule
        if re.match(r"^-{3,}$|^\*{3,}$", stripped):
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(3)
            set_paragraph_bottom_border(p, color="CBD5E1", sz="6")
            i += 1
            continue

        # Page break hint <!-- pagebreak -->
        if stripped.lower() == "<!-- pagebreak -->":
            doc.add_page_break()
            i += 1
            continue

        # Standalone image ![alt](path)
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m_img:
            add_figure(doc, md_path, m_img.group(1), m_img.group(2))
            i += 1
            continue

        # Headings
        m_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if m_h:
            lvl = len(m_h.group(1))
            htxt = m_h.group(2).strip()
            if lvl == 1 and not first_h1_seen:
                first_h1_seen = True
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.space_before = Pt(6 if not is_thesis else 20)
                p.paragraph_format.space_after = Pt(12)
                p.paragraph_format.keep_with_next = True
                add_rich_runs(p, htxt, base_size=20 if is_thesis else 18, base_color=COLOR_PRIMARY, base_bold=True, cjk_font="Noto Sans CJK SC", latin_font="Arial")
                set_paragraph_bottom_border(p, color=HEADER_BG, sz="12")
            else:
                p = doc.add_paragraph(style=f"Heading {lvl}")
                p.paragraph_format.space_before = Pt({1: 14, 2: 11, 3: 8, 4: 6}[lvl])
                p.paragraph_format.space_after = Pt({1: 6, 2: 4, 3: 3, 4: 2}[lvl])
                p.paragraph_format.keep_with_next = True
                if lvl == 1 and is_thesis and re.match(r"^第[1-6一二三四五六]章|^(参考文献|致谢|附录)", htxt):
                    doc.add_page_break()
                add_rich_runs(
                    p,
                    htxt,
                    base_size={1: 15.5, 2: 13.0, 3: 11.5, 4: 10.5}[lvl],
                    base_color=COLOR_PRIMARY if lvl <= 2 else (COLOR_ACCENT if lvl == 3 else COLOR_TEXT),
                    base_bold=True,
                    cjk_font="Noto Sans CJK SC",
                    latin_font="Arial",
                )
            i += 1
            continue

        # Markdown table
        if "|" in stripped and i + 1 < len(lines) and is_table_sep(lines[i + 1]):
            rows = [split_table_row(lines[i])]
            aligns = parse_alignments(lines[i + 1])
            i += 2
            while i < len(lines) and lines[i].strip() and "|" in lines[i]:
                rows.append(split_table_row(lines[i]))
                i += 1
            add_table(doc, rows, aligns)
            continue

        # Blockquote
        if stripped.startswith(">"):
            qtxt = re.sub(r"^>\s?", "", stripped)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.right_indent = Cm(0.4)
            p.paragraph_format.space_before = Pt(3)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.25
            set_paragraph_shading(p, QUOTE_BG, left_border_hex=QUOTE_BORDER)
            add_rich_runs(p, qtxt, base_size=9.5, base_color=COLOR_MUTED)
            i += 1
            continue

        # Bullet / numbered list
        m_ul = re.match(r"^[-*]\s+(.+)$", stripped)
        m_ol = re.match(r"^(\d+)[.、]\s+(.+)$", stripped)
        if m_ul:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.75)
            p.paragraph_format.first_line_indent = Cm(-0.35)
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.35
            rb = p.add_run("•  ")
            set_run_font(rb, size_pt=10.0, bold=True, color=COLOR_ACCENT)
            add_rich_runs(p, m_ul.group(1), base_size=10.2)
            i += 1
            continue
        if m_ol:
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.85)
            p.paragraph_format.first_line_indent = Cm(-0.5)
            p.paragraph_format.space_before = Pt(1.5)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.35
            rn = p.add_run(f"{m_ol.group(1)}. ")
            set_run_font(rn, "Times New Roman", "Noto Serif CJK SC", 10.2, bold=True, color=COLOR_PRIMARY)
            add_rich_runs(p, m_ol.group(2), base_size=10.2)
            i += 1
            continue

        # Reference entry [n] ...
        if re.match(r"^\[\d+\]\s+", stripped):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Cm(0.85)
            p.paragraph_format.first_line_indent = Cm(-0.85)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.25
            add_rich_runs(p, stripped, base_size=9.5, base_color=COLOR_TEXT)
            i += 1
            continue

        # Caption-like bold paragraph (**表 1 ...** or **图 1 ...**)
        if re.match(r"^\*\*(表|图)\s*\d+", stripped):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.keep_with_next = stripped.startswith("**表")
            add_rich_runs(p, stripped, base_size=9.5, base_color=COLOR_PRIMARY, cjk_font="Noto Sans CJK SC", latin_font="Arial")
            i += 1
            continue

        # Normal paragraph
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_before = Pt(1.5)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.42
        # Indent Chinese body paragraphs except summary/keywords/notes
        if (
            re.search(r"[\u4e00-\u9fff]", stripped)
            and not stripped.startswith("**摘要")
            and not stripped.startswith("**关键词")
            and not stripped.startswith("**Abstract")
            and not stripped.startswith("**Keywords")
            and not stripped.startswith("注：")
            and not stripped.startswith("|")
        ):
            p.paragraph_format.first_line_indent = Cm(0.74)
        add_rich_runs(p, stripped, base_size=10.5)
        i += 1

    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_path))


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ok = 0
    for src_name, dst_name, hdr in TARGETS:
        src = DOCS_DIR / src_name
        dst = OUT_DIR / dst_name
        if not src.exists():
            print(f"[SKIP] missing {src}", file=sys.stderr)
            continue
        convert_markdown_to_docx(src, dst, hdr)
        # Round-trip sanity verify
        check = Document(str(dst))
        n_par = len(check.paragraphs)
        n_tbl = len(check.tables)
        n_img = sum(len(r._element.xpath(".//a:blip")) for p in check.paragraphs for r in p.runs)
        print(f"[OK] {dst_name}: {dst.stat().st_size} bytes, paragraphs={n_par}, tables={n_tbl}, images={n_img}")
        ok += 1
    return 0 if ok == len(TARGETS) else 1


if __name__ == "__main__":
    raise SystemExit(main())
