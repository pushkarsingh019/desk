"""The store — the desk's own copy of every published file.

Publishing copies the file in as a save; it never references the source in
place, so deleting or clobbering the source cannot damage a sheet. A save the
user marks, by commenting on it, say, is a version: `sheet["marked"]` lists
those saves in the order they were marked, and a version's number is its place
in that list. Everything here knows a save by its own number, `n`. On disk a
save's record is under "versions" and a comment names one as its "version",
as they did when every save was a version; the API says `save`.

Sheet identity is the absolute source path, on the machine the file lives on.
Same path means same sheet, forever. A sheet sent from another machine carries
an origin, and its identity is the origin plus its path there. This one rule
is what makes update-in-place the default.

A sheet also carries the user's comments: records on the sheet, not layout,
so they ride with it through new saves, the trash, and a restart.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import secrets
import struct
import threading
import time
import unicodedata
from pathlib import Path

from desk import passage, render

#: Every kind of file the desk takes, and what a comment on one can be pinned
#: to besides the whole sheet. A `box` is a rectangle of a picture with a
#: natural size. A `passage` is words the user selected. An `element` is one
#: thing on a page, and a rectangle of that: a page in a frame reflows with
#: the window, so a rectangle of the page itself would not stay put.
ANCHORS = {
    "svg": {"box"},
    "png": {"box"},
    "pdf": {"box", "passage"},
    "html": {"passage", "element"},
    "md": {"passage", "element"},
}

#: A file may reach the desk only if its extension is on this list.
ALLOWED_EXTENSIONS = {f".{kind}" for kind in ANCHORS}

#: Saves retained per sheet. The 21st evicts the oldest — unless a comment
#: names it, or the user kept it (see `_evict`).
MAX_SAVES = 20

#: How long after its last save a sheet is still taken to be worked on, in
#: seconds, when no agent says that it is done.
WORKING_FOR = 300.0
#: How many times as long an agent that has read the comments has to make its
#: first save.
READING = 3

CONTENT_TYPES = {
    "svg": "image/svg+xml",
    "png": "image/png",
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "md": "text/html; charset=utf-8",
}


#: What an origin may look like: a machine name as a tailnet or DNS would
#: spell it. No colon, so `origin:path` is unambiguous; nothing a page would
#: need escaping to show.
_ORIGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,253}$")


class PublishError(ValueError):
    """A file was handed to the desk that the desk will not accept."""


class CommentError(ValueError):
    """A comment the desk cannot make, resolve, or remove as asked."""


def is_under(source_path: str, root) -> bool:
    """Whether `source_path` lies under the directory `root`, by spelling only:
    nothing here touches the filesystem."""
    try:
        Path(source_path).relative_to(Path(root))
        return True
    except ValueError:
        return False


def sheet_id_for(source_path: str, origin: str | None = None) -> str:
    """Sheet identity: the absolute source path on the machine the file lives on.

    A sheet published here is its path. A sheet sent from another machine is
    its origin plus its path there, spelled `origin:path` the way scp spells
    it, so the same path on two machines is two sheets and a local file at
    that path is a third.
    """
    key = source_path if origin is None else f"{origin}:{source_path}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def check_origin(origin) -> str:
    """Return `origin` if it is a name a sheet can be marked as coming from."""
    if not isinstance(origin, str) or not _ORIGIN.match(origin):
        raise PublishError(
            f"a send needs an origin — the sending machine's name — not {origin!r}"
        )
    return origin


def canonical_source_path(path: Path) -> Path:
    """Spell an absolute path the way the filesystem itself spells it.

    macOS filesystems are case- and unicode-normalisation-insensitive, so
    `fit.svg`, `Fit.SVG` and an NFD-spelled `café.svg` all open one file. Sheet
    identity is the source path, so without this one file becomes two sheets,
    each watching the other's changes and each showing half the history.

    Only a spelling the filesystem has already resolved for us is corrected: a
    name that is on disk exactly as given is kept, which leaves case-sensitive
    filesystems — where those really are different files — completely alone.
    """
    if not os.path.exists(path):
        return path
    walked = Path(path.parts[0])
    for part in path.parts[1:]:
        try:
            entries = os.listdir(walked)
        except OSError:
            return path
        if part not in entries:
            matches = [entry for entry in entries if _same_name(entry, part)]
            if len(matches) != 1:
                return path
            part = matches[0]
        walked = walked / part
    return walked


def _same_name(one: str, other: str) -> bool:
    return (
        unicodedata.normalize("NFC", one).casefold()
        == unicodedata.normalize("NFC", other).casefold()
    )


def judged_parts(path: Path) -> list[str]:
    """The parts of a path the desk gets an opinion about the naming of.

    The file's own name always, plus the directories the user chose to put it
    in. Above the user's home directory — mount points, system temp roots,
    whatever `/private/var/folders` is called this week — the naming is not
    theirs, so the desk does not judge it. For a path outside home that leaves
    the file and the one directory it was written into, which is exactly where
    a half-written `savefig` lands.
    """
    try:
        return list(path.relative_to(Path.home()).parts)
    except (ValueError, OSError, RuntimeError):
        return list(path.parts[-2:])


def check_publishable(path: Path) -> str:
    """Return the sheet kind for `path`, or raise PublishError explaining why not.

    The two rules have deliberately different reach, because they are about
    different things.

    `*_tmp*` is about the *path*. A half-written `savefig` usually lands in a
    scratch directory — `figures_tmp/plot.svg` — and keeping that directory off
    the desk is the whole point of the rule, however the file itself is named.

    A dotfile is about the *file*. Plenty of perfectly good figures live under
    a hidden directory somebody else chose — `~/.claude/`, `~/.cache/`, a tool's
    state directory — and the user did not hide those figures, so the desk does
    not treat them as hidden.
    """
    ext = path.suffix.lower()
    name = path.name
    if name.startswith("."):
        raise PublishError(f"{name}: dotfiles are not published to the desk")
    for part in judged_parts(path):
        if part in (".", ".."):
            continue
        if "_tmp" in part:
            raise PublishError(f"{part}: paths matching *_tmp* are not published to the desk")
    if ext not in ALLOWED_EXTENSIONS:
        allowed = " ".join(sorted(ALLOWED_EXTENSIONS))
        raise PublishError(
            f"{name}: {ext or 'no extension'} is not a desk file type (allowed: {allowed})"
        )
    return ext.lstrip(".")


# -- natural size ---------------------------------------------------------

#: The SVG root tag, wherever it is in the file; attributes are read from it.
_SVG_ROOT = re.compile(rb"<svg\b([^>]*)>", re.IGNORECASE | re.DOTALL)
_SVG_ATTR = re.compile(rb"""([A-Za-z_:][-A-Za-z0-9_:.]*)\s*=\s*("([^"]*)"|'([^']*)')""")
_LENGTH = re.compile(r"^\s*([0-9]*\.?[0-9]+(?:[eE][-+]?[0-9]+)?)\s*(px)?\s*$")

#: What is known of a version nobody has asked about yet.
_UNREAD = object()

#: How much of a file the SVG root tag is looked for in. It is at the top.
_SVG_HEAD = 256 * 1024


def natural_size(kind: str, data: bytes) -> dict | None:
    """The content's natural box, `{"w", "h"}`, read from the stored bytes.

    This is what a comment's fractions are fractions *of*, and it is computed
    here so that the `desk` command never has to measure anything itself.

    PNG: the IHDR chunk, which every PNG starts with. SVG: `width` and
    `height` when they are plain numbers or in `px`; otherwise the `viewBox`.
    A matplotlib SVG says `width="460.8pt"` and `viewBox="0 0 460.8 345.6"`,
    and the viewBox is the coordinate system the file is actually drawn in —
    the one an agent reading the file will find — so a unit it would have to
    convert is not converted, it is passed over. PDF: the page box in points,
    the PDF's own coordinate system, by the same reasoning; a many-page PDF
    is its pages stacked. Markdown and HTML have none: a page is as long as
    the window is narrow. None when the size cannot be read.
    """
    try:
        if kind == "png":
            return _png_size(data)
        if kind == "svg":
            return _svg_size(data)
        if kind == "pdf":
            return render.pdf_box(render.pdf_pages(data))
    except (ValueError, struct.error, IndexError):
        return None
    return None


def _png_size(data: bytes) -> dict | None:
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or data[12:16] != b"IHDR":
        return None
    w, h = struct.unpack(">II", data[16:24])
    return {"w": w, "h": h} if w > 0 and h > 0 else None


def _svg_size(data: bytes) -> dict | None:
    match = _SVG_ROOT.search(data[:_SVG_HEAD])
    if not match:
        return None
    attrs = {}
    for name, _, double, single in _SVG_ATTR.findall(match.group(1)):
        attrs[name.decode("ascii", "replace").lower()] = (double or single).decode("utf-8", "replace")
    w = _px_length(attrs.get("width"))
    h = _px_length(attrs.get("height"))
    if w and h:
        return {"w": w, "h": h}
    box = (attrs.get("viewbox") or "").replace(",", " ").split()
    if len(box) == 4:
        bw, bh = float(box[2]), float(box[3])
        if math.isfinite(bw) and math.isfinite(bh) and bw > 0 and bh > 0:
            return {"w": _tidy(bw), "h": _tidy(bh)}
    return None


#: What makes an SVG move by itself.
_MOVES = re.compile(rb"<animate|<set\b|@keyframes", re.IGNORECASE)


def _px_length(value) -> float | None:
    """A length in CSS pixels, or None if it carries a unit or is missing."""
    if not value:
        return None
    match = _LENGTH.match(value)
    if not match:
        return None
    number = float(match.group(1))
    return _tidy(number) if math.isfinite(number) and number > 0 else None


def _tidy(number: float):
    """`100.0` is reported as `100`; `460.8` stays as it is."""
    return int(number) if number == int(number) else number


# -- comments -------------------------------------------------------------


#: The most words one comment can be pinned to, in characters. Past this the
#: user means the sheet.
MAX_QUOTE = 10_000
#: The most kept of what only has to be recognised: the words either side of a
#: passage, an element's opening tag, the first of its text.
MAX_CONTEXT = 300


def anchor_shape(anchor: dict) -> str:
    """Which of the shapes in `ANCHORS` an anchor is."""
    return "passage" if "quote" in anchor else "element" if "element" in anchor else "box"


def check_anchor(anchor) -> dict | None:
    """Return a clean anchor, or raise CommentError. `None` is the whole sheet.

    A box is `{x, y, w, h}` in fractions `0..1` of the content's natural box;
    a point is a rectangle of zero size. A passage is `{quote, before, after}`:
    the words, and the few either side that tell one occurrence from another.
    An element is `{element, nth, text, before, after}`, its opening tag, which
    of the page's elements with that tag name it is, the start of its text and
    the few words either side of it, with a box in fractions of it.
    """
    if anchor is None:
        return None
    if not isinstance(anchor, dict):
        raise CommentError(f"an anchor is a rectangle {{x, y, w, h}} in fractions 0..1, not {anchor!r}")
    shape = anchor_shape(anchor)
    if shape == "passage":
        quote = _words(anchor, "quote", MAX_QUOTE)
        if not any(c.isalnum() for c in quote):
            raise CommentError("a passage needs some words in it")
        return {
            "quote": quote,
            "before": _words(anchor, "before", MAX_CONTEXT),
            "after": _words(anchor, "after", MAX_CONTEXT),
        }
    if shape == "element":
        element, nth = _words(anchor, "element", MAX_CONTEXT), anchor.get("nth")
        if not element.startswith("<"):
            raise CommentError(f"anchor.element must be an opening tag, not {element!r}")
        if type(nth) is not int or nth < 0:
            raise CommentError(f"anchor.nth must be a whole number from 0, not {nth!r}")
        words = {key: _words(anchor, key, MAX_CONTEXT) for key in ("text", "before", "after")}
        return {"element": element, "nth": nth, **words, **_check_box(anchor)}
    return _check_box(anchor)


def _words(anchor: dict, key: str, limit: int) -> str:
    value = anchor.get(key, "")
    if not isinstance(value, str):
        raise CommentError(f"anchor.{key} must be text, not {value!r}")
    if len(value) > limit:
        raise CommentError(f"that is {len(value)} characters: select less, or comment on the whole sheet")
    # The page can cut an emoji in two, and half of one is nothing to print.
    return value.encode("utf-16", "surrogatepass").decode("utf-16", "ignore").strip()


def _check_box(anchor: dict) -> dict:
    clean = {}
    for key in ("x", "y", "w", "h"):
        value = anchor.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise CommentError(f"anchor.{key} must be a fraction between 0 and 1, not {value!r}")
        if not 0 <= value <= 1:
            raise CommentError(f"anchor.{key} must be a fraction between 0 and 1, not {value!r}")
        clean[key] = float(value)
    # A rectangle the browser measured can overshoot 1 by a rounding error;
    # one that really leaves the box is refused.
    if clean["x"] + clean["w"] > 1 + 1e-6 or clean["y"] + clean["h"] > 1 + 1e-6:
        raise CommentError("the anchor rectangle leaves the box: x + w and y + h must stay within 1")
    clean["w"] = min(clean["w"], 1 - clean["x"])
    clean["h"] = min(clean["h"], 1 - clean["y"])
    return clean


def check_text(text) -> str:
    if not isinstance(text, str) or not text.strip():
        raise CommentError("a comment needs some text")
    return text.strip()


#: The tag that makes a comment a question. Typed first, in any case.
QUESTION_TAG = "#question"

#: Who can reply in a question's thread. "agent" is the one word an agent
#: ever writes on the desk, and only here.
AUTHORS = ("user", "agent")


def check_comment(text) -> tuple[str, str]:
    """Return `(kind, text)`: the kind a comment is, and its text without the
    tag that said so. A comment that is only the tag has no question in it."""
    text = check_text(text)
    # Any whitespace ends the tag: the editor's Shift-Enter puts a newline
    # after it as readily as a space.
    head, *rest = text.split(None, 1)
    if head.lower().rstrip(":,") == QUESTION_TAG:
        if not rest or not rest[0].strip():
            raise CommentError(f"a question needs some text after {QUESTION_TAG}")
        return "question", rest[0].strip()
    return "comment", text


def check_author(author) -> str:
    if author not in AUTHORS:
        raise CommentError(f"a reply's author is one of {', '.join(AUTHORS)}, not {author!r}")
    return author


class Store:
    """Owns sheet records, their versions, their content, and tombstones."""

    def __init__(self, root: Path, working_for: float = WORKING_FOR):
        self.root = Path(root)
        self._working_for = working_for
        self.content_root = self.root / "content"
        self.index_path = self.root / "sheets.json"
        self.content_root.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._facts: dict[tuple, object] = {}
        # Held while a version is read. Never waited for by anything holding
        # the lock above, so that what takes seconds to read, as a dense PDF
        # does, keeps nobody waiting but whoever asked about it.
        self._reading = threading.RLock()
        self._sheets: dict[str, dict] = self._load()

    # -- persistence ------------------------------------------------------

    def _load(self) -> dict[str, dict]:
        """Read the index back, keeping whatever survived.

        A damaged index must never stop the desk from starting — under launchd
        that reads as "the desk is simply gone" with nothing on screen to say
        why. A record that cannot be read is dropped; the rest still show up.
        """
        if not self.index_path.exists():
            return {}
        try:
            raw = json.loads(self.index_path.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError, OSError, ValueError):
            return {}
        if not isinstance(raw, dict) or not isinstance(raw.get("sheets"), list):
            return {}
        sheets = {}
        for record in raw["sheets"]:
            readable = _readable_sheet(record)
            if readable is not None:
                sheets[readable["id"]] = readable
        return sheets

    def _save(self) -> None:
        payload = {"sheets": list(self._sheets.values())}
        tmp = self.index_path.with_suffix(".json.writing")
        tmp.write_text(json.dumps(payload, indent=2))
        tmp.replace(self.index_path)

    # -- publishing -------------------------------------------------------

    def publish(self, source_path: str | Path) -> dict:
        """Hand a file to the desk. Clears a tombstone.

        Known source path -> new save on the existing sheet, unless the bytes
        are the ones it has. Unknown source path -> new sheet.
        """
        return self._ingest(source_path, explicit=True)

    def ingest_change(self, source_path: str | Path) -> dict | None:
        """A watched file changed on disk. Appends a save unless the bytes are
        unchanged or there are none, and never resurrects a tombstoned sheet.
        Somebody is at work on it, so it is not ready for the user yet."""
        try:
            return self._ingest(source_path, explicit=False)
        except PublishError:
            return None

    def receive(self, origin, source_path, data: bytes) -> dict:
        """The receiving end of a send: a file's bytes from another machine.

        The path is the sender's, on the sender's disk. It is never resolved
        here — realpath and case-folding against this filesystem would rewrite
        it into a name for some other file — and the sheet it makes is never
        watched, because the file it came from is not on this machine. A send
        is explicit: a person acted, so it clears a tombstone like a publish.
        """
        origin = check_origin(origin)
        if not isinstance(source_path, str) or not source_path.strip():
            raise PublishError(f"a send needs the file's path on {origin}, not {source_path!r}")
        if not isinstance(data, (bytes, bytearray)):
            raise PublishError("a send needs the file's bytes")
        kind = check_publishable(Path(source_path))
        return self._record(source_path, origin, kind, bytes(data), explicit=True)

    def _ingest(self, source_path: str | Path, *, explicit: bool) -> dict | None:
        try:
            path = Path(source_path).expanduser()
            if not path.is_absolute():
                # Resolving this against the server's own working directory
                # would mean the same text named different files to the caller
                # and to the desk — and sheet identity is the absolute source
                # path. Say so instead of guessing.
                raise PublishError(
                    f"{source_path}: publish needs an absolute path "
                    f"(a sheet's identity is where the file is)"
                )
            path = canonical_source_path(Path(os.path.realpath(path)))
        except (OSError, ValueError, TypeError) as exc:
            raise PublishError(f"{_short(source_path)}: unusable path ({exc})") from exc

        kind = check_publishable(path)
        try:
            readable = path.is_file()
        except (OSError, ValueError) as exc:
            raise PublishError(f"{_short(path)}: unusable path ({exc})") from exc
        if not readable:
            raise PublishError(f"{path}: no such file")
        try:
            data = path.read_bytes()
            written = path.stat().st_mtime
        except OSError as exc:
            raise PublishError(f"{path}: cannot read ({exc.strerror})") from exc

        return self._record(str(path), None, kind, data, explicit=explicit, written=written)

    def _record(
        self, source_path: str, origin: str | None, kind: str, data: bytes, *, explicit: bool, written: float = 0.0
    ) -> dict | None:
        """Append a save to the sheet these bytes belong to, creating it if new.

        An empty file is never a save. It is what a tool leaves while it
        rewrites one, for as long as the figure takes to draw, which can be
        far longer than the watcher's debounce.
        """
        if not data:
            raise PublishError(f"{_short(source_path)}: the file is empty")
        sid = sheet_id_for(source_path, origin)
        digest = hashlib.sha256(data).hexdigest()

        with self._lock:
            sheet = self._sheets.get(sid)
            if sheet is None:
                sheet = {
                    "id": sid,
                    "source_path": source_path,
                    "origin": origin,
                    "kind": kind,
                    "versions": [],
                    "marked": [],
                    "working": None,
                    "numbered": 0,
                    "comments": [],
                    "trashed": False,
                    "created_at": time.time(),
                    "updated_at": time.time(),
                }
                self._sheets[sid] = sheet
            else:
                if sheet["trashed"]:
                    if not explicit:
                        # Tombstoned: a file change must never resurrect a sheet.
                        return None
                    sheet["trashed"] = False
                if sheet["versions"][-1].get("sha256") == digest:
                    if not explicit:
                        return None
                    # Handed over as it stands: nothing new to look at.
                    sheet["working"] = None
                    sheet["updated_at"] = time.time()
                    self._save()
                    return dict(sheet)

            sheet["kind"] = kind
            n = (sheet["versions"][-1]["n"] + 1) if sheet["versions"] else 1
            stored = f"{n}.{kind}"
            dest_dir = self.content_root / sid
            dest_dir.mkdir(parents=True, exist_ok=True)
            (dest_dir / stored).write_bytes(data)
            sheet["versions"].append(
                {
                    "n": n,
                    "file": stored,
                    "sha256": digest,
                    "bytes": len(data),
                    "created_at": time.time(),
                }
            )
            self._evict(sheet)
            # Its owner is at work on it, unless this is it being handed over,
            # or was written long ago and only seen now: the desk was down, or
            # the sheet was in the trash.
            if explicit:
                sheet["working"] = None
            elif time.time() - written < self._working_for:
                sheet["working"] = {"why": "saved", "at": min(written, time.time())}
            sheet["updated_at"] = time.time()
            self._save()
            return dict(sheet)

    @staticmethod
    def held(sheet: dict) -> set[int]:
        """The saves kept past the cap: the ones the user pressed keep on, and
        the ones a comment names, by being made or resolved or followed up on
        them."""
        held = {v["n"] for v in sheet["versions"] if v.get("kept")}
        for comment in sheet["comments"]:
            held |= {comment["version"], comment["resolved_version"]}
            held |= {reply["version"] for reply in comment["replies"] if reply["author"] == "user"}
        return held - {None}

    def _evict(self, sheet: dict) -> None:
        """Keep the last MAX_SAVES saves, and any older one that is held.

        The cap exists to bound disk, and a held save is bounded by the
        user's hand, so the cap holds in spirit. What it buys is that the
        picture a comment was made about, and the picture it was resolved
        on, are still there to export however many saves came after."""
        held = self.held(sheet)
        keep_from = max(0, len(sheet["versions"]) - MAX_SAVES)
        kept = []
        for i, version in enumerate(sheet["versions"]):
            if i >= keep_from or version["n"] in held:
                kept.append(version)
                continue
            stale = self.content_root / sheet["id"] / version["file"]
            stale.unlink(missing_ok=True)
            for key in [k for k in self._facts if k[:2] == (sheet["id"], version["n"])]:
                del self._facts[key]
        sheet["versions"] = kept

    # -- versions and work ------------------------------------------------

    @staticmethod
    def _mark(sheet: dict, n: int) -> None:
        """The user has said something of this save, so it is a version."""
        if n not in sheet["marked"]:
            sheet["marked"].append(n)

    @staticmethod
    def number_of(sheet: dict, n: int) -> int:
        """The number of the version a save is, or that it was on the way to."""
        marked = sheet["marked"]
        if n not in marked:
            later = [m for m in marked if m > n]
            if not later:
                return len(marked) + 1
            n = min(later)
        return marked.index(n) + 1

    def keep(self, sheet_id: str, save) -> dict:
        """Make a version of a save because the user said to, and keep it."""
        with self._lock:
            sheet = self._live(sheet_id)
            viewed = self._viewed(sheet, save)
            viewed["kept"] = True
            self._mark(sheet, viewed["n"])
            self._save()
            return dict(sheet)

    def working(self, sheet: dict) -> dict | None:
        """Whether an agent is at work on a sheet, as far as can be told: why
        it is thought so, and for how long it has been and will be. It is over
        when an agent says so, or by itself, since an agent may forget to or
        be stopped."""
        work = sheet["working"]
        if work is None:
            return None
        lasts = self._working_for * (READING if work["why"] == "feedback" else 1)
        so_far = max(0.0, time.time() - work["at"])
        if so_far >= lasts:
            return None
        return {"why": work["why"], "count": work.get("count", 0), "for": so_far, "left": lasts - so_far}

    def done(self, sheet_id) -> dict:
        """Nobody is at work on this sheet any more."""
        with self._lock:
            sheet = self._live(sheet_id)
            sheet["working"] = None
            self._save()
            return dict(sheet)

    def give(self, sheet_id: str, comment_ids) -> dict:
        """An agent has read these comments. Until
        then no save can have been an answer to one, so it stays open on them
        all; and from then somebody is at work on the sheet, unless it was
        sent here and the work is elsewhere."""
        with self._lock:
            sheet = self._live(sheet_id)
            if not isinstance(comment_ids, list):
                raise CommentError("comment_ids must be a list of comment ids")
            read = [
                c for c in sheet["comments"]
                if c["id"] in comment_ids and c["given_version"] is None and c["resolved_at"] is None
            ]
            for comment in read:
                comment["given_version"] = sheet["versions"][-1]["n"]
            if read:
                if sheet["origin"] is None:
                    sheet["working"] = {"why": "feedback", "count": len(read), "at": time.time()}
                self._save()
            return dict(sheet)

    # -- reading ----------------------------------------------------------

    def get(self, sheet_id: str) -> dict | None:
        with self._lock:
            sheet = self._sheets.get(sheet_id)
            return dict(sheet) if sheet else None

    def live_sheets(self) -> list[dict]:
        with self._lock:
            return [dict(s) for s in self._sheets.values() if not s["trashed"]]

    def trashed_sheets(self) -> list[dict]:
        with self._lock:
            return [dict(s) for s in self._sheets.values() if s["trashed"]]

    def watched_paths(self) -> list[str]:
        """Watching is implicit: every live sheet's source path, and nothing else.

        A sheet with an origin is left out. Its path names a file on another
        machine, and a file that happens to sit at the same path here is a
        different file — one whose changes must not become that sheet's
        versions.
        """
        with self._lock:
            return [
                s["source_path"]
                for s in self._sheets.values()
                if not s["trashed"] and not s.get("origin")
            ]

    def content(self, sheet_id: str, version: int | None = None) -> tuple[bytes, str]:
        with self._lock:
            sheet = self._sheets.get(sheet_id)
            if sheet is None or not sheet["versions"]:
                raise KeyError(sheet_id)
            if version is None:
                record = sheet["versions"][-1]
            else:
                match = [v for v in sheet["versions"] if v["n"] == version]
                if not match:
                    raise KeyError((sheet_id, version))
                record = match[0]
            kind = sheet["kind"]
            path = self.content_root / sheet_id / record["file"]
        return path.read_bytes(), CONTENT_TYPES.get(kind, "application/octet-stream")

    def _fact(self, sheet_id: str, n: int, name, read):
        """Something read from one version's bytes, by `read(kind, data)`, or
        None if the version is not retained. Read once: the bytes of a version
        never change, so neither does anything found in them."""
        key = (sheet_id, n, name)

        def known():
            with self._lock:
                return self._facts.get(key, _UNREAD), self._record_of(sheet_id, n)

        fact, record = known()
        if fact is not _UNREAD or record is None:
            return fact if record else None
        with self._reading:
            fact, record = known()  # it may have been read while this waited
            if fact is not _UNREAD or record is None:
                return fact if record else None
            try:
                data = (self.content_root / sheet_id / record["file"]).read_bytes()
            except OSError:
                return None
            fact = read(Path(record["file"]).suffix.lstrip("."), data)
            with self._lock:
                if self._record_of(sheet_id, n):
                    self._facts[key] = fact
            return fact

    def _record_of(self, sheet_id: str, n: int) -> dict | None:
        """One retained version's record."""
        sheet = self._sheets.get(sheet_id)
        return next((v for v in sheet["versions"] if v["n"] == n), None) if sheet else None

    def natural_size(self, sheet_id: str, n: int) -> dict | None:
        """The natural box of one version's content, or None if it has none
        or it cannot be read."""
        return self._fact(sheet_id, n, "size", natural_size)

    def pages(self, sheet_id: str, n: int) -> list[dict] | None:
        """The size of each page of a PDF, or None for anything else."""
        def read(kind, data):
            try:
                return render.pdf_pages(data) if kind == "pdf" else None
            except render.PdfUnreadable:
                return None
        return self._fact(sheet_id, n, "pages", read)

    def moves(self, sheet_id: str, n: int) -> bool:
        """Whether one version is an SVG or a PNG that is animated."""

        def read(kind: str, data: bytes) -> bool:
            if kind == "png":  # it says so ahead of its pixels
                return b"acTL" in data[: data.find(b"IDAT")]
            return kind == "svg" and bool(_MOVES.search(data))

        return bool(self._fact(sheet_id, n, "moves", read))

    def in_file(self, sheet_id: str, n: int, anchor: dict | None, made_on: int) -> dict | None:
        """The lines, or pages, of one version that an anchor made on another
        falls on. None when it names none: a picture has no lines, and words
        that are gone are nowhere, though the same ones be somewhere else."""
        shape = anchor and anchor_shape(anchor)
        if shape == "box":
            pages = self.pages(sheet_id, n)
            return pages and passage.on_pages(pages, anchor)
        if shape is None or shape == "passage" and not self._is_in(sheet_id, n, anchor, made_on):
            return None
        key = json.dumps(anchor, sort_keys=True)
        return self._fact(
            sheet_id, n, key, lambda kind, data: passage.in_file(kind, data, self._letters(sheet_id, n), anchor)
        )

    def _letters(self, sheet_id: str, n: int) -> tuple | None:
        """One version as passages are looked for in it."""
        return self._fact(sheet_id, n, "letters", passage.read)

    def open_on(self, sheet: dict, comment: dict) -> list[int]:
        """The retained saves a comment counts on, which is none once it is
        resolved.

        A question counts on the save it was asked on and every later one, and
        so does any comment until an agent has read it: a save made before
        then is no answer to it. After that a plain comment on a figure is
        met by the next save, because a figure drawn again is a new figure. A
        document saved again is the same document with a line changed, so a
        comment on words, or on a thing on a page, goes on counting for as
        long as that is there to be about.
        What the file never had in it, because a script put it on the page,
        cannot be seen to go, and is the user's to resolve."""
        if comment["resolved_at"] is not None:
            return []
        made_on, anchor, given = comment["version"], comment["anchor"], comment["given_version"]
        later = [v["n"] for v in sheet["versions"] if v["n"] > made_on]
        if comment["kind"] != "question" and given is not None:
            unmet = [n for n in later if n <= given]
            if anchor is None or anchor_shape(anchor) == "box":
                later = unmet
            elif self._is_in(sheet["id"], made_on, anchor, made_on):
                gone = (i for i, n in enumerate(later) if not self._is_in(sheet["id"], n, anchor, made_on))
                later = later[: max(len(unmet), next(gone, len(later)))]
        return [v["n"] for v in sheet["versions"] if v["n"] == made_on] + later

    def _is_in(self, sheet_id: str, n: int, anchor: dict, made_on: int) -> bool:
        def read(kind, data):
            return passage.is_in(data, self._letters(sheet_id, n), self._letters(sheet_id, made_on), anchor)

        return bool(self._fact(sheet_id, n, ("is in", json.dumps(anchor, sort_keys=True), made_on), read))

    def moved(self, sheet: dict, comment: dict) -> dict[int, dict | None]:
        """Where a box on a PDF is on the versions it counts on whose pages are
        not the ones it was drawn on: a fraction of a stack of ten pages is
        somewhere else on a stack of eleven. None where its page is gone."""
        anchor = comment["anchor"]
        was = self.pages(sheet["id"], comment["version"])
        if anchor is None or anchor_shape(anchor) != "box" or not was:
            return {}
        stacks = {n: self.pages(sheet["id"], n) for n in self.open_on(sheet, comment)}
        return {n: passage.same_place(anchor, was, now) for n, now in stacks.items() if now and now != was}

    # -- comments ---------------------------------------------------------

    def _viewed(self, sheet: dict, save) -> dict:
        """The record of the save that was on screen, or of the latest."""
        if save is None:
            return sheet["versions"][-1]
        if type(save) is not int:
            raise CommentError("save must be the number of a retained save")
        for record in sheet["versions"]:
            if record["n"] == save:
                return record
        raise CommentError("that save is no longer retained")

    def add_comment(self, sheet_id: str, anchor, text, save=None) -> dict:
        """Pin a comment on the save on screen, which makes a version of it.

        Not refused while an agent is at work. The page starts none then, and
        one the user was already writing when the work began has to be kept."""
        kind, text = check_comment(text)
        anchor = check_anchor(anchor)
        with self._lock:
            sheet = self._live(sheet_id)
            viewed = self._viewed(sheet, save)
            file_kind = Path(viewed["file"]).suffix.lstrip(".")
            if anchor is not None and anchor_shape(anchor) not in ANCHORS[file_kind]:
                raise CommentError(
                    f"a comment on a .{file_kind} sheet can be pinned to the whole sheet or to "
                    f"{' or '.join(sorted(ANCHORS[file_kind]))}, not to a {anchor_shape(anchor)}"
                )
            taken = {c["id"] for c in sheet["comments"]}
            cid = secrets.token_hex(4)
            while cid in taken:
                cid = secrets.token_hex(4)
            # Never one there has been: an agent may be about to answer it.
            sheet["numbered"] += 1
            sheet["comments"].append(
                {
                    "id": cid,
                    "number": sheet["numbered"],
                    "kind": kind,
                    "version": viewed["n"],
                    "anchor": anchor,
                    "text": text,
                    "created_at": time.time(),
                    "resolved_at": None,
                    "resolved_version": None,
                    "given_version": None,
                    "replies": [],
                }
            )
            self._mark(sheet, viewed["n"])
            sheet["updated_at"] = time.time()
            self._save()
            return dict(sheet)

    def reply_to_comment(self, sheet_id: str, comment_id, author, text, save=None) -> dict:
        """Add to a question's thread. Only an open question has one: this is
        the one place an agent writes on the desk, and it is answering."""
        author = check_author(author)
        text = check_text(text)
        with self._lock:
            sheet = self._live(sheet_id)
            comment = self._comment(sheet, comment_id)
            viewed = self._viewed(sheet, save)
            if comment.get("kind") != "question":
                raise CommentError(f"comment {comment_id!r} is not a question; only a question has a thread")
            if comment["resolved_at"] is not None:
                raise CommentError(f"question {comment_id!r} is resolved; nothing more goes in its thread")
            comment["replies"].append(
                {"author": author, "text": text, "version": viewed["n"], "created_at": time.time()}
            )
            if author == "user":
                self._mark(sheet, viewed["n"])
                comment["given_version"] = None  # there is more of it to read
            sheet["updated_at"] = time.time()
            self._save()
            return dict(sheet)

    def resolve_comment(self, sheet_id: str, comment_id, save=None) -> dict:
        with self._lock:
            sheet = self._live(sheet_id)
            comment = self._comment(sheet, comment_id)
            viewed = self._viewed(sheet, save)
            if comment["resolved_at"] is None:
                comment["resolved_at"] = time.time()
                # What the user was looking at when they said it was met.
                comment["resolved_version"] = viewed["n"]
                self._mark(sheet, viewed["n"])
                sheet["updated_at"] = time.time()
                self._save()
            return dict(sheet)

    def remove_comment(self, sheet_id: str, comment_id) -> dict:
        with self._lock:
            sheet = self._live(sheet_id)
            comment = self._comment(sheet, comment_id)
            sheet["comments"].remove(comment)
            # A save only this comment named is no longer held past the cap.
            self._evict(sheet)
            sheet["updated_at"] = time.time()
            self._save()
            return dict(sheet)

    def _live(self, sheet_id) -> dict:
        sheet = self._sheets.get(sheet_id) if isinstance(sheet_id, str) else None
        if sheet is None:
            raise CommentError(f"no sheet {sheet_id!r} on this desk")
        if sheet["trashed"]:
            raise CommentError(f"sheet {sheet_id!r} is in the trash; restore it first")
        return sheet

    @staticmethod
    def _comment(sheet: dict, comment_id) -> dict:
        for comment in sheet["comments"]:
            if comment["id"] == comment_id:
                return comment
        raise CommentError(f"no comment {comment_id!r} on sheet {sheet['id']!r}")

    # -- trash and tombstones ---------------------------------------------

    def trash(self, sheet_id: str) -> dict | None:
        """Tombstone a source path: it stops being watched and a later file
        change will not bring it back."""
        with self._lock:
            sheet = self._sheets.get(sheet_id)
            if sheet is None:
                return None
            sheet["trashed"] = True
            sheet["updated_at"] = time.time()
            self._save()
            return dict(sheet)

    def restore(self, sheet_id: str) -> dict | None:
        with self._lock:
            sheet = self._sheets.get(sheet_id)
            if sheet is None:
                return None
            sheet["trashed"] = False
            sheet["updated_at"] = time.time()
            self._save()
            return dict(sheet)


def _short(value, limit: int = 120) -> str:
    """A path short enough to put in an error message."""
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"


def _readable_sheet(record) -> dict | None:
    """One sheet record from the index, or None if too little of it survived."""
    if not isinstance(record, dict):
        return None
    if not isinstance(record.get("id"), str) or not isinstance(record.get("source_path"), str):
        return None
    if not isinstance(record.get("kind"), str) or not isinstance(record.get("versions"), list):
        return None
    versions = [
        v
        for v in record["versions"]
        if isinstance(v, dict)
        and isinstance(v.get("n"), int)
        and not isinstance(v.get("n"), bool)
        and isinstance(v.get("file"), str)
    ]
    if not versions:
        return None
    # Anything else on the record is left alone, so that a sidecar added later
    # survives a round trip through a version of the desk that predates it.
    record = dict(record)
    record["versions"] = versions
    # From when every save was a version, whose number was the save's.
    marked = record.get("marked")
    if not isinstance(marked, list) or not all(type(n) is int for n in marked):
        marked = range(1, versions[-1]["n"] + 1)
    record["marked"] = list(dict.fromkeys(marked))
    work = record.get("working")
    ok = isinstance(work, dict) and work.get("why") in ("saved", "feedback") and type(work.get("at")) is float
    record["working"] = work if ok else None
    comments = record.get("comments")
    record["comments"] = [
        c for c in (_readable_comment(c) for c in (comments if isinstance(comments, list) else []))
        if c is not None
    ]
    # What the user spoke on is a version, also when an older desk, which does
    # not say so, is where they spoke.
    said = {n for c in record["comments"] for n in (c["version"], c["resolved_version"])}
    said |= {r["version"] for c in record["comments"] for r in c["replies"] if r["author"] == "user"}
    record["marked"] += sorted(said - {None, *record["marked"]})
    # One from before numbers were kept has the one it was shown with: its place.
    last = 0
    for comment in record["comments"]:
        last = comment["number"] = max(comment["number"], last + 1)
    numbered = record.get("numbered")
    record["numbered"] = max(last, numbered if type(numbered) is int else 0)
    record["trashed"] = bool(record.get("trashed"))
    origin = record.get("origin")
    record["origin"] = origin if isinstance(origin, str) and _ORIGIN.match(origin) else None
    for stamp in ("created_at", "updated_at"):
        value = record.get(stamp)
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
        record[stamp] = float(value) if ok else 0.0
    return record


def _readable_comment(record) -> dict | None:
    """One comment off the index, or None if too little of it survived.

    A damaged comment is dropped the way a damaged version is: the sheet
    still starts with the rest."""
    if not isinstance(record, dict):
        return None
    if not isinstance(record.get("id"), str) or not record["id"]:
        return None
    version = record.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return None
    if not isinstance(record.get("text"), str) or not record["text"].strip():
        return None
    try:
        anchor = check_anchor(record.get("anchor"))
    except CommentError:
        return None
    resolved = record.get("resolved_at")
    if resolved is not None and (isinstance(resolved, bool) or not isinstance(resolved, (int, float))):
        return None
    created = record.get("created_at")
    ok = isinstance(created, (int, float)) and not isinstance(created, bool)
    # Stamped on resolve. A comment resolved before the store did that has none.
    on = record.get("resolved_version")
    if isinstance(on, bool) or not isinstance(on, int) or on < 1 or resolved is None:
        on = None
    # From before the desk was told when an agent read one: it went with its
    # own version, read or not.
    given = record.get("given_version", version)
    if given is not None and type(given) is not int:
        given = version
    # A comment from before there were questions is a plain comment.
    kind = record.get("kind")
    if kind not in ("comment", "question"):
        kind = "comment"
    replies = record.get("replies")
    number = record.get("number")
    return {
        "id": record["id"],
        "number": number if type(number) is int else 0,
        "kind": kind,
        "version": version,
        "anchor": anchor,
        "text": record["text"],
        "created_at": float(created) if ok else 0.0,
        "resolved_at": float(resolved) if resolved is not None else None,
        "resolved_version": on,
        "given_version": given,
        # Only a question has a thread; a damaged reply is dropped alone.
        "replies": [
            r for r in (_readable_reply(r) for r in (replies if isinstance(replies, list) else []))
            if r is not None
        ] if kind == "question" else [],
    }


def _readable_reply(record) -> dict | None:
    if not isinstance(record, dict):
        return None
    if record.get("author") not in AUTHORS:
        return None
    if not isinstance(record.get("text"), str) or not record["text"].strip():
        return None
    version = record.get("version")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        return None
    created = record.get("created_at")
    ok = isinstance(created, (int, float)) and not isinstance(created, bool)
    return {
        "author": record["author"],
        "text": record["text"],
        "version": version,
        "created_at": float(created) if ok else 0.0,
    }
