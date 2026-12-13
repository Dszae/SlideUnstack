"""SlideUnstack website. Run: streamlit run app.py"""
import tempfile
from pathlib import Path

import streamlit as st

from slideunstack import convert

st.set_page_config(page_title="SlideUnstack", page_icon=":material/splitscreen:")
st.title("SlideUnstack")
st.write("Upload a PDF with 2 or 4 slides on each page. You'll get back one slide per page.")

pdf = st.file_uploader("PDF file", type="pdf")
layout = st.radio("Slides per page", ["auto", "2", "4"], horizontal=True,
                  help="Leave on auto. Pick 2 or 4 if a slide gets cut in half.")
order = st.radio("Reading order", ["row", "col"], horizontal=True,
                 format_func={"row": "Left to right, then down", "col": "Top to bottom, then right"}.get)
watermark = st.text_area("Watermark text to remove (one per line, optional)",
                         placeholder="Downloaded from NotesHub\nScanned with CamScanner")

if pdf and st.button("Convert", type="primary"):
    with tempfile.TemporaryDirectory() as d, st.spinner("Converting..."):
        src, out = Path(d, "in.pdf"), Path(d, "out.pdf")
        src.write_bytes(pdf.getvalue())
        try:
            pages, slides, removed = convert(str(src), str(out), layout, order,
                                             [w.strip() for w in watermark.splitlines() if w.strip()])
        except Exception as e:  # bad/encrypted PDF: show it instead of a stack trace
            st.error(f"Couldn't read this PDF: {e}")
            st.stop()
        result = out.read_bytes()
    st.success(f"{pages} pages became {slides} slides. Removed {removed} watermark hits.")
    if watermark.strip() and not removed:
        st.warning("No watermark text was found. Check the spelling, or the watermark may be an image.")
    st.download_button("Download PDF", result, Path(pdf.name).stem + "_unstacked.pdf",
                       "application/pdf", type="primary")
