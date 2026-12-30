// Page part 2 of 6: the state and the drawing of the document, and the one gate for boards; it needs the words, and drawNote from page_note.js.
let state = {
  board: null, skew: 0, down: false, frozen: 0, run: 0, liveSince: 0, quiet: 0, paceFrom: 0, pulse: 0,
  marked: '', say: '', trouble: {note: '', board: ''}, lostShows: null, note: {sent: null, pending: null, draft: null, failed: false},
  held: false, waiting: null, order: null, moved: [], menu: null,
};

function update(patch) {
  state = Object.assign({}, state, patch);
}

// The patch that sets the words of one kind (the note, or a move or link) and leaves the other kind's words alone.
function kindWords(kind, words) {
  return {trouble: Object.assign({}, state.trouble, {[kind]: words})};
}

function shownNow() {
  return state.down ? state.frozen : Math.floor((Date.now() + state.skew) / 1000);
}

function redraw() {
  draw(state.board, shownNow(), state.down);
}

// The newest board there is, drawn or not.
function newest() {
  return state.waiting || state.board;
}

// What is on the screen, in the order he sees it. Until a board answers a drop, the dropped cards and the pinned ones show
// their place in his list.
function shownCards() {
  if (!state.board) return [];
  const cards = arrange(state.board.cards, state.order);
  if (!state.order) return cards;
  const places = cards.filter((card) => !isDone(card)).map((card) => card.id);
  const marked = (card) => !isDone(card) && (state.moved.includes(card.id) || isPinned(card));
  return cards.map((card) => (marked(card) ? Object.assign({}, card, {pin: places.indexOf(card.id) + 1}) : card));
}

// The one place where a board that arrives is drawn or waits: a hand on a handle, or an open menu, holds it back. A board
// that arrives ends his order; the order of a drop that is still to come is set when he lets go.
function admit(board) {
  if (state.held) update({waiting: board});
  else update({board, waiting: null, order: null, moved: []});
}

// He lets go (a drop, a cancel, a closed menu): the board that waited is drawn, after a drop in his order.
function release(order) {
  const next = state.waiting;
  update({held: false, waiting: null, board: next || state.board, order: order || (next ? null : state.order), moved: next ? [] : state.moved});
  redraw();
}

const $ = (id) => document.getElementById(id);

function el(tag, attrs, text) {
  const node = document.createElement(tag);
  Object.keys(attrs || {}).forEach((name) => node.setAttribute(name, attrs[name]));
  if (text) node.textContent = text;
  return node;
}

function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

function setAttr(node, name, value) {
  if (node.getAttribute(name) !== value) node.setAttribute(name, value);
}

function setOrDrop(node, name, value) {
  if (value === null) node.removeAttribute(name);
  else setAttr(node, name, value);
}

function setFlag(node, name, on) {
  if (node.hasAttribute(name) === on) return;
  if (on) node.setAttribute(name, '');
  else node.removeAttribute(name);
}

function drawList(box, words, tag) {
  words.forEach((word, i) => {
    if (!box.children[i]) box.append(el(tag));
    setText(box.children[i], word);
  });
  while (box.children.length > words.length) box.lastElementChild.remove();
}

function drawTags(box, words) {
  if (box.textContent === words.join(' ')) return;
  box.textContent = '';
  words.forEach((word, i) => {
    if (i) box.append(' ');
    box.append(el('span', {class: 'tag'}, word));
  });
}

function drawNeeds(board) {
  const box = $('needs');
  const count = board.cards.filter((card) => NEEDS.includes(card.line)).length;
  const unread = !board.health.sessions || typeof board.health.sessions.at !== 'number';
  const words = unread ? '' : needsWords(count);
  const button = box.querySelector('button');
  if (count === 0 || !words) {
    if (box.textContent !== words || button) box.textContent = words;
    return;
  }
  if (!button) {
    box.textContent = '';
    box.append(el('button', {type: 'button'}));
  }
  setText(box.firstElementChild, words);
}

function drawLine(line, card, now) {
  const bell = line.querySelector('[data-role="bell"]');
  const needs = NEEDS.includes(card.line);
  if (needs && !bell) line.prepend(el('span', {'data-role': 'bell', 'aria-hidden': 'true'}, '\uD83D\uDD14'));
  if (!needs && bell) bell.remove();
  setText(line.lastElementChild, lineWords(card, now));
}

function drawTools(box, card) {
  const name = typeof card.name === 'string' ? card.name : '';
  const pin = Number.isInteger(card.pin) && card.pin > 0 ? card.pin : 0;
  const tools = {
    pin: [pin ? 'Pinned at place ' + pin + '. Release' : 'Not pinned', pin ? String(pin) : '', pin ? null : 'true'],
    handle: ['Move ' + name, '\u2261', null],
    menu: ['Menu for ' + name, '\u22EF', null],
  };
  const roles = card.stage === 'done' ? ['menu'] : ['pin', 'handle', 'menu'];
  Array.from(box.children).filter((one) => !roles.includes(one.getAttribute('data-role'))).forEach((one) => one.remove());
  roles.forEach((role, i) => {
    if (!box.children[i] || box.children[i].getAttribute('data-role') !== role) {
      box.insertBefore(el('button', {type: 'button', 'data-role': role}), box.children[i] || null);
    }
    setAttr(box.children[i], 'aria-label', tools[role][0]);
    setText(box.children[i], tools[role][1]);
    setOrDrop(box.children[i], 'aria-disabled', tools[role][2]);
  });
  const handle = box.querySelector('[data-role="handle"]');
  if (handle) {
    setAttr(handle, 'tabindex', '-1');
    setAttr(handle, 'aria-hidden', 'true');
  }
  const menu = box.querySelector('[data-role="menu"]');
  setAttr(menu, 'aria-haspopup', 'menu');
  setAttr(menu, 'aria-expanded', state.menu === card.id ? 'true' : 'false');
}

function makeCard(id) {
  const li = el('li', {'data-id': id});
  const line = el('p', {'data-role': 'line'});
  line.append(el('span'));
  li.append(el('span', {'data-role': 'name'}), el('span', {'data-role': 'stage'}), line);
  li.append(el('div', {'data-role': 'tags'}), el('div', {class: 'tools'}));
  return li;
}

function fillCard(li, card, now, down, marked) {
  const part = (role) => li.querySelector('[data-role="' + role + '"]');
  setAttr(li, 'data-stage', STAGES.has(card.stage) ? card.stage : 'no_card');
  setAttr(li, 'data-line', LINES.has(card.line) ? card.line : 'unknown');
  setFlag(li, 'data-faded', down);
  setFlag(li, 'data-marked', card.id === marked);
  setText(part('name'), typeof card.name === 'string' ? card.name : '');
  setText(part('stage'), stageWords(card));
  drawLine(part('line'), card, now);
  drawTags(part('tags'), tagWords(card));
  drawTools(li.querySelector('.tools'), card);
}

function keepInPlace(places) {
  const tails = [];
  const back = [];
  places.forEach((place, i) => {
    if (place < 0) return;
    let lo = 0;
    let hi = tails.length;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (places[tails[mid]] < place) lo = mid + 1;
      else hi = mid;
    }
    back[i] = lo ? tails[lo - 1] : -1;
    tails[lo] = i;
  });
  const keep = new Set();
  for (let i = tails.length ? tails[tails.length - 1] : -1; i >= 0; i = back[i]) keep.add(i);
  return keep;
}

function reorder(list, items) {
  const places = new Map(Array.from(list.children, (li, i) => [li, i]));
  const keep = keepInPlace(items.map((li) => (places.has(li) ? places.get(li) : -1)));
  let next = null;
  for (let i = items.length - 1; i >= 0; i--) {
    if (!keep.has(i)) list.insertBefore(items[i], next);
    next = items[i];
  }
}

function drawCards(cards, now, down, marked) {
  const list = $('cards');
  const shown = new Map(Array.from(list.children, (li) => [li.getAttribute('data-id'), li]));
  const items = cards.map((card) => shown.get(card.id) || makeCard(card.id));
  shown.forEach((li) => {
    if (!items.includes(li)) li.remove();
  });
  items.forEach((li, i) => fillCard(li, cards[i], now, down, marked));
  const had = document.activeElement;
  reorder(list, items);
  if (had !== document.activeElement && list.contains(had)) had.focus({preventScroll: true}); // moving a node drops its focus
}

function draw(board, now, down) {
  setText($('trouble'), troubleWords(state.trouble));
  setText($('say'), state.say);
  setText($('connection'), connectionWords(board, down, now));
  setFlag($('connection'), 'data-down', down);
  if (!board) return;
  drawNeeds(board);
  setText($('merge'), mergeWords(board.health, board.merge, now));
  drawList($('banners'), bannerWords(board, now), 'p');
  drawList($('bottom'), bottomWords(board, now), 'p');
  drawCards(shownCards(), now, down, state.marked);
  drawNote(newest());
}

function tap() {
  const cards = shownCards();
  const from = cards.findIndex((card) => card.id === state.marked);
  const next = cards.slice(from + 1).concat(cards.slice(0, from + 1)).find((card) => NEEDS.includes(card.line));
  if (!next) return;
  update({marked: next.id, say: next.name + ': ' + lineWords(next, shownNow())});
  redraw();
  const li = Array.from($('cards').children).find((one) => one.getAttribute('data-id') === next.id);
  const top = li.getBoundingClientRect().top + window.scrollY - $('top').offsetHeight - 8;
  window.scrollTo({top: Math.max(0, top), behavior: 'instant'});
}
