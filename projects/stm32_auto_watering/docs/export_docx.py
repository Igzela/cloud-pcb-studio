#!/usr/bin/env python3
"""Export graduation design Markdown documents to formatted academic DOCX files.

Converts:
  - 01_开题报告.md -> docs/docx/01_开题报告.docx
  - 02_文献综述.md -> docs/docx/02_文献综述.docx
  - 03_外文翻译.md -> docs/docx/03_外文翻译.docx
  - 04_毕业设计论文.md -> docs/docx/04_毕业设计论文.docx

Upgraded features:
  - Real recursive-descent LaTeX parser with balanced-brace \\frac/\\sqrt,
    whole-word command tokenization (prevents \\le corrupting \\left),
    complete Greek/operator dictionary, and true Word subscript/superscript runs.
  - Recursive inline Markdown parser supporting nested bold/italic/code/math
    with currency-safe '$' detection (never mangles '$3.80' / '$36.21').
  - Proper Heading 1 pagination using page_break_before=True (never post-heading
    add_page_break()) and whitespace-tolerant Chinese chapter matching.
  - Native Word TOC complex field with w:updateFields=true for the thesis.
  - Fixed-layout tables (w:tblLayout="fixed", explicit tblGrid/tcW summing to
    16.0 cm printable width), adaptive font sizing for >=8-col tables, and
    w:vMerge vertical merging for grouped continuation rows.
  - Mermaid fence guard (never dumps raw Mermaid DSL into DOCX).
  - Built-in post-export OOXML leak & structure audit (--check runs audit only).
"""

from __future__ import annotations

import pathlib
import re
import sys
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from docx import Document
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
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

# A4 printable width with 2.5 cm L/R margins = 16.0 cm
PRINTABLE_WIDTH_CM = 16.0
PRINTABLE_WIDTH_DXA = int(round(PRINTABLE_WIDTH_CM * 566.929133858))  # 9071 dxa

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


# ---------------------------------------------------------------------------
# Font & XML helpers
# ---------------------------------------------------------------------------

def set_run_font(
    run,
    latin_font: str = "Times New Roman",
    cjk_font: str = "Noto Serif CJK SC",
    size_pt: float = 10.5,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = COLOR_TEXT,
    subscript: bool = False,
    superscript: bool = False,
) -> None:
    run.font.name = latin_font
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    run.font.color.rgb = color
    if subscript:
        run.font.subscript = True
    if superscript:
        run.font.superscript = True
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
    for old in tcPr.findall(qn("w:shd")):
        tcPr.remove(old)
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def set_cell_width_dxa(cell, width_dxa: int) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcW")):
        tcPr.remove(old)
    tcW = OxmlElement("w:tcW")
    tcW.set(qn("w:w"), str(width_dxa))
    tcW.set(qn("w:type"), "dxa")
    tcPr.append(tcW)


def set_cell_vmerge(cell, val: Optional[str]) -> None:
    """Set vertical merge on a cell: 'restart' for top cell, None for continuation."""
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:vMerge")):
        tcPr.remove(old)
    vMerge = OxmlElement("w:vMerge")
    if val is not None:
        vMerge.set(qn("w:val"), val)
    tcPr.append(vMerge)


def set_cell_margins(cell, top=65, bottom=65, left=80, right=80) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcMar")):
        tcPr.remove(old)
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tcMar.append(node)
    tcPr.append(tcMar)


def set_table_borders(table, color: str = BORDER_COLOR, sz: str = "4") -> None:
    tblPr = table._tbl.tblPr
    for old in tblPr.findall(qn("w:tblBorders")):
        tblPr.remove(old)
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


def set_table_fixed_layout(table, col_widths_dxa: List[int]) -> None:
    tbl = table._tbl
    tblPr = tbl.tblPr
    total_w = sum(col_widths_dxa)
    for tag in ("w:tblW", "w:tblLayout"):
        for old in tblPr.findall(qn(tag)):
            tblPr.remove(old)
    tblW = OxmlElement("w:tblW")
    tblW.set(qn("w:w"), str(total_w))
    tblW.set(qn("w:type"), "dxa")
    tblPr.append(tblW)
    tblLayout = OxmlElement("w:tblLayout")
    tblLayout.set(qn("w:type"), "fixed")
    tblPr.append(tblLayout)

    # Rebuild w:tblGrid cleanly
    old_grid = tbl.find(qn("w:tblGrid"))
    if old_grid is not None:
        tbl.remove(old_grid)
    new_grid = OxmlElement("w:tblGrid")
    for w in col_widths_dxa:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        new_grid.append(gc)
    tblPr.addnext(new_grid)


def set_paragraph_shading(paragraph, fill_hex: str, left_border_hex: Optional[str] = None) -> None:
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


def enable_update_fields_on_open(doc: Document) -> None:
    settings_el = doc.settings.element
    if settings_el.find(qn("w:updateFields")) is None:
        uf = OxmlElement("w:updateFields")
        uf.set(qn("w:val"), "true")
        settings_el.append(uf)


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


def add_toc_field(doc: Document, cached_entries: List[Tuple[int, str]]) -> None:
    """Insert native Word TOC field with cached static outline entries."""
    enable_update_fields_on_open(doc)

    # First paragraph holds field begin / instrText / separate
    p0 = doc.add_paragraph()
    p0.paragraph_format.space_before = Pt(2)
    p0.paragraph_format.space_after = Pt(2)
    p0.paragraph_format.line_spacing = 1.25

    def fld_char(parent_p, ftype: str) -> None:
        r = OxmlElement("w:r")
        fc = OxmlElement("w:fldChar")
        fc.set(qn("w:fldCharType"), ftype)
        r.append(fc)
        parent_p._p.append(r)

    fld_char(p0, "begin")
    r_instr = OxmlElement("w:r")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = ' TOC \\o "1-3" \\h \\z \\u '
    r_instr.append(instr)
    p0._p.append(r_instr)
    fld_char(p0, "separate")

    # Cached preview entries inside the field result (updated automatically by Word/LibreOffice)
    if not cached_entries:
        r_hint = p0.add_run("（在 Microsoft Word 或 LibreOffice 中打开后按 F9 更新域即可生成页码目录）")
        set_run_font(r_hint, cjk_font="Noto Sans CJK SC", size_pt=9.5, italic=True, color=COLOR_MUTED)
        fld_char(p0, "end")
        return

    first_lvl, first_txt = cached_entries[0]
    p0.paragraph_format.left_indent = Cm(0.0 if first_lvl == 0 else 0.65)
    add_rich_runs(
        p0,
        first_txt,
        base_size=10.5 if first_lvl == 0 else 9.5,
        base_color=COLOR_PRIMARY if first_lvl == 0 else COLOR_TEXT,
        base_bold=(first_lvl == 0),
        cjk_font="Noto Sans CJK SC" if first_lvl == 0 else "Noto Serif CJK SC",
    )

    last_p = p0
    for lvl, entry in cached_entries[1:]:
        p = doc.add_paragraph()
        p.paragraph_format.left_indent = Cm(0.0 if lvl == 0 else 0.65)
        p.paragraph_format.space_before = Pt(2.5 if lvl == 0 else 0.8)
        p.paragraph_format.space_after = Pt(1.5 if lvl == 0 else 0.8)
        p.paragraph_format.line_spacing = 1.25
        add_rich_runs(
            p,
            entry,
            base_size=10.5 if lvl == 0 else 9.5,
            base_color=COLOR_PRIMARY if lvl == 0 else COLOR_TEXT,
            base_bold=(lvl == 0),
            cjk_font="Noto Sans CJK SC" if lvl == 0 else "Noto Serif CJK SC",
        )
        last_p = p

    fld_char(last_p, "end")

    note_p = doc.add_paragraph()
    note_p.paragraph_format.space_before = Pt(8)
    note_p.paragraph_format.space_after = Pt(4)
    nr = note_p.add_run("注：本目录为 Word 原生 TOC 域（已启用打开时自动更新域），打印前请在 Microsoft Word 或 LibreOffice Writer 中右键“更新域”以生成精确页码。")
    set_run_font(nr, cjk_font="Noto Sans CJK SC", size_pt=8.5, italic=True, color=COLOR_MUTED)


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
    rfonts.set(qn("w:cs"), "Times New Roman")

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

    # First page footer disabled for thesis cover feel
    fp0 = section.first_page_footer.paragraphs[0]
    if "论文" in header_text:
        fp0.text = ""
    else:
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
        srfonts.set(qn("w:cs"), "Arial")


# ---------------------------------------------------------------------------
# Recursive-descent LaTeX math -> rich Word segments
# ---------------------------------------------------------------------------

@dataclass
class RunSeg:
    text: str
    bold: bool = False
    italic: bool = False
    mono: bool = False
    sub: bool = False
    sup: bool = False
    color: Optional[RGBColor] = None


LATEX_SYMBOLS: Dict[str, str] = {
    "times": "×",
    "cdot": "·",
    "pm": "±",
    "mp": "∓",
    "le": "≤",
    "leq": "≤",
    "ge": "≥",
    "geq": "≥",
    "approx": "≈",
    "neq": "≠",
    "ne": "≠",
    "equiv": "≡",
    "ll": "≪",
    "gg": "≫",
    "in": "∈",
    "notin": "∉",
    "subset": "⊂",
    "subseteq": "⊆",
    "infty": "∞",
    "to": "→",
    "rightarrow": "→",
    "leftarrow": "←",
    "Rightarrow": "⇒",
    "Leftrightarrow": "⇔",
    "alpha": "α",
    "beta": "β",
    "gamma": "γ",
    "delta": "δ",
    "varepsilon": "ε",
    "epsilon": "ε",
    "zeta": "ζ",
    "eta": "η",
    "theta": "θ",
    "lambda": "λ",
    "mu": "μ",
    "nu": "ν",
    "xi": "ξ",
    "pi": "π",
    "rho": "ρ",
    "sigma": "σ",
    "tau": "τ",
    "phi": "φ",
    "varphi": "φ",
    "omega": "ω",
    "Gamma": "Γ",
    "Delta": "Δ",
    "Theta": "Θ",
    "Lambda": "Λ",
    "Sigma": "Σ",
    "Omega": "Ω",
    "sum": "∑",
    "prod": "∏",
    "int": "∫",
    "partial": "∂",
    "nabla": "∇",
    "circ": "°",
    "degree": "°",
    "mid": "|",
    "Vert": "‖",
    "sim": "～",
}

LATEX_OPERATORS = {
    "max", "min", "clamp", "sin", "cos", "tan", "log", "ln", "exp", "lim",
    "sup", "inf", "arg", "det", "mod",
}

LATEX_IGNORE_CMDS = {
    "left", "right", "big", "Big", "bigg", "Bigg",
    "limits", "nolimits", "displaystyle", "textstyle", "scriptstyle",
}

LATEX_SPACES = {
    ",": "\u2009",
    ";": " ",
    ":": " ",
    " ": " ",
    "!": "",
    "quad": "  ",
    "qquad": "    ",
}

HAT_PRECOMPOSED = {
    "a": "â", "e": "ê", "i": "î", "o": "ô", "u": "û", "y": "ŷ",
    "A": "Â", "E": "Ê", "I": "Î", "O": "Ô", "U": "Û", "Y": "Ŷ",
}


class LatexParser:
    def __init__(self, src: str) -> None:
        self.src = src
        self.n = len(src)
        self.i = 0

    def peek(self) -> str:
        return self.src[self.i] if self.i < self.n else ""

    def skip_ws(self) -> None:
        while self.i < self.n and self.src[self.i] in " \t\r\n":
            self.i += 1

    def read_group(self) -> str:
        """Read a balanced {...} group, or a single token/command if unbraced."""
        self.skip_ws()
        if self.i >= self.n:
            return ""
        if self.src[self.i] == "{":
            self.i += 1
            depth = 1
            start = self.i
            while self.i < self.n and depth > 0:
                ch = self.src[self.i]
                if ch == "\\" and self.i + 1 < self.n:
                    self.i += 2
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        content = self.src[start : self.i]
                        self.i += 1
                        return content
                self.i += 1
            return self.src[start:]
        if self.src[self.i] == "\\":
            start = self.i
            self.i += 1
            if self.i < self.n and self.src[self.i].isalpha():
                while self.i < self.n and self.src[self.i].isalpha():
                    self.i += 1
            elif self.i < self.n:
                self.i += 1
            return self.src[start : self.i]
        ch = self.src[self.i]
        self.i += 1
        return ch

    def parse(
        self,
        *,
        italic: bool = True,
        bold: bool = False,
        sub: bool = False,
        sup: bool = False,
    ) -> List[RunSeg]:
        out: List[RunSeg] = []

        def emit(txt: str, it: bool = italic, b: bool = bold, sb: bool = sub, sp: bool = sup) -> None:
            if not txt:
                return
            if out and (
                out[-1].italic == it
                and out[-1].bold == b
                and out[-1].sub == sb
                and out[-1].sup == sp
                and not out[-1].mono
                and out[-1].color is None
            ):
                out[-1].text += txt
            else:
                out.append(RunSeg(txt, bold=b, italic=it, sub=sb, sup=sp))

        while self.i < self.n:
            ch = self.src[self.i]
            if ch in " \t\r\n":
                self.i += 1
                emit(" ", it=False)
                continue
            if ch == "{":
                inner = self.read_group()
                out.extend(LatexParser(inner).parse(italic=italic, bold=bold, sub=sub, sup=sup))
                continue
            if ch == "}":
                self.i += 1
                continue
            if ch == "_":
                self.i += 1
                arg = self.read_group()
                out.extend(LatexParser(arg).parse(italic=italic, bold=bold, sub=True, sup=sup))
                continue
            if ch == "^":
                self.i += 1
                arg = self.read_group()
                out.extend(LatexParser(arg).parse(italic=False if arg.strip("+-0123456789") == "" else italic, bold=bold, sub=sub, sup=True))
                continue
            if ch == "\\":
                self.i += 1
                if self.i >= self.n:
                    break
                nxt = self.src[self.i]
                if not nxt.isalpha():
                    self.i += 1
                    if nxt in LATEX_SPACES:
                        emit(LATEX_SPACES[nxt], it=False)
                    elif nxt in "%{}&$#_":
                        emit(nxt, it=False)
                    elif nxt == "\\":
                        emit(" ", it=False)
                    else:
                        emit(nxt, it=False)
                    continue
                cmd_start = self.i
                while self.i < self.n and self.src[self.i].isalpha():
                    self.i += 1
                cmd = self.src[cmd_start : self.i]
                if cmd in LATEX_IGNORE_CMDS:
                    continue
                if cmd in LATEX_SPACES:
                    emit(LATEX_SPACES[cmd], it=False)
                    continue
                if cmd in LATEX_SYMBOLS:
                    sym = LATEX_SYMBOLS[cmd]
                    is_greek_var = cmd in {
                        "alpha", "beta", "gamma", "delta", "varepsilon", "epsilon",
                        "zeta", "eta", "theta", "lambda", "mu", "nu", "xi", "pi",
                        "rho", "sigma", "tau", "phi", "varphi", "omega",
                    }
                    emit(sym, it=(italic and is_greek_var))
                    continue
                if cmd in LATEX_OPERATORS:
                    emit(cmd, it=False)
                    continue
                if cmd in ("text", "mathrm", "operatorname", "textrm"):
                    arg = self.read_group()
                    # Text inside \text{...} is upright; preserve literal spaces
                    out.extend(LatexParser(arg).parse(italic=False, bold=bold, sub=sub, sup=sup))
                    continue
                if cmd in ("mathbf", "boldsymbol"):
                    arg = self.read_group()
                    out.extend(LatexParser(arg).parse(italic=False, bold=True, sub=sub, sup=sup))
                    continue
                if cmd in ("hat", "widehat"):
                    arg = self.read_group()
                    plain = "".join(s.text for s in LatexParser(arg).parse(italic=False)).strip()
                    if plain in HAT_PRECOMPOSED:
                        emit(HAT_PRECOMPOSED[plain], it=italic)
                    else:
                        emit(plain + "\u0302", it=(italic and len(plain) == 1))
                    continue
                if cmd == "bar":
                    arg = self.read_group()
                    plain = "".join(s.text for s in LatexParser(arg).parse(italic=False)).strip()
                    emit(plain + "\u0304", it=(italic and len(plain) == 1))
                    continue
                if cmd == "tilde":
                    arg = self.read_group()
                    plain = "".join(s.text for s in LatexParser(arg).parse(italic=False)).strip()
                    emit(plain + "\u0303", it=(italic and len(plain) == 1))
                    continue
                if cmd == "frac":
                    num_raw = self.read_group()
                    den_raw = self.read_group()
                    num_segs = LatexParser(num_raw).parse(italic=italic, bold=bold, sub=sub, sup=sup)
                    den_segs = LatexParser(den_raw).parse(italic=italic, bold=bold, sub=sub, sup=sup)
                    num_plain = "".join(s.text for s in num_segs).strip()
                    den_plain = "".join(s.text for s in den_segs).strip()
                    num_need_p = any(c in num_plain for c in "+−-×·= ")
                    den_need_p = any(c in den_plain for c in "+−-×·= ") or (
                        re.search(r"2π", den_plain) is not None
                    )
                    wide = num_need_p or den_need_p
                    if num_need_p:
                        emit("(", it=False)
                    out.extend(num_segs)
                    if num_need_p:
                        emit(")", it=False)
                    emit(" / " if wide else "/", it=False)
                    if den_need_p:
                        emit("(", it=False)
                    out.extend(den_segs)
                    if den_need_p:
                        emit(")", it=False)
                    continue
                if cmd == "sqrt":
                    arg = self.read_group()
                    arg_segs = LatexParser(arg).parse(italic=italic, bold=bold, sub=sub, sup=sup)
                    arg_plain = "".join(s.text for s in arg_segs).strip()
                    emit("√", it=False)
                    need_p = len(arg_plain) > 1
                    if need_p:
                        emit("(", it=False)
                    out.extend(arg_segs)
                    if need_p:
                        emit(")", it=False)
                    continue
                raise ValueError(f"Unmapped LaTeX command: \\{cmd!r} in {self.src!r}")
            # Ordinary characters
            self.i += 1
            if ch == "-":
                emit("−", it=False)  # Unicode minus sign
            elif ch.isdigit() or ch in "=+()[]{}.,:;/|<>!%":
                emit(ch, it=False)
            else:
                emit(ch, it=italic)

        # Collapse multiple adjacent spaces in text runs while keeping \quad spacing sensible
        return out


def parse_latex_math(expr: str, *, base_bold: bool = False) -> Tuple[List[RunSeg], Optional[str]]:
    """Parse LaTeX math into rich Word RunSeg list plus optional trailing \\tag label."""
    s = expr.strip()
    tag: Optional[str] = None
    m_tag = re.search(r"\\tag\{([^{}]+)\}\s*$", s)
    if m_tag:
        tag = m_tag.group(1).strip()
        s = s[: m_tag.start()].strip()
    segs = LatexParser(s).parse(italic=True, bold=base_bold)
    # Trim leading/trailing pure whitespace
    if segs:
        segs[0].text = segs[0].text.lstrip(" ")
        segs[-1].text = segs[-1].text.rstrip(" ")
    segs = [sg for sg in segs if sg.text]
    return segs, tag


# ---------------------------------------------------------------------------
# Recursive inline Markdown parser (currency-safe '$' + nested bold/code/math)
# ---------------------------------------------------------------------------

def _is_currency_dollar(text: str, pos: int) -> bool:
    """Return True if '$' at pos opens a currency price (e.g. '$3.80') rather than math."""
    # Find candidate closing '$' on the same line
    if pos + 1 >= len(text):
        return True
    nxt = text[pos + 1]
    if nxt.isspace():
        return True
    # Must match digits at start to even possibly be currency
    if not nxt.isdigit():
        return False
    # Scan for closing unescaped '$'
    j = pos + 1
    while j < len(text) and text[j] != "\n":
        if text[j] == "\\" and j + 1 < len(text):
            j += 2
            continue
        if text[j] == "$":
            break
        j += 1
    if j >= len(text) or text[j] != "$":
        return True
    inner = text[pos + 1 : j]
    if not inner or inner[-1].isspace():
        return True
    # Strong math evidence inside $...$ overrides currency heuristic
    if any(tok in inner for tok in ("\\", "^", "_", "=", "+", "×", "·", "<", ">")):
        return False
    # Price followed by CJK / Chinese parens / prose punctuation = currency
    if re.match(r"^\d+(?:[.,]\d{1,2})?(?:\D|$)", inner):
        if re.search(r"[\u4e00-\u9fff（）()、；，：元人民币]|(?:USD|CNY|RMB)", inner):
            return True
    return False


def _find_closing_delim(text: str, start: int, delim: str) -> int:
    """Find closing delimiter index respecting backtick spans and backslash escapes."""
    dlen = len(delim)
    i = start
    in_code = False
    while i < len(text):
        ch = text[i]
        if ch == "\\" and not in_code and i + 1 < len(text):
            i += 2
            continue
        if ch == "`":
            in_code = not in_code
            i += 1
            continue
        if not in_code and text.startswith(delim, i):
            return i
        i += 1
    return -1


def parse_inline_md(
    text: str,
    *,
    bold: bool = False,
    italic: bool = False,
) -> List[RunSeg]:
    segs: List[RunSeg] = []
    i = 0
    n = len(text)

    def push(txt: str, b: bool = bold, it: bool = italic, mono: bool = False, color: Optional[RGBColor] = None) -> None:
        if not txt:
            return
        if (
            segs
            and segs[-1].bold == b
            and segs[-1].italic == it
            and segs[-1].mono == mono
            and not segs[-1].sub
            and not segs[-1].sup
            and segs[-1].color == color
        ):
            segs[-1].text += txt
        else:
            segs.append(RunSeg(txt, bold=b, italic=it, mono=mono, color=color))

    while i < n:
        ch = text[i]

        # Backslash escape for Markdown/currency specials
        if ch == "\\" and i + 1 < n and text[i + 1] in "$*`\\[]":
            push(text[i + 1])
            i += 2
            continue

        # Bold **...**
        if text.startswith("**", i):
            end = _find_closing_delim(text, i + 2, "**")
            if end != -1 and end > i + 2:
                segs.extend(parse_inline_md(text[i + 2 : end], bold=True, italic=italic))
                i = end + 2
                continue
            push("**")
            i += 2
            continue

        # Inline code `...`
        if ch == "`":
            end = text.find("`", i + 1)
            if end != -1 and end > i + 1:
                push(text[i + 1 : end], b=bold, it=italic, mono=True, color=COLOR_CODE)
                i = end + 1
                continue
            push("`")
            i += 1
            continue

        # Inline LaTeX $...$ (currency-safe)
        if ch == "$" and not text.startswith("$$", i):
            if _is_currency_dollar(text, i):
                push("$")
                i += 1
                continue
            end = i + 1
            while end < n and text[end] != "\n":
                if text[end] == "\\" and end + 1 < n:
                    end += 2
                    continue
                if text[end] == "$":
                    break
                end += 1
            if end < n and text[end] == "$" and end > i + 1 and not text[end - 1].isspace():
                math_expr = text[i + 1 : end]
                math_segs, _ = parse_latex_math(math_expr, base_bold=bold)
                segs.extend(math_segs)
                i = end + 1
                continue
            push("$")
            i += 1
            continue

        # Italic *...*
        if ch == "*" and (i + 1 < n and not text[i + 1].isspace()):
            end = _find_closing_delim(text, i + 1, "*")
            if end != -1 and end > i + 1 and not text[end - 1].isspace():
                segs.extend(parse_inline_md(text[i + 1 : end], bold=bold, italic=True))
                i = end + 1
                continue
            push("*")
            i += 1
            continue

        # Markdown link [label](url)
        if ch == "[":
            m = re.match(r"^\[([^\]]+)\]\(([^)]+)\)", text[i:])
            if m:
                inner_segs = parse_inline_md(m.group(1), bold=bold, italic=italic)
                for sg in inner_segs:
                    if sg.color is None:
                        sg.color = COLOR_ACCENT
                segs.extend(inner_segs)
                i += m.end()
                continue
            push("[")
            i += 1
            continue

        push(ch)
        i += 1

    return segs


def add_rich_runs(
    paragraph,
    text: str,
    base_size: float = 10.5,
    base_color: RGBColor = COLOR_TEXT,
    base_bold: bool = False,
    base_italic: bool = False,
    cjk_font: str = "Noto Serif CJK SC",
    latin_font: str = "Times New Roman",
) -> None:
    segs = parse_inline_md(text, bold=base_bold, italic=base_italic)
    for sg in segs:
        r = paragraph.add_run(sg.text)
        if sg.mono:
            col = sg.color if (base_color != RGBColor(0xFF, 0xFF, 0xFF)) else base_color
            set_run_font(
                r,
                "DejaVu Sans Mono",
                "Noto Sans Mono CJK SC",
                max(base_size - 0.9, 6.8),
                bold=sg.bold,
                italic=False,
                color=col or COLOR_CODE,
                subscript=sg.sub,
                superscript=sg.sup,
            )
        else:
            col = sg.color if sg.color is not None else base_color
            set_run_font(
                r,
                latin_font,
                cjk_font,
                base_size,
                bold=sg.bold,
                italic=sg.italic,
                color=col,
                subscript=sg.sub,
                superscript=sg.sup,
            )


def add_display_equation(doc: Document, expr: str) -> None:
    segs, tag = parse_latex_math(expr, base_bold=False)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(5)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.25
    if tag:
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.tab_stops.add_tab_stop(Cm(PRINTABLE_WIDTH_CM / 2.0), WD_TAB_ALIGNMENT.CENTER)
        p.paragraph_format.tab_stops.add_tab_stop(Cm(PRINTABLE_WIDTH_CM), WD_TAB_ALIGNMENT.RIGHT)
        t_lead = p.add_run("\t")
        set_run_font(t_lead, size_pt=10.5)
    else:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    for sg in segs:
        r = p.add_run(sg.text)
        set_run_font(
            r,
            "Times New Roman",
            "Noto Serif CJK SC",
            10.5,
            bold=sg.bold,
            italic=sg.italic,
            color=COLOR_PRIMARY,
            subscript=sg.sub,
            superscript=sg.sup,
        )
    if tag:
        r_tab = p.add_run("\t")
        set_run_font(r_tab, size_pt=10.5)
        r_tag = p.add_run(f"({tag})")
        set_run_font(r_tag, "Times New Roman", "Noto Serif CJK SC", 10.0, italic=False, color=COLOR_PRIMARY)


# ---------------------------------------------------------------------------
# Table layout, proportional widths & vMerge support
# ---------------------------------------------------------------------------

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


def _visual_width(text: str) -> float:
    # Strip markdown markers lightly for width estimation
    t = re.sub(r"\*\*|`|\$", "", text)
    w = 0.0
    for ch in t:
        if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef":
            w += 1.85
        else:
            w += 0.95
    return w


def compute_col_widths_dxa(rows: List[List[str]], ncols: int) -> List[int]:
    scores: List[float] = []
    for ci in range(ncols):
        hdr_w = _visual_width(rows[0][ci]) if ci < len(rows[0]) else 4.0
        body_ws = sorted(_visual_width(r[ci]) for r in rows[1:] if ci < len(r) and r[ci].strip())
        if body_ws:
            p75 = body_ws[min(len(body_ws) - 1, int(0.75 * len(body_ws)))]
            max_w = body_ws[-1]
            raw = max(min(hdr_w, 16.0), min(p75, 28.0) * 0.75 + min(max_w, 34.0) * 0.25)
        else:
            raw = max(hdr_w, 4.0)
        # Keep short numeric/index columns compact
        scores.append(max(raw, 3.2))

    min_col_dxa = max(480, int(PRINTABLE_WIDTH_DXA * (0.06 if ncols >= 8 else 0.075)))
    total_score = sum(scores)
    widths = [max(min_col_dxa, int(round(PRINTABLE_WIDTH_DXA * s / total_score))) for s in scores]

    # Rescale excess proportionally back to exact PRINTABLE_WIDTH_DXA
    diff = PRINTABLE_WIDTH_DXA - sum(widths)
    if diff != 0:
        adjustable = [i for i, w in enumerate(widths) if w + diff >= min_col_dxa or diff > 0]
        if not adjustable:
            adjustable = list(range(ncols))
        # Adjust widest columns smoothly
        order = sorted(adjustable, key=lambda idx: widths[idx], reverse=(diff < 0))
        idx_k = 0
        step = 1 if diff > 0 else -1
        while diff != 0:
            ci = order[idx_k % len(order)]
            if step < 0 and widths[ci] <= min_col_dxa:
                idx_k += 1
                if idx_k > ncols * 4:
                    break
                continue
            widths[ci] += step
            diff -= step
            idx_k += 1
    return widths


def add_table(doc: Document, rows: List[List[str]], aligns: List[WD_ALIGN_PARAGRAPH]) -> None:
    if not rows:
        return
    ncols = max(len(r) for r in rows)
    table = doc.add_table(rows=len(rows), cols=ncols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    col_widths = compute_col_widths_dxa(rows, ncols)
    set_table_fixed_layout(table, col_widths)
    set_table_borders(table)

    # Adaptive typography for dense tables
    if ncols >= 8:
        hdr_pt, body_pt, pad_lr, pad_tb = 7.6, 7.3, 40, 50
    elif ncols >= 6:
        hdr_pt, body_pt, pad_lr, pad_tb = 8.6, 8.2, 60, 58
    else:
        hdr_pt, body_pt, pad_lr, pad_tb = 9.2, 8.8, 80, 62

    # Repeat header row across page breaks
    hdr_trPr = table.rows[0]._tr.get_or_add_trPr()
    hdr_trPr.append(OxmlElement("w:tblHeader"))

    # Detect vertical-merge continuation rows in col 0 (e.g., 03_外文翻译 Table 1)
    vmerge_state: Dict[int, str] = {}
    has_vmerge_col0 = False
    for ri in range(1, len(rows)):
        c0 = rows[ri][0].strip() if len(rows[ri]) > 0 else ""
        has_other = any((rows[ri][c].strip() if c < len(rows[ri]) else "") for c in range(1, ncols))
        if c0 == "" and has_other and ri >= 2:
            vmerge_state[ri] = "continue"
            has_vmerge_col0 = True
            if (ri - 1) not in vmerge_state:
                vmerge_state[ri - 1] = "restart"

    # Alternate shading by row-group when col 0 uses vMerge
    group_idx = 0
    for ri, row in enumerate(rows):
        tr = table.rows[ri]
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        if ri >= 1 and vmerge_state.get(ri) != "continue":
            group_idx += 1

        for ci in range(ncols):
            txt = row[ci] if ci < len(row) else ""
            cell = tr.cells[ci]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            set_cell_width_dxa(cell, col_widths[ci])
            set_cell_margins(cell, top=pad_tb, bottom=pad_tb, left=pad_lr, right=pad_lr)

            if ci == 0 and ri in vmerge_state:
                set_cell_vmerge(cell, "restart" if vmerge_state[ri] == "restart" else None)

            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.12
            p.alignment = aligns[ci] if ci < len(aligns) else WD_ALIGN_PARAGRAPH.LEFT

            if ri == 0:
                set_cell_shading(cell, HEADER_BG)
                add_rich_runs(
                    p,
                    txt,
                    base_size=hdr_pt,
                    base_color=RGBColor(0xFF, 0xFF, 0xFF),
                    base_bold=True,
                    cjk_font="Noto Sans CJK SC",
                    latin_font="Arial",
                )
            else:
                use_alt = (group_idx % 2 == 0) if has_vmerge_col0 else (ri % 2 == 0)
                if use_alt:
                    set_cell_shading(cell, ALT_ROW_BG)
                if ci == 0 and vmerge_state.get(ri) == "continue":
                    continue
                add_rich_runs(
                    p,
                    txt,
                    base_size=body_pt,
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


# ---------------------------------------------------------------------------
# Main Markdown -> DOCX converter
# ---------------------------------------------------------------------------

CHAPTER_RE = re.compile(r"^第\s*[0-9一二三四五六七八九十]+\s*章|^(参考文献|致谢|附录)")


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
    pending_page_break = False

    def apply_pending_break(paragraph) -> None:
        nonlocal pending_page_break
        if pending_page_break:
            paragraph.paragraph_format.page_break_before = True
            pending_page_break = False

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()

        # Fenced code block (with Mermaid safety guard)
        if stripped.startswith("```"):
            if not in_code:
                in_code = True
                code_lang = stripped[3:].strip()
                code_buf = []
            else:
                in_code = False
                if code_lang.lower() == "mermaid":
                    p = doc.add_paragraph()
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(6)
                    apply_pending_break(p)
                    r = p.add_run("[结构示意图请参见配套高清 PNG 图件]")
                    set_run_font(r, cjk_font="Noto Sans CJK SC", size_pt=9.5, italic=True, color=COLOR_MUTED)
                    print(f"[WARN] Mermaid block replaced with placeholder in {md_path.name}", file=sys.stderr)
                elif code_buf:
                    p = doc.add_paragraph()
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(6)
                    p.paragraph_format.left_indent = Cm(0.4)
                    p.paragraph_format.right_indent = Cm(0.4)
                    p.paragraph_format.line_spacing = 1.1
                    apply_pending_break(p)
                    set_paragraph_shading(p, CODE_BG, left_border_hex=BORDER_COLOR)
                    label = f"[{code_lang}] " if code_lang else ""
                    r = p.add_run(label + "\n".join(code_buf))
                    set_run_font(r, "DejaVu Sans Mono", "Noto Sans Mono CJK SC", 8.2, color=COLOR_TEXT)
                code_buf = []
                code_lang = ""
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
            add_display_equation(doc, joined)
            if pending_page_break:
                apply_pending_break(doc.paragraphs[-1])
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

        # Page break hint <!-- pagebreak --> attaches to the NEXT real block
        if stripped.lower() == "<!-- pagebreak -->":
            pending_page_break = True
            i += 1
            continue

        # Standalone image ![alt](path)
        m_img = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", stripped)
        if m_img:
            n_before = len(doc.paragraphs)
            add_figure(doc, md_path, m_img.group(1), m_img.group(2))
            if pending_page_break and len(doc.paragraphs) > n_before:
                apply_pending_break(doc.paragraphs[n_before])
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
                apply_pending_break(p)
                add_rich_runs(
                    p,
                    htxt,
                    base_size=20 if is_thesis else 18,
                    base_color=COLOR_PRIMARY,
                    base_bold=True,
                    cjk_font="Noto Sans CJK SC",
                    latin_font="Arial",
                )
                set_paragraph_bottom_border(p, color=HEADER_BG, sz="12")
            else:
                p = doc.add_paragraph(style=f"Heading {lvl}")
                p.paragraph_format.space_before = Pt({1: 14, 2: 11, 3: 8, 4: 6}[lvl])
                p.paragraph_format.space_after = Pt({1: 6, 2: 4, 3: 3, 4: 2}[lvl])
                p.paragraph_format.keep_with_next = True
                if lvl == 1 and is_thesis and CHAPTER_RE.search(htxt):
                    p.paragraph_format.page_break_before = True
                    pending_page_break = False
                else:
                    apply_pending_break(p)
                add_rich_runs(
                    p,
                    htxt,
                    base_size={1: 15.5, 2: 13.0, 3: 11.5, 4: 10.5}[lvl],
                    base_color=COLOR_PRIMARY if lvl <= 2 else (COLOR_ACCENT if lvl == 3 else COLOR_TEXT),
                    base_bold=True,
                    cjk_font="Noto Sans CJK SC",
                    latin_font="Arial",
                )
                # Replace static Markdown bullet list under thesis "## 目录" with native Word TOC field
                if is_thesis and lvl == 2 and htxt == "目录":
                    i += 1
                    toc_entries: List[Tuple[int, str]] = []
                    while i < len(lines):
                        s_t = lines[i].strip()
                        if not s_t:
                            i += 1
                            continue
                        if s_t == "---" or s_t.startswith("#"):
                            break
                        m_b = re.match(r"^(\s*)[-*]\s+(.+)$", lines[i])
                        if m_b:
                            indent_lvl = 1 if len(m_b.group(1)) >= 2 else 0
                            toc_entries.append((indent_lvl, m_b.group(2).strip()))
                            i += 1
                            continue
                        break
                    add_toc_field(doc, toc_entries)
                    continue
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
            apply_pending_break(p)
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
            apply_pending_break(p)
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
            apply_pending_break(p)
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
            apply_pending_break(p)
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
            apply_pending_break(p)
            add_rich_runs(
                p,
                stripped,
                base_size=9.5,
                base_color=COLOR_PRIMARY,
                cjk_font="Noto Sans CJK SC",
                latin_font="Arial",
            )
            i += 1
            continue

        # Normal paragraph
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_before = Pt(1.5)
        p.paragraph_format.space_after = Pt(4)
        p.paragraph_format.line_spacing = 1.42
        apply_pending_break(p)
        if (
            re.search(r"[\u4e00-\u9fff]", stripped)
            and not stripped.startswith("**摘要")
            and not stripped.startswith("**关键词")
            and not stripped.startswith("**学校")
            and not stripped.startswith("**题目")
            and not stripped.startswith("**英文题目")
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


# ---------------------------------------------------------------------------
# Automated OOXML leak & structural self-check
# ---------------------------------------------------------------------------

def audit_docx(docx_path: pathlib.Path) -> Dict[str, object]:
    doc = Document(str(docx_path))
    is_thesis = "论文" in docx_path.name

    backticks = 0
    math_dollars = 0
    raw_cmds = 0
    corrupted_left = 0
    raw_bold = 0
    raw_mermaid = 0
    raw_caret = 0
    raw_brace_sub = 0
    samples: List[str] = []

    def check_run(txt: str, is_mono: bool, loc: str) -> None:
        nonlocal backticks, math_dollars, raw_cmds, corrupted_left, raw_bold, raw_mermaid, raw_caret, raw_brace_sub
        if "`" in txt:
            backticks += txt.count("`")
            samples.append(f"{loc}: backtick {txt[:60]!r}")
        if "**" in txt:
            raw_bold += txt.count("**")
            samples.append(f"{loc}: ** {txt[:60]!r}")
        if "≤ft" in txt:
            corrupted_left += txt.count("≤ft")
            samples.append(f"{loc}: <=ft {txt[:60]!r}")
        if "```mermaid" in txt.lower():
            raw_mermaid += 1
            samples.append(f"{loc}: mermaid")
        # Allow legitimate currency values like $3.80 or $36.21
        stripped_currency = re.sub(r"\$\d+(?:[.,]\d{2})\b", "", txt)
        if "$" in stripped_currency:
            math_dollars += stripped_currency.count("$")
            samples.append(f"{loc}: dollar {txt[:60]!r}")
        m_cmd = re.findall(r"\\[A-Za-z]+", txt)
        if m_cmd:
            raw_cmds += len(m_cmd)
            samples.append(f"{loc}: cmd {m_cmd} in {txt[:60]!r}")
        if not is_mono and "^" in txt:
            raw_caret += txt.count("^")
            samples.append(f"{loc}: caret {txt[:60]!r}")
        if not is_mono and ("_{" in txt or "^{" in txt):
            raw_brace_sub += 1
            samples.append(f"{loc}: brace_sub {txt[:60]!r}")

    def is_mono_run(run) -> bool:
        rpr = run._r.find(qn("w:rPr"))
        if rpr is None:
            return False
        rf = rpr.find(qn("w:rFonts"))
        return rf is not None and "Mono" in (rf.get(qn("w:ascii")) or "")

    for pi, p in enumerate(doc.paragraphs):
        for r in p.runs:
            if r.text:
                check_run(r.text, is_mono_run(r), f"P{pi}")

    unmerged_empty = 0
    for ti, t in enumerate(doc.tables):
        for ri, tr in enumerate(t._tbl.findall(qn("w:tr"))):
            tcs = tr.findall(qn("w:tc"))
            for ci, tc in enumerate(tcs):
                tcPr = tc.find(qn("w:tcPr"))
                vm = tcPr.find(qn("w:vMerge")) if tcPr is not None else None
                is_vm_cont = vm is not None and vm.get(qn("w:val")) is None
                cell_txt = "".join(t_el.text or "" for t_el in tc.iter(qn("w:t"))).strip()
                if ri >= 1 and not cell_txt and not is_vm_cont:
                    unmerged_empty += 1
                    samples.append(f"T{ti}R{ri}C{ci}: empty unmerged cell")
                for r in tc.iter(qn("w:r")):
                    txt = "".join(t_el.text or "" for t_el in r.findall(qn("w:t")))
                    if txt:
                        rpr = r.find(qn("w:rPr"))
                        rf = rpr.find(qn("w:rFonts")) if rpr is not None else None
                        mono = rf is not None and "Mono" in (rf.get(qn("w:ascii")) or "")
                        check_run(txt, mono, f"T{ti}R{ri}C{ci}")

    # Check orphaned headings before page breaks & chapter pageBreakBefore
    orphans = 0
    chapter_pb_ok = 0
    chapter_pb_expected = 0
    paras = doc.paragraphs
    for pi, p in enumerate(paras):
        style_name = p.style.name if p.style else ""
        if style_name.startswith("Heading"):
            xml_str = ET.tostring(p._p, encoding="unicode")
            if 'type="page"' in xml_str:
                orphans += 1
                samples.append(f"P{pi}: heading has inline page break")
            if pi + 1 < len(paras):
                nxt_xml = ET.tostring(paras[pi + 1]._p, encoding="unicode")
                if not paras[pi + 1].text.strip() and 'type="page"' in nxt_xml:
                    orphans += 1
                    samples.append(f"P{pi}->P{pi+1}: orphan heading before page break")
            if is_thesis and style_name == "Heading 1" and CHAPTER_RE.search(p.text.strip()):
                chapter_pb_expected += 1
                if p.paragraph_format.page_break_before:
                    chapter_pb_ok += 1
                else:
                    samples.append(f"P{pi}: missing pageBreakBefore on {p.text.strip()!r}")

    # Check TOC field presence on thesis
    with zipfile.ZipFile(docx_path) as zf:
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
        has_toc = "TOC \\o" in doc_xml
        settings_xml = zf.read("word/settings.xml").decode("utf-8") if "word/settings.xml" in zf.namelist() else ""
        has_update_fields = "updateFields" in settings_xml

    return {
        "file": docx_path.name,
        "bytes": docx_path.stat().st_size,
        "paras": len(doc.paragraphs),
        "tables": len(doc.tables),
        "media": len(media),
        "backticks": backticks,
        "math_dollars": math_dollars,
        "raw_cmds": raw_cmds,
        "corrupted_left": corrupted_left,
        "raw_bold": raw_bold,
        "raw_mermaid": raw_mermaid,
        "raw_caret": raw_caret,
        "raw_brace_sub": raw_brace_sub,
        "unmerged_empty": unmerged_empty,
        "orphans": orphans,
        "chapter_pb": f"{chapter_pb_ok}/{chapter_pb_expected}" if is_thesis else "n/a",
        "toc_field": has_toc if is_thesis else "n/a",
        "update_fields": has_update_fields if is_thesis else "n/a",
        "samples": samples[:10],
    }


def main() -> int:
    check_only = "--check" in sys.argv
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ok = 0
    failed_audit = 0

    for src_name, dst_name, hdr in TARGETS:
        src = DOCS_DIR / src_name
        dst = OUT_DIR / dst_name
        if not src.exists():
            print(f"[SKIP] missing {src}", file=sys.stderr)
            continue
        if not check_only:
            convert_markdown_to_docx(src, dst, hdr)
        if not dst.exists():
            print(f"[FAIL] missing {dst}", file=sys.stderr)
            failed_audit += 1
            continue
        rep = audit_docx(dst)
        leaks = (
            int(rep["backticks"])
            + int(rep["math_dollars"])
            + int(rep["raw_cmds"])
            + int(rep["corrupted_left"])
            + int(rep["raw_bold"])
            + int(rep["raw_mermaid"])
            + int(rep["raw_caret"])
            + int(rep["raw_brace_sub"])
            + int(rep["unmerged_empty"])
            + int(rep["orphans"])
        )
        pb_fail = False
        if "论文" in dst_name:
            pb_ok, pb_exp = rep["chapter_pb"].split("/")
            pb_fail = (pb_ok != pb_exp) or (not rep["toc_field"]) or (not rep["update_fields"])
        status = "PASS" if (leaks == 0 and not pb_fail) else "FAIL"
        if status == "FAIL":
            failed_audit += 1
        print(
            f"[{status}] {rep['file']}: {rep['bytes']} B, P={rep['paras']}, T={rep['tables']}, "
            f"img={rep['media']} | `={rep['backticks']} $={rep['math_dollars']} \\cmd={rep['raw_cmds']} "
            f"≤ft={rep['corrupted_left']} **={rep['raw_bold']} ^={rep['raw_caret']} "
            f"empty={rep['unmerged_empty']} orphan={rep['orphans']} "
            f"ch_pb={rep['chapter_pb']} toc={rep['toc_field']}"
        )
        for s in rep["samples"]:
            print(f"    -> {s}")
        ok += 1

    return 0 if (ok == len(TARGETS) and failed_audit == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
