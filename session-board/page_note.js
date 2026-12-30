// Page part 3 of 6: the focus note, from the field to the save; it needs the state, the words, and send from page_moves.js.
const NOTE_KEY = 'unsaved-note';

function noteOf(board) {
  return board && typeof board.focus === 'string' ? board.focus : '';
}

function drawNote(board) {
  const note = state.note;
  const mine = note.pending !== null || note.draft !== null || note.sent !== null;
  if (mine) return;
  if ($('focus').value !== noteOf(board)) $('focus').value = noteOf(board);
}

// A save that failed is not sent again when the page or the window goes away (`leaving`): a newer note may have been written
// elsewhere since. Enter and leaving the field send it.
function commit(leaving) {
  const note = state.note;
  if (note.draft === null || (leaving && note.failed)) return;
  const text = flatten($('focus').value);
  const held = [note.pending, note.sent, noteOf(newest())].find((one) => one !== null);
  if (text !== held) return save(text);
  update(Object.assign({note: Object.assign({}, note, {draft: null, failed: false})}, kindWords('note', '')));
  redraw();
}

function typed(field) {
  update({note: Object.assign({}, state.note, {draft: field.value, failed: false})});
}

function revert() {
  $('focus').value = noteOf(newest());
  update(Object.assign({note: {sent: null, pending: null, draft: null, failed: false}}, kindWords('note', '')));
  $('focus').blur();
  redraw();
}

function noteKey(e) {
  if (e.isComposing || e.keyCode === 229) return;
  if (e.key === 'Escape') return grip ? undefined : revert(); // during a drag Escape ends the drag only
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
  const failed = Boolean(trouble) && newer === null;
  const kept = {sent: trouble ? null : text, pending: null, draft: newer !== null || !trouble ? newer : text, failed};
  update(Object.assign({note: kept}, kindWords('note', trouble || ''), trouble ? {say: trouble} : {}));
  redraw();
}

// What a board that arrives does to the note: it ends what the screen held as sent, and a draft that holds the board's own
// text, which is what a failed save wanted, is over.
function noteAfter(board) {
  const note = Object.assign({}, state.note, {sent: null});
  const same = note.pending === null && note.draft !== null && flatten(note.draft) === noteOf(board);
  return same ? Object.assign({note: Object.assign(note, {draft: null, failed: false})}, kindWords('note', '')) : {note};
}

function save(text) {
  update({note: Object.assign({}, state.note, {pending: text, draft: null, failed: false})});
  send('/api/focus', {text}, {
    kind: 'note',
    shows: (board) => noteOf(board) === text,
    ok: () => done(text),
    refused: (message) => done(text, message),
    lost: (seen) => done(text, seen ? '' : LOST),
  });
}

// A note that is not saved goes through the reload for a refused token in this tab's storage, for that one reload.
function keepNote() {
  const note = state.note;
  const text = note.draft !== null ? note.draft : note.pending;
  if (text === null) return;
  try {
    sessionStorage.setItem(NOTE_KEY, text);
  } catch (err) {
    // no storage: the note goes with the page
  }
}

// What was kept comes back as a note whose save failed: hiding the page does not send it, Enter or leaving the field does.
function restoreNote() {
  let text = null;
  try {
    text = sessionStorage.getItem(NOTE_KEY);
    sessionStorage.removeItem(NOTE_KEY);
  } catch (err) {
    // no storage: nothing was kept
  }
  if (text === null) return;
  const kept = flatten(text);
  $('focus').value = kept;
  update(Object.assign({note: {sent: null, pending: null, draft: kept, failed: true}, say: LOST}, kindWords('note', LOST)));
}
