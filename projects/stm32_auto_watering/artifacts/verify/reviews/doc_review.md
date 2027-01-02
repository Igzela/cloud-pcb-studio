# Academic Thesis, Citation, Translation & DOCX Deep Review

**Project**: `projects/stm32_auto_watering` (branch `feat/stm32-auto-watering`)  
**Scope**: `docs/01_开题报告.md`, `02_文献综述.md`, `03_外文翻译.md`, `04_毕业设计论文.md`, `05_BOM采购与实物调试指南.md`, `docs/export_docx.py`, `docs/docx/01–04*.docx`, `artifacts/workbench.html`  
**Date**: 2027-01-02  
**Severity Counts**: **2 CRITICAL · 5 HIGH · 8 MEDIUM · 5 LOW** (20 total)

> **Environment Note**: `libreoffice`, `soffice`, `pdftoppm`, and `pandoc` are not installed in this VM, so DOCX layout verification relies on complete `python-docx` + raw OOXML inspection (`word/document.xml`, headers/footers, `fontTable.xml`, `media/`, `blip` counts) rather than rendered page images. Before final printing, do one visual pass in Microsoft Word or LibreOffice.

---

## 1. Executive Summary

The underlying technical engineering content is remarkably accurate and honest: **all 26 references are real papers**, **all 7 proposal PDF references (`[1]–[7]`) match verbatim**, **all 14 figures exist and are embedded at high resolution**, **Table 3-1's 48 STM32 pins match `netlist.json` with 0 diffs**, **05 BOM totals match `bom.json`/`offboard_bom.json` exactly**, **firmware constants and Flash/RAM sums (`14488 B` / `2072 B`) match `size_report.json` and headers**, and **zero physical benchtop readings are fabricated**.

However, **three submission-blocking defects** were found that would be immediately obvious to thesis examiners:
1. **Corrupted thesis equations (`DOC-001`, CRITICAL)** — `export_docx.py` converts `\left` → `≤ft`, fails on nested `\frac{...}{...}` braces, and misses `\pi`, `\ll`, `\in`, `\max`, `\operatorname`, `\!`, `\{`, `\}`, mangling Eq `(3-1)`, `(4-1)`, `(5-1)`, `(5-2)` and inline math in `04_毕业设计论文.docx`.
2. **114 leaked raw Markdown backticks & 2 leaked `$` signs (`DOC-002`, CRITICAL)** — non-recursive `INLINE_TOKEN_RE` drops backticks inside `**...**` across 37 blocks in `04_毕业设计论文.docx` (including 8 table captions!) and leaves literal `$R^2$` in `03_外文翻译.docx` `P33`.
3. **Wrong author character in ref `[11]` (`DOC-003`, HIGH)** — written as `陈庄` across `01`, `02`, `04`; official *农业机械学报* (`j-csam.org`) lists **`陈壮`** (`CHEN Zhuang`).

Plus **orphaned Heading 1s + missing chapter page breaks (`DOC-004`)**, **uncited references in `01`/`02` (`DOC-005`)**, and **non-sequential citation order (`DOC-006`)**.

---

## 2. Full Reference Audit (`[1]–[26]`)

**Summary**: `7/7` `PDF_VERBATIM` (5 also corroborated online) · `18/19` added refs `VERIFIED` (15 primary, 3 secondary via Hanspub 2025) · **`1/19` `ERROR` (`[11]` author typo)** · `0` fabricated/unverified.

| # | Status | Key Verification Check | Evidence / Action |
| :---: | :---: | :--- | :--- |
| [1] | `PDF_VERBATIM` | Matches `source_proposal.pdf` verbatim across `01/02/04` | Confirm CNKI primary record on campus network (not in public Google index) |
| [2] | `PDF_VERBATIM` | Matches PDF verbatim; corroborated on journal site | [shaangu-group.com](http://yb-zdh.shaangu-group.com/OA/pdfdow.aspx?Sid=20240412) (note: page range absent in PDF) |
| [3] | `PDF_VERBATIM` | Matches PDF verbatim; exact on Hanspub | [hanspub.org/47476](https://www.hanspub.org/journal/paperinformation?paperid=47476) |
| [4] | `PDF_VERBATIM` | Matches `source_proposal.pdf` verbatim across `01/02/04` | Confirm CNKI primary record on campus network |
| [5] | `PDF_VERBATIM` | Matches PDF verbatim; real ST datasheet | [st.com stm32f103c8.pdf](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) (optional: add `DS5319 Rev 20, 2025-07`) |
| [6] | `PDF_VERBATIM` | Matches PDF verbatim; real ST manual | [st.com rm0008.pdf](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) (optional: add `Rev 21, 2021-02`) |
| [7] | `PDF_VERBATIM` | Matches PDF verbatim; official site adds vol. **`44`** & DOI | [aeeisp.com/njhyj](https://www.aeeisp.com/njhyj/article/doi/10.13427/j.cnki.njyi.2022.10.032) (`2022, 44(10): 181-184`, `10.13427/j.cnki.njyi.2022.10.032`) |
| [8] | `VERIFIED` | Exact authors (`郭霞雲` traditional `雲`), `2022, 35(12): 151-152, 155` | Secondary via [hanspub.org/108631](https://www.hanspub.org/journal/paperinformation?paperid=108631) (`10.12677/iae.2025.131001`); confirm CNKI primary |
| [9] | `VERIFIED` | Exact authors, `模具制造, 2023, 23(10): 190-192` | Secondary via [hanspub.org/108631](https://www.hanspub.org/journal/paperinformation?paperid=108631); confirm CNKI primary |
| [10] | `VERIFIED` | Exact authors, `灌溉排水学报, 2024, 43(3): 61-70` | Official [ggpsxb.com](https://www.ggpsxb.com/jgpxxb/ch/reader/view_abstract.aspx?file_no=20200312&flag=1) & TCSAE |
| **[11]** | **`ERROR`** | **Typo: `陈庄` → `陈壮` (`CHEN Zhuang`)** | Official [j-csam.org/20190828](https://www.j-csam.org/jcsam/article/abstract/20190828); fix in `01`, `02`, `04`! |
| [12] | `VERIFIED` | Exact authors, `农业工程学报, 2021, 37(8): 133-142` | Official TCSAE ref list (`10.11975/j.issn.1002-6819.202401146`) |
| [13] | `VERIFIED` | Exact authors, `电子世界, 2020(16): 171-173` | Secondary via [hanspub.org/108631](https://www.hanspub.org/journal/paperinformation?paperid=108631); confirm CNKI primary |
| [14] | `VERIFIED` | Exact authors, `电气时代, 2019(12): 72-74` | Official [eage.com.cn](http://www.eage.com.cn/article/id/ddb6a373-2799-40b0-9008-88802828f658) |
| [15] | `VERIFIED` | Exact authors/title/journal/DOI/PMCID/PMID | [mdpi.com/1424-8220/25/2/343](https://www.mdpi.com/1424-8220/25/2/343) (`PMID: 39860712`, `PMC11768944`) |
| [16] | `VERIFIED` | Exact; 63 sensors & single-point dry cal confirmed | [mdpi.com/1424-8220/23/5/2451](https://www.mdpi.com/1424-8220/23/5/2451) (`PMID: 36904655`) |
| [17] | `VERIFIED` | Exact; `R²=0.967`, `RMSE=0.014` confirmed | [mdpi.com/1424-8220/21/16/5387](https://www.mdpi.com/1424-8220/21/16/5387) (`PMID: 34450826`) |
| [18] | `VERIFIED` | Exact first 3 authors, vol/issue/article/DOI | [mdpi.com/1424-8220/20/12/3585](https://www.mdpi.com/1424-8220/20/12/3585) (`PMC7348898`) |
| [19] | `VERIFIED` | Exact; `SM100` (1.67%/2.36%), `YL100` (3.51%/5.21%), `YL69` (4.13%/5.54%) confirmed | [mdpi.com/1424-8220/20/2/363](https://www.mdpi.com/1424-8220/20/2/363) (`PMID: 31936425`) |
| [20] | `VERIFIED` | Exact authors, `20(4): 1042`, DOI | [mdpi.com/1424-8220/20/4/1042](https://www.mdpi.com/1424-8220/20/4/1042) (`PMID: 32075172`) |
| [21] | `VERIFIED` | Exact; 57 sensors / HYDRUS-3D confirmed | [mdpi.com/1424-8220/20/18/5100](https://www.mdpi.com/1424-8220/20/18/5100) (`PMID: 32906820`) |
| [22] | `VERIFIED` | Exact; `RMSE 0.09 / 0.05` corroborated | [mdpi.com/2077-0472/9/7/141](https://www.mdpi.com/2077-0472/9/7/141) |
| [23] | `VERIFIED` | Exact; 701 SMT100 sensors & `0.95 → 0.48 vol.%` confirmed | [mdpi.com/1424-8220/17/1/208](https://www.mdpi.com/1424-8220/17/1/208) (`PMID: 28117731`) |
| [24] | `VERIFIED` | Exact; optional DOI `10.1029/WR016i003p00574` | [CiNii CRID 1362544419203318144](https://cir.nii.ac.jp/crid/1362544419203318144) |
| [25] | `VERIFIED` | Real ST AN; `2022-03-15` is **Japanese Rev 1 (EN Rev 7)** date; English `Rev 10` is `2024-10` | [st.com AN2834](https://www.st.com/resource/en/application_note/cd00211314-how-to-optimize-the-adc-accuracy-in-the-stm32-mcus-stmicroelectronics.pdf) |
| [26] | `VERIFIED` | Exact (`Rev 1.1`, Apr 2008, 59 pp.) | [Adafruit SSD1306.pdf](https://cdn-shop.adafruit.com/datasheets/SSD1306.pdf) |

**Corrected `[11]` (GB/T 7714-2015)**:
> `[11] 赵燕东, 陈壮, 高志涛, 等. SWR 土壤湿度传感器温漂特性与补偿研究[J]. 农业机械学报, 2019, 50(8): 257-263.`

### In-Text Citation Coverage & Order
- **`01_开题报告.md`**: 24/26 cited — **missing `[17]`, `[24]`**; non-sequential order (`[15, 20, 1, 2, ...]`).
- **`02_文献综述.md`**: 25/26 cited — **missing `[21]`**; non-sequential order (`[15, 20, 13, 14, ...]`).
- **`04_毕业设计论文.md`**: **26/26 cited** (`[0, 1000]` regex hit is math interval `∈ [0, 1000]`); non-sequential order (`[15, 20, 24, 23, ...]`).

---

## 3. Foreign Paper & Translation Fidelity Audit (`03_外文翻译.md`)

- **Paper identity**: `Abdelmoneim et al., Sensors 2025, 25(2): 343`, `DOI: 10.3390/s25020343`, `PMID: 39860712`, `PMCID: PMC11768944`, published `2025-01-09` (received `2024-11-21`, revised `2024-12-20`, accepted `2024-12-30`), 16 pages, CC BY 4.0, CIHEAM Bari — **100% verified**.
- **Core experimental parameters & metrics**: `SKU:SEN0193 v1.2`, `98×23×3 mm`, `15 g`, `260–680 Hz`, `Colluvic Regosol` (`23.5% sand, 59.27% loam, 17.25% clay, EC=0.3 dS/m` — fixed from paper's `ds/m`), `1.1 g/cm³`, `165 g` in `282 cm³`, `8.25 mL` per 5% step, `180` readings, regression `a = -0.025, b = 66.967`, `R² = 0.85–0.87`, `RMSE = 4.5–4.9%`, `CV = 6.5–10.3%` (5–20%) and `10–16%` (>30%) — **100% match**.
- **Table 1 (source Table 2) arithmetic check**: All 15 means satisfy `12 × Mean ∈ ℤ` (exact integer sums!), `SD / Mean × 100%` matches every reported `CV` within `±0.005%`, and `-0.025 × Mean + 66.967` tracks GWC with mean-point RMSE `2.20%`. **Caveat (`DOC-007`)**: Raw HTML/PDF cells of source Tables 1 & 2 (plus the L127/L198 note on probes `11` and `12`) were truncated in `google:browse` and must be visually spot-checked against the MDPI PDF.
- **Translation completeness**: CN body is `3,574` CJK chars (meets standard 3,000-char minimum). Note §1 condenses/omits cited studies `[37]–[40]`, `[45]`, §2.1 omits `ESP32` specs (`240 MHz`, `520 KB SRAM`) and pinout (`GPIO 34` ADC, `GPIO 19` SDA, `GPIO 23` SCL, `C++`, `Arduino IDE`), and §3 is labeled as an English Technical Digest rather than verbatim published excerpts.

---

## 4. DOCX Leak & OOXML Structural Audit

| File | Size | Paras / Tbls / Media | Backtick Leaks | `$` Leaks | `\cmd` Leaks | `≤ft` Corruptions | Raw `_`/`^` Math Runs | Empty Cells | Orphan Headings |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `01_开题报告.docx` | 56.8 KB | 106 / 4 / 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| `02_文献综述.docx` | 54.5 KB | 85 / 1 / 0 | 0 | 0 | 0 | 0 | **2** (`R^2`) | 0 | 0 |
| `03_外文翻译.docx` | 58.5 KB | 76 / 3 / 0 | 0 | **2** (`P33`) | 0 | 0 | **22** | **12** (`T1` col 0) | 0 |
| `04_毕业设计论文.docx` | 3.20 MB | 349 / 24 / 14 | **114** (37 blocks) | 2* | **13** | **2** | **32** | 0 (42 blanks OK) | **4** |

\*In `04` `P186`, `$3.80` and `$36.21` are currency values spared from math parsing only because they sat inside `**...**` (`DOC-011`).

**Corrupted equations in `04_毕业设计论文.docx` (`DOC-001`)**:
- `P129` (Eq 3-1): `f_c = (1)/(2\pi R C) = \frac12\pi × 1000 Ω × 100 × 10^-9 F ≈ 1591.55 Hz   (3-1)`
- `P206` (Eq 4-1): `R_ref(%) = \operatornameclamp≤ft(\fraca_dry - a_filta_dry - a_wet × 100,  0,  100)   (4-1)`
- `P207` inline: `4095 × 1000 = 4,095,000 \ll 2^32`
- `P244` inline: `u(t) \in \0, 1\`
- `P245` (Eq 5-1): `(ds)/(dt) = q_pump  u(t) - \fracs(t)τ_inf   (5-1)`
- `P246` (Eq 5-2): `(dm)/(dt) = \fracs(t)τ_inf - k_evap \max\!≤ft(m(t) - m_amb,  0)   (5-2)`

**Root causes in `docs/export_docx.py`**:
- `L230` (`\\le` → `≤`) executes before `L255` (`\\left` → `""`).
- `L262` `\frac\{([^{}]+)\}\{([^{}]+)\}` fails on nested braces.
- `L223–267` lacks `\pi`, `\ll`, `\in`, `\max`, `\operatorname`, `\!`, `\{`, `\}` and emits no `subscript`/`superscript` runs (or OMML `m:oMath`).
- `L218` + `L279` (`INLINE_TOKEN_RE`) parses `**...**` non-recursively, leaking nested backticks (114 in `04`) and `$R^2$` (2 in `03` `P33`).
- `L544–545` places `doc.add_page_break()` **after** `add_heading()` (orphaning `参考文献` P309, `致谢` P338, `附录 A` P343, `附录 B` P346) and misses spaced `第 1 章` … `第 6 章`.
- `L344` sets `autofit = True` / `tblW = auto/0` with no fixed column widths (`T7` 8 cols, `T12` 8 cols, `T17` Table 5-2 10 cols inside 16.0 cm).

---

## 5. Cross-Document Consistency & Academic Rigor

- **Proposal alignment**: Advisor (`刘颖 副教授`), institution (`长春理工大学`, `电信学院 / 电子信息工程系`), date (`2026 年 11 月 4 日`), 14-week schedule, budget (`¥500/¥200/¥200/¥100 = ¥1000`, projected `¥577.76`), and all 6 mandatory technical parameters are consistent across `01`, `02`, `04`, `05`, and `workbench.html`.
- **Technical ground-truth cross-check**: `04` Table 3-1 matches all 48 pins of `U1` in `netlist.json` (`0 diffs`); `05` BOM (32 rows / 71 parts / `¥27.38`) and offboard (10 rows / `¥115.00`) match JSON exactly; Flash (`14488 B`) & RAM (`2072 B`) sums and firmware constants match headers/reports. **One minor inconsistency (`DOC-012`)**: `04` Table 3-4 / `dfm_report.json` reports `AO3400A` stall `P_d = 0.0648 W` (hot `0.0648 Ω`) alongside `V_DS = 48.0 mV` (cold `0.048 Ω`; hot drop is `64.8 mV`).
- **Additional minor defects**: `01_开题报告.md` L105 uses old FSM state names (`DOC-013`) and L96 omits `SS14`/`BLM18PG121SN1D` (`DOC-019`); `workbench.html` L184 leaks `` `0x3C` `` (`DOC-015`); `04` TOC is a static bullet list without page numbers (`DOC-010`); `04` body-only CJK count is `14,792` (total Word-style estimate `17,793`, `DOC-016`); blank student name/ID fields are missing from covers (`DOC-017`).

---

## 6. Prioritized Fix List

1. **Fix `docs/export_docx.py`** (`DOC-001`, `DOC-002`, `DOC-004`, `DOC-008`, `DOC-009`, `DOC-011`) and re-export `01–04*.docx`, then run automated zero-leak checks.
2. **Fix `[11]` `陈庄` → `陈壮`** in `01`, `02`, `04` (`DOC-003`).
3. **Fix uncited refs & sequential encoding** (`DOC-005`, `DOC-006`) if required by the department's GB/T 7714-2015 check, and clarify `[5]`/`[6]`/`[7]`/`[24]`/`[25]` metadata (`DOC-014`).
4. **Spot-check `03_外文翻译.md` Table 1 & probes 11–12** against MDPI PDF (`DOC-007`), and confirm `[1]`,`[4]`,`[8]`,`[9]`,`[13]` on CNKI (`DOC-020`).
5. **Fix `workbench.html` L184** `` `0x3C` `` → `<code>0x3C</code>` (`DOC-015`), **`dfm_report.json`/Table 3-4** `V_DS` (`DOC-012`), **`01` FSM names** (`DOC-013`), **native Word TOC field** (`DOC-010`), and **blank cover fields + ~350 CJK chars margin** (`DOC-016`, `DOC-017`).

---

## 7. Generalizable Upstream Lessons (`export_docx.py` / Doc Gate)

- Replace regex-split inline formatting with a **recursive inline AST/parser** (bold/italic/code/math) that distinguishes **currency `$<digit>`** from inline math.
- Replace ordered LaTeX string substitutions with **longest-command-first tokenization + balanced-brace `\frac` parsing + true OOXML sub/superscript or `latex2mathml`→OMML**.
- Use **`paragraph_format.page_break_before = True`** (never post-heading `add_page_break()`) with whitespace-tolerant Chinese chapter regex `r"^第\s*[0-9一二三四五六七八九十]+\s*章"`.
- Apply **fixed table layout** (`w:tblLayout="fixed"`), proportional column widths, and **`w:vMerge`** support for grouped rows.
- Add an automated **doc verification gate** checking zero raw Markdown/LaTeX leaks, zero orphaned headings, zero uncited/dangling refs, sequential GB/T 7714-2015 order, and live DOI/Crossref resolution.
