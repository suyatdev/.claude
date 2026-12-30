// Page part 6 of 6: the connection, the wiring and start; it needs the state, the drawing, the note and the moves.
const BREAK_LIMIT = 3000;
const SILENCE_LIMIT = 60000;
const TRY_LIMIT = 10000;
const SLEEP_LIMIT = 10000;
const LIVED_LIMIT = 10000;
const QUICK_WINDOW = 10000;
const QUICK_PAUSE = 500;
const SLOW_PAUSE = 5000;
const TICK = 1000;
const RELOAD_KEY = 'reloaded';
const token = document.querySelector('meta[name="board-token"]').content;
const handles = {tick: 0, silence: 0, brk: 0, pause: 0, limit: 0, es: null, abort: null};
let runs = 0;

function timed(act) {
  return () => {
    if (Date.now() - state.pulse > SLEEP_LIMIT || document.hidden) return wake();
    return act();
  };
}

function readBoard(data) {
  try {
    const obj = JSON.parse(data);
    const ids = obj.cards.map((card) => card.id);
    const sound = ids.every((id) => typeof id === 'string') && new Set(ids).size === ids.length;
    return sound && typeof obj.now === 'number' && obj.health ? obj : null;
  } catch (err) {
    return null;
  }
}

function forgetReload() {
  try {
    sessionStorage.removeItem(RELOAD_KEY);
  } catch (err) {
    // no storage: the page does not reload by itself either
  }
}

function reloadOnce() {
  try {
    if (sessionStorage.getItem(RELOAD_KEY)) return false;
    sessionStorage.setItem(RELOAD_KEY, '1');
  } catch (err) {
    return false;
  }
  keepNote();
  location.reload();
  return true;
}

function stopRun() {
  clearTimeout(handles.limit);
  clearTimeout(handles.silence);
  if (handles.es) handles.es.close();
  if (handles.abort) handles.abort.abort();
  handles.es = null;
  handles.abort = null;
  update({run: 0});
}

function stopAll() {
  clearInterval(handles.tick);
  clearTimeout(handles.brk);
  clearTimeout(handles.pause);
  stopRun();
}

function armBreak() {
  if (state.quiet) return;
  update({quiet: Date.now()});
  clearTimeout(handles.brk);
  handles.brk = setTimeout(timed(() => state.quiet && goDown()), BREAK_LIMIT);
}

function goDown() {
  if (state.down) return;
  update({down: true, frozen: shownNow()});
  redraw();
}

function begin(question) {
  stopRun();
  clearTimeout(handles.pause);
  const id = ++runs;
  update({run: id, liveSince: 0});
  handles.limit = setTimeout(timed(() => failed(id)), TRY_LIMIT);
  if (question) ask(id);
  else open(id);
}

function ask(id) {
  const abort = new AbortController();
  handles.abort = abort;
  const init = {method: 'POST', headers: {'X-Board-Token': token}, signal: abort.signal};
  fetch('/api/focus', init).then((res) => answered(id, res.status), () => failed(id));
}

function answered(id, status) {
  if (state.run !== id) return;
  if (status !== 403) return open(id);
  if (!reloadOnce()) failed(id);
}

function open(id) {
  const es = new EventSource('/api/events?t=' + encodeURIComponent(token));
  handles.es = es;
  es.addEventListener('board', (e) => heard(id, e.data));
  es.addEventListener('beat', () => heard(id, ''));
  es.addEventListener('error', () => broke(id));
}

function heard(id, data) {
  if (state.run !== id) return;
  const stamp = Date.now();
  const board = data ? readBoard(data) : null;
  clearTimeout(handles.limit);
  clearTimeout(handles.brk);
  clearTimeout(handles.silence);
  handles.silence = setTimeout(timed(silent), SILENCE_LIMIT);
  const patch = {down: false, quiet: 0, pulse: stamp, liveSince: state.liveSince || stamp};
  if (board) Object.assign(patch, {skew: board.now * 1000 - stamp}, noteAfter(board));
  update(patch);
  if (board) {
    seeBoard(board);
    admit(board);
    forgetReload();
  }
  redraw();
}

function silent() {
  goDown();
  update({paceFrom: Date.now()});
  begin(true);
}

function failed(id) {
  if (state.run !== id) return;
  stopRun();
  armBreak();
  const slow = Date.now() - state.paceFrom >= QUICK_WINDOW;
  clearTimeout(handles.pause);
  handles.pause = setTimeout(timed(() => begin(true)), slow ? SLOW_PAUSE : QUICK_PAUSE);
}

function broke(id) {
  if (state.run !== id) return;
  if (!state.liveSince || Date.now() - state.liveSince < LIVED_LIMIT) return failed(id);
  stopRun();
  update({paceFrom: Date.now()});
  armBreak();
  begin(true);
}

function wake() {
  stopAll();
  if (document.hidden) return;
  const stamp = Date.now();
  update({pulse: stamp, quiet: 0, paceFrom: stamp});
  armBreak();
  handles.tick = setInterval(timed(() => {
    update({pulse: Date.now()});
    redraw();
  }), TICK);
  begin(false);
  redraw();
}

function visibility() {
  if (!document.hidden) return wake();
  endDrag(false);
  closeMenu();
  commit(true);
  stopAll();
}

function wire() {
  const field = $('focus');
  $('needs').addEventListener('click', (e) => {
    if (e.target.closest('button')) tap();
  });
  field.addEventListener('input', (e) => {
    if (!e.isComposing) tidy(field);
    typed(field);
  });
  field.addEventListener('compositionend', () => {
    tidy(field);
    typed(field);
  });
  field.addEventListener('keydown', noteKey);
  // A blur that leaves the field the active element is the window losing the front, not him leaving the field.
  field.addEventListener('blur', () => commit(document.activeElement === field));
  wireMoves();
  wireMenu();
  document.addEventListener('visibilitychange', visibility);
  window.addEventListener('pageshow', (e) => {
    if (e.persisted) wake();
  });
}

function start() {
  wire();
  restoreNote();
  update({paceFrom: Date.now(), pulse: Date.now()});
  redraw();
  if (!document.hidden) wake();
}
