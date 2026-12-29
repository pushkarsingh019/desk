/* What the desk adds to the end of every page it shows in a frame.
 *
 * The frame is an origin of its own, so that a page an agent made cannot
 * reach the desk. That fence also stops the desk seeing into the page, so
 * this speaks across it: it says what the user selected or pointed at, and
 * marks the comments it is told about. It never sees what a comment says, and
 * nothing it sends is more than a suggestion of where one goes.
 */

'use strict';

(() => {
  if (parent === window) return; // the page was opened on its own
  const tell = (desk, more) => parent.postMessage({ desk, ...more }, '*');
  const box = (r) => ({ x: r.left, y: r.top, w: r.width, h: r.height });

  // --- the reader's place -------------------------------------------------

  /* A new version is a new page in the same frame, and a page starts at the
     top. The frame's name is what outlives the page in it. */
  const last = /^desk:(\d+)$/.exec(window.name);
  let putBack = null; // where that left it, which is no move of the reader's
  let moving = false; // the reader has taken over
  if (last) {
    const place = Number(last[1]);
    const until = Date.now() + 3000;
    const end = () => document.documentElement.scrollHeight - window.innerHeight;
    // Told by what the reader does, not by where the page is: a browser moves
    // it too, to hold still what is in view while pictures arrive above it.
    for (const type of ['wheel', 'touchmove', 'pointerdown', 'keydown']) {
      window.addEventListener(type, () => { if (end() > 0) moving = true; }, { capture: true, passive: true });
    }
    const back = () => {
      if (moving) return;
      window.scrollTo({ top: place, behavior: 'instant' });
      putBack = window.scrollY;
      window.name = last[0];
      // A page that a script draws is not tall enough until it has.
      if (putBack < place && Date.now() < until) requestAnimationFrame(back);
    };
    back();
    window.addEventListener('load', () => {
      // A log that goes to its own end is left there.
      if (window.scrollY <= place || window.scrollY < end() - 2) back();
    }, { once: true });
  }
  if (last || !window.name) {
    window.addEventListener('scroll', () => {
      if (window.scrollY === putBack) return;
      putBack = null;
      window.name = 'desk:' + Math.round(window.scrollY);
    }, { passive: true });
  }

  // --- pointing at something ----------------------------------------------

  const PICTURE = 'img, canvas, video, svg';

  const TAG = 200;
  const elsewhere = document.implementation.createHTMLDocument('');

  /** An element's opening tag, which is what finds it here again and in its
   *  source. Long ones are cut: an inlined image is all attribute. It is read
   *  off a copy in a page nobody sees, where a picture is not loaded again. */
  function tagOf(el) {
    const copy = elsewhere.importNode(el, false);
    for (const a of copy.attributes) if (a.value.length > TAG) a.value = a.value.slice(0, TAG);
    const html = copy.outerHTML;
    const close = '</' + el.localName + '>';
    return (html.endsWith(close) ? html.slice(0, -close.length) : html).slice(0, TAG);
  }

  /** The start of what an element says. A drawing also holds a style sheet, and
   *  who drew it and when, which nobody reads. */
  function textOf(el) {
    const text = el.localName === 'svg'
      ? [...el.querySelectorAll('svg > title, text, foreignObject')].map((part) => part.textContent).join(' ')
      : (el.firstElementChild && el.innerText) || el.textContent;
    return text.replace(/\s+/g, ' ').trim().slice(0, 120);
  }

  /** The page as its pieces of text in order, and which of them are in each
   *  element. A picture is one piece: what is written in a chart changes with
   *  its size. Every pin of one drawing is found in one reading. */
  let page = null;
  function readPage() {
    const pieces = [];
    const spans = new Map();
    const read = (el) => {
      const from = pieces.length;
      if (el.matches(PICTURE)) pieces.push('[' + el.localName + ']');
      else {
        for (const node of el.childNodes) {
          const text = node.nodeType === Node.TEXT_NODE && node.data.trim();
          if (text) pieces.push(text.slice(0, 200).replace(/\s+/g, ' ').slice(0, 60));
          if (node.nodeType === Node.ELEMENT_NODE && !node.matches('script, style')) read(node);
        }
      }
      spans.set(el, [from, pieces.length]);
    };
    read(document.body);
    const named = [0]; // how many of the pieces before each have letters
    for (const piece of pieces) named.push(named[named.length - 1] + LETTER.test(piece));
    page = { pieces, spans, named, facts: new Map() };
  }

  const LETTER = /\p{L}/u;
  const BETWEEN = ' | ';

  /** The text beside an element, which tells one row's cell from the next
   *  one's whatever the cells say. */
  function textBeside(el, before) {
    const { pieces, spans } = page;
    const [from, to] = spans.get(el);
    const some = [];
    let named = 0;
    let room = 200;
    for (let i = before ? from - 1 : to; pieces[i] && named < 5 && room > 0; i += before ? -1 : 1) {
      some.push(pieces[i]);
      room -= pieces[i].length + BETWEEN.length;
      if (LETTER.test(pieces[i])) named++;
    }
    return (before ? some.reverse() : some).join(BETWEEN);
  }

  /** How much the text before an element, and after it, says which one it is.
   *  Most when it is in the same card or row and only on that side, as the
   *  name of a figure is; least when it is in the next one. */
  function weightBeside(el) {
    const { spans, named } = page;
    const [from, to] = spans.get(el);
    let up = el.parentElement;
    while (up !== document.body && spans.get(up)[0] === from && spans.get(up)[1] === to) up = up.parentElement;
    const [start, end] = spans.get(up);
    const own = [named[from] > named[start], named[end] > named[to]];
    return own.map((is, i) => (!is ? 0.75 : own[1 - i] ? 1 : 1.5));
  }

  /** The part of an element that a box in the window is, in fractions of it. */
  function partOf(el, spot) {
    const r = el.getBoundingClientRect();
    const part = (v) => Math.min(1, Math.max(0, v || 0));
    const x = part((spot.x - r.left) / r.width);
    const y = part((spot.y - r.top) / r.height);
    return { x, y, w: part((spot.x + spot.w - r.left) / r.width) - x, h: part((spot.y + spot.h - r.top) / r.height) - y };
  }

  function elementAnchor(el, spot) {
    readPage();
    return {
      element: tagOf(el),
      nth: [...document.getElementsByTagName(el.localName)].indexOf(el),
      text: textOf(el),
      before: textBeside(el, true),
      after: textBeside(el, false),
      ...partOf(el, spot),
    };
  }

  /** A tag without the size that a chart which fits its page writes in it, and
   *  without what every drawing's tag says. */
  const unsized = (tag) => tag.replace(/ (?:width|height|viewBox|style|version|xmlns[\w:]*)="[^"]*"?/g, '');

  const unnumbered = (text) => text.replace(/\d+(?:[.,]\d+)*/g, '#');

  /** Whether two texts are the same words. What is hidden is read without the
   *  spaces and the capitals that it is shown with, and either may be cut. */
  function sameWords(one, other) {
    const [a, b] = [one, other].map((text) => text.replace(/\s+/g, '').toLowerCase());
    return a === b || (Math.min(a.length, b.length) > 90 && (a.startsWith(b) || b.startsWith(a)));
  }

  /** How much of the text beside two elements is the same, from the element
   *  out. `run 3` is more than `run 4`, which may be `run 3` with a new
   *  number or the row below it, and what is nearest is more than all that is
   *  farther off. A number on its own is a value, and passed over. */
  const SAME = 100;
  function besideLike(now, then, before) {
    if (now === then) return SAME;
    const [a, b] = [now, then].map((text) => (before ? text.split(BETWEEN).reverse() : text.split(BETWEEN)));
    let like = 0;
    let weight = 1;
    for (let i = 0; i < a.length && i < b.length && unnumbered(a[i]) === unnumbered(b[i]); i++) {
      if (!LETTER.test(a[i])) continue;
      like += (a[i] === b[i] ? 2 : 1) * weight;
      weight /= 4;
    }
    return like;
  }

  /** How well each thing there is to know an element by fits an anchor. */
  function signsOf(el, anchor) {
    const { facts } = page;
    if (!facts.has(el)) {
      facts.set(el, { tag: tagOf(el), text: textOf(el), before: textBeside(el, true), after: textBeside(el, false) });
    }
    const { tag, text, before, after } = facts.get(el);
    const alike = (a, b) => a.startsWith(b) || b.startsWith(a); // either may have been cut
    return {
      says: !anchor.text ? 0 : sameWords(text, anchor.text) ? 2 : sameWords(unnumbered(text), unnumbered(anchor.text)) ? 1 : 0,
      tag: alike(tag, anchor.element) ? 2 : alike(unsized(tag), unsized(anchor.element)) ? 1 : 0,
      before: besideLike(before, anchor.before, true),
      after: besideLike(after, anchor.after, false),
    };
  }

  /** The element an anchor was made on, or null. A page gains a card, sorts its
   *  rows, restyles a button, and its numbers change, so no one sign settles
   *  it. Each counts for as much as there are few that share it: `failed` is
   *  one row's today and another's tomorrow, and every card may end in the
   *  same words. When nothing tells several apart it is the nearest. */
  function findElement(anchor) {
    const name = (/^<([^\s>/]+)/.exec(anchor.element) || [])[1];
    if (!name) return null;
    const all = [...document.getElementsByTagName(name)].map((el, i) => ({ el, off: Math.abs(i - anchor.nth) }))
      .filter(({ el }) => page.spans.has(el)); // not one inside a picture
    const there = all.find((one) => !one.off);
    const was = there && signsOf(there.el, anchor);
    if (was && (was.says === 2 || !anchor.text) && was.tag === 2 && was.before + was.after === 2 * SAME) return there.el;

    const seen = all.map((one) => ({ ...one, ...signsOf(one.el, anchor) }));
    const sharing = {};
    for (const sign of ['says', 'tag', 'before', 'after']) {
      const counts = new Map();
      for (const one of seen) counts.set(one[sign], (counts.get(one[sign]) || 0) + 1);
      let sum = 0;
      for (const fit of [...counts.keys()].sort((a, b) => b - a)) counts.set(fit, (sum += counts.get(fit)));
      sharing[sign] = counts;
    }
    const worth = (one, sign) => (one[sign] ? 1 / sharing[sign].get(one[sign]) : 0);
    // What a button, a sentence or the first cell of a row says is what it is.
    // What another cell or a chart says is only its value, and the text beside
    // it is what it is.
    const drawn = /^(?:img|canvas|video|svg)$/i.test(name);
    const known = !drawn && (/^(?:a|button|dt|h\d|label|legend|summary|th)$/i.test(name) || anchor.text.split(' ').length > 3);
    const bare = !unsized(anchor.element).includes('=');
    let best = null;
    for (const one of seen) {
      const beside = Number(!!anchor.before && one.before > 0) + Number(!!anchor.after && one.after > 0);
      // A sentence that is gone is gone, whatever stands next to where it was;
      // and a drawing with nothing in its tag but another size is another.
      if (!one.says && beside < 2 && (known || !one.tag)) continue;
      if (one.says < 2 && one.tag === 1 && bare && !beside && one.before + one.after < 2 * SAME) continue;
      const cell = one.el.closest('td');
      const says = (known || (cell && !cell.cellIndex) ? 3 : drawn || cell ? 0.4 : 1.5) * (one.says === 2 ? 1 : 0.8);
      const [before, after] = weightBeside(one.el);
      one.sum = says * worth(one, 'says') + before * worth(one, 'before') + after * worth(one, 'after')
        + (one.says ? 0.05 : 0.25) * one.tag * worth(one, 'tag');
      if (!best || one.sum > best.sum + 1e-9 || (one.sum > best.sum - 1e-9 && one.off < best.off)) best = one;
    }
    if (best && (!best.off || best.sum >= 0.5)) return best.el;
    // Nothing but numbers around it, and all of them new.
    return there && was.tag === 2 && !LETTER.test(anchor.before + anchor.after) ? there.el : null;
  }

  function passageIn(range, words) {
    const anchor = deskPassage.read(deskPassage.flatten(document.body), range, words);
    return anchor && { anchor, box: box(range.getBoundingClientRect()) };
  }

  /** What is selected now, as the anchor of a comment. */
  function selected() {
    const selection = window.getSelection();
    if (!selection || !selection.rangeCount || selection.isCollapsed) return null;
    return passageIn(selection.getRangeAt(0), selection.toString());
  }

  /** What a click means: a spot on a picture, or on anything whose tag says
   *  which one it is. A bare `<p>` or `<td>` says nothing, so its words do, and
   *  so they do on a page of markdown, which has no tags of its own; and the
   *  page behind everything is the whole sheet. */
  function clicked(el, spot) {
    const picture = pictureAt(el);
    if (!picture && (el === document.body || el === document.documentElement)) return { anchor: null, box: null };
    if (!picture && (!el.attributes.length || document.body.matches('.desk-md'))) {
      const range = document.createRange();
      range.selectNodeContents(el);
      const words = passageIn(range, el.innerText || '');
      if (words) return words;
    }
    return { anchor: elementAnchor(picture || el, spot), box: spot };
  }

  function pictureAt(el) {
    let picture = el.closest(PICTURE);
    while (picture && picture.parentElement && picture.parentElement.closest('svg')) {
      picture = picture.parentElement.closest('svg');
    }
    return picture;
  }

  /* Armed, the next thing the user does on the page pins a comment: words
     are selected as ever, a picture takes a rectangle or a point, and a click
     takes what is under it. The page's own handlers are held off until then,
     so pointing at a button does not press it. */
  let armed = false;
  let drag = null;
  const cursor = document.createElement('style');
  cursor.textContent = '* { cursor: crosshair !important; }';

  function arm(on) {
    armed = on;
    drag = null;
    if (on) document.head.append(cursor);
    else cursor.remove();
    draw();
  }

  function spotOf(e) {
    return {
      x: Math.min(drag.x, e.clientX),
      y: Math.min(drag.y, e.clientY),
      w: Math.abs(e.clientX - drag.x),
      h: Math.abs(e.clientY - drag.y),
    };
  }

  const ours = (e) => overlay && e.composedPath().includes(overlay);

  const whileArmed = {
    pointerdown(e) {
      if (e.button !== 0) return;
      window.getSelection().removeAllRanges();
      drag = { x: e.clientX, y: e.clientY, el: e.target, picture: pictureAt(e.target) };
    },
    pointermove(e) {
      if (!drag || !drag.picture) return;
      pending = { on: drag.picture, anchor: { element: '', ...partOf(drag.picture, spotOf(e)) } };
      draw();
    },
    pointerup(e) {
      if (!drag) return;
      // A page that is alive can have put something else there meanwhile.
      if (!drag.el.isConnected) Object.assign(drag, { el: e.target, picture: pictureAt(e.target) });
      const spot = spotOf(e);
      const moved = spot.w > 4 || spot.h > 4;
      const at = drag.picture && moved
        ? { anchor: elementAnchor(drag.picture, spot), box: spot }
        : selected() || clicked(drag.el, { x: drag.x, y: drag.y, w: 0, h: 0 });
      drag = null;
      tell('picked', { at });
    },
    // A native drag of an image would swallow the rest of the gesture.
    mousedown(e) { if (drag && drag.picture) e.preventDefault(); },
    mouseup() {},
    click(e) { e.preventDefault(); },
    dblclick(e) { e.preventDefault(); },
  };
  let disarmed = 0; // when the last armed gesture ended; its click is still to come
  for (const [type, handle] of Object.entries(whileArmed)) {
    window.addEventListener(type, (e) => {
      if (ours(e)) return;
      if (!armed && !(type === 'click' && Date.now() - disarmed < 300)) return;
      e.stopImmediatePropagation();
      handle(e);
      if (type === 'pointerup') {
        disarmed = Date.now();
        arm(false);
      }
    }, { capture: true });
  }

  // --- saying what is selected ---------------------------------------------

  let pressed = false;
  let telling = null;
  function tellSelected() {
    clearTimeout(telling);
    telling = setTimeout(() => { if (!pressed && !armed) tell('selected', { at: selected() }); }, 80);
  }
  window.addEventListener('pointerdown', () => { pressed = true; }, true);
  window.addEventListener('pointerup', () => { pressed = false; tellSelected(); }, true);
  window.addEventListener('pointercancel', () => { pressed = false; }, true);
  document.addEventListener('selectionchange', tellSelected);

  // --- keys and pinches that are the desk's --------------------------------

  window.addEventListener('keydown', (e) => {
    if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.target.closest && e.target.closest('input, textarea, select, [contenteditable]')) return;
    if (e.key !== 'Escape' && e.key !== 'c' && !(e.key === 'Enter' && armed)) return;
    e.preventDefault();
    tell('key', { key: e.key, at: e.key === 'c' ? selected() : null });
  });

  window.addEventListener('wheel', (e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    if (pinch === null) tell('pinch', { x: e.clientX, y: e.clientY, dy: e.deltaY * (e.deltaMode ? 16 : 1) });
  }, { passive: false });
  let pinch = null;
  for (const type of ['gesturestart', 'gesturechange', 'gestureend']) {
    window.addEventListener(type, (e) => {
      e.preventDefault();
      if (type === 'gesturechange' && pinch) tell('pinch', { x: e.clientX, y: e.clientY, by: e.scale / pinch });
      pinch = type === 'gestureend' ? null : e.scale;
    }, { passive: false });
  }

  // --- pins ----------------------------------------------------------------

  /* The words are tinted and a number stands at the first of them; a box is
     drawn as it is on a figure. All of it is in an element of the desk's own,
     outside the body, so the page's elements stay as the page made them. */
  let pins = [];
  let pending = null;
  let overlay = null;
  let layer = null;

  const STYLE = `
    i { position: absolute; box-sizing: border-box; border: 1.5px solid #c2255c; border-radius: 2px;
        box-shadow: 0 0 0 1px rgba(255, 255, 255, .75); pointer-events: none; }
    i.point { border-radius: 50%; background: rgba(255, 255, 255, .75); }
    i.question { border-style: dotted; }
    i.pending { border-style: dashed; }
    button { position: absolute; transform: translate(-50%, -60%); min-width: 20px; height: 20px; padding: 0 6px;
        border: 1.5px solid #fff; border-radius: 10px; background: #c2255c; color: #fff; cursor: pointer;
        font: 600 11px/17px -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif; white-space: nowrap;
        box-shadow: 0 1px 3px rgba(0, 0, 0, .45); }
    button:hover { filter: brightness(1.15); }
    button.question { background: rgba(255, 255, 255, .88); color: #c2255c; border-color: #c2255c; }`;

  function makeOverlay() {
    overlay = document.createElement('desk-pins');
    overlay.style.cssText = 'all: initial; position: absolute; top: 0; left: 0; z-index: 2147483647;';
    const root = overlay.attachShadow({ mode: 'closed' });
    const style = document.createElement('style');
    style.textContent = STYLE;
    layer = document.createElement('div');
    root.append(style, layer);
    const tint = document.createElement('style');
    tint.textContent = '::highlight(desk-passage) { background-color: rgba(194, 37, 92, .2); }';
    document.head.append(tint);
    document.documentElement.append(overlay);
  }

  /** Where a pin is on the page now, or null: a range, or an element. */
  function locate({ id, anchor, on }, flat) {
    if (!anchor || on) return on || null;
    if ('quote' in anchor) return deskPassage.find(flat, anchor);
    if (!('element' in anchor)) return null;
    const el = findElement(anchor) || (kept.has(id) ? stillHere(kept.get(id), anchor) : null);
    if (id && el) kept.set(id, { el, at: [...document.getElementsByTagName(el.localName)].indexOf(el) });
    return el;
  }

  /** What was found on this page and says something else since it was pressed:
   *  a button that said `Show more` says `Show less`, and may be a new one in
   *  its place. It is the same one if a word of it is, or the text beside it. */
  const kept = new Map(); // by the comment's id
  function stillHere({ el, at }, anchor) {
    if (!el.matches('button, summary, th')) return null;
    const now = el.isConnected ? el : document.getElementsByTagName(el.localName)[at];
    if (!now || !page.spans.has(now) || !now.cloneNode().isEqualNode(el.cloneNode())) return null;
    const { before, after } = signsOf(now, anchor);
    const [said, says] = [anchor.text, textOf(now)].map((text) => text.toLowerCase().match(/\p{L}+/gu) || []);
    return before || after || says.some((word) => said.includes(word)) ? now : null;
  }

  /** The box to draw for an anchor, from where it was found, in the window. */
  function boxOf(anchor, found) {
    let el = found instanceof Range ? found.startContainer.parentElement : found;
    while (getComputedStyle(el).display === 'contents') el = el.parentElement;
    // What is in a closed <details> has a box all the same.
    if (el.checkVisibility && !el.checkVisibility({ visibilityProperty: true })) return null;
    if ('quote' in anchor) {
      const lines = [...found.getClientRects()].filter((r) => r.width && r.height);
      return lines.length ? box(lines[0]) : null;
    }
    const r = found.getBoundingClientRect();
    if (!r.width || !r.height) return null;
    return { x: r.left + anchor.x * r.width, y: r.top + anchor.y * r.height, w: anchor.w * r.width, h: anchor.h * r.height };
  }

  let shown = []; // { pin, found, label, outline }

  function draw() {
    if (!pins.length && !pending && !overlay) return;
    if (!overlay) makeOverlay();
    if ([...pins, pending].some((p) => p && p.anchor && 'element' in p.anchor)) readPage();
    const flat = [...pins, pending].some((p) => p && p.anchor && 'quote' in p.anchor)
      ? deskPassage.flatten(document.body)
      : null;
    layer.textContent = '';
    shown = [];
    for (const pin of pending ? [...pins, pending] : pins) {
      const found = locate(pin, flat);
      if (!found) continue;
      const entry = { pin, found };
      if ('element' in pin.anchor) {
        entry.outline = document.createElement('i');
        entry.outline.className = [
          pin.anchor.w || pin.anchor.h ? '' : 'point', pin.question ? 'question' : '', pin === pending ? 'pending' : '',
        ].join(' ');
        layer.append(entry.outline);
      }
      if (pin !== pending) {
        entry.label = document.createElement('button');
        entry.label.className = pin.question ? 'question' : '';
        entry.label.textContent = pin.label;
        entry.label.addEventListener('click', () => tell('pin', { id: pin.id, box: spotBox(entry) }));
        layer.append(entry.label);
      }
      shown.push(entry);
    }
    tint(shown.filter((s) => 'quote' in s.pin.anchor).map((s) => s.found));
    put();
  }

  /** The parts of the page around a spot that scroll on their own, or that
   *  only cut off what is outside them, as a folded section does. Neither does
   *  so to something placed by a part further out. */
  function panes(found, how) {
    const around = [];
    const words = found instanceof Range;
    let el = words ? found.startContainer : found;
    let position = words ? 'static' : getComputedStyle(el).position;
    while (position !== 'fixed' && (el = el.parentElement)) {
      const style = getComputedStyle(el);
      if (position === 'absolute' && style.position === 'static') continue;
      position = style.position;
      if (how.test(style.overflowX + style.overflowY)) around.push(el);
    }
    return around;
  }

  const outside = (at, r) => at.y + at.h < r.top || at.y > r.bottom || at.x + at.w < r.left || at.x > r.right;
  const scrolledOut = (found, at) =>
    panes(found, /auto|scroll|hidden|clip/).some((el) => el !== document.body && el !== document.documentElement && outside(at, el.getBoundingClientRect()));

  /** Put what is drawn where its anchors are. The overlay is part of the page
   *  and scrolls with it; anything that scrolls inside the page does not. */
  function put() {
    if (!overlay || !shown.length) return;
    const from = overlay.getBoundingClientRect();
    for (const { pin, found, label, outline } of shown) {
      const at = boxOf(pin.anchor, found);
      for (const el of [label, outline]) if (el) el.hidden = !at || scrolledOut(found, at);
      if (!at) continue;
      const x = at.x - from.left;
      const y = at.y - from.top;
      if (label) Object.assign(label.style, { left: Math.max(12, x) + 'px', top: Math.max(12, y) + 'px' });
      if (!outline) continue;
      const point = !at.w && !at.h;
      Object.assign(outline.style, {
        left: (point ? x - 5 : x) + 'px',
        top: (point ? y - 5 : y) + 'px',
        width: (point ? 10 : at.w) + 'px',
        height: (point ? 10 : at.h) + 'px',
      });
    }
  }

  /** Tint these ranges, and only these, without touching the elements they are
   *  in. A browser that cannot still has the numbers. */
  function tint(ranges) {
    if (window.Highlight) CSS.highlights.set('desk-passage', new Highlight(...ranges));
  }

  const spotBox = ({ pin, found, label }) =>
    (found instanceof Range ? box(found.getBoundingClientRect()) : label.hidden ? boxOf(pin.anchor, found) : box(label.getBoundingClientRect()));

  /** Scroll a part of the page, or with null the page, until a pin is in the
   *  middle of it. Sideways only if it has to be. */
  function center({ pin, found }, el) {
    const at = boxOf(pin.anchor, found);
    const r = el ? el.getBoundingClientRect() : new DOMRect(0, 0, window.innerWidth, window.innerHeight);
    const aside = at.x < r.left || at.x + Math.min(at.w, r.width) > r.right;
    (el || window).scrollBy({
      top: at.y + at.h / 2 - r.top - r.height / 2,
      left: aside ? at.x + at.w / 2 - r.left - r.width / 2 : 0,
      behavior: 'instant',
    });
  }

  /** Bring one comment's spot into view, and say where it now is. */
  function show(id) {
    const entry = shown.find((s) => s.pin.id === id && s.label && boxOf(s.pin.anchor, s.found));
    if (!entry) return tell('pin', { id, box: null });
    moving = true;
    for (const el of [...panes(entry.found, /auto|scroll/), null]) center(entry, el);
    // After the scroll has been reported, so that it does not close what
    // this opens.
    requestAnimationFrame(() => requestAnimationFrame(() => tell('pin', { id, box: spotBox(entry) })));
  }

  // A page that redraws itself moves or replaces what a pin is on, and one
  // that opens a section or turns to a slide only moves it. A click can do that
  // with a style sheet alone.
  let redraw = null;
  let moved = null;
  const putSoon = () => { moved = moved || requestAnimationFrame(() => { moved = null; put(); }); };
  const changes = new MutationObserver((records) => {
    putSoon();
    if (redraw === null && records.some((r) => r.type !== 'attributes')) redraw = setTimeout(() => { redraw = null; draw(); }, 300);
  });
  const sizes = new ResizeObserver(putSoon);
  const CHANGES = { childList: true, characterData: true, subtree: true, attributes: true };

  window.addEventListener('message', (e) => {
    if (e.source !== parent || !e.data) return;
    if (e.data.desk === 'pins') {
      pins = e.data.pins;
      pending = e.data.pending ? { anchor: e.data.pending } : null;
      // From here on the words are marked as a comment's, not as selected.
      if (pending) window.getSelection().removeAllRanges();
      changes.disconnect();
      sizes.disconnect();
      if (pins.length || pending) {
        changes.observe(document.body, CHANGES);
        changes.observe(document.documentElement, { attributes: true }); // a theme, or a page not shown yet
        for (const el of [document.documentElement, document.body]) sizes.observe(el);
      }
      draw();
    } else if (e.data.desk === 'arm') arm(e.data.on);
    else if (e.data.desk === 'show') show(e.data.id);
    else if (e.data.desk === 'scroll') {
      moving = true;
      window.scrollBy({ top: e.data.by, behavior: 'instant' });
    }
  });
  for (const type of ['resize', 'load', 'transitionend', 'animationend', 'click']) window.addEventListener(type, putSoon, true);
  document.fonts.addEventListener('loadingdone', putSoon);
  window.addEventListener('scroll', (e) => {
    if (e.target !== document) put();
    else if (window.scrollY !== putBack) tell('moved', {});
    if (!window.getSelection().isCollapsed) tellSelected();
  }, { capture: true, passive: true });

  tell('ready', {});
})();
