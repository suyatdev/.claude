// Page part 1 of 6: words, numbers in and text out, and the pure rules of order and place; no document, nothing from the other parts.
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const NEEDS = ['needs_approval', 'needs_answer', 'needs_other'];
const STAGES = new Map([
  ['pr_open', 'PR open, needs merging'], ['planning', 'Planning'], ['building', 'Building'], ['review', 'Review'],
  ['merged', 'Merged'], ['done', 'Done'], ['no_card', 'No card linked'],
]);
const LINES = new Map([
  ['needs_approval', 'Needs your approval'], ['needs_answer', 'Asked you a question'], ['needs_other', 'Waiting for you'],
  ['working', 'Working'], ['idle', 'Idle'], ['unknown', 'State unknown'], ['judge', 'Judge started'],
]);
const NO_LIST = 'Disconnected. No list has come yet';
const LOST = 'That did not reach the board. Try again.';
const UNREAD = 'The feature cards could not be read.';
const NONE_FOUND = 'No feature cards were found.';
const FOLDER_SAYS = 'What the folder says';
const NO_CARD = 'No card';
const JUDGE_HOOK = 'Judges are not being tracked: their hook is off or not working';
const JUDGE_END = 7200;
const RANK_CAP = 24;
const NOTE_LIMIT = 200;
const LINE_BREAKS = /\r\n|[\n\r\v\f\x1c-\x1e\x85\u2028\u2029]/g;

function timeWords(epoch, now) {
  const then = new Date(epoch * 1000);
  const hours = then.getHours();
  const clock = (hours % 12 || 12) + ':' + String(then.getMinutes()).padStart(2, '0') + (hours < 12 ? ' AM' : ' PM');
  if (then.toDateString() === new Date(now * 1000).toDateString()) return clock;
  return MONTHS[then.getMonth()] + ' ' + then.getDate() + ', ' + clock;
}

function span(seconds) {
  const mins = Math.floor(Math.max(0, seconds) / 60);
  const hours = Math.floor(mins / 60);
  if (mins < 1) return 'under 1 min';
  if (hours < 1) return mins + ' min';
  const days = Math.floor(hours / 24);
  if (days < 1) return hours + ' h' + (mins % 60 ? ' ' + (mins % 60) + ' min' : '');
  return days + ' d' + (hours % 24 ? ' ' + (hours % 24) + ' h' : '');
}

function judgeWords(seconds) {
  if (seconds === null) return LINES.get('judge');
  return 'Judge started ' + span(seconds) + ' ago' + (seconds >= JUDGE_END ? ', no end seen' : '');
}

function lineWords(card, now) {
  const timed = card.since_kind !== 'none' && typeof card.since === 'number';
  const seconds = timed ? now - card.since : null;
  if (card.line === 'judge') return judgeWords(seconds);
  if (!LINES.has(card.line) || card.line === 'unknown') return LINES.get('unknown');
  const word = card.line === 'idle' && card.still_runs ? 'Idle, a command still runs' : LINES.get(card.line);
  const least = card.since_kind === 'at_least';
  if (seconds === null || (least && seconds < 60)) return word;
  return word + ', ' + (least ? 'at least ' : '') + span(seconds);
}

function stageWords(card) {
  if (card.stage === 'no_card' && card.link) return 'Stage unknown';
  if (card.stage !== 'merged') return STAGES.get(card.stage) || 'Stage unknown';
  const head = card.pr === 'closed' ? 'PR closed, ' : 'Merged, ';
  if (card.steps === 'left') return head + 'steps left';
  return head + (card.steps === 'unknown' ? 'steps unknown' : 'wrapping up');
}

function tagWords(card) {
  const tags = [];
  if (card.judge && NEEDS.includes(card.line)) tags.push('Judge');
  if (card.pr === 'draft') tags.push('PR draft');
  if (card.pr === 'unknown') tags.push('PR unknown');
  if (card.check_link) tags.push('Check link');
  const early = card.stage === 'planning' || card.stage === 'building';
  if (early && (card.pr === 'merged' || card.pr === 'closed')) tags.push('PR ' + card.pr);
  return tags;
}

function needsWords(count) {
  if (count === 0) return 'Nothing needs you';
  return count === 1 ? '1 needs you' : count + ' need you';
}

function mergeWords(health, merge, now) {
  if (!merge) return 'GitHub has not answered yet';
  const github = health.github || {};
  const when = typeof github.at === 'number' ? timeWords(github.at, now) : '';
  const parts = [merge.count === 0 ? 'Nothing to merge' : (merge.at_least ? 'at least ' : '') + merge.count + ' to merge'];
  if (merge.no_card > 0) parts.push(merge.no_card + ' without a card');
  if (github.ok === false) parts.push('GitHub not answering' + (when ? ', last read at ' + when : ''));
  else if (when) parts.push('GitHub last read at ' + when);
  return parts.join(', ');
}

function connectionWords(board, down, now) {
  if (!board) return down ? NO_LIST : 'Connecting';
  const at = board.health.sessions ? board.health.sessions.at : null;
  if (typeof at !== 'number') return down ? NO_LIST : 'Sessions have not been read yet';
  if (down) return 'Disconnected. This list is from ' + timeWords(at, now);
  return 'Connected, sessions last read at ' + timeWords(at, now);
}

function bannerWords(board, now) {
  const health = board.health;
  const sessions = health.sessions || {};
  const asked = typeof sessions.at === 'number';
  const words = [];
  if (health.bell && health.bell.ok === false) words.push('Live updates are not working');
  if (asked && health.judges && health.judges.ok === false) words.push(JUDGE_HOOK);
  const from = asked ? timeWords(sessions.at, now) : '';
  if (asked && sessions.ok === false) words.push('The session list cannot be read. This one is from ' + from + '.');
  if (typeof board.reset_at !== 'number') return words;
  words.push('Pins, links and the focus note were reset at ' + timeWords(board.reset_at, now));
  return words;
}

function rankingWords(rank, now) {
  if (!rank) return '';
  const when = typeof rank.at === 'number' ? timeWords(rank.at, now) : '';
  if (rank.state === 'off') return 'Ranking is off';
  if (rank.state === 'failed') return when ? 'Ranking failed at ' + when : 'Ranking failed';
  if (rank.state === 'unused') return when ? 'Ranking at ' + when + ' not used' : 'Ranking not used';
  if (rank.state !== 'ok' && rank.state !== 'capped') return '';
  const tail = rank.state === 'capped' ? ', no more today' : '';
  if (!when) return 'Not ranked yet' + tail;
  const tokens = Number(rank.tokens_today).toLocaleString('en-US');
  const used = rank.calls_today + ' of ' + RANK_CAP + ' today, ' + tokens + ' tokens';
  return 'Ranked by Claude at ' + when + ', ' + used + tail;
}

function noticeWords(board) {
  const hidden = board.hidden;
  const missed = board.missed_pings;
  const ping = board.health.ping;
  const jobs = hidden === 1 ? '1 background job without a running process is not shown'
    : hidden + ' background jobs without a running process are not shown';
  const changes = missed === 1 ? '1 change came' : missed + ' changes came';
  return [
    hidden > 0 ? jobs : '',
    ping && ping.ok === false ? 'Pings are off' : '',
    ping && ping.ok !== false && missed > 0 ? changes + ' without a ping today' : '',
  ];
}

function bottomWords(board, now) {
  return [rankingWords(board.ranking, now)].concat(noticeWords(board)).filter(Boolean);
}

function flatten(text) {
  const chars = Array.from(text.replace(LINE_BREAKS, ' '));
  return chars.length > NOTE_LIMIT ? chars.slice(0, NOTE_LIMIT).join('') : chars.join('');
}

function isDone(card) {
  return card.stage === 'done';
}

function isPinned(card) {
  return Number.isInteger(card.pin) && card.pin > 0;
}

// The words about a note, then the words about a move or link, a sentence that both say once.
function troubleWords(trouble) {
  const words = [trouble.note, trouble.board].filter(Boolean);
  return words.length === 2 && words[0] === words[1] ? words[0] : words.join(' ');
}

// Whether this board shows what a move asked for: the place in the list that was sent, or the place when the cards that this
// board does not have or has as Done are left out. A card that is gone or Done has nothing left to move.
function moveShown(board, id, order) {
  const one = board.cards.find((card) => card.id === id);
  if (!one || isDone(one)) return true;
  if (order === null) return !isPinned(one);
  const live = new Set(board.cards.filter((card) => !isDone(card)).map((card) => card.id));
  return isPinned(one) && [order, order.filter((other) => live.has(other))].some((list) => list.indexOf(id) + 1 === one.pin);
}

// The same for a link: a name, "No card" (false), Keep (true); "What the folder says" (null) is answered by any board.
function linkShown(board, id, choice) {
  const one = board.cards.find((card) => card.id === id);
  if (!one || choice === null) return true;
  if (choice === true) return one.check_link === false;
  return one.link === (choice === false ? null : choice);
}

// His list first, then the cards he did not have, in the board's order; Done cards last. A card that is gone is skipped.
function arrange(cards, order) {
  const active = cards.filter((card) => !isDone(card));
  const wanted = new Map(active.map((card) => [card.id, card]));
  const mine = Array.from(new Set(order || [])).filter((id) => wanted.has(id)).map((id) => wanted.get(id));
  const rest = active.filter((card) => !mine.includes(card));
  return mine.concat(rest, cards.filter(isDone));
}

// Where a held card lands: before the first other card whose lower edge the pointer is above and, in that card's row, left of
// its middle. Rectangles are page coordinates from the start of the drag; the answer is the new list of ids.
function landing(rects, held, x, y) {
  const others = rects.filter((rect) => rect.id !== held);
  const at = others.findIndex((rect) => y < rect.bottom && (y < rect.top || x < (rect.left + rect.right) / 2));
  const ids = others.map((rect) => rect.id);
  return at < 0 ? ids.concat(held) : ids.slice(0, at).concat(held, ids.slice(at));
}

function menuWords(card, place, count) {
  const pinned = Number.isInteger(card.pin) && card.pin > 0;
  const words = [];
  if (!isDone(card)) words.push('Move to top');
  if (!isDone(card) && place > 0) words.push('Up');
  if (!isDone(card) && place < count - 1) words.push('Down');
  if (pinned && !isDone(card)) words.push('Release pin');
  words.push('Link to a card');
  if (card.check_link) words.push(card.link ? 'Keep this link' : 'Keep "No card"');
  return words;
}
