# SlideUnstack

Takes a PDF with 2 or 4 slides printed on each page (the "handout" layout) and gives you back a PDF with one slide per page. It can also delete watermark text like "Downloaded from ..." or "Scanned with CamScanner" before splitting.

Slides stay as vector content, so text is still sharp and selectable. Each output page is 960 pt wide.

## Setup

```
pip install pymupdf
```

## Website

Live at https://dszae.github.io/SlideUnstack/

It's one page, [index.html](index.html). It loads Python into the browser (Pyodide) and runs the same `slideunstack.py` as the command line, so PDFs never get uploaded anywhere. The first load takes a few seconds while the converter downloads.

To try it locally, serve the folder and open http://localhost:8000:

```
python -m http.server 8000
```

## Command line

```
python slideunstack.py lecture.pdf
```

That writes `lecture_unstacked.pdf` next to the input. It figures out the layout by looking for the blank gaps between slides.

With a watermark:

```
python slideunstack.py lecture.pdf -r "Downloaded from NotesHub" -r "CamScanner"
```

Options:

- `-o out.pdf` to choose the output file
- `--layout 2` or `--layout 4` if auto-detect splits a page wrongly (for example, a slide with a big empty area in the middle gets cut in two)
- `--order col` if your handout runs top-to-bottom first instead of left-to-right
- `-r TEXT` watermark text to remove; repeat it for more than one. Use the exact wording as it appears in the PDF

PDF watermark annotations are always removed, with or without `-r`.

## Limits

- `-r` only removes real text. If the PDF is a scan (each page is one picture), or the watermark is a logo image, it won't be removed.
- Hidden parts of neighbouring slides are still inside the file, just outside the visible page. They don't show when viewing or printing.
- 3-per-page handouts (slides with note lines next to them) aren't handled; auto mode may treat the note lines as content.

## Test

```
python test_slideunstack.py
```

Builds fake 2-up and 4-up handouts with a watermark, converts them, and checks there are 8 slides in the right order with the watermark gone.
