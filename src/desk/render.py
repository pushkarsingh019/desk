"""Server-side rendering for the sheet kinds a browser cannot show directly.

Markdown becomes a self-contained HTML document. So does the failure case: a
file whose extension is allowed but whose content is unreadable renders as a
visible error *on that sheet*, rather than breaking the desk.

A PDF becomes pictures of its pages, one PNG each, and the text on them. The
browser's own PDF viewer would show it, but only in an iframe the desk cannot
see into, so a PDF shown that way could take no comment. Rendered here it has
a natural box, in the PDF's own points, that a rectangle can be a fraction of,
and words that can be selected.
"""

from __future__ import annotations

import html as html_escape
import re
import struct
import threading
import zlib
from contextlib import contextmanager
from math import ceil

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c
from markdown_it import MarkdownIt
from mdit_py_plugins.anchors import anchors_plugin
from mdit_py_plugins.dollarmath import dollarmath_plugin
from mdit_py_plugins.footnote import footnote_plugin

_PAGE = """<!doctype html>
<html><head><meta charset="utf-8">
<style>
:root {{ color-scheme: light; }}
body {{
  max-width: 46rem; margin: 0 auto; padding: 18px 20px;
  font: 14px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
  color: #1c1c1e; background: #fff; overflow-wrap: break-word;
}}
h1, h2, h3, h4 {{ line-height: 1.25; margin: 1.2em 0 .5em; }}
h1 {{ font-size: 1.6em; }} h2 {{ font-size: 1.3em; }} h3 {{ font-size: 1.1em; }}
p, ul, ol, blockquote, table {{ margin: 0 0 1em; }}
li > ul, li > ol {{ margin: 0; }}
li.task-list-item {{ list-style: none; }}
img {{ max-width: 100%; }}
pre, code, .math {{ font: 12px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace; }}
pre, code {{ background: #f4f4f6; border-radius: 6px; }}
code {{ padding: 1px 5px; }}
pre {{ padding: 12px 14px; overflow-x: auto; }}
pre code {{ padding: 0; background: none; }}
div.math {{ margin: 0 0 1em; white-space: pre-wrap; }}
blockquote, .markdown-alert {{ margin-left: 0; padding-left: 14px; border-left: 3px solid #d0d0d4; color: #6a6a70; }}
table {{ display: block; overflow-x: auto; border-collapse: collapse; }}
table th, table td {{ border: 1px solid #d8d8dc; padding: 5px 10px; text-align: left; }}
.desk-unreadable {{
  font: 13px/1.5 ui-monospace, SFMono-Regular, Menlo, monospace;
  color: #b3261e; background: #fdecea; border: 1px solid #f3b8b2;
  border-radius: 8px; padding: 14px 16px;
}}
</style></head>
<body class="{kind}">{body}</body></html>
"""


def _markdown() -> MarkdownIt:
    """Markdown the way agents write it, which is GitHub's: tables, task
    lists, a list straight after its paragraph, nesting by two spaces. Math is
    left as the TeX it was written in, so that nothing takes its `*` and `_`
    for emphasis."""
    md = MarkdownIt("commonmark", {"tasklists": True, "alerts": True})
    md.enable(["table", "strikethrough"])
    md.use(footnote_plugin)
    md.use(anchors_plugin, max_level=6)
    # It takes the figures of a report that carries its own, which are SVG as
    # often as not, for something unsafe. The page is behind a fence already.
    md.validateLink = lambda url: True
    md.use(dollarmath_plugin, allow_space=False, allow_digits=False)

    def link_open(self, tokens, i, options, env):
        # A link followed inside the frame would replace the sheet it is on.
        if not str(tokens[i].attrGet("href") or "").startswith("#"):
            tokens[i].attrSet("target", "_blank")
        return self.renderToken(tokens, i, options, env)

    md.add_render_rule("link_open", link_open)
    return md


_MARKDOWN = _markdown()


def markdown_to_page(data: bytes) -> bytes:
    """Render a markdown file to a self-contained HTML document."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        return unreadable_page("This markdown file is not valid UTF-8", str(exc))
    return _PAGE.format(kind="desk-md", body=_MARKDOWN.render(text)).encode("utf-8")


def unreadable_page(headline: str, detail: str = "") -> bytes:
    """A visible failure for one sheet, rendered inside that sheet's frame."""
    body = f'<div class="desk-unreadable"><strong>{html_escape.escape(headline)}</strong>'
    if detail:
        body += f"<br>{html_escape.escape(detail)}"
    body += "</div>"
    return _PAGE.format(kind="desk-error", body=body).encode("utf-8")


# -- PDF ------------------------------------------------------------------

#: pdfium is not safe to drive from several threads at once, and the server
#: answers content requests concurrently, so every call into it is serialised.
_PDFIUM = threading.Lock()

#: Pages are stacked top to bottom with this much paper between them, in
#: points. One page — the usual figure — has no gap at all.
PAGE_GAP_PT = 18

#: Device pixels per point at the preferred rendering scale: 2 is crisp on a
#: retina display at 100%. A page is mostly looked at larger than that, so the
#: longest side of one is at least this many pixels.
PDF_SCALE = 2.0
MIN_PDF_SIDE = 2600

#: The longest side of one rendered page, in pixels, and its area. A poster is
#: scaled down to fit under these rather than asking a browser to decode a
#: gigapixel PNG.
MAX_PDF_SIDE = 8192
MAX_PDF_AREA = 24_000_000


class PdfUnreadable(ValueError):
    """The bytes are not a PDF pdfium can open, or it has no such page."""


def _open(data: bytes) -> pdfium.PdfDocument:
    try:
        document = pdfium.PdfDocument(data)
    except Exception as exc:  # pdfium raises its own error type
        raise PdfUnreadable(f"not a PDF the desk can open: {exc}") from exc
    if len(document) == 0:
        document.close()
        raise PdfUnreadable("this PDF has no pages")
    return document


@contextmanager
def _opened(data: bytes):
    """A PDF held open, with pdfium held for as long as it is."""
    with _PDFIUM:
        document = _open(data)
        try:
            yield document
        except pdfium.PdfiumError as exc:
            raise PdfUnreadable(f"not a PDF the desk can read: {exc}") from exc
        finally:
            document.close()


#: The page looked at last, kept open: its key, its document, and itself.
#: Reading what is drawn on a dense one takes seconds and drawing it again takes
#: hundredths of one, and a page being zoomed is drawn again at every stop. Only
#: the last, because one that takes seconds to read can take a gigabyte to hold.
_kept: tuple | None = None


@contextmanager
def _page(data: bytes, number: int):
    """One page, counted from 1, with pdfium held for as long as it is."""
    global _kept
    with _PDFIUM:
        if _kept is None or _kept[0] != (data, number):
            if _kept is not None:
                _kept[1].close()
                _kept = None
            document = _open(data)
            if not 1 <= number <= len(document):
                document.close()
                raise PdfUnreadable(f"this PDF has no page {number}")
            try:
                _kept = (data, number), document, document[number - 1]
            except pdfium.PdfiumError as exc:
                document.close()
                raise PdfUnreadable(f"page {number} of this PDF cannot be read: {exc}") from exc
        yield _kept[2]


def pdf_pages(data: bytes) -> list[dict]:
    """Every page in points, `{"y", "w", "h"}`, where `y` is its top in the
    stack: one page under another, `PAGE_GAP_PT` apart. Raises PdfUnreadable."""
    with _opened(data) as document:
        # Not `document[i].get_size()`, which reads all that is drawn on the
        # page to say how big it is: seconds, for a dense figure, and this is
        # asked of every version of every sheet before the desk is first shown.
        sizes = [document.get_page_size(i) for i in range(len(document))]
    if not all(w > 0 and h > 0 for w, h in sizes):
        raise PdfUnreadable("this PDF has a page of no size")
    pages, y = [], 0
    for w, h in sizes:
        pages.append({"y": _tidy(y), "w": _tidy(w), "h": _tidy(h)})
        y += h + PAGE_GAP_PT
    return pages


def pdf_box(pages: list[dict]) -> dict:
    """The natural box of a PDF in points: the widest page by the whole stack."""
    return {"w": max(page["w"] for page in pages), "h": _tidy(pages[-1]["y"] + pages[-1]["h"])}


def pdf_page_png(data: bytes, number: int, part: tuple[int, ...] | None = None) -> bytes:
    """Rasterise one page of a PDF, counted from 1: all of it, or for one being
    looked at closely the `part` in view, `(across, left, top, width, height)`,
    a box in the pixels of the page drawn `across` wide."""
    with _page(data, number) as page:
        w, h = page.get_size()
        if part is None:
            scale = max(PDF_SCALE, MIN_PDF_SIDE / max(w, h))
            scale = min(scale, MAX_PDF_SIDE / max(w, h), (MAX_PDF_AREA / (w * h)) ** 0.5)
            crop = (0, 0, 0, 0)
        else:
            across, left, top, width, height = part
            # pdfium rounds every length up to a pixel: half of one short of a
            # whole number is what comes out as that number.
            scale = (across - 0.5) / w
            right, bottom = across - left - width, ceil(h * scale) - top - height
            # The desk works from sizes rounded to a hundredth of a point, and
            # can think a page one row longer than it is.
            if bottom == -1:
                bottom = 0
            if min(left, top, right, bottom) < 0 or min(width, height) < 1 or width * height > MAX_PDF_AREA:
                raise ValueError("that is not a part of the page")
            crop = tuple(max(0, side - 0.5) / scale for side in (left, bottom, right, top))
        bitmap = page.render(scale=scale, crop=crop, rev_byteorder=True, prefer_bgrx=False)
        try:
            raw, stride = bytes(bitmap.buffer), bitmap.stride
            width, height = bitmap.width, bitmap.height
        finally:
            bitmap.close()
    return _png(width, height, [raw[y * stride : y * stride + width * 3] for y in range(height)])


def pdf_lines(data: bytes) -> list[list[dict]]:
    """The text of every page, line by line, each with its box in fractions
    of the page: `{"text", "x", "y", "w", "h"}`, measured from the top left."""
    with _opened(data) as document:
        return [_page_lines(document[i]) for i in range(len(document))]


def pdf_text(data: bytes) -> list[str]:
    """The text of every page, as `pdf_lines` reads it."""
    return ["\n".join(line["text"] for line in page) for page in pdf_lines(data)]


def _page_lines(page) -> list[dict]:
    textpage = page.get_textpage()
    # One character at a time, because a line is a run of character indexes
    # and the page's text as one string does not always count them the same.
    units = [pdfium_c.FPDFText_GetUnicode(textpage, i) for i in range(textpage.count_chars())]
    spans, start = [], 0
    for i, unit in enumerate([*units, 10]):
        if unit in (2, 10, 13):  # a hyphen is on the line it ends, a break on none
            spans.append((start, i + (unit == 2)))
            start = i + 1
    lines = []
    for start, end in _unnumbered(page, textpage, units, spans):
        text = _spell(units[start:end])
        if text.strip():
            boxes = _boxes(page, textpage, start, end)
            # A figure can hold text its page crops away. Nobody can see it.
            boxes = [box for box in boxes if box[2] > 0 and box[3] > 0 and box[0] < 1 and box[1] < 1]
            if boxes:
                x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
                right, bottom = max(b[2] for b in boxes), max(b[3] for b in boxes)
                lines.append(
                    {
                        "text": text,
                        "x": round(x, 5),
                        "y": round(y, 5),
                        "w": round(right - x, 5),
                        "h": round(bottom - y, 5),
                    }
                )
    return lines


def _unnumbered(page, textpage, units: list[int], spans: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """The lines of a page without the numbers a manuscript has down its
    margin. They are no part of the words, and one more sentence at the start
    changes them all."""
    text = "".join(chr(u) if u >= 32 else " " for u in units)  # as long as `units`

    def around(start: int, end: int) -> tuple[float, float, float, float]:
        return _around(_boxes(page, textpage, start, end))

    # A number is the first thing in its line, unless something in the line is
    # raised: then pdfium may have it anywhere.
    alone = [[*re.compile(r"(?<!\S)(\d{1,5})(?:\s+|$)").finditer(text, a, b)] for a, b in spans]
    columns, edge = [], 0
    for box, _, m in sorted((around(*m.span(1)), m.start(), m) for numbers in alone for m in numbers):
        if not columns or box[0] >= edge:
            columns.append([])
        columns[-1].append((box, m))
        edge = max(edge, box[2])
    columns = [column for column in columns if _counts_up(column)]
    if not columns:
        return spans

    words = []
    for (a, b), numbers in zip(spans, alone):
        edges = [a, *(edge for m in numbers for edge in m.span()), b]
        for start, end in zip(edges[::2], edges[1::2]):
            if text[start:end].strip():
                words += _boxes(page, textpage, start, end)
    margin = set()
    for column in columns:
        boxes = [box for box, _ in column]
        if _numbers_lines(column, words, text, around) and not _headed(boxes, words):
            margin.update(m for _, m in column)
    lines = []
    for (a, b), numbers in zip(spans, alone):
        for m in numbers:
            if m in margin:
                lines.append((a, m.start()))
                a = m.end()
        lines.append((a, b))
    return lines


def _counts_up(column: list[tuple]) -> bool:
    """Whether numbers over each other go up by one from each to the next."""
    down = [int(m[1]) for _, m in sorted(column, key=lambda number: number[0][1])]
    return len(down) >= 6 and sum(b - a == 1 for a, b in zip(down, down[1:])) >= 0.8 * (len(down) - 1)


def _numbers_lines(column: list[tuple], words: list[tuple], text: str, around) -> bool:
    """Whether a column of numbers has every line of words beside it. The rows
    of a table are numbers, the labels of a figure are short, and what a list
    counts goes on, each time, for a line or more without one."""
    beside = [(m.end(), m.endpos) for _, m in column if not text[m.pos : m.start()].strip() and m.end() < m.endpos]
    if len(beside) < max(3, len(column) // 4):
        return False
    said = "".join(text[a:b] for a, b in beside)
    lines = [around(a, b) for a, b in beside]
    if sum(map(str.isalpha, said)) < len(said) / 2 or _median(right - left for left, _, right, _ in lines) < 0.3:
        return False
    start = _median(left for left, *_ in lines)
    tops = sorted(box[1] for box, _ in column)
    middles = [(y + h) / 2 for x, y, _, h in words if abs(x - start) < 0.01]
    bare = [y for y in middles if tops[0] < y < tops[-1] and not any(b[1] <= y <= b[3] for b, _ in column)]
    # A table or a caption has none on any of its lines, all in one place.
    return len({sum(top < y for top in tops) for y in bare}) < len(column) / 3


def _median(values) -> float:
    values = sorted(values)
    return values[len(values) // 2]


def _headed(column: list[tuple], words: list[tuple]) -> bool:
    """Whether there are words in line with a column of numbers. A heading over
    them makes them a table's, a slide's, or a list of contents'. On a page
    full of them, what is far above or below is the page's header or footer,
    and what is far taller is a stamp across it, and neither says anything."""
    left, top, right, bottom = _around(column)
    reach = 2 * (bottom - top) / len(column)
    tall = 4 * _median(b[3] - b[1] for b in column)
    return any(
        x < right and left < y
        and (len(column) < 12 or (top - reach < v and w < bottom + reach and w - v < tall))
        for x, v, y, w in words
    )  # fmt: skip


def _around(boxes: list[tuple]) -> tuple[float, float, float, float]:
    """The one box around several, or a box of nothing around none."""
    lefts, tops, rights, bottoms = zip(*boxes or [(0, 0, 0, 0)])
    return min(lefts), min(tops), max(rights), max(bottoms)


def _boxes(page, textpage, start: int, end: int) -> list[tuple[float, float, float, float]]:
    """Where the characters from `start` up to `end` are on the page."""
    count = textpage.count_rects(start, end - start)
    return [_on_page(page, *textpage.get_rect(k)) for k in range(count)]


def _spell(units: list[int]) -> str:
    """Characters as pdfium numbers them, as text. The hyphen a word was
    broken with at the end of a line is number 2."""
    text = "".join("-" if u == 2 else chr(u) if u >= 32 else " " for u in units)
    return text.encode("utf-16", "surrogatepass").decode("utf-16", "replace")


def _on_page(page, left, bottom, right, top) -> tuple[float, float, float, float]:
    """A box in the PDF's own space — y up, blind to the page's rotation and
    crop — as fractions of the page as it is shown, from the top left."""
    l, b, r, t = page.get_bbox()
    turn = {
        0: lambda x, y: (x - l, t - y),
        90: lambda x, y: (y - b, x - l),
        180: lambda x, y: (r - x, y - b),
        270: lambda x, y: (t - y, r - x),
    }[page.get_rotation()]
    w, h = page.get_size()
    (x0, y0), (x1, y1) = turn(left, bottom), turn(right, top)
    return min(x0, x1) / w, min(y0, y1) / h, max(x0, x1) / w, max(y0, y1) / h


def _tidy(number: float):
    return int(number) if number == int(number) else round(number, 2)


def _png(width: int, height: int, rows) -> bytes:
    """Encode 8-bit RGB rows as a PNG with the standard library alone. Lightly
    compressed: a page is asked for while someone waits to read it, and
    squeezing the last tenth out of it takes twice as long as drawing it."""
    def chunk(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))

    raw = b"".join(b"\x00" + row for row in rows)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 1))
        + chunk(b"IEND", b"")
    )
