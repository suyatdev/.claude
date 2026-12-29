// Page part 3 of 6: the focus note, from the field to the save; it needs the state, the words, and send from page_moves.js.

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
  const held = [note.pending, note.sent, noteOf(newest())].find((one) => one !== null);
  if (text !== held) return save(text);
  update({note: Object.assign({}, note, {draft: null}), trouble: ''});
  redraw();
}

function typed(field) {
  update({note: Object.assign({}, state.note, {draft: field.value})});
}

function revert() {
  $('focus').value = noteOf(newest());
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
  if (text !== state.note.pending) return; // the late answer to an older save, or a save that Escape ended
  const newer = state.note.draft;
  const kept = {sent: trouble ? null : text, pending: null, draft: newer !== null || !trouble ? newer : text};
  update({note: kept, trouble: trouble || ''});
  redraw();
}

// What a board that arrives does to the note: it ends what the screen held as sent, and a draft that holds the board's own
// text, which is what a failed save wanted, is over.
function noteAfter(board) {
  const note = Object.assign({}, state.note, {sent: null});
  const same = note.pending === null && note.draft !== null && flatten(note.draft) === noteOf(board);
  return same ? {note: Object.assign(note, {draft: null}), trouble: ''} : {note};
}

function save(text) {
  update({note: Object.assign({}, state.note, {pending: text, draft: null})});
  send('/api/focus', {text}, {
    kind: 'note',
    text,
    ok: () => done(text),
    refused: (message) => done(text, message),
    lost: (seen) => done(text, seen ? '' : LOST),
  });
}
