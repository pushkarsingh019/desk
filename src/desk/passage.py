"""Where a passage is in the file it was selected from.

The user selects words on the page; the agent has to find them in a file. The
two do not spell them alike: a markdown source has `**bold**` where the page
has bold, an HTML source has tags, and a PDF has no lines at all. What they
agree on is the letters and digits, in order. So both sides are reduced to
those, the quote is looked for in what is left, and the answer is the line of
the source, or the page of the PDF, that each end of it falls on.

This is worked out here, from the stored bytes, for the same reason a natural
size is: the page reports what was selected and never where it is, and the
`desk` command measures nothing.
"""

from __future__ import annotations

import re
from array import array
from bisect import bisect_right
from html import unescape

from desk import render

def _markup(tag: str) -> str:
    return rf"""
    <!--.*?-->
  | <(?P<raw>script|style|template|title)\b.*?</(?P=raw)\s*>
  | {tag}
  | &\#?\w+;
"""


#: What markdown takes for a tag is stricter than what a browser does: the `<`
#: of `i<j` opens nothing, however far on there is a `>`.
_MD_TAG = r"""
    </?[A-Za-z][\w-]*
    (?: (?:[ \t]+(?:\n[ \t]*)?|\n[ \t]*) [\w:@.-]+ (?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'=<>`]+))? )*
    \s*/?>
"""

#: What a reader of the page does not see, though its letters are in the
#: source. `keep` is what looks like that and is seen after all: a tag inside
#: a markdown file's code is words on the page. A `label` is seen unless the
#: file says what it stands for.
_UNSEEN = {
    "html": re.compile(_markup(r"</?(?!\w+://)[A-Za-z][^<>]*>"), re.VERBOSE | re.DOTALL | re.IGNORECASE),
    "md": re.compile(
        r"""
    ^[ \t>]*(?P<fence>```+|~~~+)[^\n]*(?P<keep>.*?)(?:^[ \t>]*(?P=fence)[^\n]*$|\Z)
  | (?P<tick>`+)(?P<code>[^`].*?)(?P=tick)(?!`)
  | !\[[^\]]*\]\([^)]*\)
  | (?<=\])\((?:[^()\s]|\([^()\s]*\))*(?:\s+"[^"]*")?\)
  | (?:(?<=[^\]\s]\])|(?=\[\^))\[(?P<label>[^\]\n]{1,999})\]:?
  | ^[ \t>]*(?:[-*+]|\d+[.)])[ \t]+(?:\[[ xX]\])?
  |"""
        + _markup(_MD_TAG),
        re.VERBOSE | re.DOTALL | re.IGNORECASE | re.MULTILINE,
    ),
}

#: How many letters of each end of a quote are looked for. Enough to be one
#: place in a file; short enough that something odd in the middle of a long
#: passage does not lose it.
_END = 48

#: How many letters around a passage have to be the ones it was selected
#: among, for it to be that one and not the same words somewhere else.
_AROUND = 6


#: What a tag says of a drawing's size, and what every drawing's tag says. As
#: `frame.js` has it.
_SIZE = re.compile(r' (?:width|height|viewBox|style|version|xmlns[\w:]*)="[^"]*"?')


def read(kind: str, data: bytes) -> tuple[str, array] | None:
    """A file as passages are looked for in it: its letters, and how many of
    them there are by the end of each line, or page. None when it cannot be
    read, which for a file caught half saved is only for now."""
    if not data:
        return None
    try:
        parts = render.pdf_text(data) if kind == "pdf" else _seen(kind, data.decode("utf-8")).split("\n")
    except ValueError:
        return None
    text, ends, count = [], array("l"), 0
    for part in parts:
        text.append(_letters(part))
        count += len(text[-1])
        ends.append(count)
    return "".join(text), ends


def in_file(kind: str, data: bytes, letters: tuple | None, anchor: dict) -> dict | None:
    """Where in the file a passage or an element is: `{"unit": "line",
    "first": 41, "last": 43}`, or in pages for a PDF. None when the file does
    not say. Words since rewritten are nowhere in it, and neither are words a
    script wrote into the page; an element is given a line only when one line
    can be meant. `letters` is the file as `read` has it."""
    if letters is None:
        return None
    text, ends = letters
    if "quote" in anchor:
        found = _find(text, anchor)
        span = found and found[:2]
    else:
        source, tag, said = data.decode("utf-8"), anchor["element"], _letters(anchor["text"])
        if source.count(tag) == 1:
            line = source.count("\n", 0, source.index(tag)) + 1
            return {"unit": "line", "first": line, "last": line}
        # Fewer letters than these are in other words, and other numbers.
        span = (text.index(said), text.index(said) + len(said)) if len(said) > 2 and text.count(said) == 1 else None
    if span is None:
        return None
    first, last = (bisect_right(ends, at) + 1 for at in (span[0], span[1] - 1))
    return {"unit": "page" if kind == "pdf" else "line", "first": first, "last": last}


def is_in(data: bytes, letters: tuple | None, was: tuple | None, anchor: dict) -> bool:
    """Whether what a passage or an element was is in the file still: the
    words, or for an element with none its opening tag, though a chart that is
    drawn again is seldom the same size. `was` is the file, as
    `read` has it, that the anchor was made on. A word that was there twice and
    is there once has gone from one of the places, and what is around the other
    says whether it is that one. A file that cannot be read has not been seen
    to lose anything."""
    if letters is None:
        return True
    text = letters[0]
    if "element" in anchor:
        said = _letters(anchor["text"])
        return said in text if said else _SIZE.sub("", anchor["element"]) in _SIZE.sub("", data.decode("utf-8"))
    found = _find(text, anchor)
    if found is None:
        return False
    quote, around = _letters(anchor["quote"]), len(_letters(anchor["before"] + anchor["after"]))
    fewer = was is not None and text.count(quote) < was[0].count(quote)
    return not fewer or found[2] >= min(_AROUND, around)


def on_pages(pages: list[dict], box: dict) -> dict:
    """The pages of a PDF a rectangle is on, as `in_file` says it."""
    first, last = _pages_of_box(pages, box)
    return {"unit": "page", "first": first, "last": last}


def same_place(box: dict, was: list[dict], now: list[dict]) -> dict | None:
    """A rectangle drawn on one stack of PDF pages, on another: the same part
    of the same page, or None when there is no such page any more."""
    number = _pages_of_box(was, box)[0]
    if number > len(now):
        return None
    then, stack = render.pdf_box(was), render.pdf_box(now)
    old, new = was[number - 1], now[number - 1]
    across = then["w"] / old["w"] * new["w"] / stack["w"]
    down = then["h"] / old["h"] * new["h"] / stack["h"]
    return {
        "x": box["x"] * across,
        "y": new["y"] / stack["h"] + (box["y"] - old["y"] / then["h"]) * down,
        "w": box["w"] * across,
        "h": box["h"] * down,
    }


def _pages_of_box(pages: list[dict], box: dict) -> tuple[int, int]:
    """The first and last page a rectangle of the stacked pages touches. One
    that only touches the gap between two is on the page above it."""
    height = render.pdf_box(pages)["h"]
    top, bottom = box["y"] * height, (box["y"] + box["h"]) * height
    first = sum(page["y"] <= top for page in pages)
    return first, max(first, sum(page["y"] <= bottom for page in pages))


def _seen(kind: str, text: str) -> str:
    """The text with what a reader does not see blanked, line breaks kept."""
    named = {name.lower() for name in re.findall(r"^ {0,3}\[([^\]\n]{1,999})\]:", text, re.MULTILINE)}

    def blank(match: re.Match) -> str:
        if match.group().startswith("&"):
            return unescape(match.group())
        found = match.groupdict()
        label = found.get("label")
        if found.get("code") is not None or (label and label.lower() not in named):
            return match.group()
        body = found.get("keep")
        if body is None:
            return "\n" * match.group().count("\n")
        start, end = match.span("keep")
        whole = match.group()
        head, tail = whole[: start - match.start()], whole[end - match.start() :]
        return "\n" * head.count("\n") + body + "\n" * tail.count("\n")

    return _UNSEEN[kind].sub(blank, text)


def _letters(text: str) -> str:
    """The letters and digits of a text, none of them a capital, because a
    page can show in capitals what its source does not. One at a time: in a
    whole word, what a Greek capital becomes depends on where it stands."""
    return "".join(c.lower() for c in text if c.isalnum())


def _find(text: str, passage: dict) -> tuple[int, int, int] | None:
    """The span of the quote in `text`, found by its two ends, and how many
    letters around it are the right ones. A quote that occurs more than once is
    the one with the most."""
    quote = _letters(passage["quote"])
    before, after = _letters(passage["before"]), _letters(passage["after"])
    if not quote:
        return None
    head, tail = quote[:_END], quote[-_END:]
    best = None
    start = text.find(head)
    while start >= 0:
        # The far end is where its length says, or near it when the middle
        # is spelled differently in the file.
        far = start + len(quote) - len(tail)
        slack = 0 if len(quote) <= _END else len(quote) // 4 + _END
        at = _nearest(text, tail, far, max(start, far - slack), far + slack)
        if at is not None:
            end = at + len(tail)
            score = _agree(text[max(0, start - len(before)) : start][::-1], before[::-1])
            score += _agree(text[end : end + len(after)], after)
            if best is None or score > best[2]:
                best = start, end, score
        start = text.find(head, start + 1)
    return best


def _nearest(text: str, piece: str, want: int, low: int, high: int) -> int | None:
    """Where `piece` starts in `text[low:high]`, closest to `want`."""
    later = text.find(piece, want, high + len(piece))
    earlier = text.rfind(piece, low, want + len(piece))
    found = [at for at in (later, earlier) if at >= 0]
    return min(found, key=lambda at: abs(at - want)) if found else None


def _agree(one: str, other: str) -> int:
    """How many characters two strings share from the start."""
    n = 0
    for a, b in zip(one, other):
        if a != b:
            break
        n += 1
    return n
