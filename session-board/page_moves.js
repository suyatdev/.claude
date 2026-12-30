// Page part 4 of 6: the one way to send (note, pin, link) and the dragging of a card; it needs the state, the words and the drawing.
const LOST_WAIT = 3000; // a reply may take this long, and a board must say it instead before the page says it did not arrive
const DRAG_PIXELS = 6; // a drag begins when the pointer has moved this far from where it went down on the handle
const EDGE = 60; // within this many pixels of the lower edge of the screen or of the top part, a held card scrolls the page
const EDGE_SPEED = 600; // pixels a second, steady
const EDGE_TICK = 16;
const EDGE_STEP_LIMIT = 100; // the longest time one tick may count, so that a stalled page does not jump
const sendings = new Map();
const newestSending = {note: 0, board: 0};
let sendCount = 0;
let grip = null;

// ---- one way to send

function bodyMessage(res) {
  const said = (body) => (body && typeof body.message === 'string' ? body.message : '');
  return res.json().then(said, () => '');
}

// A sending has a number, and the answer to an older one of its kind changes nothing. A reply that does not come, or a
// connection that fails at once, is judged after LOST_WAIT: a board that came in between says it better than words, if it
// shows what was sent (`how.shows`).
function send(path, body, how) {
  const n = ++sendCount;
  const rec = {kind: how.kind, shows: how.shows, seen: false, over: false, abort: new AbortController(), wait: 0};
  sendings.set(n, rec);
  newestSending[how.kind] = n;
  const settle = (verdict) => {
    if (rec.over) return;
    rec.over = true;
    clearTimeout(rec.wait);
    sendings.delete(n);
    if (newestSending[how.kind] === n) verdict();
  };
  const headers = {'X-Board-Token': token, 'Content-Type': 'application/json'};
  const init = {method: 'POST', headers, body: JSON.stringify(body), signal: rec.abort.signal, keepalive: true};
  rec.wait = setTimeout(() => {
    rec.abort.abort();
    settle(() => how.lost(rec.seen));
  }, LOST_WAIT);
  const reply = (res) => (res.ok ? settle(how.ok) : bodyMessage(res).then((message) => message && settle(() => how.refused(message))));
  fetch(path, init).then(reply, () => {});
}

// A board has come in: every sending that it shows is seen, and so are the words about a lost move that it shows, which go.
function seeBoard(board) {
  sendings.forEach((rec) => {
    if (rec.shows(board)) rec.seen = true;
  });
  if (state.lostShows && state.lostShows(board)) update(Object.assign({lostShows: null}, kindWords('board', '')));
}

// The words of one kind, said where he reads and where a screen reader does.
function tell(kind, words) {
  update(Object.assign({say: words}, kindWords(kind, words)));
  redraw();
}

// A move that the board refused: his list goes and the newest board comes back, as soon as nothing is held.
function refuse(words) {
  update({waiting: state.held ? newest() : null, lostShows: null});
  if (!state.held) update({board: newest(), order: null, moved: []});
  tell('board', words);
}

// `shows` says whether a board has what this sending asked for.
function sendBoard(path, body, shows) {
  send(path, body, {
    kind: 'board',
    shows,
    ok: () => {
      update(Object.assign({lostShows: null}, kindWords('board', '')));
      redraw();
    },
    refused: refuse,
    lost: (seen) => {
      if (seen) return;
      update({lostShows: shows});
      tell('board', LOST);
    },
  });
}

// His list is drawn at once (the caller released the boards), then sent.
function pinned(id, order, said) {
  update({say: said, moved: order ? state.moved.concat(id) : state.moved});
  sendBoard('/api/pin', {id, order}, (board) => moveShown(board, id, order));
  redraw();
}

// ---- dragging

function cardOf(id) {
  return Array.from($('cards').children).find((li) => li.getAttribute('data-id') === id);
}

function pageRects() {
  return Array.from($('cards').children).filter((li) => li.getAttribute('data-stage') !== 'done').map((li) => {
    const r = li.getBoundingClientRect();
    return {id: li.getAttribute('data-id'), left: r.left + scrollX, right: r.right + scrollX, top: r.top + scrollY, bottom: r.bottom + scrollY};
  });
}

function mark(next) {
  if (grip.drop === next) return;
  const old = grip.drop && cardOf(grip.drop);
  if (old) old.removeAttribute('data-drop');
  if (next && cardOf(next)) cardOf(next).setAttribute('data-drop', '');
  setFlag($('cards'), 'data-drop-last', next === null);
  grip.drop = next;
}

function where(g) {
  return {x: g.at.x + scrollX, y: g.at.y + scrollY};
}

function follow() {
  const here = where(grip);
  cardOf(grip.id).style.transform = 'translate(' + (here.x - grip.x0) + 'px, ' + (here.y - grip.y0) + 'px)';
  const list = landing(grip.rects, grip.id, here.x, here.y);
  mark(list[list.indexOf(grip.id) + 1] || null);
}

function edgeStep() {
  const now = Date.now();
  const time = Math.min(now - grip.last, EDGE_STEP_LIMIT);
  grip.last = now;
  const edge = $('top').getBoundingClientRect().bottom;
  const way = grip.at.y > innerHeight - EDGE ? 1 : (grip.at.y < edge + EDGE ? -1 : 0);
  grip.owed = way ? grip.owed + way * EDGE_SPEED * time / 1000 : 0;
  // The held card is moved by a transform, which makes the document longer: the page ends where it ended before the drag.
  grip.owed = Math.min(grip.owed, Math.max(0, grip.height - innerHeight - scrollY));
  const step = Math.trunc(grip.owed);
  if (!step) return;
  grip.owed -= step;
  const before = scrollY;
  window.scrollBy({top: step, behavior: 'instant'});
  if (scrollY !== before) follow();
}

function beginDrag() {
  grip.begun = true;
  grip.rects = pageRects();
  grip.height = document.documentElement.scrollHeight;
  grip.last = Date.now();
  grip.timer = setInterval(edgeTick, EDGE_TICK);
  cardOf(grip.id).setAttribute('data-dragged', '');
  follow();
}

// After an exception: the one end of a drag, the menu closed, and the boards let through, each step even if another threw.
function abandon() {
  [() => endDrag(false), clearMarks, () => closeMenu(), () => release()].forEach((step) => {
    try {
      step();
    } catch (err) {
      // the exception that is thrown on is the first one
    }
  });
}

// A handler that throws must not leave the boards held back for good.
function safely(act) {
  return (e) => {
    try {
      act(e);
    } catch (err) {
      abandon();
      throw err;
    }
  };
}

const edgeTick = safely(edgeStep);

// Whatever a drag put on the document, found in the document, so that it also works when the drag itself is gone.
function clearMarks() {
  document.querySelectorAll('li[data-dragged]').forEach((li) => {
    li.removeAttribute('data-dragged');
    li.style.transform = '';
  });
  document.querySelectorAll('li[data-drop]').forEach((li) => li.removeAttribute('data-drop'));
  setFlag($('cards'), 'data-drop-last', false);
}

// The one end of a drag, whatever ended it: a drop, a cancel, a lost capture, Escape, a hidden page, an exception.
function endDrag(drop) {
  const g = grip;
  if (!g) return;
  grip = null;
  clearInterval(g.timer);
  try {
    if (g.handle.hasPointerCapture(g.pointer)) g.handle.releasePointerCapture(g.pointer);
  } catch (err) {
    // the handle is gone, and the capture with it
  }
  clearMarks();
  if (!drop || !g.begun) return release();
  const here = where(g);
  const list = landing(g.rects, g.id, here.x, here.y);
  const card = shownCards().find((one) => one.id === g.id);
  release(list);
  pinned(g.id, list, (card ? card.name : '') + ': place ' + (list.indexOf(g.id) + 1));
}

function handleDown(e) {
  const handle = e.target.closest && e.target.closest('[data-role="handle"]');
  if (!handle || grip || state.held || !e.isPrimary || e.button !== 0) return;
  e.preventDefault();
  const id = handle.closest('li[data-id]').getAttribute('data-id');
  grip = {id, handle, pointer: e.pointerId, at: {x: e.clientX, y: e.clientY}, begun: false, drop: undefined, owed: 0};
  grip.x0 = e.clientX + scrollX;
  grip.y0 = e.clientY + scrollY;
  update({held: true});
  handle.setPointerCapture(e.pointerId);
}

function handleMove(e) {
  if (!grip || e.pointerId !== grip.pointer) return;
  grip.at = {x: e.clientX, y: e.clientY};
  if (!grip.begun && Math.hypot(e.clientX + scrollX - grip.x0, e.clientY + scrollY - grip.y0) >= DRAG_PIXELS) beginDrag();
  if (grip.begun) follow();
}

function handleUp(e) {
  if (!grip || e.pointerId !== grip.pointer) return;
  grip.at = {x: e.clientX, y: e.clientY};
  endDrag(true);
}

function handleStop(e) {
  if (grip && e.pointerId === grip.pointer) endDrag(false);
}

function wireMoves() {
  const on = (type, act) => document.addEventListener(type, safely(act));
  on('pointerdown', handleDown);
  on('pointermove', handleMove);
  on('pointerup', handleUp);
  on('pointercancel', handleStop);
  on('lostpointercapture', handleStop);
  on('scroll', () => grip && grip.begun && follow());
  on('contextmenu', (e) => e.target.closest && e.target.closest('[data-role="handle"]') && e.preventDefault());
}
