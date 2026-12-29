"""Builds fake 2-up and 4-up handouts with watermarks, converts them, checks the result.
Run: python test_slideunstack.py"""
import tempfile
import sys
from pathlib import Path
from unittest import mock

import pymupdf as fitz

from slideunstack import convert, main

WM = "Downloaded from NotesHub"
FOOTER = "CS101 Computer Networks"  # on every slide: real content, must survive


def png(color, size=40):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, size, size), False)
    pix.set_rect(pix.irect, color)
    return pix.tobytes("png")


def make_handout(path, per_page, n_slides=8):
    slides = fitz.open()
    slide_logo = png((20, 90, 200))
    for i in range(1, n_slides + 1):
        p = slides.new_page(width=960, height=540)
        p.insert_text((80, 120), f"Slide {i}", fontsize=60)
        p.insert_text((80, 300), "some body text " * 3, fontsize=24)
        p.insert_text((80, 500), FOOTER, fontsize=18)
        p.insert_image(fitz.Rect(860, 20, 940, 100), stream=slide_logo)
    doc = fitz.open()
    W, H = 595, 842  # A4 portrait
    cells = ([fitz.Rect(60, 60, 535, 327), fitz.Rect(60, 450, 535, 717)] if per_page == 2 else
             [fitz.Rect(40, 80, 287, 219), fitz.Rect(308, 80, 555, 219),
              fitz.Rect(40, 400, 287, 539), fitz.Rect(308, 400, 555, 539)])
    wm_logo = png((230, 80, 40))
    for start in range(0, n_slides, per_page):
        page = doc.new_page(width=W, height=H)
        for k, cell in enumerate(cells):
            if start + k < n_slides:
                page.show_pdf_page(cell, slides, start + k)
                page.draw_rect(cell, color=(0, 0, 0), width=0.5)
        page.insert_text((200, 360), WM, fontsize=14, color=(0.6, 0.6, 0.6))      # in the gutter
        page.insert_text((200, 820), f"Page {page.number + 1} - NotesHub", fontsize=10)  # numbered footer
        # diagonal stamp lying across the slides
        page.insert_text((120, 700), "CONFIDENTIAL COPY", fontsize=40, color=(0.8, 0.8, 0.8),
                         morph=(fitz.Point(120, 700), fitz.Matrix(-30)))
        page.insert_image(fitz.Rect(20, 790, 60, 830), stream=wm_logo)           # logo watermark
    doc.save(path)
    doc.close()


def check(per_page, layout, auto=True, manual=()):
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d, "in.pdf"), Path(d, "out.pdf")
        make_handout(src, per_page)
        pages, slides, removed, names = convert(str(src), str(out), layout, remove_text=manual, auto=auto)
        doc = fitz.open(out)
        assert slides == 8, (per_page, layout, slides)
        for i, p in enumerate(doc, 1):
            t = p.get_text()
            assert f"Slide {i}" in t, (per_page, layout, i, t)
            assert FOOTER in t, (per_page, layout, i, "footer lost")
            if auto:
                for bad in ("NotesHub", "CONFIDENTIAL", "OPY"):
                    assert bad not in t, (per_page, layout, i, bad)
            # slide logo stays; it is the only image left once the watermark logo is gone
            assert len(p.get_image_info()) >= 1, (per_page, layout, i, "slide logo lost")
        if auto:
            assert "(image)" in names, names
            assert not any(FOOTER in n for n in names), names
        assert doc[0].rect.width == 960
        doc.close()
        print(f"ok  {per_page}-up layout={layout} auto={auto}: {pages} pages -> {slides} slides, "
              f"removed {removed}: {names}")


for per_page in (2, 4):
    for layout in ("auto", str(per_page)):
        check(per_page, layout)
check(4, "4", auto=False, manual=[WM])  # manual-only: stamp stays, so layout must be given

# watermark logo is really gone from the output, slide logo isn't
with tempfile.TemporaryDirectory() as d:
    make_handout(Path(d, "in.pdf"), 4)
    convert(str(Path(d, "in.pdf")), str(Path(d, "out.pdf")))
    pix = fitz.open(Path(d, "out.pdf"))[0].get_pixmap(dpi=72)
    px = pix.samples  # property copies the buffer on every access, so read it once
    reds = sum(1 for i in range(0, len(px), 3) if px[i] > 200 and px[i + 1] < 120)
    assert reds == 0, f"{reds} watermark-logo pixels left"
    print("ok  no watermark-logo pixels in output")


# --- a lecturer's watermark on every slide (tilted name text + faded logo), like IOE lecture notes ---
STAMP = "Dr. Rama Bastola, Thapathali Campus, IOE, TU"


def rgba_png(color, alpha, size=60):
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, size, size), True)
    pix.set_rect(pix.irect, (*color, alpha))
    return pix.tobytes("png")


def make_stamped_slides(n=6, faded=True):
    doc = fitz.open()
    faded_logo = rgba_png((120, 120, 120), 50)   # see-through grey logo
    pale_logo = png((215, 215, 215))             # pre-faded pale grey logo
    corner_logo, banner = png((230, 90, 30)), png((10, 60, 140))
    for i in range(1, n + 1):
        p = doc.new_page(width=960, height=540)
        p.insert_image(fitz.Rect(0, 0, 960, 70), stream=banner)                # template banner: keep
        p.insert_text((40, 50), f"Topic {i}: pixel, resolution", fontsize=30, color=(1, 1, 1))
        p.insert_image(fitz.Rect(880, 10, 940, 70), stream=corner_logo)        # college logo: keep
        for k, line in enumerate(["Pixel: smallest addressable point", "Resolution: width x height",
                                  "Frame buffer: memory for every pixel", "Aspect ratio: 16 : 9"]):
            p.insert_text((60, 150 + 60 * k), line, fontsize=24)
        logo = faded_logo if faded else pale_logo
        p.insert_image(fitz.Rect(330, 140, 530, 340), stream=logo)              # watermark logo over text
        for x, y in ((60, 120), (520, 260), (200, 480)):
            p.insert_text((x, y), STAMP, fontsize=22, color=(0.6, 0.6, 0.6),
                          morph=(fitz.Point(x, y), fitz.Matrix(-25)))
        p.insert_text((470, 100), STAMP, fontsize=20, color=(0.6, 0.6, 0.6), rotate=-90)
    return doc


def check_stamped(per_page, faded):
    with tempfile.TemporaryDirectory() as d:
        slides = make_stamped_slides(faded=faded)
        if per_page == 1:
            slides.save(Path(d, "in.pdf"))
        else:
            hand = fitz.open()
            cells = [fitz.Rect(40, 80, 287, 219), fitz.Rect(308, 80, 555, 219),
                     fitz.Rect(40, 400, 287, 539), fitz.Rect(308, 400, 555, 539)]
            for start in range(0, len(slides), 4):
                pg = hand.new_page(width=595, height=842)
                for k, c in enumerate(cells):
                    if start + k < len(slides):
                        pg.show_pdf_page(c, slides, start + k)
            hand.save(Path(d, "in.pdf")); hand.close()
        pages, n, removed, names = convert(str(Path(d, "in.pdf")), str(Path(d, "out.pdf")))
        out = fitz.open(Path(d, "out.pdf"))
        assert n == 6, n
        for i, p in enumerate(out, 1):
            t = p.get_text()
            assert "Bastola" not in t and "Thapathali" not in t, (per_page, i, t)
            assert f"Topic {i}" in t and "Frame buffer" in t and "Aspect ratio" in t, (per_page, i, t)
            # deleted images become 1x1 blanks; neighbouring slides' images sit outside the page
            real = [im for im in p.get_image_info() if im["width"] > 2 and fitz.Rect(im["bbox"]).intersects(p.rect)]
            assert len(real) == 2, (per_page, i, "banner + corner logo expected", len(real))
        out.close()
        print(f"ok  stamped slides {per_page}-up faded={faded}: {pages} pages -> {n} slides, removed {removed}: {names}")


check_stamped(1, faded=True)
check_stamped(4, faded=False)


# --- command line ---
def run_cli(*args):
    """The exit code or message main() stops with, None when it finishes."""
    with mock.patch.object(sys, "argv", ["slideunstack.py", *map(str, args)]):
        try:
            main()
        except SystemExit as stop:
            return stop.code


with tempfile.TemporaryDirectory() as d:
    src = Path(d, "in.pdf")
    make_handout(src, 4)
    before = src.read_bytes()
    assert run_cli(src, "-o", src) == 2
    assert src.read_bytes() == before, "the original was overwritten"
    print("ok  the input file is never overwritten")

with tempfile.TemporaryDirectory() as d:
    image, text, locked = Path(d, "a.png"), Path(d, "b.pdf"), Path(d, "c.pdf")
    image.write_bytes(png((0, 0, 0)))
    text.write_text("not a pdf")
    doc = fitz.open(); doc.new_page()
    doc.save(locked, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="test", owner_pw="test"); doc.close()
    for path, words in ((Path(d, "none.pdf"), "none.pdf"), (image, "not a PDF"), (text, ""), (locked, "password")):
        message = run_cli(path)
        assert str(message).startswith("error: ") and words in message, (path.name, message)
    print("ok  unreadable input gives a short error")

with tempfile.TemporaryDirectory() as d:
    doc = fitz.open(); doc.new_page(width=595, height=842); doc.save(Path(d, "blank.pdf")); doc.close()
    assert "no slides found" in str(run_cli(Path(d, "blank.pdf")))
    print("ok  a blank PDF is explained")

with tempfile.TemporaryDirectory() as d:
    make_handout(Path(d, "in.pdf"), 4)
    _, _, removed, names = convert(str(Path(d, "in.pdf")), str(Path(d, "out.pdf")), "4", remove_text=["", " "], auto=False)
    assert (removed, names) == (0, []), (removed, names)
    print("ok  empty text to remove is ignored")
