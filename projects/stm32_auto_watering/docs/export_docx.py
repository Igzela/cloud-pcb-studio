#!/usr/bin/env python3
"""Export graduation design Markdown documents to CUST-compliant academic DOCX & PDF.

Follows 长春理工大学《长理工教字〔2021〕18号》and BEM800 academic typography:
  - A4 (21.0 x 29.7 cm), Top/Bottom 2.54 cm (1440 dxa), Left/Right 3.17 cm (1797 dxa),
    Gutter 0 cm, Header/Footer 1.27 cm (720 dxa), Printable width 14.66 cm (8312 dxa).
  - Pure monochrome (#000000) academic palette, snapToGrid disabled, 1.25x line spacing.
  - Fonts: CJK 宋体 (and 黑体 for 关键词 label), Latin/digits Times New Roman.
  - Body: 小四 (12 pt), justified, 2-char (24 pt) first-line indent.
  - H1: 三号 (16 pt) bold centered; H2: 四号 (14 pt) bold left indent 2 chars (28 pt);
    H3/H4: 小四 (12 pt) bold left indent 2 chars (24 pt).
  - 04_毕业设计论文.docx uses exact 4-section Word architecture (长理工教字〔2021〕18号 表 3.1):
      * Section 1 (no hdr/ftr): Cover Page + Originality Commitment reservation page.
      * Section 2 (upperRoman I, II): 摘  要, Abstract.
      * Section 3 (upperRoman I...): native TOC + PAGEREF (摘要、目录分别编码).
      * Section 4 (decimal 1, 2, 3...): Body chapters + continuous 参考文献/致谢/附录.
  - Standard three-line tables (三线表): 1.5 pt top/bottom, 0.75 pt header bottom, no fill.
  - Centered equations with right-aligned tags at 14.66 cm; superscript Times New Roman
    小五 (9 pt) in-text citations (preserving inline 文献[n]).
  - Optional --anon flag also exports 04_毕业设计论文_匿名版.docx (教务处〔2023〕57号).
  - Optional --pdf flag exports docs/pdf/*.pdf via headless LibreOffice (isolated profile).
  - Built-in --check OOXML, margin, pagination, three-line table, font, mono, anon, and leak audit.
"""

from __future__ import annotations

import os
import pathlib
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Cm, Pt, RGBColor

DOCS_DIR = pathlib.Path(__file__).resolve().parent
OUT_DIR = DOCS_DIR / "docx"
PDF_DIR = DOCS_DIR / "pdf"

# (src_md, dst_docx, running_header_text)
TARGETS: List[Tuple[str, str, str]] = [
    ("01_开题报告.md", "01_开题报告.docx", "长春理工大学本科生毕业设计开题报告"),
    ("02_文献综述.md", "02_文献综述.docx", "长春理工大学本科生毕业设计文献综述"),
    ("03_外文翻译.md", "03_外文翻译.docx", "长春理工大学本科生毕业设计外文翻译"),
    ("04_毕业设计论文.md", "04_毕业设计论文.docx", "长春理工大学本科生毕业设计"),
]

# A4 & CUST (长理工教字〔2021〕18号 表 3.1) geometry in twips (dxa)
PAGE_WIDTH_DXA = 11906    # 21.0 cm
PAGE_HEIGHT_DXA = 16838   # 29.7 cm
MARGIN_TB_DXA = 1440      # 2.54 cm
MARGIN_LR_DXA = 1797      # 3.17 cm
HEADER_DIST_DXA = 720     # 1.27 cm
FOOTER_DIST_DXA = 720     # 1.27 cm
GUTTER_DXA = 0            # 0 cm

PRINTABLE_WIDTH_DXA = PAGE_WIDTH_DXA - 2 * MARGIN_LR_DXA  # 8312 dxa
PRINTABLE_WIDTH_CM = 14.66
MAX_IMAGE_WIDTH_CM = 13.8

# Pure monochrome academic palette (BEM800 style)
COLOR_BLACK = RGBColor(0x00, 0x00, 0x00)
COLOR_PRIMARY = COLOR_BLACK
COLOR_ACCENT = COLOR_BLACK
COLOR_TEXT = COLOR_BLACK
COLOR_MUTED = COLOR_BLACK
COLOR_CODE = COLOR_BLACK

CODE_BG = "F8F9FA"
CODE_BORDER = "CCCCCC"
QUOTE_BORDER = "666666"

FONT_CJK_BODY = "宋体"
FONT_CJK_HEI = "黑体"
FONT_LATIN = "Times New Roman"
FONT_MONO = "DejaVu Sans Mono"

MONO_FONT_RE = re.compile(r"(Mono|Courier|Consolas)", re.IGNORECASE)
LONG_ASCII_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]{18,}")
LONG_PATH_LIST_RE = re.compile(
    r"[A-Za-z0-9_./:-]{24,}|[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8}"
)

# Thesis metadata for cover page
THESIS_UNIVERSITY = "长 春 理 工 大 学"
THESIS_UNIVERSITY_ANON = "****"
THESIS_HEADER_ANON = "本科生毕业设计"
THESIS_DOC_TYPE = "本科生毕业设计说明书"
THESIS_TITLE_ZH = "基于 STM32 的盆栽自动浇水系统设计"
THESIS_TITLE_EN = "Design of an Automatic Potted-Plant Watering System Based on STM32"
THESIS_DATE = "二〇二七届"
THESIS_COVER_ROWS: List[Tuple[str, str]] = [
    ("学院：", "电子信息工程学院"),
    ("专业：", "电子信息工程"),
    ("学生姓名：", "\u00a0"),
    ("学号：", "\u00a0"),
    ("指导教师：", "刘颖  副教授"),
    ("设计地点：", "电子信息工程系专业实验室"),
]
THESIS_COVER_ROWS_ANON: List[Tuple[str, str]] = [
    ("学院：", "****"),
    ("专业：", "****"),
    ("学生姓名：", "匿名"),
    ("学号：", "****"),
    ("指导教师：", "匿名"),
    ("设计地点：", "****"),
]
ORIGINALITY_TITLE = "本科生毕业设计（论文）原创承诺书"
ORIGINALITY_BODY = (
    "本页预留。正式承诺书以学校发布版本为准，"
    "由学生本人核对学术规范及辅助工具使用说明后填写。"
)
ORIGINALITY_BODY_ANON = "本页为匿名查重版预留页，已隐去个人与学校信息。"
ACK_ANON_BODY = "（本版本为匿名盲审及查重专用版，已按教务处〔2023〕57号要求隐去个人、导师及学校致谢信息。）"
ANON_THESIS_DOCX = "04_毕业设计论文_匿名版.docx"
ANON_FORBIDDEN_TERMS = ("刘颖", "长春理工大学")

# Headings control
CHAPTER_BREAK_RE = re.compile(r"^第\s*[0-9一二三四五六七八九十]+\s*章|^结论$")
CONTINUOUS_H1_RE = re.compile(r"^(参考文献|致谢|附录)")
CITE_RE = re.compile(r"^\[([1-9]\d{0,2}(?:\s*[,，\-–—]\s*[1-9]\d{0,2})*)\]")
TRAILING_PUNCT_RE = re.compile(r"[。，；：、.,;:]+$")
CAPTION_REV_STANDALONE_RE = re.compile(r"\s*[（(]\s*Rev\.?\s*\d+(?:\.\d+)*\s*[）)]", re.IGNORECASE)
CAPTION_REV_INSIDE_RE = re.compile(r"\s*[，,]\s*Rev\.?\s*\d+(?:\.\d+)*(?=\s*[）)])", re.IGNORECASE)

# Valid OOXML sectPr child order for placing w:pgNumType safely
_SECTPR_AFTER_PGNUM = (
    qn("w:cols"),
    qn("w:formProt"),
    qn("w:vAlign"),
    qn("w:noEndnote"),
    qn("w:titlePg"),
    qn("w:textDirection"),
    qn("w:bidi"),
    qn("w:rtlGutter"),
    qn("w:docGrid"),
    qn("w:printerSettings"),
    qn("w:sectPrChange"),
)


def strip_trailing_punct(text: str) -> str:
    return TRAILING_PUNCT_RE.sub("", text.strip())


def clean_caption_text(text: str) -> str:
    """Strip stray (Rev X.Y) suffixes and trailing punctuation from captions."""
    t = CAPTION_REV_STANDALONE_RE.sub("", text.strip())
    t = CAPTION_REV_INSIDE_RE.sub("", t)
    return strip_trailing_punct(t)


def insert_soft_breaks(text: str) -> str:
    """Insert zero-width spaces after /, _, - inside long ASCII tokens (len >= 18)."""
    if len(text) < 18:
        return text

    def _repl(m: re.Match) -> str:
        tok = m.group(0)
        return re.sub(r"([/_-])(?=[A-Za-z0-9])", "\\1\u200b", tok)

    return LONG_ASCII_TOKEN_RE.sub(_repl, text)


def _list_alignment(item_text: str) -> WD_ALIGN_PARAGRAPH:
    """Left-align list items containing long file paths or unbroken ASCII tokens."""
    plain = item_text.replace("`", "").replace("**", "")
    if LONG_PATH_LIST_RE.search(plain):
        return WD_ALIGN_PARAGRAPH.LEFT
    return WD_ALIGN_PARAGRAPH.JUSTIFY


# ---------------------------------------------------------------------------
# Font & OOXML helpers
# ---------------------------------------------------------------------------

def set_element_fonts(rpr, latin_font: str, cjk_font: str) -> None:
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), latin_font)
    rfonts.set(qn("w:hAnsi"), latin_font)
    rfonts.set(qn("w:eastAsia"), cjk_font)
    rfonts.set(qn("w:cs"), latin_font)


def set_run_font(
    run,
    latin_font: str = FONT_LATIN,
    cjk_font: str = FONT_CJK_BODY,
    size_pt: float = 12.0,
    bold: bool = False,
    italic: bool = False,
    color: RGBColor = COLOR_BLACK,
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
    set_element_fonts(rpr, latin_font, cjk_font)


def disable_snap_to_grid(paragraph_or_style) -> None:
    """Disable East Asian document grid snapping so 1.25x line spacing is exact."""
    el = paragraph_or_style._p if hasattr(paragraph_or_style, "_p") else paragraph_or_style.element
    ppr = el.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        el.insert(0, ppr)
    stg = ppr.find(qn("w:snapToGrid"))
    if stg is None:
        stg = OxmlElement("w:snapToGrid")
        ppr.append(stg)
    stg.set(qn("w:val"), "0")


def set_paragraph_outline_level(paragraph, level: int) -> None:
    """Set OOXML w:outlineLvl (0=H1, 1=H2, 2=H3) without changing visual style."""
    ppr = paragraph._p.get_or_add_pPr()
    for old in ppr.findall(qn("w:outlineLvl")):
        ppr.remove(old)
    ol = OxmlElement("w:outlineLvl")
    ol.set(qn("w:val"), str(level))
    ppr.append(ol)


def set_paragraph_bottom_border(paragraph, color: str = "000000", sz: str = "6", space: str = "3") -> None:
    ppr = paragraph._p.get_or_add_pPr()
    for old in ppr.findall(qn("w:pBdr")):
        ppr.remove(old)
    pbdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:bottom w:val="single" w:sz="{sz}" w:space="{space}" w:color="{color}"/>'
        f'</w:pBdr>'
    )
    ppr.append(pbdr)


def set_paragraph_shading(paragraph, fill_hex: Optional[str] = None, left_border_hex: Optional[str] = None) -> None:
    ppr = paragraph._p.get_or_add_pPr()
    if fill_hex:
        for old in ppr.findall(qn("w:shd")):
            ppr.remove(old)
        ppr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'))
    if left_border_hex:
        for old in ppr.findall(qn("w:pBdr")):
            ppr.remove(old)
        pbdr = parse_xml(
            f'<w:pBdr {nsdecls("w")}>'
            f'  <w:left w:val="single" w:sz="12" w:space="6" w:color="{left_border_hex}"/>'
            f'</w:pBdr>'
        )
        ppr.append(pbdr)


def set_code_block_style(paragraph, fill_hex: str = CODE_BG, border_hex: str = CODE_BORDER) -> None:
    """Style fenced code blocks with #F8F9FA shading and 0.5 pt #CCCCCC 4-sided border."""
    ppr = paragraph._p.get_or_add_pPr()
    for old in ppr.findall(qn("w:shd")):
        ppr.remove(old)
    ppr.append(parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>'))
    for old in ppr.findall(qn("w:pBdr")):
        ppr.remove(old)
    pbdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="4" w:space="4" w:color="{border_hex}"/>'
        f'  <w:left w:val="single" w:sz="4" w:space="6" w:color="{border_hex}"/>'
        f'  <w:bottom w:val="single" w:sz="4" w:space="4" w:color="{border_hex}"/>'
        f'  <w:right w:val="single" w:sz="4" w:space="6" w:color="{border_hex}"/>'
        f'</w:pBdr>'
    )
    ppr.append(pbdr)


def clear_cell_shading(cell) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:shd")):
        tcPr.remove(old)


def set_cell_width_dxa(cell, width_dxa: int) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcW")):
        tcPr.remove(old)
    tcW = OxmlElement("w:tcW")
    tcW.set(qn("w:w"), str(width_dxa))
    tcW.set(qn("w:type"), "dxa")
    tcPr.append(tcW)


def set_cell_vmerge(cell, val: Optional[str]) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:vMerge")):
        tcPr.remove(old)
    vMerge = OxmlElement("w:vMerge")
    if val is not None:
        vMerge.set(qn("w:val"), val)
    tcPr.append(vMerge)


def set_cell_margins(cell, top: int = 55, bottom: int = 55, left: int = 60, right: int = 60) -> None:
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


def set_cell_borders(
    cell,
    *,
    top: Optional[Tuple[str, str, str]] = None,
    bottom: Optional[Tuple[str, str, str]] = None,
    left: Optional[Tuple[str, str, str]] = None,
    right: Optional[Tuple[str, str, str]] = None,
) -> None:
    """Set explicit cell borders. Each side is (val, sz, color) or None to omit."""
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn("w:tcBorders")):
        tcPr.remove(old)
    parts = [f'<w:tcBorders {nsdecls("w")}>']
    for name, spec in (("top", top), ("left", left), ("bottom", bottom), ("right", right)):
        if spec is None:
            continue
        val, sz, color = spec
        if val == "nil":
            parts.append(f'<w:{name} w:val="nil"/>')
        else:
            parts.append(f'<w:{name} w:val="{val}" w:sz="{sz}" w:space="0" w:color="{color}"/>')
    parts.append("</w:tcBorders>")
    tcPr.append(parse_xml("".join(parts)))


def set_table_three_line_borders(table) -> None:
    """Standard academic three-line table (三线表): 1.5 pt top/bottom, no vertical/inner lines."""
    tblPr = table._tbl.tblPr
    for old in tblPr.findall(qn("w:tblBorders")):
        tblPr.remove(old)
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        f'  <w:bottom w:val="single" w:sz="12" w:space="0" w:color="000000"/>'
        f'  <w:left w:val="nil"/>'
        f'  <w:right w:val="nil"/>'
        f'  <w:insideH w:val="nil"/>'
        f'  <w:insideV w:val="nil"/>'
        f'</w:tblBorders>'
    )
    tblPr.append(borders)


def set_table_borderless(table) -> None:
    tblPr = table._tbl.tblPr
    for old in tblPr.findall(qn("w:tblBorders")):
        tblPr.remove(old)
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'  <w:top w:val="nil"/>'
        f'  <w:bottom w:val="nil"/>'
        f'  <w:left w:val="nil"/>'
        f'  <w:right w:val="nil"/>'
        f'  <w:insideH w:val="nil"/>'
        f'  <w:insideV w:val="nil"/>'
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

    old_grid = tbl.find(qn("w:tblGrid"))
    if old_grid is not None:
        tbl.remove(old_grid)
    new_grid = OxmlElement("w:tblGrid")
    for w in col_widths_dxa:
        gc = OxmlElement("w:gridCol")
        gc.set(qn("w:w"), str(w))
        new_grid.append(gc)
    tblPr.addnext(new_grid)


def apply_section_geometry(section) -> None:
    sectPr = section._sectPr
    # Page size: A4 (11906 x 16838 dxa)
    pgSz = sectPr.find(qn("w:pgSz"))
    if pgSz is None:
        pgSz = OxmlElement("w:pgSz")
        sectPr.append(pgSz)
    pgSz.set(qn("w:w"), str(PAGE_WIDTH_DXA))
    pgSz.set(qn("w:h"), str(PAGE_HEIGHT_DXA))

    # Margins: Top/Bottom 2.54 cm (1440), Left/Right 3.17 cm (1797), Header/Footer 1.27 cm (720)
    pgMar = sectPr.find(qn("w:pgMar"))
    if pgMar is None:
        pgMar = OxmlElement("w:pgMar")
        sectPr.append(pgMar)
    pgMar.set(qn("w:top"), str(MARGIN_TB_DXA))
    pgMar.set(qn("w:bottom"), str(MARGIN_TB_DXA))
    pgMar.set(qn("w:left"), str(MARGIN_LR_DXA))
    pgMar.set(qn("w:right"), str(MARGIN_LR_DXA))
    pgMar.set(qn("w:header"), str(HEADER_DIST_DXA))
    pgMar.set(qn("w:footer"), str(FOOTER_DIST_DXA))
    pgMar.set(qn("w:gutter"), str(GUTTER_DXA))

    # Disable East Asian grid line-pitch enforcement where possible
    docGrid = sectPr.find(qn("w:docGrid"))
    if docGrid is not None:
        docGrid.set(qn("w:type"), "default")


def set_section_page_num_type(section, fmt: str = "decimal", start: int = 1) -> None:
    """Insert or update w:pgNumType in valid OOXML CT_SectPr child order."""
    sectPr = section._sectPr
    for old in sectPr.findall(qn("w:pgNumType")):
        sectPr.remove(old)
    el = OxmlElement("w:pgNumType")
    el.set(qn("w:fmt"), fmt)
    el.set(qn("w:start"), str(start))
    inserted = False
    for idx, child in enumerate(list(sectPr)):
        if child.tag in _SECTPR_AFTER_PGNUM:
            sectPr.insert(idx, el)
            inserted = True
            break
    if not inserted:
        sectPr.append(el)


def clear_header_footer(section) -> None:
    section.different_first_page_header_footer = False
    section.header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False
    for container in (section.header, section.footer):
        for p in list(container.paragraphs):
            p.text = ""
            pPr = p._p.find(qn("w:pPr"))
            if pPr is not None:
                for bdr in pPr.findall(qn("w:pBdr")):
                    pPr.remove(bdr)


def configure_header_footer(
    section,
    header_text: str,
    *,
    num_fmt: str = "decimal",
    num_start: Optional[int] = None,
) -> None:
    section.different_first_page_header_footer = False
    section.header.is_linked_to_previous = False
    section.footer.is_linked_to_previous = False

    hp = section.header.paragraphs[0]
    hp.text = ""
    hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    hp.paragraph_format.space_before = Pt(0)
    hp.paragraph_format.space_after = Pt(2)
    hp.paragraph_format.line_spacing = 1.0
    disable_snap_to_grid(hp)
    hrun = hp.add_run(header_text)
    set_run_font(hrun, latin_font=FONT_LATIN, cjk_font=FONT_CJK_BODY, size_pt=10.5, color=COLOR_BLACK)
    set_paragraph_bottom_border(hp, color="000000", sz="6", space="2")

    fp = section.footer.paragraphs[0]
    fp.text = ""
    fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    fp.paragraph_format.space_before = Pt(0)
    fp.paragraph_format.space_after = Pt(0)
    fp.paragraph_format.line_spacing = 1.0
    disable_snap_to_grid(fp)
    add_page_number_field(fp, preview=("I" if num_fmt == "upperRoman" else "1"))

    if num_start is not None:
        set_section_page_num_type(section, fmt=num_fmt, start=num_start)


def enable_update_fields_on_open(doc: Document) -> None:
    settings_el = doc.settings.element
    uf = settings_el.find(qn("w:updateFields"))
    if uf is None:
        uf = OxmlElement("w:updateFields")
        settings_el.append(uf)
    uf.set(qn("w:val"), "true")


def _append_fld_char(paragraph, ftype: str) -> None:
    r = OxmlElement("w:r")
    fc = OxmlElement("w:fldChar")
    fc.set(qn("w:fldCharType"), ftype)
    r.append(fc)
    paragraph._p.append(r)


def _append_instr_text(paragraph, instr_str: str) -> None:
    r = OxmlElement("w:r")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instr_str
    r.append(instr)
    paragraph._p.append(r)


def add_page_number_field(paragraph, preview: str = "1") -> None:
    _append_fld_char(paragraph, "begin")
    _append_instr_text(paragraph, " PAGE ")
    _append_fld_char(paragraph, "separate")
    r_val = paragraph.add_run(preview)
    set_run_font(r_val, latin_font=FONT_LATIN, cjk_font=FONT_CJK_BODY, size_pt=10.5, color=COLOR_BLACK)
    _append_fld_char(paragraph, "end")


def add_pageref_field(paragraph, bm_name: str, preview: str = "") -> None:
    _append_fld_char(paragraph, "begin")
    _append_instr_text(paragraph, f" PAGEREF {bm_name} \\h ")
    _append_fld_char(paragraph, "separate")
    r_val = paragraph.add_run(preview)
    set_run_font(r_val, latin_font=FONT_LATIN, cjk_font=FONT_CJK_BODY, size_pt=12.0, color=COLOR_BLACK)
    _append_fld_char(paragraph, "end")


def add_bookmark(paragraph, bm_id: int, bm_name: str) -> None:
    """Wrap paragraph content inside a unique OOXML bookmark for PAGEREF/TOC."""
    p = paragraph._p
    start = OxmlElement("w:bookmarkStart")
    start.set(qn("w:id"), str(bm_id))
    start.set(qn("w:name"), bm_name)
    end = OxmlElement("w:bookmarkEnd")
    end.set(qn("w:id"), str(bm_id))
    ppr = p.find(qn("w:pPr"))
    if ppr is not None:
        ppr.addnext(start)
    else:
        p.insert(0, start)
    p.append(end)


def configure_base_styles(doc: Document) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = FONT_LATIN
    normal.font.size = Pt(12.0)
    normal.font.color.rgb = COLOR_BLACK
    normal.paragraph_format.space_before = Pt(0)
    normal.paragraph_format.space_after = Pt(0)
    normal.paragraph_format.line_spacing = 1.25
    set_element_fonts(normal.element.get_or_add_rPr(), FONT_LATIN, FONT_CJK_BODY)
    disable_snap_to_grid(normal)

    # Configure Heading 1..4 styles matching 长理工教字〔2021〕18号
    specs = {
        "Heading 1": (16.0, WD_ALIGN_PARAGRAPH.CENTER, Pt(0), Pt(12), Pt(12)),
        "Heading 2": (14.0, WD_ALIGN_PARAGRAPH.LEFT, Pt(28), Pt(10), Pt(4)),
        "Heading 3": (12.0, WD_ALIGN_PARAGRAPH.LEFT, Pt(24), Pt(6), Pt(2)),
        "Heading 4": (12.0, WD_ALIGN_PARAGRAPH.LEFT, Pt(24), Pt(4), Pt(2)),
    }
    for name, (sz, align, fli, sb, sa) in specs.items():
        st = doc.styles[name]
        st.font.name = FONT_LATIN
        st.font.size = Pt(sz)
        st.font.bold = True
        st.font.color.rgb = COLOR_BLACK
        st.paragraph_format.alignment = align
        st.paragraph_format.first_line_indent = fli
        st.paragraph_format.space_before = sb
        st.paragraph_format.space_after = sa
        st.paragraph_format.line_spacing = 1.25
        st.paragraph_format.keep_with_next = True
        set_element_fonts(st.element.get_or_add_rPr(), FONT_LATIN, FONT_CJK_BODY)
        disable_snap_to_grid(st)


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
    size_pt: Optional[float] = None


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
                and out[-1].size_pt is None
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
                out.extend(
                    LatexParser(arg).parse(
                        italic=False if arg.strip("+-0123456789") == "" else italic,
                        bold=bold,
                        sub=sub,
                        sup=True,
                    )
                )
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
            self.i += 1
            if ch == "-":
                emit("−", it=False)
            elif ch.isdigit() or ch in "=+()[]{}.,:;/|<>!%":
                emit(ch, it=False)
            else:
                emit(ch, it=italic)

        return out


def parse_latex_math(expr: str, *, base_bold: bool = False) -> Tuple[List[RunSeg], Optional[str]]:
    s = expr.strip()
    tag: Optional[str] = None
    m_tag = re.search(r"\\tag\{([^{}]+)\}\s*$", s)
    if m_tag:
        tag = strip_trailing_punct(m_tag.group(1).strip())
        s = s[: m_tag.start()].strip()
    segs = LatexParser(s).parse(italic=True, bold=base_bold)
    if segs:
        segs[0].text = segs[0].text.lstrip(" ")
        segs[-1].text = segs[-1].text.rstrip(" ")
    segs = [sg for sg in segs if sg.text]
    return segs, tag


# ---------------------------------------------------------------------------
# Recursive inline Markdown parser (currency-safe '$', superscript citations)
# ---------------------------------------------------------------------------

def _is_currency_dollar(text: str, pos: int) -> bool:
    if pos + 1 >= len(text):
        return True
    nxt = text[pos + 1]
    if nxt.isspace():
        return True
    if not nxt.isdigit():
        return False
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
    if any(tok in inner for tok in ("\\", "^", "_", "=", "+", "×", "·", "<", ">")):
        return False
    if re.match(r"^\d+(?:[.,]\d{1,2})?(?:\D|$)", inner):
        if re.search(r"[\u4e00-\u9fff（）()、；，：元人民币]|(?:USD|CNY|RMB)", inner):
            return True
    return False


def _find_closing_delim(text: str, start: int, delim: str) -> int:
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
    allow_citations: bool = True,
) -> List[RunSeg]:
    segs: List[RunSeg] = []
    i = 0
    n = len(text)

    def push(
        txt: str,
        b: bool = bold,
        it: bool = italic,
        mono: bool = False,
        sup: bool = False,
        color: Optional[RGBColor] = None,
        size_pt: Optional[float] = None,
    ) -> None:
        if not txt:
            return
        if (
            segs
            and segs[-1].bold == b
            and segs[-1].italic == it
            and segs[-1].mono == mono
            and not segs[-1].sub
            and segs[-1].sup == sup
            and segs[-1].color == color
            and segs[-1].size_pt == size_pt
        ):
            segs[-1].text += txt
        else:
            segs.append(RunSeg(txt, bold=b, italic=it, mono=mono, sup=sup, color=color, size_pt=size_pt))

    while i < n:
        ch = text[i]

        if ch == "\\" and i + 1 < n and text[i + 1] in "$*`\\[]":
            push(text[i + 1])
            i += 2
            continue

        if text.startswith("**", i):
            end = _find_closing_delim(text, i + 2, "**")
            if end != -1 and end > i + 2:
                segs.extend(
                    parse_inline_md(
                        text[i + 2 : end],
                        bold=True,
                        italic=italic,
                        allow_citations=allow_citations,
                    )
                )
                i = end + 2
                continue
            push("**")
            i += 2
            continue

        if ch == "`":
            end = text.find("`", i + 1)
            if end != -1 and end > i + 1:
                push(text[i + 1 : end], b=bold, it=italic, mono=False, color=None)
                i = end + 1
                continue
            push("`")
            i += 1
            continue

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

        if ch == "*" and (i + 1 < n and not text[i + 1].isspace()):
            end = _find_closing_delim(text, i + 1, "*")
            if end != -1 and end > i + 1 and not text[end - 1].isspace():
                segs.extend(
                    parse_inline_md(
                        text[i + 1 : end],
                        bold=bold,
                        italic=True,
                        allow_citations=allow_citations,
                    )
                )
                i = end + 1
                continue
            push("*")
            i += 1
            continue

        if ch == "[":
            # Markdown link [label](url)
            m_link = re.match(r"^\[([^\]]+)\]\(([^)]+)\)", text[i:])
            if m_link:
                inner_segs = parse_inline_md(
                    m_link.group(1),
                    bold=bold,
                    italic=italic,
                    allow_citations=False,
                )
                segs.extend(inner_segs)
                i += m_link.end()
                continue
            # Superscript numeric citation [1], [6-11], [1,3] unless preceded by 文献
            if allow_citations:
                m_cite = CITE_RE.match(text[i:])
                if m_cite and not re.search(r"文献\s*$", text[:i]):
                    # Keep GB/T 7714-2015 superscript citations as Times New Roman 小五 (9 pt)
                    push(m_cite.group(0), b=False, it=False, sup=True, color=COLOR_BLACK, size_pt=9.0)
                    i += m_cite.end()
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
    base_size: float = 12.0,
    base_color: RGBColor = COLOR_BLACK,
    base_bold: bool = False,
    base_italic: bool = False,
    cjk_font: str = FONT_CJK_BODY,
    latin_font: str = FONT_LATIN,
    allow_citations: bool = True,
) -> None:
    segs = parse_inline_md(text, bold=base_bold, italic=base_italic, allow_citations=allow_citations)
    for sg in segs:
        txt = sg.text if (sg.mono or sg.sub or sg.sup) else insert_soft_breaks(sg.text)
        r = paragraph.add_run(txt)
        sz = sg.size_pt if sg.size_pt is not None else base_size
        if sg.mono:
            set_run_font(
                r,
                FONT_MONO,
                cjk_font,
                max(base_size - 1.5, 7.0),
                bold=sg.bold,
                italic=False,
                color=base_color,
                subscript=sg.sub,
                superscript=sg.sup,
            )
        else:
            col = sg.color if sg.color is not None else base_color
            set_run_font(
                r,
                latin_font,
                cjk_font,
                sz,
                bold=sg.bold,
                italic=sg.italic,
                color=col,
                subscript=sg.sub,
                superscript=sg.sup,
            )


def add_display_equation(doc: Document, expr: str) -> None:
    segs, tag = parse_latex_math(expr, base_bold=False)
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.line_spacing = 1.25
    disable_snap_to_grid(p)
    if tag:
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.tab_stops.add_tab_stop(Cm(PRINTABLE_WIDTH_CM / 2.0), WD_TAB_ALIGNMENT.CENTER)
        p.paragraph_format.tab_stops.add_tab_stop(Cm(PRINTABLE_WIDTH_CM), WD_TAB_ALIGNMENT.RIGHT)
        t_lead = p.add_run("\t")
        set_run_font(t_lead, latin_font=FONT_LATIN, cjk_font=FONT_CJK_BODY, size_pt=12.0)
    else:
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER

    plain_len = sum(len(sg.text) for sg in segs)
    eq_pt = 10.5 if (tag and plain_len > 36) else 12.0
    for sg in segs:
        r = p.add_run(sg.text)
        set_run_font(
            r,
            FONT_LATIN,
            FONT_CJK_BODY,
            eq_pt,
            bold=sg.bold,
            italic=sg.italic,
            color=COLOR_BLACK,
            subscript=sg.sub,
            superscript=sg.sup,
        )
    if tag:
        r_tab = p.add_run("\t")
        set_run_font(r_tab, latin_font=FONT_LATIN, cjk_font=FONT_CJK_BODY, size_pt=12.0)
        r_tag = p.add_run(f"({tag})")
        set_run_font(r_tag, FONT_LATIN, FONT_CJK_BODY, 10.5, italic=False, color=COLOR_BLACK)


# ---------------------------------------------------------------------------
# Standard three-line tables (三线表), proportional widths & vMerge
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


def _clean_table_measure_text(text: str) -> str:
    """Lightly strip Markdown/LaTeX wrappers for realistic column width estimation."""
    t = re.sub(r"\\(?:text|mathrm|operatorname|textrm|mathbf|boldsymbol)\{([^{}]*)\}", r"\1", text)
    t = re.sub(r"\*\*|`|\$|\\|\{|\}|_|\^", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def _visual_width(text: str) -> float:
    t = _clean_table_measure_text(text)
    w = 0.0
    for ch in t:
        if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef":
            w += 2.0
        else:
            w += 1.0
    return w


def _header_min_word_width(text: str) -> float:
    """Width of the widest unbreakable CJK phrase or ASCII word in a header cell."""
    t = _clean_table_measure_text(text)
    if not t:
        return 0.0
    tokens = re.split(r"[\s（）()/:：,，;；、]+", t)
    max_w = 0.0
    for tok in tokens:
        if not tok:
            continue
        w = 0.0
        for ch in tok:
            if "\u4e00" <= ch <= "\u9fff" or "\u3000" <= ch <= "\u303f" or "\uff00" <= ch <= "\uffef":
                w += 2.0
            else:
                w += 1.0
        if w > max_w:
            max_w = w
    return max_w


def compute_col_widths_dxa(
    rows: List[List[str]],
    ncols: int,
    *,
    hdr_pt: float = 10.5,
    pad_lr: int = 52,
) -> List[int]:
    scores: List[float] = []
    hdr_floors: List[int] = []
    # Approximate dxa per 1.0 ASCII unit (bold header slightly wider than regular 0.5 em)
    dxa_per_unit = hdr_pt * 20.0 * 0.54
    for ci in range(ncols):
        hdr_txt = rows[0][ci] if ci < len(rows[0]) else ""
        hdr_w = _visual_width(hdr_txt) if hdr_txt else 4.0
        hdr_word_w = _header_min_word_width(hdr_txt)
        body_ws = sorted(_visual_width(r[ci]) for r in rows[1:] if ci < len(r) and r[ci].strip())
        if body_ws:
            p75 = body_ws[min(len(body_ws) - 1, int(0.75 * len(body_ws)))]
            max_w = body_ws[-1]
            hdr_guard = max(min(hdr_w, 16.0), min(hdr_word_w + 1.0, 14.0))
            raw = max(hdr_guard, min(p75, 28.0) * 0.72 + min(max_w, 34.0) * 0.28)
        else:
            raw = max(hdr_w, 4.0)
        scores.append(max(raw, 3.2))

        if ncols <= 6 and hdr_word_w > 0:
            # Guard widest header word (capped at 6 CJK chars = 12.0 units) against single-char wrap
            floor_units = min(hdr_word_w, 12.0)
            hdr_floors.append(int(round(floor_units * dxa_per_unit)) + 2 * pad_lr + 36)
        else:
            hdr_floors.append(0)

    base_min_dxa = max(480, int(PRINTABLE_WIDTH_DXA * (0.06 if ncols >= 8 else 0.075)))
    col_mins = [max(base_min_dxa, hf) for hf in hdr_floors]
    total_min = sum(col_mins)
    if total_min > PRINTABLE_WIDTH_DXA:
        scale = PRINTABLE_WIDTH_DXA / float(total_min)
        col_mins = [max(480, int(round(m * scale))) for m in col_mins]

    total_score = sum(scores)
    widths = [max(col_mins[i], int(round(PRINTABLE_WIDTH_DXA * s / total_score))) for i, s in enumerate(scores)]

    diff = PRINTABLE_WIDTH_DXA - sum(widths)
    if diff != 0:
        adjustable = [i for i, w in enumerate(widths) if w + diff >= col_mins[i] or diff > 0]
        if not adjustable:
            adjustable = list(range(ncols))
        order = sorted(adjustable, key=lambda idx: widths[idx], reverse=(diff < 0))
        idx_k = 0
        step = 1 if diff > 0 else -1
        while diff != 0:
            ci = order[idx_k % len(order)]
            if step < 0 and widths[ci] <= col_mins[ci]:
                idx_k += 1
                if idx_k > ncols * 6:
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

    # 五号 (10.5 pt) default; adaptive 小五 (9.0 pt) or smaller for >=7-col dense tables
    if ncols >= 9:
        hdr_pt, body_pt, pad_lr, pad_tb = 7.5, 7.5, 20, 70
    elif ncols == 8:
        hdr_pt, body_pt, pad_lr, pad_tb = 8.0, 8.0, 26, 70
    elif ncols == 7:
        hdr_pt, body_pt, pad_lr, pad_tb = 9.0, 9.0, 28, 70
    else:
        hdr_pt, body_pt, pad_lr, pad_tb = 10.5, 10.5, 52, 70

    col_widths = compute_col_widths_dxa(rows, ncols, hdr_pt=hdr_pt, pad_lr=pad_lr)
    set_table_fixed_layout(table, col_widths)
    set_table_three_line_borders(table)

    hdr_trPr = table.rows[0]._tr.get_or_add_trPr()
    hdr_trPr.append(OxmlElement("w:tblHeader"))

    # Detect vertical-merge continuation rows in col 0 (e.g., 03_外文翻译 Table 1)
    vmerge_state: Dict[int, str] = {}
    for ri in range(1, len(rows)):
        c0 = rows[ri][0].strip() if len(rows[ri]) > 0 else ""
        has_other = any((rows[ri][c].strip() if c < len(rows[ri]) else "") for c in range(1, ncols))
        if c0 == "" and has_other and ri >= 2:
            vmerge_state[ri] = "continue"
            if (ri - 1) not in vmerge_state:
                vmerge_state[ri - 1] = "restart"

    for ri, row in enumerate(rows):
        tr = table.rows[ri]
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))

        for ci in range(ncols):
            txt = row[ci] if ci < len(row) else ""
            cell = tr.cells[ci]
            cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
            clear_cell_shading(cell)
            set_cell_width_dxa(cell, col_widths[ci])
            set_cell_margins(cell, top=pad_tb, bottom=pad_tb, left=pad_lr, right=pad_lr)

            if ri == 0:
                set_cell_borders(cell, bottom=("single", "6", "000000"))
            if ci == 0 and ri in vmerge_state:
                set_cell_vmerge(cell, "restart" if vmerge_state[ri] == "restart" else None)

            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            disable_snap_to_grid(p)
            p.alignment = aligns[ci] if ci < len(aligns) else WD_ALIGN_PARAGRAPH.LEFT

            if ri == 0:
                add_rich_runs(
                    p,
                    txt,
                    base_size=hdr_pt,
                    base_color=COLOR_BLACK,
                    base_bold=True,
                    cjk_font=FONT_CJK_BODY,
                    latin_font=FONT_LATIN,
                    allow_citations=False,
                )
            else:
                if ci == 0 and vmerge_state.get(ri) == "continue":
                    continue
                add_rich_runs(
                    p,
                    txt,
                    base_size=body_pt,
                    base_color=COLOR_BLACK,
                    cjk_font=FONT_CJK_BODY,
                    latin_font=FONT_LATIN,
                    allow_citations=True,
                )

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(0)
    spacer.paragraph_format.line_spacing = 0.5
    disable_snap_to_grid(spacer)


def add_figure(doc: Document, md_path: pathlib.Path, alt: str, img_ref: str) -> None:
    clean_ref = img_ref.split()[0].strip()
    img_path = (md_path.parent / clean_ref).resolve()
    if not img_path.exists():
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        disable_snap_to_grid(p)
        r = p.add_run(f"[图件缺失: {clean_ref}]")
        set_run_font(r, size_pt=10.5, color=COLOR_BLACK)
        return

    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(6)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.line_spacing = 1.0
    p_img.paragraph_format.keep_with_next = True
    disable_snap_to_grid(p_img)
    run = p_img.add_run()
    run.add_picture(str(img_path), width=Cm(MAX_IMAGE_WIDTH_CM))

    cap_txt = clean_caption_text(alt)
    if cap_txt:
        p_cap = doc.add_paragraph()
        p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_cap.paragraph_format.space_before = Pt(2)
        p_cap.paragraph_format.space_after = Pt(6)
        p_cap.paragraph_format.line_spacing = 1.25
        disable_snap_to_grid(p_cap)
        add_rich_runs(
            p_cap,
            cap_txt,
            base_size=10.5,
            base_color=COLOR_BLACK,
            base_bold=False,
            cjk_font=FONT_CJK_BODY,
            latin_font=FONT_LATIN,
            allow_citations=False,
        )


# ---------------------------------------------------------------------------
# Thesis front matter (Section 1 cover + originality, Section 2 abstracts, Section 3 TOC)
# ---------------------------------------------------------------------------

def _add_cover_page(doc: Document, *, anon: bool = False) -> None:
    univ_txt = THESIS_UNIVERSITY_ANON if anon else THESIS_UNIVERSITY
    cover_rows = THESIS_COVER_ROWS_ANON if anon else THESIS_COVER_ROWS

    p_univ = doc.add_paragraph()
    p_univ.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_univ.paragraph_format.space_before = Pt(42)
    p_univ.paragraph_format.space_after = Pt(18)
    p_univ.paragraph_format.line_spacing = 1.25
    disable_snap_to_grid(p_univ)
    r = p_univ.add_run(univ_txt)
    set_run_font(r, FONT_LATIN, FONT_CJK_BODY, 22.0, bold=True, color=COLOR_BLACK)

    p_type = doc.add_paragraph()
    p_type.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_type.paragraph_format.space_before = Pt(6)
    p_type.paragraph_format.space_after = Pt(54)
    p_type.paragraph_format.line_spacing = 1.25
    disable_snap_to_grid(p_type)
    r = p_type.add_run(THESIS_DOC_TYPE)
    set_run_font(r, FONT_LATIN, FONT_CJK_BODY, 22.0, bold=True, color=COLOR_BLACK)

    p_zh = doc.add_paragraph()
    p_zh.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_zh.paragraph_format.space_before = Pt(18)
    p_zh.paragraph_format.space_after = Pt(12)
    p_zh.paragraph_format.line_spacing = 1.35
    disable_snap_to_grid(p_zh)
    r = p_zh.add_run(THESIS_TITLE_ZH)
    set_run_font(r, FONT_LATIN, FONT_CJK_BODY, 18.0, bold=True, color=COLOR_BLACK)

    p_en = doc.add_paragraph()
    p_en.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_en.paragraph_format.space_before = Pt(6)
    p_en.paragraph_format.space_after = Pt(96)
    p_en.paragraph_format.line_spacing = 1.35
    disable_snap_to_grid(p_en)
    r = p_en.add_run(THESIS_TITLE_EN)
    set_run_font(r, FONT_LATIN, FONT_CJK_BODY, 14.0, bold=True, color=COLOR_BLACK)

    # 6-row borderless-label / bottom-underlined-value metadata table
    meta_tbl = doc.add_table(rows=len(cover_rows), cols=2)
    meta_tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
    meta_tbl.autofit = False
    col_widths = [int(round(3.6 * 566.929133858)), int(round(7.8 * 566.929133858))]
    set_table_fixed_layout(meta_tbl, col_widths)
    set_table_borderless(meta_tbl)

    for ri, (lbl, val) in enumerate(cover_rows):
        tr = meta_tbl.rows[ri]
        trPr = tr._tr.get_or_add_trPr()
        trPr.append(OxmlElement("w:cantSplit"))
        trHeight = OxmlElement("w:trHeight")
        trHeight.set(qn("w:val"), "520")
        trHeight.set(qn("w:hRule"), "atLeast")
        trPr.append(trHeight)

        c0, c1 = tr.cells[0], tr.cells[1]
        for ci, cell in enumerate((c0, c1)):
            clear_cell_shading(cell)
            set_cell_width_dxa(cell, col_widths[ci])
            set_cell_margins(cell, top=60, bottom=40, left=80, right=80)
            cell.vertical_alignment = WD_ALIGN_VERTICAL.BOTTOM

        set_cell_borders(c0)
        set_cell_borders(c1, bottom=("single", "6", "000000"))

        p0 = c0.paragraphs[0]
        p0.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p0.paragraph_format.space_before = Pt(0)
        p0.paragraph_format.space_after = Pt(0)
        p0.paragraph_format.line_spacing = 1.15
        disable_snap_to_grid(p0)
        r0 = p0.add_run(lbl)
        set_run_font(r0, FONT_LATIN, FONT_CJK_BODY, 14.0, bold=True, color=COLOR_BLACK)

        p1 = c1.paragraphs[0]
        p1.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p1.paragraph_format.space_before = Pt(0)
        p1.paragraph_format.space_after = Pt(0)
        p1.paragraph_format.line_spacing = 1.15
        disable_snap_to_grid(p1)
        r1 = p1.add_run(val)
        set_run_font(r1, FONT_LATIN, FONT_CJK_BODY, 14.0, bold=False, color=COLOR_BLACK)

    p_date = doc.add_paragraph()
    p_date.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_date.paragraph_format.space_before = Pt(78)
    p_date.paragraph_format.space_after = Pt(0)
    p_date.paragraph_format.line_spacing = 1.25
    disable_snap_to_grid(p_date)
    r = p_date.add_run(THESIS_DATE)
    set_run_font(r, FONT_LATIN, FONT_CJK_BODY, 14.0, bold=True, color=COLOR_BLACK)


def _add_originality_page(doc: Document, *, anon: bool = False) -> None:
    p_t = doc.add_paragraph()
    p_t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_t.paragraph_format.page_break_before = True
    p_t.paragraph_format.space_before = Pt(36)
    p_t.paragraph_format.space_after = Pt(24)
    p_t.paragraph_format.line_spacing = 1.25
    p_t.paragraph_format.keep_with_next = True
    disable_snap_to_grid(p_t)
    rt = p_t.add_run(ORIGINALITY_TITLE)
    set_run_font(rt, FONT_LATIN, FONT_CJK_BODY, 16.0, bold=True, color=COLOR_BLACK)

    p_b = doc.add_paragraph()
    p_b.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
    p_b.paragraph_format.first_line_indent = Pt(24)
    p_b.paragraph_format.space_before = Pt(0)
    p_b.paragraph_format.space_after = Pt(0)
    p_b.paragraph_format.line_spacing = 1.25
    disable_snap_to_grid(p_b)
    rb = p_b.add_run(ORIGINALITY_BODY_ANON if anon else ORIGINALITY_BODY)
    set_run_font(rb, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)


def _extract_thesis_parts(lines: List[str]) -> Tuple[List[str], str, List[str], str, int]:
    """Parse 摘  要 body/keywords, Abstract body/keywords, and body start line index."""
    zh_body: List[str] = []
    zh_kw = ""
    en_body: List[str] = []
    en_kw = ""
    mode = ""
    body_start = 0

    for idx, line in enumerate(lines):
        s = line.strip()
        if re.match(r"^#\s+第\s*1\s*章", s):
            body_start = idx
            break
        if re.match(r"^##\s*摘\s*要$", s):
            mode = "zh"
            continue
        if re.match(r"^##\s*Abstract$", s, re.IGNORECASE):
            mode = "en"
            continue
        if re.match(r"^##\s*目\s*录$", s):
            mode = "toc"
            continue
        if not s or s == "---" or s.lower() == "<!-- pagebreak -->":
            continue
        if mode == "zh":
            m_kw = re.match(r"^\*\*关键词\*\*\s*[：:]\s*(.+)$", s)
            if m_kw:
                zh_kw = m_kw.group(1).strip()
            else:
                zh_body.append(s)
        elif mode == "en":
            m_kw = re.match(r"^\*\*(?:Key\s*words|Keywords)\*\*\s*[：:]\s*(.+)$", s, re.IGNORECASE)
            if m_kw:
                en_kw = m_kw.group(1).strip()
            else:
                en_body.append(s)

    return zh_body, zh_kw, en_body, en_kw, body_start


def _scan_body_headings(lines: List[str], start_idx: int) -> List[Tuple[int, str]]:
    """Collect (level 1..3, stripped_heading_text) outside fenced code blocks."""
    out: List[Tuple[int, str]] = []
    in_code = False
    for line in lines[start_idx:]:
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = re.match(r"^(#{1,3})\s+(.+)$", s)
        if m:
            lvl = len(m.group(1))
            htxt = strip_trailing_punct(m.group(2).strip())
            out.append((lvl, htxt))
    return out


def _add_toc_page(doc: Document, toc_items: List[Tuple[int, str, str]]) -> None:
    """Add Section 3 目  录 page(s) with native Word TOC field & PAGEREF entries."""
    enable_update_fields_on_open(doc)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    # Follows Section 3 NEXT-PAGE section break; no extra page_break_before
    p_title.paragraph_format.page_break_before = False
    p_title.paragraph_format.space_before = Pt(0)
    p_title.paragraph_format.space_after = Pt(12)
    p_title.paragraph_format.line_spacing = 1.25
    p_title.paragraph_format.keep_with_next = True
    disable_snap_to_grid(p_title)
    rt = p_title.add_run("目  录")
    set_run_font(rt, FONT_LATIN, FONT_CJK_BODY, 16.0, bold=True, color=COLOR_BLACK)

    if not toc_items:
        return

    for idx, (lvl, title_txt, bm_name) in enumerate(toc_items):
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p.paragraph_format.left_indent = Cm(0.0 if lvl == 1 else (0.5 if lvl == 2 else 1.0))
        p.paragraph_format.first_line_indent = Pt(0)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.25
        p.paragraph_format.tab_stops.add_tab_stop(
            Cm(PRINTABLE_WIDTH_CM),
            WD_TAB_ALIGNMENT.RIGHT,
            WD_TAB_LEADER.DOTS,
        )
        disable_snap_to_grid(p)

        if idx == 0:
            _append_fld_char(p, "begin")
            _append_instr_text(p, ' TOC \\o "1-3" \\h \\z \\u ')
            _append_fld_char(p, "separate")

        add_rich_runs(
            p,
            title_txt,
            base_size=12.0,
            base_color=COLOR_BLACK,
            base_bold=(lvl == 1),
            cjk_font=FONT_CJK_BODY,
            latin_font=FONT_LATIN,
            allow_citations=False,
        )
        r_tab = p.add_run("\t")
        set_run_font(r_tab, FONT_LATIN, FONT_CJK_BODY, 12.0, color=COLOR_BLACK)
        add_pageref_field(p, bm_name, preview=" ")

        if idx == len(toc_items) - 1:
            _append_fld_char(p, "end")


# ---------------------------------------------------------------------------
# Block parser for Markdown body (shared by thesis Section 4 and 01/02/03)
# ---------------------------------------------------------------------------

def _render_markdown_blocks(
    doc: Document,
    md_path: pathlib.Path,
    lines: List[str],
    start_idx: int,
    *,
    is_thesis: bool,
    body_bookmarks: Optional[List[Tuple[int, str]]] = None,
    anon: bool = False,
) -> None:
    i = start_idx
    first_h1_seen = False
    in_code = False
    code_lang = ""
    code_buf: List[str] = []
    pending_page_break = False
    bm_cursor = 0
    skip_until_next_h1 = False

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
                    p.paragraph_format.space_after = Pt(4)
                    p.paragraph_format.line_spacing = 1.25
                    disable_snap_to_grid(p)
                    apply_pending_break(p)
                    r = p.add_run("[结构示意图请参见配套高清 PNG 图件]")
                    set_run_font(r, FONT_LATIN, FONT_CJK_BODY, 10.5, italic=True, color=COLOR_BLACK)
                    print(f"[WARN] Mermaid block replaced with placeholder in {md_path.name}", file=sys.stderr)
                elif code_buf:
                    p = doc.add_paragraph()
                    p.paragraph_format.space_before = Pt(4)
                    p.paragraph_format.space_after = Pt(4)
                    p.paragraph_format.left_indent = Cm(0.4)
                    p.paragraph_format.right_indent = Cm(0.4)
                    p.paragraph_format.line_spacing = 1.15
                    disable_snap_to_grid(p)
                    apply_pending_break(p)
                    set_code_block_style(p, CODE_BG, CODE_BORDER)
                    label = f"[{code_lang}] " if code_lang else ""
                    r = p.add_run(label + "\n".join(code_buf))
                    set_run_font(r, FONT_MONO, FONT_CJK_BODY, 9.5, color=COLOR_BLACK)
                code_buf = []
                code_lang = ""
            i += 1
            continue

        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if skip_until_next_h1:
            if re.match(r"^#\s+", stripped):
                skip_until_next_h1 = False
            else:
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

        # Skip decorative Markdown horizontal rules (pure monochrome academic layout)
        if re.match(r"^-{3,}$|^\*{3,}$", stripped):
            i += 1
            continue

        # Page break hint attaches to the next real block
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
            htxt = strip_trailing_punct(m_h.group(2).strip())

            p = doc.add_paragraph(style=f"Heading {lvl}")
            disable_snap_to_grid(p)
            p.paragraph_format.keep_with_next = True
            p.paragraph_format.line_spacing = 1.25

            if lvl == 1:
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.first_line_indent = Pt(0)
                p.paragraph_format.space_before = Pt(12 if first_h1_seen else 0)
                p.paragraph_format.space_after = Pt(12)
                if is_thesis:
                    if CONTINUOUS_H1_RE.search(htxt):
                        p.paragraph_format.page_break_before = False
                        pending_page_break = False
                    elif CHAPTER_BREAK_RE.search(htxt) and first_h1_seen:
                        p.paragraph_format.page_break_before = True
                        pending_page_break = False
                    elif not first_h1_seen:
                        # Immediately follows Section 3 next-page section break
                        p.paragraph_format.page_break_before = False
                        pending_page_break = False
                    else:
                        apply_pending_break(p)
                else:
                    apply_pending_break(p)
                first_h1_seen = True
                add_rich_runs(
                    p,
                    htxt,
                    base_size=16.0,
                    base_color=COLOR_BLACK,
                    base_bold=True,
                    cjk_font=FONT_CJK_BODY,
                    latin_font=FONT_LATIN,
                    allow_citations=False,
                )
            elif lvl == 2:
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.first_line_indent = Pt(28)
                p.paragraph_format.space_before = Pt(10)
                p.paragraph_format.space_after = Pt(4)
                apply_pending_break(p)
                add_rich_runs(
                    p,
                    htxt,
                    base_size=14.0,
                    base_color=COLOR_BLACK,
                    base_bold=True,
                    cjk_font=FONT_CJK_BODY,
                    latin_font=FONT_LATIN,
                    allow_citations=False,
                )
            else:
                p.alignment = WD_ALIGN_PARAGRAPH.LEFT
                p.paragraph_format.first_line_indent = Pt(24)
                p.paragraph_format.space_before = Pt(6 if lvl == 3 else 4)
                p.paragraph_format.space_after = Pt(2)
                apply_pending_break(p)
                add_rich_runs(
                    p,
                    htxt,
                    base_size=12.0,
                    base_color=COLOR_BLACK,
                    base_bold=True,
                    cjk_font=FONT_CJK_BODY,
                    latin_font=FONT_LATIN,
                    allow_citations=False,
                )

            if body_bookmarks is not None and lvl <= 3 and bm_cursor < len(body_bookmarks):
                bm_id, bm_name = body_bookmarks[bm_cursor]
                add_bookmark(p, bm_id, bm_name)
                bm_cursor += 1

            if anon and is_thesis and lvl == 1 and re.match(r"^致\s*谢$", htxt):
                p_ack = doc.add_paragraph()
                p_ack.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
                p_ack.paragraph_format.first_line_indent = Pt(24)
                p_ack.paragraph_format.space_before = Pt(0)
                p_ack.paragraph_format.space_after = Pt(0)
                p_ack.paragraph_format.line_spacing = 1.25
                disable_snap_to_grid(p_ack)
                r_ack = p_ack.add_run(ACK_ANON_BODY)
                set_run_font(r_ack, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)
                skip_until_next_h1 = True

            i += 1
            continue

        # Markdown table
        if "|" in stripped and i + 1 < len(lines) and is_table_sep(lines[i + 1]):
            rows: List[List[str]] = [split_table_row(line)]
            aligns = parse_alignments(lines[i + 1])
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(split_table_row(lines[i]))
                i += 1
            add_table(doc, rows, aligns)
            continue

        # Blockquote
        if stripped.startswith(">"):
            qtxt = re.sub(r"^>\s?", "", stripped)
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(0.5)
            p.paragraph_format.right_indent = Cm(0.3)
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(2)
            p.paragraph_format.line_spacing = 1.25
            disable_snap_to_grid(p)
            apply_pending_break(p)
            set_paragraph_shading(p, None, left_border_hex=QUOTE_BORDER)
            add_rich_runs(p, qtxt, base_size=10.5, base_color=COLOR_BLACK)
            i += 1
            continue

        # Bullet / numbered list
        m_ul = re.match(r"^[-*]\s+(.+)$", stripped)
        m_ol = re.match(r"^(\d+)[.、]\s+(.+)$", stripped)
        if m_ul:
            p = doc.add_paragraph()
            p.alignment = _list_alignment(m_ul.group(1))
            p.paragraph_format.left_indent = Pt(24)
            p.paragraph_format.first_line_indent = Pt(-12)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.25
            disable_snap_to_grid(p)
            apply_pending_break(p)
            rb = p.add_run("• ")
            set_run_font(rb, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)
            add_rich_runs(p, m_ul.group(1), base_size=12.0)
            i += 1
            continue
        if m_ol:
            p = doc.add_paragraph()
            p.alignment = _list_alignment(m_ol.group(2))
            p.paragraph_format.left_indent = Pt(24)
            p.paragraph_format.first_line_indent = Pt(-14)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.25
            disable_snap_to_grid(p)
            apply_pending_break(p)
            rn = p.add_run(f"{m_ol.group(1)}. ")
            set_run_font(rn, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)
            add_rich_runs(p, m_ol.group(2), base_size=12.0)
            i += 1
            continue

        # Reference entry [n] ... (no superscript citation conversion inside refs!)
        if re.match(r"^\[\d+\]\s+", stripped):
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.left_indent = Cm(0.85)
            p.paragraph_format.first_line_indent = Cm(-0.85)
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.25
            disable_snap_to_grid(p)
            apply_pending_break(p)
            add_rich_runs(p, stripped, base_size=10.5, base_color=COLOR_BLACK, allow_citations=False)
            i += 1
            continue

        # Table / Figure caption paragraph (**表 ...** or **图 ...**)
        if re.match(r"^\*\*(表|图)\s*\d+", stripped):
            clean_cap = stripped
            if clean_cap.startswith("**") and clean_cap.endswith("**") and clean_cap.count("**") == 2:
                clean_cap = clean_cap[2:-2]
            clean_cap = clean_caption_text(clean_cap)
            is_table_cap = stripped.startswith("**表")
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p.paragraph_format.first_line_indent = Pt(0)
            p.paragraph_format.space_before = Pt(6 if is_table_cap else 2)
            p.paragraph_format.space_after = Pt(3 if is_table_cap else 6)
            p.paragraph_format.line_spacing = 1.25
            p.paragraph_format.keep_with_next = is_table_cap
            disable_snap_to_grid(p)
            apply_pending_break(p)
            add_rich_runs(
                p,
                clean_cap,
                base_size=10.5,
                base_color=COLOR_BLACK,
                base_bold=False,
                cjk_font=FONT_CJK_BODY,
                latin_font=FONT_LATIN,
                allow_citations=False,
            )
            i += 1
            continue

        # Companion doc keywords line (**关键词**：...)
        m_kw_zh = re.match(r"^\*\*关键词\*\*\s*[：:]\s*(.+)$", stripped)
        if m_kw_zh and not is_thesis:
            kws = [k.strip() for k in re.split(r"[；;，,、]\s*", m_kw_zh.group(1)) if k.strip()]
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.first_line_indent = Pt(0)
            p.paragraph_format.space_before = Pt(4)
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.25
            disable_snap_to_grid(p)
            apply_pending_break(p)
            rk = p.add_run("关键词")
            set_run_font(rk, FONT_LATIN, FONT_CJK_HEI, 12.0, bold=False, color=COLOR_BLACK)
            rv = p.add_run("  " + "  ".join(kws))
            set_run_font(rv, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)
            i += 1
            continue

        # Normal body paragraph (宋体/Times New Roman 小四 12 pt, justified, 2-char 24 pt indent)
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.25
        disable_snap_to_grid(p)
        apply_pending_break(p)
        no_indent = (
            stripped.startswith("**摘要")
            or stripped.startswith("**关键词")
            or stripped.startswith("**学校")
            or stripped.startswith("**题目")
            or stripped.startswith("**英文题目")
            or stripped.startswith("**Abstract")
            or stripped.startswith("**Keywords")
            or stripped.startswith("注：")
            or stripped.startswith("Note:")
            or stripped.startswith("|")
        )
        if not no_indent:
            p.paragraph_format.first_line_indent = Pt(24)
        else:
            p.paragraph_format.first_line_indent = Pt(0)
        add_rich_runs(p, stripped, base_size=12.0, base_color=COLOR_BLACK)
        i += 1


# ---------------------------------------------------------------------------
# Converters: Thesis (4-section CUST) & Companion docs (01/02/03)
# ---------------------------------------------------------------------------

def convert_thesis_to_docx(
    md_path: pathlib.Path,
    docx_path: pathlib.Path,
    header_text: str,
    *,
    anon: bool = False,
) -> None:
    lines = md_path.read_text(encoding="utf-8").splitlines()
    zh_body, zh_kw, en_body, en_kw, body_start = _extract_thesis_parts(lines)
    body_headings = _scan_body_headings(lines, body_start)
    effective_header = THESIS_HEADER_ANON if anon else header_text

    doc = Document()
    configure_base_styles(doc)

    # ---- Section 1: Cover page + Originality Commitment (NO hdr/ftr) ----
    sec1 = doc.sections[0]
    apply_section_geometry(sec1)
    clear_header_footer(sec1)
    _add_cover_page(doc, anon=anon)
    _add_originality_page(doc, anon=anon)

    # ---- Section 2: Abstracts (upperRoman I, II) ----
    sec2 = doc.add_section(WD_SECTION.NEW_PAGE)
    apply_section_geometry(sec2)
    configure_header_footer(sec2, effective_header, num_fmt="upperRoman", num_start=1)

    # Prepare bookmarks for 摘  要, Abstract, and all body H1..H3
    bm_id = 1
    zh_bm = (bm_id, f"_Toc_{bm_id:04d}")
    bm_id += 1
    en_bm = (bm_id, f"_Toc_{bm_id:04d}")
    bm_id += 1
    body_bms: List[Tuple[int, str]] = []
    toc_items: List[Tuple[int, str, str]] = [
        (1, "摘  要", zh_bm[1]),
        (1, "Abstract", en_bm[1]),
    ]
    for lvl, htxt in body_headings:
        bname = f"_Toc_{bm_id:04d}"
        body_bms.append((bm_id, bname))
        toc_items.append((lvl, htxt, bname))
        bm_id += 1

    # Page I: 摘  要
    p_zh_t = doc.add_paragraph()
    p_zh_t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_zh_t.paragraph_format.first_line_indent = Pt(0)
    p_zh_t.paragraph_format.space_before = Pt(0)
    p_zh_t.paragraph_format.space_after = Pt(12)
    p_zh_t.paragraph_format.line_spacing = 1.25
    p_zh_t.paragraph_format.keep_with_next = True
    disable_snap_to_grid(p_zh_t)
    set_paragraph_outline_level(p_zh_t, 0)
    r_zht = p_zh_t.add_run("摘  要")
    set_run_font(r_zht, FONT_LATIN, FONT_CJK_BODY, 16.0, bold=True, color=COLOR_BLACK)
    add_bookmark(p_zh_t, zh_bm[0], zh_bm[1])

    for para_txt in zh_body:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Pt(24)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.25
        disable_snap_to_grid(p)
        add_rich_runs(p, para_txt, base_size=12.0, base_color=COLOR_BLACK)

    blank_zh = doc.add_paragraph()
    blank_zh.paragraph_format.space_before = Pt(0)
    blank_zh.paragraph_format.space_after = Pt(0)
    blank_zh.paragraph_format.line_spacing = 1.25
    disable_snap_to_grid(blank_zh)

    if zh_kw:
        kws = [k.strip() for k in re.split(r"[；;，,、]\s*", zh_kw) if k.strip()]
        p_kw = doc.add_paragraph()
        p_kw.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_kw.paragraph_format.first_line_indent = Pt(0)
        p_kw.paragraph_format.space_before = Pt(0)
        p_kw.paragraph_format.space_after = Pt(0)
        p_kw.paragraph_format.line_spacing = 1.25
        disable_snap_to_grid(p_kw)
        rk = p_kw.add_run("关键词")
        set_run_font(rk, FONT_LATIN, FONT_CJK_HEI, 12.0, bold=False, color=COLOR_BLACK)
        rv = p_kw.add_run("  " + "  ".join(kws))
        set_run_font(rv, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)

    # Independent page: Abstract
    p_en_t = doc.add_paragraph()
    p_en_t.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_en_t.paragraph_format.page_break_before = True
    p_en_t.paragraph_format.first_line_indent = Pt(0)
    p_en_t.paragraph_format.space_before = Pt(0)
    p_en_t.paragraph_format.space_after = Pt(12)
    p_en_t.paragraph_format.line_spacing = 1.25
    p_en_t.paragraph_format.keep_with_next = True
    disable_snap_to_grid(p_en_t)
    set_paragraph_outline_level(p_en_t, 0)
    r_ent = p_en_t.add_run("Abstract")
    set_run_font(r_ent, FONT_LATIN, FONT_CJK_BODY, 16.0, bold=True, color=COLOR_BLACK)
    add_bookmark(p_en_t, en_bm[0], en_bm[1])

    for para_txt in en_body:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        p.paragraph_format.first_line_indent = Pt(24)
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        p.paragraph_format.line_spacing = 1.25
        disable_snap_to_grid(p)
        add_rich_runs(p, para_txt, base_size=12.0, base_color=COLOR_BLACK)

    if en_kw:
        en_kws = [k.strip() for k in re.split(r"[；;]\s*", en_kw) if k.strip()]
        p_ekw = doc.add_paragraph()
        p_ekw.alignment = WD_ALIGN_PARAGRAPH.LEFT
        p_ekw.paragraph_format.first_line_indent = Pt(0)
        p_ekw.paragraph_format.space_before = Pt(12)
        p_ekw.paragraph_format.space_after = Pt(0)
        p_ekw.paragraph_format.line_spacing = 1.25
        disable_snap_to_grid(p_ekw)
        rk = p_ekw.add_run("Key words")
        set_run_font(rk, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=True, color=COLOR_BLACK)
        rv = p_ekw.add_run("  " + "; ".join(en_kws))
        set_run_font(rv, FONT_LATIN, FONT_CJK_BODY, 12.0, bold=False, color=COLOR_BLACK)

    # ---- Section 3: 目  录 (upperRoman restarted at I, 摘要/目录分别编码) ----
    sec3 = doc.add_section(WD_SECTION.NEW_PAGE)
    apply_section_geometry(sec3)
    configure_header_footer(sec3, effective_header, num_fmt="upperRoman", num_start=1)
    _add_toc_page(doc, toc_items)

    # ---- Section 4: Main body (decimal 1, 2, 3...) ----
    sec4 = doc.add_section(WD_SECTION.NEW_PAGE)
    apply_section_geometry(sec4)
    configure_header_footer(sec4, effective_header, num_fmt="decimal", num_start=1)

    _render_markdown_blocks(
        doc,
        md_path,
        lines,
        body_start,
        is_thesis=True,
        body_bookmarks=body_bms,
        anon=anon,
    )

    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_path))


def convert_markdown_to_docx(
    md_path: pathlib.Path,
    docx_path: pathlib.Path,
    header_text: str,
    *,
    anon: bool = False,
) -> None:
    if "论文" in md_path.name:
        convert_thesis_to_docx(md_path, docx_path, header_text, anon=anon)
        return

    lines = md_path.read_text(encoding="utf-8").splitlines()
    doc = Document()
    configure_base_styles(doc)
    sec = doc.sections[0]
    apply_section_geometry(sec)
    configure_header_footer(sec, header_text, num_fmt="decimal", num_start=1)

    _render_markdown_blocks(doc, md_path, lines, 0, is_thesis=False, body_bookmarks=None)

    docx_path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(docx_path))


# ---------------------------------------------------------------------------
# Headless LibreOffice PDF export (isolated temp profile)
# ---------------------------------------------------------------------------

def _build_libreoffice_env() -> Dict[str, str]:
    """Preserve user fontconfig (~/.config/fontconfig/fonts.conf) even after env.sh overrides HOME."""
    env = os.environ.copy()
    xdg = env.get("XDG_CONFIG_HOME", "")
    if not (xdg and (pathlib.Path(xdg) / "fontconfig" / "fonts.conf").exists()):
        real_cfg = pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir) / ".config"
        if (real_cfg / "fontconfig" / "fonts.conf").exists():
            env["XDG_CONFIG_HOME"] = str(real_cfg)
    return env


def _run_libreoffice_pdf(docx_path: pathlib.Path, out_dir: pathlib.Path) -> pathlib.Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    out_pdf = out_dir / f"{docx_path.stem}.pdf"
    if out_pdf.exists():
        out_pdf.unlink()
    with tempfile.TemporaryDirectory(prefix="lo_cust_") as tmp_prof:
        cmd = [
            "libreoffice",
            "--headless",
            f"-env:UserInstallation=file://{tmp_prof}",
            "--convert-to",
            "pdf",
            "--outdir",
            str(out_dir),
            str(docx_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=_build_libreoffice_env())
        if res.returncode != 0 or not out_pdf.exists():
            raise RuntimeError(
                f"LibreOffice PDF export failed for {docx_path.name} (rc={res.returncode}):\n"
                f"{res.stdout}\n{res.stderr}"
            )
    return out_pdf


def _norm_match_text(s: str) -> str:
    # Strip inline markdown/latex wrappers, zero-width breaks, and all whitespace
    t = re.sub(r"\$[^$]+\$", "", s)
    t = t.replace("**", "").replace("`", "").replace("*", "").replace("\u200b", "")
    t = re.sub(r"\s+", "", t)
    return t


def _extract_toc_bookmark_targets(md_path: pathlib.Path) -> List[Tuple[str, str]]:
    lines = md_path.read_text(encoding="utf-8").splitlines()
    _, _, _, _, body_start = _extract_thesis_parts(lines)
    body_headings = _scan_body_headings(lines, body_start)
    targets: List[Tuple[str, str]] = [("_Toc_0001", "摘要"), ("_Toc_0002", "Abstract")]
    for idx, (_, htxt) in enumerate(body_headings, start=3):
        targets.append((f"_Toc_{idx:04d}", htxt))
    return targets


def _resolve_toc_pages_from_pdf(pdf_path: pathlib.Path, targets: List[Tuple[str, str]]) -> Dict[str, str]:
    raw = subprocess.check_output(["pdftotext", "-layout", str(pdf_path), "-"]).decode("utf-8", errors="ignore")
    pages_raw = raw.split("\x0c")
    if pages_raw and not pages_raw[-1].strip():
        pages_raw = pages_raw[:-1]

    page_info: List[Tuple[str, List[str], str]] = []
    for pg in pages_raw:
        nonempty = [ln.strip() for ln in pg.splitlines() if ln.strip()]
        label = nonempty[-1] if nonempty else ""
        # Skip header (line 0) and footer (last line) when scanning for heading starts
        body_lines = [re.sub(r"[\s\u200b]+", "", ln) for ln in nonempty[1:-1]] if len(nonempty) >= 3 else []
        joined = "".join(body_lines)
        page_info.append((label, body_lines, joined))

    # Locate the first Arabic body page ("1") to anchor chapter headings (Section 4)
    first_arabic_idx = len(page_info)
    for idx, (lbl, _, _) in enumerate(page_info):
        if lbl == "1":
            first_arabic_idx = idx
            break

    # Locate Section 3 (TOC) start so 摘要/Abstract resolve strictly inside Section 2
    first_toc_idx = first_arabic_idx
    for idx in range(0, first_arabic_idx):
        lbl, body_lines, _ = page_info[idx]
        if not re.match(r"^[IVXLCDM]+$", lbl):
            continue
        if any(ln == "目录" for ln in body_lines[:3]):
            first_toc_idx = idx
            break

    mapping: Dict[str, str] = {}
    body_cursor = first_arabic_idx
    for bm_name, raw_title in targets:
        key = _norm_match_text(raw_title)
        if not key:
            continue
        prefix = key[: min(len(key), 14)]
        if bm_name in ("_Toc_0001", "_Toc_0002"):
            for idx in range(0, first_toc_idx):
                lbl, body_lines, _ = page_info[idx]
                if not re.match(r"^[IVXLCDM]+$", lbl):
                    continue
                if any(ln == key or (len(ln) <= len(key) + 4 and ln.startswith(prefix)) for ln in body_lines):
                    mapping[bm_name] = lbl
                    break
        else:
            for idx in range(body_cursor, len(page_info)):
                lbl, body_lines, joined = page_info[idx]
                if not lbl.isdigit():
                    continue
                # Require line-start match (heading text, ignoring body cross-references)
                hit = any(ln.startswith(prefix) and ("." not in ln[:3] or key.startswith(ln[:3])) for ln in body_lines)
                if not hit and len(prefix) >= 6:
                    # Fallback for wrapped long headings
                    hit = any(ln.startswith(prefix[:8]) for ln in body_lines) and (prefix[:10] in joined)
                if hit:
                    mapping[bm_name] = lbl
                    body_cursor = idx
                    break
    return mapping


def _patch_docx_pageref_values(docx_path: pathlib.Path, page_map: Dict[str, str]) -> int:
    """Populate cached display values inside PAGEREF _Toc_XXXX complex fields."""
    if not page_map:
        return 0
    tmp_zip = docx_path.with_suffix(".docx.tmp")
    updated = 0
    pat = re.compile(
        r'(PAGEREF\s+(_Toc_\d{4})\s+\\h.*?<w:fldChar\s+w:fldCharType="separate"\s*/>(?:(?!</w:p>).)*?)(?:<w:t\s*/>|<w:t[^>]*>[^<]*</w:t>)',
        re.DOTALL,
    )

    def repl(m: re.Match) -> str:
        nonlocal updated
        bm = m.group(2)
        if bm not in page_map:
            return m.group(0)
        updated += 1
        return f"{m.group(1)}<w:t>{page_map[bm]}</w:t>"

    with zipfile.ZipFile(docx_path, "r") as zin, zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "word/document.xml":
                xml_str = data.decode("utf-8")
                xml_str = pat.sub(repl, xml_str)
                data = xml_str.encode("utf-8")
            zout.writestr(item, data)
    shutil.move(str(tmp_zip), str(docx_path))
    return updated

def export_docx_to_pdf(docx_path: pathlib.Path, pdf_dir: pathlib.Path, *, md_path: Optional[pathlib.Path] = None) -> pathlib.Path:
    if "论文" in docx_path.name and md_path is not None and md_path.exists():
        with tempfile.TemporaryDirectory(prefix="lo_pass1_") as tmp_dir:
            p1_pdf = _run_libreoffice_pdf(docx_path, pathlib.Path(tmp_dir))
            targets = _extract_toc_bookmark_targets(md_path)
            page_map = _resolve_toc_pages_from_pdf(p1_pdf, targets)
            n_upd = _patch_docx_pageref_values(docx_path, page_map)
            print(
                f"[TOC]  populated {n_upd}/{len(targets)} PAGEREF cached page numbers in {docx_path.name} "
                f"(摘要={page_map.get('_Toc_0001', '?')}, Abstract={page_map.get('_Toc_0002', '?')})"
            )
    return _run_libreoffice_pdf(docx_path, pdf_dir)


# ---------------------------------------------------------------------------
# Automated OOXML, CUST layout, table, font & leak self-check
# ---------------------------------------------------------------------------

def _is_cover_meta_table(table) -> bool:
    """Identify Section 1's 6x2 borderless-label / underlined-value cover table."""
    if len(table.rows) != len(THESIS_COVER_ROWS) or len(table.columns) != 2:
        return False
    first_txt = table.cell(0, 0).text.strip()
    return first_txt.startswith("学院")


def _is_code_block_paragraph(p) -> bool:
    ppr = p._p.find(qn("w:pPr"))
    if ppr is None:
        return False
    shd = ppr.find(qn("w:shd"))
    return shd is not None and (shd.get(qn("w:fill")) or "").upper() == CODE_BG.upper()


def _rpr_is_mono(rpr) -> bool:
    if rpr is None:
        return False
    rf = rpr.find(qn("w:rFonts"))
    if rf is None:
        return False
    for attr in (qn("w:ascii"), qn("w:hAnsi"), qn("w:cs")):
        val = rf.get(attr) or ""
        if MONO_FONT_RE.search(val):
            return True
    return False


def audit_docx(docx_path: pathlib.Path) -> Dict[str, object]:
    doc = Document(str(docx_path))
    is_thesis = "论文" in docx_path.name
    is_anon = "匿名版" in docx_path.name

    backticks = 0
    math_dollars = 0
    raw_cmds = 0
    corrupted_left = 0
    raw_bold = 0
    raw_mermaid = 0
    raw_caret = 0
    raw_brace_sub = 0
    inline_mono = 0
    samples: List[str] = []

    def check_run(txt: str, is_mono: bool, loc: str, *, allow_anon_mask: bool = False) -> None:
        nonlocal backticks, math_dollars, raw_cmds, corrupted_left, raw_bold, raw_mermaid, raw_caret, raw_brace_sub
        if "`" in txt:
            backticks += txt.count("`")
            samples.append(f"{loc}: backtick {txt[:60]!r}")
        if "**" in txt and not (allow_anon_mask and txt.strip() == "****"):
            raw_bold += txt.count("**")
            samples.append(f"{loc}: ** {txt[:60]!r}")
        if "≤ft" in txt:
            corrupted_left += txt.count("≤ft")
            samples.append(f"{loc}: <=ft {txt[:60]!r}")
        if "```mermaid" in txt.lower():
            raw_mermaid += 1
            samples.append(f"{loc}: mermaid")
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

    for pi, p in enumerate(doc.paragraphs):
        in_code_blk = _is_code_block_paragraph(p)
        for r in p.runs:
            if r.text:
                mono = _rpr_is_mono(r._r.find(qn("w:rPr")))
                if mono and not in_code_blk:
                    inline_mono += 1
                    samples.append(f"P{pi}: inline mono {r.text[:40]!r}")
                check_run(
                    r.text,
                    mono,
                    f"P{pi}",
                    allow_anon_mask=(is_anon and pi == 0),
                )

    unmerged_empty = 0
    bad_tables = 0
    for ti, t in enumerate(doc.tables):
        is_cover_meta = is_thesis and ti == 0 and _is_cover_meta_table(t)
        tbl_borders = t._tbl.tblPr.find(qn("w:tblBorders"))
        if not is_cover_meta:
            if tbl_borders is None:
                bad_tables += 1
                samples.append(f"T{ti}: missing tblBorders")
            else:
                top_el = tbl_borders.find(qn("w:top"))
                bot_el = tbl_borders.find(qn("w:bottom"))
                inh_el = tbl_borders.find(qn("w:insideH"))
                inv_el = tbl_borders.find(qn("w:insideV"))
                if (
                    top_el is None or top_el.get(qn("w:sz")) != "12"
                    or bot_el is None or bot_el.get(qn("w:sz")) != "12"
                    or inh_el is None or inh_el.get(qn("w:val")) != "nil"
                    or inv_el is None or inv_el.get(qn("w:val")) != "nil"
                ):
                    bad_tables += 1
                    samples.append(f"T{ti}: not standard three-line border")

        for ri, tr in enumerate(t._tbl.findall(qn("w:tr"))):
            tcs = tr.findall(qn("w:tc"))
            for ci, tc in enumerate(tcs):
                tcPr = tc.find(qn("w:tcPr"))
                shd = tcPr.find(qn("w:shd")) if tcPr is not None else None
                if shd is not None and (shd.get(qn("w:fill")) or "").upper() == "1B365D":
                    bad_tables += 1
                    samples.append(f"T{ti}R{ri}C{ci}: legacy navy shading #1B365D")
                vm = tcPr.find(qn("w:vMerge")) if tcPr is not None else None
                is_vm_cont = vm is not None and vm.get(qn("w:val")) is None
                cell_txt = "".join(t_el.text or "" for t_el in tc.iter(qn("w:t"))).strip()
                if (not is_cover_meta) and ri >= 1 and not cell_txt and not is_vm_cont:
                    unmerged_empty += 1
                    samples.append(f"T{ti}R{ri}C{ci}: empty unmerged cell")
                for r in tc.iter(qn("w:r")):
                    txt = "".join(t_el.text or "" for t_el in r.findall(qn("w:t")))
                    if txt:
                        mono = _rpr_is_mono(r.find(qn("w:rPr")))
                        if mono:
                            inline_mono += 1
                            samples.append(f"T{ti}R{ri}C{ci}: inline mono {txt[:40]!r}")
                        check_run(
                            txt,
                            mono,
                            f"T{ti}R{ri}C{ci}",
                            allow_anon_mask=(is_anon and is_cover_meta),
                        )

    # Margins & section architecture check
    n_sections = len(doc.sections)
    margins_ok = True
    for si, sec in enumerate(doc.sections):
        pgMar = sec._sectPr.find(qn("w:pgMar"))
        if pgMar is None:
            margins_ok = False
            samples.append(f"S{si}: missing pgMar")
            continue
        t = int(pgMar.get(qn("w:top"), "0"))
        b = int(pgMar.get(qn("w:bottom"), "0"))
        l = int(pgMar.get(qn("w:left"), "0"))
        r = int(pgMar.get(qn("w:right"), "0"))
        if abs(t - MARGIN_TB_DXA) > 2 or abs(b - MARGIN_TB_DXA) > 2 or abs(l - MARGIN_LR_DXA) > 2 or abs(r - MARGIN_LR_DXA) > 2:
            margins_ok = False
            samples.append(f"S{si}: bad margins t={t} b={b} l={l} r={r}")

    sec1_empty_hf = True
    sec2_roman = False
    sec3_roman = False
    sec4_arabic = False
    if is_thesis:
        if n_sections == 4:
            s0 = doc.sections[0]
            h0 = "".join(p.text for p in s0.header.paragraphs).strip()
            f0 = "".join(p.text for p in s0.footer.paragraphs).strip()
            sec1_empty_hf = (h0 == "" and f0 == "")
            if not sec1_empty_hf:
                samples.append(f"S0: non-empty hdr/ftr hdr={h0!r} ftr={f0!r}")
            pn1 = doc.sections[1]._sectPr.find(qn("w:pgNumType"))
            sec2_roman = pn1 is not None and pn1.get(qn("w:fmt")) == "upperRoman" and pn1.get(qn("w:start")) == "1"
            pn2 = doc.sections[2]._sectPr.find(qn("w:pgNumType"))
            sec3_roman = pn2 is not None and pn2.get(qn("w:fmt")) == "upperRoman" and pn2.get(qn("w:start")) == "1"
            pn3 = doc.sections[3]._sectPr.find(qn("w:pgNumType"))
            sec4_arabic = pn3 is not None and pn3.get(qn("w:fmt")) == "decimal" and pn3.get(qn("w:start")) == "1"
            if not sec2_roman:
                samples.append("S1: missing pgNumType upperRoman start=1")
            if not sec3_roman:
                samples.append("S2: missing pgNumType upperRoman start=1")
            if not sec4_arabic:
                samples.append("S3: missing pgNumType decimal start=1")
        else:
            sec1_empty_hf = False
            samples.append(f"Expected 4 sections in thesis, got {n_sections}")

    # Headings pagination check
    orphans = 0
    chapter_pb_ok = 0
    chapter_pb_expected = 0
    cont_pb_ok = 0
    cont_pb_expected = 0
    paras = doc.paragraphs
    first_body_ch_seen = False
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
            if is_thesis and style_name == "Heading 1":
                htxt = p.text.strip()
                if CHAPTER_BREAK_RE.search(htxt):
                    if not first_body_ch_seen:
                        first_body_ch_seen = True
                    else:
                        chapter_pb_expected += 1
                        if p.paragraph_format.page_break_before:
                            chapter_pb_ok += 1
                        else:
                            samples.append(f"P{pi}: missing pageBreakBefore on {htxt!r}")
                elif CONTINUOUS_H1_RE.search(htxt):
                    cont_pb_expected += 1
                    if not p.paragraph_format.page_break_before:
                        cont_pb_ok += 1
                    else:
                        samples.append(f"P{pi}: unexpected pageBreakBefore on continuous {htxt!r}")

    # OOXML well-formedness, font, TOC, navy-color check
    xml_ok = True
    navy_leaks = 0
    has_song = False
    has_tnr = False
    has_toc = False
    has_pageref = False
    has_update_fields = False
    media: List[str] = []

    # Anonymous thesis leak audit (cover, originality, headers/footers, acknowledgements)
    anon_leaks = 0
    anon_ack_ok = True
    if is_anon:
        # Check cover + originality paragraphs (up to first section break) and cover meta table
        in_sec1 = True
        in_ack = False
        ack_text_parts: List[str] = []
        for pi, p in enumerate(paras):
            style_name = p.style.name if p.style else ""
            if in_sec1:
                ptxt = p.text or ""
                for term in ANON_FORBIDDEN_TERMS:
                    if term in ptxt or term in re.sub(r"\s+", "", ptxt):
                        anon_leaks += 1
                        samples.append(f"ANON cover P{pi}: leaked {term!r}")
                ppr = p._p.find(qn("w:pPr"))
                if ppr is not None and ppr.find(qn("w:sectPr")) is not None:
                    in_sec1 = False
            if style_name == "Heading 1":
                htxt = (p.text or "").strip()
                if re.match(r"^致\s*谢$", htxt):
                    in_ack = True
                    continue
                elif in_ack:
                    in_ack = False
            if in_ack:
                ptxt = p.text or ""
                ack_text_parts.append(ptxt)
                for term in ANON_FORBIDDEN_TERMS:
                    if term in ptxt or term in re.sub(r"\s+", "", ptxt):
                        anon_leaks += 1
                        samples.append(f"ANON ack P{pi}: leaked {term!r}")
        if not any("匿名" in part for part in ack_text_parts):
            anon_ack_ok = False
            anon_leaks += 1
            samples.append("ANON ack: missing anonymized notice")

        for ti, t in enumerate(doc.tables):
            if ti == 0 and _is_cover_meta_table(t):
                tbl_txt = "".join(cell.text for row in t.rows for cell in row.cells)
                for term in ANON_FORBIDDEN_TERMS:
                    if term in tbl_txt or term in re.sub(r"\s+", "", tbl_txt):
                        anon_leaks += 1
                        samples.append(f"ANON cover table: leaked {term!r}")

    with zipfile.ZipFile(docx_path) as zf:
        media = [n for n in zf.namelist() if n.startswith("word/media/")]
        for name in zf.namelist():
            if name.startswith("word/") and name.endswith(".xml"):
                raw = zf.read(name)
                try:
                    ET.fromstring(raw)
                except ET.ParseError as exc:
                    xml_ok = False
                    samples.append(f"{name}: XML ParseError {exc}")
                txt = raw.decode("utf-8", errors="ignore")
                if "1B365D" in txt.upper():
                    navy_leaks += txt.upper().count("1B365D")
                    samples.append(f"{name}: contains legacy #1B365D")
                if is_anon and (name.startswith("word/header") or name.startswith("word/footer")):
                    for term in ANON_FORBIDDEN_TERMS:
                        if term in txt:
                            anon_leaks += 1
                            samples.append(f"ANON {name}: leaked {term!r}")
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        styles_xml = zf.read("word/styles.xml").decode("utf-8") if "word/styles.xml" in zf.namelist() else ""
        settings_xml = zf.read("word/settings.xml").decode("utf-8") if "word/settings.xml" in zf.namelist() else ""
        has_song = (FONT_CJK_BODY in doc_xml) and (FONT_CJK_BODY in styles_xml)
        has_tnr = (FONT_LATIN in doc_xml) and (FONT_LATIN in styles_xml)
        has_toc = "TOC \\o" in doc_xml
        has_pageref = "PAGEREF _Toc_" in doc_xml
        has_update_fields = "updateFields" in settings_xml

    if not has_song:
        samples.append("Missing 宋体 in document/styles XML")
    if not has_tnr:
        samples.append("Missing Times New Roman in document/styles XML")

    return {
        "file": docx_path.name,
        "bytes": docx_path.stat().st_size,
        "paras": len(doc.paragraphs),
        "tables": len(doc.tables),
        "media": len(media),
        "sections": n_sections,
        "margins_ok": margins_ok,
        "sec1_empty_hf": sec1_empty_hf if is_thesis else "n/a",
        "sec2_roman": sec2_roman if is_thesis else "n/a",
        "sec3_roman": sec3_roman if is_thesis else "n/a",
        "sec4_arabic": sec4_arabic if is_thesis else "n/a",
        "xml_ok": xml_ok,
        "navy_leaks": navy_leaks,
        "bad_tables": bad_tables,
        "fonts_ok": has_song and has_tnr,
        "inline_mono": inline_mono,
        "anon_leaks": anon_leaks if is_anon else "n/a",
        "anon_ack_ok": anon_ack_ok if is_anon else "n/a",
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
        "cont_pb": f"{cont_pb_ok}/{cont_pb_expected}" if is_thesis else "n/a",
        "toc_field": has_toc if is_thesis else "n/a",
        "pageref": has_pageref if is_thesis else "n/a",
        "update_fields": has_update_fields if is_thesis else "n/a",
        "samples": samples[:12],
    }


def _evaluate_and_print_audit(dst: pathlib.Path) -> bool:
    rep = audit_docx(dst)
    is_thesis = "论文" in dst.name
    is_anon = "匿名版" in dst.name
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
        + int(rep["navy_leaks"])
        + int(rep["bad_tables"])
        + int(rep["inline_mono"])
    )
    if is_anon:
        leaks += int(rep["anon_leaks"])
    struct_fail = (not rep["xml_ok"]) or (not rep["margins_ok"]) or (not rep["fonts_ok"])
    if is_thesis:
        pb_ok, pb_exp = str(rep["chapter_pb"]).split("/")
        cp_ok, cp_exp = str(rep["cont_pb"]).split("/")
        struct_fail = struct_fail or (
            rep["sections"] != 4
            or (not rep["sec1_empty_hf"])
            or (not rep["sec2_roman"])
            or (not rep["sec3_roman"])
            or (not rep["sec4_arabic"])
            or pb_ok != pb_exp
            or cp_ok != cp_exp
            or (not rep["toc_field"])
            or (not rep["pageref"])
            or (not rep["update_fields"])
        )
    if is_anon:
        struct_fail = struct_fail or (not rep["anon_ack_ok"])
    passed = leaks == 0 and not struct_fail
    status = "PASS" if passed else "FAIL"
    anon_str = f" anonLeak={rep['anon_leaks']}" if is_anon else ""
    print(
        f"[{status}] {rep['file']}: {rep['bytes']} B, sec={rep['sections']}, P={rep['paras']}, "
        f"T={rep['tables']}, img={rep['media']} | mar={rep['margins_ok']} xml={rep['xml_ok']} "
        f"fonts={rep['fonts_ok']} mono={rep['inline_mono']} navy={rep['navy_leaks']} badT={rep['bad_tables']} | "
        f"`={rep['backticks']} $={rep['math_dollars']} \\cmd={rep['raw_cmds']} "
        f"≤ft={rep['corrupted_left']} **={rep['raw_bold']} ^={rep['raw_caret']} "
        f"empty={rep['unmerged_empty']} orphan={rep['orphans']} | "
        f"s1hf={rep['sec1_empty_hf']} s2R={rep['sec2_roman']} s3R={rep['sec3_roman']} s4A={rep['sec4_arabic']} "
        f"ch_pb={rep['chapter_pb']} cont_pb={rep['cont_pb']} toc={rep['toc_field']} pr={rep['pageref']}{anon_str}"
    )
    for s in rep["samples"]:
        print(f"    -> {s}")
    return passed


def main() -> int:
    check_only = "--check" in sys.argv
    export_pdf = "--pdf" in sys.argv
    export_anon = "--anon" in sys.argv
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
        if export_pdf and not check_only:
            pdf_path = export_docx_to_pdf(dst, PDF_DIR, md_path=src)
            print(f"[PDF]  {pdf_path.name}: {pdf_path.stat().st_size} B")

        if not _evaluate_and_print_audit(dst):
            failed_audit += 1
        ok += 1

    # Anonymous thesis export (--anon) and/or audit (--check when file exists)
    thesis_src = DOCS_DIR / "04_毕业设计论文.md"
    anon_dst = OUT_DIR / ANON_THESIS_DOCX
    if export_anon and not check_only and thesis_src.exists():
        convert_thesis_to_docx(thesis_src, anon_dst, THESIS_HEADER_ANON, anon=True)
        if export_pdf:
            pdf_path = export_docx_to_pdf(anon_dst, PDF_DIR, md_path=thesis_src)
            print(f"[PDF]  {pdf_path.name}: {pdf_path.stat().st_size} B")
    if (export_anon or check_only) and anon_dst.exists():
        if not _evaluate_and_print_audit(anon_dst):
            failed_audit += 1

    return 0 if (ok == len(TARGETS) and failed_audit == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
