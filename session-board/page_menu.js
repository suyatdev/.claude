// Page part 5 of 6: the menu of a card, its list of feature cards, the pin mark and the keys; it needs the state, the words and page_moves.js.
const MENU_GAP = 4; // pixels between the menu button and the menu
const MENU_MARGIN = 8; // the menu stays this far from the edges of the screen
const MENU_ARROWS = new Set(['ArrowDown', 'ArrowUp', 'Home', 'End']);
let menuNow = null; // the open menu: {id, name, button, seq, ...}
let swallowClick = false; // the click that follows a tap that closed the menu presses nothing

function numberedIds() {
  return shownCards().filter((card) => !isDone(card)).map((card) => card.id);
}

function menuButton(id) {
  const li = cardOf(id);
  return li ? li.querySelector('[data-role="menu"]') : null;
}

function focusMenuButton(id) {
  const button = menuButton(id);
  if (button) button.focus({preventScroll: true});
}

function placeMenu() {
  const box = $('menu');
  const r = menuNow.button.getBoundingClientRect();
  box.style.left = '0px';
  box.style.top = '0px';
  const left = Math.min(r.right - box.offsetWidth, innerWidth - box.offsetWidth - MENU_MARGIN);
  const below = r.bottom + MENU_GAP;
  const top = below + box.offsetHeight + MENU_MARGIN <= innerHeight ? below : r.top - MENU_GAP - box.offsetHeight;
  box.style.left = Math.max(MENU_MARGIN, left) + 'px';
  box.style.top = Math.max(MENU_MARGIN, Math.min(top, innerHeight - box.offsetHeight - MENU_MARGIN)) + 'px';
}

function addEntries(entries) {
  entries.forEach((entry) => {
    const button = el('button', {type: 'button', role: 'menuitem', tabindex: '-1'}, entry.words);
    button.addEventListener('click', safely(entry.act));
    $('menu').append(button);
  });
  placeMenu();
}

function showEntries(entries) {
  $('menu').textContent = '';
  addEntries(entries);
  $('menu').firstElementChild.focus({preventScroll: true});
}

function closeMenu(order) {
  if (!menuNow) return;
  menuNow = null;
  $('menu').hidden = true;
  $('menu').textContent = '';
  update({menu: null});
  release(order);
}

// After an entry, and after Escape, the focus is on the same card's menu button, wherever the card stands now.
function leaveMenu(order) {
  const id = menuNow && menuNow.id;
  closeMenu(order);
  if (id) focusMenuButton(id);
}

function moveCard(to) {
  const {id, name} = menuNow;
  const ids = numberedIds();
  const list = ids.filter((one) => one !== id);
  list.splice(to(ids.indexOf(id)), 0, id);
  leaveMenu(list);
  pinned(id, list, name + ': place ' + (list.indexOf(id) + 1));
}

function releasePin(id, name) {
  pinned(id, null, name + ': pin released');
}

function linkTo(card, said) {
  const {id, name} = menuNow;
  leaveMenu();
  update({say: name + ': ' + said});
  sendBoard('/api/link', {id, card}, (board) => linkShown(board, id, card));
  redraw();
}

function readNames(mine, seq) {
  const abort = new AbortController();
  const wait = setTimeout(() => abort.abort(), LOST_WAIT);
  const init = {headers: {'X-Board-Token': token}, signal: abort.signal};
  const names = (body) => (body && Array.isArray(body.cards) && body.cards.every((one) => typeof one === 'string') ? body.cards : null);
  const read = (res) => (res.ok ? res.json().then(names, () => null) : null);
  const shown = (found) => {
    clearTimeout(wait);
    if (menuNow !== mine || mine.seq !== seq) return;
    if (found && found.length) return addEntries(found.map((name) => ({words: name, act: () => linkTo(name, 'linked to ' + name)})));
    const words = found ? NONE_FOUND : UNREAD; // an empty list is an answer, no answer is not
    $('menu').append(el('p', {role: 'none'}, words));
    update({say: words});
    placeMenu();
    redraw();
  };
  fetch('/api/links', init).then(read, () => null).then(shown);
}

function showLinks() {
  const mine = menuNow;
  mine.seq += 1;
  showEntries([
    {words: FOLDER_SAYS, act: () => linkTo(null, 'what the folder says')},
    {words: NO_CARD, act: () => linkTo(false, 'no card')},
  ]);
  readNames(mine, mine.seq);
}

function actOf(words) {
  const to = {'Move to top': () => 0, Up: (at) => at - 1, Down: (at) => at + 1};
  if (to[words]) return () => moveCard(to[words]);
  if (words === 'Release pin') return () => {
    const {id, name} = menuNow;
    leaveMenu();
    releasePin(id, name);
  };
  if (words === 'Link to a card') return showLinks;
  return () => linkTo(true, 'link kept');
}

// What the menu offers is decided when it opens: a card that begins to ask for Keep meanwhile adds nothing to it.
function openMenu(button) {
  const id = button.closest('li[data-id]').getAttribute('data-id');
  const card = shownCards().find((one) => one.id === id);
  if (!card || grip || menuNow) return;
  const name = typeof card.name === 'string' ? card.name : '';
  const ids = numberedIds();
  menuNow = {id, name, button, seq: 0};
  $('menu').setAttribute('aria-label', name);
  $('menu').hidden = false;
  update({held: true, menu: id});
  redraw();
  showEntries(menuWords(card, ids.indexOf(id), ids.length).map((words) => ({words, act: actOf(words)})));
}

function cardClick(e) {
  const button = e.target.closest && e.target.closest('button[data-role]');
  if (!button) return;
  const role = button.getAttribute('data-role');
  if (role === 'menu') return openMenu(button);
  if (role !== 'pin' || button.getAttribute('aria-disabled') === 'true') return;
  const id = button.closest('li[data-id]').getAttribute('data-id');
  const card = shownCards().find((one) => one.id === id);
  if (card) releasePin(id, card.name);
}

function menuKey(e) {
  if (e.key === 'Tab') {
    e.preventDefault();
    return leaveMenu();
  }
  if (!MENU_ARROWS.has(e.key)) return;
  e.preventDefault();
  const items = Array.from($('menu').querySelectorAll('[role="menuitem"]'));
  const at = items.indexOf(document.activeElement);
  const to = {ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: items.length - 1}[e.key];
  items[(to + items.length) % items.length].focus({preventScroll: true});
}

function anyKey(e) {
  swallowClick = false; // a press that made no click must not eat the one a key makes
  if (e.key !== 'Escape') return;
  if (grip) endDrag(false);
  else if (menuNow) leaveMenu();
}

// A tap outside closes the menu and nothing else: it neither starts a drag nor presses what lies under it.
function outside(e) {
  if (!menuNow) {
    swallowClick = false;
    return;
  }
  if ($('menu').contains(e.target)) return;
  e.stopPropagation();
  swallowClick = true;
  closeMenu();
}

function noClick(e) {
  if (!swallowClick) return;
  swallowClick = false;
  e.stopPropagation();
  e.preventDefault();
}

function wireMenu() {
  $('cards').addEventListener('click', safely(cardClick));
  $('menu').addEventListener('keydown', safely(menuKey));
  document.addEventListener('keydown', safely(anyKey));
  document.addEventListener('pointerdown', safely(outside), true);
  document.addEventListener('click', noClick, true);
}
