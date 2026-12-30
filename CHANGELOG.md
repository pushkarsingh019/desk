# Changelog

What changed on Desk, newest first. Dates are when the work was done.

## 30 December 2026

Everything in this section is on the live desk now.

### Versions are yours, and you can see when an agent is at work

- **An agent's saves no longer count as versions.** The number moves only when you comment, resolve, reply, or press **keep**. The agent's last 20 saves are still in the version selector, by the time they were made.
- **A pencil writes on a sheet's margin** while an agent is changing it. The highlight ring now means the sheet is ready, instead of flashing on every save.
- **You cannot comment on a sheet while an agent is working on it.** Commenting comes back when the agent says it is done, when you click the pencil in the enlarged sheet's bar, or by itself five minutes after the last save (fifteen if the agent read your comments and has saved nothing).
- **A comment stays on the sheet until an agent has read it**, however often the file is saved before that.
- **keep** replaces **start new version**.
- `desk done <path>` is how an agent says it has finished. The `/desk` skill tells it to.
- Sheets already on your desk keep the version numbers they have.

### The desk looks like a desk

- **The wood, the plants and the coffee look real now**, photographed or rendered from directly above, instead of drawn: an oak table by a window for `day`, dark walnut under a lamp for `night`.
- **All the light comes from the upper left**, on the props, the paper and the edge of the desk.
- **The coffee stands on a saucer.** It still steams while the page is connected and goes cold when it is not.
- Nothing moves that did not move before, and zooming is as quick as it was.

## 29 December 2026

### Documents are commented on by their words

Desk was built for figures: every sheet was a picture, and every comment a box on it. Markdown, HTML and PDFs are now read and commented on as what they are.

- **Select words, then press `c`.** The comment is on that passage. This works in markdown, HTML and PDFs.
- **Click a thing on an HTML page**, such as a button or a chart, and the comment is on that element.
- **The agent is told where the words are:** the lines of the file, or the page of the PDF, instead of a rectangle.
- **A comment on words stays open** on each new version until those words change, so an agent can fix a document one comment at a time.
- **Documents open to be read:** from the top, at a readable width, and they keep your place when a new version arrives.
- **React components** come to the desk built into one self-contained HTML file. They run there and take comments.
- **Comments keep their numbers for good.** Removing one never renumbers the rest.

### Zooming stays sharp

- Figures no longer stay coarse in Safari after a zoom.
- A heavy figure no longer holds up a zoom. The desk shows a picture of it while you move, and draws it properly when you stop.
- A PDF page looked at closely is drawn again at the size you see it.

### Fixes

- **Empty files are never saved as versions.** Some tools empty a file and take seconds to fill it again, and Desk used to save the empty file as a version that would not open. The sheet now keeps its last good version until the finished file arrives. Presenting or sending an empty file is refused.
- **The server only hands out the page's own files.** A web address made up to reach other files gets nothing.
- **Bursts of connections** no longer get dropped.

## 6 November 2026

- A figure zoomed far in is drawn at that size, not stretched from its 100% drawing.
- A trackpad pinch in any browser zooms the desk, not the whole web page.
- One click of a mouse wheel zooms by at most 1.25×. It used to be 2.7×.

## 28 October 2026

- A PDF is shown as a picture, so it takes pinned comments. Download and export still give you the PDF.

## 8 to 12 October 2026

**Comments and feedback**

- Pin comments on a sheet, and have the agent read them with `/desk feedback`.
- A **feedback** button on the sheet wakes a listening agent, so you do not have to go back to the terminal.
- Bare `/desk feedback` covers only the figures that came from the directory you are working in.
- Start a comment with `#question` to ask something. The agent answers in a thread under it, and it stays open until you resolve it.

**Versions, download and export**

- Comments stay on the version they were made on, and **start new version** gives you a fresh one.
- Any version a comment names is kept, however many come after it.
- A **download** button gives you the file as it was published.
- `desk export` writes a sheet's comments and versions to a folder another agent can read.

**The page**

- An open page reloads itself when the server is replaced.
- Fullscreen, and a comment you have open, survive a new version arriving.

## 1 September 2026

- Anyone can install Desk on their own machine. The macOS install is in daily use; the Linux one was written without a Linux machine to try it on.

## 26 and 27 August 2026

- The first Desk: publish a file, watch it, arrange sheets, and see them update in place.
- The desk became a real slab with edges, a day skin and a night skin, and a coffee.
- One `/desk` skill, linked into each coding agent on the machine.
- The desk comes back by itself after a reboot.
