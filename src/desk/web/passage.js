/* Words on a page: reading what the user selected, and finding it again.
 *
 * The desk loads this for the text of a PDF, and the server puts it in every
 * page shown in a frame. It is the page's half of `passage.py` and compares
 * the same way, by letters and digits alone, so that how the words were laid
 * out — line breaks, spaces, the seams between elements — never matters.
 */

'use strict';

const deskPassage = (() => {
  const UNSEEN = 'script, style, noscript, template, .desk-md .footnote-ref';
  /** How much is kept from either side of a passage, in characters. */
  const CONTEXT = 60;
  /** How many letters of each end of a quote are looked for; see passage.py. */
  const END = 48;

  /** The text under `root`: `raw`, as one string, with where each text node
   *  starts in it; and `letters`, with where each one is in `raw`. */
  function flatten(root) {
    const nodes = [];
    const starts = [];
    const parts = [];
    let length = 0;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
      const node = walker.currentNode;
      if (!node.data || node.parentElement.closest(UNSEEN)) continue;
      nodes.push(node);
      starts.push(length);
      parts.push(node.data);
      length += node.data.length;
    }
    const raw = parts.join('');
    const at = new Int32Array(length);
    const runs = [];
    let count = 0;
    for (const run of raw.matchAll(/[\p{L}\p{N}]+/gu)) {
      runs.push(lower(run[0]));
      for (let i = 0; i < run[0].length; i++) at[count++] = run.index + i;
    }
    return { nodes, starts, raw, at, letters: runs.join('') };
  }

  /** Letters without their capitals, which a page can show where its source
   *  has none. One at a time, as passage.py does it, and never into two. */
  const lower = (text) =>
    text.replace(/\p{Lu}/gu, (c) => (c.toLowerCase().length === c.length ? c.toLowerCase() : c));
  const lettersOf = (text) => lower((text.match(/[\p{L}\p{N}]+/gu) || []).join(''));
  const tidy = (text) => text.replace(/\s+/g, ' ').trim();

  /** What to store of a selection: its words, and the few either side that
   *  tell this occurrence of them from another. Null when it holds none. */
  function read(flat, range, words) {
    const quote = words.trim();
    if (!lettersOf(quote)) return null;
    const held = flat.nodes.map((node, i) => (range.intersectsNode(node) ? i : -1)).filter((i) => i >= 0);
    if (!held.length) return null;
    const first = held[0];
    const last = held[held.length - 1];
    const start = flat.starts[first] + (flat.nodes[first] === range.startContainer ? range.startOffset : 0);
    const end =
      flat.starts[last] + (flat.nodes[last] === range.endContainer ? range.endOffset : flat.nodes[last].length);
    // The browser leaves out what is there and hidden, such as the source of
    // a formula. A search of the page, or of its file, would stumble on it.
    const whole = flat.raw.slice(start, end);
    if (!lettersOf(whole)) return null;
    return {
      quote: lettersOf(whole) === lettersOf(quote) ? quote : tidy(whole),
      before: tidy(flat.raw.slice(Math.max(0, start - CONTEXT), start)),
      after: tidy(flat.raw.slice(end, end + CONTEXT)),
    };
  }

  /** The range a passage is at, or null when its words are not here. A quote
   *  that occurs more than once is the one whose surroundings match best. */
  function find(flat, passage) {
    const text = flat.letters;
    const quote = lettersOf(passage.quote);
    const before = lettersOf(passage.before);
    const after = lettersOf(passage.after);
    if (!quote) return null;
    const head = quote.slice(0, END);
    const tail = quote.slice(-END);
    const slack = quote.length <= END ? 0 : (quote.length >> 2) + END;
    let best = null;
    let bestScore = -1;
    for (let start = text.indexOf(head); start >= 0; start = text.indexOf(head, start + 1)) {
      const far = start + quote.length - tail.length;
      const at = nearest(text, tail, far, Math.max(start, far - slack), far + slack);
      if (at < 0) continue;
      const end = at + tail.length;
      let score = 0;
      while (score < before.length && text[start - 1 - score] === before[before.length - 1 - score]) score++;
      let more = 0;
      while (more < after.length && text[end + more] === after[more]) more++;
      if (score + more > bestScore) {
        best = [start, end];
        bestScore = score + more;
      }
    }
    return best && rangeOf(flat, flat.at[best[0]], flat.at[best[1] - 1] + 1);
  }

  /** Where `piece` starts between `low` and `high`, closest to `want`. */
  function nearest(text, piece, want, low, high) {
    const later = text.indexOf(piece, want);
    const earlier = text.lastIndexOf(piece, want);
    const ok = [later, earlier].filter((at) => at >= low && at <= high);
    return ok.length ? ok.reduce((a, b) => (Math.abs(b - want) < Math.abs(a - want) ? b : a)) : -1;
  }

  function rangeOf(flat, start, end) {
    const range = document.createRange();
    const from = nodeAt(flat, start);
    const to = nodeAt(flat, end - 1);
    range.setStart(flat.nodes[from], start - flat.starts[from]);
    range.setEnd(flat.nodes[to], end - flat.starts[to]);
    return range;
  }

  function nodeAt(flat, offset) {
    let low = 0;
    let high = flat.starts.length - 1;
    while (low < high) {
      const middle = (low + high + 1) >> 1;
      if (flat.starts[middle] <= offset) low = middle;
      else high = middle - 1;
    }
    return low;
  }

  return { flatten, read, find };
})();
