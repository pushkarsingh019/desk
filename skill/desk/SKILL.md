---
name: desk
description: Put a figure or a document on the desk — the page where the user looks at what you make — or read the comments and questions the user pinned on one, and answer the questions.
disable-model-invocation: true
argument-hint: "[feedback] [path/to/figure.svg]"
allowed-tools: Bash(desk:*)
---

# Desk

Two things happen here, and the first word decides which:

- `/desk [path]` — **present** a figure, or a document. Run `desk present` and report the URL.
- `/desk feedback [path]` — **read the feedback** the user pinned on the desk.
  Run `desk feedback` and act on what it prints.

The first argument being exactly the word `feedback` is what tells them
apart; anything else is a path. If the shell cannot find `desk`, use
`"$HOME/.local/bin/desk"`.

## The loop

The desk is where the user looks at figures, and reads documents: markdown,
PDFs, HTML pages. When something is wrong with
one, they do not describe it to you; they pin a **comment** on it, in the
browser, on the exact spot. What this skill says of a figure and its plotting
code goes for a document and its source; where they differ it says so. Then they come back here and type `/desk` or
`/desk feedback`, or just say "I left comments on the desk". You read the
comments, fix the plotting code, re-run it, and the sheet updates in place
under their eyes. They look, and **resolve** what is fixed. That is the whole
loop, and it is theirs to drive:

1. The user looks at the figure on the desk.
2. The user pins comments in the browser — on a rectangle, a point, a passage
   they selected, or the whole sheet — each with a few words.
3. The user types `/desk feedback`, says they have left comments, or presents
   again and the command says there are open comments.
4. You read the feedback and fix the code. The watched sheet updates itself,
   and shows the user that you are at work on it.
5. You run `desk done <path>`, and the sheet is theirs again.
6. The user looks again and resolves what is fixed. What is not stays open.

You never close that loop yourself. **You never resolve, remove, edit, or
add a comment.** You cannot — there is no command for it, and that is
deliberate: a comment is the user's judgement of the figure, and only the
user says when it has been met. The one thing you write on the desk is an
**answer** to a **question** — a comment the user began with `#question`,
which the report marks as one — with `desk answer`. That goes in a thread
under their question, never on the figure, and it resolves nothing.

### Say when you are done

```
desk done <path> [<path> ...]
```

From your first save, or from when you read the feedback, the sheet shows a
pencil: an agent is at work. **The user cannot comment on it until you say you
are done.** So:

- **Save as often as you like.** Saves are not versions. The version number
  moves on only after the user has commented on what they see, or kept it. Look at what you made and fix it before
  they are asked to look.
- **End every round of work on a sheet with `desk done <path>`**, once the file
  on disk is the one you want them to see, before you tell them to look. Do it
  even when the round began in the chat and not on the desk, and even when you
  read the feedback and changed nothing. Name every sheet you touched.
- If you stop to ask the user something about it, run it first, too.

It prints the version and `ready for the user`. If it adds `1 comment on it you
have not read — run: desk feedback <path>`, the user wrote while you worked:
run that and act on it. If it says the path is not on the desk, there was
nothing to hand over; go on.

## Presenting

```
desk present <the path the user gave, or nothing at all>
```

With no path the command picks the most recently modified figure under the
current directory, which is the common case. It starts the server if the port
is closed, so a cold machine works first time, and it prints the sheet's name,
its version, and the desk URL.

Done when the command has exited zero and you have repeated its URL. On a
nonzero exit, say the present failed and quote the error verbatim: a figure the
user believes is on their desk but is not is the worst outcome this tool has.

**If the output has a third line** — `2 open comments on this sheet — run:
desk feedback <path>` — the sheet you just presented has feedback waiting.
Run exactly that command and act on it (below) **before doing anything else**.
The user put those comments there for you; presenting over them without
reading them is ignoring the user.

### After presenting: listen for the feedback button

The sheet has a **feedback** button. When the user presses it, the desk wakes
whoever is holding `desk feedback --wait` on that sheet, and the report comes
to you without the user coming back to the terminal. So after every
successful `desk present` (not `--to`), and again after every `desk done` when
you are no longer listening, start listening, the way your harness can: a report
ends the wait that brought it, and without a new one the button reaches nobody. Leave the path out if you presented without one: it then hears any sheet
from this directory.

- **Claude Code** — run `desk feedback --wait <the path you presented>`
  as a background Bash command with a timeout of 7200000 (two hours). When
  it returns a report, act on it (below). When it returns `waited ... and
  nobody asked for feedback`, say nothing and do not start it again; the
  button then copies the command for the user to paste.
- **Codex** (`$CODEX_THREAD_ID` is set) — Codex does not hear a background
  command finish, so hand the report to a queued message instead, detached
  from the turn:
  ```
  nohup desk feedback --wait <path> --then 'codex queue --thread "$CODEX_THREAD_ID" --message "The user pressed feedback on the desk. Run: desk feedback $DESK_SHEET, and act on it as the desk skill says."' >/dev/null 2>&1 &
  ```
- **Antigravity** (`$ANTIGRAVITY_CONVERSATION_ID` is set) — the same shape,
  through its agent API:
  ```
  nohup desk feedback --wait <path> --then 'agy agentapi send-message "$ANTIGRAVITY_CONVERSATION_ID" "The user pressed feedback on the desk. Run: desk feedback $DESK_SHEET, and act on it as the desk skill says."' >/dev/null 2>&1 &
  ```
- **pi** — nothing to do: the `desk-feedback` extension listens for the
  whole session, and the report arrives as a message.

`--wait` holds for 110 minutes at most, answers
within a second of the button, and exits nonzero if the desk stops. `--then
COMMAND` runs the command with the report on stdin and the sheet's path in
`$DESK_SHEET`, only when someone asked. A report that arrives this way is the
same as the user typing `/desk feedback <path>`: read it and act on it, by
number, before anything else.

### Presenting once is enough

The desk **watches** every path it has been given. Re-running the plotting
script updates that sheet in place by itself, so present a figure the first
time and afterwards let the file speak for itself. This is also how a fix
reaches the user: re-run the script, the sheet under their comments changes,
and `desk done <path>` tells them it is finished.

A sheet is one file. A picture that a markdown or HTML file links to beside it
on disk (`![](figs/a.png)`) shows as missing on the desk: present the picture
as a sheet of its own, or put it in the file as a `data:` URI.

A new sheet lands in the **inbox** and waits there. Where it goes on the desk,
how big it is, and what it sits next to are the user's to decide.

The user may keep several desks and switches between them on the page. A
present lands on whichever desk is out; `desk status` says which. There is no
way to aim at another desk from here, and that is deliberate — the user
switches, then presents.

## Reading feedback

```
desk feedback             # the figures you put up from here, newest first
desk feedback <path>      # that one sheet
desk feedback --all       # every sheet on the desk with open comments
desk feedback --json      # the same, as one object, if you would rather parse it
desk feedback --wait <path>   # hold until the user presses feedback on it, then the same
```

The desk holds many figures at once, from many sessions, and the comments
waiting for you are on the ones you just made. So bare `desk feedback` has
the same scope as bare `desk present`: every sheet whose file is under the
directory you are working in, newest first. That is the command to run when
the user says they have left comments, with no path. Reach for `--all` only
when the user asks about the whole desk, and for `<path>` when they name a
figure.

**Read the feedback before you change a figure, even when the user asked in the
chat**: reading it is what tells the desk that your next save may be the answer
to a comment. A comment you have not read stays open through every save.
`--all` is only a look round and does not count as reading: before you act on a
sheet you found that way, run `desk feedback <path>` on it.

It never starts the server. It prints, per sheet, the source path, where it
came from if it was sent from another machine, and the current version; and
per open comment its number, the version it was made on, where it is, and the
text. On a document, "where" is the words themselves:

- `lines 41–43`, then the words in quotes — a passage of a markdown or HTML
  file, on those lines of the current version. **Find it by the words**: an
  edit above moves the lines. `line 47 (line 41 on v2)` means it has moved
  since the comment was made.
- `page 7`, then the words — a passage of a PDF. The file is built from
  something else, usually LaTeX: search the source for the words, a few of
  them at a time, since the source breaks lines and spells symbols its own way.
- `line 88, <div id="fig1">, upper right` — one thing on an HTML or markdown
  page, by its opening tag, and where on it. When the tag is not in the file as
  written, `number 2 of its kind on the page`: the second `<img>`, say.
- `words no longer in it` — the passage has been rewritten since the comment;
  look at what is there now before doing more.
- `a script puts them on the page`, or on markdown and PDFs `words the desk
  could not find in the file` — the words are not in the file as written.
  Search for them yourself, in the code that builds the page or in the source.
  The desk cannot see these change, so the comment stays in the report after
  you have met it, until the user resolves it.
- `a page no longer in it (page 7 on v1)` — a question about a page of a PDF
  that the current version is too short to have.

On a figure it comes three ways, and you should use all of them:

- a coarse place — `upper right`, `left edge, middle`, `whole sheet`;
- fractions of the figure — `x 0.750–0.950, y 0.100–0.200`;
- pixels against the current version — `pixels on v3: x 480–608, y 48–96
  (of 640×480)`. For an SVG these are the file's own viewBox units, the ones
  you will find in the file. For a PDF they are points, the PDF's own
  coordinate system, and the line says `points` instead of `pixels`. They
  are measured from the top-left corner, as on a screen, not from the PDF's
  bottom-left origin, so subtract from the page height to get the PDF's own
  `y`; a PDF of several pages names the page, and measures from its corner. If the
  comment was made on an older version
  that is still kept, pixels against that version follow too; if it says
  `no longer retained`, the picture it was made on is gone, and the fractions
  and the current pixels are what you have.

A comment marked `question` is not a change request: the user wants an
answer, not a different figure. It stays open through every save until
the user resolves it, so it is in the report again and again until you have
answered it, with `(unanswered — run: desk answer ...)` under it whenever
the last word in its thread is the user's. Replies already in the thread
are printed under the question, `you` being yours.

`no open feedback under <directory>` means nothing you put up from here has
a comment waiting. Say so and stop; do not widen to `--all` unless the user
asks, because the rest of the desk is other work.

### What acting on it means

For each open comment, in order:

1. **Restate it as one concrete change to the plotting code.** "The legend
   covers the data, upper right" becomes "move the legend outside the axes" or
   "put it lower left where there is no data". If a comment does not reduce
   to one change, say what you think it means and ask, rather than guessing
   at the figure.
2. **Make the change** in the script that produces the file.
3. **Re-run the script** so the watched sheet updates in place. Do not
   present it again unless the file moved; the desk already watches it.
4. **Look at the result yourself**, and go back to 2 until it is right.
5. **Run `desk done <path>`.** Until you do, the user cannot comment.
6. **Tell the user to look at the desk and resolve what is fixed.** Say which
   comment numbers you addressed and how. Do not tell them it is fixed as if
   that were settled — they decide that, on the figure, by resolving.

On a **document** the work is a little different:

- A markdown sheet, and usually an HTML one, *is* the source: edit the file
  the report names. There is no script to re-run. For a PDF, edit its source
  and build it again.
- **Read the whole report first**, then make the edits, in as many saves as you
  need. Once you have read them, a comment on a rectangle, or on the whole
  sheet, stays behind on the version it was made on at your next save. One on a
  passage or an element you have not touched stays open; one whose
  words you changed is taken as met, and leaves the report, and so is one on a
  thing with no words in it once its opening tag changes. Do not reword a
  passage in passing, or its comment goes with it.
- So **a comment can be in the report again after you have met it**, when what
  you changed was not the words themselves. Do not do it a second time. Say by
  number that it is done and waiting for the user to resolve.

For each open **question**, instead:

1. **Answer it**, from the code and the data, in a sentence or two:
   ```
   desk answer <path> <number> "Filtered: 300 Hz low-pass, then downsampled to 1 kHz."
   ```
   The path and number are the ones the report printed; quote the text,
   and put `--` before it when it starts with a dash (`desk answer <path> 3 -- "-3 dB"`).
   The answer appears in the thread under their pin, marked as yours.
2. If the question also asks for a change ("is this log? make it linear"),
   answer it *and* make the change, as above.
3. Run `desk done <path>`, also when you only answered: reading the feedback is
   what put the pencil on the sheet.
4. Do not resolve it, and do not answer in the chat instead: they asked on
   the figure, so they are looking at the figure. The user follows up in the
   thread or resolves it when they are done; a follow-up comes back to you
   as feedback, marked unanswered again.

`desk answer` is refused on a plain comment and on a resolved question; in
either case read the error and run `desk feedback` again.

A comment you could not act on — because it asks for data you do not have, or
you do not understand it — you report as such, by number, and leave open.

### A sheet with an origin

If a sheet in the report says `from <machine> — a copy`, it was sent here from
another machine. The script that made it is not on this machine, and
re-running anything here will not change it. Its feedback is to be
**reported, not acted on**: tell the user what the comments say and that the
figure's source is on `<machine>`, and stop. Do not guess at a script, and do
not present a lookalike over it.

## Someone else's desk

When the user says to put a figure on another person's desk — "put this on
Bob's desk", "send this to Bob", "show Bob" — send it there:

```
desk present <path> --to <their machine>
```

`--to` takes the name of their machine on the tailnet (`bobs-mac`), with
`:port` if their desk is not on 7777, or a full `http://` URL. The user has to
tell you the machine name; never guess one. The command prints where the sheet
landed — `waiting in bobs-mac's inbox` — and their desk's URL. Nothing is
started or published on this machine.

A sent sheet is a **copy**. Their desk cannot watch a file on this machine, so
re-running the script does not update it. Send it again and it updates in
place on their desk, same sheet, same spot. On their desk it is marked
`from <this machine>`. Comments Bob pins on it stay on Bob's desk: a send
never reports them, and `desk feedback` here never sees them.

## What the errors mean

- `is not a desk file type` — the desk takes `.svg`, `.png`, `.pdf`, `.html`
  and `.md`. Render anything else to one self-contained HTML file and present
  that instead. A React component is the common case: bundle it with sample
  props into a single `.html`, scripts and styles inline, and nothing fetched
  from beside it (`npx esbuild demo.jsx --bundle --minify --jsx=automatic`,
  inlined into a page, is enough). It runs on the desk, and the user can comment on it. Give
  its parts ids or class names that are in your source, since a comment on one
  comes back as its opening tag.
- `found no figure to present` — nothing recent is lying around. Ask for a path.
- `no such file` — the path is wrong. Say so and let the user correct it.
- `is not a sheet on the desk` — `desk feedback` was given a path that is not
  on the desk that is out. Check `desk status` for which desk that is, and the
  spelling of the path.
- `not running` from `desk done` — nothing to do; go on.
- `not running` from `desk feedback` — the desk is down, and feedback is not
  worth starting it for. `desk status` prints the log path; a `desk present`
  would start it.
- `could not reach the desk` — quote it. `desk status` prints the log path.
- `could not reach bobs-mac's desk` — their desk is not running, or was
  installed to serve their machine only. Say so; they can check `desk status`
  on their side, and reinstall with `DESK_BIND=tailnet` to accept sends.

## The desk is on the machine you are running on

Watching is a filesystem operation, so the desk can only see files on its own
machine. If you are working on a different machine from the one the desk was
installed on — over SSH, in a container, on a remote sandbox — a figure you
present there is not on the user's desk. Say where you are rather than letting
a stale figure look fresh. If the user names the machine their desk runs on,
`--to <that machine>` still puts a copy there — say that it is a copy, and
that it will not follow the file.
