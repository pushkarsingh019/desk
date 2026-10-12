# 22: Questions and answers

**What to build:** A comment the user begins with `#question` is a
*question*: something asked about the figure rather than wanted of it. It
stays open on every new version until the user resolves it, so a re-run
cannot hide it, and it has a thread under it in which the agent *answers*
with `desk answer` and the user follows up from the pin's popover. On the
page a question is a ring with a `?`; in the report it is marked `question`
and printed with its thread and an `(unanswered ...)` cue when the user had
the last word.

**Blocked by:** 21

**Status:** done

This narrows the "agent-authored text" cut to exactly one case: a reply in
a question's thread, which the desk refuses on a plain comment, a resolved
question, or a stale version. The agent still cannot add, resolve, or remove
a comment, and its words never land on the figure. What stays cut: threads
on plain comments (a change request is met in the code, not discussed), the
agent resolving anything, and any other agent-authored text.

- [x] `add` with text whose first whitespace-delimited word is `#question` (any case, an optional trailing `:` or `,`) stores `kind: "question"` with the tag stripped; a tag with nothing after it is 400; any other text is `kind: "comment"`; every comment record has `kind` and `replies`, a legacy record reads back as a comment with no thread
- [x] One predicate, `is_open_on`, in the store and repeated on the page: a plain comment is open on the version it was made on; an open question is open on that version and every later one. `open_comments`, the badge, the feedback button, `POST /api/feedback`, `present`'s third line, and `desk feedback` all use it
- [x] `POST /api/comments {"op": "reply", "author": "user" | "agent", "text", "version"}` appends to a question's thread and emits `sheet.changed` with no layout; it is 400 on a plain comment, a resolved question, an unknown comment, a bad author, empty text, or a version not retained
- [x] A damaged reply is dropped alone on load; a non-question record's `replies` are dropped; a comment of an unknown kind is a comment
- [x] `desk answer <path> <number> "<text>"` posts an agent reply to that question, named by the number `desk feedback` prints, and says how long the thread is; it exits nonzero and says why on a plain comment, a resolved question, a missing number, blank text, or a path that is not a sheet; it never starts the server
- [x] `desk feedback` counts questions separately in the header, marks each `question`, prints its thread under its text (`↳ you ...` for the agent, `↳ user ...` for the user), and adds `(unanswered — run: desk answer <path> <n> "...")` when there is no reply or the last one is the user's; `--json` carries `kind` and `replies`; `desk export` carries both in the manifest and explains them in the bundle's README
- [x] On the page: the editor placeholder names `#question`; a question's pin is a ring with its number and `?` and stays on later versions, not hollow; its popover shows the thread, who said what on which version, and a box the user replies from (Enter sends, Shift-Enter breaks a line); resolve and remove are unchanged
- [x] The `/desk` skill: answering is a step inside acting on feedback, with the command quoted; a question that also asks for a change gets both; the agent still never resolves; the one-write exception is stated where the old "never writes" sentence was
- [x] `CONTEXT.md` gets the noun **Question** and the verb **Answer**, amends **Comment**, **Feedback**, **Export**, and rule 2; `SPEC.md` adds story 48, an Implementation Decisions paragraph, and amends (not deletes) the four cut bullets and paragraphs that said the agent writes nothing; `README.md` and `SETUP.md` mention `#question` and `desk answer`
- [x] Tested through the HTTP API and the `desk` command in `tests/test_api.py`: tag parsing including a newline after the tag; a question outliving a new version while a comment does not; reply on a question, refused elsewhere, in the event, after a restart; damaged replies; the report and `--json` with a thread; `desk answer` and each of its refusals; `desk answer` never starts the server; the feedback button on a lone older-version question
