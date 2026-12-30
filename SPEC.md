# Spec: Desk — a visuo-spatial sketchpad for agent-produced figures

## Problem Statement

I run coding agents over SSH on scientific work. The code they write produces
figures — usually SVG, sometimes PNG or a self-contained HTML plot. Right now
there is no good way for me to actually *look* at them.

The options all fail:

- The figure is written to a file on the remote machine. My eyes are on a
  different machine. `scp`-ing each one by hand is friction I pay on every
  iteration.
- The agent describes the plot in text. This is useless — the entire point of a
  plot is that it is not text.
- Artifacts or the Claude web app would show it side by side, but I do not want
  to work there; I work in a terminal over SSH.
- Opening it in Preview only works when the agent is on the machine my eyes are
  on, which is exactly the case I do not have.

There is a second failure that only shows up during iteration. When the agent is
refining a figure — fix the axis, rescale, re-fit — I want to keep staring at
one spot on screen while the picture underneath me updates. Every existing
option makes me re-find the figure after every single run.

And a third: figures accumulate. A session produces a dozen, of which three
matter and I want them in view together, arranged the way *I* arranged them, not
in a scrolling feed sorted by mtime.

## Solution

A single web page — my desk — served from `pushkar-studio` and reachable over my
tailnet.

I type `/desk` in Claude Code. The figure the agent just made appears on the
desk. I look at it in my browser.

The desk behaves like a physical desk. Sheets sit where I put them. I drag them
around, resize them, pile them at the edge, throw them away. Nothing moves
unless I move it.

When the agent re-runs the script that made a figure, that sheet updates **in
place** — same position, same size, no scroll jump, no reflow. A pencil
writes on its margin while the agent is at it, and a brief highlight ring tells
me it is ready. I can keep my eyes fixed on it while the
agent iterates.

## User Stories

1. As a scientist working over SSH, I want to type `/desk` and have the figure the agent just produced appear on a web page, so that I can look at it without leaving my terminal workflow.
2. As a scientist, I want `/desk` with no arguments to present the most recent figure produced in this session, so that I don't have to type or remember a path in the common case.
3. As a scientist, I want to optionally pass a path (`/desk path/to/fig.svg`), so that I can disambiguate when the session produced several figures.
4. As a scientist, I want SVG figures to render crisply at any zoom level, so that I can inspect fine detail in vector plots.
5. As a scientist, I want PNG figures to render, so that raster output from libraries that can't emit vector works too.
6. As a scientist, I want self-contained HTML plots (plotly, bokeh, altair) to render and stay interactive, so that anything I can't view natively still has a path onto the desk.
7. As a scientist, I want markdown files to render as sheets, so that a written summary can sit next to the figure it describes.
8. As a scientist, I want one page at one URL for all my work, so that there is one place to look — even once that page can show more than one desk (story 42).
9. As a scientist, I want the desk to be a bounded pannable, zoomable slab with visible edges, so that it reads as a real desk seen from above and its edges give me a landmark to navigate by.
10. As a scientist, I want a key that snaps the view back home, so that I can always recover my bearings after panning away.
11. As a scientist, I want a zoomed-out overview, so that I can find something I placed a while ago.
12. As a scientist, I want to drag a sheet to any position on the desk, so that the layout reflects how I think about the figures.
13. As a scientist, I want to resize a sheet by dragging its corner, so that important figures can be large and reference figures small.
14. As a scientist, I want sheet positions and sizes to persist to disk, so that my desk survives a server restart or a machine reboot.
15. As a scientist, I want to double-click a sheet to blow it up fullscreen with pan and zoom, so that I can actually read a dense figure.
16. As a scientist, I want to dismiss the fullscreen view and find the desk exactly as I left it, so that enlarging is non-destructive to my layout.
17. As a scientist, I want newly presented sheets to land in an inbox strip at the edge of the desk, so that they never cover or displace something I positioned by hand.
18. As a scientist, I want to drag a sheet out of the inbox onto the desk, so that placement is always my decision.
19. As a scientist, I want to drag one sheet onto another to form a pile, so that shoving a group aside is one gesture instead of many.
20. As a scientist, I want to click a pile to fan it open, so that I can see what's in it without disassembling it.
21. As a scientist, I want to pull a single sheet back out of a pile, so that piles are not a trap.
22. As a scientist, I want to throw a sheet away, so that the desk doesn't accumulate junk forever.
23. As a scientist, I want a thrown-away sheet to NOT come back when the script that made it re-runs, so that discarding actually means something.
24. As a scientist, I want a trash corner I can restore from, so that discarding is recoverable when I change my mind.
24a. As a scientist, I want to clear the whole desk in one action, so that starting fresh does not mean trashing sheets one at a time.
25. As a scientist, I want re-presenting the same file path to update the existing sheet rather than create a second one, so that the desk doesn't fill with near-identical copies.
26. As a scientist, I want a sheet to update automatically when its source file changes on disk, so that re-running a plotting script requires no second command.
27. As a scientist, I want an updating sheet to keep its exact position and size, so that I can stare at one spot while the agent iterates.
28. As a scientist, I want a brief highlight ring when a sheet is ready to look at, so that I notice the change without being interrupted by it.
29. As a scientist, I want updates to never steal focus, scroll the page, or reflow the layout, so that my attention stays where I put it.
30. As a scientist, I want the desk to copy each figure into its own store, so that a later `rm -rf` of my output directory doesn't gut my desk.
31. As a scientist, I want previous versions of each sheet retained, so that "what did this look like before that change" is recoverable.
32. As a scientist, I want the desk to be reachable at a stable URL on my tailnet, so that I can open it from my MacBook while the agent works on studio.
33. As a scientist, I want no login, so that opening my desk is friction-free on a network that is already private.
34. As a scientist, I want the desk server to start automatically on boot, so that it is simply always there.
35. As a scientist, I want `/desk` to start the server if it isn't running, so that a cold machine still works on the first try.
36. As a scientist, I want `/desk` to report the desk URL after presenting, so that I know where to look.
37. As a scientist, I want `/desk` to fail loudly if the server can't be reached, so that the agent can't tell me it showed me something it didn't.
38. As a scientist, I want `/desk` to be user-invoked only, so that the model never puts things on my desk on its own initiative.
39. As an agent, I want presenting a figure to be a single command with an optional path, so that I get it right on the first attempt without flag soup.
40. As a scientist, I want the browser to reconnect on its own if the server restarts, so that a stale tab doesn't silently stop updating.
41. As a scientist, I want to put a figure on a labmate's desk with `/desk path/to/fig.svg --to <their machine>`, so that showing someone a result is one command instead of a file transfer and a message.
42. As a scientist, I want more than one desk — one per paper, say — and to switch between them on the page, so that `/desk` lands on whichever desk I have out and the others keep their layouts untouched.
43. As a scientist, I want to pin a comment on a figure — on a region, a point, or the whole sheet — and see it stay there through new saves until I resolve it, so that what I think is wrong with a plot is recorded where it is wrong, not in a chat I will scroll away from.
44. As a scientist, I want to type `/desk feedback` and have the agent read my comments back — where each one is, in terms it can act on — fix the plotting code, and re-run it so the sheet updates under my comments, so that critiquing a figure is pointing at it rather than describing it, and the fix lands where I am already looking.
45. As a scientist, I want a **feedback** button on the sheet I am looking at, so that once my comments are pinned the agent that made the figure starts on them without my going back to the terminal to say so.
46. As a scientist, I want a **download** button on the sheet I am looking at that gives me the file exactly as it was published — the real SVG, PNG, or PDF, not a screenshot — so that the figure I approved on the desk is the one that goes into the slide or the manuscript.
47. As a scientist, I want to type `desk export` and get a directory holding every comment I ever pinned on my figures, open and resolved, with the figure as it was when I pinned each one and as it was when I resolved it, so that what I said about a hundred plots is a record I can hand to a different agent to learn from, or distil into a skill, rather than something that evaporated with the chat.
48. As a scientist, I want to pin a **question** on a figure — a comment that starts with `#question` — that stays on it through every save until I resolve it, and to get the agent's answer back in a thread under it, so that "is this the raw trace or filtered?" is asked where I am looking and answered where I asked, rather than being wiped by the next re-run or buried in the chat.
49. As a scientist, I want markdown, PDFs, and HTML pages read and commented on as what they are — at a size I can read, by selecting the words I mean — so that a plan or a manuscript gets on the desk what a plot gets, and the agent gets a line number rather than a rectangle.
50. As a scientist, I want to see when an agent is still working on a sheet, not be able to comment on it until it is done, and have version numbers count what I have judged rather than what the agent tried on the way, so that I never give feedback on something half done and "v3" means the third thing I looked at.

## Implementation Decisions

*This section describes the deployment it was written for — one machine,
`pushkar-studio`, on a tailnet. The hostnames are that deployment, not a
requirement: what shipped installs on macOS or Linux, with or without
Tailscale. See `README.md` and `SETUP.md`. The decisions below stand as
recorded.*

**Deployment shape.** Single machine. The server, the file store, the watched
source files, and the coding agent all live on `pushkar-studio`. Development
happens there too — building anywhere else would require a deploy step this
design deliberately does not have. Confirmed environment: macOS 27, arm64,
system `python3` 3.9.6, no node, no `uv` yet.

**Runtime.** Python, installed and pinned via `uv` so the server runs in an
isolated environment without touching the system Python on a machine used for
science. Frontend is vanilla JS/CSS with no build step — the page is served
static and talks to the API.

**Process lifetime.** A launchd user agent keeps the server running across
reboots. Studio already runs several launchd agents, so a port that does not
collide with them must be chosen; `7777` is the default subject to that check.

**Network.** Plain HTTP bound to the Tailscale interface, browsed at
`http://<machine>.<tailnet>.ts.net:7777`. No TLS, no tokens. Tailscale is
the authentication boundary. HTTPS via `tailscale serve` was considered and
dropped: it existed only for iPad Safari, mobile is out of scope, and the
`tailscale` CLI is not on studio's non-interactive PATH.

**Modules.**

- *Store* — owns the content store and sheet records. Publishing copies the file
  in (never references it in place) and appends a save. Owns trash,
  tombstones, and the comments on a sheet. Retains the last 20 saves per
  sheet, plus any older one a comment names or the user kept.
- *Layout* — owns desk state: position, size, z-order, pile membership, inbox
  membership, home viewport. Pure state transitions, persisted as JSON.
- *Watcher* — watches source paths that have been published at least once,
  debounced ~300ms so a `savefig` is ingested once it has stopped writing. Some
  tools empty a file and take seconds to fill it, so an empty file is never a
  save: the watcher waits for the next change, and a publish is refused.
- *HTTP API* — publish endpoint, desk state read/write, static assets, SSE stream.
- *Frontend* — canvas rendering and direct manipulation.
- */desk skill* — user-invoked Claude Code skill that resolves the target file
  and publishes it.

**Sheet identity is the absolute source path.** This one rule is load-bearing.
It makes update-in-place the default with zero agent cooperation, and it is what
allowed the watch registry, the drop directory, the flood cap, and the inbox
overflow logic to all be deleted from the design.

**Watching is implicit.** There is no watch registry and no configured
directories. Publishing a path subscribes to that path; nothing else on the
filesystem can ever reach the desk. This makes flooding structurally impossible
rather than something to defend against.

**Publishing is idempotent on path.** Known path → new save on the existing
sheet, unless its bytes are the ones the sheet has, position and size untouched. Unknown path → new sheet, placed in the
inbox, never auto-placed on the desk.

**Saves are the agent's, versions are the user's.** Story 50. Every save used to
be a version. Counted on the maintainer's own desk, four saves in ten came
within two minutes of the one before, an agent correcting itself, and comments
were being pinned on pictures already replaced. So the two were taken apart. A
**save** is one revision of the bytes: appended, never rewritten, with a content
URL of its own that is cached forever. A **version** is a save the user marked,
by commenting, resolving, replying, or pressing **keep**, and its number is its
place among the marked ones. Nothing an agent does can move it. The page and
every report speak in version numbers; saves appear only in the selector, below
the versions, by the time they were made. **Keep** replaced *start new version*,
which existed to get a clean number and which a save no longer needs. On disk a
save is still called a version, so that an older desk can read the record; a
sheet from before this keeps every number it had.

**A sheet being worked on takes no comments.** From a save the watcher took in,
or from when an agent reads feedback it had not read before, a sheet is *working*: a pencil
writes on its margin, its saves swap without a ring, and the page will not start
a comment. It ends when the agent says `desk done <path>` or presents it, when
the user clicks the pencil in the bar, or by itself five minutes after the last
save, fifteen after feedback was read and nothing saved. The limits are there
because an agent can forget or be stopped, and a sheet must not stay shut on its
account. `done` takes in the file first, since an agent says it before the
watcher has seen what the script wrote. The first landing of a sheet, an
explicit publish, and a sheet from another machine are never working, nor is one
whose file changed long before the desk saw it, while it was down. A comment
already being typed when work starts is finished and saved on the picture it was
begun on; that is why the page does the blocking and the server does not refuse.
Hooks into each harness, to learn when an agent's turn ends, were considered and
cut: one command works in all of them.

The pencil is animated with SVG's own attributes rather than CSS, since nothing
on the desk's moving surface may become a layer of its own, and it holds still
for a reader who asked for less motion.

**Sending to another desk.** `/desk <path> --to <machine>` puts a figure on
someone else's desk. The `desk` command reads the file and hands its bytes to
the desk on that machine over the same publish endpoint; nothing is started or
published locally, and if their desk cannot be reached the command fails
loudly. The sheet lands in the recipient's inbox with an *origin* — the
sending machine's tailnet name — and its identity is the origin plus the
sender's absolute path, so sending the same file again updates that sheet in
place while the same path from two machines stays two sheets. A sent sheet is
never watched: the file it came from is on another disk, and a file at the
same path on the recipient's machine is a different file. A relay that
forwarded every save from the sender's desk was designed and cut for
v1: it needs a registry of remote subscriptions, fails silently in the
background, and would resurrect a sheet the recipient had thrown away every
time the sender's script re-ran. Sending again is a deliberate act, and that
is what clears the tombstone. The perimeter is unchanged — the bind address,
no tokens — which now means a tailnet peer can put bytes on the desk, not only
name a file already on it. That is the feature, and it is why a desk bound to
localhost cannot receive.

**Several desks, one current.** Desks are named and live one directory each
under `<data>/desks/`; the directory listing is the registry, and
`current.json` names the one that is out. The page shows the current desk
and has a switcher; a `/desk`, a send, and a restore all land on the current
desk, because the command cannot see the page and the user should not have
to say twice which desk they mean. Sheet identity is per desk, so one file
can be a sheet on two desks, and every desk's files stay watched whether or
not it is on screen — a content URL therefore names its desk, since versioned
URLs are cached forever. Only the current desk's events reach the page; the
rest is in the state it fetches on switching. An empty desk can be removed;
the last one cannot. A data directory from before there were desks becomes
the `main` desk on first start, moved, not copied.

**Comments are records on the sheet, not layout.** A comment is `id`, the
`version` it was made on, an `anchor`, `text`, `created_at`, and
`resolved_at`, kept on the sheet record in `sheets.json` — exactly the
sidecar the "Deferred, not rejected" note below asked the store to leave room
for, and it needed no migration. The anchor is a rectangle in fractions of
the content's natural box, a point being a rectangle of zero size and the
whole sheet being no anchor at all, or it is words, or a thing on a page
(story 49, below); nothing the browser measured is stored,
so a pin lands on the same spot of a new save, and a comment made on a
sheet sent from elsewhere stays here. A PDF's natural box is in its own
points, a many-page file being its pages stacked. A save
resolves nothing. Only comments open on the save being viewed show as pins, and
the fullscreen selector revisits retained ones and their comments. Until an
agent has read a comment it is open on every later save, because a save made
before then cannot be an answer to it; `desk feedback` tells the desk which
comments it printed, and the comment keeps that as `given_version`. From then on
the rules below apply. With `--all` the agent is looking round, and with `--then`
it has not read anything yet, so neither is recorded.
Adding and resolving from the page names the save being viewed. Badges
and agent feedback count only comments open on the latest save.
A version a comment names is not evicted while the comment
exists (story 47); one evicted before that rule, the comment still names.
Every add, resolve, and remove emits `sheet.changed` carrying the
sheet and no layout, so every open page redraws its pins and nothing can
move. The pins themselves are the one accepted exception to "nothing paints
over a figure": small numbered circles and a thin outline, in fullscreen
only. On the desk a sheet shows only a count of its open comments on its
paper margin. What stayed cut: agent-authored text and replies, except
the one case of a question's thread below (story 48); freehand (an agent
cannot read a squiggle). A comment keeps the number it was given, and no other
on its sheet is ever given that one: the agent answers by number, and the user
may have removed something since the agent read them.

**Feedback is read, never pushed.** `desk feedback [path] [--all] [--json]`
prints every open comment on one sheet, or on the sheets the agent put up,
with where each one is three ways: a cell of a three-by-three grid in words, the anchor as
fractions, and the anchor in pixels against the current version — and
against the version it was made on while that is retained. Words are given as
themselves, with their lines or their page instead (story 49). The pixels come
from a natural size the server reads from the stored bytes at report time
(PNG from the IHDR chunk; SVG from `width`/`height` when they are plain
pixels, otherwise the `viewBox`, which is the coordinate system an agent
reading the file will find) and carries in the sheet JSON; the command
measures nothing itself, and when there is no size it gives fractions, says
why, and still exits 0. It never starts the server. **Its default scope is what the agent just put
up.** A desk holds many figures from many sessions, and the comments waiting
for an agent are on the ones it made, so bare `desk feedback` has the same
scope as bare `desk present`: the sheets whose files are under the directory
the agent is working in, newest first. A sent sheet is never in that scope,
its path being on another machine. `--all` is the whole desk, for when the
user asks about it. `desk present` says when
the sheet it just presented has open comments, in a third line that names
the command to run, and never when sending with `--to`, because comments
never travel back to the sender. The `/desk` skill is where this becomes a
loop: on that third line the agent runs `desk feedback` before anything
else, restates each comment as one concrete change to the plotting code,
makes it, re-runs the script so the watched sheet updates in place, and
tells the user to look and resolve what is fixed. A sheet with an origin is
a copy whose script is elsewhere, so its feedback is reported, not acted on.
What stayed cut: read-back in the other direction (the agent never learns
whether the user looked), anything model-invoked, and agent-authored text,
with one exception — the agent reads comments and never writes, resolves,
or removes one, and it replies only in a question's thread (story 48).
Layout authority stays the user's; so does the last word on a figure.

**The feedback button is the user asking, from the page.** Story 45. The
browser talks only to the desk, and no harness lets a page put words in a
chat, so the button does not run anything: it tells the desk, and the desk
wakes whoever is listening. Listening is `desk feedback --wait [path]`, the
same command held open — a long poll on `/api/feedback/wait` with the same
scope as a bare `desk feedback`, answered with the sheet when the button is
pressed on one in scope, or with nothing after its time is up. The page's
`POST /api/feedback` says how many waiters it woke, and the button reports
that honestly: "sent to your agent", or "no agent is waiting" with the
command copied to the clipboard, which is the fallback that always works.
Who listens is the harness's business and lives in the skill, not the
server: an agent whose harness wakes it when a background command exits runs
the wait itself after every `desk present`; one whose harness cannot hands
the report to a command of its own with `--then`, which pushes a prompt into
the session the harness's way. Waiting writes nothing until there is a report
to print, and then only that it was read, and it is
the one thing here the agent starts on its own: the wait is the agent's to
hold, the ask is the user's to make, and nothing arrives until they do.
What stays cut: the desk learning which session presented a sheet, which the scope rule
makes unnecessary, and any channel by which the desk reaches an agent that
is not already listening.

**Download is the store's copy, untouched.** Story 46. The store already
holds every published file byte for byte; the download button hands that
copy back under the file's own name, through the versioned content URL
with `?download`, which answers with `Content-Disposition: attachment`.
Nothing is rendered or resampled on the way out: markdown comes back as
markdown, not as the page the sheet shows, and an unreadable file comes
back as its own bytes, not the error page. It shows on every sheet, sent
ones included — a copy is what the user wants to take away. What downloads is
the save on screen.

**Export is the user's record of the critique, off the desk.** Story 47.
Comments are the only thing on the desk that are a judgement rather than a
picture, and given enough of them they are a dataset: what one person
pointed at, what they said, and what the figure looked like before and
after. `desk export [path] [--all] [--out DIR]` writes that to a directory
another agent can open without the desk: a `manifest.json`, the files of the
retained versions and the latest save byte for byte, and a one-page `README.md` that says how to
read it. It has the scope of `desk feedback`, exports every comment, open
and resolved — resolved ones being the interesting half of a record — and,
like `feedback`, it reads through the API, never starts the server, and
never writes to the desk. Two things in the store make the record whole.
`resolve` stamps the version on screen onto the comment as
`resolved_version`, the way `add` stamps `version`, so a resolved comment
reads as "on v*a* I pointed here and said this; by v*b* it was met." And a
version a comment names, made on or resolved on, is kept past the cap of
20: the cap exists to bound disk, a commented version is bounded by the
user's hand, and without this a session of twenty fixes evicts the
"before" picture before anyone thinks to export. The manifest never claims
a file it does not have: a version named by a comment from before this rule
is listed with `retained: false`. What is not in the bundle is the agent's
half — the change to the plotting code between the two versions — which
was never on the desk; that lives in whatever ran the agent. What stays
cut: agent-authored text beyond its answers in question threads, and a channel
from the bundle back into the desk. The `/desk` skill does not mention export; it
is the user's command, not part of the loop.

**A question is the comment that is not feedback on the figure.** Story
48. It rests on one observation: sometimes the user
looking at a figure has nothing to fix, only something to ask, and the
comment that carries the ask had the wrong lifetime. A plain comment is
about the version it was made on, so once an agent has read it the next save
starts clean and `feedback` counts only the latest — right for "the legend covers the data",
wrong for "is this the raw trace?", which the next re-run would hide
unanswered. So a comment the user begins with `#question` is stored with
`kind: "question"`, the tag stripped, and one rule changes for it: it is
open on the save it was asked on and every later one, until the user
resolves it. That one predicate (`open_on`, in the store) gives the badge, the feedback button, `present`'s third
line, and the report. A question has a `replies` thread, and the thread is
the one place an agent writes on the desk: `desk answer <path> <n> "..."`
posts `{"op": "reply", "author": "agent"}`, which the desk refuses on a
plain comment or a resolved question, so the agent still
cannot add, resolve, or remove anything, and its words land under the
user's question, never on the figure. The user follows up in the same
thread from the popover, and resolves it when they are done; the report
marks a question `(unanswered)` whenever the user had the last word. The
pin is a ring with a `?`, the same ink, so a thing asked reads differently
from a thing wanted. Export carries `kind` and `replies`. What stays cut:
agent-authored text anywhere else, the agent resolving anything, and
threads on plain comments — a change request is met in the plotting code,
not discussed.

**A document is commented on by its words.** Story 49. The desk was built
for figures, and a rectangle is the right way to point at one. It is the
wrong way to point at a sentence: a page has no fixed size to take a fraction
of, and "x 0.12–0.80" tells an agent nothing about a markdown file. So a
comment on markdown, HTML, or a PDF can be pinned to a *passage* — the words
selected, with a few from either side to tell one occurrence from another —
and on a page, to an *element*, for the chart or the button that has no words.
The server finds the passage in the stored file and reports it as lines, or
as a page of a PDF. It compares letters and digits alone, since that is all
the page and its source agree on, and does so when asked rather than when
the comment is made, so the page never says where anything is, only what was
selected. Words a script wrote are in no line, and the report says so.

*Which saves it is open on.* Once an agent has read it, a plain comment belongs
to the version it was made on. On a document that rule would lose comments: an agent edits the file
itself, one comment at a time, and each edit is a save, so the first fix
would hide the rest. A plain comment on a passage or an element is therefore
also open on each later save until what it is on is gone, which is what a
change to it looks like; a chart with no words that is drawn again at another
size is the same chart. Once gone it stays gone. What a script wrote was never
in the file, so no version of the file can be seen to have lost it, and a
comment on that is open until the user resolves it. One on a box or a whole
sheet behaves as it always has. A question's box on a PDF keeps to its page,
wherever a new save puts that page, and goes if the page does. The server
decides all of this (`open_on` and `moved`, on every comment) and the page
repeats nothing.

*Reading.* Enlarged, a figure is fitted to the window and the wheel zooms it.
A document is read: from the top, a readable width, the wheel scrolls, a pinch
zooms. A PDF is shown a page to a picture, each fetched as it comes into view,
with its words laid unseen over it to be selected. The line numbers down the
margin of a manuscript are not among its words, or one more sentence would
change what every comment below it is on. Every comment on a document, and on
words anywhere, is also a number in the bar, which goes to it. A save that
arrives while a comment is being written waits until it is written. On the desk
a PDF is its first page, and its margin says how many more there are.

*Across the fence.* A page in a frame keeps an origin of its own, so that
nothing an agent makes can reach the desk; that also stops the desk seeing
what was selected in it. The server adds a script (`frame.js`) to the end of
each page it shows in a frame, which reports the selection and draws the pins.
An element is found again by what it says or by its opening tag, since a page
restyles a button and draws a chart to the size of its window; and of several
by the words either side of it, then by where it was among the others of its
kind, since a page gains a card, and `failed` moves from one row to the next.
The desk treats what it hears as coming from a stranger: no message can save,
change, or remove a comment, and none is told what a comment says. The file
in the store, a download, and an export never have the script in them.

**Trash tombstones the path.** A trashed path stops being watched and will not
be re-created by a subsequent file change. An explicit `/desk` on that path
clears the tombstone and brings it back. Zombie sheets were identified as the
single most annoying possible bug in this system.

**Layout authority is exclusively the user's.** The agent cannot specify
position, size, or grouping. There is no auto-tiling and no reflow. The agent's
authority ends at the inbox.

**Rendering.** SVG and PNG as `<img>` — resolution-independent, and twenty
sheets stay smooth where inline SVG would mean 100k DOM nodes for a single dense
scatter. PDF rasterised server-side with pdfium (`pypdfium2`), a PNG to a page,
and shown the same way: the browser's own PDF viewer cannot take a pinned
comment. Self-contained HTML in a sandboxed iframe as the escape
hatch, and markdown rendered server-side into another, as GitHub's flavour,
which is what agents write. A content URL names the rendering as well as the
version, because it is cached for a year and the renderer is not.

**Zooming is stretched, then drawn.** Drawing a desk of scientific figures takes
a third of a second, and no zoom is smooth at that. Stretching the last drawing
of it takes nothing, and goes soft. So the desk, and an enlarged sheet, is two
elements (`zoom.js`): the outer one is moved and stretched every frame, and what
is on it is drawn again at the scale it is seen at — while the view is moving,
as often as goes unnoticed, and always when it stops. Then drawing is made
quick. Each figure on the desk is shown by a picture of itself, taken once in a
few sizes, until it is seen larger than 100%, when the figure takes over; there
are only ever a few of those in the window. A figure waits for its picture
rather than being drawn once for the screen and again for that. The pictures are
not drawn on the GPU, which is many times quicker and in Safari draws dense
lines too bold: a figure that looks wrong is worse than one that is late. An SVG
or a PNG that is animated has no picture, which would stop it. A page of a PDF is a
picture to begin with, so when it is looked at closer than that has pixels for,
the part of it in view is asked for again at the size it is seen at, and laid
over it. A PNG has the pixels it came with and no more.

**The desk is bounded.** 4800 × 3200 desk units on a featureless floor.
The first version had an infinite canvas and story 9 originally asked for one,
on the reasoning that the user should never run out of room. That was reversed once
the desk became literal: a surface seen from directly above has edges, and the
coffee has to stand on something. Panning stops with at most 160px of floor
showing, with no rubber-band — a bounce would imply the desk moved on its own,
and the grammar of this app is that nothing moves unless the user moves it.
Sheets clamp to the slab; paper does not hang off a desk. The accepted cost is
that a full desk must be curated rather than escaped from.

**Two skins, one structure.** The desk comes in `day` — an oak table in a
coffee shop, on a pale stone floor out of focus below it, by a big window — and `night` —
dark walnut under a single warm lamp that is a real object at a fixed spot on
the desk, so panning moves the pool with the wood. `desk.css` owns structure
and holds no colour of its own; `skins.css` holds nothing but colour, light,
and which props are on. Switching skins therefore cannot move a sheet or change
a gesture. The choice lives in `localStorage` and the server never learns about
it. A third skin was designed and cut for not being good enough.

**One material rule governs every skin: nothing paints over a figure.** Warm
light lives inside `#desktop`, which is behind every sheet, and every material
cue on a sheet lands on its 3px paper margin. A sheet in an unlit corner is not
dimmed — only its surround is. That is physically wrong and deliberate: the
figures are the point.

**The wood, the plants and the coffee are pictures.** They were drawn at
first, in CSS and SVG so that the repo held no pictures, and they looked it: a
grain like sand dunes, and clip-art leaves. Now the wood is photographed veneer
and the rest are renders of real models. Each is taken from directly above, once per skin, in that skin's own light and with its own
shadow. All the light on the desk comes from the upper left, on the props, the
paper and the slab's edge alike, because light that disagrees with itself is
what makes a picture of a desk look fake. The slab is one picture of the whole
desktop, so that no board repeats, with a small tile of pores over it to stay
crisp at 100%. There is no blending or masking in it, which Safari draws
slowly. `web/ASSETS.md` records where everything came from.

It is scenery, and it is kept quiet: the wood is low in contrast, the plants
stay in the corners the window crops, and nothing moves that did not move
before. A prop that is noticed before the figure is wrong, however good it
looks. A picture has one handle, a filter, which is how the cup goes cold.

**Connection state is the coffee, not a banner.** A mug at the near-right
corner steams while the SSE stream is live; when it drops the steam wafts away
over a second — a one-second blip must not flash at the user — and the coffee
goes cold and still. This is a quieter alarm than the red banner it replaces,
so an outage lasting 20s escalates the cup, and the same fact is carried in
words on an `aria-live` region throughout.

**Live updates over SSE**, not WebSocket — one-way is all that is needed and the
browser reconnects on its own. A sheet update swaps the image silently, and a
~600ms highlight ring is painted when the sheet is ready rather than on each
save. No movement, no scroll, no focus change.
The state carries a `boot` value minted once per server process; a page that
reconnects and sees a different one reloads itself, after any comment being
written is saved or cancelled, so an open tab never keeps running code the
server has since replaced.

**Invocation.** `/desk` is a user-invoked Claude Code skill; its frontmatter
must prevent model invocation. Bare `/desk` resolves the most recently modified
allowlisted figure produced in the session; an optional path overrides. It
auto-starts the server if the port is closed, prints the desk URL, and exits
nonzero on failure. A standalone CLI exists only if the skill genuinely requires
one to do its job — it is not a deliverable in its own right.

**File type allowlist:** `.svg`, `.png`, `.pdf`, `.html`, `.md`. Dotfiles and
`*_tmp*` are ignored.

## Testing Decisions

A good test here asserts external behavior only — what a user or an agent can
observe — and never reaches into internal state. No prior art exists; this is a
greenfield repo, so these tests establish the pattern.

**Two seams, both as high as possible.** The ideal is one; two is the floor
here, because the server and the direct-manipulation UI cannot share a single
honest seam.

*Seam 1 — the HTTP API.* Drive the whole server through it: publish, read desk
state, subscribe to SSE. This covers store, watcher, tombstones, and versioning
without a single unit test below it. Behaviors to cover:

- Publishing an unknown path creates a sheet in the inbox.
- Publishing a known path adds a save and leaves position and size untouched.
- Modifying a watched file on disk produces a new save and an SSE event.
- A rapid burst of writes to one file debounces into a single save.
- However often an agent saves, the version number stays; a comment, a resolve, a reply, and a keep each make a version.
- A watched save, and feedback being read, start work on a sheet; done, a present, and time end it.
- A comment nobody has read stays open through every save.
- An empty file never becomes a save, however long it stays empty.
- Publishing copies the file: deleting the source afterwards leaves the sheet intact.
- Trashing tombstones: a subsequent file change does NOT resurrect the sheet.
- An explicit publish of a tombstoned path restores it.
- Save retention caps at 20, and versions a comment names or the user kept stay past it.
- Disallowed extensions are rejected.

*Seam 2 — the layout model.* Extract desk state transitions (place, move,
resize, pile, unpile, trash, restore, inbox membership, z-order) as pure
functions over a plain state object, tested directly. The DOM layer stays thin
enough to need no tests of its own — this is the deliberate trade that avoids
introducing a browser-automation dependency.

**Not tested:** pixel rendering, drag physics, pan/zoom feel, launchd
integration. These are verified by looking at the thing.

## Out of Scope

Deliberately cut during design, each for a stated reason:

- **Captions, notes, and agent-authored text.** The agent shows a picture; it does not narrate. One exception since story 48: an answer in the thread of a question the user asked, and nowhere else.
- **Agent-authored clusters or grouping.** Layout is the user's alone.
- **Multiple desks** was cut here as "one desk", and reversed on request: story 42. What stays cut is any coupling between desks — no moving a sheet from one to another, no desk-of-desks, no per-desk address for sending.
- **Mobile and tablet.** Desktop browser only, despite the iPad being on the tailnet.
- **HTTPS, tokens, passwords, any auth.** Tailscale is the perimeter.
- **MCP server.** Binds to one client for no gain over a shell command.
- **Model-invoked presentation.** User types `/desk`; the model never fires it.
- **Read-back / acknowledgement.** Cut as "the agent learns nothing about whether the user looked", and reversed in one direction only: story 44, then story 45. The agent can read the user's comments when the user asks it to (`/desk feedback`, a `desk present` that reports open comments, or the feedback button on the sheet, which wakes a `desk feedback --wait`). What stays cut: the agent still learns nothing about whether the user looked, nothing reaches it unasked, and it cannot resolve. It does leave two marks, since story 50: which comments it has read, and that it is done. Neither is a judgement of whether a comment was met. It can reply in exactly one place, a question's thread (story 48).
- **Annotation and two-way feedback.** Cut as "storage should not preclude it later, but no code now", and reversed once the desk had proved it gets used: story 43. What stays cut is agent-authored text, save one kind — the agent never writes, resolves, or removes a comment, and replies only to a question, in its thread (story 48) — freehand drawing, and painting over a figure, except for the pins themselves.
- **Directory watching, watch registry, drop directory, inbox flood caps.** All obsoleted by implicit path watching.
- **A renderer for each format.** `.jsx`, `.ipynb`, `.docx`, and so on. A React component is source, not something to look at: showing one needs node, a bundler, and props the desk cannot invent. The agent that wrote it can build it into one HTML file, and an HTML sheet takes comments on its words and elements (story 49). The same goes for anything else: a new format is welcome as HTML.
- **A document viewer's furniture.** No outline, thumbnails, search, or comment sidebar, no typeset equations and no coloured code. The words are readable, selectable, and commentable; the rest is an editor's job.
- **Cross-machine watching.** A desk watches files on its own disk only. Sending (`--to`) puts a *copy* on another desk, updated when it is sent again and not before; the relay that would forward every save was cut as the zombie the trash exists to prevent. This narrows the original cut of "multi-machine publishing", reversed for one case: one person's figure on another person's desk.
- **3D and volumetric viewers.**

## Further Notes

**Co-location invariant (settled).** The desk server runs on the same machine as
the coding agent, because the agent and the files it produces are always on one
filesystem and watching is a filesystem operation. Today that machine is studio
for both; the user watches from a separate MacBook over the tailnet, which is
fine — only the *server* and the *files* must be co-located, not the server and
the eyes. Consequence: running an agent on another box (coffee, nairlab-server2)
requires a desk server on that box too. Without one, a sheet publishes once and
then silently stops updating — a failure mode that is hard to notice, since the
stale figure still looks like a figure. The one way across is `--to`: a copy,
sent by hand, that says on its face where it came from, so a stale one at
least looks like what it is.

**Accepted trade-off.** Slash-only invocation means an unattended long-running
job cannot leave its result on the desk for the user to find later. Nothing
lands until the user asks. This was chosen deliberately over model invocation.

**Deferred, not rejected — and then built.** Two-way annotation — drawing on a
figure and having the agent read the critique back — was identified during
design as the genuinely novel part of the idea and the strongest reason this
beats `scp`. It was out of scope for v1 only because the tool should prove it
gets used first, and the store was asked to keep sheet metadata extensible
enough that comments could be added as sidecar records later without
migration. It did, and they were: comments are records on the sheet (story
43), added without a migration. "Drawing" became a rectangle or a point, not
freehand, because an agent can act on a box and cannot act on a squiggle.
