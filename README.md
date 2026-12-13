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

Something that shows up on most pages counts as a watermark if either:

- it appears exactly once per page, in the same spot, on pages holding 2 or more slides. A "Downloaded from NotesHub" line or a print date does that. A course footer or college logo on every slide appears 2-4 times a page, and a section title repeated over a few slides lands in different spots, so both are kept.
- it looks stamped on: text that's tilted or see-through, a faded grey logo lying over the slide text, or text that the PDF printer turned into grey outline shapes. That catches a lecturer's name written diagonally across every slide with a faint college logo behind it, even though it's on every slide. Upright text, coloured logos and title banners stay.

Microsoft Print to PDF does two awkward things to watermarks, and both are handled. It turns WordArt-style stamp text into filled outline shapes (no text at all), and it flattens a see-through logo onto whatever is behind it, so on a blue title slide the logo becomes a different image. Outline shapes are removed one by one through MuPDF's content filter. A flattened logo is matched to the detected one by pixel size and size on the page.

Images are compared by content, so a logo still counts as one mark when the PDF stores a separate copy per page. Numbers are ignored when comparing text, so "Page 3 - NotesHub" and "Page 4 - NotesHub" count as the same mark.

Text is removed letter by letter, using MuPDF's content filter on the exact letters found, so a stamp lying across bullet points comes off without touching the bullets.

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
- Slides without a border on a white background are found by their content, so a slide that's mostly empty can come out cropped tighter than the original slide.
- Rotated text that is part of a slide (a chart's axis label, say) would only be removed if it matched the watermark's text, but it's worth a quick look through the output.
- A watermark that's part of a photo's pixels (a screenshot taken of a slide that already had the stamp) stays. That would need image editing.
- In auto mode a landscape page is split only if the gaps give a tidy grid of slide-shaped boxes; otherwise it's taken as one slide.

## Test

```
python test_slideunstack.py
```

Builds fake 2-up and 4-up handouts with four kinds of watermark (a gutter line, a page-numbered footer, a diagonal stamp across the slides, a logo image) plus a footer and logo on every slide. Checks that 8 slides come out in order, every watermark is gone, and the per-slide footer and logo are still there.

It also builds slides stamped the way some lecturers do it: a name and college written at an angle several times on every slide, one of them vertical, plus a faded logo over the bullets, next to a real banner and college logo. Run as single slides and as a 4-up handout, the stamp and faded logo must go and the title, bullets, banner and logo must stay.
