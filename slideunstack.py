"""SlideUnstack: turn 2-up / 4-up handout PDFs into one slide per page,
optionally removing watermark text first.

    python slideunstack.py notes.pdf
    python slideunstack.py notes.pdf -o out.pdf --layout 4 --remove-text "CamScanner"
"""
import argparse
import sys
from pathlib import Path

import pymupdf as fitz

DPI = 50          # low-res render, only used to find where the ink is
INK = 235         # gray value below this counts as content
OUT_WIDTH = 960   # output page width in points (slides are vector, so this is just zoom)


def remove_watermarks(page, texts):
    for annot in list(page.annots() or []):
        if annot.type[0] == fitz.PDF_ANNOT_WATERMARK:
            page.delete_annot(annot)
    hits = [r for t in texts for r in page.search_for(t)]
    for r in hits:
        page.add_redact_annot(r, fill=False)  # no white box, just delete the text
    if hits:
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                              graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    return len(hits)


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
    dark = lambda x, y: s[y * w + x] < INK
    scale = page.rect.width / w

    def rows(x0, x1, y0, y1):
        return [any(dark(x, y) for x in range(x0, x1)) for y in range(y0, y1)]

    def cols(x0, x1, y0, y1):
        return [any(dark(x, y) for y in range(y0, y1)) for x in range(x0, x1)]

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


def convert(src_path, out_path, layout="auto", by="row", remove_text=()):
    src = fitz.open(src_path)
    removed = sum(remove_watermarks(page, remove_text) for page in src)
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
    result = len(src), len(out), removed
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
    a = ap.parse_args()
    out = a.output or str(Path(a.input).with_name(Path(a.input).stem + "_unstacked.pdf"))
    pages, slides, removed = convert(a.input, out, a.layout, a.order, a.remove_text)
    print(f"{pages} pages -> {slides} slides, {removed} watermark hits removed -> {out}")


if __name__ == "__main__":
    main()
