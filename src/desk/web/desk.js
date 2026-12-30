/* The desk.
 *
 * This layer is deliberately thin: it renders desk state and turns gestures
 * into layout transitions on the server, which owns the layout model. It holds
 * no rules of its own beyond the ones the eye needs — where the pointer is,
 * what it is over, and how the desk is transformed. Desk geometry — the
 * overview bounds, the fan step, the default and minimum sheet size — comes
 * from the server's `geometry` block rather than being worked out twice.
 *
 * The one invariant worth stating here: an update must never move anything.
 * `sheet.saved` events take the swapInPlace path, which touches an element's
 * src and nothing else. They never re-render and never touch the layout.
 */

'use strict';

const HOME = { x: 216, y: 24, scale: 1 };

/* The desk is a real, bounded slab. Sheets cannot be pushed off it and the
   view cannot wander away from it: the edge is the landmark that a featureless
   infinite plane never gave us, and a desk you can lose is not a desk. */
const DESK = { w: 4800, h: 3200 };
/** How much floor may show past an edge before panning stops. */
const FLOOR_MARGIN = 160;
/** Paper does not hang off a real desk. */
const EDGE_INSET = 12;
/** The inbox tray covers this much of the window's left edge. */
const INBOX_W = 176;
/** Above this the grain is only magnified into mush, so it fades out. */
const GRAIN_FADE_SCALE = 2;
/** How long a dropped stream runs cold before the cup starts to alarm. */
const STALE_MS = 20000;

const MIN_SCALE = 0.1;
const MAX_SCALE = 8;
const RING_MS = 600;
const CLICK_SLOP = 4;
const DOUBLE_CLICK_MS = 450;

/** How long to wait before re-opening a stream the browser gave up on. */
const RECONNECT_MIN_MS = 500;
const RECONNECT_MAX_MS = 5000;

// A PDF's pages are rendered to PNGs on the server, so here it is images like
// any other, with a natural box a comment can be pinned on.
const IMAGE_KINDS = new Set(['svg', 'png', 'pdf']);
const FRAME_KINDS = new Set(['html', 'md']);

// --- elements -------------------------------------------------------------

const $ = (id) => document.getElementById(id);
const viewportEl = $('viewport');
const surface = $('surface');
const desktop = $('desktop');
const mug = $('mug');
const skinBtn = $('btn-skin');
const inboxItems = $('inbox-items');
const inboxEmpty = $('inbox-empty');
const inboxCount = $('inbox-count');
const trashCount = $('trash-count');
const trashDrop = $('trash-drop');
const trashPanel = $('trash-panel');
const trashItems = $('trash-items');
const trashEmpty = $('trash-empty');
const zoomReadout = $('zoom-readout');
const connection = $('connection');

// --- state ----------------------------------------------------------------

// `geometry` is null only before the first /api/state lands. Nothing renders
// until then, so nothing reads it: the page is served by the same server that
// computes it, with no build step and no deploy step between them, so a desk
// that answers without geometry does not exist.
let state = { sheets: [], trash: [], layout: emptyLayout(), geometry: null };
let sheetsById = new Map();
const nodes = new Map(); // render key -> element
const held = new Set(); // sheet/pile keys the pointer is currently moving
let view = { ...HOME };

/** The sheet whose embedded page currently has the pointer. Never persisted:
 *  activation is a property of this browser tab, not of the desk. */
let activeId = null;

function emptyLayout() {
  return { sheets: {}, piles: {}, next_z: 1, next_pile: 1, viewport: { ...HOME } };
}

function adoptGeometry(geometry) {
  if (geometry) state.geometry = geometry;
}

function indexSheets() {
  sheetsById = new Map(state.sheets.map((s) => [s.id, s]));
}

/** Take a sheet as the desk last described it. */
function adopt(sheet) {
  clockWork(sheet);
  if (sheetsById.has(sheet.id)) Object.assign(sheetsById.get(sheet.id), sheet);
  else {
    state.sheets.push(sheet);
    indexSheets();
  }
}

// --- api ------------------------------------------------------------------

/** The server says what is wrong in words meant to be read. */
async function refusal(resp) {
  const text = await resp.text();
  try {
    return new Error(JSON.parse(text).error);
  } catch (err) {
    return new Error(text);
  }
}

async function apiGet(path) {
  const resp = await fetch(path, { cache: 'no-store' });
  if (!resp.ok) throw await refusal(resp);
  return resp.json();
}

async function apiPost(path, body) {
  const resp = await fetch(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!resp.ok) throw await refusal(resp);
  return resp.json();
}

/** Send one layout transition and adopt the state the server hands back. */
async function layoutOp(op, params) {
  try {
    const { layout, geometry } = await apiPost('/api/layout', { op, ...params });
    state.layout = layout;
    adoptGeometry(geometry);
    render();
  } catch (err) {
    console.error('layout', op, err);
    await refresh();
  }
}

// The server this page was loaded from. A different one answering means the
// desk was reinstalled: the page is running code the server no longer serves.
let boot = null;
let reloadPending = false;

function reloadWhenIdle() {
  reloadPending = true;
  if (!commentInProgress()) location.reload();
}

async function refresh() {
  const fresh = await apiGet('/api/state');
  if (boot === null) boot = fresh.boot;
  else if (fresh.boot !== boot) return reloadWhenIdle();
  // A different desk than the one on screen: take its own viewport, not the
  // pan the user made on the last one.
  if (state.desk && fresh.desk !== state.desk) viewTouched = false;
  // What was saved while nobody could say so comes up as it would have.
  const up = sheetsById.get(fullscreenId);
  const newer = up && fresh.sheets.find((s) => s.id === up.id && s.save !== up.save);
  if (newer) swapInPlace(newer);
  for (const sheet of fresh.sheets) {
    clockWork(sheet);
    disarm(sheet);
  }
  state = fresh;
  indexSheets();
  renderDesks();
  const stored = state.layout.viewport;
  if (stored && !viewTouched) view = clampView({ x: stored.x, y: stored.y, scale: stored.scale });
  applyView();
  render();
  if (fullscreenId !== null && sheetsById.has(fullscreenId)) renderPins(sheetsById.get(fullscreenId));
}

// --- which desk -----------------------------------------------------------

/* Several desks, one of them out. The switcher lists them; the current one is
   the one every /desk lands on, so the page title says which it is. */
const deskSwitch = $('desk-switch');

function renderDesks() {
  const names = state.desks || [state.desk || 'main'];
  deskSwitch.textContent = '';
  for (const name of names) {
    const option = document.createElement('option');
    option.value = name;
    option.textContent = name;
    deskSwitch.appendChild(option);
  }
  deskSwitch.value = state.desk;
  document.title = state.desk && state.desk !== 'main' ? 'Desk \u2014 ' + state.desk : 'Desk';
  $('btn-remove-desk').disabled = state.sheets.length > 0 || names.length < 2;
}

async function deskOp(op, name) {
  try {
    await apiPost('/api/desks', { op, name });
  } catch (err) {
    console.error('desks', op, err);
    alert(err.message || String(err));
  }
  await refresh();
}

deskSwitch.addEventListener('change', () => deskOp('switch', deskSwitch.value));

$('btn-new-desk').addEventListener('click', () => {
  const name = prompt('Name the new desk');
  if (name && name.trim()) deskOp('create', name.trim());
});

$('btn-remove-desk').addEventListener('click', () => {
  if (state.sheets.length) return;
  if (confirm('Take the desk \u201c' + state.desk + '\u201d away? Its trash goes with it.')) {
    deskOp('remove', state.desk);
  }
});

// --- the slab -------------------------------------------------------------

desktop.style.width = DESK.w + 'px';
desktop.style.height = DESK.h + 'px';

// --- which desk you are sitting at ---------------------------------------

/* Two materials over one structure. A skin sets colours and which props are
   on; it can never move a sheet or change a gesture, because `desk.css` owns
   the geometry and holds no colour of its own. */
const SKINS = ['day', 'night'];

function applySkin(name) {
  const skin = SKINS.includes(name) ? name : 'day';
  document.documentElement.dataset.skin = skin;
  skinBtn.textContent = skin;
  try {
    localStorage.setItem('desk.skin', skin);
  } catch (err) {
    // A private window refuses storage. The skin still applies for this tab.
  }
}

function cycleSkin() {
  applySkin(SKINS[(SKINS.indexOf(document.documentElement.dataset.skin) + 1) % SKINS.length]);
}

// The head script already picked one before first paint; adopt its choice so
// the button's label and the document agree.
applySkin(document.documentElement.dataset.skin);
skinBtn.addEventListener('click', cycleSkin);

/* Every skin's pictures, held once the page is up. The cup is how the desk
   says it has lost its server, so it cannot be something that has to be
   fetched from there when the look is changed. */
const pictures = [];
window.addEventListener('load', () => {
  for (const sheet of document.styleSheets) {
    for (const rule of sheet.cssRules) {
      for (const [, url] of rule.cssText.matchAll(/url\(["']?(\/[\w-]+\.webp)/g)) {
        const picture = new Image();
        picture.src = url;
        pictures.push(picture);
      }
    }
  }
});

/** The region the view may explore: the slab, plus anything a previous,
 *  unbounded desk left outside it. Legacy sheets stay reachable, and — this is
 *  the point — are never moved by anything except the user's own hand. */
function clampRegion() {
  const box = state.geometry && state.geometry.bounds;
  let left = 0;
  let top = 0;
  let right = DESK.w;
  let bottom = DESK.h;
  if (box && box.w > 0 && box.h > 0) {
    left = Math.min(left, box.x);
    top = Math.min(top, box.y);
    right = Math.max(right, box.x + box.w);
    bottom = Math.max(bottom, box.y + box.h);
  }
  return { x: left, y: top, w: right - left, h: bottom - top };
}

/** Where one edge of the desk is allowed to sit, in screen pixels. */
function clampAxis(edge, span, lo, hi) {
  const min = hi - FLOOR_MARGIN - span;
  const max = lo + FLOOR_MARGIN;
  if (min > max) return lo + (hi - lo - span) / 2; // desk smaller than the window
  return Math.min(max, Math.max(min, edge));
}

/** Keep the desk on screen. No rubber-band: a bounce implies the desk moved on
 *  its own, and nothing here moves unless the user moves it. Panning simply
 *  stops, and the band of floor you are looking at says which edge you hit. */
function clampView(next) {
  const r = clampRegion();
  const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, next.scale));
  const left = clampAxis(next.x + r.x * scale, r.w * scale, INBOX_W, window.innerWidth);
  const top = clampAxis(next.y + r.y * scale, r.h * scale, 0, window.innerHeight);
  return { x: left - r.x * scale, y: top - r.y * scale, scale };
}

/** Paper does not hang off a real desk. A sheet left outside the slab by a
 *  previous, unbounded desk is pulled in only when the user drags it. */
function clampSheet(x, y, w, h) {
  const maxX = Math.max(EDGE_INSET, DESK.w - EDGE_INSET - w);
  const maxY = Math.max(EDGE_INSET, DESK.h - EDGE_INSET - h);
  return {
    x: Math.min(maxX, Math.max(EDGE_INSET, x)),
    y: Math.min(maxY, Math.max(EDGE_INSET, y)),
  };
}

/** Light the edge a dragged sheet has come up against. */
function markEdge(at, rawX, rawY) {
  desktop.classList.toggle('edge-w', at.x > rawX);
  desktop.classList.toggle('edge-e', at.x < rawX);
  desktop.classList.toggle('edge-n', at.y > rawY);
  desktop.classList.toggle('edge-s', at.y < rawY);
}

function clearEdges() {
  desktop.classList.remove('edge-w', 'edge-e', 'edge-n', 'edge-s');
}

// --- the desk transform ---------------------------------------------------

let viewTouched = false;
let viewSaveTimer = null;

const deskLayer = deskZoom.layer($('slide'), surface, (...how) => deskZoom.tendFigures(surface, ...how));

function applyView() {
  deskLayer.show(view);
  zoomReadout.textContent = Math.round(view.scale * 100) + '%';
  // Leaning in past 2x, the wood is only being magnified into mush, and the
  // figure is what you came for, so the fine grain fades out.
  document.body.classList.toggle('zoomed-in', view.scale > GRAIN_FADE_SCALE);
}

function setView(next, { persist = true } = {}) {
  view = clampView(next);
  viewTouched = true;
  applyView();
  if (persist) {
    clearTimeout(viewSaveTimer);
    viewSaveTimer = setTimeout(() => {
      apiPost('/api/layout', { op: 'viewport', ...view }).catch(() => {});
    }, 400);
  }
}

function toDesk(clientX, clientY) {
  return { x: (clientX - view.x) / view.scale, y: (clientY - view.y) / view.scale };
}

function zoomAt(clientX, clientY, factor) {
  const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
  const k = scale / view.scale;
  setView({
    x: clientX - (clientX - view.x) * k,
    y: clientY - (clientY - view.y) * k,
    scale,
  });
}

function goHome() {
  setView({ ...HOME });
}

/** Fit everything on the desk into the window — the zoomed-out overview. */
function goOverview() {
  const box = state.geometry.bounds || { x: 0, y: 0, w: DESK.w, h: DESK.h };
  if (box.w <= 0 || box.h <= 0) return goHome();
  const pad = 60;
  const left = 176; // the inbox strip covers this much of the window
  const availW = window.innerWidth - left - pad * 2;
  const availH = window.innerHeight - pad * 2 - 60;
  const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, Math.min(availW / box.w, availH / box.h, 1)));
  setView({
    x: left + pad + (availW - box.w * scale) / 2 - box.x * scale,
    y: pad + (availH - box.h * scale) / 2 - box.y * scale,
    scale,
  });
}

function fanOffset(i, w, h) {
  const step = state.geometry.fan_step;
  return { x: i * w * step.x, y: i * h * step.y };
}

/** A pile fans by its largest member, so the step is even down the stack. */
function pileSize(pile) {
  const members = pile.members.map((m) => state.layout.sheets[m]).filter(Boolean);
  const floor = state.geometry.default_size;
  return {
    w: Math.max(...members.map((s) => s.w), floor.w),
    h: Math.max(...members.map((s) => s.h), floor.h),
  };
}

// --- the pencil: an agent is at work --------------------------------------

/* While an agent is at work on a sheet a pencil writes on its paper margin,
   and the user is not asked for an opinion: what is on it is about to change.
   The desk says how long it has been and how much longer it will be believed,
   and not when, since its clock may not be this one's. */

/** Turn how long into when, by this page's clock. */
function clockWork(sheet) {
  const work = sheet.working;
  if (!work || 'until' in work) return;
  work.since = Date.now() - work.for * 1000;
  work.until = Date.now() + work.left * 1000;
}

const atWork = (sheet) => !!sheet && !!sheet.working && Date.now() < sheet.working.until;

function workWords(sheet) {
  const { why, count, since } = sheet.working;
  if (why === 'feedback') return 'agent has your ' + (count === 1 ? 'comment' : count + ' comments');
  const minutes = Math.floor((Date.now() - since) / 60000);
  return 'agent at work · saved ' + (minutes ? minutes + ' min ago' : 'just now');
}

/* The writing is a line of loops that comes out of the pencil and runs off to
   the left, so the pencil can stay where it is. It is worked out once, as the
   line and the point at every step of three loops, after which it is back
   where it began. It is animated as an attribute, which is painted, and not
   with CSS, which would make a layer of it: see `.slide`. */
const WRITING = (() => {
  const STEPS = 16; // to a loop
  const LOOPS = 3;
  const TAIL = 8; // loops still to be seen
  const at = (step, back) => {
    const turn = ((step - back) / STEPS) * 2 * Math.PI;
    const tall = 4.6 + 2 * Math.sin(turn / LOOPS + 0.6);
    return [40 + 1.9 * Math.sin(turn) - (back / STEPS) * 4.7, 17.5 - (tall * (1 - Math.cos(turn))) / 2];
  };
  const say = (point) => point.map((v) => v.toFixed(2)).join(' ');
  const lines = [];
  const points = [];
  for (let step = 0; step <= STEPS * LOOPS; step++) {
    points.push(say(at(step, 0)));
    lines.push('M' + Array.from({ length: STEPS * TAIL }, (_, back) => say(at(step, back))).join('L'));
  }
  return { lines, points };
})();
let pencils = 0;

function pencil() {
  const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const timing = 'dur="3s" repeatCount="indefinite"';
  const ink = 'pencil-ink-' + ++pencils;
  const el = document.createElement('span');
  el.className = 'pencil';
  el.innerHTML =
    '<svg viewBox="0 0 68 22" preserveAspectRatio="xMaxYMid slice" aria-hidden="true">' +
    '<linearGradient id="' + ink + '" gradientUnits="userSpaceOnUse" x1="2" x2="26"><stop class="faded"/><stop offset="1" class="ink"/></linearGradient>' +
    '<path class="writing" stroke="url(#' + ink + ')" d="' + WRITING.lines[0] + '">' +
    (still ? '' : '<animate attributeName="d" ' + timing + ' values="' + WRITING.lines.join(';') + '"/>') + '</path>' +
    '<g transform="translate(' + WRITING.points[0] + ')">' +
    (still ? '' : '<animateTransform attributeName="transform" type="translate" ' + timing + ' values="' + WRITING.points.join(';') + '"/>') +
    '<g transform="rotate(-24)"><path class="wood" d="M0 0L6 -2.6V2.6Z"/><path class="lead" d="M0 0L2.2 -.95V.95Z"/>' +
    '<path class="body" d="M6 -2.6H20V2.6H6Z"/><path class="shade" d="M6 .5H20V2.6H6Z"/>' +
    '<path class="band" d="M20 -2.6H22V2.6H20Z"/><path class="rubber" d="M22 -2.6H23.6Q25 -2.6 25 -1.2V1.2Q25 2.6 23.6 2.6H22Z"/></g></g></svg>';
  return el;
}

/** Lay a pencil in `host`, ahead of `before`, or lift the one that is there. */
function setPencil(host, words, before) {
  let el = host.querySelector('.pencil');
  if (!words) return el && el.remove();
  if (!el) host.insertBefore((el = pencil()), before);
  el.title = words;
}

/** The pencil on a sheet, or on a closed pile with such a sheet in it. */
function setWork(el) {
  const pile = el.classList.contains('pile') && state.layout.piles[el.dataset.pileId];
  const at = (pile ? pile.members : [el.dataset.sheetId]).map((id) => sheetsById.get(id)).filter(atWork);
  const words = at.length && (pile ? at.map((s) => s.name + ': ' + workWords(s)).join('\n') : workWords(at[0]));
  setPencil(el.querySelector('.sheet-chrome'), words, el.querySelector('.sheet-version'));
}

function setInboxWork(item) {
  const sheet = sheetsById.get(item.dataset.inboxId);
  setPencil(item, atWork(sheet) && workWords(sheet), null);
}

const workBtn = $('fullscreen-work');

function showBarWork() {
  const sheet = sheetsById.get(fullscreenId);
  const on = atWork(sheet);
  workBtn.hidden = !on;
  setPencil(workBtn, on && workBtn.title, $('fullscreen-work-words'));
  if (on) $('fullscreen-work-words').textContent = workWords(sheet);
  // One already being written is let finish.
  commentBtn.disabled = on && !commentInProgress();
  commentBtn.title = on ? 'An agent is working on this. You can comment when it is done.' : 'Comment (c)';
  placePicked();
}

function showWork(sheet) {
  for (const el of nodes.values()) if (el.dataset.sheetId === sheet.id || pileOf(sheet.id) === el.dataset.pileId) {
    if (el.querySelector('.sheet-chrome')) setWork(el);
  }
  const waiting = inboxItems.querySelector('[data-inbox-id="' + sheet.id + '"]');
  if (waiting) setInboxWork(waiting);
  if (fullscreenId === sheet.id) showBarWork();
}

/** The user knows better: nobody is working on this. */
workBtn.addEventListener('click', async () => {
  try {
    const { sheets } = await apiPost('/api/done', { sheet_id: fullscreenId });
    changeInPlace(sheets[0]);
  } catch (err) {
    showFeedbackNote(String(err.message || err));
  }
});

// The desk says when an agent is done. When one has only gone quiet it says
// nothing, having said already how long that would be believed.
setInterval(() => {
  for (const sheet of state.sheets) {
    if (!sheet.working) continue;
    if (!atWork(sheet)) {
      sheet.working = null;
      ringSheet(sheet);
    }
    showWork(sheet);
  }
}, 1000);

// --- rendering ------------------------------------------------------------

function contentNode(sheet) {
  if (IMAGE_KINDS.has(sheet.kind)) {
    const img = document.createElement('img');
    img.draggable = false;
    img.alt = sheet.name;
    img.addEventListener('error', () => markBroken(img.parentElement, sheet));
    img.addEventListener('load', () => deskLayer.wake());
    return img;
  }
  const frame = document.createElement('iframe');
  frame.setAttribute('title', sheet.name);
  // No allow-same-origin: the embedded page runs in an opaque origin and so
  // cannot reach the desk's DOM, storage, or API. This is the escape hatch's
  // fence.
  frame.setAttribute('sandbox', 'allow-scripts allow-popups allow-forms');
  // A page nobody has panned to yet need not run.
  frame.loading = 'lazy';
  return frame;
}

function markBroken(body, sheet) {
  if (!body || body.querySelector('.sheet-broken')) return;
  const note = document.createElement('div');
  note.className = 'sheet-broken';
  note.textContent = sheet.name + ' could not be rendered';
  body.appendChild(note);
}

/** Fill (or refresh) a sheet body. Only ever touches src when it changed. */
function fillBody(body, sheet) {
  body.dataset.sheetContent = sheet.id;
  const wantsFrame = FRAME_KINDS.has(sheet.kind);
  let node = body.querySelector('img, iframe');
  const wrongType = node && (node.tagName === 'IFRAME') !== wantsFrame;
  if (!node || wrongType || body.dataset.kind !== sheet.kind) {
    body.textContent = '';
    node = contentNode(sheet);
    // It takes over from its picture between one frame and the next.
    if (!wantsFrame) {
      node.decoding = 'sync';
      // It may be of another shape than the one it was laid out for.
      node.addEventListener('load', () => deskZoom.release(node));
    }
    body.classList.toggle('pictured', !wantsFrame);
    body.appendChild(node);
    const shield = document.createElement('div');
    shield.className = 'sheet-shield';
    body.appendChild(shield);
    body.dataset.kind = sheet.kind;
    body.dataset.url = '';
  }
  if (body.dataset.url !== sheet.content_url) {
    const broken = body.querySelector('.sheet-broken');
    if (broken) broken.remove();
    if (sheet.pages) node.dataset.tall = sheet.pages[0].h / sheet.pages[0].w;
    node.src = sheet.content_url;
    body.dataset.url = sheet.content_url;
  }
  // A picture would stop a figure that moves, and get the shape wrong of one
  // that does not say what shape it is.
  body.toggleAttribute('data-live', sheet.moves || !sheet.natural_size);
}

function buildSheet(sheet) {
  const el = document.createElement('div');
  el.className = 'sheet';
  el.dataset.sheetId = sheet.id;

  const chrome = document.createElement('div');
  chrome.className = 'sheet-chrome';
  const name = document.createElement('span');
  name.className = 'sheet-name';
  const origin = document.createElement('span');
  origin.className = 'sheet-origin';
  const version = document.createElement('span');
  version.className = 'sheet-version';
  // The open-comment count. On the margin, never over the figure: the
  // fullscreen pins are the one accepted exception to that rule.
  const comments = document.createElement('span');
  comments.className = 'sheet-comments';
  comments.hidden = true;
  const grow = document.createElement('button');
  grow.className = 'sheet-grow';
  grow.title = 'Enlarge (or double-click)';
  grow.textContent = '\u2197';
  grow.addEventListener('click', (e) => {
    e.stopPropagation();
    const host = grow.closest('.sheet, .pile');
    if (host && host.dataset.sheetId) openFullscreen(host.dataset.sheetId);
  });

  const bin = document.createElement('button');
  bin.className = 'sheet-trash';
  bin.title = 'Throw away';
  bin.textContent = '×';
  bin.addEventListener('click', (e) => {
    e.stopPropagation();
    // Read the sheet off the element, never off the closure: a pile element is
    // reused across changes of top member, so a captured id goes stale.
    const host = bin.closest('.sheet, .pile');
    if (host && host.dataset.sheetId) trashSheet(host.dataset.sheetId);
  });
  chrome.append(name, origin, version, comments, grow, bin);

  const body = document.createElement('div');
  body.className = 'sheet-body';

  const handle = document.createElement('div');
  handle.className = 'resize-handle';
  handle.dataset.role = 'resize';

  el.append(chrome, body, handle);
  return el;
}

/* Where a sheet came from, spelled the way scp would: a sheet sent from
   another machine is `origin:path`, a sheet published here is its path. */
function whereFrom(sheet) {
  return sheet.origin ? sheet.origin + ':' + sheet.source_path : sheet.source_path;
}

/** The margin says which version is up, and that a PDF has more than the
 *  first page, which is all of it that lies on the desk. */
function setVersion(el, sheet) {
  const pages = sheet.pages ? sheet.pages.length : 1;
  el.querySelector('.sheet-version').textContent = 'v' + sheet.version + (pages > 1 ? ' · ' + pages + ' pp' : '');
}

function updateSheetEl(el, sheet, placement, { z, x, y }) {
  el.querySelector('.sheet-name').textContent = sheet.name;
  el.querySelector('.sheet-name').title = whereFrom(sheet);
  const origin = el.querySelector('.sheet-origin');
  origin.textContent = sheet.origin ? 'from ' + sheet.origin : '';
  origin.hidden = !sheet.origin;
  setVersion(el, sheet);
  setWork(el);
  setCommentBadge(el, sheet);
  fillBody(el.querySelector('.sheet-body'), sheet);
  el.style.zIndex = z;
  el.classList.toggle('active', activeId === sheet.id && el.classList.contains('sheet'));
  // A sheet the pointer is holding owns its own geometry until the gesture
  // ends. Writing it here would snap a drag or a resize back mid-gesture.
  if (!held.has(el.dataset.key)) {
    el.style.width = placement.w + 'px';
    el.style.height = placement.h + 'px';
    el.style.transform = 'translate(' + x + 'px, ' + y + 'px)';
  }
}

function render() {
  const wanted = new Set();
  const layout = state.layout;

  for (const [id, placement] of Object.entries(layout.sheets)) {
    if (placement.inbox || placement.pile) continue;
    const sheet = sheetsById.get(id);
    if (!sheet) continue;
    const key = 'sheet:' + id;
    wanted.add(key);
    let el = nodes.get(key);
    if (!el) {
      el = buildSheet(sheet);
      el.dataset.key = key;
      nodes.set(key, el);
      surface.appendChild(el);
    }
    updateSheetEl(el, sheet, placement, { z: placement.z, x: placement.x, y: placement.y });
  }

  for (const [pileId, pile] of Object.entries(layout.piles)) {
    const members = pile.members.filter((m) => sheetsById.has(m));
    if (!members.length) continue;
    if (pile.open) {
      const frameKey = 'frame:' + pileId;
      wanted.add(frameKey);
      let frame = nodes.get(frameKey);
      if (!frame) {
        frame = document.createElement('div');
        frame.className = 'pile-open-frame';
        frame.dataset.pileId = pileId;
        // A fanned pile has no `.pile` element left to click a second time, so
        // it carries its own way back — the counterpart of the count badge.
        const collapse = document.createElement('button');
        collapse.className = 'pile-collapse';
        collapse.title = 'Collapse the pile';
        collapse.textContent = 'collapse';
        collapse.addEventListener('click', (e) => {
          e.stopPropagation();
          layoutOp('toggle_pile', { pile_id: frame.dataset.pileId });
        });
        frame.appendChild(collapse);
        nodes.set(frameKey, frame);
        surface.appendChild(frame);
      }
      const { w, h } = pileSize(pile);
      const last = fanOffset(members.length - 1, w, h);
      frame.style.left = pile.x - 12 + 'px';
      frame.style.top = pile.y - 12 + 'px';
      frame.style.width = w + last.x + 24 + 'px';
      frame.style.height = h + last.y + 24 + 'px';
      frame.style.zIndex = pile.z;

      members.forEach((id, i) => {
        const key = 'sheet:' + id;
        wanted.add(key);
        const sheet = sheetsById.get(id);
        let el = nodes.get(key);
        if (!el) {
          el = buildSheet(sheet);
          el.dataset.key = key;
          nodes.set(key, el);
          surface.appendChild(el);
        }
        el.dataset.pileId = pileId;
        const off = fanOffset(i, w, h);
        updateSheetEl(el, sheet, layout.sheets[id], {
          z: pile.z + 1 + i,
          x: pile.x + off.x,
          y: pile.y + off.y,
        });
      });
    } else {
      const key = 'pile:' + pileId;
      wanted.add(key);
      const topId = members[members.length - 1];
      const sheet = sheetsById.get(topId);
      let el = nodes.get(key);
      if (!el) {
        el = buildSheet(sheet);
        el.classList.remove('sheet');
        el.classList.add('pile');
        el.querySelector('.resize-handle').remove();
        // In the chrome's flow, not floating over it: a badge pinned to the
        // corner sits on top of the × and swallows every attempt to use it.
        const badge = document.createElement('span');
        badge.className = 'pile-badge';
        badge.title = 'Sheets in this pile';
        el.querySelector('.sheet-chrome').insertBefore(badge, el.querySelector('.sheet-trash'));
        el.dataset.key = key;
        nodes.set(key, el);
        surface.appendChild(el);
      }
      el.dataset.pileId = pileId;
      el.dataset.topId = topId;
      // The element outlives any one top member, so its identity has to be
      // rewritten every render or the chrome acts on the sheet it used to show.
      el.dataset.sheetId = topId;
      el.querySelector('.pile-badge').textContent = members.length;
      const placement = layout.sheets[topId];
      updateSheetEl(el, sheet, placement, { z: pile.z, x: pile.x, y: pile.y });
    }
  }

  for (const [key, el] of nodes) {
    if (!wanted.has(key)) {
      el.remove();
      nodes.delete(key);
    }
  }
  // Gone, or in a closed pile, where Delete must not reach it unseen.
  if (activeId !== null && !nodes.has('sheet:' + activeId)) activeId = null;

  renderInbox();
  renderTrash();
  deskLayer.wake();
}

function renderInbox() {
  const ids = Object.entries(state.layout.sheets)
    .filter(([, p]) => p.inbox)
    .map(([id]) => id)
    .filter((id) => sheetsById.has(id));
  inboxCount.textContent = ids.length;
  inboxEmpty.hidden = ids.length > 0;
  // An item already here is kept: a preview that is a page of its own would
  // otherwise load again every time anything on the desk moved.
  const here = new Map([...inboxItems.children].map((item) => [item.dataset.inboxId, item]));
  for (const id of ids) {
    const sheet = sheetsById.get(id);
    let item = here.get(id);
    here.delete(id);
    if (!item) {
      item = buildInboxItem(sheet);
      inboxItems.appendChild(item);
    }
    const preview = item.querySelector('.preview');
    // An HTML sheet may run a whole application, which can wait until it is
    // on the desk.
    if (sheet.kind !== 'html') fillBody(preview, sheet);
    else Object.assign(preview, { className: 'preview preview-generic', textContent: '.html' });
    setInboxWork(item);
  }
  for (const item of here.values()) item.remove();
}

function buildInboxItem(sheet) {
  const item = document.createElement('div');
  item.className = 'inbox-item';
  item.dataset.inboxId = sheet.id;
  const preview = document.createElement('div');
  preview.className = 'preview';
  const label = document.createElement('span');
  label.className = 'label';
  label.textContent = sheet.name;
  label.title = whereFrom(sheet);
  item.append(preview, label);
  if (sheet.origin) {
    const from = document.createElement('span');
    from.className = 'from';
    from.textContent = 'from ' + sheet.origin;
    item.appendChild(from);
  }
  return item;
}

function renderTrash() {
  trashCount.textContent = state.trash.length;
  trashEmpty.hidden = state.trash.length > 0;
  trashItems.textContent = '';
  for (const sheet of state.trash) {
    const row = document.createElement('div');
    row.className = 'trash-item';
    const name = document.createElement('span');
    name.className = 'name';
    name.textContent = sheet.origin ? sheet.name + ' \u2014 from ' + sheet.origin : sheet.name;
    name.title = whereFrom(sheet);
    const restore = document.createElement('button');
    restore.textContent = 'restore';
    restore.addEventListener('click', () => restoreSheet(sheet.id));
    row.append(name, restore);
    trashItems.appendChild(row);
  }
}

// --- updates in place -----------------------------------------------------

/** A sheet was saved. Swap its pixels, and unless there is more to come paint
 *  a ring: it is ready to look at. Nothing else. */
function swapInPlace(sheet) {
  const previous = sheetsById.get(sheet.id);
  clockWork(sheet);
  disarm(sheet);
  const newer = previous && previous.save !== sheet.save; // it may only have been handed over
  if (newer && fullscreenId === sheet.id && fullscreenSave === null && commentInProgress()) {
    fullscreenSave = previous.save;
    heldBack = true;
    editorHint.textContent = 'Saved again since · you are still on the one you began with · Enter saves';
  }
  adopt(sheet);
  const bodies = surface.querySelectorAll('[data-sheet-content="' + sheet.id + '"]');
  for (const body of bodies) {
    fillBody(body, sheet);
    const el = body.closest('.sheet, .pile');
    if (!el) continue; // in the inbox
    setVersion(el, sheet);
    setCommentBadge(el, sheet);
  }
  if (inboxItems.querySelector('[data-inbox-id="' + sheet.id + '"]')) renderInbox();
  showWork(sheet);
  if (!atWork(sheet)) ringSheet(sheet);
  if (fullscreenId === sheet.id) {
    fillFullscreen(fullscreenSheet(), { keepView: true });
    renderPins(sheet);
  }
}

/** Say that a sheet is ready, wherever it is to be seen. */
function ringSheet(sheet) {
  ring(nodes.get('sheet:' + sheet.id));
  ring(inboxItems.querySelector('[data-inbox-id="' + sheet.id + '"]'));
  // A collapsed pile shows only its top sheet, so a member updating underneath
  // would otherwise be silent. The ring is what says something in there changed.
  const pileId = pileOf(sheet.id);
  if (pileId) ring(nodes.get('pile:' + pileId));
  if (fullscreenId === sheet.id && fullscreenSave === null) ring(fullscreenHolder);
}

const ringTimers = new WeakMap();

function ring(el) {
  if (!el) return;
  clearTimeout(ringTimers.get(el)); // a second update must not cut its own ring short
  el.classList.remove('updated');
  void el.offsetWidth; // restart the animation
  el.classList.add('updated');
  ringTimers.set(el, setTimeout(() => el.classList.remove('updated'), RING_MS + 60));
}

// --- gestures -------------------------------------------------------------

let lastClick = { id: null, at: 0 };

/** Did this click complete a double-click on `id`?
 *
 *  The native dblclick cannot be trusted here — the drag shield retargets it
 *  away from the sheet — so the pair is recognised from the sheet the pointer
 *  actually went down on. Both the desk and the inbox ask this same question.
 */
function completesDoubleClick(id) {
  const now = Date.now();
  if (lastClick.id === id && now - lastClick.at < DOUBLE_CLICK_MS) {
    lastClick = { id: null, at: 0 };
    return true;
  }
  lastClick = { id: id, at: now };
  return false;
}

viewportEl.addEventListener('pointerdown', (e) => {
  if (e.button !== 0 && e.button !== 1) return;
  // A sheet's own controls answer their click. Starting a gesture underneath
  // one swallows it — that is how the pile's × used to fan the pile instead.
  if (e.target.closest('.sheet-trash, .sheet-grow, .pile-collapse')) return;

  const resize = e.target.closest('.resize-handle');
  const sheetEl = e.target.closest('.sheet');
  const pileEl = e.target.closest('.pile');

  if (resize && sheetEl) return beginResize(e, sheetEl);
  if (sheetEl) return beginMove(e, sheetEl, 'sheet');
  if (pileEl) return beginMove(e, pileEl, 'pile');
  deactivate();
  if (e.button === 0 && anyPileOpen()) layoutOp('close_piles', {});
  beginPan(e);
});

function anyPileOpen() {
  return Object.values(state.layout.piles).some((p) => p.open);
}

/** --- activation ---------------------------------------------------------
 *
 *  Every sheet drags from anywhere, which means an embedded page has to be
 *  covered by default or it would eat the gesture. A click — not a drag — on
 *  a covered sheet lifts its cover so the plot inside becomes interactive.
 *  Clicking another sheet, clicking the desk, or Escape puts the cover back.
 *  This lives entirely in the page; the desk's layout never learns about it.
 */
let pendingActivation = null;

/** Activation waits out the double-click window. Lifting the shield on the
 *  first click sends the second one into the iframe, and a framed sheet can
 *  then never be enlarged by double-clicking it. */
function activateSoon(id) {
  cancelActivation();
  pendingActivation = setTimeout(() => {
    pendingActivation = null;
    activate(id);
  }, DOUBLE_CLICK_MS);
}

function cancelActivation() {
  if (pendingActivation === null) return;
  clearTimeout(pendingActivation);
  pendingActivation = null;
}

function activate(id) {
  if (activeId === id) return;
  deactivate();
  activeId = id;
  const el = nodes.get('sheet:' + id);
  if (el) el.classList.add('active');
}

function deactivate() {
  cancelActivation();
  if (activeId === null) return;
  const el = nodes.get('sheet:' + activeId);
  if (el) el.classList.remove('active');
  activeId = null;
}

function isFramed(id) {
  const sheet = sheetsById.get(id);
  return !!sheet && FRAME_KINDS.has(sheet.kind);
}

function beginPan(e) {
  const start = { x: e.clientX, y: e.clientY, vx: view.x, vy: view.y };
  viewportEl.classList.add('panning');
  captureDrag(e, {
    move(ev) {
      setView({ x: start.vx + (ev.clientX - start.x), y: start.vy + (ev.clientY - start.y), scale: view.scale }, { persist: false });
    },
    up() {
      viewportEl.classList.remove('panning');
      setView(view);
    },
  });
}

function beginResize(e, sheetEl) {
  const id = sheetEl.dataset.sheetId;
  const placement = state.layout.sheets[id];
  const start = { x: e.clientX, y: e.clientY, w: placement.w, h: placement.h };
  const key = sheetEl.dataset.key;
  held.add(key);
  document.body.classList.add('dragging');
  const figure = sheetEl.querySelector('.sheet-body img');
  const sizeAt = (ev) => {
    const floor = state.geometry.min_size;
    // Growing a sheet stops at the edge of the desk, the same way sliding one
    // does. A sheet a previous, unbounded desk left off the slab has no room
    // to measure against, so it keeps the old, unbounded behaviour.
    const roomW = placement.x < DESK.w ? Math.max(floor, DESK.w - EDGE_INSET - placement.x) : Infinity;
    const roomH = placement.y < DESK.h ? Math.max(floor, DESK.h - EDGE_INSET - placement.y) : Infinity;
    return {
      w: Math.min(roomW, Math.max(floor, start.w + (ev.clientX - start.x) / view.scale)),
      h: Math.min(roomH, Math.max(floor, start.h + (ev.clientY - start.y) / view.scale)),
    };
  };

  captureDrag(e, {
    move(ev) {
      const { w, h } = sizeAt(ev);
      sheetEl.style.width = w + 'px';
      sheetEl.style.height = h + 'px';
      if (figure) deskZoom.release(figure);
    },
    up(ev) {
      held.delete(key);
      document.body.classList.remove('dragging');
      const { w, h } = sizeAt(ev);
      layoutOp('resize', { sheet_id: id, w: Math.round(w), h: Math.round(h) });
    },
  });
}

function beginMove(e, el, type) {
  const key = el.dataset.key;
  const pileId = type === 'pile' ? el.dataset.pileId : null;
  const id = type === 'sheet' ? el.dataset.sheetId : el.dataset.topId;
  const origin =
    type === 'pile'
      ? { x: state.layout.piles[pileId].x, y: state.layout.piles[pileId].y }
      : pileOf(id)
        ? currentFannedPosition(id)
        : { x: state.layout.sheets[id].x, y: state.layout.sheets[id].y };
  const start = { x: e.clientX, y: e.clientY };
  const size = type === 'pile' ? pileSize(state.layout.piles[pileId]) : state.layout.sheets[id];
  const at = (ev) => {
    const rawX = origin.x + (ev.clientX - start.x) / view.scale;
    const rawY = origin.y + (ev.clientY - start.y) / view.scale;
    const spot = clampSheet(rawX, rawY, size.w, size.h);
    spot.raw = { x: rawX, y: rawY };
    return spot;
  };
  let moved = false;

  if (type === 'sheet') layoutOp('raise', { sheet_id: id });
  held.add(key);
  el.classList.add('dragging');
  document.body.classList.add('dragging');
  el.style.pointerEvents = 'none';

  captureDrag(e, {
    move(ev) {
      if (Math.abs(ev.clientX - start.x) > CLICK_SLOP || Math.abs(ev.clientY - start.y) > CLICK_SLOP) moved = true;
      const spot = at(ev);
      markEdge(spot, spot.raw.x, spot.raw.y);
      el.style.transform = 'translate(' + spot.x + 'px, ' + spot.y + 'px)';
      highlightDropTarget(ev, el, type);
    },
    up(ev) {
      // Read the trash zone before the class that shows it comes off: a
      // display:none element measures as a zero-size box at the origin, and
      // every drop would miss it.
      // Only a single sheet can be thrown away by dragging. A pile dropped
      // here just lands here: losing five figures to one gesture is not a
      // thing the user asked for, and not a thing to infer.
      const throwingAway = type !== 'pile' && overTrash(ev);
      held.delete(key);
      el.classList.remove('dragging');
      document.body.classList.remove('dragging');
      el.style.pointerEvents = '';
      clearDropHighlight();
      clearEdges();
      trashDrop.classList.remove('armed');

      if (!moved) {
        // A pile answers a click by fanning open; a sheet answers a second
        // click by going fullscreen. The native dblclick cannot be trusted
        // here — the drag shield retargets it away from the sheet — so the
        // pair is recognised from the sheet the pointer actually went down on.
        if (type === 'pile') return layoutOp('toggle_pile', { pile_id: pileId });
        if (completesDoubleClick(id)) {
          cancelActivation();
          return openFullscreen(id);
        }
        // A single click picks the sheet, which is the one Delete throws
        // away, and hands an embedded page the pointer. A click on such a
        // page's margin only takes the pointer back.
        deactivate();
        if (!isFramed(id) || !e.target.closest('.sheet-chrome')) activateSoon(id);
        return;
      }
      if (throwingAway) {
        trashSheet(id);
        return;
      }
      const spot = at(ev);
      const x = Math.round(spot.x);
      const y = Math.round(spot.y);

      if (type === 'pile') return layoutOp('move_pile', { pile_id: pileId, x, y });

      const onto = dropTarget(ev, el);
      if (onto && onto !== id) return layoutOp('pile', { sheet_id: id, onto });
      if (pileOf(id)) return layoutOp('unpile', { sheet_id: id, x, y });
      return layoutOp('move', { sheet_id: id, x, y });
    },
  });
}

function pileOf(id) {
  const placement = state.layout.sheets[id];
  return placement ? placement.pile : null;
}

function currentFannedPosition(id) {
  const pile = state.layout.piles[pileOf(id)];
  const { w, h } = pileSize(pile);
  const off = fanOffset(pile.members.indexOf(id), w, h);
  return { x: pile.x + off.x, y: pile.y + off.y };
}

/** The sheet under the pointer that a dragged sheet would be piled onto. */
function dropTarget(ev, dragged) {
  for (const el of document.elementsFromPoint(ev.clientX, ev.clientY)) {
    if (el === dragged || dragged.contains(el)) continue;
    const sheetEl = el.closest && el.closest('.sheet, .pile');
    if (!sheetEl || sheetEl === dragged) continue;
    return sheetEl.classList.contains('pile') ? sheetEl.dataset.topId : sheetEl.dataset.sheetId;
  }
  return null;
}

let highlighted = null;

function highlightDropTarget(ev, dragged, type) {
  const armed = type !== 'pile' && overTrash(ev);
  trashDrop.classList.toggle('armed', armed);
  const id = armed ? null : dropTarget(ev, dragged);
  const el = id ? nodes.get('sheet:' + id) || pileNodeFor(id) : null;
  if (el === highlighted) return;
  clearDropHighlight();
  if (el) {
    el.classList.add('drop-target');
    highlighted = el;
  }
}

function pileNodeFor(topId) {
  for (const [key, el] of nodes) {
    if (key.startsWith('pile:') && el.dataset.topId === topId) return el;
  }
  return null;
}

function clearDropHighlight() {
  if (highlighted) highlighted.classList.remove('drop-target');
  highlighted = null;
}

function overTrash(ev) {
  const r = trashDrop.getBoundingClientRect();
  return ev.clientX >= r.left && ev.clientX <= r.right && ev.clientY >= r.top && ev.clientY <= r.bottom;
}

function captureDrag(e, handlers) {
  // Deliberately no preventDefault here: it would suppress the compatibility
  // mouse events, and with them the dblclick that opens a sheet fullscreen.
  // Text selection is held off by `user-select: none` on the desk instead.
  const onMove = (ev) => handlers.move(ev);
  const onUp = (ev) => {
    window.removeEventListener('pointermove', onMove);
    window.removeEventListener('pointerup', onUp);
    window.removeEventListener('pointercancel', onUp);
    handlers.up(ev);
  };
  window.addEventListener('pointermove', onMove);
  window.addEventListener('pointerup', onUp);
  window.addEventListener('pointercancel', onUp);
}

// --- dragging out of the inbox -------------------------------------------

let ghost = null;

inboxItems.addEventListener('pointerdown', (e) => {
  const item = e.target.closest('.inbox-item');
  if (!item || e.button !== 0) return;
  const id = item.dataset.inboxId;
  const sheet = sheetsById.get(id);
  const placement = state.layout.sheets[id];
  const rect = item.getBoundingClientRect();
  // Where in the item the pointer took hold, as a fraction. An inbox item is
  // not the size the sheet will be, and the desk may be at any zoom, so only a
  // fraction survives the journey — a pixel offset lands the sheet elsewhere.
  const grab = {
    fx: rect.width ? (e.clientX - rect.left) / rect.width : 0.5,
    fy: rect.height ? (e.clientY - rect.top) / rect.height : 0.5,
  };
  let moved = false;

  document.body.classList.add('dragging');
  captureDrag(e, {
    move(ev) {
      if (!moved && Math.hypot(ev.clientX - e.clientX, ev.clientY - e.clientY) < CLICK_SLOP) return;
      moved = true;
      if (!ghost) ghost = makeGhost(sheet, placement);
      ghost.style.left = ev.clientX - grab.fx * ghost.offsetWidth + 'px';
      ghost.style.top = ev.clientY - grab.fy * ghost.offsetHeight + 'px';
      trashDrop.classList.toggle('armed', overTrash(ev));
    },
    up(ev) {
      // Measured before the class that shows the zone comes off: a display:none
      // element is a zero-size box at the origin, and every drop would miss it.
      const throwingAway = overTrash(ev);
      document.body.classList.remove('dragging');
      trashDrop.classList.remove('armed');
      if (ghost) {
        ghost.remove();
        ghost = null;
      }
      if (!moved) {
        if (completesDoubleClick(id)) openFullscreen(id);
        return;
      }
      if (throwingAway) return trashSheet(id);
      const inboxRect = $('inbox').getBoundingClientRect();
      if (ev.clientX < inboxRect.right) return; // dropped back into the strip
      const at = toDesk(ev.clientX, ev.clientY);
      const spot = clampSheet(
        at.x - grab.fx * placement.w,
        at.y - grab.fy * placement.h,
        placement.w,
        placement.h,
      );
      layoutOp('place', {
        sheet_id: id,
        x: Math.round(spot.x),
        y: Math.round(spot.y),
      });
    },
  });
});

function makeGhost(sheet, placement) {
  const el = document.createElement('div');
  el.id = 'drag-ghost';
  el.style.width = Math.max(40, placement.w * view.scale) + 'px';
  el.style.height = Math.max(30, placement.h * view.scale) + 'px';
  const node = contentNode(sheet);
  node.src = sheet.content_url;
  node.style.width = '100%';
  node.style.height = '100%';
  if (node.tagName === 'IMG') node.style.objectFit = 'contain';
  el.appendChild(node);
  document.body.appendChild(el);
  return el;
}

// --- trash ----------------------------------------------------------------

async function trashSheet(id) {
  try {
    await apiPost('/api/trash', { sheet_id: id });
  } catch (err) {
    console.error('trash', err);
  }
  await refresh();
}

async function restoreSheet(id) {
  try {
    await apiPost('/api/restore', { sheet_id: id });
  } catch (err) {
    console.error('restore', err);
  }
  await refresh();
}

$('btn-clear').addEventListener('click', async () => {
  if (!state.sheets.length) return;
  const n = state.sheets.length;
  if (!confirm(`Clear the desk? ${n} sheet${n === 1 ? '' : 's'} will go to the trash.`)) return;
  try {
    await apiPost('/api/clear', {});
  } catch (err) {
    console.error('clear', err);
  }
  await refresh();
});

$('btn-trash').addEventListener('click', () => {
  trashPanel.hidden = !trashPanel.hidden;
});
$('btn-trash-close').addEventListener('click', () => {
  trashPanel.hidden = true;
});

// --- fullscreen -----------------------------------------------------------

const fullscreenEl = $('fullscreen');
const fullscreenStage = $('fullscreen-stage');
const fullscreenHolder = $('fullscreen-holder');
const wordsLayer = $('fullscreen-words');
const pinsLayer = $('fullscreen-pins');
let fullscreenId = null;
// null follows the latest save; a number holds an earlier one.
let fullscreenSave = null;
/** Whether it does so only until the comment being written is done with. */
let heldBack = false;
let fullscreenView = { x: 0, y: 0, scale: 1 };
let naturalSize = { w: 1200, h: 900 };

/* How the sheet under the lamp is looked at. A `figure` is fitted whole to
   the window, and the wheel zooms it. What is longer than a window is read
   from the top instead, and the wheel scrolls it: `pages` are a PDF's, one
   under another, and a `frame` is a document that scrolls itself. */
let viewing = 'figure';
/** The bar's height above something being read, and the margin around it. */
const READING_TOP = 64;
const READING_PAD = 24;
/** How wide a PDF's page starts out, and the widest a markdown page is. */
const PAGE_W = 1000;
const COLUMN_W = 860;

viewportEl.addEventListener('dblclick', (e) => {
  const el = e.target.closest('.sheet, .pile');
  if (!el) return;
  const id = el.classList.contains('pile') ? el.dataset.topId : el.dataset.sheetId;
  if (id) openFullscreen(id);
});

function openFullscreen(id) {
  const sheet = sheetsById.get(id);
  if (!sheet) return;
  cancelActivation();
  cancelComment();
  closePopover();
  fullscreenId = id;
  fullscreenSave = null;
  $('fullscreen-name').textContent = whereFrom(sheet);
  fullscreenEl.hidden = false;
  fullscreenView = { x: 0, y: READING_TOP, scale: 1 };
  fullscreenStage.scrollTo(0, 0);
  fillFullscreen(sheet, { keepView: false });
  renderPins(sheet);
  focusSheet();
}

/** Give the sheet the keys, since most of them are for scrolling it. A page in
 *  a frame gets them once it can pass on the desk's own. */
function focusSheet() {
  (fullscreenHolder.querySelector('iframe[data-ready]') || fullscreenStage).focus({ preventScroll: true });
}

// Whether the next load of the fullscreen content should fit the view. Set
// per fill, not captured by the load handler: the handler fires again on
// every save that arrives, and one must never move the view.
let fitOnLoad = false;

function fillFullscreen(sheet, { keepView }) {
  const wantsFrame = FRAME_KINDS.has(sheet.kind);
  const pages = sheet.pages || [null];
  const was = viewing;
  viewing = wantsFrame ? 'frame' : pages.length > 1 ? 'pages' : 'figure';
  if (viewing !== was) {
    // Where the user was in the one is nowhere in the other.
    fullscreenStage.scrollTo(0, 0);
    keepView = false;
  }
  fullscreenEl.dataset.viewing = viewing;
  fullscreenHolder.dataset.kind = sheet.kind;
  fitOnLoad = !keepView;
  if (sheet.pages) naturalSize = sheet.natural_size;
  // One that could not be rendered left a note; the next one starts clean.
  const broken = fullscreenHolder.querySelector('.sheet-broken');
  if (broken) broken.remove();

  // Only the content is replaced: the pins layer stays, so a sheet whose kind
  // changed under its comments keeps them on screen.
  let old = [...fullscreenHolder.querySelectorAll('img:not(.part), iframe')];
  if (old.length && (old[0].tagName === 'IFRAME') !== wantsFrame) {
    for (const node of old) node.remove();
    old = [];
  }
  pages.forEach((page, i) => {
    const node = old[i] || contentNode(sheet);
    if (!old[i]) {
      node.loading = 'lazy';
      node.addEventListener('load', () => {
        sizeToContent(node);
        fullscreenLayer.wake();
      });
      fullscreenHolder.insertBefore(node, wordsLayer);
    }
    if (page) {
      // On whole pixels, for the sake of what may be laid over it.
      const top = Math.round(page.y);
      node.style.cssText = 'top:' + top + 'px;width:' + Math.round(page.w) + 'px;height:' + (Math.round(page.y + page.h) - top) + 'px';
      node.dataset.tall = page.h / page.w;
    } else node.style.cssText = '';
    const src = sheet.content_url + (i ? '&page=' + (i + 1) : '');
    if (node.getAttribute('src') === src) return;
    node.src = src;
    delete node.dataset.ready;
  });
  for (const node of old.slice(pages.length)) {
    deskZoom.release(node);
    node.remove();
  }
  layWords(sheet);
  if (keepView) sizeHolder();
  else fitFullscreen();
}

/** A PDF's size is the server's to say; any other image has one once it is
 *  here. A page in a frame takes the size it is given. */
function sizeToContent(node) {
  const sheet = fullscreenSheet();
  if (!sheet || sheet.pages || node.tagName === 'IFRAME') return;
  if (node.naturalWidth) naturalSize = { w: node.naturalWidth, h: node.naturalHeight };
  if (fitOnLoad) fitFullscreen();
  else sizeHolder();
}

const fullscreenLayer = deskZoom.layer($('fullscreen-slide'), fullscreenHolder, (scale, still) => {
  if (!still || fullscreenHolder.dataset.kind !== 'pdf') return false;
  for (const page of fullscreenHolder.querySelectorAll('img:not(.part)')) {
    if (page.complete && page.naturalWidth) deskZoom.tendPage(page, scale);
  }
  return false;
});

/** The holder is the figure's natural box; the pins are fractions of it. A
 *  new save with a different natural size resizes the box in place and
 *  leaves the view — scale, position, and an open popover — exactly as the
 *  user had it. */
function sizeHolder() {
  fullscreenHolder.style.width = naturalSize.w + 'px';
  fullscreenHolder.style.height = naturalSize.h + 'px';
  placePins();
  followPopover();
}

/** Keep the pins over the holder, where it is and as big as it is seen. */
function placePins() {
  const { x, y, scale } = fullscreenView;
  pinsLayer.style.transform = 'translate(' + x + 'px, ' + y + 'px)';
  pinsLayer.style.width = naturalSize.w * scale + 'px';
  pinsLayer.style.height = naturalSize.h * scale + 'px';
}

function fitFullscreen() {
  if (viewing !== 'figure') {
    // The width of a page, at the place it was already open.
    const room = fullscreenStage.clientWidth - READING_PAD * 2;
    const scale = viewing === 'frame' ? 1 : Math.min(PAGE_W, room) / naturalSize.w;
    applyFullscreenView();
    return zoomFullscreenAt(fullscreenStage.clientWidth / 2, READING_TOP, scale / fullscreenView.scale);
  }
  const pad = 48;
  const availW = window.innerWidth - pad * 2;
  const availH = window.innerHeight - pad * 2;
  const scale = Math.min(availW / naturalSize.w, availH / naturalSize.h);
  fullscreenView = {
    scale,
    x: (window.innerWidth - naturalSize.w * scale) / 2,
    y: (window.innerHeight - naturalSize.h * scale) / 2,
  };
  closePopover();
  sizeHolder();
  applyFullscreenView();
}

function applyFullscreenView() {
  const { scale } = fullscreenView;
  if (viewing !== 'figure') {
    const room = fullscreenStage.clientWidth - READING_PAD * 2;
    if (viewing === 'frame') {
      const widest = fullscreenHolder.dataset.kind === 'md' ? COLUMN_W : Infinity;
      naturalSize = {
        w: Math.min(room / scale, widest),
        h: (fullscreenStage.clientHeight - READING_TOP - READING_PAD) / scale,
      };
    }
    fullscreenView.x = READING_PAD + Math.max(0, (room - naturalSize.w * scale) / 2);
    fullscreenView.y = READING_TOP;
    sizeHolder();
  }
  fullscreenLayer.show(fullscreenView);
  placePins();
  followView();
}

/** What is beside a spot on the sheet but does not scale with it. */
function followView() {
  positionEditor();
  placePicked();
  followPopover();
}

function closeFullscreen() {
  feedbackNote.hidden = true;
  cancelComment();
  closePopover();
  fullscreenEl.hidden = true;
  fullscreenId = null;
  for (const node of fullscreenHolder.querySelectorAll('img, iframe, .sheet-broken')) node.remove();
  layWords(null);
  pinsLayer.textContent = '';
  pinsInBar.textContent = '';
}

$('fullscreen-close').addEventListener('click', closeFullscreen);
$('fullscreen-reset').addEventListener('click', fitFullscreen);

fullscreenStage.addEventListener('pointerdown', (e) => {
  if (e.target.closest('.pin-label')) return;
  closePopover();
  if (commentMode && e.button === 0 && e.target !== fullscreenStage && viewing !== 'frame') return beginCommentDrag(e);
  pick(null);
  if (viewing === 'frame' || wordsLayer.contains(e.target)) return;
  if (e.target === fullscreenStage && e.clientX > fullscreenStage.offsetWidth - 16) return; // its scrollbar
  const start = { x: e.clientX, y: e.clientY, vx: fullscreenView.x, vy: fullscreenView.y,
    left: fullscreenStage.scrollLeft, top: fullscreenStage.scrollTop };
  fullscreenStage.classList.add('panning');
  captureDrag(e, {
    move(ev) {
      const dx = ev.clientX - start.x;
      const dy = ev.clientY - start.y;
      if (viewing === 'pages') return fullscreenStage.scrollTo(start.left - dx, start.top - dy);
      fullscreenView.x = start.vx + dx;
      fullscreenView.y = start.vy + dy;
      applyFullscreenView();
    },
    up() {
      fullscreenStage.classList.remove('panning');
    },
  });
});

function zoomFullscreenAt(clientX, clientY, factor) {
  closePopover();
  const [least, most] = viewing === 'figure' ? [0.02, MAX_SCALE * 4] : [0.25, MAX_SCALE];
  const next = Math.min(most, Math.max(least, fullscreenView.scale * factor));
  const k = next / fullscreenView.scale;
  const from = { x: clientX - fullscreenView.x, y: clientY - fullscreenView.y };
  if (viewing === 'figure') {
    fullscreenView = { scale: next, x: clientX - from.x * k, y: clientY - from.y * k };
    return applyFullscreenView();
  }
  // What is under the pointer stays there by scrolling to it instead.
  const { scrollLeft, scrollTop } = fullscreenStage;
  if (viewing === 'frame') tellFrame('scroll', { by: (from.y - from.y / k) / fullscreenView.scale });
  fullscreenView.scale = next;
  applyFullscreenView();
  fullscreenStage.scrollTo(
    (scrollLeft + from.x) * k + fullscreenView.x - clientX,
    (scrollTop + from.y) * k + fullscreenView.y - clientY,
  );
}

// A plain wheel zooms a figure, and scrolls anything longer, which is what the
// browser does with one that is left alone. A pinch is handled with the desk's.
fullscreenStage.addEventListener(
  'wheel',
  (e) => {
    if (e.ctrlKey || e.metaKey || viewing !== 'figure') return;
    e.preventDefault();
    zoomFullscreenAt(e.clientX, e.clientY, wheelZoom(wheelPixels(e).y, 0.0015));
  },
  { passive: false }
);
fullscreenStage.addEventListener('scroll', () => {
  followView();
  fullscreenLayer.wake();
});

// --- the words of a PDF ----------------------------------------------------

/* A page of a PDF is a picture. Its words lie over it, unseen, a line at a
   time where the server found them, so that they can be selected, copied and
   commented on like any others. */

/** Each line laid over the pages: its box in points, and its text node. */
let lines = [];
/** Those lines as one text, to find passages in; null until they are here. */
let words = null;

async function layWords(sheet) {
  const url = sheet && sheet.pages ? sheet.content_url + '&words' : '';
  if (wordsLayer.dataset.url === url) return;
  wordsLayer.dataset.url = url;
  wordsLayer.textContent = '';
  pick(null);
  lines = [];
  words = null;
  if (!url) return;
  let found;
  try {
    found = await apiGet(url);
  } catch (err) {
    return console.error('words', err);
  }
  if (wordsLayer.dataset.url !== url) return; // another save has come up
  const ruler = document.createElement('canvas').getContext('2d');
  ruler.font = '100px sans-serif';
  found.forEach((page, i) => {
    const { y, w, h } = sheet.pages[i];
    for (const line of page) {
      const box = { x: line.x * w, y: y + line.y * h, w: line.w * w, h: line.h * h };
      const span = document.createElement('span');
      span.textContent = line.text + '\n'; // so that what is copied, or quoted, has its lines
      span.style.left = box.x + 'px';
      span.style.top = box.y + 'px';
      span.style.fontSize = box.h + 'px';
      const drawn = (ruler.measureText(line.text).width * box.h) / 100;
      span.style.transform = 'scaleX(' + box.w / (drawn || 1) + ')';
      wordsLayer.appendChild(span);
      lines.push({ ...box, node: span.firstChild });
    }
  });
  words = deskPassage.flatten(wordsLayer);
  renderPins(sheet);
}

/** The place in the text nearest a point on screen. Left to the browser, a
 *  selection dragged between two lines leaps to the end of the document. */
function caretAt(clientX, clientY) {
  const r = fullscreenHolder.getBoundingClientRect();
  const x = (clientX - r.left) / fullscreenView.scale;
  const y = (clientY - r.top) / fullscreenView.scale;
  const away = (l) => Math.hypot(Math.max(l.x - x, 0, x - l.x - l.w), Math.max(l.y - y, 0, y - l.y - l.h));
  const { node } = lines.reduce((best, line) => (away(line) < away(best) ? line : best));
  const letter = document.createRange();
  let offset = 0;
  for (let high = node.length; offset < high; ) {
    const middle = (offset + high + 1) >> 1;
    letter.setStart(node, middle - 1);
    letter.setEnd(node, middle);
    const at = letter.getBoundingClientRect();
    if ((at.left + at.right) / 2 <= clientX) offset = middle;
    else high = middle - 1;
  }
  return { node, offset };
}

wordsLayer.addEventListener('mousedown', (e) => {
  if (e.button !== 0) return;
  e.preventDefault(); // the browser's own selection
  const selection = window.getSelection();
  const { node, offset } = caretAt(e.clientX, e.clientY);
  let start = offset;
  let end = offset;
  if (e.detail > 1) {
    // Twice takes the word, three times the line.
    const more = (i) => i >= 0 && i < node.length && (e.detail > 2 || /\S/.test(node.data[i]));
    while (more(start - 1)) start--;
    while (more(end)) end++;
  }
  selection.setBaseAndExtent(node, start, node, end);
  captureDrag(e, {
    move(ev) {
      if (e.detail > 1) return;
      const to = caretAt(ev.clientX, ev.clientY);
      selection.extend(to.node, to.offset);
    },
    up() {
      if (selection.isCollapsed || !words) return;
      const range = selection.getRangeAt(0);
      const anchor = deskPassage.read(words, range, selection.toString());
      if (anchor) pick({ anchor, spot: () => range.getBoundingClientRect() });
    },
  });
});

/** Where a passage is on a PDF, a rectangle for each line of it, in fractions
 *  of the holder. None when the words are not in this one. */
function linesOf(passage) {
  const range = words && deskPassage.find(words, passage);
  if (!range) return [];
  const whole = fullscreenHolder.getBoundingClientRect();
  return lines.filter((line) => range.intersectsNode(line.node)).map(({ node }) => {
    const part = document.createRange();
    part.selectNodeContents(node);
    if (node === range.startContainer) part.setStart(node, range.startOffset);
    if (node === range.endContainer) part.setEnd(node, range.endOffset);
    const r = part.getBoundingClientRect();
    return {
      x: (r.left - whole.left) / whole.width,
      y: (r.top - whole.top) / whole.height,
      w: r.width / whole.width,
      h: r.height / whole.height,
    };
  });
}

// --- comments: pins on the sheet ------------------------------------------

/* The user pins a comment on a sheet, in fullscreen: on words, a rectangle, a
   point, or the whole of it. A comment is a record on the sheet — not layout —
   so nothing here can move anything. The pins are the one accepted exception
   to "nothing paints over a figure", and they are kept small for it.

   A box is stored as fractions of the content's natural box. Nothing the
   browser measured is sent: the holder is the natural box, so a fraction of
   its rect is a fraction of the figure at any zoom. Words are stored as
   themselves, with a few from either side.

   A page in a frame is an origin of its own, and draws its own pins: see
   frame.js, which the server puts in it. The desk tells it where they go and
   hears what the user selected. */

const pinsInBar = $('fullscreen-pins-sheet');
const commentBtn = $('fullscreen-comment');
const commentHint = $('comment-hint');
const pickedBtn = $('comment-selection');
const editorEl = $('comment-editor');
const editorText = $('comment-text');
const editorHint = editorEl.querySelector('.hint');
const popoverEl = $('comment-popover');
const EDITOR_HINT = editorHint.textContent;

/** Armed: the next drag or click on the figure places a comment. */
let commentMode = false;
/** The anchor being typed for, once a spot has been chosen, and where on
 *  screen that spot is. `undefined` means no editor is open; `null` is a
 *  comment on the whole sheet. */
let pendingAnchor;
let pendingSpot = null;
let pendingPin = null;
/** The words selected now, which the next comment would be on. */
let picked = null; // { anchor, spot }
/** The comments a page in a frame has been told to mark. */
let framePins = [];
/** The comment whose popover is showing. */
let openCommentId = null;
/** What on screen it is by, and the anchor that is a mark for. */
let popoverAt = null;
let popoverAnchor = null;

function commentInProgress() {
  return commentMode || !editorEl.hidden;
}

function fullscreenSheet() {
  const sheet = fullscreenId === null ? null : sheetsById.get(fullscreenId);
  if (!sheet) return null;
  if (fullscreenSave === null) return sheet;
  const record = (sheet.history || []).find((v) => v.n === fullscreenSave);
  if (!record) { fullscreenSave = null; return sheet; }
  return { ...sheet, save: record.n, version: record.version, kind: record.kind, natural_size: record.natural_size, pages: record.pages,
    content_url: record.content_url, download_url: record.download_url,
    open_comments: sheet.comments.filter((c) => c.open_on.includes(record.n)).length };
}

const versionSelect = $('fullscreen-version');
const keepBtn = $('fullscreen-keep');
versionSelect.addEventListener('change', () => {
  const wanted = Number(versionSelect.value);
  cancelComment();
  closePopover();
  const latest = sheetsById.get(fullscreenId);
  fullscreenSave = wanted === latest.save ? null : wanted;
  const sheet = fullscreenSheet();
  fillFullscreen(sheet, { keepView: false });
  renderPins(sheet);
});
/** What is on screen is worth going back to, whatever the agent does next. */
keepBtn.addEventListener('click', async () => {
  const sheet = fullscreenSheet();
  if (!sheet) return;
  keepBtn.disabled = true;
  try {
    changeInPlace((await apiPost('/api/keep', { sheet_id: sheet.id, save: sheet.save })).sheet);
  } catch (err) {
    showFeedbackNote(String(err.message || err));
    await refresh();
  }
});

/** The versions, newest first, and under them what an agent saved on the way
 *  from one to the next, which has no number and goes by the time. */
function listVersions(sheet) {
  versionSelect.textContent = '';
  const saves = document.createElement('optgroup');
  saves.label = 'agent’s saves';
  const today = new Date().toDateString();
  for (const record of [...sheet.history].reverse()) {
    const latest = record === sheet.history.at(-1);
    const option = document.createElement('option');
    option.value = record.n;
    option.selected = record.n === sheet.save;
    if (record.marked || latest) {
      option.textContent = 'v' + record.version;
      versionSelect.appendChild(option);
    } else {
      const at = new Date(record.created_at * 1000);
      const day = at.toDateString() === today ? '' : at.toLocaleDateString([], { day: 'numeric', month: 'short' }) + ' ';
      option.textContent = day + at.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      saves.appendChild(option);
    }
  }
  if (saves.firstChild) versionSelect.appendChild(saves);
  const { kept } = sheet.history.find((v) => v.n === sheet.save);
  keepBtn.disabled = kept;
  keepBtn.textContent = kept ? 'kept' : 'keep';
  keepBtn.title = kept ? 'This one stays' : 'Keep this one as a version, whatever is saved after it';
}

function setCommentBadge(el, sheet) {
  const badge = el.querySelector('.sheet-comments');
  if (!badge) return;
  const n = sheet.open_comments || 0;
  badge.hidden = n === 0;
  badge.textContent = n;
  badge.title = n === 1 ? '1 open comment' : n + ' open comments';
}

/** A sheet's record changed — a comment came or went. Update what shows it
 *  and nothing else: no re-render, no layout. */
function changeInPlace(sheet) {
  const previous = sheetsById.get(sheet.id);
  if (!previous) return;
  // Told of a save ahead of the save itself: take it as one, or the picture
  // would be the old one under the new one's number.
  if (sheet.save > previous.save) return swapInPlace(sheet);
  const was = atWork(previous);
  clockWork(sheet);
  disarm(sheet);
  adopt(sheet);
  showWork(sheet);
  if (was && !atWork(sheet)) ringSheet(sheet); // it has been handed over
  for (const el of nodes.values()) {
    if (el.dataset.sheetId !== sheet.id) continue;
    setVersion(el, sheet); // marking an earlier save moves the latest one's number
    setCommentBadge(el, sheet);
  }
  if (fullscreenId === sheet.id) renderPins(sheet);
}

/* The feedback button is how the user asks the agent to read the comments,
   without leaving the page. The browser cannot reach the agent's chat, so
   the click does two things: it copies the command the user would have
   typed, and it tells the desk, which wakes any `desk feedback --wait` in
   scope. The note says which of the two actually happened. Nothing here
   changes a comment. */
const feedbackBtn = $('fullscreen-feedback');
const feedbackNote = $('feedback-note');
let feedbackNoteTimer = null;

/** Only a local sheet with open comments can be asked about: a sent sheet's
 *  script is on another machine, and no comments is nothing to read. */
function setFeedbackButton(sheet) {
  feedbackBtn.hidden = !!sheet.origin || fullscreenSave !== null;
  feedbackBtn.disabled = !(sheet.open_comments > 0);
}

function copyText(text) {
  // The desk is plain HTTP on the tailnet, which is not a secure context,
  // so the clipboard API may be missing; the old selection route still works.
  if (navigator.clipboard && window.isSecureContext) {
    return navigator.clipboard.writeText(text).then(() => true, () => false);
  }
  const area = document.createElement('textarea');
  area.value = text;
  area.setAttribute('readonly', '');
  area.style.position = 'fixed';
  area.style.opacity = '0';
  document.body.appendChild(area);
  area.select();
  let copied = false;
  try { copied = document.execCommand('copy'); } catch (err) { copied = false; }
  area.remove();
  return Promise.resolve(copied);
}

function showFeedbackNote(text) {
  feedbackNote.textContent = text;
  feedbackNote.hidden = false;
  clearTimeout(feedbackNoteTimer);
  feedbackNoteTimer = setTimeout(() => { feedbackNote.hidden = true; }, 6000);
}

async function requestFeedback() {
  const sheet = fullscreenSheet();
  if (!sheet || sheet.origin || fullscreenSave !== null || !(sheet.open_comments > 0)) return;
  const command = 'desk feedback ' + sheet.source_path;
  const copied = await copyText(command);
  try {
    const { waiters } = await apiPost('/api/feedback', { sheet_id: sheet.id });
    if (waiters > 0) showFeedbackNote('sent to your agent');
    else if (copied) showFeedbackNote('no agent is waiting — copied the command, paste it in the chat');
    else showFeedbackNote('no agent is waiting — run: ' + command);
  } catch (err) {
    console.error('feedback', err);
    showFeedbackNote(String(err.message || err));
  }
}

feedbackBtn.addEventListener('click', requestFeedback);

/* The download button hands the user the store's copy of the sheet under the
   lamp: the bytes exactly as they were published, under the file's own name.
   The URL is read at click time, so a save arriving while the view is
   open downloads what is on screen. It shows for every sheet, sent ones
   included — a copy is precisely what the user wants to take away. */
$('fullscreen-download').addEventListener('click', () => {
  const sheet = fullscreenSheet();
  if (!sheet) return;
  const link = document.createElement('a');
  link.href = sheet.download_url;
  link.download = sheet.name;
  document.body.appendChild(link);
  link.click();
  link.remove();
});

/** Draw every open pin for the sheet under the lamp. Anchored comments go on
 *  the figure; the bar has the rest, and every one on a sheet too long to see
 *  at once, where it is also the way to them. */
function renderPins(sheet) {
  sheet = fullscreenSheet() || sheet;
  listVersions(sheet);
  showBarWork();
  setFeedbackButton(sheet);
  pinsLayer.textContent = '';
  pinsInBar.textContent = '';
  if (pendingPin) pinsLayer.appendChild(pendingPin);
  const open = sheet.comments.filter((c) => c.open_on.includes(sheet.save));
  for (const comment of open) {
    const anchor = spotOn(sheet, comment);
    const pin = anchor && viewing !== 'frame' ? pinOn(anchor) : null;
    if (pin) {
      pin.classList.toggle('question', comment.kind === 'question');
      (pin.firstChild || pin).appendChild(makeLabel(comment, sheet));
      pinsLayer.appendChild(pin);
    }
    if (!pin || viewing === 'pages' || 'quote' in comment.anchor) pinsInBar.appendChild(makeLabel(comment, sheet));
  }
  framePins = open.filter((c) => spotOn(sheet, c))
    .map((c) => ({ id: c.id, label: labelOf(c), question: c.kind === 'question', anchor: c.anchor }));
  tellPins();
  if (openCommentId !== null) {
    // The labels were just rebuilt. An open popover follows its comment to
    // the new label, and goes away only if the comment itself did.
    if (!open.some((c) => c.id === openCommentId)) closePopover();
    else showPopover(openCommentId, popoverAt.isConnected === false ? pinLabel(openCommentId) : popoverAt);
  }
}

/** What of its anchor a comment has on this save. A box on a PDF moves with
 *  its page, or has gone with it; and words that are gone are gone, though the
 *  same ones be somewhere else. */
function spotOn(sheet, comment) {
  if (sheet.save in comment.moved) return comment.moved[sheet.save];
  const gone = fullscreenSave === null && comment.in_file && !comment.in_file_now;
  return gone && 'quote' in comment.anchor ? null : comment.anchor;
}

const labelOf = (comment) => comment.number + (comment.kind === 'question' ? '?' : '');

function makeLabel(comment, sheet) {
  const label = document.createElement('button');
  label.className = 'pin-label' + (comment.kind === 'question' ? ' question' : '');
  label.dataset.commentId = comment.id;
  label.textContent = labelOf(comment);
  const earlier = comment.save !== sheet.save ? ' made on v' + comment.version : '';
  label.title = (comment.kind === 'question' ? 'question' + earlier + ': ' : earlier && earlier.slice(1) + ': ') + comment.text;
  label.addEventListener('click', (e) => {
    e.stopPropagation();
    focusSheet();
    if (viewing === 'frame' && comment.anchor) return tellFrame('show', { id: comment.id });
    const on = pinLabel(comment.id);
    if (on !== label) bringIntoView(on);
    showPopover(comment.id, on);
  });
  return label;
}

/** A figure has nothing to scroll: it is the view that moves. */
function bringIntoView(label) {
  if (viewing !== 'figure') return label.scrollIntoView({ block: 'center' });
  const r = label.getBoundingClientRect();
  const w = fullscreenStage.clientWidth;
  const h = fullscreenStage.clientHeight;
  if (r.left >= 0 && r.right <= w && r.top >= READING_TOP && r.bottom <= h) return;
  fullscreenView.x += w / 2 - (r.left + r.width / 2);
  fullscreenView.y += h / 2 - (r.top + r.height / 2);
  applyFullscreenView();
}

/** A comment's label: the one on the sheet if there is one, else the bar's. */
function pinLabel(commentId) {
  const labels = [...pinsLayer.querySelectorAll('.pin-label'), ...pinsInBar.children];
  return labels.find((label) => label.dataset.commentId === commentId);
}

/** A mark for an anchor, or null for words that are not on this one. */
function pinOn(anchor) {
  const pin = document.createElement('div');
  if (!('quote' in anchor)) {
    pin.className = 'pin ' + (anchor.w > 0 || anchor.h > 0 ? 'rect' : 'point');
    placePin(pin, anchor);
    return pin;
  }
  pin.className = 'pin words';
  for (const box of linesOf(anchor)) placePin(pin.appendChild(document.createElement('i')), box);
  return pin.firstChild ? pin : null;
}

function placePin(pin, a) {
  pin.style.left = a.x * 100 + '%';
  pin.style.top = a.y * 100 + '%';
  pin.style.width = a.w * 100 + '%';
  pin.style.height = a.h * 100 + '%';
}

const HINTS = {
  figure: 'drag a rectangle or click a point',
  pages: 'drag a rectangle or click a point',
  frame: 'select words, or click what it is about',
};

const NOT_YET = 'an agent is working on this — you can comment when it is done';

/** An agent has started on a sheet the user was about to comment on. One being
 *  written is let finish, and is kept on what it was begun on. */
function disarm(sheet) {
  if (sheet.id !== fullscreenId || !commentMode || !atWork(sheet)) return;
  cancelComment();
  showFeedbackNote(NOT_YET);
}

/** Comment on the words that are selected, or on what the user does next. */
function armComment() {
  if (!fullscreenSheet()) return;
  closePopover();
  if (!editorEl.hidden) return editorText.focus();
  if (commentMode) return cancelComment();
  if (atWork(sheetsById.get(fullscreenId))) return showFeedbackNote(NOT_YET);
  if (picked) return openEditor(picked.anchor, picked.spot);
  setArmed(true);
}

function setArmed(on) {
  commentMode = on;
  fullscreenEl.classList.toggle('commenting', on);
  commentBtn.classList.toggle('armed', on);
  commentHint.textContent = HINTS[viewing] + ' — Enter for the whole sheet, Esc to cancel';
  commentHint.hidden = !on;
  showBarWork();
  tellFrame('arm', { on });
}

/** Words were selected, or no longer are. The way to comment on them is put
 *  beside them. */
function pick(at) {
  picked = at;
  placePicked();
}

function placePicked() {
  pickedBtn.hidden = !picked || commentInProgress() || atWork(sheetsById.get(fullscreenId));
  if (pickedBtn.hidden) return;
  const r = picked.spot();
  putAt(pickedBtn, r.right - pickedBtn.offsetWidth, r.bottom + 8);
}

/** Put something at a place in the window, or as near as leaves it all in. */
function putAt(el, left, top) {
  const pad = 12;
  el.style.left = Math.max(pad, Math.min(left, window.innerWidth - el.offsetWidth - pad)) + 'px';
  el.style.top = Math.max(pad, Math.min(top, window.innerHeight - el.offsetHeight - pad)) + 'px';
}

/** Put something by the spot it is about: beside a rectangle, but under words,
 *  or over them at the foot of the window, so that they can still be read. */
function putBy(el, r, anchor) {
  if (!anchor || !('quote' in anchor)) return putAt(el, r.right + 8, r.top - 6);
  const under = r.bottom + 8;
  putAt(el, r.left, under + el.offsetHeight < window.innerHeight ? under : r.top - el.offsetHeight - 8);
}

pickedBtn.addEventListener('click', armComment);
commentBtn.addEventListener('click', armComment);

/** Fractions of the figure under a point on screen, clamped to the box. */
function holderFraction(clientX, clientY) {
  const r = fullscreenHolder.getBoundingClientRect();
  const clamp = (v) => Math.min(1, Math.max(0, v));
  return {
    x: r.width ? clamp((clientX - r.left) / r.width) : 0,
    y: r.height ? clamp((clientY - r.top) / r.height) : 0,
  };
}

function beginCommentDrag(e) {
  const from = holderFraction(e.clientX, e.clientY);
  const anchorAt = (ev) => {
    const to = holderFraction(ev.clientX, ev.clientY);
    const x = Math.min(from.x, to.x);
    const y = Math.min(from.y, to.y);
    return { x, y, w: Math.max(from.x, to.x) - x, h: Math.max(from.y, to.y) - y };
  };
  let moved = false;
  pendingPin = document.createElement('div');
  pendingPin.className = 'pin rect pending';
  placePin(pendingPin, { ...from, w: 0, h: 0 });
  pinsLayer.appendChild(pendingPin);
  captureDrag(e, {
    move(ev) {
      if (!commentMode) return; // called off: an agent began work meanwhile
      if (Math.abs(ev.clientX - e.clientX) > CLICK_SLOP || Math.abs(ev.clientY - e.clientY) > CLICK_SLOP) moved = true;
      if (moved) placePin(pendingPin, anchorAt(ev));
    },
    up(ev) {
      if (!commentMode) return;
      // A click is a point: a rectangle of zero size.
      openEditor(moved ? anchorAt(ev) : { x: from.x, y: from.y, w: 0, h: 0 });
    },
  });
}

/** Where a rectangle of the figure is on screen, at any zoom. */
function boxOnScreen(a) {
  const r = fullscreenHolder.getBoundingClientRect();
  return new DOMRect(r.left + a.x * r.width, r.top + a.y * r.height, a.w * r.width, a.h * r.height);
}

/** Ask for the text. The spot has been chosen; comment mode is over. */
function openEditor(anchor, spot = anchor && (() => boxOnScreen(anchor))) {
  setArmed(false);
  fullscreenEl.classList.add('commenting');
  pendingAnchor = anchor;
  pendingSpot = spot;
  if (pendingPin) pendingPin.remove();
  pendingPin = anchor && viewing !== 'frame' ? pinOn(anchor) : null;
  if (pendingPin) {
    pendingPin.classList.add('pending');
    pinsLayer.appendChild(pendingPin);
  }
  tellPins();
  editorHint.textContent = anchor ? EDITOR_HINT : 'On the whole sheet · ' + EDITOR_HINT;
  editorEl.hidden = false;
  pick(null);
  positionEditor();
  editorText.focus();
}

/** Keep the editor beside its spot as the figure pans and zooms. */
function positionEditor() {
  if (editorEl.hidden) return;
  if (pendingSpot) putBy(editorEl, pendingSpot(), pendingAnchor);
  else putAt(editorEl, (window.innerWidth - editorEl.offsetWidth) / 2, READING_TOP);
}

/** The comment being written is no longer: it was given up, or `saved`. */
function cancelComment(saved) {
  pendingAnchor = undefined;
  pendingSpot = null;
  if (pendingPin) {
    pendingPin.remove();
    pendingPin = null;
  }
  editorEl.hidden = true;
  editorText.value = '';
  editorHint.textContent = EDITOR_HINT;
  picked = null;
  setArmed(false);
  tellPins();
  focusSheet();
  if (reloadPending) location.reload();
  // On to what was saved meanwhile. What was just written goes with it, since
  // no agent has read it.
  const sheet = heldBack && sheetsById.get(fullscreenId);
  heldBack = false;
  if (!sheet || (saved && !saved.open_on.includes(sheet.save))) return;
  fullscreenSave = null;
  fillFullscreen(sheet, { keepView: true });
  renderPins(sheet);
}

let saving = false; // the desk reads a dense PDF first, which takes a while

async function saveComment() {
  const text = editorText.value.trim();
  if (!text || pendingAnchor === undefined || fullscreenId === null || saving) return;
  saving = true;
  editorHint.textContent = 'saving…';
  try {
    const { sheet } = await apiPost('/api/comments', {
      op: 'add',
      sheet_id: fullscreenId,
      save: fullscreenSheet().save,
      anchor: pendingAnchor,
      text,
    });
    cancelComment(sheet.comments.at(-1));
    changeInPlace(sheet);
  } catch (err) {
    console.error('comment', err);
    editorHint.textContent = String(err.message || err);
  } finally {
    saving = false;
  }
}

// The window's key handler ignores a textarea, so the editor answers for
// itself: Enter saves, Escape cancels the comment and nothing more.
editorText.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    saveComment();
  } else if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    cancelComment();
  }
});

function showPopover(commentId, at) {
  const sheet = fullscreenSheet();
  const comment = sheet && (sheet.comments || []).find((c) => c.id === commentId);
  if (!comment) return;
  openCommentId = commentId;
  popoverAt = at;
  const question = comment.kind === 'question';
  const earlier = comment.save !== sheet.save;
  // Only a comment with nowhere on the sheet to be is opened from the bar.
  const lost = comment.anchor && at.parentNode === pinsInBar;
  const words = lost && (comment.anchor.quote || comment.anchor.text);
  popoverAnchor = lost ? null : comment.anchor;
  $('comment-popover-head').textContent =
    '#' + comment.number + (question ? ' · question' : '') + ' · ' +
    (earlier ? (question ? 'asked' : 'made') + ' on v' + comment.version + ', now v' + sheet.version : 'v' + comment.version) +
    (lost ? ' · no longer here' + (words ? ': “' + words + '”' : '') : comment.anchor ? '' : ' · whole sheet') +
    (comment.given_version ? ' · an agent has read it' : '');
  $('comment-popover-text').textContent = comment.text;
  renderThread(comment);
  popoverEl.hidden = false;
  followPopover();
}

function followPopover() {
  if (openCommentId === null) return;
  let spot = popoverAt;
  const marks = popoverAt.closest && popoverAt.closest('.pin.words');
  if (marks) {
    // The label is on the first line of the words, and they may run to more.
    spot = document.createRange();
    spot.selectNodeContents(marks);
  }
  putBy(popoverEl, spot.getBoundingClientRect(), popoverAnchor);
}

/** A question's thread under its text, and a box to follow up in. The
 *  agent's replies arrive through `desk answer`; the user's are typed here.
 *  A plain comment has neither. */
function renderThread(comment) {
  const threadEl = $('comment-thread');
  const replyEl = $('comment-reply');
  threadEl.textContent = '';
  const replies = comment.replies || [];
  for (const reply of replies) {
    const row = document.createElement('div');
    row.className = 'reply';
    const who = document.createElement('div');
    who.className = 'who';
    who.textContent = (reply.author === 'agent' ? 'agent' : 'you') + ' · v' + reply.version;
    const what = document.createElement('div');
    what.className = 'what';
    what.textContent = reply.text;
    row.append(who, what);
    threadEl.appendChild(row);
  }
  threadEl.hidden = replies.length === 0;
  replyEl.hidden = comment.kind !== 'question';
  if (replyText.dataset.on !== comment.id) replyText.value = '';
  replyText.dataset.on = comment.id;
}

const replyText = $('comment-reply-text');

async function saveReply() {
  const text = replyText.value.trim();
  if (!text || openCommentId === null || fullscreenId === null) return;
  try {
    const { sheet } = await apiPost('/api/comments', {
      op: 'reply',
      sheet_id: fullscreenId,
      comment_id: openCommentId,
      author: 'user',
      text,
      save: fullscreenSheet().save,
    });
    replyText.value = '';
    changeInPlace(sheet);
  } catch (err) {
    console.error('reply', err);
    await refresh();
  }
}

// Like the editor: Enter sends, Shift-Enter breaks a line, Escape only
// leaves the box.
replyText.addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    saveReply();
  } else if (e.key === 'Escape') {
    e.preventDefault();
    e.stopPropagation();
    replyText.blur();
  }
});

function closePopover() {
  openCommentId = null;
  popoverEl.hidden = true;
}

async function commentOp(op) {
  if (openCommentId === null || fullscreenId === null) return;
  const params = { op, sheet_id: fullscreenId, comment_id: openCommentId, save: fullscreenSheet().save };
  closePopover();
  try {
    const { sheet } = await apiPost('/api/comments', params);
    changeInPlace(sheet);
  } catch (err) {
    console.error('comment', op, err);
    await refresh();
  }
}

$('comment-resolve').addEventListener('click', () => commentOp('resolve'));
$('comment-remove').addEventListener('click', () => commentOp('remove'));

// --- pages in frames ------------------------------------------------------

/** Say something to the page in the frame under the lamp. Its origin has no
 *  name to address, and nothing it is told is worth keeping from it: never
 *  what a comment says, only where one is. */
function tellFrame(desk, more) {
  const frame = viewing === 'frame' && fullscreenHolder.querySelector('iframe');
  if (frame) frame.contentWindow.postMessage({ desk, ...more }, '*');
}

function tellPins() {
  tellFrame('pins', { pins: framePins, pending: pendingAnchor || null });
}

/* What a page in a frame says. It may be any page at all, saying anything at
   all, so it is known by its window, and what it can bring about is only what
   the user could undo: nothing is saved but by a key pressed in the editor. */
window.addEventListener('message', (e) => {
  const frame = [...document.querySelectorAll('iframe')].find((f) => f.contentWindow === e.source);
  const told = e.data;
  if (!frame || !told) return;
  const onScreen = (box) => {
    const r = frame.getBoundingClientRect();
    const k = r.width / frame.offsetWidth;
    return new DOMRect(r.left + box.x * k, r.top + box.y * k, box.w * k, box.h * k);
  };
  // Nothing at all is as good a thing to pick as any: it is the whole sheet.
  const chosen = (at) => at && at.box && { anchor: at.anchor, spot: () => onScreen(at.box) };

  if (told.desk === 'pinch') {
    const { x, y } = onScreen(told);
    const factor = told.by || wheelZoom(told.dy, 0.01);
    if (Number.isFinite(x + y + factor)) pinchAt(x, y, factor);
  } else if (told.desk === 'key' && told.key === 'Escape') {
    escape();
  }
  if (!fullscreenHolder.contains(frame)) return;
  if (told.desk === 'ready') {
    frame.dataset.ready = '';
    pick(null);
    tellPins();
    if (commentMode) tellFrame('arm', { on: true });
    if (editorEl.hidden && popoverEl.hidden) focusSheet();
  } else if (told.desk === 'selected') {
    pick(chosen(told.at));
  } else if (told.desk === 'picked' && commentMode) {
    const { anchor = null, spot } = chosen(told.at) || {};
    openEditor(anchor, spot);
  } else if (told.desk === 'key' && told.key === 'c') {
    if (told.at) pick(chosen(told.at));
    armComment();
  } else if (told.desk === 'key' && told.key === 'Enter' && commentMode) {
    openEditor(null);
  } else if (told.desk === 'moved') {
    if (!popoverEl.contains(document.activeElement)) closePopover();
    pickedBtn.hidden = true; // until it says where the words are now
  } else if (told.desk === 'pin') {
    showPopover(told.id, told.box ? { getBoundingClientRect: () => onScreen(told.box) } : pinLabel(told.id));
  }
});

// --- wheel, pinch, keys ---------------------------------------------------

/** A wheel's travel in pixels, whether it counts in pixels, lines or pages. */
function wheelPixels(e) {
  const unit = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? window.innerHeight : 1;
  return { x: e.deltaX * unit, y: e.deltaY * unit };
}

/* The most one wheel event may zoom. A trackpad pinch is a stream of small
   steps and never reaches it; a mouse wheel's click is one big step, which
   uncapped was a 2.7x lurch per click. */
const MAX_WHEEL_ZOOM = Math.log(1.25);

function wheelZoom(dy, rate) {
  return Math.exp(Math.max(-MAX_WHEEL_ZOOM, Math.min(MAX_WHEEL_ZOOM, -dy * rate)));
}

/* Every pinch zooms whatever is up — the desk, or the sheet enlarged over it —
   wherever on the page the fingers land. None is left to the browser: its own
   pinch magnifies the whole page, inbox and buttons too, as a stretched
   picture of it. */
function pinchAt(clientX, clientY, factor) {
  if (fullscreenEl.hidden) zoomAt(clientX, clientY, factor);
  else zoomFullscreenAt(clientX, clientY, factor);
}

/* Safari reports a trackpad pinch not as a wheel but as gesture events, with
   a scale that runs from 1 since the pinch began. `pinchScale` is that scale
   at the last event, and null when no such pinch is in progress. */
let pinchScale = null;

window.addEventListener(
  'gesturestart',
  (e) => {
    e.preventDefault();
    pinchScale = e.scale;
  },
  { passive: false }
);
window.addEventListener(
  'gesturechange',
  (e) => {
    e.preventDefault();
    if (pinchScale === null || !e.scale) return;
    const at = Number.isFinite(e.clientX)
      ? { x: e.clientX, y: e.clientY }
      : { x: window.innerWidth / 2, y: window.innerHeight / 2 };
    pinchAt(at.x, at.y, e.scale / pinchScale);
    pinchScale = e.scale;
  },
  { passive: false }
);
window.addEventListener(
  'gestureend',
  (e) => {
    e.preventDefault();
    pinchScale = null;
  },
  { passive: false }
);

// Every other browser reports a pinch as a wheel with ctrl held.
window.addEventListener(
  'wheel',
  (e) => {
    if (!(e.ctrlKey || e.metaKey)) return;
    e.preventDefault();
    // A browser that also sends gesture events is zooming by them already.
    if (pinchScale !== null) return;
    pinchAt(e.clientX, e.clientY, wheelZoom(wheelPixels(e).y, 0.01));
  },
  { passive: false }
);

viewportEl.addEventListener(
  'wheel',
  (e) => {
    if (e.ctrlKey || e.metaKey) return;
    e.preventDefault();
    const d = wheelPixels(e);
    setView({ x: view.x - d.x, y: view.y - d.y, scale: view.scale });
  },
  { passive: false }
);

/** Leave whatever is uppermost. */
function escape() {
  if (!fullscreenEl.hidden) {
    // A comment in progress is what Escape cancels; the next one closes the
    // view, as before.
    if (commentInProgress()) return cancelComment();
    if (!popoverEl.hidden) return closePopover();
    return closeFullscreen();
  }
  if (!trashPanel.hidden) return (trashPanel.hidden = true);
  if (activeId !== null) return deactivate();
  if (anyPileOpen()) layoutOp('close_piles', {});
}

window.addEventListener('keydown', (e) => {
  // With one of these held it is the browser's key: Cmd-C copies.
  if (e.target.matches('input, textarea') || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.key === 'Escape') return escape();
  if (!fullscreenEl.hidden) {
    if (e.key === 'c') armComment();
    else if (e.key === 'Enter' && commentMode) openEditor(null);
    else return;
    e.preventDefault(); // or it would be the first thing typed in the editor
    return;
  }
  // The sheet the user clicked goes in the trash. Same act as its ×, and as
  // recoverable: the trash corner brings it back.
  if ((e.key === 'Delete' || e.key === 'Backspace') && activeId !== null) {
    e.preventDefault();
    const id = activeId;
    deactivate();
    return trashSheet(id);
  }
  if (e.key === 't') cycleSkin();
  if (e.key === '0') goHome();
  if (e.key === 'f') goOverview();
  if (e.key === '=' || e.key === '+') zoomAt(window.innerWidth / 2, window.innerHeight / 2, 1.2);
  if (e.key === '-') zoomAt(window.innerWidth / 2, window.innerHeight / 2, 1 / 1.2);
});

$('btn-home').addEventListener('click', goHome);
$('btn-overview').addEventListener('click', goOverview);

// --- the live stream ------------------------------------------------------

let stream = null;
let reopenTimer = null;
let reopenDelay = RECONNECT_MIN_MS;

function listen() {
  clearTimeout(reopenTimer);
  reopenTimer = null;
  if (stream) stream.close();

  const source = new EventSource('/api/events');
  stream = source;

  source.addEventListener('sheet.created', (e) => {
    const data = JSON.parse(e.data);
    adopt(data.sheet);
    state.layout = data.layout;
    adoptGeometry(data.geometry);
    render();
    ring(inboxItems.querySelector('[data-sheet-content="' + data.sheet.id + '"]'));
  });

  // The whole point of the desk: no move, no scroll, no reflow, no refetch.
  source.addEventListener('sheet.saved', (e) => swapInPlace(JSON.parse(e.data).sheet));

  // A comment was added, resolved, or removed — on this page or another. The
  // sheet's record changed, or an agent started or finished: nothing moves.
  source.addEventListener('sheet.changed', (e) => changeInPlace(JSON.parse(e.data).sheet));

  source.addEventListener('sheet.trashed', (e) => {
    const data = JSON.parse(e.data);
    state.sheets = state.sheets.filter((s) => s.id !== data.sheet_id);
    indexSheets();
    state.layout = data.layout;
    adoptGeometry(data.geometry);
    refresh();
  });

  source.addEventListener('desk.cleared', (e) => {
    const data = JSON.parse(e.data);
    state.sheets = [];
    indexSheets();
    state.layout = data.layout;
    adoptGeometry(data.geometry);
    refresh();
  });

  // Another page, or the command, brought a different desk out.
  source.addEventListener('desk.changed', () => refresh());

  source.addEventListener('sheet.restored', (e) => {
    const data = JSON.parse(e.data);
    adopt(data.sheet);
    state.layout = data.layout;
    adoptGeometry(data.geometry);
    refresh();
  });

  source.addEventListener('open', () => {
    setLink(true);
    reopenDelay = RECONNECT_MIN_MS;
    // A figure that was on its way when it dropped is fetched again, and as a
    // new image: Safari does not ask twice for one that failed.
    for (const note of document.querySelectorAll('.sheet-body > .sheet-broken, .preview > .sheet-broken')) {
      note.parentElement.dataset.kind = '';
    }
    // Whatever happened while the stream was down, this catches the desk up.
    refresh().catch(() => {});
  });

  // A browser retries a stream it thinks is merely interrupted, but a server
  // that goes away mid-response leaves it CLOSED for good — a restarted desk
  // would then be silently stale in an open tab. So the page reopens it itself.
  source.addEventListener('error', () => {
    setLink(false);
    if (source.readyState === EventSource.CLOSED) reopen(source);
  });
}

// --- the coffee: connection state, as an object rather than a banner ------

let staleTimer = null;

/** The stream's state, told in coffee. Steam while it is live; when it drops
 *  the steam wafts away over a second rather than snapping off, because a
 *  one-second blip must not flash at the user, and the cup goes cold — cold
 *  means still, which is the whole of the metaphor. A cup is a quieter alarm
 *  than a red banner was, so an outage that lasts escalates. The same fact
 *  goes out in words on the live region, for anything that cannot see steam. */
function setLink(live) {
  document.body.classList.toggle('offline', !live);
  clearTimeout(staleTimer);
  if (live) {
    document.body.classList.remove('stale');
    mug.title = 'Connected';
    connection.textContent = 'Connected';
    return;
  }
  mug.title = 'Reconnecting…';
  connection.textContent = 'Connection lost — reconnecting';
  staleTimer = setTimeout(() => document.body.classList.add('stale'), STALE_MS);
}

function reopen(source) {
  if (stream !== source || reopenTimer) return;
  const wait = reopenDelay;
  reopenDelay = Math.min(RECONNECT_MAX_MS, reopenDelay * 2);
  reopenTimer = setTimeout(() => {
    reopenTimer = null;
    listen();
  }, wait);
}

// A window that shrank can leave the desk clamped against a bound that has
// moved. Re-clamping is not persisted: the desk did not change, the window did.
function onResize() {
  setView(view, { persist: false });
  if (!fullscreenEl.hidden) applyFullscreenView();
}
window.addEventListener('resize', onResize);

/** A window moved to a screen with finer pixels, or coarser, is not resized. */
function onDensity() {
  const same = window.matchMedia('(resolution: ' + window.devicePixelRatio + 'dppx)');
  same.addEventListener('change', () => { onDensity(); onResize(); }, { once: true });
}
onDensity();

// A laptop that slept through the outage should not have to be reloaded.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState !== 'visible') return;
  if (!stream || stream.readyState === EventSource.CLOSED) {
    reopenDelay = RECONNECT_MIN_MS;
    listen();
  }
});

// --- start ----------------------------------------------------------------

refresh()
  .then(() => {
    viewTouched = false;
    const stored = state.layout.viewport;
    if (stored) {
      view = clampView({ x: stored.x, y: stored.y, scale: stored.scale });
      applyView();
    }
  })
  .catch((err) => console.error('desk', err))
  .finally(listen);
