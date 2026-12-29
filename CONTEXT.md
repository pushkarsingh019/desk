# Context

Domain glossary for Desk. These words mean exactly this and nothing else. Use
them in code, tests, commits, and tickets; do not introduce synonyms.

## Nouns

**Desk** — a bounded pannable, zoomable slab, 4800 × 3200 desk units, seen
from directly above. Not a board, not a canvas, not a workspace. A user may
keep several, each with a name, and exactly one of them is **current**: the
one the page shows and the one everything lands on. The first is called
`main`.

**Sheet** — one file on the desk: a **figure** (SVG, PNG, a one-page PDF) or a
**document** (markdown, HTML, a longer PDF). A sheet has a position, a size, a z-order,
and an ordered list of versions. It is the unit the user drags, resizes, piles,
and trashes.

**Version** — one revision of a sheet's content. Publishing the same source path
again appends a version; it never creates a second sheet. The last 20 are
retained, and so is any older one a comment names: the version it was made
on, and the version it was resolved on.

**Comment** — a note the user pins on a sheet, in the fullscreen view, with an
**anchor**. It is a record on the sheet,
not layout, and it names the version it was made on. A comment is **open**
until the user resolves it; it belongs to its original version and rides with the sheet through new versions,
the trash, and a restart. One on a passage or an element is also open on each
later version until what it is on is gone. Only the user writes one. A comment is either a
plain comment, which asks for a change, or a **question**.

**Anchor** — what a comment is pinned to. A **box**: a rectangle of a figure
or a PDF's page, or a point, which is a rectangle of no size. A **passage**:
words the user selected, in a document or a PDF. An **element**: one thing on
an HTML or markdown page, and a box on it. Or nothing, which is the whole
sheet.

**Question** — a comment the user began with `#question`: something asked
about the figure rather than wanted of it. It is kept open across new
versions, counted and shown on every version from the one it was asked on
until the user resolves it, and it has a **thread**: the replies under it, in
order, each by the user or by the agent. Only a question has a thread. The
`#question` tag is not part of its text.

**Feedback** — what is waiting on a sheet's latest version: the comments and
questions open on it. The agent reads it back with `desk feedback`: where each
one is — the lines or the page of a passage, and its words; the fractions and
pixels of a box — what it says, and, for a question, its
thread so far. Feedback reaches the agent only when the user asks for it:
by typing `/desk feedback`, or by pressing **feedback** on the sheet, which
wakes an agent holding `desk feedback --wait`. Resolved comments are not
feedback.

**Store** — the desk's own copy of every published file. Publishing copies the
file in. The desk never reads the user's original file at render time, so
deleting or clobbering the source cannot damage a sheet.

**Source path** — the absolute filesystem path a sheet was published from. This
is the sheet's *identity*: same path means same sheet, forever.

**Origin** — the machine a sheet was sent from, when that is not this one,
named by its tailnet machine name, or its hostname when it has no tailnet. A
sheet with an origin is a copy: this desk
cannot watch the file it came from, and only the next send from the same
origin adds a version. A sheet published here has no origin.

**Inbox** — the strip at the edge of the desk where new sheets land. A sheet in
the inbox has not been placed. Nothing leaves the inbox except by the user
dragging it out.

**Pile** — a user-formed stack of sheets. Created by dragging one sheet onto
another, fanned open by clicking, disassembled by pulling a sheet out.

**Tombstone** — the record that a source path was trashed. A tombstoned path is
no longer watched and will not be re-created by a file change. An explicit
publish clears it.

**Floor** — what lies past the desk's edge. Nothing is ever placed on the
floor; it exists so that an edge reads as an edge.

**Skin** — one of the desk's materials: `day` or `night`. A skin sets colour,
light, and which props are present, and nothing else. It cannot move a sheet,
change a gesture, or alter the desk's geometry. Which skin is showing is a
property of the browser, not of the desk, so it never reaches the server.

**Home** — a desk's origin viewport, restored by the `0` key. Each desk has
its own.

## Verbs

**Publish** — hand a file to the desk. Known source path → new version on the
existing sheet, position and size untouched. Unknown source path → new sheet in
the inbox.

**Present** — what the *user* does by typing `/desk`. Resolves a file, then
publishes it. The user presents; the system publishes.

**Send** — present a file to someone else's desk: `/desk fig.svg --to <their
machine>`. The file's bytes travel; the receiving desk publishes them as a
sheet whose identity is the origin plus the source path there, so sending the
same file again updates that sheet in place. The sender's authority ends at the
recipient's inbox, exactly as an agent's does.

**Watch** — observe a source path for changes. Watching is implicit: publishing
a path subscribes to it. There is no watch registry, no configured directory,
and no way for an unpublished file to reach the desk.

**Place** — move a sheet from the inbox onto the desk. Only the user places.
Nothing auto-places, auto-tiles, or reflows.

**Switch** — make another desk current. Only the user switches, on the page.
Every desk stays watched whether or not it is current; switching changes
where the next sheet lands and what is on screen, and nothing else.

**Resolve** — what the *user* does to a comment that has been dealt with, or
a question that has been answered. The
comment stays on the sheet, closed, naming the version that was on screen.
Only the user resolves, and only the user removes; the agent never does either.

**Answer** — what the *agent* does to an open question, with `desk answer`:
one reply in its thread. The one thing an agent writes on the desk. It cannot
answer a plain comment or a resolved question, and answering resolves
nothing; the user follows up in the thread, or resolves it, on the page.

**Export** — what the *user* does with `desk export` to take a sheet's
comments, open and resolved, and its retained versions off the desk as a
directory another agent can read without it. A read: it never changes the
desk. The only words in it an agent wrote are its answers, in the threads
of questions.

## Load-bearing rules

1. **Sheet identity is the absolute source path, on the machine the file lives
   on.** A sheet published here is its path; a sheet sent from elsewhere is its
   origin plus its path there. This one rule is what makes update-in-place the
   default with zero agent cooperation, and it is why the watch registry, drop
   directory, flood cap, and inbox overflow logic do not exist.

2. **Layout authority is exclusively the user's.** The agent cannot specify
   position, size, or grouping. Its authority ends at the inbox. The agent
   may read feedback, and it may answer a question in its thread, and that
   is the whole of what it writes on the desk: it never adds, resolves, or
   removes a comment, and its answer lands under the user's question, never
   on the figure.

3. **Updates never steal attention.** A sheet updating swaps its image and
   paints a brief highlight ring. No movement, no scroll, no focus change, no
   reflow.

4. **The server runs on the same machine as the agent.** Watching is a
   filesystem operation. The *user* may watch from anywhere on the tailnet. A
   sent sheet is a copy of a file on another machine, which is exactly why it
   is never watched.

5. **The desk has edges.** Panning stops at them and sheets clamp to the slab;
   nothing is ever placed on the floor. This replaced the infinite canvas
   deliberately — an edge is a landmark, which a featureless infinite plane
   never gave us. The cost is real and accepted: a full desk must be curated
   with piles and the trash, not escaped from.
