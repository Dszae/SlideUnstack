"""SlideUnstack: turn 2-up / 4-up handout PDFs into one slide per page,
finding and removing watermarks on the way.

    python slideunstack.py notes.pdf
    python slideunstack.py notes.pdf -o out.pdf --layout 4 --remove-text "CamScanner"
"""
import argparse
import re
import sys
from pathlib import Path

import pymupdf as fitz

DPI = 50          # low-res render, only used to find where the ink is
INK = 235         # gray value below this counts as content
OUT_WIDTH = 960   # output page width in points (slides are vector, so this is just zoom)


def page_lines(page):
    """[(text, [char bboxes])] for every text line on the page."""
    out = []
    for b in page.get_text("rawdict")["blocks"]:
        for line in b.get("lines", []):
            chars = [c for span in line["spans"] for c in span["chars"]]
            out.append(("".join(c["c"] for c in chars), [c["bbox"] for c in chars]))
    return out


def watermark_marks(page):
    """{key: [instances]} for every text line (instance = its char bboxes) and small image on the page."""
    marks = {}
    for text, boxes in page_lines(page):
        if len(text.strip()) >= 3:
            key = ("text", re.sub(r"\d+", "#", text.strip()))  # "Page 3" and "Page 4" are the same mark
            marks.setdefault(key, []).append(boxes)
    area = page.rect.width * page.rect.height
    for im in page.get_image_info(xrefs=True):
        if im["xref"] and fitz.Rect(im["bbox"]).get_area() < 0.25 * area:  # big images are scans/slides
            marks.setdefault(("image", im["xref"]), []).append(im["xref"])
    return marks


def detect_watermarks(doc, layout):
    """Marks that repeat on most pages, but fewer times per page than there are slides.
    A slide footer or logo shows up once per slide (2 or 4 times a page); a watermark once a page.
    Slides per page come from the marks themselves: whatever repeats most on a page is per-slide."""
    if len(doc) < 2:
        return set()
    counts = [{k: len(v) for k, v in watermark_marks(page).items()} for page in doc]
    pages_with = {}
    for c in counts:
        for k in c:
            pages_with[k] = pages_with.get(k, 0) + 1
    frequent = {k for k, n in pages_with.items() if n >= max(2, 0.6 * len(doc))}
    median = lambda xs: sorted(xs)[len(xs) // 2]
    per_page = [int(layout) if layout != "auto" else max([c[k] for k in frequent if k in c], default=1)
                for c in counts]
    slides = max(2, median(per_page))
    return {k for k in frequent if median([c[k] for c in counts if k in c]) < slides}


def remove_watermarks(doc, keys, texts):
    """Delete the detected marks plus any exact texts given. Returns how many instances went."""
    removed = 0
    for xref in {k[1] for k in keys if k[0] == "image"}:
        doc[0].delete_image(xref)  # one image object, shared by every page that shows it
        removed += 1
    for page in doc:
        for annot in list(page.annots() or []):
            if annot.type[0] == fitz.PDF_ANNOT_WATERMARK:
                page.delete_annot(annot)
                removed += 1
        wm, n = set(), 0  # bboxes of watermark glyphs on this page, number of watermark instances
        lines = page_lines(page)
        for text, boxes in lines:
            if ("text", re.sub(r"\d+", "#", text.strip())) in keys and len(text.strip()) >= 3:
                wm.update(boxes); n += 1
            for t in texts:
                for m in re.finditer(re.escape(t), text):
                    wm.update(boxes[m.start():m.end()]); n += 1
        others = [fitz.Rect(b) for _, boxes in lines for b in boxes if b not in wm]
        for b in wm:
            # redact a tiny box at the glyph's centre, and skip it if that point sits on real text:
            # a stray watermark letter is better than a missing slide letter
            c = fitz.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
            if not any(o.contains(c) for o in others):
                page.add_redact_annot(fitz.Rect(c.x - .3, c.y - .3, c.x + .3, c.y + .3), fill=False)
        removed += n
        if wm:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                  graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    return removed


def ink_runs(flags, min_gap, min_len):
    """[(start, end)] runs of True in flags, bridging gaps < min_gap, dropping runs < min_len."""
    runs, start, gap = [], None, 0
    for i, f in enumerate(flags + [False] * min_gap):
        if f:
            if start is None:
                start = i
            gap, end = 0, i
        elif start is not None:
            gap += 1
            if gap >= min_gap:
                runs.append((start, end + 1))
                start = None
    return [(a, b) for a, b in runs if b - a >= min_len]


def find_slides(page, layout):
    pix = page.get_pixmap(dpi=DPI, colorspace=fitz.csGRAY)
    w, h, s = pix.width, pix.height, pix.samples
    scale = page.rect.width / w

    # min() over a bytes slice runs in C, which matters when this runs in the browser
    def rows(x0, x1, y0, y1):
        return [min(s[y * w + x0:y * w + x1]) < INK for y in range(y0, y1)]

    def cols(x0, x1, y0, y1):
        return [min(s[y0 * w + x:y1 * w:w]) < INK for x in range(x0, x1)]

    def trim(x0, y0, x1, y1):
        r, c = rows(x0, x1, y0, y1), cols(x0, x1, y0, y1)
        if True not in r:
            return None
        ys = [i for i, f in enumerate(r) if f]
        xs = [i for i, f in enumerate(c) if f]
        return (x0 + xs[0], y0 + ys[0], x0 + xs[-1] + 1, y0 + ys[-1] + 1)

    boxes = []
    if layout == "auto":
        # slides are separated by blank gutters; tiny runs are page numbers/headers
        for y0, y1 in ink_runs(rows(0, w, 0, h), max(2, h // 40), h // 8):
            for x0, x1 in ink_runs(cols(0, w, y0, y1), max(2, w // 40), w // 5):
                boxes.append(trim(x0, y0, x1, y1))
    else:
        n = int(layout)
        nc, nr = {2: (1, 2), 4: (2, 2)}[n] if h >= w else {2: (2, 1), 4: (2, 2)}[n]
        for r in range(nr):
            for c in range(nc):
                boxes.append(trim(c * w // nc, r * h // nr, (c + 1) * w // nc, (r + 1) * h // nr))

    pad = 1  # one low-res pixel, so thin slide borders aren't clipped
    return [fitz.Rect((x0 - pad) * scale, (y0 - pad) * scale, (x1 + pad) * scale, (y1 + pad) * scale)
            & page.rect for x0, y0, x1, y1 in filter(None, boxes)]


def order(rects, by):
    # a slide joins the current row (column) if it starts above that row's first slide's middle
    a, b = ("y0", "x0") if by == "row" else ("x0", "y0")
    mid = lambda r: (getattr(r, a) + (r.y1 if a == "y0" else r.x1)) / 2
    groups = []
    for r in sorted(rects, key=lambda r: getattr(r, a)):
        if groups and getattr(r, a) < mid(groups[-1][0]):
            groups[-1].append(r)
        else:
            groups.append([r])
    return [r for g in groups for r in sorted(g, key=lambda r: getattr(r, b))]


def convert(src_path, out_path, layout="auto", by="row", remove_text=(), auto=True):
    """Returns (pages, slides, watermark instances removed, names of the watermarks found)."""
    src = fitz.open(src_path)
    keys = detect_watermarks(src, layout) if auto else set()
    removed = remove_watermarks(src, keys, remove_text)
    names = sorted(k[1] for k in keys if k[0] == "text") + ["(image)"] * sum(k[0] == "image" for k in keys)
    src = fitz.open("pdf", src.tobytes())  # show_pdf_page can't read from an edited, unsaved doc
    out = fitz.open()
    for page in src:
        slides = order(find_slides(page, layout), by)
        if not slides:
            print(f"  page {page.number + 1}: nothing found, skipped", file=sys.stderr)
        for clip in slides:
            zoom = OUT_WIDTH / clip.width
            new = out.new_page(width=OUT_WIDTH, height=clip.height * zoom)
            new.show_pdf_page(new.rect, src, page.number, clip=clip)
    out.save(out_path, garbage=3, deflate=True)
    result = len(src), len(out), removed, names + list(remove_text)
    src.close(); out.close()
    return result


def main():
    ap = argparse.ArgumentParser(description="Split 2/4-slides-per-page PDFs into 1 slide per page.")
    ap.add_argument("input")
    ap.add_argument("-o", "--output", help="default: <input>_unstacked.pdf")
    ap.add_argument("--layout", choices=["auto", "2", "4"], default="auto",
                    help="slides per page; use 2 or 4 if auto splits wrongly")
    ap.add_argument("--order", choices=["row", "col"], default="row",
                    help="row: left-to-right then down (default); col: down then right")
    ap.add_argument("-r", "--remove-text", action="append", default=[], metavar="TEXT",
                    help="watermark text to delete, e.g. 'CamScanner'. Repeat for more.")
    ap.add_argument("--keep-watermarks", action="store_true",
                    help="don't auto-detect watermarks (only remove -r texts)")
    a = ap.parse_args()
    out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_unstacked.pdf"))
    pages, slides, removed, names = convert(a.input, out, a.layout, a.order, a.remove_text,
                                            not a.keep_watermarks)
    print(f"{pages} pages -> {slides} slides, {removed} watermark marks removed -> {out}")
    for n in names:
        print(f"  removed: {n}")


if __name__ == "__main__":
    main()
