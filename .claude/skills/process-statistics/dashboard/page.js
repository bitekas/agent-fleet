'use strict';
/* The statistics page. dashboard.py hands over every number; this file draws them and never adds rows up.

   1  markup, words, the clock        5  one zoom for the machines and the history of a ticket
   2  what the server says            6  the eleven sections
   3  the (i) of every line           7  the pane: behind a number, and one ticket
   4  charts                          8  loading, controls, keys

   WHAT HAS TO STAY TRUE
   * Every piece of markup is made by html`...`, which escapes each value, and reaches the page through put(). Names and words of
     people come from the tracker and the chat, so anybody who can write there could otherwise write into this page. The server's
     rules let the browser refuse any other way (Trusted Types), and dashboard.test.py plants such words.
   * null means "not recorded" and is never drawn as 0. A comparison is shown only when all the days before were recorded.
   * CONTROLS is what the controls say, VIEW is what the shown numbers are of. They differ while numbers are on their way, and the
     sections draw from VIEW alone. When loading fails, the controls go back to VIEW, so dates and numbers always belong together. */

/* ---------- 1. markup, words, the clock ---------- */
class Markup {
  constructor(text) {
    this.text = text;
  }
  toString() {
    return this.text;
  }
}
const SIGNS = {'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'};
const markupText = value =>
  value instanceof Markup
    ? value.text
    : Array.isArray(value)
      ? value.map(markupText).join('')
      : value == null || typeof value === 'boolean'
        ? ''
        : String(value).replace(/[&<>"']/g, c => SIGNS[c]);
const html = (parts, ...values) => new Markup(parts.map((p, i) => (i ? markupText(values[i - 1]) + p : p)).join(''));
const POLICY = window.trustedTypes ? trustedTypes.createPolicy('page', {createHTML: s => s}) : {createHTML: s => s};
function put(element, markup) {
  if (!(markup instanceof Markup)) throw new TypeError('only html`...` may be put into the page');
  element.innerHTML = POLICY.createHTML(markup.text);
}
const NOTHING = html``;
const find = (q, r = document) => r.querySelector(q),
  findAll = (q, r = document) => [...r.querySelectorAll(q)],
  quoted = CSS.escape;

const MONTHS_SHORT = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
  WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/* a day is a whole number, counted from 1970 */
const DAY_MILLISECONDS = 864e5,
  utcDate = d => new Date(d * DAY_MILLISECONDS),
  dayOfDate = (y, m, d) => Math.round(Date.UTC(y, m, d) / DAY_MILLISECONDS),
  dayNumber = s => Math.round(Date.parse(s.slice(0, 10) + 'T00:00:00Z') / DAY_MILLISECONDS);
const isoDate = d => utcDate(d).toISOString().slice(0, 10),
  dayOfHour = h => Math.floor(h / 24);
const shortDate = d => MONTHS_SHORT[utcDate(d).getUTCMonth()] + ' ' + utcDate(d).getUTCDate(),
  shortDateAndYear = d => shortDate(d) + ', ' + utcDate(d).getUTCFullYear();
const longDate = d => `${MONTHS[utcDate(d).getUTCMonth()]} ${utcDate(d).getUTCDate()}, ${utcDate(d).getUTCFullYear()}`;
const dateRange = (a, b) => (a === b ? shortDate(a) : shortDate(a) + ' to ' + shortDate(b));
const hourName = hour => {
  hour = Math.floor(hour) % 24;
  return (hour % 12 || 12) + (hour < 12 ? ' am' : ' pm');
};
const clockTime = hour => {
  const minutes = Math.round(hour * 60),
    hours = Math.floor(minutes / 60) % 24,
    rest = minutes % 60;
  return (hours % 12 || 12) + ':' + String(rest).padStart(2, '0') + (hours < 12 ? ' am' : ' pm');
};
const withCommas = n => String(n).replace(/\B(?=(\d{3})+$)/g, ',');
/* "0%" and "100%" are said only where they are true. A rest that would round away is named */
const percentText = percent => {
  const whole = Math.round(percent);
  return !whole && percent > 0 ? 'under 1%' : whole === 100 && percent < 100 ? 'over 99%' : whole + '%';
};
const plural = (n, a, b) => (n === 1 ? a : b || a + 's');
const joinedWords = a => (a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1]);
const minutesText = minutes => {
  minutes = Math.round(minutes);
  const hours = Math.floor(minutes / 60),
    rest = minutes % 60;
  return hours && rest ? withCommas(hours) + ' h ' + rest + ' min' : hours ? withCommas(hours) + ' h' : rest + ' min';
};
const durationText = hours => {
  if (hours < 10) return minutesText(hours * 60);
  hours = Math.round(hours);
  const days = Math.floor(hours / 24),
    rest = hours % 24;
  return days && rest ? days + ' d ' + rest + ' h' : days ? days + ' d' : rest + ' h';
};

/* Two kinds of hours. A real hour counts from 1970 in UTC, and there every hour is as long as the next one. An hour on the wall is
   what a clock in our zone shows, and twice a year one is missing or comes twice. CLOCK_CHANGES: from which real hour on the clock is how far ahead */
let CLOCK_CHANGES = [[-1e9, 0]];
const wallHour = realHourValue => {
  let i = CLOCK_CHANGES.length - 1;
  while (i > 0 && CLOCK_CHANGES[i][0] > realHourValue + 1e-9) i--;
  return realHourValue + CLOCK_CHANGES[i][1];
};
const realHour = wallHourValue => {
  for (let i = 0; i < CLOCK_CHANGES.length; i++) {
    const candidate = wallHourValue - CLOCK_CHANGES[i][1],
      nextChange = i + 1 < CLOCK_CHANGES.length ? CLOCK_CHANGES[i + 1][0] : 1e9;
    if (candidate < nextChange - 1e-9) return Math.max(candidate, CLOCK_CHANGES[i][0]);
  }
  return wallHourValue;
};
const realHourOf = text => Date.parse(text.replace(' ', 'T') + 'Z') / 36e5,
  wallHourOf = text => wallHour(realHourOf(text));
const dayOf = text => (text.length === 10 ? dayNumber(text) : dayOfHour(wallHourOf(text) + 1e-9)),
  dateAndTime = text => (text.length === 10 ? shortDate(dayNumber(text)) : `${shortDate(dayOf(text))}, ${clockTime(wallHourOf(text))}`);

/* Every number is shown as whole steps, so that its parts can be handed out in whole steps too and add up to it. Hours are counted in minutes here.
   q: how large a step is for a number of this size. pq: the smaller step for the single rows behind a number whose step is q.
   f: the text for n steps of size q */
const UNITS = {
  count: {q: () => 1, pq: () => 1, f: n => withCommas(n)},
  lines: {q: () => 1, pq: () => 1, f: n => withCommas(n)},
  hours: {q: r => (r >= 600 ? 60 : 1), pq: () => 1, f: (n, q) => (q === 60 ? withCommas(n) + ' h' : minutesText(n))},
  tokens: {
    q: r => (r >= 1e9 ? 1e7 : r >= 1e8 ? 1e6 : r >= 1e7 ? 1e5 : 1e4),
    pq: q => (q >= 1e6 ? 1e5 : 1e4),
    f: (steps, step) => {
      const tokens = steps * step;
      return tokens >= 1e9 ? (tokens / 1e9).toFixed(step >= 1e7 ? 2 : 3) + ' B' : (tokens / 1e6).toFixed(step >= 1e6 ? 0 : step === 1e5 ? 1 : 2) + ' M';
    }
  }
};
/* largest remainder: whole numbers that add up to `whole`, as close as possible to the real shares */
function sharedOut(shares, whole) {
  const sum = shares.reduce((a, b) => a + b, 0);
  if (!sum) return shares.map(() => 0);
  const exact = shares.map(v => (v * whole) / sum),
    rounded = exact.map(v => Math.floor(v + 1e-9));
  const left = whole - rounded.reduce((a, b) => a + b, 0);
  exact
    .map((v, i) => [v - rounded[i], i])
    .sort((a, b) => b[0] - a[0] || a[1] - b[1])
    .slice(0, left)
    .forEach(([, i]) => rounded[i]++);
  return rounded;
}

/* ---------- 2. what the server says ---------- */
let DATA = {},
  FIRST = 0,
  LAST = 0,
  NUMBERS_END = 0; /* DATA: start, numbers, machines; the first and the last day with numbers, and the real hour they end */
const CONTROLS = {a: 0, b: 0, agents: new Set(), versions: new Set(), tickets: new Set(), open: new Set(), by: 'step', panel: null, info: new Set()};
let VIEW = null,
  SPAN = null,
  TICKET_BY_CODE = {},
  VERSIONS = [],
  VERSION_BY_NAME = {},
  AGENTS = [];
const FILTERS = ['agents', 'versions', 'tickets'],
  controlsNow = () => ({
    a: CONTROLS.a,
    b: CONTROLS.b,
    agents: new Set(CONTROLS.agents),
    versions: new Set(CONTROLS.versions),
    tickets: new Set(CONTROLS.tickets)
  });
const askedPairs = v => [['from', isoDate(v.a)], ['to', isoDate(v.b)], ...FILTERS.flatMap(k => [...v[k]].map(x => [k.slice(0, -1), x]))];
/* A TAB THAT IS OLDER THAN THE SERVER'S PAGE can get answers that it cannot draw. Every answer says which page it is for. When that is another one, the tab loads itself again with the same
   days and filters, once for each new page: when it is still the old one then, it says so and stays. Its memory for that is sessionStorage, which ends with the tab. */
const MARK = document.documentElement.dataset.mark,
  NEWER_PAGE = 'This page has a newer version. Reload it.',
  RELOADED = 'loaded again for',
  remembered = () => {
    try {
      return JSON.parse(sessionStorage.getItem(RELOADED)) || {};
    } catch {
      return {};
    }
  };
function loadAgain(mark) {
  if (remembered().mark === mark) return;
  const shown = VIEW && {...controlsNow(), last: LAST};
  try {
    sessionStorage.setItem(RELOADED, JSON.stringify({mark, shown: shown && {...shown, ...Object.fromEntries(FILTERS.map(k => [k, [...shown[k]]]))}}));
  } catch {
    return; // without a memory it would go on for ever
  }
  location.reload();
}
/* what the tab showed before it loaded itself again, or nothing. Asked for once: a person who reloads the page begins anew */
function takeShown() {
  const {mark, shown} = remembered();
  if (!shown) return;
  sessionStorage.setItem(RELOADED, JSON.stringify({mark}));
  const length = shown.b - shown.a;
  CONTROLS.b = Math.max(FIRST, Math.min(LAST, shown.b === shown.last ? LAST : shown.b));
  CONTROLS.a = Math.max(FIRST, CONTROLS.b - length);
  for (const k of FILTERS) CONTROLS[k] = new Set(shown[k]);
}
async function ask(path, pairs = []) {
  const answer = await fetch(path + (pairs.length ? '?' + new URLSearchParams(pairs) : ''), {cache: 'no-store', credentials: 'omit'});
  if (!answer.ok) throw Object.assign(new Error('answer ' + answer.status), {status: answer.status, said: await answer.json().catch(() => ({}))});
  const found = await answer.json();
  if (MARK && found.page_mark && found.page_mark !== MARK) {
    loadAgain(found.page_mark);
    throw Object.assign(new Error(NEWER_PAGE), {status: 0, newer: true});
  }
  return found;
}
/* "Version 1.2", or the name alone when it is no number */
const versionLabel = v => (v === '' ? 'No version' : /^\d/.test(v) ? 'Version ' + v : v),
  agentName = k => (k ? (DATA.start.agents[k] ?? k) : 'Agent not known');
const modelName = model => {
  const parts = model.match(/^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/);
  return model === '' ? 'Model not known' : parts ? parts[1][0].toUpperCase() + parts[1].slice(1) + ' ' + parts[2] + (parts[3] ? '.' + parts[3] : '') : model;
};
/* Questions can be recorded already while no whole day of them is there. Then it is the first day that will be one */
const firstDayOf = what => {
  const day = DATA.start.first_days[what],
    since = what === 'questions' && DATA.numbers?.numbers.in_progress?.questions_since;
  return day != null ? dayNumber(day) : since ? dayOf(since) + 1 : null;
};
/* the hours of waiting for an answer, which know their first day also before it is over */
const questionEntry = (name, part) => {
  const entry = entryOf(name, 'hours', part);
  return {...entry, first: entry.first ?? firstDayOf('questions')};
};
function takeStart(start) {
  DATA.start = start;
  FIRST = dayNumber(start.first);
  LAST = dayNumber(start.last);
  NUMBERS_END = realHourOf(start.until);
  CLOCK_CHANGES = start.clock.map(([at, ahead]) => [realHourOf(at), ahead / 60]);
  AGENTS = Object.keys(start.agents);
  TICKET_BY_CODE = Object.fromEntries(start.tickets.map(t => [t.code, t]));
  VERSIONS = start.versions.map(v => ({...v, label: versionLabel(v.name), a: v.first && dayNumber(v.first), b: v.last && dayNumber(v.last)}));
  VERSION_BY_NAME = Object.fromEntries(VERSIONS.map(v => [v.name, v]));
}

/* One number of the server, ready to be shown. A part that didn't come up is 0 wherever the whole number was recorded.
   raw: the number itself, prev: the same for the days before. q: the size of a step, n: how many steps are shown.
   nr: nobody recorded it for these days. cmp: the days before were recorded too, so the two may be compared */
function numberEntry(answer, unit, more = {}) {
  const perUnit = unit === 'hours' ? 60 : 1,
    raw = answer.total == null ? 0 : answer.total / perUnit,
    step = UNITS[unit].q(raw);
  return {
    raw,
    prev: answer.before == null ? null : answer.before / perUnit,
    cmp: answer.before != null,
    nr: answer.total == null,
    unit,
    q: step,
    n: Math.round(raw / step),
    bars: (answer.bars || []).map(v => (v == null ? null : v / perUnit)),
    first: answer.first == null ? null : dayNumber(answer.first),
    last: answer.last == null ? null : dayNumber(answer.last),
    left: answer.left_out || [],
    ...more
  };
}
const noneOf = x => ({
  total: x.total == null ? null : 0,
  before: x.before == null ? null : 0,
  bars: x.bars.map(v => (v == null ? null : 0)),
  first: x.first,
  last: x.last
});
const entryOf = (name, unit, part) => {
  const answer = DATA.numbers.numbers[name];
  return numberEntry(part === undefined ? answer : answer.parts.find(p => p.name === part) || noneOf(answer), unit, {name, part});
};
const partsOf = name => DATA.numbers.numbers[name].parts.map(p => p.name);
/* the parts in the order of a list. Those that aren't in it come last */
const ordered = (name, list) => {
  const parts = partsOf(name);
  return [...list.filter(x => parts.includes(x)), ...parts.filter(x => !list.includes(x))];
};
const entryText = entry =>
  entry.n === 0 && entry.raw > 0
    ? entry.unit === 'hours'
      ? entry.q === 60
        ? 'under 1 h'
        : 'under 1 min'
      : entry.unit === 'tokens'
        ? 'under ' + UNITS.tokens.f(1, entry.q)
        : UNITS[entry.unit].f(0, entry.q)
    : entry.n === 0 && entry.unit === 'hours'
      ? '0 h'
      : entry.n === 0 && entry.unit === 'tokens'
        ? '0 M'
        : UNITS[entry.unit].f(entry.n, entry.q);
const splitToSum = (total, parts) => {
  const steps = sharedOut(
    parts.map(k => k.raw),
    total.n
  );
  parts.forEach((k, i) => {
    k.n = steps[i];
    k.q = total.q;
  });
  return parts;
};
const endsAtLastDay = () => VIEW.b === LAST,
  chosenFilters = () => [...[...VIEW.agents].map(agentName), ...[...VIEW.versions].map(versionLabel), ...VIEW.tickets].join(', ');

/* ---------- 3. the (i) of every line: what it counts, for which days, what isn't in it, recorded since, an example ---------- */
const DRAWN_INFO = {}; /* made while drawing: the (i) of a chart, a comparison, a version, a person */
const MODEL_WORDS = {
  opus: 'Opus is the strongest and slowest one.',
  sonnet: 'Sonnet is the middle one, faster than Opus.',
  haiku: 'Haiku is the smallest and fastest one.'
};
const recordedFrom = what => {
  const day = firstDayOf(what);
  return day == null ? 'Not recorded yet.' : `Whole days from ${longDate(day)}.`;
};
const filledIn = (where = 'Notion and git') => {
  const day = firstDayOf('steps');
  return `The days before ${day == null ? 'today' : longDate(day)} were filled in from ${where}.`;
};
const logsSaid = () => {
  const agents = Object.entries(DATA.start.logs)
    .filter(([, d]) => d)
    .map(([a, d]) => `${agentName(a)} since ${longDate(dayNumber(d))}`);
  return agents.length ? `From the agents' own logs: ${agents.join(', ')}. Before that: not recorded.` : 'Not recorded yet.';
};
const FIXED_INFO = {},
  HANDOVER = 'Each hand-over to the expert counts as a review, also one that got no answer.';
function fixedTexts() {
  const filledFromBoth = filledIn(),
    filledFromGit = filledIn('git'),
    sinceSteps = recordedFrom('steps') + ' Only tickets that started after that.',
    sinceTestRuns = recordedFrom('test_runs'),
    sinceTestResults = recordedFrom('test_results'),
    sinceWorkingTimes = recordedFrom('working_times'),
    sinceQuestions = recordedFrom('questions'),
    sinceFindings = recordedFrom('findings'),
    onMergeDay = 'The day the ticket was merged into the branch of its release.',
    onWorkDay = 'The day the work was done.',
    onStepDay = 'The day the step began.',
    onTestDay = 'The day the test run began.',
    everyTestCounts = 'Many tests wait at the same time, and every one counts. When 100 tests wait for an hour, that\'s 100 h.',
    onCommitDay = 'The day of their commit, the moment somebody saved them. A past day can still grow when a piece of work reaches "main" later.',
    onWaitingDays = 'The days of the waiting. If a question was open for several days, each day gets its own hours.',
    onYesDay = 'The day of the yes.',
    onFindingDay = 'The day it was found.',
    onReportDay = 'The day the bug was reported.',
    stateOf = !endsAtLastDay()
      ? `It is the state at the end of ${shortDate(VIEW.b)}.`
      : DATA.start.late
        ? `It is the state of ${dateAndTime(DATA.start.until)}.`
        : 'It is the state right now.',
    olderBugs = 'Older bugs only name the finder where the ticket says it.',
    wholeDays = "Tickets asked for on a day without a time show whole days. Tickets without a day aren't in the list.",
    readBefore = 'Text it had read before in the same work.',
    questionsSince = DATA.numbers.numbers.in_progress?.questions_since;
  return Object.assign(FIXED_INFO, {
    s1: [
      'What was finished in the chosen days: tasks, bugs, how long tickets took, and releases.',
      'Each line has its own rule, behind its own (i). Mostly it is the day a ticket was merged, that means its work was added to the branch of its release.',
      'Work that is still going on. It is under "In progress".',
      filledFromBoth
    ],
    now: [
      ['What it counts', "Tickets that agents have worked on and that aren't merged yet. Those that were dropped aren't in it."],
      ['For which days', 'The state right now, whatever dates are chosen above. All numbers of a ticket are those of its whole life until now.'],
      [
        'The numbers',
        'Agentic time counts every agent by itself, so two agents make twice the time. Tests counts each minute once, however many ran in it. Blocked counts only the minutes in which nothing else of the ticket went on. New lines are the lines on its branch when its last step was saved. Several branches are added up, and where two went on with the same work, the lines they share count in both.'
      ],
      WHY_IDLE,
      WHOSE_TURN,
      ['Work on several tickets', '"Together with" names the others. Such work counts in full at each of them.'],
      ['With an agent chosen', "Every ticket that agent worked on, whoever it belongs to. Its numbers are still those of the whole ticket, so other agents' work is in them."],
      [
        "What isn't in it",
        'Work from before the recording began. And tickets whose status says that somebody has begun, while no work on them is recorded.'
      ],
      [
        'Recorded since',
        DATA.start.recorded_from
          ? `${dateAndTime(DATA.start.recorded_from)}.${questionsSince ? ` Questions to people: ${dateAndTime(questionsSince)}.` : ''}`
          : 'Not recorded yet.'
      ]
    ],
    tasks: [
      "Finished tasks. A task is every ticket that isn't a bug: new functions and chores.",
      onMergeDay,
      'Bugs, they have their own line. Tasks that are still in work. Older tickets without a day of the merge.',
      filledFromBoth,
      'A task begun on January 3 and merged on January 9 counts on January 9.'
    ],
    bugs: [
      'Three numbers about bug tickets: fixed, reported, and still open.',
      'Fixed and reported count the chosen days. Still open is the state at the end of the last chosen day.',
      "The three don't add up, because a bug can be reported and fixed in the same days.",
      filledFromBoth
    ],
    bfix: [
      'Bugs whose fix reached "main", the common code that every release is made from.',
      'The day the fix reached "main".',
      'Fixes that are written but not on "main" yet. Those bugs are still open. Older tickets without a day of the merge.',
      filledFromBoth
    ],
    bnew: [
      'Bugs reported during the chosen days, whoever found them. Some of them may be fixed already.',
      onReportDay,
      'Bugs reported earlier, even if they are still open.',
      filledFromBoth
    ],
    'bby-tester': [
      'Reported bugs that a tester found. A tester is a person who tries the app before everybody gets it.',
      onReportDay,
      'Bugs found by agents or by users.',
      olderBugs
    ],
    'bby-agent': [
      'Reported bugs that one of our agents found, while it was building or checking something else.',
      onReportDay,
      'Mistakes found in a ticket before its merge. They are under Quality.',
      olderBugs
    ],
    'bby-user': [
      'Reported bugs that a user found: a person who has the app from the store.',
      onReportDay,
      'Wishes and questions of users. Only bugs count.',
      olderBugs
    ],
    'bby-': ["Reported bugs where the ticket doesn't say who found them.", onReportDay, 'Bugs whose ticket names the finder.', olderBugs],
    bopen: [
      'Every bug ticket that isn\'t fixed on "main" at this moment, no matter when it was reported.',
      `${stateOf} For days in the past it is what was open at the end of the last chosen day. The first chosen day changes nothing.`,
      'Bugs whose fix has reached "main". If you filter by agent or version, only their bugs count.',
      filledFromBoth,
      'A bug reported in November and not fixed yet counts here, even if you look at the last 7 days only.'
    ],
    dm: [
      'How long tickets took from the day somebody asked for them until they were merged into the branch of their release. Nights and weekends count too.',
      'The day of the merge. The ticket then counts with its whole time, also the part before the chosen days.',
      "Tickets that aren't merged yet.",
      wholeDays,
      'Asked for on January 3 at noon and merged on January 9 at noon makes 6 days.'
    ],
    dl: [
      'How long tickets took from the day somebody asked for them until they were live. A ticket that only changed the server is live with the server, every other one with the version in the stores. Nights and weekends count too.',
      'The day it went live. The ticket then counts with its whole time, also the part before the chosen days.',
      "What isn't live yet, even if it is merged.",
      wholeDays
    ],
    'dm-mid': [
      'Sort the tickets by time: this is the one in the middle. Half of them took this long or less.',
      'The day of the merge.',
      "It isn't the average, so one very slow ticket hardly changes it.",
      filledFromBoth,
      'With 5 tickets of 1, 2, 3, 8 and 30 days, half are done within 3 days.'
    ],
    'dm-max': [
      'The last ticket of the list below: the one that took the longest.',
      'The day of the merge.',
      "Tickets that aren't merged yet. One of them may be waiting longer.",
      filledFromBoth
    ],
    'dl-mid': [
      'Sort the tickets by time: this is the one in the middle. Half of them were live within this time.',
      'The day it went live.',
      "It isn't the average, so one very slow ticket hardly changes it.",
      filledFromBoth
    ],
    'dl-max': [
      'The last ticket of the list below: the one that took the longest until it was live.',
      'The day it went live.',
      "What isn't live yet. Some of it may be waiting longer.",
      filledFromBoth
    ],
    rel: [
      'Everything that went out: a new version in the stores, a change on the server, or both. Beside each one stands how many tickets went live with it.',
      'The day it went live. With both, the later day counts.',
      'Test versions that only testers get.',
      filledFromBoth
    ],
    vd: [
      'How many days each version took, from the first work on it to its last release.',
      'All days of the version, also those outside the chosen days.',
      'How long agents really worked. That is under Agentic time.',
      'For versions begun before the recording, the first day comes from their commits and can be too late, because few commits named their ticket.'
    ],
    s2: ['New lines that reached the main branch, "main".', onCommitDay, 'Documents, plans and deleted lines. They stand below, counted apart.', filledFromGit],
    'ln-impl': ['Lines of the app and the server themselves: what runs on phones and on our server.', onCommitDay, 'Lines of tests.', filledFromGit],
    'ln-pen': [
      "Lines of tests that check if somebody could misuse the new part. Before there were security reviews, an agent attacked it on purpose with small programs of its own, and their lines count here too.",
      onCommitDay,
      'The repairs after a security review. They are lines of the implementation.',
      filledFromGit
    ],
    'ln-e2e': [
      'Lines of e2e tests. e2e means end to end: the test uses the app like a person, it opens, taps, types and looks.',
      onCommitDay,
      'Unit tests.',
      filledFromGit
    ],
    'ln-unit': ['Lines of unit tests. A unit test checks one small piece of the code by itself.', onCommitDay, 'e2e tests.', filledFromGit],
    'ln-docs': ['Lines in documents and plans.', onCommitDay, 'They are not part of the lines of code above.', filledFromGit],
    'ln-del': [
      'Lines that were taken out of the code.',
      onCommitDay,
      'They are not subtracted from the lines of code above.',
      filledFromGit,
      'A line that is changed counts as one deleted and one new line.'
    ],
    'ln-none': [
      "Lines whose commit doesn't name a ticket, so nobody can say which version they belong to.",
      onCommitDay,
      "Documents, plans and deleted lines of these commits. They aren't shown with a version chosen.",
      filledFromGit
    ],
    s3: [
      'Tokens are the small pieces of text a model reads and writes. A short word is one token, a long one is several. Here are all tokens agents used on tickets.',
      onStepDay,
      'Tokens used outside of tickets, for example for talking in Slack.',
      recordedFrom('tokens')
    ],
    'tk-plan': [
      'Tokens for writing the plan: what will be built, and how.',
      onStepDay,
      'The other steps, and tokens used outside of tickets.',
      recordedFrom('tokens')
    ],
    'tk-code': [
      'Tokens for writing the code, and for the repairs after a "no" from the expert.',
      onStepDay,
      'The other steps, and tokens used outside of tickets.',
      recordedFrom('tokens')
    ],
    'tk-review': [
      "Tokens the expert used to read plans and code. The expert is a second agent that didn't write them.",
      onStepDay,
      'The other steps, and tokens used outside of tickets.',
      recordedFrom('tokens')
    ],
    'tk-tests': [
      'Tokens for writing tests and for the security review. Before there were security reviews, an agent attacked the new part on purpose, and that counts here too.',
      onStepDay,
      'The other steps, and tokens used outside of tickets.',
      recordedFrom('tokens')
    ],
    'tk-n': ['What the model read for the first time, and everything it wrote.', onStepDay, readBefore, recordedFrom('tokens')],
    'tk-c': [
      'Text the model had read before and got again from a store, the cache. At every step it reads the whole work so far again, so this is by far the bigger part.',
      onStepDay,
      'Text it saw for the first time.',
      recordedFrom('tokens')
    ],
    'tk-b': ['New and read again from the cache, added up.', onStepDay, 'Tokens used outside of tickets.', recordedFrom('tokens')],
    'tk-all': ['All tokens agents used on tickets, all lines above added up.', onStepDay, 'Tokens used outside of tickets.', recordedFrom('tokens')],
    tkt: [
      'All tokens used on the tasks finished in the chosen days, divided by the number of these tasks.',
      'The day the task was merged. The whole work on it counts, also the part before the chosen days.',
      'Bugs, and tasks begun before the recording, because their first steps were not recorded.',
      recordedFrom('tokens')
    ],
    hours: [
      ['What it counts', 'All hours in the chosen days: agents working, tests running, and waiting. Work and tests without a ticket are in it, as in the sections below.'],
      [
        'Longer than the clock',
        "Every agent and every run counts by itself, so two at the same time for one hour make two hours. In a ticket's history a minute counts once."
      ],
      ['The share', 'What part it is of its own group: of the work, of the tests running, or of the waiting.'],
      ['For which days', 'The day of the work and of the waiting for an answer. A test run counts on the day it began, with its waiting.'],
      ["What isn't in it", 'The session of a lead agent itself: only the agents it starts are counted. And hours in which nothing went on.'],
      ['Recorded since', `Work: ${lowerFirst(sinceWorkingTimes)} Tests: ${lowerFirst(sinceTestRuns)} Questions: ${lowerFirst(sinceQuestions)}`]
    ],
    'hours-wait': [
      ['What it counts', 'Tests waiting for a free place to run, agents waiting for an answer from a person, and agents waiting for another agent.'],
      ['The tests', 'Few runs fit on the machine at once. A run in the queue counts as long as it stands there, also when nobody waits for it any more.'],
      ["What isn't in it", 'Waiting for a review. In a review an agent works, so it is under "Working".'],
      ['Recorded since', `Tests: ${lowerFirst(sinceTestRuns)} Questions: ${lowerFirst(sinceQuestions)}`]
    ],
    s4: [
      'The hours agents worked on tickets, added up over all agents.',
      onWorkDay,
      'Waiting for a person, for another agent, or in the queue for a test. The session of a lead agent itself: only the agents it starts are counted. On the ticket in Notion the hours are larger, because the waiting is in them there.',
      sinceWorkingTimes,
      'Two agents that work at the same time for one hour make two hours.'
    ],
    'at-planning': [
      'Reading what is asked for, and writing the plan: what will be built, and how.',
      onWorkDay,
      'Waiting until the plan is accepted.',
      sinceWorkingTimes
    ],
    'at-implementation': [
      'Writing the code of the task or of the fix.',
      onWorkDay,
      'Repairs after a "no", and writing tests. They have their own lines.',
      sinceWorkingTimes
    ],
    'at-review': [
      "The expert reads the plan or the code and says yes or no. The expert is a second agent that didn't write it.",
      onWorkDay,
      'The repairs that follow a "no".',
      sinceWorkingTimes
    ],
    'at-repairs': [
      'When the expert says no, the agent corrects the plan or the code and hands it in again. This is the time for these corrections.',
      onWorkDay,
      'The first version of the plan and the code.',
      sinceWorkingTimes
    ],
    'at-attack': [
      'An agent checks if somebody could misuse the new part, before it goes out. Before there were security reviews, an agent attacked it on purpose, and that counts here too.',
      onWorkDay,
      'Repairs of what the security review found.',
      sinceWorkingTimes
    ],
    'at-writing tests': ['Writing the tests that check the new part from now on.', onWorkDay, 'Running the tests. That is under Tests.', sinceWorkingTimes],
    'at-not recorded': [
      'Hours of work where nobody wrote down which step it was: the agent saved none, or it was already going on when the recording began.',
      onWorkDay,
      'Hours whose step is known. They are in the lines above.',
      sinceWorkingTimes
    ],
    ag: [
      'How many agents worked in the same minute. Every agent counts, helpers too.',
      'Every minute of the chosen days in which at least one agent worked.',
      'Minutes in which nobody worked. The version and ticket filters count here too.',
      sinceWorkingTimes
    ],
    'ag-avg': [
      'For every minute, count the agents that worked. This is the average over these minutes.',
      'Every minute with work in the chosen days.',
      'Minutes in which nobody worked.',
      sinceWorkingTimes
    ],
    'ag-max': ['The most agents that worked in the same minute.', 'Every minute of the chosen days.', 'Agents that only waited then.', sinceWorkingTimes],
    s5: [
      'Test runs of the agents, also those of work without a ticket: how long they waited in the queue, and how long they ran. ' + everyTestCounts,
      onTestDay,
      'Writing the tests. That is under Agentic time. And some earlier runs of work that belongs to no ticket on purpose, because they were not saved.',
      sinceTestRuns
    ],
    'ts-w': [
      'The time from the moment a run was asked for until it began. Few runs fit on the machine at once, so the others stand in a queue. ' + everyTestCounts,
      onTestDay,
      'The run itself.',
      sinceTestRuns
    ],
    'ts-r': ['The time from the beginning of a run to its end.', onTestDay, 'The waiting before it.', sinceTestRuns],
    'ts-e2e': [
      'e2e means end to end: the test uses the app like a person, it opens, taps, types and looks.',
      onTestDay,
      'The same tests on real phones. They have their own line.',
      sinceTestRuns
    ],
    'ts-unit': ['Unit tests check one small piece of the code by itself. They are quick, so there are many of them.', onTestDay, 'e2e tests.', sinceTestRuns],
    'ts-phones': ['The e2e tests on an iPhone and an Android phone.', onTestDay, 'What testers try by hand.', sinceTestRuns],
    'ts-attacks': [
      'Runs of the tests that check if somebody could misuse the new part. Before there were security reviews, an agent attacked it on purpose with small programs of its own, and their runs count here too.',
      onTestDay,
      'Writing these tests. That is under Agentic time.',
      sinceTestRuns
    ],
    'ts-other': [
      'Quick checks that stand in the same queue: whether the parts of the code fit together, its style, and tests with a mistake planted on purpose.',
      onTestDay,
      'The four kinds above.',
      sinceTestRuns
    ],
    'ts-all': ['All five kinds of test runs added up.', onTestDay, 'Writing the tests. That is under Agentic time.', sinceTestRuns],
    green: [
      'Of all test runs that ran for the first time, how many were green. Green means every test in it passed.',
      onTestDay,
      'Repeated runs. Tests with a mistake planted on purpose: they are meant to be red.',
      sinceTestResults
    ],
    rep: [
      'Runs that were started again because the one before was not green.',
      'The day the repeated run began.',
      'First runs. Tests with a mistake planted on purpose: they are meant to be red.',
      sinceTestResults
    ],
    s6: [
      'How long agents waited for an answer from a person. Added up over all tickets.',
      onWaitingDays,
      "Waiting for another agent. It has its own line below. And the hours on the ticket in Notion can be smaller: questions from the agents' own lists aren't in them.",
      sinceQuestions + " Questions from the agents' own lists are right to the hour.",
      'Two questions that are open at the same time for one hour count two hours.'
    ],
    'bl-w': [
      'Only the part of the waiting that falls into the working hours of the person who was asked.',
      onWaitingDays,
      'Nights, weekends and the hours before and after work.',
      sinceQuestions
    ],
    'bl-a': [
      'The whole time from the question to the answer, day and night.',
      onWaitingDays,
      'Nothing is taken out, also not nights and weekends.',
      sinceQuestions
    ],
    'bl-all': [
      'The waiting for all people, added up over all tickets.',
      onWaitingDays,
      'Waiting for another agent.',
      sinceQuestions,
      'Two questions that are open at the same time for one hour count two hours.'
    ],
    oldest: [
      'The question that has waited the longest and still has no answer.',
      `${stateOf} The first chosen day changes nothing.`,
      'Questions that have an answer by then.',
      sinceQuestions
    ],
    agw: [
      'How long agents waited for another agent, for example for its part of the work.',
      'The days of the waiting.',
      'Waiting for a person. That is counted above.',
      sinceQuestions
    ],
    s7: [
      'How often work was right the first time, and what was found before and after the merge.',
      'Each line has its own rule, behind its own (i).',
      'Test runs. They are under Tests.',
      `Reviews and mistakes before the merge: ${lowerFirst(sinceFindings)} Bugs after the merge: the days before were filled in from Notion.`
    ],
    'q-all': [
      `Of all plans and code the expert said yes to, how many got the yes at the first review. The expert is a second agent that didn't write them. ${HANDOVER}`,
      onYesDay,
      'What has no yes yet.',
      sinceSteps
    ],
    'q-plan': ['The same for plans only. A plan says what will be built, and how.', onYesDay, 'Code. And bugs without a plan.', sinceSteps],
    'q-code': ['The same for code only.', onYesDay, 'Plans.', sinceSteps],
    'q-r': [
      `How many reviews it took until the expert said yes, on average. 1.0 would mean: always at the first review. ${HANDOVER}`,
      onYesDay,
      'What has no yes yet.',
      sinceSteps
    ],
    'q-rp': ['The same for plans only.', onYesDay, 'Code.', sinceSteps],
    'q-rc': ['The same for code only.', onYesDay, 'Plans.', sinceSteps],
    mis: [
      'Mistakes in a ticket that were found before its merge, so nobody outside saw them. By tests, it is every test run that was red first and green later.',
      onFindingDay,
      'Bugs found after the merge. They are the next line.',
      sinceFindings
    ],
    'mis-expert': [
      "Mistakes the expert found while reading the plan or the code. The expert is a second agent that didn't write it.",
      onFindingDay,
      'What the security review and the tests found.',
      sinceFindings
    ],
    'mis-attack': [
      'Mistakes found by the security review. Before there were security reviews, an agent tried on purpose to break the new part, and what it found counts here too.',
      onFindingDay,
      'What the expert and the tests found.',
      sinceFindings
    ],
    'mis-tests': [
      'Test runs that were red first and green later in the same work. A new test counts too, though it has to be red once before the repair.',
      'The day of the red run.',
      'Tests with a mistake planted on purpose. And the reason a test was red, nobody writes it down.',
      sinceTestResults
    ],
    aft: [
      'Bug tickets reported by a tester or a user.',
      onReportDay,
      "What is found before the merge: it belongs to its ticket and stands one line above. And bugs whose ticket doesn't say who found them.",
      filledFromBoth
    ],
    'aft-tester': [
      'Bugs found after the merge by a tester, a person who tries the app before everybody gets it.',
      onReportDay,
      'Bugs a user found.',
      olderBugs
    ],
    'aft-user': ['Bugs found after the merge by a user, a person who has the app from the store.', onReportDay, 'Bugs a tester found.', olderBugs],
    s8: [
      'How often agents had to move to another account, and the time they lost with it.',
      'The day of the switch.',
      'The version and ticket filters change nothing here, because a switch belongs to an agent and not to a ticket.',
      `${filledIn('their log')} The time standing still has its own days, behind its own (i).`
    ],
    sw: [
      'Every agent works with an account that can do a certain amount of work. When it is used up, the agent moves to another one. That is one switch.',
      'The day of the switch.',
      'Nothing: switches made in time, before the account was used up, count too.',
      filledIn('the log of the switches')
    ],
    stl: [
      'The time from the moment an account was used up until the agent worked again.',
      'The day the account was used up.',
      'Switches made in time. They cost no time.',
      logsSaid()
    ],
    cmp: [
      SPAN.cmpAll
        ? `The words "more" and "fewer" beside the numbers, and the gray line under them, compare the chosen days with the ${SPAN.n === 1 ? 'day' : SPAN.n + ' days'} right before them.`
        : 'Beside the numbers it would say "more" or "fewer" than in the days before.',
      SPAN.cmpAll
        ? `${dateRange(SPAN.pre.a, SPAN.pre.b)}, the same number of days.`
        : `The days before would begin before ${shortDateAndYear(FIRST)}, and there is no data.`,
      'Lines that were not recorded in the days before. They show no "more" or "fewer". "Better" and "worse" are written only where it is clear which one is better.',
      `Tasks, bugs, lines, releases and switches: the past is filled in. Time standing still: a different day for every agent. Everything else: ${lowerFirst(recordedFrom('steps'))}`
    ]
  });
}
const infoOf = k => (k.startsWith('p~') ? infoOf(k.slice(2)) : DRAWN_INFO[k] || FIXED_INFO[k]);
const infoButton = (key, name) =>
  infoOf(key)
    ? html`<button type="button" class="ib" data-i="${key}" aria-expanded="${String(CONTROLS.info.has(key))}" aria-controls="i-${key}" aria-label="What does &quot;${name}&quot; mean?"><span aria-hidden="true">i</span></button>`
    : NOTHING;
const termAndText = (h, t) => html`<div><dt>${h}</dt><dd>${t}</dd></div>`;
/* comparedWith: that sentence. more: further pairs */
const explanationParts = (key, comparedWith, more = []) => {
  const info = infoOf(key);
  if (Array.isArray(info[0])) return info.map(([h, t]) => termAndText(h, t));
  const parts = ['What it counts', 'For which days', "What isn't in it", 'Recorded since', 'Example'].map((h, i) =>
    info[i] ? termAndText(h, info[i]) : NOTHING
  );
  if (comparedWith) parts.splice(2, 0, termAndText('Compared with', comparedWith));
  return [...parts, ...more.map(([h, t]) => termAndText(h, t))];
};
const explanation = (k, vs, more) =>
  infoOf(k) ? html`<div class="ex" id="i-${k}" ${CONTROLS.info.has(k) ? NOTHING : html`hidden`}><dl>${explanationParts(k, vs, more)}</dl></div>` : NOTHING;

/* ---------- 4. area charts: one colour = one part, small and big from the same numbers ---------- */
/* the same thing has the same colour in every section. Neighbours in a stack were checked with a palette validator, light and dark */
const COLORS = {
    planning: 1,
    implementation: 2,
    review: 3,
    repairs: 8,
    attack: 7,
    'writing tests': 4,
    'not recorded': 0,
    plan: 1,
    code: 2,
    tests: 4,
    e2e: 4,
    unit: 5,
    phones: 6,
    attacks: 7,
    other: 8,
    expert: 3,
    'penetration testing': 7,
    'e2e tests': 4,
    'unit tests': 5,
    tester: 1,
    agent: 5,
    user: 6,
    '': 0,
    fixed: 7
  },
  CHARTS = {},
  colorOf = color => (typeof color === 'number' ? '--c' + color : color); // or the name of one, as the history has them
const colorInLine = (list, item) => {
  const place = list.indexOf(item);
  return place < 0 ? 0 : (place % 8) + 1;
};
const EVEN_STEPS = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10],
  EVEN_MINUTES = [
    1, 2, 5, 10, 15, 20, 30, 60, 90, 120, 180, 240, 300, 360, 480, 600, 720, 900, 1200, 1440, 1800, 2400, 3000, 3600, 4800, 6000, 9000, 12000, 18000, 24000,
    36000, 60000
  ];
function evenStep(highest, unit) {
  const half = highest / 2;
  if (unit === 'hours') return EVEN_MINUTES.find(m => m >= half) || half;
  const power = 10 ** Math.floor(Math.log10(half || 1));
  for (const f of EVEN_STEPS) {
    const step = f * power;
    if (step >= half - 1e-9 && (unit === 'tokens' || (step >= 1 && Number.isInteger(step)))) return step;
  }
  return Math.max(1, Math.ceil(half));
}
/* options: title, unit, word (for counts), tot (the number the page shows), parts [{name, c: color, e: entry}]. Points before i0 and after i1 were not recorded */
function makeChart(id, options) {
  const total = options.tot,
    firstPoint = total.bars.findIndex(v => v != null),
    lastPoint = total.bars.findLastIndex(v => v != null);
  if (total.nr || firstPoint < 0 || !total.bars.some(v => v > 0)) {
    delete CHARTS[id];
    return;
  }
  const values = options.parts.map(p => p.e.bars.map(v => v || 0)),
    notRecorded = options.parts.map(p => p.e.bars.map(v => v == null)), // drawn as nothing, and the numbers of the point say so
    totals = total.bars.map(v => v || 0),
    points = SPAN.bins.map(b => ({a: Math.max(b.a, total.first ?? b.a), b: b.b}));
  CHARTS[id] = {
    ...options,
    B: points,
    i0: firstPoint,
    i1: lastPoint,
    vals: values,
    gone: notRecorded,
    tots: totals,
    mx: Math.max(...totals),
    flat: SPAN.n < 3 || lastPoint - firstPoint < 2,
    cut: total.first != null && total.first > VIEW.a
  };
}
const stackedAreas = (chart, highest) => {
  const count = chart.B.length,
    xAt = i => +((i / (count - 1)) * 100).toFixed(2),
    yAt = v => +(100 - (v / highest) * 100).toFixed(2),
    heights = chart.B.map(() => 0),
    areas = [];
  for (let part = chart.parts.length - 1; part >= 0; part--) {
    const below = [...heights];
    for (let i = 0; i < count; i++) heights[i] += chart.vals[part][i];
    const topEdge = [],
      bottomEdge = [];
    for (let i = chart.i0; i <= chart.i1; i++) {
      topEdge.push(xAt(i) + ' ' + yAt(heights[i]));
      bottomEdge.unshift(xAt(i) + ' ' + yAt(below[i]));
    }
    areas.push([
      html`<path class="ar" data-q="${part}" style="fill:var(${colorOf(chart.parts[part].c)})" d="M${topEdge.join('L')}L${bottomEdge.join('L')}Z"/>`,
      html`<path class="ed" d="M${topEdge.join('L')}"/>`
    ]);
  }
  return [...areas.map(o => o[0]), ...areas.slice(0, -1).map(o => o[1])];
};
const weekPoints = () => SPAN.week;
const chartSpoken = chart =>
  `${chart.title}, ${dateRange(chart.B[chart.i0].a, chart.B[chart.i1].b)}: ${chart.parts.map(p => p.name + ' ' + entryText(p.e)).join(', ')}${chart.parts.length > 1 ? ', together ' + entryText(chart.tot) : ''}. Left and right arrow keys choose the ${weekPoints() ? 'week' : 'day'}, up and down the part.`;
function chartPlot(id, size, highest, inside = NOTHING) {
  const chart = CHARTS[id];
  if (chart.flat)
    return html`<div class="ch ${size} flat" data-ch="${id}" tabindex="0" role="group" aria-label="${chartSpoken(chart)}">${chart.parts.map((p, i) => (p.e.raw > 0 ? html`<i class="sg" data-q="${i}" style="flex:${p.e.raw} 1 0;background:var(${colorOf(p.c)})"></i>` : NOTHING))}</div>`;
  /* the line stands on the true day, also when a point is a week */
  const firstDay = SPAN.bins[0].b,
    recordedLeft = chart.cut ? Math.max(0, +(((chart.tot.first - firstDay) / (VIEW.b - firstDay)) * 100).toFixed(2)) : 0;
  return html`<div class="ch ${size}" data-ch="${id}" tabindex="0" role="group" aria-label="${chartSpoken(chart)}">${inside}<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${stackedAreas(chart, highest)}</svg>${chart.cut ? html`<i class="rl" style="left:${recordedLeft}%"></i>${size === 'bg' && recordedLeft >= 45 ? html`<span class="rt" style="right:${100 - recordedLeft}%">recorded since ${shortDate(chart.tot.first)}</span>` : NOTHING}` : NOTHING}<i class="cu" hidden></i></div>`;
}
const smallChart = (id, caption) =>
  CHARTS[id]
    ? html`<div class="spk">${chartPlot(id, 'sm', CHARTS[id].mx * 1.04)}${caption ? html`<span class="cap">${caption}</span>` : NOTHING}</div>`
    : NOTHING;
function bigChart(id) {
  const chart = CHARTS[id];
  if (!chart) return null;
  const step = evenStep(chart.mx, chart.unit),
    top = step * 2,
    heightLabel = value =>
      chart.unit === 'hours'
        ? value === 0
          ? '0'
          : minutesText(value)
        : chart.unit === 'tokens'
          ? value === 0
            ? '0'
            : value >= 1e9
              ? +(value / 1e9).toFixed(2) + ' B'
              : +(value / 1e6).toFixed(2) + ' M'
          : withCommas(value) + (value === top ? ' ' + chart.word : '');
  /* dates in even steps, counted back from the last day */
  const count = chart.B.length;
  let spacing = Math.max(1, Math.floor((count - 1) / 4));
  if ((count - 1) / spacing >= 6) spacing++;
  const labelled = [];
  for (let i = count - 1; i >= 0; i -= spacing) labelled.unshift(i);
  const legend = html`<ul class="lg">${chart.parts.map((p, i) => html`<li data-lg="${id}" data-q="${i}"><i style="background:var(${colorOf(p.c)})"></i>${p.name} <b>${entryText(p.e)}</b></li>`)}</ul>`;
  const what =
    (chart.cut && (chart.flat || (chart.tot.first - SPAN.bins[0].b) / (VIEW.b - SPAN.bins[0].b) < 0.45)
      ? `Recorded since ${shortDate(chart.tot.first)}. `
      : '') +
    (chart.flat
      ? (chart.i1 === chart.i0
          ? 'One ' + (weekPoints() ? 'week' : 'day')
          : chart.i1 - chart.i0 === 1
            ? 'Two ' + (weekPoints() ? 'weeks' : 'days')
            : 'The chosen days') + ' in one bar'
      : `Each point is a ${weekPoints() ? 'week, dated by its last day' : 'day'}`);
  DRAWN_INFO['ch-' + id] = chartInfo(id, chart);
  const grid = html`<i class="gl" style="top:0"></i><i class="gl" style="top:50%"></i><i class="gl b" style="top:100%"></i>`;
  return html`<figure class="fig${chart.flat ? ' isflat' : ''}"><figcaption><span class="ft"><h3>${chart.title}</h3>${infoButton('ch-' + id, chart.title)}</span><span>${what}</span></figcaption>${explanation('ch-' + id)}<div class="area">${chart.flat ? NOTHING : [top, step, 0].map((v, i) => html`<span class="yl" style="top:${i * 50}%">${heightLabel(v)}</span>`)}${chartPlot(id, 'bg', top, grid)}</div>${chart.flat ? NOTHING : html`<div class="xs">${labelled.map((i, j) => html`<span class="${i === 0 ? 'f' : i === count - 1 ? 'l' : ''}${(labelled.length - 1 - j) % 2 ? ' o' : ''}" style="left:${(i / (count - 1)) * 100}%">${shortDate(SPAN.bins[i].b)}</span>`)}</div>`}${legend}</figure>`;
}
/* the (i) of a chart: height, colors, what isn't in it */
const chartWords = id =>
  ({
    'c-tasks': ['How many tasks were merged.', 'Every color is a version.', 'Bugs. They have their own two charts.'],
    'c-new': [
      'How many bugs were reported.',
      DATA.start.bug_finders ? 'Every color says who found the bug.' : 'There is only one color: all bugs that were reported.',
      'Mistakes found in a ticket before its merge. They are under Quality.'
    ],
    'c-fix': [
      'How many bugs were fixed, that means their fix reached "main".',
      'There is only one color: all bugs that were fixed.',
      'Tasks. They have their own chart.'
    ],
    'c-lines': [
      'How many new lines reached "main", on the day of their commit.',
      'Every color is a kind of code.',
      'Documents, plans and deleted lines. They stand below, counted apart.'
    ],
    'c-tok': [
      'How many tokens agents used, new ones and those read again from the cache together.',
      {step: 'Every color is a step of the work.', agent: 'Every color is an agent.', model: 'Every color is a model.'}[CONTROLS.by],
      'Tokens used outside of tickets.'
    ],
    'c-hours': [
      'All hours of agents working, tests running and waiting, added up. Every agent and every run counts by itself.',
      "Every color is what the time went into, in the colors of a ticket's history. Building is all work but the two kinds of review, the expert's and the security review, and Reviewing is those two. Other checks running holds the tests on phones and the security tests too, so it can be more than the line \"Other checks\" below. Waiting for a free place to test holds all kinds of tests.",
      'Hours in which nothing went on.'
    ],
    'c-time': [
      'How many hours agents worked, added up over all agents.',
      'Every color is a step of the work.',
      'Waiting for a person, for another agent or in the queue, and tests that run by themselves.'
    ],
    'c-wait': [
      'How long test runs waited in the queue, all runs added up.',
      'Every color is a kind of test.',
      'The runs themselves. They have their own chart.'
    ],
    'c-run': ['How long tests ran, all runs added up.', 'Every color is a kind of test.', 'The waiting in the queue before a run. It has its own chart.'],
    'c-bl': [
      'How long agents waited for an answer from a person, day and night, all tickets added up.',
      'Every color is a person.',
      'Waiting for another agent.'
    ],
    'c-mis': [
      'How many mistakes were found in tickets before their merge.',
      'Every color says who or what found them.',
      'Bugs found after the merge. They have their own chart.'
    ],
    'c-aft': [
      'How many bugs a tester or a user reported after the merge.',
      'Every color says who found the bug.',
      "Bugs whose ticket doesn't say who found them."
    ],
    'c-sw': ['How often agents moved to another account.', 'Every color is an agent.', 'The time they stood still because of it.']
  })[id];
const chartInfo = (id, chart) => {
  const [height, colors, missing] = chartWords(id),
    weeks = weekPoints();
  return [
    [chart.flat ? 'What the length shows' : 'What the height shows', height],
    [
      'What the colors are',
      colors +
        (chart.parts.length > 1 ? ` The colored parts ${chart.flat ? 'stand beside' : 'lie on top of'} each other and add up to everything together.` : '')
    ],
    [
      chart.flat ? 'What the bar stands for' : 'What one point stands for',
      chart.flat
        ? 'All the chosen days in one bar. With fewer than 3 ' + (weeks ? 'weeks' : 'days') + ' there is no line to draw.'
        : weeks
          ? 'One week, dated by its last day. With fewer than 60 days, a point is one day.'
          : 'One day. From 60 days on, a point is a week.'
    ],
    ["What isn't in it", missing + (chart.cut ? ` And the days before ${shortDate(chart.tot.first)}: they were not recorded.` : '')]
  ];
};
const figures = (...ids) => {
  const drawn = ids.map(bigChart).filter(Boolean);
  return drawn.length ? html`<div class="figs${drawn.length > 1 ? ' two' : ''}">${drawn}</div>` : NOTHING;
};

/* the numbers of one point; the parts are handed out so that they add up to the total */
function pointNumbers(chart, index) {
  if (chart.flat) return {t: dateRange(chart.B[chart.i0].a, chart.B[chart.i1].b), ps: chart.parts.map(p => entryText(p.e)), tot: entryText(chart.tot)};
  const unit = UNITS[chart.unit],
    raw = chart.tots[index],
    step = unit.pq(unit.q(raw)),
    steps = Math.round(raw / step),
    partSteps = sharedOut(
      chart.vals.map(v => v[index]),
      steps
    ),
    outside = index < chart.i0 || index > chart.i1,
    dates = outside ? SPAN.bins[index] : chart.B[index],
    dayCount = dates.b - dates.a + 1,
    stepsText = (k, r) => (k === 0 ? (r > 0 ? (chart.unit === 'hours' ? 'under 1 min' : 'under ' + unit.f(1, step)) : '0') : unit.f(k, step));
  return {
    t: dateRange(dates.a, dates.b) + (weekPoints() && dayCount < 7 ? `, only ${dayCount} ${plural(dayCount, 'day')}` : ''),
    ps: partSteps.map((k, p) => (chart.gone[p][index] ? 'not recorded' : stepsText(k, chart.vals[p][index]))),
    tot: stepsText(steps, raw),
    off: !outside ? '' : index < chart.i0 && chart.tot.first != null ? `not recorded, only since ${shortDate(chart.tot.first)}` : 'not recorded'
  };
}
let TOUCHED_CHART = null; /* the chart under the pointer: {el, id, i: its point, p: its part} */
let LEGEND_LIT = 0; /* a word under a chart is under the pointer */
function hideTip() {
  if (!TOUCHED_CHART) return;
  const element = TOUCHED_CHART.el;
  TOUCHED_CHART = null;
  element.classList.remove('hv');
  find('#tip').hidden = true;
  const cursor = find('.cu', element);
  if (cursor) cursor.hidden = true;
}
function lightPart(id, part) {
  findAll('.dim').forEach(x => x.classList.remove('dim'));
  findAll('.lit').forEach(x => x.classList.remove('lit'));
  if (part == null) return;
  findAll(`[data-ch="${id}"]`).forEach(element => {
    element.classList.add('dim');
    findAll(`[data-q="${part}"]`, element).forEach(x => x.classList.add('lit'));
  });
  findAll(`[data-lg="${id}"][data-q="${part}"]`).forEach(x => x.classList.add('lit'));
}
function showTip(element, index, part, pointerX, say) {
  const id = element.dataset.ch,
    chart = CHARTS[id];
  if (!chart) return;
  const numbers = pointNumbers(chart, index),
    tip = find('#tip'),
    box = element.getBoundingClientRect(),
    count = chart.B.length;
  if (TOUCHED_CHART && TOUCHED_CHART.el !== element) {
    TOUCHED_CHART.el.classList.remove('hv');
    const cursorBefore = find('.cu', TOUCHED_CHART.el);
    if (cursorBefore) cursorBefore.hidden = true;
  }
  TOUCHED_CHART = {el: element, id, i: index, p: part};
  lightPart(id, part);
  element.classList.add('hv');
  const pointX = chart.flat ? (pointerX ?? box.left + box.width / 2) : box.left + (index / (count - 1)) * box.width,
    cursor = find('.cu', element);
  if (cursor) {
    cursor.hidden = false;
    cursor.style.left = (index / (count - 1)) * 100 + '%';
  }
  put(
    tip,
    html`<p>${numbers.t}</p>${numbers.off ? html`<div class="t0">${numbers.off}</div>` : html`<table>${chart.parts.map((q, k) => html`<tr class="${k === part ? 'on' : ''}"><td><i style="background:var(${colorOf(q.c)})"></i>${q.name}</td><td>${numbers.ps[k]}</td></tr>`)}${chart.parts.length > 1 ? html`<tr class="tt"><td>Together</td><td>${numbers.tot}</td></tr>` : NOTHING}</table>`}`
  );
  tip.hidden = false;
  const width = tip.offsetWidth,
    height = tip.offsetHeight,
    barBottom = find('.top .bar').getBoundingClientRect().bottom;
  /* inside the column of the list; beside the pointer if there is room on one side, otherwise above or below the chart */
  const column = find('main').getBoundingClientRect(),
    leftEdge = column.left + 16,
    rightEdge = column.right - 16,
    fitsRight = pointX + 14 + width <= rightEdge,
    fitsLeft = pointX - 14 - width >= leftEdge,
    beside = box.height > 100 && (fitsRight || fitsLeft);
  const tipLeft = fitsRight ? pointX + 14 : fitsLeft ? pointX - 14 - width : Math.max(leftEdge, Math.min(rightEdge - width, pointX - width / 2));
  let tipTop = beside ? box.top + 8 : box.top - height - 10;
  if (!beside && tipTop < (innerWidth < 620 ? 8 : barBottom)) tipTop = box.bottom + 10;
  tip.style.left = tipLeft + 'px';
  tip.style.top = Math.max(8, Math.min(innerHeight - height - 8, tipTop)) + 'px';
  if (say)
    find('#say').textContent =
      numbers.t +
      ': ' +
      (numbers.off ||
        (part != null ? chart.parts[part].name + ' ' + numbers.ps[part] + '. ' : '') +
          chart.parts.map((q, k) => q.name + ' ' + numbers.ps[k]).join(', ') +
          (chart.parts.length > 1 ? ', together ' + numbers.tot : ''));
}
/* which day, and which part, is under the pointer */
function pointUnder(element, event) {
  const chart = CHARTS[element.dataset.ch],
    box = element.getBoundingClientRect(),
    count = chart.B.length;
  if (chart.flat) {
    const bar = event.target.closest('[data-q]');
    return [chart.i0, bar ? +bar.dataset.q : null];
  }
  const position = Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)) * (count - 1),
    nearest = Math.round(position),
    before = Math.floor(position),
    share = position - before,
    after = Math.min(count - 1, before + 1);
  if (position < chart.i0 || position > chart.i1) return [nearest, null];
  const highest = element.classList.contains('bg') ? evenStep(chart.mx, chart.unit) * 2 : chart.mx * 1.04,
    pointerValue = (1 - (event.clientY - box.top) / box.height) * highest;
  let sum = 0;
  for (let part = chart.parts.length - 1; part >= 0; part--) {
    sum += chart.vals[part][before] * (1 - share) + chart.vals[part][after] * share;
    if (pointerValue <= sum && sum > 0 && chart.vals[part][before] + chart.vals[part][after] > 0) return [nearest, part];
  }
  return [nearest, null];
}
function onPointer(event) {
  if (event.target.closest?.('.zc')) return;
  const element = event.target.closest?.('.ch'),
    legend = event.target.closest?.('[data-lg]');
  if (element && CHARTS[element.dataset.ch]) {
    const [index, part] = pointUnder(element, event);
    showTip(element, index, part, event.clientX);
    return;
  }
  if (legend) {
    if (TOUCHED_CHART) hideTip();
    lightPart(legend.dataset.lg, +legend.dataset.q);
    LEGEND_LIT = 1;
    return;
  }
  if (event.type === 'pointermove' && event.pointerType === 'touch') return;
  if ((TOUCHED_CHART && !(document.activeElement === TOUCHED_CHART.el && TOUCHED_CHART.key)) || LEGEND_LIT) {
    hideTip();
    lightPart();
    LEGEND_LIT = 0;
  }
}
function chartKey(event) {
  const element = document.activeElement?.closest?.('.ch');
  if (!element) return false;
  const chart = CHARTS[element.dataset.ch];
  if (!chart) return false;
  const count = chart.B.length;
  if (event.key === 'Escape' && TOUCHED_CHART) {
    hideTip();
    lightPart();
    return true;
  }
  if (!/^(Arrow|Home$|End$)/.test(event.key)) return false;
  let index = TOUCHED_CHART && TOUCHED_CHART.el === element ? TOUCHED_CHART.i : chart.i1,
    part = TOUCHED_CHART && TOUCHED_CHART.el === element ? TOUCHED_CHART.p : null;
  if (!chart.flat) {
    if (event.key === 'ArrowLeft') index--;
    if (event.key === 'ArrowRight') index++;
    if (event.key === 'Home') index = chart.i0;
    if (event.key === 'End') index = count - 1;
  }
  index = Math.max(chart.i0, Math.min(chart.i1, index));
  const partCount = chart.parts.length;
  if (event.key === 'ArrowDown') part = part == null ? 0 : (part + 1) % partCount;
  if (event.key === 'ArrowUp') part = part == null ? partCount - 1 : (part + partCount - 1) % partCount;
  showTip(element, index, part, null, 1);
  TOUCHED_CHART.key = 1;
  return true;
}

/* ---------- 5. one zoom for every time chart: Machines and the history of a ticket ----------
   ZOOMS[group] = {lo, hi: the widest view in real hours, a, b: the view now, paint(), tip(element, time) -> {html, say, at | range}, step(direction, time)} */
const ZOOMS = {},
  ZOOM_SHORTEST = 1;
/* "Jan 12, 2:00 pm to 6:00 pm", from hours on the wall */
const timeRange = (from, to) => {
  from = Math.round(from * 60) / 60;
  to = Math.round(to * 60) / 60;
  const firstDay = dayOfHour(from + 1e-6),
    lastDay = dayOfHour(to - 1e-6),
    isMidnight = h => Math.abs(h / 24 - Math.round(h / 24)) < 1e-6,
    endText = isMidnight(to) ? 'midnight' : clockTime(to);
  if (isMidnight(from) && isMidnight(to)) return dateRange(firstDay, lastDay);
  if (isMidnight(from) && to >= wallHour(NUMBERS_END) - 1e-6 && lastDay > firstDay) return dateRange(firstDay, lastDay) + ', ' + clockTime(to);
  return firstDay === lastDay
    ? `${shortDate(firstDay)}, ${clockTime(from)} to ${endText}`
    : `${shortDate(firstDay)}, ${clockTime(from)} to ${shortDate(lastDay)}, ${endText}`;
};
const shortestView = z => Math.min(ZOOM_SHORTEST, z.hi - z.lo),
  longestView = z => Math.min(z.hi - z.lo, z.wmax || 1e9);
const isWidest = z => z.b - z.a >= longestView(z) - 1e-6,
  showsEverything = z => z.b - z.a >= z.hi - z.lo - 1e-6;
function setView(group, from, to) {
  const zoom = ZOOMS[group];
  if (!zoom) return;
  const width = Math.max(shortestView(zoom), Math.min(longestView(zoom), to - from));
  from = Math.max(zoom.lo, Math.min(zoom.hi - width, from));
  zoom.a = from;
  zoom.b = from + width;
  paintZoom(group);
}
function zoomBy(group, factor, around = 0.5) {
  const zoom = ZOOMS[group],
    width = zoom.b - zoom.a,
    time = zoom.a + around * width,
    newWidth = Math.max(shortestView(zoom), Math.min(longestView(zoom), width * factor));
  setView(group, time - around * newWidth, time - around * newWidth + newWidth);
}
function paintZoom(group) {
  const zoom = ZOOMS[group];
  zoom.paint();
  findAll(`[data-zt="${group}"]`).forEach(e => (e.textContent = timeRange(wallHour(zoom.a), wallHour(zoom.b))));
  findAll(`[data-zg="${group}"]`).forEach(b =>
    b.setAttribute('aria-disabled', String(b.dataset.do === 'in' ? zoom.b - zoom.a <= shortestView(zoom) + 1e-6 : isWidest(zoom)))
  );
}
const zoomButtons = group =>
  html`<span class="zb" role="group" aria-label="Zoom"><button type="button" data-zg="${group}" data-do="out" aria-label="Zoom out">−</button><button type="button" data-zg="${group}" data-do="in" aria-label="Zoom in">+</button><button type="button" data-zg="${group}" data-do="all" class="za">All days</button></span>`;
function zoomButtonPressed(button) {
  const group = button.dataset.zg,
    zoom = ZOOMS[group];
  hideZoomTip();
  if (button.dataset.do === 'all') setView(group, zoom.lo, zoom.hi);
  else zoomBy(group, button.dataset.do === 'in' ? 0.5 : 2);
}
/* labels of the time axis: quarter hours, hours or days, never closer than they are wide */
const TICK_STEPS = [0.25, 0.5, 1, 2, 3, 6, 12, 24, 48, 72, 96, 168, 336, 720, 1440, 2880];
function timeTicks(from, to, width) {
  const pixelsPerHour = width / (to - from),
    step = TICK_STEPS.find(s => s * pixelsPerHour >= (s >= 24 ? 54 : 64)) || TICK_STEPS.at(-1),
    ticks = [];
  for (let time = Math.ceil(wallHour(from) / step - 1e-6) * step; realHour(time) <= to + 1e-6; time += step) {
    const left = (realHour(time) - from) * pixelsPerHour,
      dayStarts = Math.abs(time / 24 - Math.round(time / 24)) < 1e-6;
    if (left >= 26 && left <= width - 26 && Math.abs(wallHour(realHour(time)) - time) < 1e-6)
      ticks.push({
        x: left,
        dy: dayStarts,
        l: step >= 24 || dayStarts ? shortDate(Math.round(time / 24)) : Number.isInteger(time) && step >= 1 ? hourName(time) : clockTime(time)
      });
  }
  return ticks;
}
const timeAxis = (a, b, W) => html`${timeTicks(a, b, W).map(k => html`<span class="${k.dy ? 'dy' : ''}" style="left:${k.x.toFixed(1)}px">${k.l}</span>`)}`;
/* the box with the numbers, and the mark in the chart */
let ZOOM_TIP = null; /* {el, t: its time, key: it was opened with a key} */
function hideZoomTip() {
  if (!ZOOM_TIP) return;
  const element = ZOOM_TIP.el;
  ZOOM_TIP = null;
  find('#tip').hidden = true;
  findAll('.zcu,.zmk', element).forEach(x => (x.hidden = true));
}
function showZoomTip(element, time, how = {}) {
  const group = element.dataset.z,
    zoom = ZOOMS[group];
  if (!zoom) return;
  time = Math.max(zoom.a, Math.min(zoom.b - 1e-6, time));
  const numbers = zoom.tip(element, time);
  if (!numbers) {
    hideZoomTip();
    return;
  }
  if (ZOOM_TIP && ZOOM_TIP.el !== element) hideZoomTip();
  if (TOUCHED_CHART) hideTip();
  ZOOM_TIP = {el: element, t: time, key: how.key};
  const box = element.getBoundingClientRect(),
    chartWidth = box.width,
    pixelsPerHour = chartWidth / (zoom.b - zoom.a),
    cursor = find('.zcu', element),
    mark = find('.zmk', element),
    middle = numbers.range
      ? ((Math.max(numbers.range[0], zoom.a) + Math.min(numbers.range[1], zoom.b)) / 2 - zoom.a) * pixelsPerHour
      : (numbers.at - zoom.a) * pixelsPerHour;
  if (cursor) {
    cursor.hidden = !!numbers.range;
    if (!numbers.range) cursor.style.left = middle + 'px';
  }
  if (mark) {
    mark.hidden = !numbers.range;
    if (numbers.range) {
      const markLeft = Math.max(0, (numbers.range[0] - zoom.a) * pixelsPerHour),
        markRight = Math.min(chartWidth, (numbers.range[1] - zoom.a) * pixelsPerHour);
      mark.style.left = markLeft + 'px';
      mark.style.width = Math.max(2, markRight - markLeft) + 'px';
    }
  }
  const tip = find('#tip');
  put(tip, numbers.html);
  tip.hidden = false;
  const width = tip.offsetWidth,
    height = tip.offsetHeight,
    room = (element.closest('#panel') || find('main')).getBoundingClientRect(),
    leftEdge = Math.max(6, room.left + 6),
    rightEdge = Math.min(innerWidth - 6, room.right - 6);
  /* above the chart, otherwise below it, otherwise beside the pointer */
  const [rowTop, rowBottom] = numbers.row ? numbers.row.map(y => box.top + y) : [box.top, box.bottom + 18]; // of a chart with rows, the one row
  let top = rowTop - height - 8,
    left = Math.max(leftEdge, Math.min(rightEdge - width, box.left + middle - width / 2));
  if (top < 6) top = rowBottom + 8;
  if (top + height > innerHeight - 6) {
    top = Math.max(6, Math.min(innerHeight - height - 6, box.top));
    const besidePointer = box.left + middle + 16;
    left = besidePointer + width <= rightEdge ? besidePointer : Math.max(leftEdge, box.left + middle - 16 - width);
  }
  tip.style.left = left + 'px';
  tip.style.top = top + 'px';
  if (how.say) find('#say').textContent = numbers.say;
}
const timeUnder = (element, pointerX) => {
  const zoom = ZOOMS[element.dataset.z],
    box = element.getBoundingClientRect();
  return zoom.a + Math.max(0, Math.min(1, (pointerX - box.left) / box.width)) * (zoom.b - zoom.a);
};
/* wheel: around the pointer. A movement that began outside the chart goes on scrolling the page, and so does every turn outwards when the widest view is reached */
let LAST_WHEEL = -1e9,
  WHEEL_IN_CHART = false;
document.addEventListener(
  'wheel',
  event => {
    const element = event.target.closest?.('.zc'),
      now = event.timeStamp;
    if (now - LAST_WHEEL > 220) WHEEL_IN_CHART = !!element;
    LAST_WHEEL = now;
    if (!element || !WHEEL_IN_CHART || !ZOOMS[element.dataset.z]) return;
    const group = element.dataset.z,
      zoom = ZOOMS[group],
      box = element.getBoundingClientRect(),
      width = zoom.b - zoom.a,
      unit = event.deltaMode === 1 ? 16 : event.deltaMode === 2 ? 400 : 1;
    if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) {
      if (!showsEverything(zoom)) {
        event.preventDefault();
        hideZoomTip();
        setView(group, zoom.a + ((event.deltaX * unit) / box.width) * width, zoom.a + ((event.deltaX * unit) / box.width) * width + width);
      }
      return;
    }
    if (!event.deltaY || (event.deltaY > 0 && isWidest(zoom))) return;
    event.preventDefault();
    zoomBy(group, Math.exp(Math.max(-150, Math.min(150, event.deltaY * unit)) * 0.0022), (event.clientX - box.left) / box.width);
    showZoomTip(element, timeUnder(element, event.clientX));
  },
  {passive: false}
);
/* drag with the mouse; on a touch screen one finger sideways moves, two fingers zoom. Up and down stays with the page (touch-action) */
const POINTERS = new Map();
let DRAG = null,
  DRAGGED = false; /* the last press moved the chart, so the click that a mouse sends after it is none */
const middleX = pointers => pointers.reduce((s, q) => s + q.x, 0) / pointers.length,
  distance = pointers => Math.max(20, Math.abs(pointers[0].x - pointers[1].x), Math.hypot(pointers[0].x - pointers[1].x, pointers[0].y - pointers[1].y));
const grip = () => {
  const pointers = [...POINTERS.values()],
    zoom = ZOOMS[DRAG.g];
  DRAG.a = zoom.a;
  DRAG.w = zoom.b - zoom.a;
  DRAG.x = middleX(pointers);
  DRAG.d = pointers.length > 1 ? distance(pointers) : 0;
};
document.addEventListener('pointerdown', event => {
  const element = event.target.closest?.('.zc');
  if (!element || !ZOOMS[element.dataset.z]) {
    if (ZOOM_TIP) hideZoomTip();
    return;
  }
  if (event.button) return;
  DRAGGED = false;
  POINTERS.set(event.pointerId, {x: event.clientX, y: event.clientY});
  if (!DRAG) DRAG = {el: element, g: element.dataset.z, x0: event.clientX, moved: false};
  if (event.pointerType !== 'touch') element.setPointerCapture?.(event.pointerId);
  grip();
});
document.addEventListener('pointermove', event => {
  if (DRAG && POINTERS.has(event.pointerId)) {
    if (!ZOOMS[DRAG.g]) {
      POINTERS.clear();
      DRAG = null;
      return;
    }
    POINTERS.set(event.pointerId, {x: event.clientX, y: event.clientY});
    const pointers = [...POINTERS.values()],
      zoom = ZOOMS[DRAG.g],
      {width: width, left: left} = DRAG.el.getBoundingClientRect(),
      middle = middleX(pointers);
    if (!DRAG.moved && pointers.length < 2 && Math.abs(event.clientX - DRAG.x0) < 5) return;
    if (!DRAG.moved) {
      DRAG.moved = true;
      hideZoomTip();
      DRAG.el.classList.add('dg');
    }
    if (pointers.length > 1) {
      const newWidth = Math.max(shortestView(zoom), Math.min(longestView(zoom), (DRAG.w * DRAG.d) / distance(pointers))),
        time = DRAG.a + ((DRAG.x - left) / width) * DRAG.w;
      setView(DRAG.g, time - ((middle - left) / width) * newWidth, time - ((middle - left) / width) * newWidth + newWidth);
    } else setView(DRAG.g, DRAG.a - ((middle - DRAG.x) / width) * DRAG.w, DRAG.a - ((middle - DRAG.x) / width) * DRAG.w + DRAG.w);
    return;
  }
  if (event.pointerType === 'touch') return;
  const element = event.target.closest?.('.zc');
  if (element) showZoomTip(element, timeUnder(element, event.clientX));
  else if (ZOOM_TIP && !ZOOM_TIP.key) hideZoomTip();
});
const onRelease = event => {
  if (!POINTERS.delete(event.pointerId) || !DRAG) return;
  if (POINTERS.size) {
    grip();
    return;
  }
  const drag = DRAG;
  DRAG = null;
  drag.el.classList.remove('dg');
  DRAGGED = drag.moved;
  if (event.type === 'pointerup' && !drag.moved && !ZOOMS[drag.g]?.open) showZoomTip(drag.el, timeUnder(drag.el, event.clientX), {say: 1});
};
/* A chart that opens something does it with the click, never when the finger lifts: the click of a touch comes after that, and would press what
   lies under the finger by then. */
function chartClicked(event) {
  const element = event.target.closest('.zc'),
    zoom = element && ZOOMS[element.dataset.z];
  if (!zoom?.open || DRAGGED) return;
  /* a click has whole pixels only, and the pointer knew better: so the list is of the very moment that the tip shows */
  const near = (own, pointer) => (Math.abs(own - pointer) < 1 ? pointer : own);
  POINTER_Y = near(event.clientY, POINTER_Y);
  zoom.open(element, timeUnder(element, near(event.clientX, POINTER_X)));
}
document.addEventListener('pointerup', onRelease);
document.addEventListener('pointercancel', onRelease);
/* keys: + and - zoom, the arrows move the mark and, zoomed in, the time under it */
function zoomKey(event) {
  const element = document.activeElement?.closest?.('.zc');
  if (!element || !ZOOMS[element.dataset.z] || event.ctrlKey || event.metaKey || event.altKey) return false;
  const group = element.dataset.z,
    zoom = ZOOMS[group],
    width = zoom.b - zoom.a,
    time = ZOOM_TIP && ZOOM_TIP.el === element ? ZOOM_TIP.t : null,
    around = time == null ? 0.5 : Math.max(0, Math.min(1, (time - zoom.a) / width));
  if (event.key === 'Escape') {
    if (!ZOOM_TIP) return false;
    hideZoomTip();
    return true;
  }
  if (event.key === 'Enter' && zoom.open && time != null) {
    zoom.open(element, time);
    return true;
  }
  const factor = {'+': 0.5, '=': 0.5, '-': 2, _: 2}[event.key];
  if (factor) {
    zoomBy(group, factor, around);
    showZoomTip(element, time ?? (zoom.a + zoom.b) / 2, {key: 1, say: 1});
    return true;
  }
  const direction = {ArrowLeft: -1, ArrowRight: 1}[event.key];
  if (!direction && event.key !== 'Home' && event.key !== 'End') return false;
  let next =
    event.key === 'Home'
      ? zoom.lo
      : event.key === 'End'
        ? zoom.hi - 1e-3
        : time == null
          ? direction > 0
            ? zoom.a
            : zoom.b - 1e-3
          : zoom.step(direction, time, element);
  next = Math.max(zoom.lo, Math.min(zoom.hi - 1e-3, next));
  if (!showsEverything(zoom) && time != null) setView(group, next - width / 2, next + width / 2);
  showZoomTip(element, next, {key: 1, say: 1});
  return true;
}
/* charts that draw themselves by their width */
const WIDTH_OBSERVER = new ResizeObserver(changes => {
  for (const group of new Set(changes.map(x => x.target.dataset.z))) if (ZOOMS[group]) paintZoom(group);
});
const watchWidths = () => {
  WIDTH_OBSERVER.disconnect();
  findAll('.zc').forEach(e => WIDTH_OBSERVER.observe(e));
};

document.addEventListener('pointermove', onPointer);
document.addEventListener('pointerdown', onPointer);
document.addEventListener('pointerleave', event => {
  if (event.pointerType !== 'touch') {
    hideTip();
    lightPart();
  }
});
document.addEventListener(
  'scroll',
  () => {
    if (TOUCHED_CHART && !TOUCHED_CHART.key) {
      hideTip();
      lightPart();
    }
    if (ZOOM_TIP && !ZOOM_TIP.key) hideZoomTip();
  },
  {passive: true, capture: true}
);
document.addEventListener('focusin', event => {
  const chart = event.target.closest?.('.ch'),
    zoomChart = event.target.closest?.('.zc');
  if (chart && chart.matches(':focus-visible') && CHARTS[chart.dataset.ch]) {
    showTip(chart, CHARTS[chart.dataset.ch].i1, null, null, 1);
    TOUCHED_CHART.key = 1;
  } else if (!chart && TOUCHED_CHART) {
    hideTip();
    lightPart();
  }
  if (!zoomChart && ZOOM_TIP && ZOOM_TIP.key) hideZoomTip();
  if (zoomChart && zoomChart.matches(':focus-visible') && !DRAG && ZOOMS[zoomChart.dataset.z]) {
    const zoom = ZOOMS[zoomChart.dataset.z];
    showZoomTip(zoomChart, zoom.first(), {key: 1, say: 1});
  }
});
document.addEventListener('focusout', event => {
  if (event.target.closest?.('.ch')) {
    hideTip();
    lightPart();
  }
  if (event.target.closest?.('.zc') && ZOOM_TIP && ZOOM_TIP.key) hideZoomTip();
});
addEventListener('resize', hideZoomTip);

/* ---------- 6. the eleven sections ---------- */
const icon = (width, height, path, strokeWidth) =>
  html`<svg width="${width}" height="${height}" viewBox="0 0 ${width} ${height}" aria-hidden="true"><path d="${path}" fill="none" stroke="currentColor" stroke-width="${strokeWidth}" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const arrow = up => icon(9, 10, up ? 'M4.5 9V1.4M1 4.8 4.5 1.3 8 4.8' : 'M4.5 1v7.6M1 5.2l3.5 3.5L8 5.2', 1.5),
  CHEVRON = icon(16, 16, 'M6 3.5 10.5 8 6 12.5', 1.6),
  BACK_ICON = icon(16, 16, 'M10 3.5 5.5 8l4.5 4.5', 1.6);
const CLOSE_ICON = icon(10, 10, 'M1.5 1.5l7 7M8.5 1.5l-7 7', 1.6),
  DOWN_ICON = icon(10, 10, 'M1.8 3.4 5 6.6l3.2-3.2', 1.5),
  TICK_ICON = icon(10, 10, 'M1.6 5.2 4 7.6l4.4-5', 1.8);
/* every comparison names its days: the change on the first line, the days on the second. Its markup carries the sentence for the (i) (vs) and which way is better (judge) */
const daysBefore = () => dateRange(SPAN.pre.a, SPAN.pre.b),
  whyNot = e => (e.first != null && e.first > SPAN.pre.a ? `nothing recorded before ${shortDate(e.first)}` : 'not all days before were recorded'),
  FINDER_MISSING = "some bugs don't say who found them",
  COUNT_MISSING = "some reviews don't say how many they found";
const inUnit = (value, unit) =>
  value == null
    ? 'none'
    : unit === 'points'
      ? percentText(value)
      : unit === 'dur'
        ? value < 0.01
          ? 'the same day'
          : durationText(value)
        : unit === 'rounds'
          ? value.toFixed(1)
          : (q => entryText({n: Math.round(value / q), raw: value, q, unit: unit}))(UNITS[unit].q(value));
const comparedText = (now, before) => `${daysBefore()}: ${before}. ${SPAN.n === 1 ? 'This day' : 'These days'}: ${now}.`,
  nothingToCompare = reason => `Nothing to compare with: ${reason}.`;
const NO_CHANGE = html`<span class="chg x0"></span>`,
  NOT_RECORDED = html`<span class="off">not recorded</span>`,
  NOT_YET = html`<span class="off">not yet</span>`;
const twoLines = (look, words, small, comparedWith, judge) =>
  Object.assign(html`<span class="chg ${look}"><span class="c1">${words}</span><small>${small}</small></span>`, {vs: comparedWith, judge});
function change(current, before, options = {}) {
  /* options: unit, judge 'more'|'less' = which one is better, cmp, why, now, top, some: there is something now, also when it took no time */
  const reason = options.why || 'not all days before were recorded',
    datesBefore = daysBefore(),
    betterWhen = options.judge;
  if (!options.cmp)
    return options.top
      ? twoLines('nc', 'nothing to compare with', reason, nothingToCompare(reason), betterWhen)
      : Object.assign(html`<span class="chg x0"></span>`, {vs: nothingToCompare(reason)});
  if (current == null) return NO_CHANGE;
  const comparedWith = comparedText(options.now || inUnit(current, options.unit), inUnit(before, options.unit)),
    nothing = () =>
      current || options.some
        ? twoLines('', 'there were none', 'from ' + datesBefore, comparedWith, betterWhen)
        : twoLines('', 'none, the same', 'as ' + datesBefore, comparedWith, betterWhen);
  if (before == null) return nothing();
  const difference = current - before,
    unit = options.unit;
  let words = '',
    more = difference > 0,
    than = 'than ';
  if (unit === 'points') {
    const points = Math.round(current) - Math.round(before);
    words = points ? Math.abs(points) + ' ' + plural(Math.abs(points), 'point') + (points > 0 ? ' higher' : ' lower') : '';
  } else if (unit === 'dur') words = Math.abs(difference) < 0.5 ? '' : durationText(Math.abs(difference)) + (more ? ' longer' : ' shorter');
  else if (unit === 'rounds') {
    const rounds = Math.abs(Math.round(current * 10) - Math.round(before * 10)) / 10;
    words = rounds ? rounds.toFixed(1) + (more ? ' more' : ' fewer') : '';
  } else {
    const fewer = unit === 'count' || unit === 'lines' ? ' fewer' : ' less';
    if (!before) return nothing();
    if (unit === 'count' && (before < 20 || !current)) words = difference ? withCommas(Math.abs(difference)) + (more ? ' more' : fewer) : '';
    else {
      const percent = (difference / before) * 100;
      if (Math.round(percent) >= 300) {
        words = Math.round(current / before) + ' times as ' + (fewer === ' fewer' ? 'many' : 'much');
        than = 'as ';
      } else words = Math.round(percent) ? percentText(Math.abs(percent)) + (more ? ' more' : fewer) : '';
    }
  }
  if (!words) return twoLines('', difference ? 'about the same' : 'the same', 'as ' + datesBefore, comparedWith, betterWhen);
  const verdict = betterWhen ? ((betterWhen === 'more') === more ? 'better' : 'worse') : '';
  return twoLines(
    verdict === 'better' ? 'good' : verdict === 'worse' ? 'bad' : '',
    html`${arrow(more)}<span>${words}${verdict ? ', ' + verdict : ''}</span>`,
    than + datesBefore,
    comparedWith,
    betterWhen
  );
}
/* a number you can click. NUMBERS_SHOWN says what the pane shows for it */
const NUMBERS_SHOWN = {};
function numberButton(id, text, behind) {
  NUMBERS_SHOWN[id] = {...behind, text};
  return html`<button type="button" class="n" data-n="${id}" aria-haspopup="dialog" aria-label="${text}: ${behind.title}. Show what it is made of">${text}</button>`;
}
const cell = (body, cls = 'num') => html`<span class="${cls}">${body}</span>`;
const sumButton = (id, entry, title, how, extra = {}) =>
  entry.nr ? NOT_RECORDED : numberButton(id, entryText(entry), {type: 'sum', e: entry, title, how, ...extra});
const entryChange = (entry, judge, top) => {
  if (judge) entry.judge = judge;
  return entry.nr
    ? NO_CHANGE
    : change(entry.raw, entry.prev, {unit: entry.unit, judge, cmp: entry.cmp, why: entry.why || whyNot(entry), now: entryText(entry), top});
};
/* the sentence "Compared with" for the (i) of a line, taken from its own comparisons */
const comparedOf = (cells, names = []) => {
  const sentences = [cells]
    .flat(9)
    .map(m => m?.vs)
    .filter(Boolean);
  return new Set(sentences).size < 2
    ? sentences[0] || ''
    : sentences.map((s, i) => names[i] + ', ' + s.replace(/^N/, c => (/^Nothing/.test(s) ? 'n' : c))).join(' ');
};
function row(name, cells, options = {}) {
  const partsId = options.id,
    open = partsId && CONTROLS.open.has(partsId),
    comparedWith = options.vs ?? comparedOf(cells, ['Waiting', 'Running']),
    spoken = options.it || (name instanceof Markup ? 'this line' : name);
  const nameCell = partsId
    ? html`<button type="button" class="tog" aria-expanded="${String(open)}" aria-controls="k-${partsId}" data-k="${partsId}">${CHEVRON}<span>${name}</span></button>`
    : html`<span class="sp"></span><span>${name}</span>`;
  return html`<div class="row ${options.cls || ''}"><div class="name">${nameCell}${options.info ? infoButton(options.info, spoken) : NOTHING}</div>${cells}</div>${options.info ? explanation(options.info, comparedWith) : NOTHING}${partsId ? html`<div class="kids" id="k-${partsId}" ${open ? NOTHING : html`hidden`}>${options.kids}</div>` : NOTHING}`;
}
/* a plain summed row */
const sumRow = (name, id, entry, options = {}) =>
  row(name, [cell(sumButton(id, entry, options.title || (name instanceof Markup ? options.it : name), options.how)), entryChange(entry, options.judge)], {
    info: id,
    it: options.title || options.it,
    ...options.row
  });
function section(key, name, heads, body, options = {}) {
  const open = CONTROLS.open.has(key),
    comparisons = [];
  const headLines = heads.map((head, index) => {
    const infoKey = `v-${key}-${index}`,
      comparedWith = comparedOf(head.chg),
      judge = head.chg.judge,
      what = head.lab ? head.lab[0].toUpperCase() + head.lab.slice(1) : name;
    if (comparedWith) {
      comparisons.push(infoKey);
      DRAWN_INFO[infoKey] = [
        [
          'What it compares',
          SPAN.cmpAll
            ? `${what}: the chosen days with the ${SPAN.n === 1 ? 'day' : SPAN.n + ' days'} right before them.`
            : `${what}: the chosen days with the same number of days before them.`
        ],
        ['Compared with', comparedWith],
        [
          'Better or worse',
          {more: 'More is better here.', less: 'Less is better here.'}[judge] || "It isn't written here, because more isn't better or worse by itself."
        ],
        [
          "What isn't in it",
          endsAtLastDay()
            ? `The last day isn't over yet, so ${shortDate(LAST)} counts only up to ${clockTime(wallHour(NUMBERS_END))}.`
            : 'All days outside of these two periods.'
        ]
      ];
    }
    return html`<div class="hl"><span class="hn">${head.lab ? html`<span class="lab">${head.lab}</span>` : NOTHING}${cell(head.num)}</span><div class="cw">${head.chg}${comparedWith ? infoButton(infoKey, what + ', compared') : NOTHING}</div></div>`;
  });
  const startsLate = options.first != null && options.first > VIEW.a && options.first <= VIEW.b,
    ended = options.last != null && options.last < VIEW.b && options.last >= VIEW.a, // its source stopped answering
    recordedWords = ended
      ? html`<small>recorded ${startsLate && options.first < options.last ? shortDate(options.first) + ' to' : 'until'} ${shortDate(options.last)}</small>`
      : startsLate
        ? html`<small>recorded since ${shortDate(options.first)}</small>`
        : options.small
          ? html`<small>${options.small}</small>`
          : NOTHING,
    more = options.smt
      ? [['The small chart', options.smt]]
      : options.ch && CHARTS[options.ch]
        ? [['The small chart', `${CHARTS[options.ch].title}. The same as the big chart below, only smaller.`]]
        : [];
  return html`<section class="sec" id="sec-${key}"><div class="row ${linesInBar(heads.length)}"><div class="name"><h2><button type="button" class="tog" aria-expanded="${String(open)}" aria-controls="b-${key}" data-k="${key}">${CHEVRON}<span>${name}${recordedWords}</span></button></h2>${infoButton(key, name)}</div>${options.sm || (options.ch ? smallChart(options.ch, options.cap) : NOTHING)}${headLines}</div>${explanation(key, '', more)}${comparisons.map(c => explanation(c))}<div class="body ${options.cls || ''}" id="b-${key}" ${open ? NOTHING : html`hidden`}>${options.figs || NOTHING}${body}</div></section>`;
}
const linesInBar = count => (count > 2 ? 'two three' : count > 1 ? 'two' : '');
const HEAD_NOT_RECORDED = {num: html`<span class="off nr">not recorded</span>`, chg: NO_CHANGE};
const notRecordedNote = (what, first, last) => {
  const when =
    first == null
      ? "aren't recorded yet"
      : last != null && last < VIEW.a
        ? `are recorded from ${shortDateAndYear(first)} to ${shortDateAndYear(last)}`
        : first > LAST
          ? `count from ${shortDateAndYear(first)}, the first whole day`
          : 'are recorded since ' + shortDateAndYear(first);
  return html`<p class="note nrl">Not recorded for these days. ${what} ${when}.</p>`;
};
/* begins before the recording, and nothing since: not a zero */
const nothingSinceNote = (what, first) => html`<p class="note nrl">Nothing since ${shortDateAndYear(first)}. ${what} were not recorded before that day.</p>`;
/* a section that has nothing to show, or null */
const emptySection = (key, name, what, entry) =>
  entry.nr
    ? section(key, name, [HEAD_NOT_RECORDED], notRecordedNote(what, entry.first, entry.last))
    : entry.first != null && entry.first > VIEW.a && !entry.raw
      ? section(key, name, [HEAD_NOT_RECORDED], nothingSinceNote(what, entry.first), {first: entry.first, last: entry.last})
      : null;
/* a line whose own recording began after the first chosen day */
const nameSince = (name, first) =>
  first != null && first > VIEW.a && (first <= VIEW.b || first > LAST)
    ? html`${name}<span class="oldq">${first > LAST ? 'counts from' : 'recorded since'} ${shortDate(first)}</span>`
    : name;
/* the same for a part whose sum began earlier */
const partSince = (name, entry, sum) => (entry.first !== sum.first ? nameSince(name, entry.first) : name);
/* the parts of a sum that nobody recorded for all of the chosen days. first: a day, or null for never */
const missingParts = parts => {
  const startedLater = parts.filter(p => p.first == null || p.first > VIEW.a),
    days = [...new Set(startedLater.map(p => p.first))].sort((a, b) => (a ?? Infinity) - (b ?? Infinity));
  return startedLater.length
    ? html`<span class="oldq">Not recorded: ${days.map(d => joinedWords(startedLater.filter(p => p.first === d).map(p => p.name)) + (d == null ? ' at all' : ' before ' + shortDate(d).replace(' ', '\u00a0'))).join(', ')}</span>`
    : NOTHING;
};
/* what couldn't be counted, in words */
const LEFT_OUT_WORDS = {
  'without a day': (n, w) => `${n} finished ${plural(n, w)} ${plural(n, 'has', 'have')} no day of the merge, so ${plural(n, "it isn't", "they aren't")} in it.`,
  'runs without an end': n => `${n} test ${plural(n, 'run has', 'runs have')} no recorded end, so ${plural(n, "its time isn't", "their time isn't")} in it.`,
  'runs without a work or a command': n =>
    `${n} test ${plural(n, "run doesn't", "runs don't")} say what ${plural(n, 'it', 'they')} belonged to, so nobody knows if ${plural(n, 'it was a repeated one', 'they were repeated ones')}. The last two lines are without ${plural(n, 'it', 'them')}.`,
  'questions without working hours': n =>
    `For ${n} ${plural(n, 'question')} nobody recorded the working hours, so ${plural(n, "it isn't", "they aren't")} in that column.`,
  'reviews without a number': n =>
    `${n} "no" of the expert ${plural(n, "doesn't", "don't")} say how many mistakes ${plural(n, 'it', 'they')} found, so ${plural(n, "it isn't", "they aren't")} in it.`,
  'attacks without a number': n =>
    `${n} security ${plural(n, "review doesn't", "reviews don't")} say how many mistakes ${plural(n, 'it', 'they')} found, so ${plural(n, "it isn't", "they aren't")} in it.`,
  'logs that are gone': n => `The logs of ${n} ${plural(n, 'step')} are gone, so ${plural(n, 'its', 'their')} tokens aren't in it.`
};
const leftOutNotes = (entry, word) =>
  entry.left.filter(x => LEFT_OUT_WORDS[x.why]).map(x => html`<p class="note un">${LEFT_OUT_WORDS[x.why](x.count, word)}</p>`);

/* ---- tasks ---- */
const ticketTime = ticket => (ticket.whole_days ? (ticket.days ? ticket.days / 86400 + ' d' : 'same day') : durationText(ticket.seconds / 3600));
const FOUND_BY = {tester: 'By a tester', agent: 'By an agent', user: 'By a user', '': 'Finder not recorded'};
/* from the request to the merge, or until it was live */
function durationRow(id, times, name, word) {
  const tickets = times.tickets,
    how = `From the request until the ticket was ${word}, for tickets that got ${word} in these dates.`,
    middleIndex = Math.ceil(tickets.length / 2) - 1,
    middle = tickets[middleIndex],
    slowest = tickets[tickets.length - 1],
    before = times.before;
  const withoutDay = times.left_out.reduce((s, l) => s + l.count, 0),
    withoutDayNote = where =>
      withoutDay
        ? html`<p class="${where ? 'nd' : 'note un'}">${withoutDay} finished ${plural(withoutDay, 'ticket has', 'tickets have')} no day, so ${plural(withoutDay, "it isn't", "they aren't")} in ${where || 'it'}.</p>`
        : NOTHING,
    first = times.first == null ? null : dayNumber(times.first);
  if (!times.recorded) return row(name, [cell(NOT_RECORDED), NO_CHANGE], {info: id});
  if (!tickets.length)
    return [row(nameSince(name, first), [html`<span class="val off">nothing ${word}</span>`, NO_CHANGE], {info: id, it: name}), withoutDayNote()];
  const changeOf = (which, top) => {
    const pair = times.compared[which];
    return change(pair ? pair[0] / 3600 : (which === 'middle' ? middle : slowest).seconds / 3600, pair ? pair[1] / 3600 : null, {
      unit: 'dur',
      some: true,
      judge: 'less',
      cmp: times.recorded_before,
      why: whyNot({first}),
      now: ticketTime(which === 'middle' ? middle : slowest),
      top
    });
  };
  const middleButton = suffix =>
      numberButton(id + '-mid' + suffix, ticketTime(middle), {
        type: 'mid',
        items: tickets,
        mark: middleIndex,
        title: name + ', the middle',
        how,
        cg: () => changeOf('middle', 1)
      }),
    slowestButton = suffix =>
      numberButton(id + '-max' + suffix, ticketTime(slowest), {
        type: 'max',
        items: tickets,
        mark: tickets.length - 1,
        title: name + ', the slowest',
        how,
        cg: () => changeOf('slowest', 1)
      });
  const halfWithin = t => `half ${t.seconds === 0 ? 'on the' : 'within'} ${ticketTime(t)}`,
    list = html`<div class="full"><p>All ${tickets.length} ${plural(tickets.length, 'ticket')}, fastest first</p><ol id="fl-${id}">${tickets.map((t, i) => html`<li class="fl${i === middleIndex && tickets.length > 2 ? ' mk' : ''}"><button type="button" data-tk="${t.code}" data-r="${ticketTime(t)}"><span class="pl1">${i + 1}</span><span class="nm"><span>${t.code}</span> ${TICKET_BY_CODE[t.code]?.name}${i === tickets.length - 1 && i > 0 ? html`<small>slowest</small>` : i === middleIndex && tickets.length > 2 ? html`<small>half are done by here</small>` : NOTHING}</span><span class="v">${ticketTime(t)}</span><span class="dd">${dateRange(dayNumber(t.asked), dayNumber(t.done))}${CHEVRON}</span></button></li>`)}</ol>${withoutDayNote('the list')}</div>`;
  return row(
    nameSince(name, first),
    html`<span class="sum">half ${middle.seconds === 0 ? 'on the' : 'within'} ${middleButton('s')}, slowest ${slowestButton('s')}</span>`,
    {
      id,
      info: id,
      it: name,
      vs: times.recorded_before
        ? comparedText(
            `${halfWithin(middle)}, the slowest ${ticketTime(slowest)}`,
            before ? `${halfWithin(before.middle)}, the slowest ${ticketTime(before.slowest)}` : 'none'
          )
        : nothingToCompare(whyNot({first})),
      kids: [
        row('Half are done within', [cell(middleButton('')), changeOf('middle')], {info: id + '-mid'}),
        row('The slowest took', [cell(slowestButton('')), changeOf('slowest')], {info: id + '-max'}),
        list
      ]
    }
  );
}
const RELEASE_WORDS = {both: 'Store version and server', stores: 'Store version', server: 'Server'};
function tasksSection() {
  const numbers = DATA.numbers.numbers,
    how = 'Counted on the day a ticket was merged.',
    howReported = 'Counted on the day a bug was reported.';
  const tasks = entryOf('tasks', 'count'),
    fixed = entryOf('fixed', 'count'),
    reported = entryOf('reported', 'count');
  if (reported.nr) return emptySection('s1', 'Tasks', 'Tickets', reported);
  const open = numberEntry({...numbers.open, first: numbers.reported.first}, 'count'),
    versions = ordered(
      'tasks',
      VERSIONS.map(v => v.name)
    ),
    versionParts = splitToSum(
      tasks,
      versions.map(v => entryOf('tasks', 'count', v))
    ),
    unsure = open.left.reduce((s, x) => s + x.count, 0),
    findersKnown = DATA.start.bug_finders,
    finders = findersKnown ? ['tester', 'agent', 'user', ''] : [],
    finderParts = splitToSum(
      reported,
      finders.map(b => entryOf('reported', 'count', b))
    );
  if (numbers.open.left_out_before)
    open.why = `${numbers.open.left_out_before} finished ${plural(numbers.open.left_out_before, 'bug has', 'bugs have')} no day of the merge`;
  /* with bugs that name no finder on either side, "more" or "fewer" by finder would say something false */
  if (findersKnown && (finderParts[3].raw || finderParts[3].prev))
    finderParts.forEach(entry => {
      if (entry.cmp) {
        entry.cmp = false;
        entry.why = FINDER_MISSING;
      }
    });
  const shownFinders = findersKnown ? finders.map((b, i) => [b, finderParts[i]]).filter(([b, e]) => b || e.raw || e.prev) : [];
  makeChart('c-tasks', {
    title: 'Tasks finished',
    unit: 'count',
    word: 'tasks',
    tot: tasks,
    parts: versions.map((version, index) => ({
      name: versionLabel(version),
      c: colorInLine(
        VERSIONS.map(x => x.name),
        version
      ),
      e: versionParts[index]
    }))
  });
  makeChart('c-new', {
    title: 'Bugs reported',
    unit: 'count',
    word: 'bugs',
    tot: reported,
    parts: findersKnown ? shownFinders.map(([b, e]) => ({name: FOUND_BY[b], c: COLORS[b], e})) : [{name: 'Bugs reported', c: COLORS.agent, e: reported}]
  });
  makeChart('c-fix', {title: 'Bugs fixed', unit: 'count', word: 'bugs', tot: fixed, parts: [{name: 'Bugs fixed', c: COLORS.fixed, e: fixed}]});
  versions.forEach(
    version =>
      (DRAWN_INFO['tasks-' + version] = [
        `Finished tasks that belong to ${versionLabel(version)}. The version is the one written on the ticket.`,
        FIXED_INFO.tasks[1],
        'Bugs, and tasks of the other versions.',
        FIXED_INFO.tasks[3]
      ])
  );
  const whenEnded = endsAtLastDay() ? 'now' : 'at the end of ' + shortDate(VIEW.b),
    openButton = (id, title) =>
      open.nr
        ? NOT_RECORDED
        : numberButton(id, entryText(open), {
            type: 'open',
            items: numbers.open.list,
            title: title,
            how: 'Reported, and not merged yet.',
            cg: () => entryChange(open, 'less', 1)
          });
  const rows = [
    sumRow(nameSince('Tasks finished', tasks.first), 'tasks', tasks, {
      title: 'Tasks finished',
      judge: 'more',
      how,
      row: versions.length
        ? {
            id: 'k-tasks',
            kids: versions.map((v, i) => sumRow(versionLabel(v), 'tasks-' + v, versionParts[i], {title: 'Tasks finished, ' + versionLabel(v), how}))
          }
        : {}
    })
  ];
  const reportedRow = sumRow('Reported', 'bnew', reported, {
    title: 'Bugs reported',
    judge: 'less',
    how: howReported,
    row: findersKnown
      ? {
          id: 'k-new',
          kids: shownFinders.map(([finder, entry]) =>
            sumRow(finder ? 'Found ' + FOUND_BY[finder].toLowerCase() : html`<span class="off">Not recorded</span>`, 'bby-' + finder, entry, {
              title: 'Bugs reported, ' + (finder ? 'found ' + FOUND_BY[finder].toLowerCase() : 'finder not recorded'),
              judge: finder === 'user' ? 'less' : null,
              how: finder ? howReported : "The ticket doesn't say who found the bug."
            })
          )
        }
      : {}
  });
  rows.push(
    row(
      'Bugs',
      html`<span class="sum">${sumButton('bfixs', fixed, 'Bugs fixed', how)} fixed, ${sumButton('bnews', reported, 'Bugs reported', howReported)} reported, ${openButton('bopens', 'Bugs still open ' + whenEnded)} open</span>`,
      {
        id: 'k-bugs',
        info: 'bugs',
        vs:
          fixed.cmp && reported.cmp && open.cmp
            ? comparedText(
                `${fixed.n} fixed, ${reported.n} reported, ${open.n} open at the end`,
                `${fixed.prev} fixed, ${reported.prev} reported, ${open.prev} open at the end`
              )
            : nothingToCompare(fixed.cmp && reported.cmp ? open.why || whyNot(open) : whyNot(fixed)),
        kids: [
          sumRow(nameSince('Fixed', fixed.first), 'bfix', fixed, {title: 'Bugs fixed', judge: 'more', how}),
          reportedRow,
          row('Still open ' + whenEnded, [cell(openButton('bopen', 'Bugs still open ' + whenEnded)), entryChange(open, 'less')], {info: 'bopen'}),
          unsure
            ? html`<p class="note un">${unsure} finished ${plural(unsure, 'bug has', 'bugs have')} no day of the merge, so nobody knows if ${plural(unsure, 'it was', 'they were')} still open then.</p>`
            : NOTHING
        ]
      }
    )
  );
  rows.push(durationRow('dm', numbers.merged, 'From request to merged', 'merged'), durationRow('dl', numbers.live, 'From request to live', 'live'));
  const releases = numberEntry(numbers.releases, 'count'),
    releaseList = numbers.releases.list,
    releaseName = r => (/^\d/.test(r.name) ? 'Version ' : '') + r.name;
  rows.push(
    row(
      'Releases',
      [
        cell(
          releases.nr
            ? NOT_RECORDED
            : numberButton('rel', entryText(releases), {
                type: 'rel',
                items: releaseList,
                title: 'Releases',
                how: 'Counted on the day a release went live.',
                cg: () => entryChange(releases, null, 1)
              })
        ),
        entryChange(releases)
      ],
      {
        info: 'rel',
        ...(releaseList.length
          ? {
              id: 'k-rel',
              kids: releaseList.map(
                (release, i) =>
                  html`<div class="row rl1"><div class="name"><span class="sp"></span><span>${releaseName(release)}</span></div><span class="wh">${RELEASE_WORDS[release.what]}</span><span class="val">${shortDate(dayNumber(release.day))}</span><span class="rlt">${release.codes.length ? numberButton('relt-' + i, `${release.codes.length} ${plural(release.codes.length, 'ticket')}`, {type: 'codes', codes: release.codes, ik: 'rel', title: 'Tickets of ' + releaseName(release), how: `It went live on ${shortDate(dayNumber(release.day))}.`}) : html`<span class="off">no ticket</span>`}</span></div>`
              )
            }
          : {})
      }
    )
  );
  const storesFirst = numbers.releases.stores_first;
  if (!releases.nr && (storesFirst == null || dayNumber(storesFirst) > VIEW.a))
    rows.push(
      html`<p class="note un">Since when a version is in the stores isn't recorded ${storesFirst == null ? 'yet' : 'before ' + shortDate(dayNumber(storesFirst))}.</p>`
    );
  const versionDays = numbers.versions;
  if (versionDays.length) {
    const versionDaysButton = (id, version) =>
      numberButton(id, version.days + ' d', {type: 'vdays', ver: version, title: versionLabel(version.name) + ', days'});
    versionDays.forEach(
      version =>
        (DRAWN_INFO['vd-' + version.name] = [
          `The days from the first work on ${versionLabel(version.name)} to its last release, or to today if it is still going.`,
          ...FIXED_INFO.vd.slice(1)
        ])
    );
    rows.push(
      row(
        'Days per version',
        html`<span class="sum">${versionDays.map((version, i) => html`${i ? ', ' : ''}${version.name}: ${versionDaysButton('vds-' + version.name, version)}`)}</span>`,
        {
          id: 'k-vd',
          info: 'vd',
          kids: versionDays.map(version =>
            row(
              html`${versionLabel(version.name)}<span class="oldq">${shortDate(dayNumber(version.first))} to ${version.done ? shortDate(dayNumber(version.last)) : 'today, still going'}</span>`,
              [cell(versionDaysButton('vd-' + version.name, version)), NO_CHANGE],
              {info: 'vd-' + version.name, it: 'Days of ' + versionLabel(version.name)}
            )
          )
        }
      )
    );
  }
  rows.push(leftOutNotes(tasks, 'task'), leftOutNotes(fixed, 'bug'));
  return section(
    's1',
    'Tasks',
    [
      {lab: 'tasks finished', num: sumButton('h-tasks', tasks, 'Tasks finished', how), chg: entryChange(tasks, 'more', 1)},
      {lab: 'bugs fixed', num: sumButton('h-bugs', fixed, 'Bugs fixed', how), chg: entryChange(fixed, 'more', 1)}
    ],
    rows,
    {first: reported.first, last: reported.last, ch: 'c-tasks', cap: 'Tasks finished', figs: [figures('c-tasks'), figures('c-new', 'c-fix')]}
  );
}

const OWN_HOURS = 3; /* an errand that an agent does itself and never ends is in the graph for so long (ERRAND_HOURS in process_statistics.py) */
/* why nothing happens with a ticket, and who could go on with it: for the explanations of a ticket, of the graph and of the tickets in progress */
const WHY_IDLE = [
    'When it is idle',
    'Nobody worked in its folder, no test of it ran, and no question about it was open. It says why, the first of these that is true. Waiting for another ticket: an agent recorded that, and it ends when one of the two is finished. Waiting for a tester: the tracker says so with its status. That is read once an hour, so it can begin up to an hour late, and for days before that was recorded nobody knows. Waiting for its update: its code is accepted, nothing else of it is open, and it isn\'t merged. No step recorded: somebody worked on it, and no step says where it stands. Waiting for an agent: everything else. An errand has no reason, so it is only idle.'
  ],
  WHOSE_TURN = [
    'Whose turn it is',
    `The ticket's owner in the tracker as it is today, for earlier moments too. Behind the name stand the tickets and errands on which a helper or a test run of the owner was at work in that minute, and the errands that it did itself and that were open then, for ${OWN_HOURS} hours at most. All of that whatever is chosen above. What else an agent does itself isn't recorded, so "nothing recorded" doesn't mean that it was free.`
  ];

/* ---- in progress: tickets that agents have begun and nobody has finished, whatever days are chosen ---- */
const STEP_WORDS = {
    'plan started': 'planning',
    'plan ready': 'plan in review',
    'plan received': 'plan in review',
    'plan declined': 'plan sent back',
    'plan accepted': 'plan accepted',
    'code started': 'building',
    'code ready': 'code in review',
    'code received': 'code in review',
    'code declined': 'code sent back',
    'code accepted': 'code accepted',
    'tests started': 'writing tests',
    'tests ready': 'tests written',
    'security review started': 'security review running',
    'security review ready': 'security review finished'
  },
  stepWords = step => STEP_WORDS[step] || step;
/* While a ticket waits for an agent: whose it is, and what he is on. working: {agent: [tickets and errands]} at that moment, of all tasks, whatever is chosen above */
const SHOWN_TASKS = 3,
  /* each part is a function of what stands behind it. A comma goes into its button, because a button is a box and a line may begin behind it */
  COMMA = html`<span class="cm">,</span>`,
  joinedParts = parts => parts.map((part, i) => (i < parts.length - 2 ? html`${part(COMMA)} ` : i < parts.length - 1 ? html`${part(NOTHING)} and ` : part(NOTHING)));
function whoseTurn(code, working, isNow = true) {
  const agent = TICKET_BY_CODE[code]?.agent;
  if (!agent) return html`<p class="why">No agent as owner in the tracker</p>`;
  // data-of says in which row it stands: the same task can have a row of its own and be named in others
  const tasks = (working[agent] || []).map(key => behind => {
      if (!isErrand(key)) return html`<button type="button" data-tk="${key}" title="${TICKET_BY_CODE[key]?.name || ''}">${key}${behind}</button>`;
      const errand = DATA.numbers.numbers.in_flight?.tasks.find(task => task.errand === key);
      return errand ? html`<button type="button" data-tk="${key}">${errand.line || 'an errand'}${behind}</button>` : html`an errand${behind}`; // of other days, or hidden by a filter: its details aren't here
    }),
    more = tasks.length - SHOWN_TASKS,
    shown = more > 0 ? html`${tasks.slice(0, SHOWN_TASKS - 1).map(task => html`${task(COMMA)} `)}${tasks[SHOWN_TASKS - 1](html`<span class="cm last">,</span>`)}<span> and <button type="button" data-more>${more} more</button></span><span hidden> ${joinedParts(tasks.slice(SHOWN_TASKS))}</span>` : joinedParts(tasks);
  return html`<p class="why" data-of="${code}">${agentName(agent)}, ${tasks.length ? html`${isNow ? 'now on ' : 'on '}${shown}` : `nothing recorded ${isNow ? 'right now' : 'then'}`}</p>`;
}
/* the other tickets that it waits for, below the reason */
const waitsFor = (code, others) =>
    html`<p class="why" data-of="${code}">Waiting for ${joinedParts(others.map(other => behind => (TICKET_BY_CODE[other] ? html`<button type="button" data-tk="${other}" title="${TICKET_BY_CODE[other].name || ''}">${other}${behind}</button>` : html`${other}${behind}`)))}</p>`,
  /* who or what could make it go on, for the two reasons that have an answer to that */
  whatNext = (code, kind, others, working, isNow) => (kind === FOR_AN_AGENT ? whoseTurn(code, working, isNow) : kind === FOR_ANOTHER_TICKET && others?.length ? waitsFor(code, others) : NOTHING);
const SHOWN_AT_ONCE = 10;
const NUMBERS_OF_A_TICKET = [
  ['Agentic time', ticket => agentHours(ticket)],
  ['Tests', ticket => testTime(ticket)],
  ['Blocked', ticket => blockedTime(ticket)],
  ['Tokens', ticket => tokensOf(ticket)],
  ['New lines', ticket => branchLines(ticket)],
  ['Mistakes', ticket => mistakesOf(ticket)]
];
function progressRow(ticket) {
  const last = realHourOf(ticket.last_at),
    quietDays = Math.floor((NUMBERS_END - last) / 24 + 1e-9),
    others = ticket.together_with,
    facts = [
      ticket.now == null ? '' : html`${colorMark(ticket.now)}${MINUTE_KINDS[ticket.now][0]}`,
      versionLabel(TICKET_BY_CODE[ticket.code]?.version || ''),
      joinedWords(ticket.leads),
      ticket.step ? stepWords(ticket.step) : MINUTE_KINDS[ticket.now]?.[0] === 'No step recorded' ? '' : 'no step recorded',
      `last active ${dayOf(ticket.last_at) === dayOf(DATA.start.until) ? clockTime(wallHour(last)) : dateAndTime(ticket.last_at)}`,
      quietDays >= 1 ? `nothing for ${quietDays} ${plural(quietDays, 'day')}` : '',
      others.length ? `together with ${others.length > 2 ? others.length + ' others' : joinedWords(others)}` : ''
    ].filter(Boolean);
  return html`<li class="fl run"><button type="button" data-tk="${ticket.code}"><span class="nm"><span>${ticket.code}</span> ${TICKET_BY_CODE[ticket.code]?.name}</span><span class="mt">${facts.map(fact => html`<span>${fact}</span> `)}</span>${NUMBERS_OF_A_TICKET.map(([name, value]) => html`<span class="nu"><span class="lb">${name} </span>${value(ticket)}</span> `)}${CHEVRON}</button>${whatNext(ticket.code, ticket.now, ticket.waits_for, DATA.numbers.numbers.in_progress.working)}</li>`;
}
function progressSection() {
  const now = DATA.numbers.numbers.in_progress;
  if (!now) return NOTHING; // the server is an older one than this file, in a tab that stayed open
  const list = now.list,
    more = list.length - SHOWN_AT_ONCE,
    names = html`<div class="run names" aria-hidden="true"><span></span>${NUMBERS_OF_A_TICKET.map(([name]) => html`<span>${name}</span>`)}</div>`,
    rowsOf = (id, tickets) => html`<ol id="${id}">${tickets.map(progressRow)}</ol>`,
    counted = (id, word, bugs) => {
      const codes = list.filter(t => TICKET_BY_CODE[t.code]?.bug === bugs).map(t => t.code);
      return {
        lab: word,
        num: codes.length
          ? numberButton(id, String(now[word]), {type: 'codes', codes, ik: 'now', title: `${bugs ? 'Bugs' : 'Tasks'} in progress`, how: 'Right now, whatever dates are chosen.'})
          : html`<span class="off">none</span>`,
        chg: NO_CHANGE
      };
    };
  return section(
    'now',
    'In progress',
    [counted('now-tasks', 'tasks', false), counted('now-bugs', 'bugs', true)],
    [
      list.length
        ? html`<div class="full">${names}${rowsOf('fl-now', list.slice(0, SHOWN_AT_ONCE))}</div>`
        : html`<p class="note nrl">Nothing is in progress${VIEW.agents.size || VIEW.versions.size || VIEW.tickets.size ? ' for these filters' : ''}.</p>`,
      more > 0 ? row(`${more} more`, [], {id: 'now-more', it: 'the other tickets', kids: html`<div class="full">${rowsOf('fl-now-more', list.slice(SHOWN_AT_ONCE))}</div>`}) : NOTHING,
      now.not_worked_out
        ? html`<p class="note un">${now.not_worked_out} ${plural(now.not_worked_out, 'ticket')} couldn't be worked out, so ${plural(now.not_worked_out, "it isn't", "they aren't")} in it.</p>`
        : NOTHING
    ],
    {small: `for all dates, at ${numbersTime()}`}
  );
}

/* ---- in flight: how many tickets and errands at every moment, by their status, and each of them. Both graphs have one time axis and one zoom ----
   A moment is a number: 0 is the first one the server counted, and between two of them lie `every` minutes. */
const FLIGHT_ROWS = 25,
  FLIGHT_STEPS = [1, 2, 5, 10, 15, 30, 60, 120, 240, 480, 1440];
let FLIGHT = null, /* {first, every, moments, tasks: [{key, pieces: [status, its first moment, the first one after it]}], counts: [how many, by status and moment], totals, top} */
  FLIGHT_LIST = null, /* {moment, status}: what was clicked, as long as its list may be open */
  FLIGHT_ALL = false, /* every task has its row */
  POINTER_X = 0,
  POINTER_Y = 0;
for (const type of ['pointermove', 'pointerdown', 'pointerup']) document.addEventListener(type, event => ([POINTER_X, POINTER_Y] = [event.clientX, event.clientY]), {capture: true, passive: true});
const isErrand = key => key[0] === '~',
  minuteOf = moment => FLIGHT.first + moment * FLIGHT.every,
  momentAt = time => Math.max(0, Math.min(FLIGHT.moments - 1, Math.floor((time * 60 - FLIGHT.first) / FLIGHT.every + 1e-6))),
  minuteText = minute => `${shortDate(dayOfHour(wallHour(minute / 60) + 1e-6))}, ${clockTime(wallHour(minute / 60))}`,
  pieceAt = (task, moment) => task.pieces.find(([, a, b]) => moment >= a && moment < b),
  /* of [a task, from, to, from, to ...] those tasks that have this moment in it */
  keysAt = (tasks, moment) => (tasks || []).filter(([, ...at]) => at.some((from, i) => i % 2 === 0 && moment >= from && moment < at[i + 1])).map(([key]) => key),
  workingAt = moment => Object.fromEntries(Object.entries(FLIGHT.working || {}).map(([agent, tasks]) => [agent, keysAt(tasks, moment)])),
  /* an errand is called what its agent wrote for this page, and without such a line it has its agent and its time */
  errandName = task => task.line || `Errand${task.agents.length ? ' of ' + agentName(task.agents[0]) : ', agent not known'}`,
  errandText = task => errandName(task) + (task.line ? '' : ', ' + dateAndTime(task.began_at)),
  NO_END = 'no end recorded',
  flightName = task =>
    task.code ? html`<span>${task.code}</span> ${TICKET_BY_CODE[task.code]?.name}` : html`${task.no_end_recorded ? html`<span>No end</span> ` : NOTHING}${errandText(task)}`, // before the name, which is cut off where it is too long
  flightNameText = task => (task.code ? `${task.code} ${TICKET_BY_CODE[task.code]?.name || ''}` : errandText(task) + (task.no_end_recorded ? ', ' + NO_END : ''));
function takeFlight(answer) {
  const tasks = answer.tasks.map(task => {
      const pieces = [];
      for (let i = 0, at = task.begins; i < task.pieces.length; i += 2) pieces.push([task.pieces[i], at, (at += task.pieces[i + 1])]);
      return {...task, key: task.code || task.errand, pieces};
    }),
    counts = MINUTE_KINDS.map(() => new Array(answer.moments).fill(0)),
    totals = new Array(answer.moments).fill(0);
  for (const task of tasks)
    for (const [status, a, b] of task.pieces)
      for (let i = a; i < b; i++) {
        counts[status][i]++;
        totals[i]++;
      }
  FLIGHT = {...answer, tasks, counts, totals, top: evenStep(Math.max(1, ...totals), 'count') * 2};
}
/* the first graph: at each moment the statuses lie on top of each other, tests at the bottom and what lies still at the top */
function flightAreas(zoom, width, height) {
  const {first, every, moments, counts, top} = FLIGHT,
    pixels = width / ((zoom.b - zoom.a) * 60),
    each = Math.max(1, Math.round((FLIGHT_STEPS.find(s => s >= every && s * pixels >= 2) || 1440) / every)), // between two drawn moments
    drawn = [];
  zoom.each = each * every;
  /* counted back from the last moment, which is always drawn */
  for (let i = (moments - 1) % each; i < moments; i += each)
    if (minuteOf(i + each) >= zoom.a * 60 && minuteOf(i) <= zoom.b * 60) drawn.push(i);
  const xAt = moment => ((first + moment * every - zoom.a * 60) * pixels).toFixed(1),
    yAt = value => (100 - (value / top) * 100).toFixed(2),
    heights = drawn.map(() => 0);
  const areas = FLIGHT_KINDS.map(status => {
    const below = [...heights];
    drawn.forEach((i, n) => (heights[n] += counts[status][i]));
    if (heights.every((v, n) => v === below[n])) return NOTHING;
    const edge = (values, n) => `${xAt(drawn[n])} ${yAt(values[n])}L${xAt(Math.min(moments, drawn[n] + each))} ${yAt(values[n])}`,
      back = (values, n) => `${xAt(Math.min(moments, drawn[n] + each))} ${yAt(values[n])}L${xAt(drawn[n])} ${yAt(values[n])}`,
      places = drawn.map((_, n) => n);
    return html`<path style="${fill(status, 'ha-fa')}" d="M${places.map(n => edge(heights, n)).join('L')}L${places.reverse().map(n => back(below, n)).join('L')}Z"/>`;
  });
  return html`${hatching('ha-fa', height / 100)}${areas}`;
}
/* the second one: a row for each task, all pieces of one status in one path */
const flightRows = () => (FLIGHT_ALL ? FLIGHT.tasks : FLIGHT.tasks.slice(0, FLIGHT_ROWS));
function flightStrips(zoom, width, height, underItsName) {
  const pixels = width / ((zoom.b - zoom.a) * 60),
    paths = MINUTE_KINDS.map(() => []),
    [top, high] = underItsName ? [0.64, 0.24] : [0.2, 0.6];
  flightRows().forEach((task, row) => {
    for (const [status, a, b] of task.pieces) {
      const left = Math.max(0, (minuteOf(a) - zoom.a * 60) * pixels),
        right = Math.min(width, (minuteOf(b) - zoom.a * 60) * pixels);
      if (right > 0 && left < width) paths[status].push(`M${left.toFixed(1)} ${row + top}h${Math.max(0.7, right - left).toFixed(1)}v${high}H${left.toFixed(1)}z`);
    }
  });
  return html`${hatching('ha-fs', height / flightRows().length)}${paths.map((path, status) => (path.length ? html`<path style="${fill(status, 'ha-fs')}" d="${path.join('')}"/>` : NOTHING))}`;
}
const flightTask = element => {
  const box = element.getBoundingClientRect(),
    rows = flightRows();
  return rows[Math.max(0, Math.min(rows.length - 1, Math.floor(((POINTER_Y - box.top) / box.height) * rows.length)))];
};
/* the status under the pointer, or null above all of them */
function flightStatus(element, moment) {
  const box = element.getBoundingClientRect();
  let value = ((box.bottom - POINTER_Y) / box.height) * FLIGHT.top;
  return FLIGHT_KINDS.find(status => (value -= FLIGHT.counts[status][moment]) < 0) ?? null;
}
function flightZoom() {
  const lo = FLIGHT.first / 60,
    hi = minuteOf(FLIGHT.moments) / 60,
    old = ZOOMS.flight;
  ZOOMS.flight = {
    lo,
    hi,
    a: old && !showsEverything(old) ? Math.max(lo, Math.min(old.a, hi - 1e-3)) : lo,
    b: old && !showsEverything(old) ? Math.min(hi, Math.max(old.b, lo + 1e-3)) : hi,
    each: FLIGHT.every,
    first: () => ZOOMS.flight.b - 1e-3,
    paint() {
      const area = find('#fa'),
        strips = find('#fs');
      if (!area) return;
      const width = area.clientWidth || 600,
        wide = strips.clientWidth || 600,
        rows = flightRows().length;
      find('svg', area).setAttribute('viewBox', `0 0 ${width} 100`);
      put(find('svg', area), flightAreas(this, width, area.clientHeight || 230));
      find('svg', strips).setAttribute('viewBox', `0 0 ${wide} ${rows}`);
      put(find('svg', strips), flightStrips(this, wide, strips.clientHeight || rows * 26, getComputedStyle(strips).position === 'absolute'));
      put(find('#fax'), timeAxis(this.a, this.b, width));
      put(find('#fsx'), timeAxis(this.a, this.b, wide));
    },
    tip(element, time) {
      const moment = momentAt(time),
        when = minuteText(minuteOf(moment));
      if (element.id === 'fa') {
        const rows = FLIGHT_KINDS.flatMap(status => (FLIGHT.counts[status][moment] ? [[status, FLIGHT.counts[status][moment]]] : [])).reverse();
        return {
          at: minuteOf(moment) / 60,
          html: html`<p>${when}</p><table>${rows.map(([status, n]) => html`<tr><td>${colorMark(status)}${MINUTE_KINDS[status][0]}</td><td>${n}</td></tr>`)}<tr class="tt"><td>In flight</td><td>${FLIGHT.totals[moment]}</td></tr></table>`,
          say: `${when}: ${rows.map(([status, n]) => `${MINUTE_KINDS[status][0]} ${n}`).join(', ')}, in flight together ${FLIGHT.totals[moment]}`
        };
      }
      const task = flightTask(element),
        piece = pieceAt(task, moment),
        rows = flightRows(),
        height = element.clientHeight / rows.length,
        top = rows.indexOf(task) * height,
        mark = find('.zmk', element);
      mark.style.top = top + 'px';
      mark.style.height = height + 'px';
      const name = flightNameText(task),
        span = piece && timeRange(wallHour(minuteOf(piece[1]) / 60), wallHour(minuteOf(piece[2]) / 60)),
        length = piece && (piece[1] && piece[2] < FLIGHT.moments ? '' : 'at least ') + minutesText((piece[2] - piece[1]) * FLIGHT.every); // cut by the chosen days
      return {
        ...(piece ? {range: [minuteOf(piece[1]) / 60, minuteOf(piece[2]) / 60]} : {at: minuteOf(moment) / 60}),
        row: [top, top + height],
        html: piece
          ? html`<p>${name}</p><table><tr><td>${colorMark(piece[0])}${MINUTE_KINDS[piece[0]][0]}</td><td>${length}</td></tr></table><div class="t0">${span}</div>`
          : html`<p>${name}</p><div class="t0">Not in flight on ${when}</div>`,
        say: piece ? `${name}: ${MINUTE_KINDS[piece[0]][0]}, ${span}, ${length}` : `${name}: not in flight on ${when}`
      };
    },
    step: (direction, time) => time + (direction * ZOOMS.flight.each) / 60,
    open(element, time) {
      hideZoomTip();
      if (element.id === 'fs') {
        const {key} = flightTask(element);
        openTicket(key, find(`#fn [data-tk="${quoted(key)}"]`));
        return;
      }
      const moment = momentAt(time);
      FLIGHT_LIST = {moment, status: flightStatus(element, moment)};
      NUMBERS_SHOWN['fl-at'] = flightList(FLIGHT_LIST);
      openPanel('fl-at');
    }
  };
}
/* what the pane shows of one moment. only: the tickets or the errands */
const flightList = ({moment, status, only}) => {
  const there = FLIGHT.tasks.filter(task => (only ? isErrand(task.key) === (only === 'errands') : true) && pieceAt(task, moment));
  return {
    type: 'flight',
    title: only ? `${only === 'errands' ? 'Errands' : 'Tickets'} in flight` : 'In flight',
    text: String(there.length),
    ik: 'fl-count',
    when: minuteText(minuteOf(moment)),
    there,
    moment,
    status
  };
};
function flightListBody({there, moment, status}) {
  const errands = there.filter(task => isErrand(task.key)).length,
    tickets = there.length - errands,
    day = dayOfHour(wallHour(minuteOf(moment) / 60)),
    since = begun => {
      const minute = minuteOf(begun);
      return (begun ? 'since ' : 'since before ') + (dayOfHour(wallHour(minute / 60) + 1e-6) === day ? clockTime(wallHour(minute / 60)) : minuteText(minute));
    },
    working = workingAt(moment),
    isNow = moment === FLIGHT.moments - 1 && FLIGHT.ends_now,
    groups = FLIGHT_KINDS.map(kind => [kind, there.filter(task => pieceAt(task, moment)[0] === kind)]).filter(([, tasks]) => tasks.length);
  groups.sort((a, b) => (b[0] === status) - (a[0] === status)); // the others stay in their order
  return [
    [tickets && `${tickets} ${plural(tickets, 'ticket')}`, errands && `${errands} ${plural(errands, 'errand')}`].filter(Boolean).join(' and '),
    html`${groups.map(
      ([kind, tasks]) =>
        html`<li class="fg">${colorMark(kind)}${MINUTE_KINDS[kind][0]} <b>${tasks.length}</b></li>${tasks.map(
          task =>
            html`<li class="it"><button type="button" class="g" data-tk="${task.key}" data-r=""><span class="nm">${flightName(task)}</span><span class="v">${since(pieceAt(task, moment)[1])}</span>${(task.code || task.line) && task.agents.length ? html`<span class="m"><span>${joinedWords(task.agents.map(agentName))}</span></span>` : NOTHING}${CHEVRON}</button>${whatNext(task.code, kind, keysAt(task.waits_for, moment), working, isNow)}</li>`
        )}`
    )}`
  ];
}
/* an errand has no answer of its own: what is recorded of it stands in its row. Its strip has the chosen days, its numbers have all of them.
   With many days its pieces are right to some minutes only. Its times stand beside the strip, so they say where in these minutes it begins and ends */
function errandOf(key) {
  const task = FLIGHT?.tasks.find(t => t.key === key);
  if (!task) return null;
  const pieces = task.pieces.map(([status, a, b]) => [status, status === BLOCKED_KIND ? 1 : 0, minuteOf(a), minuteOf(b)]),
    chosenFrom = realHour(VIEW.a * 24) * 60,
    chosenTo = minuteOf(FLIGHT.moments - 1) + 1, // the last moment is their last minute
    [began, last] = [task.began_at, task.last_at].map(time => Math.round(realHourOf(time) * 60)),
    end = Math.min(chosenTo, Math.max(last, pieces.at(-1)[3] - FLIGHT.every + 1)), // one of some seconds has its minute too
    days = [];
  pieces[0][2] = Math.max(chosenFrom, Math.min(began, pieces[0][2]));
  pieces.at(-1)[3] = end;
  for (let from = pieces[0][2]; from < end; ) {
    const day = dayOfHour(wallHour(from / 60) + 1e-6),
      to = Math.min(end, Math.round(realHour((day + 1) * 24) * 60));
    days.push({day: isoDate(day), from, to, sums: [], people: [], beside: []});
    from = to;
  }
  return {
    ...task,
    code: key,
    name: errandName(task),
    isErrand: true,
    finished: true,
    start_recorded: false,
    cut: began < chosenFrom,
    history: {
      strip: true,
      days,
      pieces,
      all: {sums: task.sums.map((minutes, kind) => (outsideOfWork(kind) ? 0 : minutes)), people: [task.sums[BLOCKED_KIND]], beside: []},
      people: ['a person'],
      finished: true,
      questions_recorded: task.questions_recorded
    }
  };
}
function errandMarkup(errand) {
  const helpers = [errand.worked && `${errand.worked} worked`, errand.reviewed && `${errand.reviewed} reviewed`].filter(Boolean).join(', '),
    own = errand.sums[TAKEN_KIND] > 0,
    end = errand.no_end_recorded ? NO_END : errand.last_at < DATA.start.until ? dateAndTime(errand.last_at) : 'not yet',
    [historyPart, timePart] = historyAndTime(errand, true, true);
  return html`<div class="ph tkh"><div class="l1">${OPEN_TICKET.list ? html`<button type="button" class="close bk" id="bk">${BACK_ICON}Back to the list</button>` : html`<span></span>`}<button type="button" class="close" data-close>${CLOSE_ICON}Close</button></div>
<h2 id="tt" tabindex="-1">${errand.name}</h2><p class="cd">Work without a ticket.${errand.line ? '' : " What it was about isn't recorded."}</p></div>
<div class="pl" id="tvs">${ticketSection('', 'Who', pairList([['Worked on it', errand.agents.length ? agentName(errand.agents[0]) : NOT_RECORDED], ['Its helpers', helpers || 'none']]))}${ticketSection(
    '',
    'When',
    pairList([
      [own ? 'Taken' : 'First recorded', dateAndTime(errand.began_at)],
      [own ? 'Done' : 'Last recorded', own ? end : dateAndTime(errand.last_at)]
    ])
  )}${ticketSection('hist', 'History', html`${errand.cut ? html`<p class="note5">The strip begins with the chosen days. The numbers are those of the whole errand.</p>` : NOTHING}${historyPart}`)}${ticketSection(
    'time',
    'Time',
    own ? pairList([[MINUTE_KINDS[TAKEN_KIND][0], errand.no_end_recorded ? NO_END : minutesText(errand.sums[TAKEN_KIND])]]) : timePart
  )}</div>`;
}
function flightSection() {
  const answer = DATA.numbers.numbers.in_flight;
  FLIGHT = null;
  if (!answer) return NOTHING; // the server is an older one than this file, in a tab that stayed open
  const since = answer.recorded_from ? dateAndTime(answer.recorded_from) : null;
  DRAWN_INFO.flight = [
    ['What it shows', 'Every ticket that somebody works on and every errand, from its first recorded work to its end. A ticket ends when it is finished, and until then it is in flight also while nobody works on it.'],
    [
      'What an errand is',
      `Work without a ticket: everything in one folder that has no ticket, everything one helper did outside of any folder, or what an agent did itself and recorded. So several errands in one folder are one here, and in the main folder of a project that is always so. It can also be work whose ticket nobody wrote down. The first two go from the first to the last thing that is recorded, because nobody records when they are over. The third goes from the moment the agent took it until it said that it was done. Without that it is here for ${OWN_HOURS} hours, says "${NO_END}" and counts no hours. An errand's name is the line that its agent wrote for this page.`
    ],
    [
      "What isn't in it",
      'What an agent does itself and doesn\'t record. Test runs in no folder. And tickets that were dropped.'
    ],
    ['Work on several tickets', 'It counts for each of them.'],
    ['For which days', 'The chosen days. An agent, a version or a ticket chosen above holds here too. An errand has an agent at most, so with a version or a ticket chosen there are none.'],
    ['Recorded since', since ? `${since}. What was already going on then begins there.` : 'Not recorded yet.']
  ];
  if (!answer.moments) {
    delete ZOOMS.flight;
    return section('flight', 'In flight', [HEAD_NOT_RECORDED], html`<p class="note nrl">Not recorded for these days.${since ? ` Work is recorded since ${since}.` : ''}</p>`);
  }
  takeFlight(answer);
  if (!FLIGHT.tasks.length) {
    delete ZOOMS.flight;
    return section('flight', 'In flight', [{num: html`<span class="off">none</span>`, chg: NO_CHANGE}], html`<p class="note nrl">Nothing was in flight${chosenFilters() ? ' for these filters' : ''}.</p>`);
  }
  flightZoom();
  const last = FLIGHT.moments - 1,
    everyText = FLIGHT.every === 1 ? 'Every minute is counted.' : `With so many days it is counted every ${minutesText(FLIGHT.every)}, and what was shorter can be missing.`;
  DRAWN_INFO['fl-count'] = [
    ['What the height shows', 'How many tickets and errands were in flight at that moment.'],
    [
      'What the colors are',
      `What each of them was doing, the same as in the history of a ticket. It has one status at a time, the first of these that is true: ${ORDER.map(p => lowerFirst(p[0])).join(', ')}, and then the reason why it was idle. Building holds the writing of a plan and of tests too. ${MINUTE_KINDS[TAKEN_KIND][0]}: an errand that an agent does itself. It says that the agent has it, not that it works on it in every minute.`
    ],
    WHY_IDLE,
    WHOSE_TURN,
    ['A click', 'It opens the list of that moment, with the color you clicked first. The list has as many rows as the graph is high there.'],
    ['How often', everyText]
  ];
  DRAWN_INFO['fl-tasks'] = [
    ['What one row is', 'A ticket or an errand, from its first recorded work to its end. Those with the newest work stand on top, and of those the ones that began last.'],
    ['What the colors are', 'The same as in the graph above, at the same time.'],
    ['A click', 'It opens the details.'],
    ['How often', everyText]
  ];
  const headOf = (id, only, lab) => {
      const list = flightList({moment: last, status: null, only});
      return {lab, num: list.there.length ? numberButton(id, list.text, list) : html`<span class="off">none</span>`, chg: NO_CHANGE};
    },
    heads = [headOf('fl-tickets', 'tickets', 'tickets'), headOf('fl-errands', 'errands', 'errands')],
    rows = flightRows(),
    endless = FLIGHT.tasks.filter(task => task.no_end_recorded).length,
    zoomHead = html`<div class="zh"><span class="zt" data-zt="flight"></span>${zoomButtons('flight')}</div>`,
    grid = html`<i class="gl" style="bottom:100%"></i><i class="gl" style="bottom:50%"></i>`,
    keys = 'Plus and minus keys zoom, left and right arrow keys move, Enter opens.';
  if (FLIGHT_LIST && CONTROLS.panel === 'fl-at' && FLIGHT_LIST.moment <= last) NUMBERS_SHOWN['fl-at'] = flightList(FLIGHT_LIST);
  return section(
    'flight',
    'In flight',
    heads,
    html`<figure class="fig flight"><figcaption><span class="ft"><h3>How many, by status</h3>${infoButton('fl-count', 'How many, by status')}</span><span>A click opens the list of that moment</span></figcaption>${explanation('fl-count')}${zoomHead}
<div class="fw"><div class="my" aria-hidden="true"><span>${FLIGHT.top}</span><span>${FLIGHT.top / 2}</span><span>0</span></div><div class="zc" id="fa" data-z="flight" tabindex="0" role="group" aria-label="How many tickets and errands were in flight, by status. ${keys}">${grid}<svg preserveAspectRatio="none" aria-hidden="true"></svg><i class="zcu" hidden></i></div></div><div class="zx" id="fax" aria-hidden="true"></div>
<p class="lgh">On ${minuteText(minuteOf(last))}</p><ul class="lg">${FLIGHT_KINDS.map(status => (FLIGHT.counts[status].some(Boolean) ? html`<li>${colorMark(status)}${MINUTE_KINDS[status][0]} <b>${FLIGHT.counts[status][last]}</b></li>` : NOTHING))}</ul>${endless ? html`<p class="note un">${endless} ${plural(endless, 'errand has', 'errands have')} no recorded end, so ${plural(endless, 'it stands', 'they stand')} here for ${OWN_HOURS} hours.</p>` : NOTHING}</figure>
<figure class="fig flight"><figcaption><span class="ft"><h3>Each ticket and errand</h3>${infoButton('fl-tasks', 'Each ticket and errand')}</span><span>A click opens the details</span></figcaption>${explanation('fl-tasks')}
<div class="fw fr"><ol id="fn">${rows.map(task => html`<li><button type="button" data-tk="${task.key}">${flightName(task)}</button></li>`)}</ol><div class="zc" id="fs" data-z="flight" tabindex="0" role="group" aria-label="The history of each of them, one row each. ${keys}"><svg preserveAspectRatio="none" aria-hidden="true"></svg><i class="zcu" hidden></i><i class="zmk" hidden></i></div></div><div class="zx" id="fsx" aria-hidden="true"></div>
${FLIGHT.tasks.length > FLIGHT_ROWS ? html`<button type="button" class="txt" id="fall">${FLIGHT_ALL ? `Show only the newest ${FLIGHT_ROWS}` : `Show all ${withCommas(FLIGHT.tasks.length)}`}</button>` : NOTHING}</figure>`,
    {small: `on ${minuteText(minuteOf(last))}`}
  );
}

/* ---- time: what the hours of all tickets went into. They are the numbers of the sections below, side by side ---- */
const HISTORY_KIND = {building: 3, reviewing: 4, e2e: 0, unit: 1, other: 2, 'waiting for a place': 5, 'waiting for a person': 6};
const phaseName = phase => ({'': 'Kind not recorded', other: 'Commands without a kind'})[phase] ?? phase[0].toUpperCase() + phase.slice(1);
/* one kind of hours. textOf: the line below whose explanation it shares */
function hoursRow(id, name, entry, group, options = {}) {
  DRAWN_INFO[id] = options.text || infoOf(options.textOf);
  const share = !options.sum && !entry.nr && group.raw ? html`<span class="parts"><span class="cell" data-l="Share">${percentText((entry.raw / group.raw) * 100)}</span></span>` : NOTHING,
    title = options.title || name;
  return row(options.sum ? name : nameSince(name, entry.first === group.first ? null : entry.first), [share, cell(options.button || sumButton(id, entry, title, options.how)), entryChange(entry, options.judge)], {
    cls: options.sum ? 'tot' : '',
    info: id,
    it: title,
    ...(options.kids ? {id: 'k-' + id, kids: options.kids} : {})
  });
}
function hoursSection() {
  const hours = DATA.numbers.numbers.hours;
  if (!hours) return NOTHING; // the server is an older one than this file, in a tab that stayed open
  const together = numberEntry(hours.together, 'hours'),
    nothing = emptySection('hours', 'Time', 'Hours', together);
  if (nothing) return nothing;
  const work = entryOf('time', 'hours'),
    running = entryOf('running', 'hours'),
    waiting = numberEntry(hours.waiting, 'hours'),
    howWork = 'Hours an agent worked, counted on the day of the work.',
    howRunning = 'Time a test run took, without the waiting.',
    howPlace = 'Time a test run waited in the queue before it began.';
  const kinds = hours.kinds
    .map(kind => {
      const [name, color] = MINUTE_KINDS[HISTORY_KIND[kind.name]] || ['Waiting for another agent', '--c6'];
      return {name, c: color, e: numberEntry(kind, 'hours')};
    })
    .filter(kind => !kind.e.nr);
  splitToSum(
    together,
    kinds.map(kind => kind.e)
  );
  makeChart('c-hours', {title: 'Where the time goes', unit: 'hours', tot: together, parts: kinds});
  const workParts = splitToSum(
      work,
      WORK_STEPS.map(([k]) => entryOf('time', 'hours', k))
    ),
    runningParts = splitToSum(
      running,
      TEST_KINDS.map(([k]) => entryOf('running', 'hours', k))
    ),
    person = questionEntry('blocked'),
    agent = questionEntry('agents_wait'),
    waitingParts = splitToSum(waiting, [...TEST_KINDS.map(([k]) => entryOf('waiting', 'hours', k)), person, agent]);
  /* the last kind of tests is a mixture, so it opens into what the install calls each of them */
  const testRows = (which, group, parts, named, options) =>
    TEST_KINDS.map(([kind, name], i) => {
      const id = `hours-${which}-${kind}`,
        phases = kind === 'other' ? partsOf(which + '_others').map(phase => [phase, entryOf(which + '_others', 'hours', phase)]) : [];
      phases.sort((a, b) => b[1].raw - a[1].raw);
      splitToSum(
        parts[i],
        phases.map(([, entry]) => entry)
      );
      return hoursRow(id, named(name), parts[i], group, {
        ...options,
        textOf: 'ts-' + kind,
        kids: phases.length
          ? phases.map(([phase, entry]) =>
              hoursRow(`${id}-${phase}`, phaseName(phase), entry, group, {
                ...options,
                title: `${named(name)}, ${lowerFirst(phaseName(phase))}`,
                text: [
                  phase === 'other'
                    ? "Runs whose command fits none of the kinds in this install's settings, so nobody can tell what they checked."
                    : phase
                      ? `The runs that this install's settings call "${phase}".`
                      : 'Runs that were saved without their kind.',
                  FIXED_INFO['ts-other'][1],
                  'All other kinds of tests.',
                  FIXED_INFO['ts-other'][3]
                ]
              })
            )
          : null
      });
    });
  const waitingButton = id =>
      waiting.nr
        ? NOT_RECORDED
        : numberButton(id, entryText(waiting), {
            type: 'kinds',
            title: 'Waiting',
            how: 'For a free place to test, for a person, and for another agent.',
            items: [...TEST_KINDS.map(([, name], i) => [placeFor(name), waitingParts[i]]), ['Blocked on a person', person], ['Waiting for another agent', agent]],
            cg: () => entryChange(waiting, 'less', 1)
          }),
    placeFor = name => 'For a free place: ' + name;
  const missing = missingParts([
    {name: 'waiting for a person', first: person.first},
    {name: 'for another agent', first: agent.first}
  ]);
  return section(
    'hours',
    'Time',
    [
      {lab: 'working', num: sumButton('h-hours-work', work, 'Working', howWork), chg: entryChange(work, null, 1)},
      {lab: 'tests running', num: sumButton('h-hours-run', running, 'Tests running', howRunning), chg: entryChange(running, null, 1)},
      {lab: 'waiting', num: waitingButton('h-hours-wait'), chg: entryChange(waiting, 'less', 1)}
    ],
    [
      html`<p class="note">Several agents and tests run at the same time, so these hours are longer than the clock.</p>`,
      html`<div class="row head"><div class="name"></div><span class="parts"><span class="cell">Share of <br>its group</span></span><span class="cell" style="grid-column:4">Hours</span></div>`,
      html`<div class="grp">${hoursRow('hours-work', 'Working', work, work, {sum: true, textOf: 's4', how: howWork})}${WORK_STEPS.map(([kind, name], i) => hoursRow('hours-work-' + kind, name, workParts[i], work, {textOf: 'at-' + kind, how: howWork, judge: kind === 'repairs' ? 'less' : null}))}</div>`,
      html`<div class="grp">${hoursRow('hours-run', 'Tests running', running, running, {sum: true, textOf: 'ts-r', how: howRunning})}${testRows('running', running, runningParts, name => name, {how: howRunning})}</div>`,
      html`<div class="grp">${hoursRow('hours-wait', html`Waiting${missing}`, waiting, waiting, {sum: true, text: FIXED_INFO['hours-wait'], title: 'Waiting', button: waitingButton('hours-wait'), judge: 'less'})}${testRows('waiting', waiting, waitingParts, placeFor, {how: howPlace, judge: 'less'})}${hoursRow('hours-person', 'Blocked on a person', person, waiting, {textOf: 'bl-all', how: 'From the question until the answer, day and night.', judge: 'less'})}${hoursRow('hours-agent', 'Waiting for another agent', agent, waiting, {textOf: 'agw', how: 'From the question until the answer.', judge: 'less'})}</div>`,
      leftOutNotes(running)
    ],
    {first: together.first, last: together.last, cls: 'bl', ch: 'c-hours', figs: figures('c-hours')}
  );
}

/* ---- lines of code ---- */
const LINE_KINDS = [
  ['implementation', 'Implementation', 'impl'],
  ['penetration testing', 'Security tests', 'pen'],
  ['e2e tests', 'e2e tests', 'e2e'],
  ['unit tests', 'Unit tests', 'unit']
];
function linesSection() {
  const how = 'New lines, counted on the day of their commit.',
    all = entryOf('lines', 'lines'),
    nothing = emptySection('s2', 'Lines of code', 'Lines', all);
  if (nothing) return nothing;
  const kinds = splitToSum(
    all,
    LINE_KINDS.map(([k]) => entryOf('lines', 'lines', k))
  );
  makeChart('c-lines', {
    title: 'Lines of code',
    unit: 'lines',
    word: 'lines',
    tot: all,
    parts: LINE_KINDS.map(([k, l], i) => ({name: l, c: COLORS[k], e: kinds[i]}))
  });
  const rows = [
    LINE_KINDS.map(([, l, id], i) => sumRow(l, 'ln-' + id, kinds[i], {title: 'Lines of code, ' + l, how})),
    html`<div class="apart">${sumRow('Documents and plans, counted apart', 'ln-docs', entryOf('lines_documents', 'lines'), {title: 'Lines in documents and plans', how: 'Not part of the lines of code. ' + how})}${sumRow('Deleted lines', 'ln-del', entryOf('lines_deleted', 'lines'), {how: 'Not part of the lines of code. Counted on the day of their commit.'})}${VIEW.versions.size || VIEW.tickets.size ? sumRow('No ticket named', 'ln-none', entryOf('lines_no_ticket', 'lines'), {title: 'Lines, no ticket named', how: 'Not part of the lines of code above, because nobody can say which version they belong to. ' + how, row: {cls: 'gr'}}) : NOTHING}</div>`
  ];
  return section('s2', 'Lines of code', [{num: sumButton('h-lines', all, 'Lines of code', how), chg: entryChange(all, null, 1)}], rows, {
    first: all.first,
    last: all.last,
    ch: 'c-lines',
    figs: figures('c-lines')
  });
}

/* ---- tokens ---- */
const TOKEN_STEPS = {plan: 'Plan', code: 'Code', review: 'Review', tests: 'Tests'};
function tokensSection() {
  const how = 'Counted on the day the step began.',
    by = CONTROLS.by,
    all = entryOf('tokens_by_' + by, 'tokens'),
    nothing = emptySection('s3', 'Tokens', 'Tokens', all);
  if (nothing && !all.nr) return nothing;
  if (entryOf('tokens_by_step', 'tokens').nr) return nothing;
  const choice = html`<div class="seg" role="radiogroup" aria-label="Look at the tokens">${[
    ['step', 'By step'],
    ['agent', 'By agent'],
    ['model', 'By model']
  ].map(
    ([k, l]) => html`<button type="button" role="radio" aria-checked="${String(by === k)}" tabindex="${by === k ? 0 : -1}" data-by="${k}">${l}</button>`
  )}</div>`;
  if (all.nr) return section('s3', 'Tokens', [HEAD_NOT_RECORDED], [choice, notRecordedNote('Tokens by ' + by, all.first, all.last)], {cls: 'tk'});
  const [newOnes, readAgain] = splitToSum(all, [entryOf('new_by_' + by, 'tokens'), entryOf('read_by_' + by, 'tokens')]),
    known = {step: Object.keys(TOKEN_STEPS), agent: AGENTS, model: DATA.start.models}[by],
    keys =
      by === 'model' ? ordered('tokens_by_model', known) : by === 'agent' ? [...known, ...partsOf('tokens_by_agent').filter(x => !known.includes(x))] : known;
  const groups = keys.map((key, index) => ({
    k: key,
    l: by === 'step' ? TOKEN_STEPS[key] : by === 'agent' ? agentName(key) : modelName(key),
    c: by === 'step' ? COLORS[key] : colorInLine(known, key),
    info: by === 'step' ? 'tk-' + key : 'tk' + index,
    e: entryOf('tokens_by_' + by, 'tokens', key),
    a: entryOf('new_by_' + by, 'tokens', key),
    b: entryOf('read_by_' + by, 'tokens', key)
  }));
  groups.forEach(group => {
    if (by === 'agent')
      DRAWN_INFO[group.info] = [
        `All tokens ${group.l} used on tickets.`,
        FIXED_INFO['tk-b'][1],
        'Tokens used outside of tickets, for example for talking in Slack.',
        FIXED_INFO['tk-b'][3]
      ];
    if (by === 'model')
      DRAWN_INFO[group.info] = [
        `All tokens used with the model ${group.l}. ${MODEL_WORDS[group.k.match(/opus|sonnet|haiku/)?.[0]] || ''}`,
        FIXED_INFO['tk-b'][1],
        'Tokens used outside of tickets.',
        `Whole days from ${longDate(all.first)}.`
      ];
  });
  splitToSum(
    newOnes,
    groups.map(g => g.a)
  );
  splitToSum(
    readAgain,
    groups.map(g => g.b)
  );
  groups.forEach(group => {
    group.e.n = group.a.n + group.b.n;
    group.e.q = all.q;
  });
  makeChart('c-tok', {title: 'Tokens by ' + by, unit: 'tokens', tot: all, parts: groups.filter(g => !g.e.nr).map(g => ({name: g.l, c: g.c, e: g.e}))});
  const pairOfCells = (a, b) => html`<span class="parts"><span class="cell" data-l="New">${a}</span><span class="cell" data-l="Read again">${b}</span></span>`;
  const threeNumbersRow = (id, info, title, name, both, newOnes, readAgain, look = '') =>
    row(
      name,
      [
        pairOfCells(sumButton(id + '-n', newOnes, title + ', new', how), sumButton(id + '-c', readAgain, title + ', read again from the cache', how)),
        cell(sumButton(id, both, title, how)),
        entryChange(both)
      ],
      {cls: look, info, it: title}
    );
  const rows = [
    choice,
    figures('c-tok'),
    html`<div class="row head"><div class="name"></div><span class="parts"><span class="cell">New${infoButton('tk-n', 'New')}</span><span class="cell"><span>Read again <br>from the cache</span>${infoButton('tk-c', 'Read again from the cache')}</span></span><span class="cell" style="grid-column:5">Both${infoButton('tk-b', 'Both')}</span></div>${explanation('tk-n')}${explanation('tk-c')}${explanation('tk-b')}`,
    groups.map((group, i) => threeNumbersRow('tk' + i, group.info, 'Tokens, ' + group.l, partSince(group.l, group.e, all), group.e, group.a, group.b)),
    threeNumbersRow('tk-all', 'tk-all', 'Tokens', 'Together', all, newOnes, readAgain, 'tot'),
    by === 'step' ? html`<p class="note">Code includes the repairs after a "no". Tests include the security review.</p>` : NOTHING,
    leftOutNotes(all)
  ];
  /* for each finished task: only tasks recorded from their first step on */
  const perTask = DATA.numbers.numbers.for_a_task,
    rowOptions = {info: 'tkt'};
  let perTaskRow;
  if (!perTask) perTaskRow = row('Per finished task', [cell(NOT_RECORDED), NO_CHANGE], rowOptions);
  else if (!perTask.of) perTaskRow = row('Per finished task', [html`<span class="val off">none finished</span>`, NO_CHANGE], rowOptions);
  else {
    const average = k => ({raw: perTask[k] / perTask.of, unit: 'tokens'}),
      both = average('tokens'),
      newOnes = average('new'),
      readAgain = average('read'),
      leftOut = perTask.left_out.reduce((s, x) => s + x.count, 0),
      before = perTask.before;
    both.q = UNITS.tokens.q(both.raw);
    both.n = Math.round(both.raw / both.q);
    splitToSum(both, [newOnes, readAgain]);
    const text =
      'All the work on tasks finished in these dates.' +
      (leftOut
        ? ` ${leftOut} ${plural(leftOut, 'task')} begun before ${shortDate(dayNumber(perTask.first))} ${plural(leftOut, 'is', 'are')} left out, because ${plural(leftOut, 'its', 'their')} first steps were not recorded.`
        : '');
    const taskChange = top =>
        change(both.raw, before && before.of ? before.tokens / before.of : null, {
          unit: 'tokens',
          cmp: !!before,
          why: whyNot({first: dayNumber(perTask.first)}),
          now: entryText(both),
          top
        }),
      averageButton = (id, entry, which, title) =>
        numberButton(id, entryText(entry), {
          type: 'avg',
          items: perTask.codes.map(([code, n, c]) => ({code, v: which === 'new' ? n : which === 'read' ? c : n + c})),
          raw: perTask[which],
          cnt: perTask.of,
          title: title,
          how: text,
          cg: id === 'tkt' ? () => taskChange(1) : null
        });
    perTaskRow = row(
      'Per finished task',
      [
        pairOfCells(
          averageButton('tkt-n', newOnes, 'new', 'Tokens per finished task, new'),
          averageButton('tkt-c', readAgain, 'read', 'Tokens per finished task, read again from the cache')
        ),
        cell(averageButton('tkt', both, 'tokens', 'Tokens per finished task')),
        taskChange()
      ],
      rowOptions
    );
  }
  return section(
    's3',
    'Tokens',
    [{num: sumButton('h-tok', all, 'Tokens', how), chg: entryChange(all, null, 1)}],
    [rows, html`<div class="apart">${perTaskRow}</div>`],
    {
      first: all.first,
      last: all.last,
      cls: 'tk',
      ch: 'c-tok'
    }
  );
}

/* ---- agentic time ---- */
const WORK_STEPS = [
  ['planning', 'Planning'],
  ['implementation', 'Implementation'],
  ['review', 'Review'],
  ['repairs', 'Repairs after a "no"'],
  ['attack', 'Security review'],
  ['writing tests', 'Writing tests'],
  ['not recorded', 'Step not recorded']
];
function timeSection() {
  const how = 'Hours an agent worked, counted on the day of the work.',
    all = entryOf('time', 'hours'),
    nothing = emptySection('s4', 'Agentic time', 'Step times', all);
  if (nothing) return nothing;
  const steps = WORK_STEPS.map(([k, l]) => [k, l, entryOf('time', 'hours', k)]).filter(([k, , e]) => k !== 'not recorded' || e.raw || e.prev);
  splitToSum(
    all,
    steps.map(s => s[2])
  );
  makeChart('c-time', {
    title: 'Agentic time by step',
    unit: 'hours',
    tot: all,
    parts: steps.filter(([, , e]) => !e.nr).map(([k, l, e]) => ({name: l, c: COLORS[k], e}))
  });
  const together = DATA.numbers.numbers.together,
    now = together.now,
    before = together.before,
    averageOf = x => (x && x.of ? x.sum / x.of : null),
    name = 'Agents working at the same time';
  let togetherRow;
  if (!now) togetherRow = row(name, [cell(NOT_RECORDED), NO_CHANGE], {info: 'ag'});
  else if (!now.of) togetherRow = row(name, [html`<span class="val off">nobody worked</span>`, NO_CHANGE], {info: 'ag'});
  else {
    const reason = whyNot({first: dayNumber(together.first)}),
      averageChange = top => change(averageOf(now), averageOf(before), {unit: 'rounds', cmp: !!before, why: reason, top}),
      mostChange = top => change(now.most, before && before.of ? before.most : null, {unit: 'count', cmp: !!before, why: reason, top}),
      inWords = x => (x.of ? `${averageOf(x).toFixed(1)} on average, ${x.most} at most` : 'nobody worked');
    const averageButton = suffix =>
        numberButton('ag-avg' + suffix, averageOf(now).toFixed(1), {
          type: 'agavg',
          ask: ['together'],
          title: 'Agents at the same time, on average',
          cg: () => averageChange(1)
        }),
      mostButton = suffix =>
        numberButton('ag-max' + suffix, String(now.most), {
          type: 'agmax',
          ask: ['together'],
          title: 'Agents at the same time, at most',
          cg: () => mostChange(1)
        });
    togetherRow = row(name, html`<span class="sum">${averageButton('s')} on average, ${mostButton('s')} at most</span>`, {
      id: 'k-ag',
      info: 'ag',
      vs: before ? comparedText(inWords(now), inWords(before)) : nothingToCompare(reason),
      kids: [
        row('On average, while somebody worked', [cell(averageButton('')), averageChange()], {info: 'ag-avg'}),
        row('At most', [cell(mostButton('')), mostChange()], {info: 'ag-max'})
      ]
    });
  }
  return section(
    's4',
    'Agentic time',
    [{num: sumButton('h-time', all, 'Agentic time', how), chg: entryChange(all, null, 1)}],
    [
      steps.map(([k, l, e]) => sumRow(partSince(l, e, all), 'at-' + k, e, {title: 'Agentic time, ' + l, judge: k === 'repairs' ? 'less' : null, how})),
      html`<div class="apart">${togetherRow}</div>`
    ],
    {first: all.first, last: all.last, ch: 'c-time', figs: figures('c-time')}
  );
}

/* a share. answer: {good, of, before: the same for the days before} */
function share(id, answer, first, title, how, ask, unitword) {
  if (!answer || answer.of == null) return {num: NOT_RECORDED, chg: () => NO_CHANGE};
  if (!answer.of) return {num: html`<span class="off">none in these dates</span>`, chg: () => NO_CHANGE};
  const percent = (answer.good / answer.of) * 100,
    before = answer.before,
    changeOf = top =>
      change(percent, before && before.of ? (before.good / before.of) * 100 : null, {unit: 'points', judge: 'more', cmp: !!before, why: whyNot({first}), top});
  return {
    num: numberButton(id, percentText(percent), {type: 'pct', ask, k: answer.good, n: answer.of, title, how, unitword, cg: () => changeOf(1)}),
    chg: changeOf
  };
}

/* ---- tests ---- */
const TEST_KINDS = [
  ['e2e', 'e2e'],
  ['unit', 'Unit'],
  ['phones', 'Phones'],
  ['attacks', 'Security tests'],
  ['other', 'Other checks']
];
function testsSection() {
  const howWaiting = 'Time a test run waited in the queue before it began.',
    howRunning = 'Time a test run took, without the waiting.',
    waiting = entryOf('waiting', 'hours'),
    running = entryOf('running', 'hours'),
    nothing = emptySection('s5', 'Tests', 'Test times', running);
  if (nothing) return nothing;
  const waitingParts = splitToSum(
      waiting,
      TEST_KINDS.map(([k]) => entryOf('waiting', 'hours', k))
    ),
    runningParts = splitToSum(
      running,
      TEST_KINDS.map(([k]) => entryOf('running', 'hours', k))
    );
  [
    ['c-wait', 'Waiting in the queue', waiting, waitingParts],
    ['c-run', 'Running', running, runningParts]
  ].forEach(([id, title, tot, entries]) =>
    makeChart(id, {title, unit: 'hours', tot, parts: TEST_KINDS.map(([k, l], i) => ({name: l, c: COLORS[k], e: entries[i]}))})
  );
  const testRow = (name, id, waited, ran, look = '') => {
    const waitedChange = entryChange(waited, 'less'),
      ranChange = entryChange(ran);
    return row(
      name,
      html`<span class="pair"><span class="cell" data-l="Waiting">${sumButton(id + '-w', waited, 'Waiting in the queue, ' + name, howWaiting)}</span>${waitedChange}</span><span class="pair"><span class="cell" data-l="Running">${sumButton(id + '-r', ran, 'Running, ' + name, howRunning)}</span>${ranChange}</span>`,
      {cls: 't ' + look, info: id, vs: comparedOf([waitedChange, ranChange], ['Waiting', 'Running']), it: name === 'Other checks' ? name : name + ' tests'}
    );
  };
  const answer = DATA.numbers.numbers.green,
    first = answer.first == null ? null : dayNumber(answer.first),
    greenShare = share(
      'green',
      answer,
      first,
      'Green the first time',
      'First runs only. Repeated runs and tests with a mistake planted on purpose are not counted here.',
      ['green'],
      'first runs were green'
    );
  const rows = [
    html`<div class="row t head"><div class="name"></div><span class="pair"><span class="cell"><span>Waiting <br>in the queue</span>${infoButton('ts-w', 'Waiting in the queue')}</span><span></span></span><span class="pair"><span class="cell">Running${infoButton('ts-r', 'Running')}</span><span></span></span></div>${explanation('ts-w')}${explanation('ts-r')}`,
    TEST_KINDS.map(([k, l], i) => testRow(l, 'ts-' + k, waitingParts[i], runningParts[i])),
    testRow('Together', 'ts-all', waiting, running, 'tot'),
    html`<div class="apart">${row('Green the first time', [cell(greenShare.num), greenShare.chg()], {info: 'green'})}${sumRow('Runs that had to be repeated', 'rep', entryOf('repeats', 'count'), {judge: 'less', how: 'Runs started again because the one before was not green.'})}</div>`,
    leftOutNotes(running),
    leftOutNotes(entryOf('repeats', 'count'))
  ];
  return section(
    's5',
    'Tests',
    [
      {lab: 'waiting', num: sumButton('h-wait', waiting, 'Tests, waiting in the queue', howWaiting), chg: entryChange(waiting, 'less', 1)},
      {lab: 'running', num: sumButton('h-run', running, 'Tests, running', howRunning), chg: entryChange(running, null, 1)}
    ],
    rows,
    {first: running.first, cls: 'ts', ch: 'c-wait', cap: 'Waiting in the queue, all tests added up', figs: figures('c-wait', 'c-run')}
  );
}

/* ---- blocked time ---- */
const personName = person => person || 'Person not known';
function blockedSection() {
  const howAllHours = 'From the question until the answer, day and night.',
    howWorkingHours = person => `Only the part of the waiting that falls into ${person ? person + "'s" : 'their'} working hours.`,
    all = questionEntry('blocked'),
    nothing = emptySection('s6', 'Blocked time', 'Questions', all);
  if (nothing) return nothing;
  const working = entryOf('blocked_working', 'hours'),
    people = ordered('blocked', DATA.start.people),
    allParts = splitToSum(
      all,
      people.map(p => entryOf('blocked', 'hours', p))
    ),
    workingParts = splitToSum(
      working,
      people.map(p => entryOf('blocked_working', 'hours', p))
    );
  makeChart('c-bl', {
    title: 'Blocked time by person, all hours',
    unit: 'hours',
    tot: all,
    parts: people.map((p, i) => ({name: personName(p), c: colorInLine(DATA.start.people, p), e: allParts[i]}))
  });
  people.forEach(
    (person, i) =>
      (DRAWN_INFO['bl-' + i] = [
        `How long agents waited for an answer from ${personName(person)}, from the question to the answer.`,
        FIXED_INFO['bl-all'][1],
        'Questions to other people, and waiting for another agent.',
        FIXED_INFO['bl-all'][3]
      ])
  );
  const blockedRow = (name, id, inWorkingHours, allHours, look = '') =>
    row(
      name,
      [
        html`<span class="parts"><span class="cell" data-l="In working hours">${sumButton(id + '-w', inWorkingHours, 'Blocked time, ' + name + ', working hours', howWorkingHours(look ? '' : name))}</span></span>`,
        cell(sumButton(id, allHours, 'Blocked time, ' + name, howAllHours)),
        entryChange(allHours, 'less')
      ],
      {cls: look, info: id}
    );
  const oldest = DATA.numbers.numbers.oldest,
    oldestName = 'The oldest question still open' + (endsAtLastDay() ? '' : ' on ' + shortDate(VIEW.b));
  const oldestRow = !oldest
    ? row(oldestName, [cell(NOT_RECORDED), NO_CHANGE], {info: 'oldest'})
    : !oldest.length
      ? row(oldestName, [html`<span class="val off">none open</span>`, NO_CHANGE], {info: 'oldest'})
      : row(
          html`${oldestName}<span class="oldq">${personName(oldest[0].person)}, asked ${shortDate(dayNumber(oldest[0].day))}</span>`,
          [cell(numberButton('oldest', durationText(oldest[0].seconds / 3600), {type: 'oldest', items: oldest, title: oldestName})), NO_CHANGE],
          {info: 'oldest', it: oldestName}
        );
  const rows = [
    html`<div class="row head"><div class="name"></div><span class="parts"><span class="cell"><span>Only their <br>working hours</span>${infoButton('bl-w', 'Only their working hours')}</span></span><span class="cell" style="grid-column:4">All hours${infoButton('bl-a', 'All hours')}</span></div>${explanation('bl-w')}${explanation('bl-a')}`,
    people.map((p, i) => blockedRow(personName(p), 'bl-' + i, workingParts[i], allParts[i])),
    blockedRow('Together', 'bl-all', working, all, 'tot'),
    html`<p class="note">Added up over all tickets.</p>`,
    leftOutNotes(working),
    html`<div class="apart">${oldestRow}${sumRow('Waiting for another agent', 'agw', entryOf('agents_wait', 'hours'), {judge: 'less', how: 'Not part of the blocked time above, which counts people only.'})}</div>`
  ];
  return section('s6', 'Blocked time', [{num: sumButton('h-bl', all, 'Blocked time, all hours', howAllHours), chg: entryChange(all, 'less', 1)}], rows, {
    first: all.first,
    last: all.last,
    cls: 'bl',
    ch: 'c-bl',
    figs: figures('c-bl')
  });
}

/* ---- quality ---- */
function qualitySection() {
  const accepted = DATA.numbers.numbers.accepted,
    first = accepted.first == null ? null : dayNumber(accepted.first),
    reviewsMissing = !accepted.all,
    howAccepted = 'Accepted means the first review said yes. Counted on the day of the yes.',
    howReported = 'Counted on the day the bug was reported.';
  const acceptedShare = (id, which, title) =>
      share(id, accepted[which], first, title, howAccepted, ['accepted', which === 'all' ? null : which], 'were accepted the first time'),
    qualityRow = (name, shown, options, info) => row(name, [cell(shown.num), shown.chg()], {info, ...options}),
    rows = [];
  if (!reviewsMissing) {
    rows.push(
      qualityRow(
        'Accepted the first time',
        acceptedShare('q-all', 'all', 'Plans and code accepted the first time'),
        {
          id: 'k-acc',
          kids: [
            qualityRow('Plans', acceptedShare('q-plan', 'plan', 'Plans accepted the first time'), {it: 'Plans accepted the first time'}, 'q-plan'),
            qualityRow('Code', acceptedShare('q-code', 'code', 'Code accepted the first time'), {it: 'Code accepted the first time'}, 'q-code')
          ]
        },
        'q-all'
      )
    );
    const roundsUntilYes = (id, which, title) => {
      const answer = accepted[which],
        before = answer.before;
      if (!answer.of) return {num: html`<span class="off">none in these dates</span>`, chg: () => NO_CHANGE};
      const changeOf = top =>
        change(answer.rounds / answer.of, before && before.of ? before.rounds / before.of : null, {
          unit: 'rounds',
          judge: 'less',
          cmp: !!before,
          why: whyNot({first}),
          top
        });
      return {
        num: numberButton(id, (answer.rounds / answer.of).toFixed(1), {
          type: 'rounds',
          ask: ['accepted', which === 'all' ? null : which],
          sum: answer.rounds,
          cnt: answer.of,
          title: title,
          how: 'One round means yes at the first review.',
          cg: () => changeOf(1)
        }),
        chg: changeOf
      };
    };
    rows.push(
      qualityRow(
        'Rounds until the yes, on average',
        roundsUntilYes('q-r', 'all', 'Rounds until the yes'),
        {
          id: 'k-rnd',
          kids: [
            qualityRow('Plans', roundsUntilYes('q-rp', 'plan', 'Rounds until the yes, plans'), {it: 'Rounds until the yes, plans'}, 'q-rp'),
            qualityRow('Code', roundsUntilYes('q-rc', 'code', 'Rounds until the yes, code'), {it: 'Rounds until the yes, code'}, 'q-rc')
          ]
        },
        'q-r'
      )
    );
  }
  const mistakes = entryOf('mistakes', 'count'),
    finders = [
      ['expert', 'By the expert'],
      ['attack', 'By the security review'],
      ['tests', 'By tests']
    ],
    mistakeParts = splitToSum(
      mistakes,
      finders.map(([b]) => entryOf('mistakes', 'count', b))
    );
  /* a "no" without a number means at least one mistake, so "more" or "fewer" would say something false */
  const numberMissing = {expert: 'reviews without a number', attack: 'attacks without a number'},
    missing = [...mistakes.left.map(x => x.why), ...DATA.numbers.numbers.mistakes.left_out_before];
  finders.forEach(([finder], index) => {
    if (missing.includes(numberMissing[finder]))
      [mistakes, mistakeParts[index]].forEach(entry => {
        if (entry.cmp) {
          entry.cmp = false;
          entry.why = COUNT_MISSING;
        }
      });
  });
  makeChart('c-mis', {
    title: 'Mistakes found before the merge',
    unit: 'count',
    word: 'mistakes',
    tot: mistakes,
    parts: finders.map(([b, l], i) => ({name: l, c: COLORS[b], e: mistakeParts[i]})).filter(p => !p.e.nr)
  });
  if (!mistakes.nr)
    rows.push(
      sumRow(
        html`Mistakes found before the merge${missingParts(finders.map(([, l], i) => ({name: lowerFirst(l), first: mistakeParts[i].first})))}`,
        'mis',
        mistakes,
        {
          title: 'Mistakes found before the merge',
          how: 'Counted on the day they were found.',
          row: {
            id: 'k-mis',
            kids: finders.map(([finder, name], index) =>
              sumRow(nameSince(name, mistakeParts[index].first), 'mis-' + finder, mistakeParts[index], {
                title: 'Mistakes found before the merge, ' + name.toLowerCase(),
                how: finder === 'tests' ? 'Counted on the day of the red run.' : 'Counted on the day they were found.'
              })
            )
          }
        }
      ),
      ...leftOutNotes(mistakes)
    );
  /* a bug ticket by a tester or a user counts. Without a finder nobody can say, so those stand under it, and then "more" or "fewer" would say something false */
  const foundAfter = entryOf('found_after', 'count'),
    withoutFinder = foundAfter.left.reduce((s, x) => s + x.count, 0),
    foundAfterParts = splitToSum(
      foundAfter,
      ['tester', 'user'].map(b => entryOf('found_after', 'count', b))
    );
  if (withoutFinder || DATA.numbers.numbers.found_after.left_out_before.length)
    [foundAfter, ...foundAfterParts].forEach(entry => {
      if (entry.cmp) {
        entry.cmp = false;
        entry.why = FINDER_MISSING;
      }
    });
  makeChart('c-aft', {
    title: 'Bugs found after the merge',
    unit: 'count',
    word: 'bugs',
    tot: foundAfter,
    parts: ['tester', 'user'].map((b, i) => ({name: FOUND_BY[b], c: COLORS[b], e: foundAfterParts[i]}))
  });
  rows.push(
    sumRow('Bugs found after the merge', 'aft', foundAfter, {
      judge: 'less',
      how: howReported,
      row: foundAfter.nr
        ? {}
        : {
            id: 'k-aft',
            kids: ['tester', 'user'].map((b, i) =>
              sumRow(FOUND_BY[b], 'aft-' + b, foundAfterParts[i], {
                title: 'Bugs found after the merge, ' + FOUND_BY[b].toLowerCase(),
                judge: 'less',
                how: howReported
              })
            )
          }
    })
  );
  if (withoutFinder)
    rows.push(
      html`<p class="note un">${withoutFinder} ${foundAfter.nr ? '' : 'more '}${plural(withoutFinder, "bug doesn't say who found it", "bugs don't say who found them")}.</p>`
    );
  const charts = figures('c-mis', 'c-aft');
  if (reviewsMissing)
    return section('s7', 'Quality', [HEAD_NOT_RECORDED], [rows, notRecordedNote('Reviews and mistakes found before the merge', first)], {figs: charts});
  const headShare = acceptedShare('h-q', 'all', 'Plans and code accepted the first time');
  return section('s7', 'Quality', [{lab: 'accepted the first time', num: headShare.num, chg: headShare.chg(1)}], rows, {
    first,
    ch: 'c-mis',
    cap: 'Mistakes found before the merge',
    figs: charts
  });
}

/* ---- accounts ---- */
function accountsSection() {
  const how = 'An agent moves to another account when its own is used up.',
    all = entryOf('switches', 'count'),
    standstill = entryOf('standstill', 'hours'),
    nothing = emptySection('s8', 'Accounts', 'Account switches', all);
  if (nothing) return nothing;
  const agents = [...AGENTS.filter(a => !VIEW.agents.size || VIEW.agents.has(a)), ...partsOf('switches').filter(a => !AGENTS.includes(a))],
    agentParts = splitToSum(
      all,
      agents.map(a => entryOf('switches', 'count', a))
    );
  makeChart('c-sw', {
    title: 'Account switches by agent',
    unit: 'count',
    word: 'switches',
    tot: all,
    parts: agents.map((a, i) => ({name: agentName(a), c: colorInLine(AGENTS, a), e: agentParts[i]}))
  });
  agents.forEach(
    agent =>
      (DRAWN_INFO['sw-' + agent] = [
        `How often ${agentName(agent)} moved to another account, used up or in time.`,
        'The day of the switch.',
        'The other agents. The version and ticket filters change nothing here.',
        FIXED_INFO.sw[3]
      ])
  );
  /* every agent's log begins on another day: what comes before is not recorded, never 0 */
  const missing = standstill.nr
    ? NOTHING
    : missingParts(DATA.numbers.numbers.standstill.parts.map(p => ({name: agentName(p.name), first: p.first == null ? null : dayNumber(p.first)})));
  if (!standstill.cmp) standstill.why = 'some logs begin later than ' + shortDate(SPAN.pre.a);
  const rows = [
    sumRow('Account switches', 'sw', all, {
      judge: 'less',
      how,
      row: {
        id: 'k-sw',
        kids: agents.map((a, i) => sumRow(agentName(a), 'sw-' + a, agentParts[i], {title: 'Account switches, ' + agentName(a), judge: 'less', how}))
      }
    }),
    sumRow(html`Time standing still because an account was used up${missing}`, 'stl', standstill, {
      title: 'Time standing still',
      judge: 'less',
      how: 'From the moment an account was used up until the agent worked again.'
    })
  ];
  if (VIEW.versions.size || VIEW.tickets.size)
    rows.push(html`<p class="note">A switch belongs to an agent, not to a ticket, so the version and ticket filters change nothing here.</p>`);
  return section('s8', 'Accounts', [{lab: 'switches', num: sumButton('h-sw', all, 'Account switches', how), chg: entryChange(all, 'less', 1)}], rows, {
    first: all.first,
    last: all.last,
    ch: 'c-sw',
    figs: figures('c-sw')
  });
}

/* ---- the machines ---- */
const MACHINE_VALUES = [
    ['Processor', '--m1'],
    ['Memory', '--m2'],
    ['Storage', '--m3']
  ],
  MACHINE_CHART_HEIGHT = 200;
let MACHINES = [],
  FIRST_LOOK = 0,
  HOURS_PER_LOOK = 1 / 12; /* the machines; the real hour of the first look, and the hours from one point to the next */
const lookTime = i => FIRST_LOOK + i * HOURS_PER_LOOK,
  gigabytes = b => Math.round(b / 2 ** 30),
  terabytes = b => +(b / 1e12).toFixed(b < 1e12 ? 2 : 1);
const amountInUse = (machine, which, share) =>
  which === 0
    ? `${Math.round(share * machine.cores)} of ${machine.cores} threads`
    : which === 1
      ? `${gigabytes(share * machine.memory)} of ${gigabytes(machine.memory)} GB`
      : `${((share * machine.storage) / 1e12).toFixed(2)} of ${terabytes(machine.storage)} TB`;
/* the lines break where nothing was measured for more than 10 minutes. One missing look between two others is not such a gap */
function takeMachines(answer) {
  FIRST_LOOK = realHourOf(answer.from);
  HOURS_PER_LOOK = answer.every / 60;
  MACHINES = answer.machines.map(machine => {
    const count = Math.max(...machine.looks.map(l => l.length)),
      wasMeasured = i => machine.looks.some(l => l[i] != null),
      runs = [],
      gaps = [],
      nearEnough = answer.every <= 5 ? 2 : 1;
    for (let i = 0; i < count; i++)
      if (wasMeasured(i)) {
        const lastRun = runs[runs.length - 1];
        if (lastRun && i - lastRun[1] <= nearEnough) lastRun[1] = i;
        else runs.push([i, i]);
      }
    const end = (realHourOf(answer.to) - FIRST_LOOK) / HOURS_PER_LOOK;
    runs.forEach((run, index) => gaps.push([index ? lookTime(runs[index - 1][1]) : FIRST_LOOK, lookTime(run[0])]));
    if (end - runs[runs.length - 1][1] > 3) gaps.push([lookTime(runs[runs.length - 1][1]), lookTime(end)]);
    const what = [
      machine.cores && machine.cores + ' processor threads',
      machine.memory && gigabytes(machine.memory) + ' GB memory',
      machine.storage && terabytes(machine.storage) + ' TB storage'
    ]
      .filter(Boolean)
      .join(', ');
    return {...machine, n: count, runs, gaps: gaps.filter(g => g[1] - g[0] > Math.max(HOURS_PER_LOOK, 1 / 6) + 1e-6), what};
  });
}
/* one point stands for `step` looks, on full clock times, and shows the highest of them. A stretch without a break is a line of its own */
function machinePoints(machine, from, to, step) {
  const lines = [],
    firstLook = Math.max(0, Math.ceil((from - FIRST_LOOK) / HOURS_PER_LOOK - step - 1e-6)),
    lastLook = Math.min(machine.n - 1, Math.ceil((to - FIRST_LOOK) / HOURS_PER_LOOK + step - 1e-6) - 1);
  for (const [runStart, runEnd] of machine.runs) {
    const start = Math.max(runStart, firstLook),
      end = Math.min(runEnd, lastLook);
    if (start > end) continue;
    const line = [];
    for (let i = start; i <= end;) {
      const q = machinePoint(machine, i, step, runStart, runEnd);
      line.push(q);
      i = (Math.floor(i / step) + 1) * step;
    }
    lines.push(line);
  }
  return lines;
}
function machinePoint(machine, index, step, runStart, runEnd) {
  const place = Math.floor(index / step),
    first = Math.max(runStart, place * step),
    last = Math.min(runEnd, (place + 1) * step - 1),
    highest = [null, null, null];
  let measurements = 0;
  for (let look = first; look <= last; look++) {
    measurements += machine.counts ? machine.counts[look] : machine.looks.some(l => l[look] != null) ? 1 : 0;
    for (let which = 0; which < 3; which++) {
      const value = machine.looks[which][look];
      if (value != null && (highest[which] == null || value > highest[which])) highest[which] = value;
    }
  }
  return {
    a: first,
    b: last,
    n: measurements,
    v: highest,
    t: step === 1 ? lookTime(first) : Math.max(lookTime(runStart), Math.min(lookTime(runEnd), lookTime((place + 0.5) * step))),
    from: lookTime(place * step),
    to: lookTime((place + 1) * step)
  };
}
const machineStep = (hours, width) =>
  [1, 2, 3, 6, 12, 24, 36, 72, 144, 288].find(s => hours / HOURS_PER_LOOK / s <= Math.min(400, Math.max(60, width / 2))) || 288;
const machinePath = (lines, which, xAt, yAt) =>
  lines
    .map(line => {
      let path = '',
        drawing = false;
      for (const point of line) {
        if (point.v[which] == null) {
          drawing = false;
          continue;
        }
        path += (drawing ? 'L' : 'M') + xAt(point.t) + ' ' + yAt(point.v[which]) + (drawing ? '' : 'h.1');
        drawing = true;
      }
      return path;
    })
    .join('');
function machineZoom(from, to) {
  const old = ZOOMS.mach,
    same = old && old.lo === from && old.hi === to;
  ZOOMS.mach = {
    lo: from,
    hi: to,
    a: same ? old.a : from,
    b: same ? old.b : to,
    first() {
      return Math.min(this.b - 1e-3, Math.max(...MACHINES.map(m => lookTime(m.runs[m.runs.length - 1][1]))));
    },
    paint() {
      const zoom = this;
      findAll('.mc').forEach(element => {
        const width = element.clientWidth;
        if (!width) return;
        const machine = MACHINES[+element.dataset.m],
          pixelsPerHour = width / (zoom.b - zoom.a),
          step = (zoom.st = machineStep(zoom.b - zoom.a, width)),
          lines = machinePoints(machine, zoom.a, zoom.b, step),
          xAt = t => ((t - zoom.a) * pixelsPerHour).toFixed(1),
          yAt = v => (MACHINE_CHART_HEIGHT - 1 - v * (MACHINE_CHART_HEIGHT - 2)).toFixed(1);
        put(
          find('.mgap', element),
          html`${machine.gaps.map(([start, end]) => {
            const left = Math.max(0, (start - zoom.a) * pixelsPerHour),
              right = Math.min(width, (end - zoom.a) * pixelsPerHour);
            return end <= zoom.a || start >= zoom.b || right - left < 1.5
              ? NOTHING
              : html`<span class="gp5" style="left:${left.toFixed(1)}px;width:${(right - left).toFixed(1)}px">${right - left > 88 ? html`<span>not recorded</span>` : NOTHING}</span>`;
          })}`
        );
        const drawing = find('svg', element);
        drawing.setAttribute('viewBox', `0 0 ${width} ${MACHINE_CHART_HEIGHT}`);
        put(drawing, html`${[2, 1, 0].map(k => html`<path style="stroke:var(${MACHINE_VALUES[k][1]})" d="${machinePath(lines, k, xAt, yAt)}"/>`)}`);
        put(find('.zx', element.parentNode.parentNode), timeAxis(zoom.a, zoom.b, width));
      });
    },
    /* what stands at a moment: a point, or a gap */
    at(machine, time) {
      const step = this.st || 1;
      for (const [a, b] of machine.gaps) if (time > a + HOURS_PER_LOOK / 2 && time < b - HOURS_PER_LOOK / 2) return {gap: [a, b]};
      let index = Math.max(
          0,
          Math.min(machine.n - 1, step === 1 ? Math.round((time - FIRST_LOOK) / HOURS_PER_LOOK) : Math.floor((time - FIRST_LOOK) / HOURS_PER_LOOK + 1e-6))
        ),
        run = machine.runs.find(r => index >= r[0] && index <= r[1]);
      if (!run) {
        run = machine.runs.reduce((nearest, other) =>
          Math.min(Math.abs(other[0] - index), Math.abs(other[1] - index)) < Math.min(Math.abs(nearest[0] - index), Math.abs(nearest[1] - index))
            ? other
            : nearest
        );
        index = Math.abs(run[0] - index) < Math.abs(run[1] - index) ? run[0] : run[1];
      }
      if (step === 1 && machine.looks.every(l => l[index] == null)) index--;
      return machinePoint(machine, index, step, run[0], run[1]);
    },
    tip(element, time) {
      const machine = MACHINES[+element.dataset.m],
        point = this.at(machine, time);
      if (point.gap) {
        const when = timeRange(wallHour(Math.max(point.gap[0], this.lo)), wallHour(point.gap[1]));
        return {range: point.gap, html: html`<p>Not recorded</p><div class="t0">${when}</div>`, say: `${machine.name}: not recorded, ${when}`};
      }
      const when =
          point.n < 2 && this.st === 1
            ? `${shortDate(dayOfHour(wallHour(point.t) + 1e-6))}, ${clockTime(wallHour(point.t))}`
            : timeRange(wallHour(point.from), wallHour(Math.min(point.to, this.hi))),
        values = MACHINE_VALUES.map(([l, c], k) => [
          l,
          c,
          point.v[k] == null ? 'not recorded' : percentText(point.v[k] * 100),
          point.v[k] == null ? '' : ` (${amountInUse(machine, k, point.v[k])})`
        ]);
      return {
        at: Math.max(this.a, Math.min(this.b, point.t)),
        html: html`<p>${when}</p><table>${values.map(([l, c, p, a]) => html`<tr><td><i style="background:var(${c})"></i>${l}</td><td><b>${p}</b>${a}</td></tr>`)}</table>${point.n > 1 ? html`<div class="t0">The highest of ${point.n} measurements</div>` : NOTHING}`,
        say: `${machine.name}, ${when}: ${values.map(([l, , p, a]) => `${l} ${p}${a}`).join('. ')}`
      };
    },
    step(direction, time, element) {
      const step = (this.st || 1) * HOURS_PER_LOOK,
        point = this.at(MACHINES[+element.dataset.m], time);
      if (point.gap) return direction > 0 ? point.gap[1] + 1e-3 : point.gap[0] - 1e-3;
      return (this.st === 1 ? point.t : point.from + step / 2) + direction * step;
    }
  };
}
function machinesSection() {
  const answer = DATA.machines,
    first = answer.first ? dayOf(answer.first) : null,
    filtersNote = 'Agents, versions and tickets change nothing here: a machine works for all of them.',
    how = 'How busy the machines are: processor, memory and storage, measured every 5 minutes.';
  DRAWN_INFO.s9 = [
    [
      'What it measures',
      'How busy the processor is, how much memory is in use, and how full the storage is, for every machine. Each is a part of 100%, what the machine has.'
    ],
    [
      'How often',
      `Every ${answer.looked_every || 5} minutes. The processor is the average over those minutes. Memory and storage are the value at that moment.`
    ],
    ['For which days', 'The chosen days. ' + filtersNote],
    ['What a gap means', 'The machine or the recorder was off. Such a time is never shown as 0.'],
    ['The number above', 'The fullest storage of all machines in the chosen days, at its highest moment.'],
    ['Recorded since', answer.first ? `${dateAndTime(answer.first)}, when the recorder began to run.` : 'Not recorded yet.']
  ];
  const byStorage = MACHINES.filter(m => m.fullest).sort((a, b) => b.fullest.value - a.fullest.value),
    fullest = byStorage[0];
  if (!fullest) {
    delete ZOOMS.mach;
    DRAWN_INFO.s9 = [
      how,
      'The chosen days.',
      'The days before the recording. Nobody wrote them down.',
      answer.first ? dateAndTime(answer.first) + '.' : 'Not recorded yet.'
    ];
    return section('s9', 'Machines', [HEAD_NOT_RECORDED], notRecordedNote('The machines', first));
  }
  const from = FIRST_LOOK,
    to = realHourOf(answer.to);
  machineZoom(from, to);
  const before = byStorage.filter(m => m.before != null).map(m => m.before),
    percent = fullest.fullest.value * 100;
  const changeOf = top =>
    change(percent, before.length ? Math.max(...before) * 100 : null, {
      unit: 'points',
      judge: 'less',
      cmp: before.length > 0,
      why: whyNot({first}),
      top,
      now: percentText(percent) + ', ' + fullest.name
    });
  const step = machineStep(to - from, 240),
    pixelsPerHour = 240 / (to - from),
    smallMemoryChart = html`<div class="spk"><div class="sm"><svg viewBox="0 0 240 56" preserveAspectRatio="none" aria-hidden="true"><path class="ln" d="${machinePath(
      machinePoints(MACHINES[0], from, to, step),
      1,
      t => Math.max(0, Math.min(240, (t - from) * pixelsPerHour)).toFixed(1),
      v => (55 - v * 54).toFixed(1)
    )}"/></svg></div><span class="cap">Memory of ${MACHINES[0].name}</span></div>`;
  const body = MACHINES.map((machine, index) => {
    DRAWN_INFO['m-' + index] = [
      ['What the height shows', 'How much is in use, from 0 to 100%. ' + machine.what + '.'],
      [
        'What the colors are',
        'Blue is the processor, purple the memory, yellow-brown the storage. The words under the chart show the last measurement of the chosen days.'
      ],
      [
        'What one point stands for',
        `Zoomed in, one measurement: 5 minutes. Zoomed out, a point stands for several measurements and shows the highest of them, for each line by itself.${answer.every > 5 ? ` With so many days, a point is never less than ${minutesText(answer.every)}.` : ''}`
      ],
      ["What isn't in it", 'The times when nothing was measured for more than 10 minutes. There the line stops.'],
      DRAWN_INFO.s9[5]
    ];
    return html`<figure class="fig mach"><figcaption><span class="ft"><h3>${machine.name}</h3>${infoButton('m-' + index, machine.name)}</span><span>${machine.what}</span></figcaption>${explanation('m-' + index)}<div class="zh"><span class="zt" data-zt="mach"></span>${zoomButtons('mach')}</div>
<div class="mw"><div class="my" aria-hidden="true"><span>100%</span><span>50%</span><span>0</span></div><div class="zc mc" data-z="mach" data-m="${index}" tabindex="0" role="group" aria-label="${machine.name}: processor, memory and storage over time. Plus and minus keys zoom, left and right arrow keys move."><i class="gl" style="bottom:100%"></i><i class="gl" style="bottom:50%"></i><div class="mgap"></div><svg preserveAspectRatio="none" aria-hidden="true"></svg><i class="zcu" hidden></i><i class="zmk" hidden></i></div></div><div class="zx mx" aria-hidden="true"></div>
<ul class="lg">${MACHINE_VALUES.map(([n, c], k) => html`<li><i style="background:var(${c})"></i>${n} <b>${machine.last.values[k] == null ? 'not recorded' : percentText(machine.last.values[k] * 100)}</b></li>`)}<li>last measured ${dateAndTime(machine.last.at)}</li></ul></figure>`;
  });
  return section(
    's9',
    'Machines',
    [
      {
        lab: 'highest storage, ' + fullest.name,
        num: numberButton('h-mach', percentText(percent), {
          type: 'mach',
          title: 'Highest storage',
          how: 'The highest moment of every machine in these days.',
          cg: () => changeOf(1)
        }),
        chg: changeOf(1)
      }
    ],
    [html`<p class="note n9">${filtersNote}</p>`, body],
    {sm: smallMemoryChart, smt: `The memory of ${MACHINES[0].name} over the chosen days, from 0 to 100%.`, first}
  );
}

/* ---------- 7. the pane: what is behind a number ---------- */
const codesOf = c => (c && c.length ? c : null);
/* the whole row of a ticket is a button that opens its details. Work on several tickets has a button for each */
function ticketItem(row, right, options = {}) {
  const codes = codesOf(row.codes),
    onlyTicket = codes && codes.length === 1 && TICKET_BY_CODE[codes[0]],
    who = row.agent === undefined ? NOTHING : html`<span>${agentName(row.agent)}</span>`;
  const name = !codes
    ? html`<span class="nm">${options.name || 'No ticket'}</span>`
    : codes.length === 1
      ? html`<span class="nm"><span>${codes[0]}</span>${TICKET_BY_CODE[codes[0]]?.name}</span>`
      : html`<span class="nm">${codes.map(x => (TICKET_BY_CODE[x] ? html`<button type="button" data-tk="${x}" data-r="${right}">${x} ${TICKET_BY_CODE[x].name}</button>` : html`<span>${x}</span>`))}</span>`;
  const content = html`${name}<span class="v">${right}</span>${options.q ? html`<span class="q">${options.q}</span>` : NOTHING}<span class="m">${who}${row.day ? html`<span>${shortDate(dayNumber(row.day))}</span>` : NOTHING}${options.note ? html`<span>${options.note}</span>` : NOTHING}</span>`;
  return html`<li class="it${options.mark ? ' mark' : ''}">${onlyTicket ? html`<button type="button" class="g" data-tk="${codes[0]}" data-r="${right}">${content}${CHEVRON}</button>` : html`<div class="g">${content}</div>`}${options.link ? html`<a class="lk" href="${options.link}" target="_blank" rel="noopener noreferrer">Open in Slack</a>` : NOTHING}</li>`;
}
const plainItem = (name, value, note) =>
  html`<li class="it"><div class="g"><span class="nm">${name}</span><span class="v">${value}</span>${note ? html`<span class="m"><span>${note}</span></span>` : NOTHING}</div></li>`;
const QUESTION_NUMBERS = ['blocked', 'blocked_working', 'agents_wait'],
  TEST_NUMBERS = ['waiting', 'running', 'waiting_others', 'running_others', 'repeats'],
  askedWhom = question => (question.asked_agent ? agentName(question.asked_agent) : personName(question.person)) + ' was asked';
/* behind: what NUMBERS_SHOWN holds; answer: the server's rows, for the numbers that ask for them. Gives [the sentence above the list, the list] */
function panelBody(behind, answer) {
  const type = behind.type,
    entry = behind.e;
  if (type === 'kinds') return ['', html`${behind.items.map(([name, part]) => plainItem(name, part.nr ? 'not recorded' : entryText(part)))}`];
  if (type === 'sum') {
    const rows = [...answer.with_ticket, ...answer.without_ticket],
      perUnit = entry.unit === 'hours' ? 60 : 1,
      step = UNITS[entry.unit].pq(entry.q),
      steps = Math.round(entry.raw / step);
    if (!rows.length) return ['', html`<li class="none">Nothing in these dates.</li>`];
    /* the rows that weren't sent keep their share, so the shown ones still add up with them */
    const values = rows.map(i => i.value / perUnit),
      rest = Math.max(0, entry.raw - values.reduce((a, b) => a + b, 0)),
      rowSteps = sharedOut([...values, rest], steps),
      stepsText = k =>
        k === 0 ? (entry.unit === 'hours' ? 'under 1 min' : entry.unit === 'tokens' ? 'under ' + UNITS.tokens.f(1, step) : '0') : UNITS[entry.unit].f(k, step),
      andMore = answer.more ? html`<li class="none">and ${withCommas(answer.more)} more</li>` : NOTHING;
    if (entry.name === 'switches')
      return [
        `${rows.length} ${plural(rows.length, 'switch', 'switches')}`,
        html`${[...rows].sort((a, b) => (a.at < b.at ? 1 : -1)).map(i => plainItem(agentName(i.agent), shortDate(dayOf(i.at)), `${clockTime(wallHourOf(i.at))}, ${i.stood_still ? 'stood still for ' + minutesText(i.stood_still / 60) : i.stood_still === null ? 'standing still not recorded' : 'went on at once'}`))}${andMore}`
      ];
    if (entry.name === 'standstill')
      return [
        `${rows.length} ${plural(rows.length, 'time')} ${plural(rows.length, 'adds', 'add')} up to ${stepsText(steps)}`,
        html`${rows.map((i, k) => plainItem(agentName(i.agent), stepsText(rowSteps[k]), dateAndTime(i.at) + (i.went_on ? '' : ', not over yet')))}${andMore}`
      ];
    if (QUESTION_NUMBERS.includes(entry.name))
      return [
        `${rows.length} ${plural(rows.length, 'question')} ${plural(rows.length, 'adds', 'add')} up to ${stepsText(steps)}`,
        html`${rows.map((i, k) => ticketItem({...i, day: null}, stepsText(rowSteps[k]), {q: `${askedWhom(i)}, ${dateAndTime(i.asked)}`, link: i.link, note: codesOf(i.codes) ? null : i.why}))}${andMore}`
      ];
    const ticketCount = new Set(answer.with_ticket.flatMap(i => i.codes)).size,
      runs = TEST_NUMBERS.includes(entry.name) ? answer.without_ticket.reduce((s, i) => s + (entry.name === 'repeats' ? i.value : i.count), 0) : 0,
      withoutTicket = !answer.without_ticket.length ? '' : runs ? `${withCommas(runs)} ${plural(runs, 'run')} without a ticket` : 'work without a ticket';
    const summary = [ticketCount ? `${withCommas(ticketCount)} ${plural(ticketCount, 'ticket')}` : '', withoutTicket].filter(Boolean).join(' and '),
      oneEach = entry.unit === 'count' && rows.every(i => i.value === 1);
    return [
      answer.more
        ? ''
        : oneEach
          ? summary
          : `${summary} ${plural((ticketCount && withoutTicket) || ticketCount > 1 || runs > 1 ? 2 : 1, 'adds', 'add')} up to ${stepsText(steps)}`,
      html`${rows.map((i, k) => (codesOf(i.codes) ? ticketItem(i, stepsText(rowSteps[k])) : ticketItem({...i, day: null}, stepsText(rowSteps[k]), {note: [runs && `${withCommas(entry.name === 'repeats' ? i.value : i.count)} ${plural(entry.name === 'repeats' ? i.value : i.count, 'run')}`, i.why].filter(Boolean).join(', ')})))}${andMore}`
    ];
  }
  const ticketItems = (list, right, optionsOf = () => ({})) =>
    html`${list.map((i, k) => ticketItem({codes: [i.code], agent: TICKET_BY_CODE[i.code]?.agent, day: i.done || i.day}, right(i), optionsOf(i, k)))}`;
  if (type === 'flight') return flightListBody(behind);
  if (type === 'codes')
    return [
      `${behind.codes.length} ${plural(behind.codes.length, 'ticket')}`,
      ticketItems(
        behind.codes.map(code => ({code})),
        () => ''
      )
    ];
  if (type === 'open')
    return [
      `${behind.items.length} ${plural(behind.items.length, 'ticket')}`,
      behind.items.length
        ? ticketItems(
            behind.items,
            i => (i.seconds == null ? i.days + ' d' : durationText(i.seconds / 3600)),
            () => ({note: 'open since then'})
          )
        : html`<li class="none">Nothing in these dates.</li>`
    ];
  if (type === 'rel')
    return [
      `${behind.items.length} ${plural(behind.items.length, 'release')}`,
      html`${behind.items.map(i => plainItem(i.name, shortDate(dayNumber(i.day)), `${versionLabel(i.version || '')}, ${i.codes.length} ${plural(i.codes.length, 'ticket')}`))}`
    ];
  if (type === 'avg') {
    const tasks = [...behind.items].sort((a, b) => b.v - a.v),
      step = UNITS.tokens.q(behind.raw),
      partStep = UNITS.tokens.pq(step),
      steps = Math.round(behind.raw / step),
      taskSteps = sharedOut(
        tasks.map(i => i.v),
        Math.round(behind.raw / partStep)
      );
    return [
      `${UNITS.tokens.f(steps, step)} in ${behind.cnt} ${plural(behind.cnt, 'task')} make ${behind.text} each`,
      html`${tasks.map((i, k) => ticketItem({codes: [i.code], agent: TICKET_BY_CODE[i.code]?.agent}, taskSteps[k] ? UNITS.tokens.f(taskSteps[k], partStep) : 'under ' + UNITS.tokens.f(1, partStep)))}`
    ];
  }
  if (type === 'rounds' || (type === 'pct' && behind.ask[0] === 'accepted')) {
    const rows = [...answer.with_ticket, ...answer.without_ticket],
      optionsOf = i => ({note: i.what === 'plan' ? 'Plan' : 'Code'}),
      roundsText = i => i.value + ' ' + plural(i.value, 'round'),
      sorted = rows.sort((a, b) => (type === 'rounds' ? b.value - a.value : a.value - b.value));
    return type === 'rounds'
      ? [
          `${behind.sum} rounds in ${behind.cnt} ${plural(behind.cnt, 'review')} make ${behind.text} each`,
          html`${sorted.map(i => ticketItem(i, roundsText(i), optionsOf(i)))}`
        ]
      : [`${behind.k} of ${behind.n} ${behind.unitword}`, html`${sorted.map(i => ticketItem(i, i.value === 1 ? 'first time' : roundsText(i), optionsOf(i)))}`];
  }
  if (type === 'pct')
    return [
      `${withCommas(behind.k)} of ${withCommas(behind.n)} ${behind.unitword}`,
      html`${[...answer.with_ticket, ...answer.without_ticket].map(i => ticketItem(codesOf(i.codes) ? i : {...i, day: null}, `${withCommas(i.good)} of ${withCommas(i.value)} green`, {note: codesOf(i.codes) ? null : i.why}))}${answer.more ? html`<li class="none">and ${withCommas(answer.more)} more</li>` : NOTHING}`
    ];
  if (type === 'mid' || type === 'max') {
    const slowestFirst = [...behind.items].reverse(),
      marked = slowestFirst.length - 1 - behind.mark,
      seconds = behind.items[behind.mark].seconds,
      atMost = behind.items.filter(i => i.seconds <= seconds).length;
    return [
      type === 'max'
        ? `The slowest of ${slowestFirst.length} ${plural(slowestFirst.length, 'ticket')}, slowest first`
        : `${atMost} of ${slowestFirst.length} tickets took ${behind.text} or less. The marked one is in the middle`,
      ticketItems(slowestFirst, ticketTime, (i, n) => ({mark: n === marked}))
    ];
  }
  if (type === 'oldest')
    return [
      `${behind.items.length} open ${plural(behind.items.length, 'question')}, oldest first`,
      html`${behind.items.map(i => ticketItem({...i, day: null}, durationText(i.seconds / 3600), {q: `${askedWhom(i)}, ${dateAndTime(i.asked)}${i.last_seen ? ', last seen ' + dateAndTime(i.last_seen) : ''}`, link: i.link}))}`
    ];
  if (type === 'agmax')
    return [
      `The busiest ${plural(answer.busiest.length + answer.more, 'hour')}: ${answer.busiest.length + answer.more} with ${answer.most} ${plural(answer.most, 'agent')} at the same time`,
      html`${answer.busiest.map(h => plainItem(`${shortDate(dayOfHour(wallHourOf(h)))}, ${hourName(wallHourOf(h))} to ${hourName(wallHour(realHourOf(h) + 1))}`, answer.most + ' ' + plural(answer.most, 'agent')))}${answer.more ? html`<li class="none">and ${answer.more} more hours</li>` : NOTHING}`
    ];
  if (type === 'agavg')
    return [
      `${minutesText(answer.minutes)} in which at least one agent worked`,
      html`${answer.spread.map(([n, k]) => plainItem(`${n} ${plural(n, 'agent')} at the same time`, minutesText(k)))}`
    ];
  if (type === 'mach')
    return [
      'Every machine at its fullest moment',
      html`${MACHINES.filter(m => m.fullest)
        .sort((a, b) => b.fullest.value - a.fullest.value)
        .map(m => plainItem(m.name, percentText(m.fullest.value * 100), `${amountInUse(m, 2, m.fullest.value)}, ${dateAndTime(m.fullest.at)}`))}`
    ];
  if (type === 'vdays') {
    const version = behind.ver,
      firstDay = dayNumber(version.first),
      lastDay = dayNumber(version.last);
    return [
      `From ${shortDate(firstDay)} to ${version.done ? 'the last release on ' + shortDate(lastDay) : 'today, still going'}`,
      html`${plainItem('First work', shortDate(firstDay), 'day 1')}${version.releases.map(x => plainItem('Release ' + x.name, shortDate(dayNumber(x.day)), 'day ' + (dayNumber(x.day) - firstDay + 1)))}${version.done ? NOTHING : plainItem('Today', shortDate(lastDay), 'day ' + (lastDay - firstDay + 1))}`
    ];
  }
  return ['', NOTHING];
}
async function fillPanel() {
  const id = CONTROLS.panel,
    behind = NUMBERS_SHOWN[id];
  find('#pt').textContent = behind.title;
  find('#pv').textContent = behind.text;
  put(find('#pi'), behind.ik ? infoButton('p~' + behind.ik, behind.title) : NOTHING);
  put(find('#px'), behind.ik ? explanation('p~' + behind.ik) : NOTHING);
  const comparison = behind.cg ? behind.cg() : behind.type === 'sum' ? entryChange(behind.e, behind.e.judge, 1) : null;
  put(find('#pg'), comparison || NOTHING);
  find('#pg').hidden = !comparison;
  find('#pd').textContent = (behind.when || dateRange(VIEW.a, VIEW.b)) + (chosenFilters() ? '. Only ' + chosenFilters() : '');
  find('#ph').textContent = behind.how || '';
  find('#ph').hidden = !behind.how;
  find('#pa').hidden = true;
  find('#plw').scrollTop = 0;
  findAll('.n.cur').forEach(b => b.classList.remove('cur'));
  find(`[data-n="${quoted(id)}"]`)?.classList.add('cur');
  const what = behind.ask || (behind.type === 'sum' ? [behind.e.name, behind.e.part] : null);
  if (what && !behind.rows) {
    put(find('#pl'), html`<li class="none">Loading</li>`);
    try {
      behind.rows = await ask('/behind', [['number', what[0]], ...(what[1] == null ? [] : [['part', what[1]]]), ...askedPairs(VIEW)]);
    } catch {
      if (CONTROLS.panel === id && NUMBERS_SHOWN[id] === behind)
        put(find('#pl'), html`<li class="none">Couldn't load the list. <button type="button" class="txt" data-again="list">Retry</button></li>`);
      return;
    }
    if (CONTROLS.panel !== id || NUMBERS_SHOWN[id] !== behind) return;
  }
  const [adds, body] = panelBody(behind, behind.rows);
  find('#pa').textContent = adds;
  find('#pa').hidden = !adds;
  put(find('#pl'), body);
}

/* ---- one ticket ---- */
let OPEN_TICKET = null; /* {code, list: opened from a list in the pane, y: where that list was, ret: where the focus goes back to, right: its number there} */
let TICKETS_FETCHED = {}; /* the tickets that were fetched since the last loading */
/* THE ORDER in which a minute of a ticket counts, as the server has it (MINUTES in dashboard_numbers.py): name, color, group: t = a test runs, w = somebody works or has taken it, y = the reason why nothing happens, i = why it is idle */
const MINUTE_KINDS = [
  ['e2e tests running', '--c4', 't'],
  ['Unit tests running', '--c5', 't'],
  ['Other checks running', '--q5', 't'],
  ['Building', '--c2', 'w'],
  ['Reviewing', '--c3', 'w'],
  ['Waiting for a free place to test', '--q1', 'y'],
  ['Blocked on a person', '--q2', 'y'],
  ['Idle', '--q3'],
  ['Not recorded', 'ha'],
  ['Not started yet', '--q0'],
  ['Not counted yet', '--q4'],
  ['Finished', '--q0'],
  ['Waiting for a tester', '--i1', 'i'],
  ['Waiting for its update', '--i2', 'i'],
  ['No step recorded', 'hs', 'i'],
  ['Waiting for an agent', '--c7', 'i'],
  ['Waiting for another ticket', '--i3', 'i'],
  ['Taken by the agent', '--i4', 'w']
];
const ORDER = MINUTE_KINDS.slice(0, 7),
  kindsOf = group => [...MINUTE_KINDS.keys()].filter(kind => MINUTE_KINDS[kind][2] === group),
  IDLE_REASONS = kindsOf('i'),
  BLOCKED_KIND = 6,
  IDLE_KIND = 7,
  NOT_RECORDED_KIND = 8,
  FINISHED_KIND = 11,
  FOR_AN_AGENT = 15,
  FOR_ANOTHER_TICKET = 16,
  TAKEN_KIND = 17,
  FLIGHT_KINDS = [...kindsOf('t'), ...kindsOf('w'), ...kindsOf('y'), ...IDLE_REASONS, IDLE_KIND], // from the bottom of the graph to its top
  outsideOfWork = kind => kind > NOT_RECORDED_KIND && kind <= FINISHED_KIND,
  STACKED_KINDS = [...FLIGHT_KINDS, ...MINUTE_KINDS.keys()].filter((kind, i, all) => all.indexOf(kind) === i), // a day's bar has these on top of them
  lowerFirst = text => (/^e2e/.test(text) ? text : text[0].toLowerCase() + text.slice(1));
const kindNames = kinds => kinds.map((p, i) => (i ? lowerFirst(MINUTE_KINDS[p][0]) : MINUTE_KINDS[p][0])).join(' and ');
const besideSentences = day =>
  day.beside.map(
    ([group, minutes, kinds]) =>
      (group === 'tests'
        ? `${kindNames(kinds)} went on beside the tests`
        : group === 'work'
          ? `Tests ran beside the ${lowerFirst(kindNames(kinds))}`
          : `${kindNames(kinds)} went on beside the ${lowerFirst(MINUTE_KINDS[+group][0])}`) + ` for ${minutesText(minutes)}`
  );
const kindName = (history, kind, person) =>
  kind === BLOCKED_KIND && person
    ? 'Blocked on ' + personName(history.people[person - 1])
    : kind === FINISHED_KIND && !history.finished
      ? 'Still to come'
      : MINUTE_KINDS[kind][0];
/* a kind has a color or a hatching, and its hatching is a class of the style sheet: ha = nothing is recorded, hs = no step is */
const hatched = kind => (/^h/.test(MINUTE_KINDS[kind][1]) ? MINUTE_KINDS[kind][1] : ''),
  colorMark = kind => (hatched(kind) ? html`<i class="${hatched(kind)}"></i>` : html`<i style="${background(kind)}"></i>`),
  background = kind => (hatched(kind) ? '' : `background:var(${MINUTE_KINDS[kind][1]})`),
  /* the hatching hs inside of an SVG, whose heights are stretched by this factor */
  hatching = (id, stretched) =>
    html`<defs><pattern id="${id}" patternUnits="userSpaceOnUse" width="5" height="5" patternTransform="scale(1 ${(1 / stretched).toFixed(5)}) rotate(-45)"><rect width="5" height="5" style="fill:var(--q0)"/><rect width="2.5" height="5" style="fill:var(--c0)"/></pattern></defs>`,
  fill = (kind, id) => (hatched(kind) ? `fill:url(#${id})` : `fill:var(${MINUTE_KINDS[kind][1]})`);
const dayRows = (history, day) =>
  STACKED_KINDS.flatMap(kind =>
    !day.sums[kind]
      ? []
      : kind === BLOCKED_KIND
        ? day.people.flatMap((minutes, person) => (minutes ? [[kind, kindName(history, kind, person + 1), minutes]] : []))
        : [[kind, kindName(history, kind), day.sums[kind]]]
  );
function historyZoom(history, keep) {
  const days = history.days.map(x => ({...x, d: dayNumber(x.day), a: x.from / 60, b: x.to / 60, len: x.to - x.from})),
    pieces = history.pieces.map(([p, w, a, b]) => ({p, w, a, b})),
    longestDay = Math.max(1440, ...days.map(x => x.len)),
    from = days[0].a,
    to = days[days.length - 1].b,
    isStrip = z => history.strip || (z.b - z.a <= 48 && !showsEverything(z));
  ZOOMS.hist = {
    lo: from,
    hi: to,
    a: from,
    b: to,
    first: () => ZOOMS.hist.a + 1e-3,
    paint() {
      const element = find('#hc');
      if (!element) return;
      const zoom = this,
        width = element.clientWidth || 380;
      zoom.wmax = history.strip ? null : Math.max(24, (width / 7) * 24);
      if (zoom.wmax && zoom.b - zoom.a > zoom.wmax) zoom.a = zoom.b - zoom.wmax;
      const pixelsPerHour = width / (zoom.b - zoom.a),
        marks = [];
      let axis = [];
      element.classList.toggle('st', isStrip(zoom));
      find('#hy').hidden = isStrip(zoom);
      if (isStrip(zoom)) {
        for (const piece of pieces) {
          const left = Math.max(0, (piece.a / 60 - zoom.a) * pixelsPerHour),
            right = Math.min(width, (piece.b / 60 - zoom.a) * pixelsPerHour);
          if (right > 0 && left < width)
            marks.push(
              html`<i class="sgm ${hatched(piece.p)}" data-pt="${piece.p}" style="left:${left.toFixed(2)}px;width:${Math.max(0.6, right - left - (right - left > 3 && right < width ? 1 : 0)).toFixed(2)}px;${background(piece.p)}"></i>`
            );
        }
        days.forEach(x => {
          if (x.a > zoom.a && x.a < zoom.b) marks.push(html`<i class="dl" style="left:${((x.a - zoom.a) * pixelsPerHour).toFixed(1)}px"></i>`);
        });
        axis = timeAxis(zoom.a, zoom.b, width);
      } else {
        const slotWidth = 24 * pixelsPerHour,
          barWidth = Math.min(56, Math.max(6, slotWidth - (slotWidth > 14 ? 4 : slotWidth > 8.5 ? 2 : 1))),
          labelEvery = Math.max(1, Math.ceil(46 / slotWidth)),
          fullDay = (1440 / longestDay) * 100;
        put(
          find('#hy'),
          html`${[
            [fullDay, '24 h'],
            [fullDay / 2, '12 h'],
            [0, '0']
          ].map(([y, l]) => html`<span style="top:${100 - y}%">${l}</span>`)}`
        );
        marks.push(html`<i class="gl" style="bottom:${fullDay}%"></i><i class="gl" style="bottom:${fullDay / 2}%"></i>`);
        days.forEach((day, index) => {
          const center = ((day.a + day.b) / 2 - zoom.a) * pixelsPerHour;
          if (center < -barWidth / 2 || center > width + barWidth / 2) return;
          let bottom = 0;
          const bars = [];
          STACKED_KINDS.forEach(kind => {
            const minutes = day.sums[kind];
            if (!minutes) return;
            const height = (minutes / longestDay) * 100;
            bars.push(
              html`<i class="${hatched(kind)}${height > 1.2 && bottom + height < (day.len / longestDay) * 100 - 0.01 ? ' gp' : ''}" data-pt="${kind}" style="bottom:${bottom.toFixed(3)}%;height:${height.toFixed(3)}%;${background(kind)}"></i>`
            );
            bottom += height;
          });
          marks.push(html`<span class="by" style="left:${(center - barWidth / 2).toFixed(1)}px;width:${barWidth.toFixed(1)}px">${bars}</span>`);
          if ((index % labelEvery === 0 && center >= 20 && center <= width - 20) || days.length === 1)
            axis.push(html`<span style="left:${center.toFixed(1)}px">${shortDate(day.d)}</span>`);
        });
      }
      put(find('.hin', element), html`${marks}`);
      put(find('#hx'), html`${axis}`);
    },
    tip(element, time) {
      if (isStrip(this)) {
        const minute = Math.floor(time * 60 + 1e-6),
          piece = pieces.find(s => minute >= s.a && minute < s.b) || pieces[pieces.length - 1],
          name = kindName(history, piece.p, piece.w),
          when = timeRange(wallHour(piece.a / 60), wallHour(piece.b / 60)),
          length = minutesText(piece.b - piece.a);
        return {
          range: [piece.a / 60, piece.b / 60],
          html: html`<p>${colorMark(piece.p)}${name}</p><table><tr><td>${when}</td><td>${length}</td></tr></table>`,
          say: `${name}, ${when}, ${length}`
        };
      }
      const day = days.find(x => time < x.b) || days[days.length - 1],
        rows = dayRows(history, day),
        together = minutesText(day.len) + (day.len === 1440 ? '' : ', the clocks changed'),
        beside = besideSentences(day);
      return {
        range: [day.a, day.b],
        html: html`<p>${shortDate(day.d)}</p><table>${rows.map(([p, n, m]) => html`<tr><td>${colorMark(p)}${n}</td><td>${minutesText(m)}</td></tr>`)}<tr class="tt"><td>Together</td><td>${together}</td></tr></table>${beside.map(s => html`<div class="t0">${s}</div>`)}`,
        say: `${shortDate(day.d)}: ${rows.map(([, n, m]) => n + ' ' + minutesText(m)).join(', ')}, together ${together}. ${beside.join('. ')}`
      };
    },
    step(direction, time) {
      if (!isStrip(this)) {
        const index = days.findIndex(x => time < x.b),
          day = days[Math.max(0, Math.min(days.length - 1, (index < 0 ? days.length - 1 : index) + direction))];
        return (day.a + day.b) / 2;
      }
      const minute = Math.floor(time * 60 + 1e-6),
        index = pieces.findIndex(s => minute >= s.a && minute < s.b),
        piece = pieces[Math.max(0, Math.min(pieces.length - 1, index + direction))];
      return (piece.a + piece.b) / 120;
    }
  };
  if (keep) {
    ZOOMS.hist.a = Math.max(from, keep[0]);
    ZOOMS.hist.b = Math.min(to, keep[1]);
  }
}
const pairList = pairs => html`<dl class="kv">${pairs.filter(Boolean).map(([k, v, c]) => html`<div class="${c || ''}"><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>`,
  withSmall = (value, small) => html`${value}<small>${small}</small>`;
const ticketSection = (key, title, body) =>
  html`<section class="tb"><div class="th"><h3>${title}</h3>${key ? infoButton('tv-' + key, title) : NOTHING}</div>${key ? explanation('tv-' + key) : NOTHING}${body}</section>`;
function makeTicketInfo(ticket) {
  const recordedFromTime = DATA.start.recorded_from ? dateAndTime(DATA.start.recorded_from) : null,
    sinceText = recordedFromTime ? recordedFromTime + '.' : 'Not recorded yet.',
    ticketsSince = FIXED_INFO.tasks[3],
    recordedDay = DATA.start.recorded_from ? shortDate(dayOf(DATA.start.recorded_from)) : '',
    wholeDays =
      firstDayOf('steps') == null
        ? ''
        : ` The sections count whole days from ${shortDate(firstDayOf('steps'))}, so the hours before it on ${recordedDay} are only here.`;
  DRAWN_INFO['tv-when'] = [
    [
      'What it shows',
      `When ${ticket.bug ? 'the bug was reported' : 'somebody asked for the ticket'}, when the work began, when it was merged into the branch of its release, and when it was live. In between stands how long it took.`
    ],
    ...(ticket.start_recorded === false
      ? [['First recorded', "The first work on it that we know of. Nobody recorded when it really began, so there can be work from before that isn't in the numbers."]]
      : []),
    ["What isn't in it", 'Why it took that long. That is in the history below.'],
    ['Recorded since', ticketsSince + ' Some of them have no times.']
  ];
  DRAWN_INFO['tv-hist'] = [
    [
      'What it counts',
      `Every minute counts once: first what was happening in it, and only then why nothing was. It counts for the first of these that is true: ${ORDER.map(p => lowerFirst(p[0])).join(', ')}, and then the reason why it was idle.`
    ],
    WHY_IDLE,
    [
      'What the height shows',
      `One bar is one ${DATA.start.zone} day, and every day is 24 hours high, or 23 and 25 on the two days a year when the clocks change. Zoomed in, the days turn into a strip of real time.`
    ],
    [
      'What the colors are',
      "Building: an engineer, a tester or another agent was working in this ticket's folder. Reviewing: its technical expert or a security reviewer was working in it. Other checks: security tests, tests on real phones, and all checks that are neither e2e nor unit tests." +
        (ticket.finished ? '' : ' Still to come is the time since the numbers were last read.')
    ],
    [
      "What isn't in it",
      "What went on beside something else isn't added on top. Under Agentic time, Tests and Blocked time it is, so the numbers there can be larger. Test runs without a recorded end are left out."
    ],
    ['Recorded since', sinceText]
  ];
  DRAWN_INFO['tv-time'] = [
    ['What it counts', 'The minutes of the history, added up over all its days.'],
    [
      "What isn't in it",
      'Time that overlaps counts once. Under Agentic time, Tests and Blocked time every agent, every run and every question counts by itself, so two agents make twice the time there. The last line adds up only the agents, without the test runs that go on by themselves.' +
        wholeDays
    ],
    ['Recorded since', sinceText]
  ];
  DRAWN_INFO['tv-rev'] = [
    [
      'What it counts',
      `How many reviews it took until the expert said yes, and the mistakes found before the merge. The expert is a second agent that didn't write it. ${HANDOVER}`
    ],
    ["What isn't in it", 'Bugs found after the merge. They have tickets of their own.'],
    ['Recorded since', sinceText]
  ];
  DRAWN_INFO['tv-size'] = [
    [
      'What it counts',
      'All lines of the commits that name this ticket, and all tokens agents used on it.' +
        (!hasBranchLine(ticket) ? '' : ' The lines on its branch are counted up to its last step. Several branches are added up, and where two went on with the same work, the lines they share count in both.')
    ],
    ['For which days', 'All days, also those outside of the chosen ones.'],
    [
      "What isn't in it",
      hasBranchLine(ticket)
        ? 'Commits that don\'t name the ticket. Lines that haven\'t reached "main" yet stand only in the line about its branch.'
        : 'Lines that haven\'t reached "main" yet, and commits that don\'t name the ticket.'
    ],
    ['Recorded since', `Lines: ${lowerFirst(FIXED_INFO.s2[3])} Tokens: ${sinceText}${wholeDays}`]
  ];
}
const agentKinds = counts =>
  Object.entries(counts)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `${n} ${k ? k.replace(/-/g, ' ') : 'agent'}${n > 1 ? 's' : ''}`)
    .join(', ');
/* What a number of one ticket says, in its row under "In progress" and in the pane: the number in words, "none", or why there is none.
   Work from before the recording is missing where the first thing we know of a ticket isn't its start. */
const missesTheBeginning = ticket => ticket.start_recorded === false || !!ticket.history?.since_before,
  noNumber = ticket => (ticket.finished ? NOT_RECORDED : NOT_YET),
  minutesOrNone = minutes => (minutes ? minutesText(minutes) : 'none'),
  agentHours = ticket => (ticket.history ? minutesOrNone((ticket.hours_of_agents || 0) / 60) : noNumber(ticket)),
  testTime = ticket => (ticket.history ? minutesOrNone(ticket.history.all.sums.reduce((x, m, i) => (MINUTE_KINDS[i][2] === 't' ? x + m : x), 0)) : noNumber(ticket)),
  blockedTime = ticket =>
    !ticket.history ? noNumber(ticket) : ticket.history.questions_recorded ? minutesOrNone(ticket.history.all.sums[BLOCKED_KIND]) : NOT_RECORDED,
  tokensOf = ticket => (ticket.size.new != null ? inUnit(ticket.size.new + ticket.size.read, 'tokens') : ticket.started_at ? NOT_RECORDED : noNumber(ticket)),
  hasBranchLine = ticket => !!ticket.started_at && !ticket.merged_at && !ticket.finished && ticket.size.branch_lines !== undefined,
  branchLines = ticket => (ticket.size.branch_lines != null ? withCommas(ticket.size.branch_lines || 'none') : ticket.started_at ? NOT_RECORDED : noNumber(ticket)),
  mistakesOf = ticket => {
    const found = ticket.found,
      mistakes = found && found.expert + found.attack + found.tests;
    return !found ? noNumber(ticket) : mistakes ? withCommas(mistakes) : found.without_a_number || !ticket.history?.results_recorded ? NOT_RECORDED : 'none';
  };
const sinceRecording = () => `since ${DATA.start.recorded_from ? dateAndTime(DATA.start.recorded_from) : ''}`;
/* the history of a ticket or an errand, and its minutes added up */
function historyAndTime(ticket, over, recordedInPart) {
  const {history} = ticket,
    sinceWords = sinceRecording();
  const timeNames = ['Building, reviewing and running tests', ...ORDER.filter(p => p[2] === 'y').map(p => p[0]), 'Idle'];
  let historyPart, timePart;
  const idle = sums => IDLE_REASONS.reduce((x, kind) => x + (sums[kind] || 0), sums[IDLE_KIND]),
    idleDetails = sums => IDLE_REASONS.filter(kind => sums[kind]).map(kind => `${lowerFirst(MINUTE_KINDS[kind][0])} ${minutesText(sums[kind])}`).join(', ');
  if (!history) {
    historyPart = html`<p class="note5">${over ? 'Not recorded before ' + (DATA.start.recorded_from ? shortDate(dayOf(DATA.start.recorded_from)) : 'today') + '.' : 'No work on it is recorded.'}</p>`;
    timePart = pairList(timeNames.map(n => [n, over ? NOT_RECORDED : NOT_YET]));
  } else {
    const minutes = history.all.sums,
      workMinutes = ORDER.reduce((x, q, i) => (q[2] === 'y' ? x : x + minutes[i]), 0),
      allMinutes = minutes.reduce((x, m, i) => (outsideOfWork(i) ? x : x + m), 0),
      waitingFor = history.all.people.map((m, k) => (m ? `${personName(history.people[k])} ${minutesText(m)}` : '')).filter(Boolean),
      blockedDetails = [...waitingFor, history.questions_since ? 'recorded since ' + dateAndTime(history.questions_since) : ''].filter(Boolean).join(', '),
      blocked = history.questions_recorded && blockedDetails ? withSmall(blockedTime(ticket), blockedDetails) : blockedTime(ticket);
    historyPart = html`<div class="zh"><span class="zt" data-zt="hist"></span>${zoomButtons('hist')}</div><div class="hw"><div id="hy" aria-hidden="true"></div><div class="zc hb" id="hc" data-z="hist" tabindex="0" role="group" aria-label="History of ${ticket.isErrand ? 'the errand' : ticket.code + ', one bar for each day'}. Plus and minus keys zoom, left and right arrow keys move."><div class="hin"></div><i class="zmk" hidden></i></div></div><div class="zx" id="hx" aria-hidden="true"></div>
<p class="lgh">Whole ${ticket.isErrand ? 'errand' : 'ticket'}</p><ul class="lg">${STACKED_KINDS.map(i => (minutes[i] ? html`<li>${colorMark(i)}${kindName(history, i)}${outsideOfWork(i) || ticket.no_end_recorded ? NOTHING : html` <b>${minutesText(minutes[i])}</b>`}</li>` : NOTHING))}</ul>${ticket.gone ? html`<p class="note5">${ticket.gone} test ${plural(ticket.gone, 'run has', 'runs have')} no recorded end, so ${plural(ticket.gone, "it isn't", "they aren't")} in this chart.</p>` : NOTHING}`;
    timePart = pairList([
      [timeNames[0], minutesOrNone(workMinutes)],
      ...ORDER.flatMap((q, i) => (q[2] === 'y' ? [[q[0], i === BLOCKED_KIND ? blocked : minutesOrNone(minutes[i])]] : [])),
      ['Idle', idleDetails(minutes) ? withSmall(minutesOrNone(idle(minutes)), idleDetails(minutes)) : minutesOrNone(idle(minutes))],
      minutes[NOT_RECORDED_KIND] ? ['Not recorded', withSmall(minutesText(minutes[NOT_RECORDED_KIND]), 'before ' + sinceWords.slice(6))] : null,
      [
        'Together',
        withSmall(
          minutesText(allMinutes),
          `from ${ticket.start_recorded === false ? 'the first recorded work' : recordedInPart ? 'the day the work began' : 'the start'} until ${history.finished ? 'its end' : 'the numbers were last read'}`
        ),
        'sumr'
      ],
      ['Hours of all agents, one by one', ticket.hours_of_agents && recordedInPart ? withSmall(agentHours(ticket), sinceWords) : agentHours(ticket)]
    ]);
  }
  return [historyPart, timePart];
}
function ticketMarkup(ticket) {
  const {bug, merged_at: merged, live_at: live, started_at: started, history: history} = ticket,
    recordedInPart = missesTheBeginning(ticket),
    sinceWords = sinceRecording(),
    over = merged || ticket.finished,
    beganBefore = (!started && over) || recordedInPart;
  const status = live
    ? ['Live since ' + shortDate(dayOf(live)), 'l']
    : merged
      ? ['Merged, not live yet', 'm']
      : ticket.finished
        ? [ticket.status, 'm']
        : started
          ? ['In work' + (ticket.step ? ': ' + stepWords(ticket.step) : ''), 'w']
          : [ticket.status || 'Not started yet', 'n'];
  /* asked for */
  const whoAndWhen = pairList([
      [bug ? 'Reported by' : 'Asked for by', ticket.asked_by || NOT_RECORDED],
      ['When', ticket.asked_at ? dateAndTime(ticket.asked_at) : NOT_RECORDED]
    ]),
    request = [
      whoAndWhen,
      ticket.words
        ? html`<blockquote id="tq5"><p>${ticket.words}</p></blockquote><button type="button" class="txt" id="tmore" aria-expanded="false" hidden>more</button>`
        : pairList([['In their words', NOT_RECORDED]]),
      ticket.link
        ? html`<a class="lk" href="${ticket.link}" target="_blank" rel="noopener noreferrer">Open in Slack</a>`
        : pairList([['Message in Slack', NOT_RECORDED]])
    ];
  const later = over || recordedInPart ? NOT_RECORDED : NOT_YET,
    people = pairList([
      ['Worked on it', ticket.leads.length ? withSmall(joinedWords(ticket.leads), agentKinds(ticket.worked)) : started || over ? NOT_RECORDED : NOT_YET],
      ['Reviewed it', Object.keys(ticket.reviewed).length ? agentKinds(ticket.reviewed) : later],
      ['Tested it', ticket.tested_by ? withSmall(ticket.tested_by, 'a tester') : over ? NOT_RECORDED : NOT_YET]
    ]);
  /* when */
  const steps = [
      [bug ? 'Reported' : 'Asked', ticket.asked_at],
      [started && ticket.start_recorded === false ? 'First recorded' : 'Started', started, !started && over],
      ['Merged', merged, !merged && ticket.finished],
      ['Live', live, !live && ticket.released]
    ],
    timeline = [];
  let previous = null;
  steps.forEach(([name, time, notRecorded], index) => {
    if (index) timeline.push(html`<li class="gap">${time && previous ? laterText(previous, time) : NOTHING}</li>`);
    timeline.push(html`<li class="pt${time ? '' : ' no'}"><b>${name}</b><span>${time ? dateAndTime(time) : notRecorded ? NOT_RECORDED : NOT_YET}</span></li>`);
    previous = time || null;
  });
  const durations = [
    ['From request to merged', merged],
    ['From request to live', live]
  ]
    .filter(([, time]) => time && ticket.asked_at && !isEarlier(time, ticket.asked_at))
    .map(([name, time]) => [name, timeBetween(ticket.asked_at, time)]);
  const [historyPart, timePart] = historyAndTime(ticket, over, recordedInPart);
  /* reviews and size */
  const roundsOf = which => {
    const rounds = ticket.rounds[which];
    return rounds
      ? rounds === 1
        ? withSmall(1, 'yes at the first review')
        : withSmall(rounds, 'until the yes')
      : which === 'plan' && bug
        ? html`<span class="off">bugs have no plan</span>`
        : over || (recordedInPart && which === 'plan')
          ? NOT_RECORDED
          : NOT_YET;
  };
  const found = ticket.found,
    mistakes = mistakesOf(ticket),
    withoutNumber = found ? found.without_a_number : 0,
    testsRecorded = !!history && history.results_recorded,
    foundBy = found
      ? [
          ['expert', 'by the expert'],
          ['attack', 'by the security review'],
          ['tests', 'by tests']
        ]
          .filter(([k]) => found[k])
          .map(([k, l]) => found[k] + ' ' + l)
          .concat(
            withoutNumber ? `${withoutNumber} ${plural(withoutNumber, "review doesn't", "reviews don't")} say how many` : [],
            testsRecorded ? (history.results_since ? 'tests recorded since ' + dateAndTime(history.results_since) : []) : 'tests not recorded'
          )
      : [],
    size = ticket.size,
    linesText = lines => (lines == null ? (over ? NOT_RECORDED : NOT_YET) : withCommas(lines));
  const reviewsPart = pairList([
    ['Reviews of the plan', roundsOf('plan')],
    ['Reviews of the code', roundsOf('code')],
    [
      'Mistakes found before the merge',
      !(mistakes instanceof Markup) && (foundBy.length || recordedInPart)
        ? withSmall(mistakes, [...foundBy, recordedInPart ? sinceWords : ''].filter(Boolean).join(', '))
        : mistakes
    ]
  ]);
  const sizePart = pairList([
      ['New lines of code', linesText(size.lines)],
      ['Lines in documents and plans', linesText(size.documents)],
      ['Deleted lines', linesText(size.deleted)],
      hasBranchLine(ticket) ? ['New lines on its branch, at the last step', branchLines(ticket)] : null,
      [
        'Tokens',
        size.new == null
          ? tokensOf(ticket)
          : withSmall(
              tokensOf(ticket),
              `${inUnit(size.new, 'tokens')} new, ${inUnit(size.read, 'tokens')} read again from the cache${size.lost_logs ? `, the logs of ${size.lost_logs} ${plural(size.lost_logs, 'step')} are gone` : ''}${recordedInPart ? ', ' + sinceWords : ''}`
            )
      ]
    ]),
    onlyThisTicket = VIEW.tickets.size === 1 && VIEW.tickets.has(ticket.code);
  return html`<div class="ph tkh"><div class="l1">${OPEN_TICKET.list ? html`<button type="button" class="close bk" id="bk">${BACK_ICON}Back to the list</button>` : html`<span></span>`}<button type="button" class="close" data-close>${CLOSE_ICON}Close</button></div>
<h2 id="tt" tabindex="-1">${ticket.name || ticket.code}</h2><p class="cd">${ticket.code}, ${bug ? 'bug' : 'task'}, ${versionLabel(ticket.version || '')}</p><p class="st5 ${status[1]}"><i></i>${status[0]}</p>${ticket.now == null ? NOTHING : html`<p class="now5">Now: ${colorMark(ticket.now)}${MINUTE_KINDS[ticket.now][0]}</p>${whatNext(ticket.code, ticket.now, ticket.waits_for, DATA.numbers.numbers.in_progress?.working || {})}`}</div>
<div class="pl" id="tvs">${OPEN_TICKET.right && OPEN_TICKET.right !== '1' ? html`<p class="ctx">In the list: <b>${OPEN_TICKET.right}</b>. Below are the numbers of the whole ticket, all days together.</p>` : NOTHING}
${ticketSection('', bug ? 'Reported' : 'Asked for', request)}${ticketSection('', 'Who', people)}${ticketSection('when', 'When', html`<ol class="tl5">${timeline}</ol>${durations.length ? pairList(durations) : NOTHING}`)}${ticketSection('hist', 'History', historyPart)}${ticketSection('time', 'Time', timePart)}${ticketSection('rev', 'Reviews', reviewsPart)}${ticketSection('size', 'Size', sizePart)}
<div class="end5">${ticket.page ? html`<a class="lk" href="${ticket.page}" target="_blank" rel="noopener noreferrer">Full text in Notion</a>` : html`<span></span>`}<button type="button" class="txt" id="ton">${onlyThisTicket ? 'Show all tickets on the page again' : 'Show only this ticket on the page'}</button></div></div>`;
}
/* between two times, whichever of them came first. Where one of them is only a day, whole days count */
const wholeTimes = (from, to) => from.length === 19 && to.length === 19,
  isEarlier = (time, than) => (wholeTimes(time, than) ? realHourOf(time) < realHourOf(than) : dayOf(time) < dayOf(than));
const timeBetween = (from, to) => {
  if (wholeTimes(from, to)) return durationText(Math.abs(realHourOf(to) - realHourOf(from)));
  const days = Math.abs(dayOf(to) - dayOf(from));
  return days ? days + ' d' : 'same day';
};
/* work can begin before somebody writes the ticket */
const laterText = (from, to) => {
  const text = timeBetween(from, to),
    days = text.match(/^(\d+) d$/);
  return text === 'same day'
    ? 'the same day'
    : (days && !wholeTimes(from, to) ? days[1] + ' ' + plural(+days[1], 'day') : text) + (isEarlier(to, from) ? ' earlier' : ' later');
};
function showPane(on) {
  find('#panel').hidden = !on;
  document.body.classList.toggle('po', on);
  if (!on) document.body.classList.remove('pw');
  find('#panel').setAttribute('aria-modal', String(innerWidth < 900));
  find('.page').inert = on && innerWidth < 900;
}
function markRow(code) {
  findAll('[data-tk].cur').forEach(button => {
    button.classList.remove('cur');
    button.removeAttribute('aria-current');
  });
  if (code)
    findAll(`[data-tk="${quoted(code)}"]`).forEach(button => {
      button.classList.add('cur');
      button.setAttribute('aria-current', 'true');
    });
}
function openTicket(code, button) {
  const inList = !!button?.closest('#pl'),
    inTicket = button?.closest('#tv') && OPEN_TICKET,
    listAround = button?.closest('ol'),
    row = button?.closest('.why')?.dataset.of,
    selector = row ? ` .why[data-of="${quoted(row)}"] [data-tk="${quoted(code)}"]` : ` [data-tk="${quoted(code)}"]:not(.why *)`,
    backTo = inList ? '#pl' + selector : !button || button.id === 'tq' ? '#tq' : (listAround ? '#' + listAround.id : '#list') + selector,
    scrolled = inList ? find('#plw').scrollTop : 0;
  holdInPlace(button, () => {
    if (!inList && !inTicket) {
      CONTROLS.panel = null;
      findAll('.n.cur').forEach(x => x.classList.remove('cur'));
    }
    OPEN_TICKET = inTicket ? {...inTicket, code, right: undefined} : {code, list: inList, y: scrolled, ret: backTo, right: button?.dataset.r}; // from one ticket to the next: the way back stays
    showPane(true);
  });
  fillTicket(1);
}
async function fillTicket(focus) {
  const code = OPEN_TICKET.code,
    pane = find('#tv');
  find('#lv').hidden = true;
  pane.hidden = false;
  find('#panel').setAttribute('aria-labelledby', 'tt');
  markRow(code);
  if (isErrand(code)) TICKETS_FETCHED[code] = errandOf(code);
  if (!TICKETS_FETCHED[code]) {
    pane.dataset.c = '';
    hideZoomTip();
    delete ZOOMS.hist;
    const known = TICKET_BY_CODE[code],
      showHead = body =>
        put(
          pane,
          html`<div class="ph tkh"><div class="l1"><span></span><button type="button" class="close" data-close>${CLOSE_ICON}Close</button></div><h2 id="tt" tabindex="-1">${known?.name || code}</h2><p class="cd">${code}</p></div><div class="pl"><p class="note5">${body}</p></div>`
        );
    showHead('Loading');
    if (focus) find('#tt').focus({preventScroll: true});
    try {
      const answer = await ask('/ticket', [['code', code]]);
      TICKETS_FETCHED[code] = answer; // not in one line: new numbers can put another object there while this one is on its way
    } catch {
      if (OPEN_TICKET?.code === code) showHead(html`Couldn't load the ticket. <button type="button" class="txt" data-again="ticket">Retry</button>`);
      return;
    }
    if (OPEN_TICKET?.code !== code) return;
  }
  const ticket = TICKETS_FETCHED[code],
    history = ticket.history,
    scrolled = find('#tvs')?.scrollTop || 0,
    same = pane.dataset.c === code,
    zoomKept = same && ZOOMS.hist ? [ZOOMS.hist.a, ZOOMS.hist.b] : null;
  makeTicketInfo(ticket);
  if (ticket.isErrand) {
    const own = ticket.sums[TAKEN_KIND] > 0,
      taken = 'From the moment the agent took it until it said that it was done. That isn\'t work in every minute';
    DRAWN_INFO['tv-hist'][1] = ['What it shows', own ? taken + '.' : 'Real time, from the first to the last thing that is recorded. Nobody records when such an errand is over.'];
    if (own) DRAWN_INFO['tv-time'] = [['What it counts', taken + ', so no other number of this page has it.']];
  }
  pane.dataset.c = code;
  document.body.classList.toggle('pw', !!history && history.days.length >= 20);
  put(pane, ticket.isErrand ? errandMarkup(ticket) : ticketMarkup(ticket));
  hideZoomTip();
  delete ZOOMS.hist;
  if (history) {
    historyZoom(history, zoomKept);
    paintZoom('hist');
  }
  watchWidths();
  find('#tvs').scrollTop = same ? scrolled : 0;
  if (focus) find('#tt').focus({preventScroll: true});
  const words = find('#tq5 p');
  if (words && words.scrollHeight > words.clientHeight + 2) find('#tmore').hidden = false;
}
function noTicket() {
  OPEN_TICKET = null;
  hideZoomTip();
  delete ZOOMS.hist;
  const pane = find('#tv');
  pane.hidden = true;
  put(pane, NOTHING);
  pane.dataset.c = '';
  find('#lv').hidden = false;
  find('#panel').setAttribute('aria-labelledby', 'pt');
  document.body.classList.remove('pw');
}
function backToList() {
  const {ret: backTo, y: scrolled} = OPEN_TICKET;
  noTicket();
  markRow();
  find('#plw').scrollTop = scrolled;
  find(backTo)?.focus({preventScroll: true});
}
/* what was clicked stays where it is while the page makes room for the pane */
function holdInPlace(element, move) {
  const topBefore = element?.getBoundingClientRect().top;
  move();
  if (element && element.offsetParent && innerWidth >= 900) {
    const moved = element.getBoundingClientRect().top - topBefore;
    if (Math.abs(moved) > 1) scrollBy({top: moved, behavior: 'instant'});
  }
}
function openPanel(id) {
  const button = find(`[data-n="${quoted(id)}"]`);
  holdInPlace(button, () => {
    if (OPEN_TICKET) {
      noTicket();
      markRow();
    }
    CONTROLS.panel = id;
    showPane(true);
  });
  fillPanel();
  find('#pt').focus({preventScroll: true});
}
/* the X closes everything; the focus goes back to where the pane was opened from */
function closePanel(back = true) {
  const id = CONTROLS.panel,
    ticket = OPEN_TICKET;
  if (!id && !ticket) return;
  CONTROLS.panel = null;
  const button = ticket && !ticket.list ? find(ticket.ret) : find(`[data-n="${quoted(id || '')}"]`);
  if (ticket) noTicket();
  markRow();
  find('.page').inert = false;
  holdInPlace(button, () => showPane(false));
  findAll('.n.cur').forEach(x => x.classList.remove('cur'));
  if (back && button) button.focus({preventScroll: true});
}

/* ---------- 8. loading, controls, keys ---------- */
/* before the first numbers: the gray blocks with their headings, at the height they have later */
const SECTION_NAMES = [
  ['Tasks', 2],
  ['In progress', 2],
  ['In flight', 2],
  ['Time', 3],
  ['Lines of code', 1],
  ['Tokens', 1],
  ['Agentic time', 1],
  ['Tests', 2],
  ['Blocked time', 1],
  ['Quality', 1],
  ['Accounts', 1],
  ['Machines', 1]
];
function drawWaiting(bars) {
  const bar = bars ? html`<span class="bar1"></span>` : NOTHING;
  find('#list').classList.add('wait');
  put(
    find('#list'),
    html`${SECTION_NAMES.map(([n, k]) => html`<section class="sec"><div class="row ${linesInBar(k)}"><div class="name"><h2><span>${CHEVRON}${n}</span></h2></div>${bars ? html`<div class="spk">${bar}</div>` : NOTHING}${Array.from({length: k}, () => html`<div class="hl"><span class="hn"><span class="num">${bar}</span></span><div class="cw">${bar}</div></div>`)}</div></section>`)}`
  );
}
/* the one line under the header: nothing, or what is wrong, and whether trying again can help */
function tell(text, retry) {
  const line = find('#state');
  line.hidden = !text;
  put(line, text ? html`<span>${text}</span>${retry ? html`<button type="button" class="ctl" data-again="numbers">Retry</button>` : NOTHING}` : NOTHING);
}
const numbersTime = () =>
  dayOf(DATA.start.until) === dayOf(new Date().toISOString().slice(0, 19).replace('T', ' '))
    ? clockTime(wallHourOf(DATA.start.until))
    : dateAndTime(DATA.start.until);
let LOAD_NUMBER = 0,
  LOADED_AT = 0;
/* fetches what the controls say and draws it. While it is on its way, and when it fails, the numbers before stay */
async function load(fresh) {
  const mine = ++LOAD_NUMBER,
    needsStart = !DATA.start || fresh;
  find('#list').setAttribute('aria-busy', 'true');
  if (DATA.start) drawHead();
  try {
    const start = needsStart ? await ask('/start') : null;
    if (mine !== LOAD_NUMBER) return;
    if (start) {
      const lastBefore = LAST;
      takeStart(start);
      if (!VIEW) {
        CONTROLS.b = LAST;
        CONTROLS.a = Math.max(FIRST, LAST - 29);
        takeShown();
      } else if (lastBefore !== LAST && CONTROLS.b === lastBefore) {
        const length = CONTROLS.b - CONTROLS.a;
        CONTROLS.b = LAST;
        CONTROLS.a = Math.max(FIRST, LAST - length);
      }
      for (const [filter, stillThere] of [
        ['agents', x => AGENTS.includes(x)],
        ['versions', x => start.tickets.some(t => t.version === x)],
        ['tickets', x => TICKET_BY_CODE[x]]
      ])
        CONTROLS[filter] = new Set([...CONTROLS[filter]].filter(stillThere));
      drawHead();
    }
    const view = controlsNow(),
      days = askedPairs(view).slice(0, 2),
      [numbers, machines] = await Promise.all([ask('/numbers', askedPairs(view)), ask('/machines', days)]);
    if (mine !== LOAD_NUMBER) return;
    /* a new file came in between: the days and names of the first answer may be old */
    if (numbers.until !== DATA.start.until && !fresh) return load(true);
    DATA = {...DATA, numbers, machines};
    VIEW = view;
    TICKETS_FETCHED = {};
    LOADED_AT = Date.now();
    find('#list').classList.remove('wait');
    find('#list').setAttribute('aria-busy', 'false');
    tell(DATA.start.late ? `These numbers are from ${dateAndTime(DATA.start.until)}. Nothing newer has come in.` : '');
    draw();
    drawMenus();
  } catch (error) {
    if (mine !== LOAD_NUMBER) return;
    find('#list').setAttribute('aria-busy', 'false');
    if (!('status' in error)) console.error(error); // a mistake of this page, and not of the way

    if (error.status === 403) {
      VIEW = null;
      DATA = {};
      closePanel(false);
      find('#cmp').textContent = '';
      for (const x of ['#cmpi', '#cmpx']) put(find(x), NOTHING);
      drawHead();
      drawWaiting(false);
      tell(
        "This page isn't open for you on this device." +
          (error.said.address ? ` If it should be, pass on the address of this device: ${error.said.address}` : '')
      );
      return;
    }
    if (error.status === 503 && error.said.state === 'loading' && !VIEW) {
      setTimeout(() => {
        if (mine === LOAD_NUMBER) load(true);
      }, 2000);
      return;
    }
    if (!VIEW) {
      drawWaiting(false);
      tell(error.newer ? NEWER_PAGE : "Couldn't load the numbers.", !error.newer);
      return;
    }
    Object.assign(CONTROLS, {a: VIEW.a, b: VIEW.b}, Object.fromEntries(FILTERS.map(k => [k, new Set(VIEW[k])])));
    drawHead();
    drawMenus();
    tell(error.newer ? NEWER_PAGE : `Couldn't load new numbers. These are from ${numbersTime()}.`, !error.newer);
  }
}
/* the controls, from CONTROLS */
const quickSpans = () => ({today: [LAST, LAST], d7: [Math.max(FIRST, LAST - 6), LAST], d30: [Math.max(FIRST, LAST - 29), LAST]});
function drawHead() {
  find('#from b').textContent = shortDateAndYear(CONTROLS.a);
  find('#to b').textContent = shortDateAndYear(CONTROLS.b);
  find('#zone').textContent = DATA.start ? `${DATA.start.zone} days, midnight to midnight` : '';
  const spans = DATA.start ? quickSpans() : {};
  findAll('[data-p]').forEach(b =>
    b.setAttribute('aria-pressed', String(!!spans[b.dataset.p] && spans[b.dataset.p][0] === CONTROLS.a && spans[b.dataset.p][1] === CONTROLS.b))
  );
  const versionChosen = VERSIONS.find(v => CONTROLS.versions.size === 1 && CONTROLS.versions.has(v.name) && CONTROLS.a === v.a && CONTROLS.b === v.b);
  find('#dv span').textContent = 'Dates of ' + (versionChosen ? versionChosen.name : 'a version');
  find('#dv').setAttribute('aria-pressed', String(!!versionChosen));
  const chips = [
    ...[...CONTROLS.agents].map(x => ['agents', x, agentName(x)]),
    ...[...CONTROLS.versions].map(x => ['versions', x, versionLabel(x)]),
    ...[...CONTROLS.tickets].map(x => ['tickets', x, x])
  ];
  put(
    find('#chips'),
    html`${chips.map(([filter, value, name]) => html`<button type="button" class="chip" data-rm="${filter}" data-v="${value}" aria-label="Remove the filter ${name}">${name}${CLOSE_ICON}</button>`)}${chips.length ? html`<button type="button" class="txt" id="clear">Clear all</button>` : NOTHING}`
  );
  find('#chips').hidden = !chips.length;
  put(find('#fbtn'), html`Filters${chips.length ? ` (${chips.length})` : ''}${DOWN_ICON}`);
}
/* the numbers, from VIEW */
function draw() {
  if (!VIEW) return;
  for (const kept of [NUMBERS_SHOWN, CHARTS, DRAWN_INFO]) for (const key in kept) delete kept[key];
  hideTip();
  const numbers = DATA.numbers,
    before = {a: dayNumber(numbers.before_from), b: dayNumber(numbers.before_to)},
    points = numbers.bars.map(([a, b]) => ({a: dayNumber(a), b: dayNumber(b)}));
  VIEW.a = dayNumber(numbers.from);
  VIEW.b = dayNumber(numbers.to);
  SPAN = {n: numbers.days, pre: before, bins: points, week: points.some(b => b.b > b.a), cmpAll: before.a >= FIRST};
  fixedTexts();
  takeMachines(DATA.machines);
  const sections = [tasksSection, progressSection, flightSection, hoursSection, linesSection, tokensSection, timeSection, testsSection, blockedSection, qualitySection, accountsSection, machinesSection].map(
    f => f()
  );
  put(find('#list'), html`${sections}`);
  for (const group of ['mach', 'flight']) if (ZOOMS[group]) paintZoom(group);
  watchWidths();
  /* a number opened in the side panel shows the (i) of its line there too */
  findAll('#list [data-n]').forEach(button => {
    const rowAround = button.closest('.row'),
      infoAround = rowAround && (find(':scope>.name [data-i]', rowAround) || find('[data-i]', rowAround));
    if (infoAround && NUMBERS_SHOWN[button.dataset.n]) NUMBERS_SHOWN[button.dataset.n].ik = infoAround.dataset.i;
  });
  const compared = SPAN.cmpAll ? `Compared with ${dateRange(before.a, before.b)}` : `Nothing to compare with: the data begins on ${shortDateAndYear(FIRST)}`;
  find('#cmp').textContent = compared;
  put(find('#cmpi'), infoButton('cmp', compared));
  put(find('#cmpx'), explanation('cmp'));
  drawHead();
  if (OPEN_TICKET && isErrand(OPEN_TICKET.code) && !errandOf(OPEN_TICKET.code)) closePanel(false); // not in the days or filters chosen now
  if (CONTROLS.panel && !NUMBERS_SHOWN[CONTROLS.panel]) {
    if (OPEN_TICKET) {
      CONTROLS.panel = null;
      OPEN_TICKET.list = false;
      OPEN_TICKET.ret = '#tq';
    } else closePanel(false);
  }
  if (CONTROLS.panel && !(OPEN_TICKET && OPEN_TICKET.list)) fillPanel();
  if (OPEN_TICKET) fillTicket();
}
/* after a change of the controls. The focus goes to `focusTo` once the page is drawn, unless somebody moved it meanwhile */
const reload = async focusTo => {
  await load();
  if (focusTo && (document.activeElement === document.body || !document.activeElement)) find(focusTo)?.focus({preventScroll: true});
};

/* calendar */
let CALENDAR = null;
function closeMenus(except) {
  if (CALENDAR && except !== 'cal') {
    find('#cal')?.remove();
    find('#from').setAttribute('aria-expanded', 'false');
    find('#to').setAttribute('aria-expanded', 'false');
    CALENDAR = null;
  }
  if (except !== 'menu') {
    findAll('.pop.menu').forEach(p => (p.hidden = true));
    findAll('[data-menu]').forEach(b => b.setAttribute('aria-expanded', 'false'));
  }
  if (except !== 'tix') {
    find('#tl').hidden = true;
    find('#tq').setAttribute('aria-expanded', 'false');
  }
}
function openCalendar(which) {
  closeMenus();
  CALENDAR = {w: which, f: which === 'from' ? CONTROLS.a : CONTROLS.b};
  find('#' + which).setAttribute('aria-expanded', 'true');
  const calendar = document.createElement('div');
  calendar.id = 'cal';
  calendar.className = 'pop cal' + (which === 'to' && find('.page').clientWidth < 480 ? ' right' : '');
  calendar.setAttribute('role', 'dialog');
  calendar.setAttribute('aria-label', which === 'from' ? 'First day' : 'Last day');
  find('#' + which).after(calendar);
  drawCalendar();
  focusDay();
}
const focusDay = () => find(`#cal [data-d="${CALENDAR.f}"]`)?.focus({preventScroll: true}),
  withinDays = d => Math.max(FIRST, Math.min(LAST, d));
function drawCalendar() {
  const date = utcDate(CALENDAR.f),
    year = date.getUTCFullYear(),
    month = date.getUTCMonth(),
    firstDay = dayOfDate(year, month, 1),
    dayCount = new Date(Date.UTC(year, month + 1, 0)).getUTCDate(),
    emptyBefore = (utcDate(firstDay).getUTCDay() + 6) % 7,
    weeks = [];
  for (let dayOfMonth = 1 - emptyBefore; dayOfMonth <= dayCount;) {
    const week = [];
    for (let weekday = 0; weekday < 7; weekday++, dayOfMonth++) {
      if (dayOfMonth < 1 || dayOfMonth > dayCount) {
        week.push(html`<td></td>`);
        continue;
      }
      const day = firstDay + dayOfMonth - 1,
        look = [
          day >= CONTROLS.a && day <= CONTROLS.b ? 'in' : '',
          day === CONTROLS.a ? 'a' : '',
          day === CONTROLS.b ? 'b' : '',
          day === LAST ? 'today' : ''
        ].join(' ');
      week.push(
        html`<td class="${look}" role="gridcell" aria-selected="${String(day >= CONTROLS.a && day <= CONTROLS.b)}"><button type="button" data-d="${day}" tabindex="${day === CALENDAR.f ? 0 : -1}" ${day > LAST || day < FIRST ? html`disabled` : NOTHING} aria-label="${WEEKDAYS[weekday]}, ${MONTHS[month]} ${dayOfMonth}, ${year}">${dayOfMonth}</button></td>`
      );
    }
    weeks.push(html`<tr>${week}</tr>`);
  }
  put(
    find('#cal'),
    html`<div class="calh"><button type="button" data-mv="-1" aria-label="Previous month" ${firstDay <= FIRST ? html`disabled` : NOTHING}><span style="transform:rotate(180deg)">${CHEVRON}</span></button><strong aria-live="polite">${MONTHS[month]} ${year}</strong><button type="button" data-mv="1" aria-label="Next month" ${firstDay + dayCount > LAST ? html`disabled` : NOTHING}>${CHEVRON}</button></div><table role="grid"><thead><tr>${WEEKDAYS.map(w => html`<th scope="col">${w}</th>`)}</tr></thead><tbody>${weeks}</tbody></table>`
  );
}
const moveMonth = months => {
  const date = utcDate(CALENDAR.f),
    year = date.getUTCFullYear(),
    month = date.getUTCMonth() + months,
    lastOfMonth = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
  CALENDAR.f = withinDays(dayOfDate(year, month, Math.min(date.getUTCDate(), lastOfMonth)));
  drawCalendar();
};
function pickDay(day) {
  const which = CALENDAR.w;
  if (which === 'from') {
    CONTROLS.a = day;
    if (CONTROLS.b < day) CONTROLS.b = day;
  } else {
    CONTROLS.b = day;
    if (CONTROLS.a > day) CONTROLS.a = day;
  }
  closeMenus();
  find('#' + which).focus();
  reload();
}

/* filters */
function drawMenus() {
  const checkbox = (filter, value, name) =>
    html`<button type="button" class="opt" role="menuitemcheckbox" aria-checked="${String(CONTROLS[filter].has(value))}" data-f="${filter}" data-v="${value}"><span class="box">${TICK_ICON}</span>${name}</button>`;
  put(find('#m-agent'), html`${AGENTS.map(a => checkbox('agents', a, agentName(a)))}`);
  put(find('#m-ver'), html`${[...VERSIONS].reverse().map(v => checkbox('versions', v.name, v.label))}`);
  put(
    find('#m-span'),
    html`${[...VERSIONS]
      .reverse()
      .filter(v => v.first && v.last)
      .map(
        v => html`<button type="button" class="opt" role="menuitem" data-span="${v.name}"><span>${v.label}<small>${dateRange(v.a, v.b)}</small></span></button>`
      )}`
  );
}
let FINDER_INDEX = 0,
  FINDER_TICKETS = [];
function drawFinder() {
  const typed = find('#tq').value.trim().toLowerCase();
  FINDER_TICKETS =
    typed && DATA.start
      ? DATA.start.tickets
          .filter(t => (t.code + ' ' + (t.name || '')).toLowerCase().includes(typed) && !CONTROLS.tickets.has(t.code))
          .sort((a, b) => b.code.toLowerCase().startsWith(typed) - a.code.toLowerCase().startsWith(typed))
          .slice(0, 8)
      : [];
  FINDER_INDEX = Math.min(FINDER_INDEX, Math.max(0, FINDER_TICKETS.length - 1));
  const listElement = find('#tl');
  listElement.hidden = !typed;
  find('#tq').setAttribute('aria-expanded', String(!!typed));
  put(
    listElement,
    FINDER_TICKETS.length
      ? html`${FINDER_TICKETS.map((t, i) => html`<div class="opt${i === FINDER_INDEX ? ' on' : ''}" role="option" id="to${i}" aria-selected="false" data-t="${t.code}"><span>${t.name}<small>${[t.code, versionLabel(t.version || ''), t.agent && agentName(t.agent)].filter(Boolean).join(', ')}</small></span></div>`)}`
      : html`<div class="none">No ticket with these words.</div>`
  );
  find('#tq').setAttribute('aria-activedescendant', FINDER_TICKETS.length && typed ? 'to' + FINDER_INDEX : '');
}
/* a ticket in the finder opens its pane. The button in the pane shows only this ticket on the page */
const openFound = code => {
  closeMenus();
  if (VIEW) openTicket(code, find('#tq'));
};

document.addEventListener('keydown', event => {
  const focused = document.activeElement;
  if (chartKey(event) || zoomKey(event)) {
    event.preventDefault();
    return;
  }
  if (CALENDAR && find('#cal').contains(focused) && focused.dataset.d != null) {
    const weekday = (utcDate(CALENDAR.f).getUTCDay() + 6) % 7,
      move = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7, Home: -weekday, End: 6 - weekday}[event.key];
    if (move != null) {
      event.preventDefault();
      CALENDAR.f = withinDays(CALENDAR.f + move);
      drawCalendar();
      focusDay();
      return;
    }
    if (event.key === 'PageUp' || event.key === 'PageDown') {
      event.preventDefault();
      moveMonth(event.key === 'PageUp' ? -1 : 1);
      focusDay();
      return;
    }
  }
  if (event.key === 'Escape') {
    if (CALENDAR) {
      const which = CALENDAR.w;
      closeMenus();
      find('#' + which).focus();
      return;
    }
    const menu = findAll('.pop.menu').find(p => !p.hidden);
    if (menu) {
      closeMenus();
      find(`[data-menu="${menu.id}"]`).focus();
      return;
    }
    if (!find('#tl').hidden) {
      closeMenus();
      return;
    }
    if (CONTROLS.panel || OPEN_TICKET) {
      OPEN_TICKET && OPEN_TICKET.list ? backToList() : closePanel();
      return;
    }
    if (CONTROLS.info.size) {
      const nearest = focused?.closest?.('.ex')?.id.slice(2) || focused?.dataset?.i,
        key = CONTROLS.info.has(nearest) ? nearest : [...CONTROLS.info].pop();
      showInfo(key, false, true);
      return;
    }
  }
  const menu = focused?.closest?.('.pop.menu');
  if (menu && (event.key === 'ArrowDown' || event.key === 'ArrowUp')) {
    event.preventDefault();
    const choices = findAll('.opt', menu),
      index = choices.indexOf(focused);
    choices[(index + (event.key === 'ArrowDown' ? 1 : -1) + choices.length) % choices.length].focus();
  }
  const radios = focused?.closest?.('.seg');
  if (radios && /Arrow(Left|Right)/.test(event.key)) {
    event.preventDefault();
    const kinds = ['step', 'agent', 'model'];
    setTokensBy(kinds[(kinds.indexOf(CONTROLS.by) + (event.key === 'ArrowRight' ? 1 : 2)) % 3]);
  }
  if (event.key === 'Tab' && (CONTROLS.panel || OPEN_TICKET) && innerWidth < 900) {
    const focusable = findAll('button,a,[tabindex="0"]', find('#panel')).filter(b => b.checkVisibility());
    if (event.shiftKey && (focused === focusable[0] || focused.id === 'pt' || focused.id === 'tt')) {
      event.preventDefault();
      focusable[focusable.length - 1].focus();
    } else if (!event.shiftKey && focused === focusable[focusable.length - 1]) {
      event.preventDefault();
      focusable[0].focus();
    }
  }
});
document.addEventListener('focusin', event => {
  if (CALENDAR && !event.target.closest('#cal,#from,#to')) closeMenus();
  else if (findAll('.pop.menu').some(p => !p.hidden) && !event.target.closest('.pick')) closeMenus();
});
const setTokensBy = kind => {
  CONTROLS.by = kind;
  draw();
  find(`[data-by="${kind}"]`)?.focus({preventScroll: true});
};
const CLICKS = [
  ['[data-i]', b => showInfo(b.dataset.i, !CONTROLS.info.has(b.dataset.i))],
  ['[data-n]', b => openPanel(b.dataset.n)],
  ['[data-tk]', b => openTicket(b.dataset.tk, b)],
  [
    '[data-zg]',
    button => {
      if (button.getAttribute('aria-disabled') !== 'true') zoomButtonPressed(button);
    }
  ],
  ['#bk', backToList],
  [
    '[data-more]',
    button => {
      const rest = button.parentElement.nextElementSibling;
      button.parentElement.remove();
      rest.hidden = false;
      find('button', rest)?.focus({preventScroll: true});
    }
  ],
  ['[data-again]', b => ({list: fillPanel, ticket: () => fillTicket(1), numbers: () => load(true)})[b.dataset.again]()],
  [
    '#tmore',
    button => {
      const open = find('#tq5').classList.toggle('all');
      button.textContent = open ? 'less' : 'more';
      button.setAttribute('aria-expanded', String(open));
    }
  ],
  [
    '#ton',
    () => {
      const code = OPEN_TICKET.code,
        onlyThis = CONTROLS.tickets.size === 1 && CONTROLS.tickets.has(code);
      CONTROLS.tickets = new Set(onlyThis ? [] : [code]);
      if (innerWidth < 900) {
        OPEN_TICKET.ret = '#tq';
        closePanel();
      }
      reload('#ton');
    }
  ],
  [
    '[data-k]',
    button => {
      const key = button.dataset.k,
        open = !CONTROLS.open.has(key);
      open ? CONTROLS.open.add(key) : CONTROLS.open.delete(key);
      button.setAttribute('aria-expanded', String(open));
      document.getElementById(button.getAttribute('aria-controls')).hidden = !open;
    }
  ],
  [
    '#from,#to',
    button => {
      if (!DATA.start) return;
      if (CALENDAR && CALENDAR.w === button.id) closeMenus();
      else openCalendar(button.id);
    }
  ],
  [
    '[data-mv]',
    button => {
      const months = button.dataset.mv;
      moveMonth(+months);
      const arrowButton = find(`#cal [data-mv="${months}"]`);
      (arrowButton.disabled ? find(`#cal [data-d="${CALENDAR.f}"]`) : arrowButton).focus();
    }
  ],
  ['[data-d]', b => pickDay(+b.dataset.d)],
  [
    '[data-p]',
    button => {
      if (DATA.start) {
        [CONTROLS.a, CONTROLS.b] = quickSpans()[button.dataset.p];
        reload();
      }
    }
  ],
  [
    '[data-menu]',
    button => {
      const menu = find('#' + button.dataset.menu),
        opens = menu.hidden && DATA.start;
      closeMenus();
      if (opens) {
        drawMenus();
        menu.hidden = false;
        button.setAttribute('aria-expanded', 'true');
        find('.opt', menu)?.focus();
      }
    }
  ],
  [
    '[data-f]',
    button => {
      const chosen = CONTROLS[button.dataset.f],
        value = button.dataset.v;
      chosen.has(value) ? chosen.delete(value) : chosen.add(value);
      button.setAttribute('aria-checked', String(chosen.has(value)));
      reload();
    }
  ],
  [
    '[data-span]',
    button => {
      const version = VERSION_BY_NAME[button.dataset.span];
      CONTROLS.a = withinDays(version.a);
      CONTROLS.b = withinDays(version.b);
      CONTROLS.versions = new Set([version.name]);
      CONTROLS.tickets.clear();
      closeMenus();
      find('#dv').focus();
      reload();
    }
  ],
  ['[data-t]', b => openFound(b.dataset.t)],
  [
    '[data-rm]',
    button => {
      CONTROLS[button.dataset.rm].delete(button.dataset.v);
      reload('#chips button');
    }
  ],
  [
    '#clear',
    () => {
      FILTERS.forEach(k => CONTROLS[k].clear());
      reload('#all');
    }
  ],
  ['[data-by]', b => setTokensBy(b.dataset.by)],
  [
    '#fall',
    () => {
      FLIGHT_ALL = !FLIGHT_ALL;
      draw();
      find('#fall')?.focus({preventScroll: true});
    }
  ],
  [
    '#all',
    () => {
      CONTROLS.open = new Set(findAll('[data-k]').map(x => x.dataset.k));
      draw();
    }
  ],
  [
    '#none',
    () => {
      CONTROLS.open.clear();
      draw();
    }
  ],
  ['#fbtn', b => b.setAttribute('aria-expanded', String(find('.tools').classList.toggle('show')))],
  ['#pc,[data-close]', () => closePanel()]
];
document.addEventListener('click', event => {
  const clickedIn = s => event.target.closest(s);
  if ((CONTROLS.panel || OPEN_TICKET) && !clickedIn('#panel') && !clickedIn('[data-n],[data-tk],[data-t],.zc,[data-zg]')) closePanel(false);
  if (!clickedIn('.pick')) closeMenus();
  chartClicked(event);
  for (const [selector, action] of CLICKS) {
    const button = clickedIn(selector);
    if (button) {
      if (!button.disabled) action(button);
      return;
    }
  }
});
/* open or close one explanation */
function showInfo(key, on, back) {
  on ? CONTROLS.info.add(key) : CONTROLS.info.delete(key);
  const box = document.getElementById('i-' + key),
    button = find(`[data-i="${quoted(key)}"]`);
  if (box) box.hidden = !on;
  if (button) {
    button.setAttribute('aria-expanded', String(on));
    if (back) button.focus({preventScroll: true});
  }
}
find('#tq').addEventListener('input', () => {
  FINDER_INDEX = 0;
  closeMenus('tix');
  drawFinder();
});
find('#tq').addEventListener('keydown', event => {
  if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
    event.preventDefault();
    FINDER_INDEX = Math.max(0, Math.min(FINDER_TICKETS.length - 1, FINDER_INDEX + (event.key === 'ArrowDown' ? 1 : -1)));
    drawFinder();
  } else if (event.key === 'Enter' && FINDER_TICKETS[FINDER_INDEX]) openFound(FINDER_TICKETS[FINDER_INDEX].code);
});
/* new numbers come every hour. A page that was left open takes them when somebody looks at it again */
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && VIEW && Date.now() - LOADED_AT > 6e5) load(true);
});

/* the days of this device until the server says from when to when it has numbers */
const now = new Date();
CONTROLS.b = dayOfDate(now.getFullYear(), now.getMonth(), now.getDate());
CONTROLS.a = CONTROLS.b - 29;
put(find('#pc'), html`${CLOSE_ICON}Close`);
findAll('[data-menu]').forEach(b =>
  b.append(
    ...(() => {
      const holder = document.createElement('span');
      put(holder, DOWN_ICON);
      return holder.childNodes;
    })()
  )
);
drawHead();
drawWaiting(true);
load();
