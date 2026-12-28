// Page part 3 of 4: the focus note, from the field to the save; it needs the state and the words, and token from page_live.js.
const SAVE_LIMIT = 3000;

function noteOf(board) {
  return board && typeof board.focus === 'string' ? board.focus : '';
}

function drawNote(board) {
  const note = state.note;
  const mine = note.pending !== null || note.draft !== null || note.sent !== null;
  if (mine) return;
  if ($('focus').value !== noteOf(board)) $('focus').value = noteOf(board);
}

function commit() {
  const note = state.note;
  if (note.draft === null) return;
  const text = flatten($('focus').value);
  const held = [note.pending, note.sent, noteOf(state.board)].find((one) => one !== null);
  if (text !== held) return save(text);
  update({note: Object.assign({}, note, {draft: null}), trouble: ''});
  redraw();
}

function typed(field) {
  update({note: Object.assign({}, state.note, {draft: field.value})});
}

function revert() {
  $('focus').value = noteOf(state.board);
  update({note: {sent: null, pending: null, draft: null}, trouble: ''});
  $('focus').blur();
  redraw();
}

function noteKey(e) {
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === 'Escape') return revert();
  if (e.key !== 'Enter') return;
  e.preventDefault();
  commit();
  $('focus').blur();
}

function tidy(field) {
  const clean = flatten(field.value);
  if (clean === field.value) return;
  const start = field.selectionStart;
  field.value = clean;
  const place = Math.min(start === null ? clean.length : start, clean.length);
  field.setSelectionRange(place, place);
}

function done(text, trouble) {
  if (text !== state.note.pending) return; // the late answer to an older save
  const newer = state.note.draft;
  const kept = {sent: trouble ? null : text, pending: null, draft: newer !== null || !trouble ? newer : text};
  update({note: kept, trouble: trouble || ''});
  redraw();
}

function lose(text, message) {
  if (!message && noteOf(state.board) === text) return done(text);
  done(text, message || LOST);
}

function settled(res, text) {
  if (res.ok) return done(text);
  const said = (body) => lose(text, body && typeof body.message === 'string' ? body.message : '');
  return res.json().then(said, () => lose(text));
}

function save(text) {
  const abort = new AbortController();
  const wait = setTimeout(() => abort.abort(), SAVE_LIMIT);
  const headers = {'X-Board-Token': token, 'Content-Type': 'application/json'};
  const init = {method: 'POST', headers, body: JSON.stringify({text}), signal: abort.signal, keepalive: true};
  update({note: Object.assign({}, state.note, {pending: text, draft: null})});
  fetch('/api/focus', init).then((res) => settled(res, text), () => lose(text)).then(() => clearTimeout(wait));
}
