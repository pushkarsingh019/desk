/* Zooming that is smooth and sharp at once.

   Something seen at a new scale can be drawn again, which is exact, and for a
   desk of scientific figures can take a quarter of a second. Or the GPU can
   stretch the last drawing of it, which takes no time at all and goes soft.
   Neither will do alone, so there are two elements, one in the other. The
   outer one, the slide, is only ever moved and stretched. What is on it is
   drawn at the scale it is seen at: as often as that can be done unnoticed
   while the view is moving, and always once it is still.

   Drawing is then made quick, because a desk is mostly seen from far enough
   away that every figure on it is small. Each has pictures of itself, taken
   once, which are what the desk shows up to 100%. Past that the figure itself
   takes over, and there are only ever a few of those in the window. */

const deskZoom = (() => {
  /** How long a view has not moved before it is still. */
  const REST_MS = 100;
  /** The most a drawing is stretched, however long the next one will take. */
  const MOST_STRETCH = 2;
  /** Each of a figure's pictures is half the size of the one before, because
   *  a browser that shrinks one by much more than that leaves pixels out. */
  const SIZES = 4;
  /** The most pixels in a picture of a figure, and in part of a page. */
  const PICTURE_AREA = 4e6;
  const PART_AREA = 20e6;
  /** A figure that takes longer than this to draw waits for a still view. */
  const QUICK_MS = 50;
  /** What is left of a frame for taking pictures in. */
  const SPARE_MS = 10;

  const onScreen = (r) => r.right > 0 && r.bottom > 0 && r.left < window.innerWidth && r.top < window.innerHeight;

  /** Show `content` through `slide`. `tend(scale, still, receding)` is called
   *  once a frame until the view is still and it has nothing left to do: it
   *  does one piece of work and says whether it did any. */
  function layer(slide, content, tend) {
    let view = null;
    let drawn = 0; // the scale the content is drawn at
    let took = 0; // how long the last drawing held up a frame, in ms
    let since = 0; // frames since it
    let moved = false;
    let receding = false; // the view is being zoomed out
    let still = 0;
    let last = 0;
    let frame = 0;

    function place() {
      const k = view.scale / drawn;
      // Not stretched, it is worth keeping on whole pixels.
      const dots = window.devicePixelRatio;
      const at = (v) => (k === 1 ? Math.round(v * dots) / dots : v);
      slide.style.transform = 'translate3d(' + at(view.x) + 'px, ' + at(view.y) + 'px, 0) scale(' + k + ')';
    }

    function draw() {
      drawn = view.scale;
      // Chrome goes on stretching what it has for as long as it is told to
      // expect a transform. Not told, for one frame, it draws.
      slide.style.willChange = 'auto';
      content.style.transform = 'scale(' + drawn + ')';
      took = since = 0;
      place();
    }

    function step(now) {
      // Time is counted in frames that were shown. By the clock, a drawing
      // that takes longer than a rest does would look like one.
      const gap = last ? now - last : 0;
      if (since < 2) took = Math.max(took, gap);
      if (since++ === 0) slide.style.willChange = '';
      still = moved ? 0 : still + Math.min(gap, 40);
      moved = false;
      last = now;
      const resting = still >= REST_MS;
      const stretch = Math.max(view.scale / drawn, drawn / view.scale);
      // The longer a drawing takes, the further apart they are.
      const due = resting ? stretch > 1 : since > 2 && stretch > Math.min(MOST_STRETCH, 1 + took / 100);
      if (due) draw();
      // In the same frame, or what a figure is drawn as would be a scale behind.
      const busy = tend(drawn, resting, receding && !resting);
      frame = busy || due || !resting ? requestAnimationFrame(step) : 0;
    }

    /** Something on it changed: see to it. */
    function wake() {
      still = 0;
      if (frame || !view) return;
      last = 0;
      frame = requestAnimationFrame(step);
    }

    function show(next) {
      receding = !!view && next.scale < view.scale;
      view = { ...next };
      moved = true;
      if (drawn) place();
      else {
        draw();
        since = -1; // it was not in a frame, so the next one has yet to show it
      }
      wake();
    }

    return { show, wake };
  }

  /** Where an image is in its own box, which `object-fit: contain` centres it
   *  in, in the pixels of that box. */
  function contained(img) {
    const { clientWidth, clientHeight, naturalWidth, naturalHeight } = img;
    const fit = Math.min(clientWidth / naturalWidth, clientHeight / naturalHeight);
    const w = naturalWidth * fit;
    const h = naturalHeight * fit;
    return { x: (clientWidth - w) / 2, y: (clientHeight - h) / 2, w, h };
  }

  /** The same for a page of a PDF, moved to whole pixels. */
  function onPaper(page) {
    const { x, y, w, h } = contained(page);
    const box = { x: Math.round(x), y: Math.round(y) };
    box.w = Math.round(x + w) - box.x;
    box.h = Math.round(y + h) - box.y;
    const rest = [page.clientHeight - box.y - box.h, page.clientWidth - box.x - box.w];
    page.style.padding = box.y + 'px ' + rest[1] + 'px ' + rest[0] + 'px ' + box.x + 'px';
    page.style.objectFit = 'fill';
    return box;
  }

  /** The part laid over a page, if there is one: it comes right after it. */
  function partOf(page) {
    const next = page.nextElementSibling;
    return next && next.matches('.part') ? next : null;
  }

  /** Undo what was done for a page at the size and place it had, because it is
   *  about to have another. */
  function release(page) {
    page.style.cssText = '';
    page.dataset.part = '';
    if (partOf(page)) partOf(page).remove();
  }

  /** What a picture of a figure would be: of what, how big, and the scale up
   *  to which it has every pixel that would show. A PDF's page is a picture
   *  already, with only so many to give. */
  function pictureOf(figure) {
    const box = contained(figure);
    const dots = window.devicePixelRatio;
    const has = figure.dataset.tall ? figure.naturalWidth / (box.w * dots) : 1;
    const upto = Math.min(1, has, Math.sqrt(PICTURE_AREA / (box.w * box.h)) / dots);
    const w = Math.max(1, Math.round(box.w * dots * upto));
    const h = Math.max(1, Math.round(box.h * dots * upto));
    return { of: figure.src + ' ' + w + ' ' + h, w, h, upto };
  }

  /** The pictures of each figure on the desk: what they are of, how long the
   *  first took to draw, and the pictures, largest first. */
  const pictures = new WeakMap();

  function takePictures(figure, wanted) {
    const sizes = [];
    const began = performance.now();
    let took = 0;
    for (let i = 0; i < SIZES; i++) {
      const picture = document.createElement('canvas');
      picture.width = Math.max(1, Math.round(wanted.w / 2 ** i));
      picture.height = Math.max(1, Math.round(wanted.h / 2 ** i));
      // Kept off the GPU, or each would be a layer of its own. It would be
      // quicker at drawing them, but in Safari it draws dense lines too bold.
      const ink = picture.getContext('2d', { willReadFrequently: true });
      ink.imageSmoothingQuality = 'high';
      ink.drawImage(sizes[i - 1] || figure, 0, 0, picture.width, picture.height);
      sizes.push(picture);
      // Safari puts a drawing off until there is a use for it, which is here
      // to be the next one: by then the figure has been drawn.
      if (i < 2) took = performance.now() - began;
    }
    pictures.set(figure, { of: wanted.of, took, sizes });
  }

  /** Show the picture that is larger than the figure is seen, by as little as
   *  there is one for. The very same size would be the softest of all: shrunk
   *  by a little it is sharp, wherever between two pixels it lies. */
  function showPicture(body, figure, { sizes }, scale) {
    const picture = sizes[Math.min(SIZES - 1, Math.max(0, Math.floor(Math.log2(scale * 0.9))))];
    const up = body.querySelector('canvas');
    if (up !== picture) {
      if (up) up.replaceWith(picture);
      // Before the figure: what follows it is the part of it laid over it.
      else figure.before(picture);
    }
    body.classList.add('pictured');
  }

  /** See to the figures on the desk: each shown by its picture or by itself,
   *  whichever the scale calls for. One that has only just been put there is
   *  not shown until this has been done, or it would be drawn twice over. */
  function tendFigures(desk, scale, still, receding) {
    const without = [];
    for (const body of desk.querySelectorAll('.sheet-body')) {
      if ('live' in body.dataset) body.classList.remove('pictured');
      const figure = body.querySelector('img');
      if (!figure || !figure.complete || !figure.naturalWidth || !figure.clientWidth) continue;
      if (still && body.dataset.kind === 'pdf') tendPage(figure, scale, onPaper(figure));
      if ('live' in body.dataset) continue;
      const seen = onScreen(body.getBoundingClientRect());
      const wanted = pictureOf(figure);
      const has = pictures.get(figure);
      const old = !has || has.of !== wanted.of;
      if (old && (still || !has)) without.push({ figure, wanted, seen });
      if (scale <= wanted.upto || !seen) {
        // An old picture stays up until there is a new one to follow it.
        if (!old) showPicture(body, figure, has, wanted.upto / scale);
      } else if (body.classList.contains('pictured') && (!has || (!receding && (still || has.took < QUICK_MS)))) {
        // One a frame: together they are what the pictures are there to avoid.
        body.classList.remove('pictured');
        return true;
      }
    }
    without.sort((a, b) => b.seen - a.seen);
    const began = performance.now();
    for (const { figure, wanted } of without) {
      if (performance.now() - began < SPARE_MS) takePictures(figure, wanted);
    }
    return without.length > 0;
  }

  /** See to one page of a PDF, which came as a picture and is `tall` times as
   *  high as it is wide. Looked at closer than that has pixels for, the part of
   *  it in the window is asked for again at the size it is seen at, and laid
   *  over it exactly: `box` is where the page is in its element, in whole
   *  pixels, since a browser moves an image to those before it is scaled. */
  async function tendPage(page, scale, box = { x: 0, y: 0, w: page.clientWidth, h: page.clientHeight }) {
    const seen = page.getBoundingClientRect();
    const left = seen.left + box.x * scale;
    const top = seen.top + box.y * scale;
    // As much of it as the window holds, with a little to spare.
    const spare = 0.1;
    const x0 = Math.max(left, -spare * window.innerWidth);
    const y0 = Math.max(top, -spare * window.innerHeight);
    const x1 = Math.min(left + box.w * scale, (1 + spare) * window.innerWidth);
    const y1 = Math.min(top + box.h * scale, (1 + spare) * window.innerHeight);

    const dots = Math.min(window.devicePixelRatio, Math.sqrt(PART_AREA / Math.max(1, (x1 - x0) * (y1 - y0))));
    const across = Math.round(box.w * scale * dots);
    let src = '';
    let place = '';
    if (onScreen(seen) && x1 > x0 && y1 > y0 && across > page.naturalWidth * 1.1) {
      const down = Math.ceil((across - 0.5) * page.dataset.tall); // as the server rounds it
      const [kx, ky] = [across / (box.w * scale), down / (box.h * scale)];
      const px = Math.floor((x0 - left) * kx);
      const py = Math.floor((y0 - top) * ky);
      const w = Math.min(across - px, Math.ceil((x1 - x0) * kx));
      const h = Math.min(down - py, Math.ceil((y1 - y0) * ky));
      src = page.src + '&part=' + [across, px, py, w, h].join(',');
      place = 'width:' + w + 'px;height:' + h + 'px;transform:translate(' +
        (page.offsetLeft + box.x + (px * box.w) / across) + 'px,' +
        (page.offsetTop + box.y + (py * box.h) / down) + 'px) scale(' + box.w / across + ',' + box.h / down + ')';
    }
    if ((page.dataset.part || '') === src) return;
    page.dataset.part = src;
    // What is there stays until its successor is, unless it is of another page.
    const laid = partOf(page);
    if (laid && !(src && laid.src.startsWith(page.src + '&part='))) laid.remove();
    if (!src) return;

    const img = new Image();
    img.className = 'part';
    img.alt = '';
    img.draggable = false;
    img.decoding = 'sync';
    img.style.cssText = place;
    img.src = src;
    try {
      await img.decode();
    } catch (err) {
      // The picture it would have lain on is still there. Ask again next time.
      if (page.dataset.part === src) page.dataset.part = 'failed';
      return;
    }
    if (page.dataset.part !== src || !page.isConnected) return;
    if (partOf(page)) partOf(page).remove();
    page.after(img);
  }

  return { layer, tendFigures, tendPage, release };
})();
