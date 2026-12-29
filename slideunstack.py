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
    """[(text, [char bboxes], looks_stamped, [char origins])] for every text line on the page.
    looks_stamped: tilted or see-through, which slide text almost never is on every slide."""
    out = []
    for b in page.get_text("rawdict")["blocks"]:
        for line in b.get("lines", []):
            chars = [c for span in line["spans"] for c in span["chars"]]
            tilted = abs(line["dir"][1]) > 0.05
            faded = any(span.get("alpha", 255) < 230 for span in line["spans"])
            out.append(("".join(c["c"] for c in chars), [c["bbox"] for c in chars], tilted or faded,
                        [c["origin"] for c in chars]))
    return out


def faint_image(doc, xref, cache):
    """True for a washed-out image (see-through, or pale and grey), like a logo watermark."""
    if xref not in cache:
        try:
            info = doc.extract_image(xref)
            pix = fitz.Pixmap(doc, xref)
            if pix.n - pix.alpha < 3:
                pix = fitz.Pixmap(fitz.csRGB, pix)
            px, step = pix.samples, pix.n * max(1, pix.width * pix.height // 4000)  # ~4000 samples
            rgb = [px[i:i + 3] for i in range(0, len(px) - 2, step)]
            light = sum(sum(p) / 3 for p in rgb) / len(rgb)
            grey = sum(max(p) - min(p) for p in rgb) / len(rgb) < 40
            alpha = 255
            if info.get("smask"):
                m = fitz.Pixmap(doc, info["smask"]).samples
                alpha = sum(m[::max(1, len(m) // 4000)]) / len(m[::max(1, len(m) // 4000)])
            cache[xref] = alpha < 150 or (light > 170 and grey)
        except Exception:  # odd image formats: treat as normal content
            cache[xref] = False
    return cache[xref]


def watermark_marks(page, cache):
    """({key: [instances]}, {keys that look stamped on}) for every text line and small image.
    A text instance is its char bboxes."""
    marks, stamped = {}, set()
    lines = page_lines(page)
    for text, boxes, odd, _ in lines:
        if len(text.strip()) >= 3:
            key = ("text", re.sub(r"\d+", "#", text.strip()))  # "Page 3" and "Page 4" are the same mark
            marks.setdefault(key, []).append(boxes)
            if odd:
                stamped.add(key)
    centres = [fitz.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
               for text, boxes, odd, _ in lines if not odd for b in boxes]
    # Text turned into outlines (Microsoft Print to PDF does this to WordArt-style watermarks):
    # a filled shape made of many curves, light grey or see-through
    for dr in page.get_drawings():
        fill, r = dr.get("fill"), dr["rect"]
        if fill and len(dr["items"]) >= 60:
            pale = 0.6 <= min(fill) and max(fill) <= 0.95 and max(fill) - min(fill) <= 0.03  # true grey, not white
            if pale or (dr.get("fill_opacity") or 1) < 0.9:
                key = ("path", len(dr["items"]), round(r.width), round(r.height))
                marks.setdefault(key, []).append(r)
                stamped.add(key)
    area = page.rect.width * page.rect.height
    for im in page.get_image_info(xrefs=True, hashes=True):
        r = fitz.Rect(im["bbox"])
        if im["xref"] and r.get_area() < 0.25 * area:  # big images are scans/slides
            key = ("image", im["digest"])  # by content: some exporters store a copy per page
            marks.setdefault(key, []).append(r)
            # a faded logo lying on top of slide text
            if sum(r.contains(c) for c in centres) >= 5 and faint_image(page.parent, im["xref"], cache):
                stamped.add(key)
    return marks, stamped


def _spot(inst):
    """Where a mark instance sits on the page, to within 4 points."""
    x, y = (inst[0][0], inst[0][1]) if isinstance(inst, list) else (inst.x0, inst.y0)
    return round(x / 4), round(y / 4)


def detect_watermarks(doc, layout, before=None):
    """Marks that repeat on most pages and either
    - show up once per page, in the same spot, on pages holding 2+ slides (a "Downloaded from..."
      line or print date; a footer or logo on each slide shows up 2-4 times a page), or
    - look stamped on: tilted or see-through text, or a faded logo over the slide text.
      These are watermarks even when the lecturer put one on every slide.
    Slides per page come from the marks themselves: whatever repeats most on a page is per-slide."""
    if len(doc) < 2:
        return set()
    counts, stamped_on, cache = [], {}, {}  # cache: xref -> faint?, for this document only
    spots = {}  # key -> {position: pages it's at}
    for page in doc:
        marks, stamped = watermark_marks(page, cache)
        counts.append({k: len(v) for k, v in marks.items()})
        for k, inst in marks.items():
            for pos in {_spot(i) for i in inst}:
                spots.setdefault(k, {})
                spots[k][pos] = spots[k].get(pos, 0) + 1
        for k in stamped:
            stamped_on[k] = stamped_on.get(k, 0) + 1
    pages_with = {}
    for c in counts:
        for k in c:
            pages_with[k] = pages_with.get(k, 0) + 1
    frequent = {k for k, n in pages_with.items() if n >= max(2, 0.6 * len(doc))}
    median = lambda xs: sorted(xs)[len(xs) // 2]
    if layout != "auto":
        slides = int(layout)
    else:
        # two estimates of slides per page, take the larger:
        # how often ordinary (not stamped-looking) content repeats on a page...
        plain = {k for k in frequent if stamped_on.get(k, 0) * 2 < pages_with[k]}
        by_text = median([max([c[k] for k in plain if k in c], default=1) for c in counts])
        # ...and how many slide boxes the page has. A stamp across two slides can merge or split
        # boxes, so snap to the layouts that exist: 1, 2 or 4.
        boxes = median([len(b) for b in before] if before else [len(find_slides(p, "auto")) for p in doc])
        slides = max(by_text, 1 if boxes <= 1 else 2 if boxes <= 3 else 4)
    # A "Downloaded from..." line or a print date sits in the same spot on every page. A section
    # title repeated over several slides lands in different slide positions, so it's kept.
    same_spot = lambda k: max(spots[k].values()) >= 0.8 * pages_with[k]
    return {k for k in frequent
            if median([c[k] for c in counts if k in c]) == 1 < slides and same_spot(k)
            or stamped_on.get(k, 0) * 2 >= pages_with[k]}


def remove_watermarks(doc, keys, texts):
    """Delete the detected marks plus any exact texts given. Returns how many instances went."""
    removed = 0
    digests = {k[1] for k in keys if k[0] == "image"}
    # Print to PDF flattens a see-through logo onto whatever is behind it, so on a coloured slide
    # the same logo becomes a different image. Same pixel size and same size on the page = same logo.
    sig = lambda im: (im["width"], im["height"], round(fitz.Rect(im["bbox"]).width), round(fitz.Rect(im["bbox"]).height))
    infos = [page.get_image_info(xrefs=True, hashes=True) for page in doc]
    sigs = {sig(im) for info in infos for im in info if im["digest"] in digests}
    gone = set()
    for page, info in zip(doc, infos):
        for im in info:
            if (im["digest"] in digests or sig(im) in sigs) and im["xref"] and im["xref"] not in gone:
                page.delete_image(im["xref"])  # blanks that image object everywhere it's used
                gone.add(im["xref"])
                removed += 1
    shapes = {k for k in keys if k[0] == "path"}
    for page in doc:
        if shapes:
            rects = [r for k, inst in watermark_marks(page, {})[0].items() if k in shapes for r in inst]
            if rects and drop_shapes(page, rects):
                removed += len(rects)
        for annot in list(page.annots() or []):
            if annot.type[0] == fitz.PDF_ANNOT_WATERMARK:
                page.delete_annot(annot)
                removed += 1
        stamped_texts = [k for k in keys if k[0] == "text" and len(k[1]) >= 8]
        wm, n = [], 0  # (bbox, origin) of watermark glyphs on this page, number of watermark instances
        lines = page_lines(page)
        for text, boxes, odd, origins in lines:
            t = text.strip()
            if (("text", re.sub(r"\d+", "#", t)) in keys and len(t) >= 3
                    # PDFs often split a tilted stamp into fragments ("Rama", ", Thap"): take those too
                    or odd and t and any(t in k[1] for k in stamped_texts)):
                wm += zip(boxes, origins); n += 1
            for t in texts:
                for m in re.finditer(re.escape(t), text):
                    wm += zip(boxes[m.start():m.end()], origins[m.start():m.end()]); n += 1
        if wm and not drop_glyphs(page, [o for _, o in wm]):
            redact_glyphs(page, [b for b, _ in wm], lines)
        removed += n
    return removed


def _filter_page(page, decide, cull=None):
    """Run MuPDF's per-glyph content filter over the page and its nested forms.
    decide(stream_no, glyph_no, point) -> True deletes the glyph. point is in the stream's own
    space (forms report positions relative to themselves). Returns [[points] per stream].
    decide=None is a dry run that changes nothing. cull(bbox, kind) -> True drops a shape/image;
    bbox is in PDF space for the page's own content."""
    from pymupdf import mupdf
    streams, keep = [], []

    def make_opts(stream_no):
        class Opts(mupdf.PdfSanitizeFilterOptions2):
            def __init__(self):
                super().__init__()
                self.use_virtual_text_filter()
                if cull:
                    self.use_virtual_culler()

            def culler(self, ctx, bbox, kind, *rest):
                return int(bool(cull(mupdf.FzRect(bbox), kind)))

            def text_filter(self, ctx, ucsbuf, ucslen, trm, ctm, bbox, *rest):
                t, c = mupdf.FzMatrix(trm), mupdf.FzMatrix(ctm)
                pt = (t.e * c.a + t.f * c.c + c.e, t.e * c.b + t.f * c.d + c.f)
                pts = streams[stream_no]
                pts.append(pt)
                return int(bool(decide and decide(stream_no, len(pts) - 1, pt)))
        o = Opts()
        keep.append(o)  # MuPDF holds a raw pointer; keep the Python object alive
        return o

    class Factory(mupdf.PdfFilterFactory2):
        def __init__(self):
            super().__init__()
            self.use_virtual_filter()

        def filter(self, ctx, doc, chain, struct_parents, transform, options):
            streams.append([])
            return mupdf.ll_pdf_new_sanitize_filter(doc, chain, struct_parents, transform, options,
                                                    make_opts(len(streams) - 1).internal())

    filt = mupdf.PdfFilterOptions()
    filt.recurse = 1
    filt.no_update = int(decide is None and cull is None)
    factory = Factory()
    filt.add_factory(factory.internal())
    pdf_page = fitz._as_pdf_page(page)
    mupdf.pdf_filter_page_contents(pdf_page.doc(), pdf_page, filt)
    return streams


def _pieces(drawing):
    """How many subpaths a get_drawings() path has: MuPDF's culler is called once per subpath."""
    n, last = 0, None
    for it in drawing["items"]:
        if it[0] in ("re", "qu"):
            n, last = n + 1, None
            continue
        if last is None or abs(it[1].x - last.x) + abs(it[1].y - last.y) > 0.01:
            n += 1
        last = it[-1]
    return n


def _union(rects):
    u = fitz.Rect(rects[0])
    for r in rects[1:]:
        u |= r
    return u


def drop_shapes(page, rects):
    """Delete the filled shapes whose bounding box is one of these page rects.
    The culler sees subpaths, not whole shapes, so subpath calls are grouped back into the shapes
    get_drawings() lists (same order), checking each group covers its shape's box. If any group
    doesn't line up, nothing is deleted and False is returned."""
    try:
        from pymupdf import mupdf
        fill_kinds = (mupdf.FZ_CULL_PATH_FILL, mupdf.FZ_CULL_PATH_FILL_STROKE)
        to_pdf = ~page.transformation_matrix
        shapes = [d for d in page.get_drawings() if "f" in d["type"]]
        calls = []
        _filter_page(page, None, lambda b, k: k in fill_kinds and calls.append(fitz.Rect(b.x0, b.y0, b.x1, b.y1)))
        near = lambda a, b, tol: max(abs(x - y) for x, y in zip(a, b)) <= tol
        doomed, i = set(), 0
        for d in shapes:
            box, n = d["rect"] * to_pdf, _pieces(d)
            # the subpath count can be off by one (degenerate pieces), and MuPDF sometimes reports
            # a fill get_drawings() leaves out: skip up to 2 such calls (they're never deleted)
            found = next(((skip, m) for skip in (0, 1, 2) for m in (n, n + 1, n - 1)
                          if m > 0 and i + skip + m <= len(calls)
                          and near(_union(calls[i + skip:i + skip + m]), box, 1.5)), None)
            if not found:
                return False
            skip, m = found
            i += skip
            if any(near(d["rect"], r, 0.5) for r in rects):
                doomed.update(range(i, i + m))
            i += m
        if len(calls) - i > 2:
            return False
        seen = [0]

        def cull(b, kind):
            if kind not in fill_kinds:
                return False
            seen[0] += 1
            return seen[0] - 1 in doomed
        _filter_page(page, lambda *a: False, cull)
        return True
    except Exception:
        return False


def _affine(src, dst):
    """Affine map fitted through 3 point pairs, or None if they're collinear."""
    (x1, y1), (x2, y2), (x3, y3) = src
    det = x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2)
    if abs(det) < 1e-6:
        return None

    def solve(v1, v2, v3):  # a*x + b*y + c = v through the 3 points (Cramer's rule)
        a = (v1 * (y2 - y3) + v2 * (y3 - y1) + v3 * (y1 - y2)) / det
        b = (x1 * (v2 - v3) + x2 * (v3 - v1) + x3 * (v1 - v2)) / det
        c = (x1 * (y2 * v3 - y3 * v2) + x2 * (y3 * v1 - y1 * v3) + x3 * (y1 * v2 - y2 * v1)) / det
        return a, b, c
    (a, b, c), (d, e, f) = solve(*(p[0] for p in dst)), solve(*(p[1] for p in dst))
    return lambda x, y: (a * x + b * y + c, d * x + e * y + f)


def drop_glyphs(page, origins):
    """Delete exactly the glyphs that start at these page points, so slide text overlapping a
    watermark is never touched. False if it can't be done safely (caller falls back)."""
    try:
        streams = _filter_page(page, None)
        trace = [fitz.Point(ch[2]) for span in page.get_texttrace() for ch in span["chars"]]
        if sum(map(len, streams)) != len(trace):
            return False
        # The page's own stream reports true positions: find its glyphs in the trace, in order.
        # The rest of the trace is the nested forms (slides), stream after stream.
        to_page = page.transformation_matrix
        own, i = set(), 0
        for x, y in streams[0]:
            p = fitz.Point(x, y) * to_page
            while i < len(trace) and abs(trace[i].x - p.x) + abs(trace[i].y - p.y) > .5:
                i += 1
            if i == len(trace):
                return False
            own.add(i); i += 1
        rest = iter(j for j in range(len(trace)) if j not in own)
        where = {}  # (stream, glyph) -> trace index
        for g, j in enumerate(sorted(own)):
            where[(0, g)] = j
        for s_no, pts in enumerate(streams[1:], 1):
            idx = [next(rest) for _ in pts]
            # sanity check: one affine map must take this form's points onto the trace points
            if len(pts) >= 3:
                far = max(range(len(pts)), key=lambda k: abs(pts[k][0] - pts[0][0]) + abs(pts[k][1] - pts[0][1]))
                off = max(range(len(pts)), key=lambda k: abs((pts[far][0] - pts[0][0]) * (pts[k][1] - pts[0][1])
                                                           - (pts[far][1] - pts[0][1]) * (pts[k][0] - pts[0][0])))
                f = _affine([pts[0], pts[far], pts[off]], [trace[idx[0]], trace[idx[far]], trace[idx[off]]])
                if f and any(abs(f(*pt)[0] - trace[j].x) + abs(f(*pt)[1] - trace[j].y) > 1
                             for pt, j in zip(pts, idx)):
                    return False
            for g, j in enumerate(idx):
                where[(s_no, g)] = j
        grid = {}
        for x, y in origins:
            grid.setdefault((round(x), round(y)), []).append((x, y))

        def is_wm(j):
            p = trace[j]
            return any(abs(p.x - x) < .5 and abs(p.y - y) < .5
                       for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                       for x, y in grid.get((round(p.x) + dx, round(p.y) + dy), ()))
        doomed = {k for k, j in where.items() if is_wm(j)}
        _filter_page(page, lambda s_no, g, pt: (s_no, g) in doomed)
        return True
    except Exception:
        return False


def redact_glyphs(page, boxes, lines):
    """Fallback: redact a tiny box at each glyph's centre, skipping points that sit on real text
    (a stray watermark letter is better than a missing slide letter)."""
    wm = set(map(tuple, boxes))
    # MuPDF's glyph boxes run a bit bigger than these, so pad them before checking overlap
    others = [fitz.Rect(b) + (-2, -2, 2, 2) for _, bs, _, _ in lines for b in bs if tuple(b) not in wm]
    for b in wm:
        c = fitz.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        if not any(o.contains(c) for o in others):
            page.add_redact_annot(fitz.Rect(c.x - .3, c.y - .3, c.x + .3, c.y + .3), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)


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
        for y0, y1 in ink_runs(rows(0, w, 0, h), max(2, h // 40), h // 16):
            for x0, x1 in ink_runs(cols(0, w, y0, y1), max(2, w // 40), w // 5):
                boxes.append(trim(x0, y0, x1, y1))
    else:
        n = int(layout)
        nc, nr = {2: (1, 2), 4: (2, 2)}[n] if h >= w else {2: (2, 1), 4: (2, 2)}[n]
        for r in range(nr):
            for c in range(nc):
                boxes.append(trim(c * w // nc, r * h // nr, (c + 1) * w // nc, (r + 1) * h // nr))

    if layout == "auto" and w > h:
        # Landscape: either a handout (e.g. Print to PDF puts 4 slides on a landscape sheet) or one
        # slide. Only believe the gaps if they give a tidy grid of slide-shaped boxes of similar size;
        # otherwise a single slide with gaps in its content would get cut up.
        good = [b for b in boxes if b]
        areas = sorted((b[2] - b[0]) * (b[3] - b[1]) for b in good)
        tidy = len(good) >= 2 and all(
            0.6 < a / areas[len(areas) // 2] < 1.67 and 1.1 < (b[2] - b[0]) / (b[3] - b[1]) < 2.1
            for a, b in zip([(b[2] - b[0]) * (b[3] - b[1]) for b in good], good))
        if not tidy:
            return [page.rect]

    pad = 1  # one low-res pixel, so thin slide borders aren't clipped
    return [fitz.Rect((x0 - pad) * scale, (y0 - pad) * scale, (x1 + pad) * scale, (y1 + pad) * scale)
            & page.rect for x0, y0, x1, y1 in filter(None, boxes)]


def merge_boxes(after, before):
    """Slide boxes found after watermark removal, each grown to its matching box from before.
    On a borderless slide the watermark often covered the slide edge to edge, so the earlier box
    shows the full slide while the later one may miss a corner logo past a wide empty gap.
    Only used when both passes found the same number of slides and nothing ends up overlapping."""
    if len(after) != len(before):
        return after
    grown = []
    for a in after:
        b = max(before, key=lambda r: (a & r).get_area())
        grown.append(a | b if (a & b).get_area() > 0.5 * a.get_area() else a)
    clash = any((grown[i] & grown[j]).get_area() > 1 for i in range(len(grown)) for j in range(i))
    return after if clash else grown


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
    remove_text = [t for t in remove_text if t.strip()]
    src = fitz.open(src_path)
    if not src.is_pdf:
        raise ValueError(f"{src_path} is not a PDF")
    if src.needs_pass:
        raise ValueError(f"{src_path} is password-protected; save a copy without the password first")
    before = [find_slides(page, layout) for page in src]  # with watermarks still on
    keys = detect_watermarks(src, layout, before) if auto else set()
    removed = remove_watermarks(src, keys, remove_text)
    names = (sorted(k[1] for k in keys if k[0] == "text") + ["(image)"] * sum(k[0] == "image" for k in keys)
             + ["(outlined text)"] * any(k[0] == "path" for k in keys))
    src = fitz.open("pdf", src.tobytes())  # show_pdf_page can't read from an edited, unsaved doc
    out = fitz.open()
    for page in src:
        slides = order(merge_boxes(find_slides(page, layout), before[page.number]), by)
        if not slides:
            print(f"  page {page.number + 1}: nothing found, skipped", file=sys.stderr)
        for clip in slides:
            zoom = OUT_WIDTH / clip.width
            new = out.new_page(width=OUT_WIDTH, height=clip.height * zoom)
            new.show_pdf_page(new.rect, src, page.number, clip=clip)
    if not len(out):
        raise ValueError("no slides found; every page looks blank")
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
    if Path(out).resolve() == Path(a.input).resolve():
        ap.error("the output is the input file; choose another name to keep the original")
    try:
        pages, slides, removed, names = convert(a.input, out, a.layout, a.order, a.remove_text,
                                                not a.keep_watermarks)
    except (ValueError, RuntimeError) as e:  # PyMuPDF's own errors are RuntimeErrors
        sys.exit(f"error: {e}")
    print(f"{pages} pages -> {slides} slides, {removed} watermark marks removed -> {out}")
    for n in names:
        print(f"  removed: {n}")


if __name__ == "__main__":
    main()
