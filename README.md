# SlideUnstack

Takes a PDF with 2 or 4 slides printed on each page (the "handout" layout) and gives you back a PDF with one slide per page. On the way it finds and removes watermarks, like a "Downloaded from ..." line, a diagonal "CONFIDENTIAL" stamp or a site logo, without being told what they say.

Slides stay as vector content, so text is still sharp and selectable. Each output page is 960 pt wide.

## Setup

```
pip install pymupdf
```

## Website

Live at https://dszae.is-a.dev/SlideUnstack/

It's one page, [index.html](index.html). It loads Python into the browser (Pyodide) and runs the same `slideunstack.py` as the command line, so PDFs never get uploaded anywhere. The first load takes a few seconds while the converter downloads.

To try it locally, serve the folder and open http://localhost:8000:

```
python -m http.server 8000
```

## How watermarks are found

A watermark is something that shows up on most pages, but fewer times per page than there are slides. A "Downloaded from NotesHub" line appears once per page. A course footer like "CS101 Computer Networks" that sits on every slide appears 4 times on a 4-up page, so it's kept. The same rule covers small repeated images, so a site logo goes and a logo printed on each slide stays. Numbers are ignored when comparing, so "Page 3 - NotesHub" and "Page 4 - NotesHub" count as the same mark.

Text is removed letter by letter, so a diagonal stamp lying across a slide comes off without touching the slide text under it. Where a watermark letter sits right on top of a slide letter, the watermark letter is left alone.

## Command line

```
python slideunstack.py lecture.pdf
```

That writes `lecture_unstacked.pdf` next to the input. It figures out the layout by looking for the blank gaps between slides.

If the automatic check misses a watermark, name it:

```
python slideunstack.py lecture.pdf -r "Scanned with CamScanner"
```

Options:

- `-o out.pdf` to choose the output file
- `--layout 2` or `--layout 4` if auto-detect splits a page wrongly (for example, a slide with a big empty area in the middle gets cut in two)
- `--order col` if your handout runs top-to-bottom first instead of left-to-right
- `-r TEXT` extra watermark text to remove; repeat it for more than one. Use the exact wording as it appears in the PDF
- `--keep-watermarks` to turn the automatic check off

PDF watermark annotations are always removed.

## Limits

- Scanned PDFs, where each page is one big picture, can't have watermarks removed: the watermark is part of the picture.
- Detection needs at least 2 pages. A watermark printed twice on every 2-up page (top and bottom) looks like slide content; name it with `-r`.
- With the automatic check off, a diagonal stamp across the slides can make auto layout cut wrongly. Give `--layout` in that case.
- Hidden parts of neighbouring slides are still inside the file, just outside the visible page. They don't show when viewing or printing.
- 3-per-page handouts (slides with note lines next to them) aren't handled; auto mode may treat the note lines as content.

## Test

```
python test_slideunstack.py
```

Builds fake 2-up and 4-up handouts with four kinds of watermark (a gutter line, a page-numbered footer, a diagonal stamp across the slides, a logo image) plus a footer and logo on every slide. Checks that 8 slides come out in order, every watermark is gone, and the per-slide footer and logo are still there.
