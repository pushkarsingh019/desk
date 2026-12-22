# Desk

A visuo-spatial sketchpad for agent-produced figures.

[![Watch the Desk launch film, 86 seconds](docs/film.jpg)](https://github.com/pushkarsingh019/desk/releases/tag/launch-film)

Your coding agent makes a plot. You type `/desk`. The figure appears on a web
page you keep open — where you put it, at the size you made it. When the agent
re-runs the script, the sheet updates in place, same position, same size, so
you can keep staring at one spot while it iterates.

It runs on the machine your agent runs on, macOS or Linux. You browse it there,
or from your laptop across the room over Tailscale.

## Install

```
git clone https://github.com/pushkarsingh019/desk.git ~/code/desk
cd ~/code/desk
sh scripts/install.sh
```

You need [uv](https://docs.astral.sh/uv/) and nothing else. The installer builds
the environment, installs the `desk` command, links the skill into your agents,
starts a server that survives reboots, and prints the URL. `sh
scripts/uninstall.sh` undoes all of it and leaves your sheets alone.

On macOS, keep the repo out of `~/Documents`, `~/Desktop`, and `~/Downloads` —
launchd cannot read those, and the installer will say so.

## Using it

Type `/desk` in Claude Code or Pi, `$desk` in Codex or T3 Code:

```
/desk                                  # the newest figure you just made
/desk path/to/figure.svg               # that one specifically
/desk path/to/figure.svg --to bobs-mac # on Bob's desk instead of yours
/desk feedback                         # the agent reads the comments you pinned on what it just put up
/desk feedback path/to/figure.svg      # on that sheet only
/desk feedback --all                   # on every sheet on the desk
```

From a shell, `desk answer path/to/figure.svg 2 "..."` is how the agent
answers question #2 on that sheet; the `/desk` skill runs it for a comment
the report marks as a question.

Figures may be `.svg`, `.png`, `.pdf`, `.html`, or `.md`. The first three
are shown as images and take pinned comments; a PDF is rendered to a picture
for showing, and **download** still gives you the PDF. HTML and markdown are
shown in a frame and take comments on the whole sheet only.

New sheets land in the **inbox**, the strip down the left edge. Drag one out and
put it where you want it — nothing is ever placed for you. From then on the desk
**watches** that file: present it once, and re-running the script updates the
sheet by itself.

**Feedback.** When something is wrong with a figure, do not describe it —
point at it. Double-click the sheet, press `c`, and drag a rectangle (or
click a point) on the spot; type a few words; `Enter`. Then type `/desk
feedback` and the agent reads your comments back with where each one is, in
pixels and in words, fixes the plotting code, and re-runs it so the sheet
starts a new version. Select the earlier version to review and **resolve**
its comments — the agent cannot write, resolve, or remove them. A desk holds many figures,
so bare `/desk feedback` covers the ones made from the directory the agent is
working in, newest first; `--all` is the whole desk. The same thing from a
shell is `desk feedback [path] [--all] [--json]`.

**Questions.** Start a comment with `#question` when you want an answer
rather than a change: "is this the raw trace or filtered?". A question
stays on the sheet through every new version until you resolve it, its pin
is a ring with a `?`, and the agent answers it in a thread under the pin
instead of touching the code. You can follow up in the same thread from the
pin's popover, and resolve it when you are done. That thread is the one
place the agent writes on the desk.

**Versions.** Each version shows only its own open comments; an open question shows on every version from the one it was asked on. In fullscreen,
use the version selector to revisit older figures and their comments.
**Start new version** copies the stored figure into a fresh version with no
comments; earlier comments remain on their original versions, without being
resolved or deleted. Agent feedback covers the latest version, plus any open question.

**Export.** Resolved comments stay on the sheet, and the version each was
made on and resolved on stays in the store. `desk export [path] [--all]
[--out DIR]` writes all of it — every comment, open and resolved, and the
figure files as they were — to a directory with a `manifest.json` and a
`README.md` that another agent can read without the desk. That is the
record of what you said about your figures, to hand to a different agent to
learn from, or to distil into a skill.

**Someone else's desk.** `--to` names a machine on your tailnet that runs a
desk. The figure lands in *their* inbox, marked with where it came from, and
where it goes from there is up to them. It is a copy: their desk cannot watch
your file, so send it again to update it — same sheet, same spot. Their desk
has to be bound to the tailnet, which the installer does whenever Tailscale is
up.

| gesture | what happens |
|---|---|
| drag a sheet's title bar | move it |
| drag its bottom-right corner | resize it |
| drag one sheet onto another | make a pile |
| click a pile | fan it open; click again to collapse |
| double-click a sheet | fullscreen, with its own pan and zoom |
| in fullscreen, **comment** or `c`, then drag a rectangle or click a point | pin a comment there; type, `Enter` saves, `Esc` cancels |
| in fullscreen, **feedback** | ask the agent that made the figure to read its comments; if none is listening, the command is copied for you to paste |
| in fullscreen, **download** | save the file exactly as it was published — the real SVG, PNG, or PDF, under its own name |
| in fullscreen, click a pin | read the comment; **resolve** it when it is dealt with, or **remove** it; on a question (`?`), read its thread and follow up |
| `×` on a sheet, or drag it to the trash zone | throw it away |
| click a sheet, then `Delete` (or `Backspace`) | throw it away |
| **trash** in the corner | see what you threw away, and restore it |
| **clear** in the corner | throw every sheet away at once — each one can still be restored |
| drag the desk background | pan |
| trackpad pinch, or ⌘-scroll | zoom |
| `0` / `f` | home / fit everything on screen |
| the desk switcher in the corner | bring another desk out; `+ desk` starts one, `remove` takes an empty one away |

Everything lands on whichever desk is out — `/desk`, a figure someone sent
you, a sheet you restore. The others keep their layouts and keep watching
their files; switch back and they are as you left them.

## Agents

[`SETUP.md`](SETUP.md) is this install written for an agent to carry out, with
the checks and the failure modes spelled out. Point yours at it:

> read SETUP.md and set up the desk

Settings, the choice of what address the desk binds, and troubleshooting all
live there.

## Design

- [`SPEC.md`](SPEC.md) — the full specification, and what was deliberately left
  out. Read its "Out of Scope" section before adding anything.
- [`CONTEXT.md`](CONTEXT.md) — the domain glossary.
- [`CLAUDE.md`](CLAUDE.md) — instructions for agents working on the code.
