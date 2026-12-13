"""Builds fake 2-up and 4-up handouts with a watermark, converts them, checks the result.
Run: python test_slideunstack.py"""
import tempfile
from pathlib import Path

import pymupdf as fitz

from slideunstack import convert

WM = "Downloaded from NotesHub"


def make_handout(path, per_page, n_slides=8):
    slides = fitz.open()
    for i in range(1, n_slides + 1):
        p = slides.new_page(width=960, height=540)
        p.insert_text((80, 120), f"Slide {i}", fontsize=60)
        p.insert_text((80, 300), "some body text " * 3, fontsize=24)
    doc = fitz.open()
    W, H = 595, 842  # A4 portrait
    cells = ([fitz.Rect(60, 60, 535, 327), fitz.Rect(60, 450, 535, 717)] if per_page == 2 else
             [fitz.Rect(40, 80, 287, 219), fitz.Rect(308, 80, 555, 219),
              fitz.Rect(40, 400, 287, 539), fitz.Rect(308, 400, 555, 539)])
    for start in range(0, n_slides, per_page):
        page = doc.new_page(width=W, height=H)
        for k, cell in enumerate(cells):
            if start + k < n_slides:
                page.show_pdf_page(cell, slides, start + k)
                page.draw_rect(cell, color=(0, 0, 0), width=0.5)
        page.insert_text((200, 360), WM, fontsize=14, color=(0.6, 0.6, 0.6))  # sits in the gutter
        page.insert_text((200, 820), WM, fontsize=10)                          # footer
    doc.save(path)
    doc.close()


def check(per_page, layout):
    with tempfile.TemporaryDirectory() as d:
        src, out = Path(d, "in.pdf"), Path(d, "out.pdf")
        make_handout(src, per_page)
        pages, slides, removed = convert(str(src), str(out), layout, remove_text=[WM])
        doc = fitz.open(out)
        texts = [p.get_text() for p in doc]
        assert slides == 8, (per_page, layout, slides)
        for i, t in enumerate(texts, 1):
            assert f"Slide {i}" in t, (per_page, layout, i, t)
            assert "NotesHub" not in t, (per_page, layout, i)
        assert removed == 2 * pages
        assert doc[0].rect.width == 960
        doc.close()
        print(f"ok  {per_page}-up, layout={layout}: {pages} pages -> {slides} slides")


for per_page in (2, 4):
    for layout in ("auto", str(per_page)):
        check(per_page, layout)
