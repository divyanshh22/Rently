"""
Build Rently_Technical_Documentation.pdf from editable HTML parts.

Pipeline:
  1. Read documentation/parts/NN_*.html in order.
  2. Convert :::code ... ::: blocks into Pygments-highlighted <pre>.
  3. Generate the Table of Contents from <h2 id="..."> headings.
  4. Render pass 1 with placeholder page numbers -> find real page of each
     heading with PyMuPDF -> inject numbers -> render pass 2 (loop until
     stable).
  5. Post-process: footer page numbers, PDF outline bookmarks, TOC link
     annotations (and verify Chrome's own internal links).

Run from the documentation/ folder:  python build_doc.py
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pymupdf  # PyMuPDF
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name

ROOT = Path(__file__).resolve().parent          # documentation/
PARTS = ROOT / "parts"
BUILD = ROOT / "build"
CHROME = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

OUT_PDF = ROOT / "Rently_Technical_Documentation.pdf"
PASS_PDF = BUILD / "_pass1.pdf"

CODE_RE = re.compile(r":::code path=(\S+) lang=(\S+)\n(.*?)\n:::", re.S)
H2_RE = re.compile(r'<h2 id="(sec-\d+)">(.*?)</h2>', re.S)

LANGS = {"python": "python", "javascript": "javascript", "html": "html",
         "bash": "bash", "yaml": "yaml"}


def strip_tags(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).strip()


def convert_code_blocks(text: str) -> str:
    def repl(m: re.Match) -> str:
        path, lang, code = m.group(1), m.group(2), m.group(3)
        lexer = get_lexer_by_name(LANGS.get(lang, lang))
        body = highlight(code.rstrip("\n"), lexer, HtmlFormatter(nowrap=True))
        return (f'<pre class="highlight"><span class="path">{path}</span>'
                f"<code>{body}</code></pre>")

    return CODE_RE.sub(repl, text)


def load_parts() -> tuple[str, list[tuple[str, str]]]:
    files = sorted(PARTS.glob("*.html"))
    chunks, headings = [], []
    for f in files:
        t = f.read_text(encoding="utf-8")
        t = convert_code_blocks(t)
        for m in H2_RE.finditer(t):
            headings.append((m.group(1), strip_tags(m.group(2))))
        chunks.append(t)
    return "\n".join(chunks), headings


def build_toc(headings: list[tuple[str, str]], numbers: dict[str, int | str]) -> str:
    rows = []
    for hid, title in headings:
        num = numbers.get(hid, "—")
        rows.append(
            f'<li class="lvl1"><a href="#{hid}">{title}</a>'
            f'<span class="toc-dots"></span>'
            f'<span class="toc-num" data-toc="{hid}">{num}</span></li>'
        )
    return "\n".join(rows)


def write_html(body: str, headings, numbers, out: Path) -> None:
    html = body.replace("<!--TOC-->", build_toc(headings, numbers))
    out.write_text(html, encoding="utf-8")


def chrome_print(html_path: Path, pdf_path: Path) -> None:
    if pdf_path.exists():
        pdf_path.unlink()
    import subprocess
    cmd = [str(CHROME), "--headless", "--disable-gpu", "--no-sandbox",
           f"--print-to-pdf={pdf_path}", "--no-pdf-header-footer",
           html_path.as_uri()]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if not pdf_path.exists():
        raise RuntimeError(f"Chrome failed: {r.stdout}\n{r.stderr}")


def toc_start_page(doc: pymupdf.Document) -> int:
    """0-based index of the page holding 'Table of Contents'."""
    for i in range(doc.page_count):
        if "Table of Contents" in doc[i].get_text():
            return i
    return 1


def heading_pages(pdf: Path, headings) -> dict[str, int]:
    """1-based PDF page number where each section heading really starts."""
    doc = pymupdf.open(pdf)
    start = toc_start_page(doc)
    result: dict[str, int] = {}
    # Gather spans once per page for speed.
    pages_spans = []
    for i in range(start, doc.page_count):
        d = doc[i].get_text("dict")
        spans = [s for b in d["blocks"] if b.get("type") == 0
                 for l in b["lines"] for s in l["spans"]]
        pages_spans.append((i, spans))
    for hid, title in headings:
        for i, spans in pages_spans:
            for s in spans:
                if s["size"] >= 14 and title in s["text"]:
                    result[hid] = i + 1
                    break
            else:
                continue
            break
    doc.close()
    return result


def find_toc_link_rects(pdf: Path, headings):
    """(page_index, rect) for each TOC entry title on the TOC pages."""
    doc = pymupdf.open(pdf)
    start = toc_start_page(doc)
    # TOC pages = from "Table of Contents" until the first real section
    # heading page (spans >= 14pt are h2 headings, TOC entries are 10.5pt).
    toc_pages = []
    for i in range(start, doc.page_count):
        if i > start and any(s["size"] >= 14
                             for b in doc[i].get_text("dict")["blocks"]
                             if b.get("type") == 0
                             for l in b["lines"] for s in l["spans"]):
            break
        toc_pages.append(i)
    found = {}
    for hid, title in headings:
        for i in toc_pages:
            hits = [r for r in doc[i].search_for(title) if r.height < 40]
            if hits:
                found[hid] = (i, tuple(hits[0]))
                break
    doc.close()
    return found


def postprocess(pdf: Path, headings, toc_numbers: dict[str, int]) -> None:
    doc = pymupdf.open(pdf)
    total = doc.page_count
    navy = (13 / 255, 27 / 255, 51 / 255)
    muted = (91 / 255, 123 / 255, 166 / 255)

    # --- footer page numbers (skip the cover) ---
    for i in range(1, total):
        page = doc[i]
        y = page.rect.height - 30
        page.insert_text((46, y), "Rently — Technical Documentation",
                         fontsize=8, fontname="helv", color=muted)
        label = f"{i + 1} / {total}"
        w = pymupdf.get_text_length(label, fontname="helv", fontsize=8)
        page.insert_text((page.rect.width - 46 - w, y), label,
                         fontsize=8, fontname="helv", color=navy)
        page.draw_line((46, y + 6), (page.rect.width - 46, y + 6),
                       color=(215 / 255, 224 / 255, 238 / 255), width=0.5)

    # --- clickable TOC entries ---
    # find_toc_link_rects returns (page_index, rect) per heading
    found = find_toc_link_rects(pdf, headings)
    for hid, (pidx, rect) in found.items():
        page_no = toc_numbers.get(hid)
        if not page_no:
            continue
        doc[pidx].insert_link({"kind": pymupdf.LINK_GOTO,
                               "from": pymupdf.Rect(rect),
                               "page": page_no - 1,
                               "to": pymupdf.Point(50, 60)})

    # --- PDF outline bookmarks ---
    toc = [[1, title, toc_numbers[hid]] for hid, title in headings
           if hid in toc_numbers]
    if toc:
        doc.set_toc(toc)

    # save to a temp file first (PyMuPDF can't save over an open source)
    tmp = pdf.with_suffix(".tmp.pdf")
    if tmp.exists():
        tmp.unlink()
    doc.save(tmp, deflate=True, garbage=3)
    doc.close()
    tmp.replace(pdf)


def main() -> None:
    BUILD.mkdir(exist_ok=True)
    body, headings = load_parts()
    print(f"parts loaded: {len(headings)} section headings")

    numbers: dict[str, int | str] = {}
    html_path = BUILD / "documentation.html"

    for attempt in range(1, 4):
        write_html(body, headings, numbers, html_path)
        chrome_print(html_path, PASS_PDF)
        pages = heading_pages(PASS_PDF, headings)
        missing = [h for h, _ in headings if h not in pages]
        if missing:
            raise RuntimeError(f"headings not found: {missing}")
        if pages == numbers:
            print(f"pass {attempt}: page numbers stable -> {pages}")
            break
        numbers = pages
        print(f"pass {attempt}: updated numbers")
    else:
        raise RuntimeError("page numbers did not stabilise")

    # final render into the deliverable name
    chrome_print(html_path, OUT_PDF)
    postprocess(OUT_PDF, headings, numbers)

    # --- verification ---
    doc = pymupdf.open(OUT_PDF)
    print(f"final: {OUT_PDF.name} | pages={doc.page_count}")
    # internal links present?
    links = sum(len(doc[i].get_links()) for i in range(doc.page_count))
    print(f"link annotations: {links}")
    # page numbers in footer?
    foot = doc[3].get_text()
    print(f"footer sample p4: {' / ' in foot and doc.page_count.__str__() in foot}")
    # TOC page numbers present?
    toc_txt = doc[1].get_text() + (doc[2].get_text() if doc.page_count > 2 else "")
    print("toc has numbers:", str(numbers.get("sec-1")) in toc_txt)
    doc.close()
    print("DONE")


if __name__ == "__main__":
    sys.exit(main())
