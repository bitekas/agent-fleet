'use strict';
/* The statistics page. dashboard.py hands over every number; this file draws them and never adds rows up.

   1  markup, words, the clock        5  one zoom for the machines and the history of a ticket
   2  what the server says            6  the nine sections
   3  the (i) of every line           7  the pane: behind a number, and one ticket
   4  charts                          8  loading, controls, keys

   WHAT HAS TO STAY TRUE
   * Every piece of markup is made by html`...`, which escapes each value, and reaches the page through put(). Names and words of
     people come from the tracker and the chat, so anybody who can write there could otherwise write into this page. The server's
     rules let the browser refuse any other way (Trusted Types), and dashboard.test.py plants such words.
   * null means "not recorded" and is never drawn as 0. A comparison is shown only when all the days before were recorded.
   * S is what the controls say, V is what the shown numbers are of. They differ while numbers are on their way, and the sections
     draw from V alone. When loading fails, the controls go back to V, so dates and numbers always belong together. */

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
const flat = v =>
  v instanceof Markup
    ? v.text
    : Array.isArray(v)
      ? v.map(flat).join('')
      : v == null || typeof v === 'boolean'
        ? ''
        : String(v).replace(/[&<>"']/g, c => SIGNS[c]);
const html = (parts, ...values) => new Markup(parts.map((p, i) => (i ? flat(values[i - 1]) + p : p)).join(''));
const POLICY = window.trustedTypes ? trustedTypes.createPolicy('page', {createHTML: s => s}) : {createHTML: s => s};
function put(el, markup) {
  if (!(markup instanceof Markup)) throw new TypeError('only html`...` may be put into the page');
  el.innerHTML = POLICY.createHTML(markup.text);
}
const NONE = html``;
const $ = (q, r = document) => r.querySelector(q),
  $$ = (q, r = document) => [...r.querySelectorAll(q)],
  quoted = CSS.escape;

const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'],
  WD = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
const MONL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
/* a day is a whole number, counted from 1970 */
const DAY = 864e5,
  dt = d => new Date(d * DAY),
  dIdx = (y, m, d) => Math.round(Date.UTC(y, m, d) / DAY),
  dnum = s => Math.round(Date.parse(s.slice(0, 10) + 'T00:00:00Z') / DAY);
const iso = d => dt(d).toISOString().slice(0, 10),
  day = h => Math.floor(h / 24);
const fD = d => MON[dt(d).getUTCMonth()] + ' ' + dt(d).getUTCDate(),
  fDY = d => fD(d) + ', ' + dt(d).getUTCFullYear();
const fDL = d => `${MONL[dt(d).getUTCMonth()]} ${dt(d).getUTCDate()}, ${dt(d).getUTCFullYear()}`;
const fRange = (a, b) => (a === b ? fD(a) : fD(a) + ' to ' + fD(b));
const fHr = h => {
  h = Math.floor(h) % 24;
  return (h % 12 || 12) + (h < 12 ? ' am' : ' pm');
};
const fC = h => {
  const m = Math.round(h * 60),
    k = Math.floor(m / 60) % 24,
    r = m % 60;
  return (k % 12 || 12) + ':' + String(r).padStart(2, '0') + (k < 12 ? ' am' : ' pm');
};
const th = n => String(n).replace(/\B(?=(\d{3})+$)/g, ',');
const plural = (n, a, b) => (n === 1 ? a : b || a + 's');
const and = a => (a.length < 2 ? a.join('') : a.slice(0, -1).join(', ') + ' and ' + a[a.length - 1]);
const fMin = m => {
  m = Math.round(m);
  const h = Math.floor(m / 60),
    r = m % 60;
  return h && r ? th(h) + ' h ' + r + ' min' : h ? th(h) + ' h' : r + ' min';
};
const fDur = h => {
  if (h < 10) return fMin(h * 60);
  h = Math.round(h);
  const d = Math.floor(h / 24),
    r = h % 24;
  return d && r ? d + ' d ' + r + ' h' : d ? d + ' d' : r + ' h';
};

/* Two kinds of hours. A real hour counts from 1970 in UTC, and there every hour is as long as the next one. An hour on the wall is
   what a clock in our zone shows, and twice a year one is missing or comes twice. CLK: from which real hour on the clock is how far ahead */
let CLK = [[-1e9, 0]];
const wh = r => {
  let i = CLK.length - 1;
  while (i > 0 && CLK[i][0] > r + 1e-9) i--;
  return r + CLK[i][1];
};
const rh = w => {
  for (let i = 0; i < CLK.length; i++) {
    const r = w - CLK[i][1],
      to = i + 1 < CLK.length ? CLK[i + 1][0] : 1e9;
    if (r < to - 1e-9) return Math.max(r, CLK[i][0]);
  }
  return w;
};
const real = text => Date.parse(text.replace(' ', 'T') + 'Z') / 36e5,
  wall = text => wh(real(text));
const dayOf = text => (text.length === 10 ? dnum(text) : day(wall(text) + 1e-9)),
  stamp = text => (text.length === 10 ? fD(dnum(text)) : `${fD(dayOf(text))}, ${fC(wall(text))}`);

/* Every sum is shown as a whole number of steps (q), so parts can be handed out exactly. Hours are counted in minutes here */
const U = {
  count: {q: () => 1, pq: () => 1, f: n => th(n)},
  lines: {q: () => 1, pq: () => 1, f: n => th(n)},
  hours: {q: r => (r >= 600 ? 60 : 1), pq: () => 1, f: (n, q) => (q === 60 ? th(n) + ' h' : fMin(n))},
  tokens: {
    q: r => (r >= 1e9 ? 1e7 : r >= 1e8 ? 1e6 : r >= 1e7 ? 1e5 : 1e4),
    pq: q => (q >= 1e6 ? 1e5 : 1e4),
    f: (n, q) => {
      const v = n * q;
      return v >= 1e9 ? (v / 1e9).toFixed(q >= 1e7 ? 2 : 3) + ' B' : (v / 1e6).toFixed(q >= 1e6 ? 0 : q === 1e5 ? 1 : 2) + ' M';
    }
  }
};
/* largest remainder: whole numbers that add up to n, as close as possible to the real shares */
function alloc(raw, n) {
  const s = raw.reduce((a, b) => a + b, 0);
  if (!s) return raw.map(() => 0);
  const e = raw.map(v => (v * n) / s),
    o = e.map(v => Math.floor(v + 1e-9));
  const left = n - o.reduce((a, b) => a + b, 0);
  e.map((v, i) => [v - o[i], i])
    .sort((a, b) => b[0] - a[0] || a[1] - b[1])
    .slice(0, left)
    .forEach(([, i]) => o[i]++);
  return o;
}

/* ---------- 2. what the server says ---------- */
let D = {},
  FIRST = 0,
  LAST = 0,
  READ = 0; /* start, numbers, machines; the first and the last day with numbers, and the real hour they end */
const S = {a: 0, b: 0, agents: new Set(), versions: new Set(), tickets: new Set(), open: new Set(), by: 'step', panel: null, info: new Set()};
let V = null,
  CX = null,
  TBY = {},
  VERS = [],
  VBY = {},
  AGENTS = [];
const FILTERS = ['agents', 'versions', 'tickets'],
  view = () => ({a: S.a, b: S.b, agents: new Set(S.agents), versions: new Set(S.versions), tickets: new Set(S.tickets)});
const asked = v => [['from', iso(v.a)], ['to', iso(v.b)], ...FILTERS.flatMap(k => [...v[k]].map(x => [k.slice(0, -1), x]))];
async function ask(path, pairs = []) {
  const r = await fetch(path + (pairs.length ? '?' + new URLSearchParams(pairs) : ''), {cache: 'no-store', credentials: 'omit'});
  if (!r.ok) throw Object.assign(new Error('answer ' + r.status), {status: r.status, said: await r.json().catch(() => ({}))});
  return r.json();
}
/* "Version 1.2", or the name alone when it is no number */
const label = v => (v === '' ? 'No version' : /^\d/.test(v) ? 'Version ' + v : v),
  agentName = k => (k ? (D.start.agents[k] ?? k) : 'Agent not known');
const modelName = m => {
  const x = m.match(/^claude-([a-z]+)-(\d+)(?:-(\d{1,2}))?(?:-\d{8})?$/);
  return m === '' ? 'Model not known' : x ? x[1][0].toUpperCase() + x[1].slice(1) + ' ' + x[2] + (x[3] ? '.' + x[3] : '') : m;
};
const since = what => {
  const x = D.start.first_days[what];
  return x == null ? null : dnum(x);
};
function took(start) {
  D.start = start;
  FIRST = dnum(start.first);
  LAST = dnum(start.last);
  READ = real(start.until);
  CLK = start.clock.map(([at, ahead]) => [real(at), ahead / 60]);
  AGENTS = Object.keys(start.agents);
  TBY = Object.fromEntries(start.tickets.map(t => [t.code, t]));
  VERS = start.versions.map(v => ({...v, label: label(v.name), a: v.first && dnum(v.first), b: v.last && dnum(v.last)}));
  VBY = Object.fromEntries(VERS.map(v => [v.name, v]));
}

/* one number of the server, ready to be shown. A part that didn't come up is 0 wherever the whole number was recorded */
function E(x, unit, more = {}) {
  const f = unit === 'hours' ? 60 : 1,
    raw = x.total == null ? 0 : x.total / f,
    q = U[unit].q(raw);
  return {
    raw,
    prev: x.before == null ? null : x.before / f,
    cmp: x.before != null,
    nr: x.total == null,
    unit,
    q,
    n: Math.round(raw / q),
    bars: (x.bars || []).map(v => (v == null ? null : v / f)),
    first: x.first == null ? null : dnum(x.first),
    last: x.last == null ? null : dnum(x.last),
    left: x.left_out || [],
    ...more
  };
}
const none = x => ({total: x.total == null ? null : 0, before: x.before == null ? null : 0, bars: x.bars.map(v => (v == null ? null : 0)), first: x.first, last: x.last});
const ev = (name, unit, part) => {
  const x = D.numbers.numbers[name];
  return E(part === undefined ? x : x.parts.find(p => p.name === part) || none(x), unit, {name, part});
};
const partsOf = name => D.numbers.numbers[name].parts.map(p => p.name);
/* the parts in the order of a list. Those that aren't in it come last */
const ordered = (name, list) => {
  const p = partsOf(name);
  return [...list.filter(x => p.includes(x)), ...p.filter(x => !list.includes(x))];
};
const shown = e =>
  e.n === 0 && e.raw > 0
    ? e.unit === 'hours'
      ? e.q === 60
        ? 'under 1 h'
        : 'under 1 min'
      : e.unit === 'tokens'
        ? 'under ' + U.tokens.f(1, e.q)
        : U[e.unit].f(0, e.q)
    : e.n === 0 && e.unit === 'hours'
      ? '0 h'
      : e.n === 0 && e.unit === 'tokens'
        ? '0 M'
        : U[e.unit].f(e.n, e.q);
const split = (tot, kids) => {
  const a = alloc(
    kids.map(k => k.raw),
    tot.n
  );
  kids.forEach((k, i) => {
    k.n = a[i];
    k.q = tot.q;
  });
  return kids;
};
const isLast = () => V.b === LAST,
  only = () => [...[...V.agents].map(agentName), ...[...V.versions].map(label), ...V.tickets].join(', ');

/* ---------- 3. the (i) of every line: what it counts, for which days, what isn't in it, recorded since, an example ---------- */
const CI = {}; /* made while drawing: the (i) of a chart, a comparison, a version, a person */
const MODELS = {
  opus: 'Opus is the strongest and slowest one.',
  sonnet: 'Sonnet is the middle one, faster than Opus.',
  haiku: 'Haiku is the smallest and fastest one.'
};
const from = what => {
  const d = since(what);
  return d == null ? 'Not recorded yet.' : `Whole days from ${fDL(d)}.`;
};
const filled = (where = 'Notion and git') => {
  const d = since('steps');
  return `The days before ${d == null ? 'today' : fDL(d)} were filled in from ${where}.`;
};
const logsSaid = () => {
  const by = Object.entries(D.start.logs)
    .filter(([, d]) => d)
    .map(([a, d]) => `${agentName(a)} since ${fDL(dnum(d))}`);
  return by.length ? `From the agents' own logs: ${by.join(', ')}. Before that: not recorded.` : 'Not recorded yet.';
};
const FIXED = {},
  HANDOVER = 'Each hand-over to the expert counts as a review, also one that got no answer.';
function texts() {
  const F = filled(),
    G = filled('git'),
    Q = from('steps') + ' Only tickets that started after that.',
    QT = from('test_runs'),
    QR = from('test_results'),
    QW = from('working_times'),
    QQ = from('questions'),
    QF = from('findings'),
    M = 'The day the ticket was merged into the branch of its release.',
    W = 'The day the work was done.',
    B = 'The day the step began.',
    T = 'The day the test run began.',
    C = 'The day of their commit, the moment somebody saved them. A past day can still grow when a piece of work reaches "main" later.',
    A = 'The days of the waiting. If a question was open for several days, each day gets its own hours.',
    Y = 'The day of the yes.',
    P = 'The day it was found.',
    R = 'The day the bug was reported.',
    who = !isLast() ? `It is the state at the end of ${fD(V.b)}.` : D.start.late ? `It is the state of ${stamp(D.start.until)}.` : 'It is the state right now.',
    by = 'Older bugs only name the finder where the ticket says it.',
    exact = "Tickets asked for on a day without a time show whole days. Tickets without a day aren't in the list.",
    seen = 'Text it had read before in the same work.';
  return Object.assign(FIXED, {
    s1: [
      'What was finished in the chosen days: tasks, bugs, how long tickets took, and releases.',
      'Each line has its own rule, behind its own (i). Mostly it is the day a ticket was merged, that means its work was added to the branch of its release.',
      'Work that is still going on.',
      F
    ],
    tasks: [
      "Finished tasks. A task is every ticket that isn't a bug: new functions and chores.",
      M,
      'Bugs, they have their own line. Tasks that are still in work. Older tickets without a day of the merge.',
      F,
      'A task begun on January 3 and merged on January 9 counts on January 9.'
    ],
    bugs: [
      'Three numbers about bug tickets: fixed, reported, and still open.',
      'Fixed and reported count the chosen days. Still open is the state at the end of the last chosen day.',
      "The three don't add up, because a bug can be reported and fixed in the same days.",
      F
    ],
    bfix: [
      'Bugs whose fix reached "main", the common code that every release is made from.',
      'The day the fix reached "main".',
      'Fixes that are written but not on "main" yet. Those bugs are still open. Older tickets without a day of the merge.',
      F
    ],
    bnew: [
      'Bugs reported during the chosen days, whoever found them. Some of them may be fixed already.',
      R,
      'Bugs reported earlier, even if they are still open.',
      F
    ],
    'bby-tester': [
      'Reported bugs that a tester found. A tester is a person who tries the app before everybody gets it.',
      R,
      'Bugs found by agents or by users.',
      by
    ],
    'bby-agent': [
      'Reported bugs that one of our agents found, while it was building or checking something else.',
      R,
      'Mistakes found in a ticket before its merge. They are under Quality.',
      by
    ],
    'bby-user': ['Reported bugs that a user found: a person who has the app from the store.', R, 'Wishes and questions of users. Only bugs count.', by],
    'bby-': ["Reported bugs where the ticket doesn't say who found them.", R, 'Bugs whose ticket names the finder.', by],
    bopen: [
      'Every bug ticket that isn\'t fixed on "main" at this moment, no matter when it was reported.',
      `${who} For days in the past it is what was open at the end of the last chosen day. The first chosen day changes nothing.`,
      'Bugs whose fix has reached "main". If you filter by agent or version, only their bugs count.',
      F,
      'A bug reported in November and not fixed yet counts here, even if you look at the last 7 days only.'
    ],
    dm: [
      'How long tickets took from the day somebody asked for them until they were merged into the branch of their release. Nights and weekends count too.',
      'The day of the merge. The ticket then counts with its whole time, also the part before the chosen days.',
      "Tickets that aren't merged yet.",
      exact,
      'Asked for on January 3 at noon and merged on January 9 at noon makes 6 days.'
    ],
    dl: [
      'How long tickets took from the day somebody asked for them until they were live. A ticket that only changed the server is live with the server, every other one with the version in the stores. Nights and weekends count too.',
      'The day it went live. The ticket then counts with its whole time, also the part before the chosen days.',
      "What isn't live yet, even if it is merged.",
      exact
    ],
    'dm-mid': [
      'Sort the tickets by time: this is the one in the middle. Half of them took this long or less.',
      'The day of the merge.',
      "It isn't the average, so one very slow ticket hardly changes it.",
      F,
      'With 5 tickets of 1, 2, 3, 8 and 30 days, half are done within 3 days.'
    ],
    'dm-max': [
      'The last ticket of the list below: the one that took the longest.',
      'The day of the merge.',
      "Tickets that aren't merged yet. One of them may be waiting longer.",
      F
    ],
    'dl-mid': [
      'Sort the tickets by time: this is the one in the middle. Half of them were live within this time.',
      'The day it went live.',
      "It isn't the average, so one very slow ticket hardly changes it.",
      F
    ],
    'dl-max': [
      'The last ticket of the list below: the one that took the longest until it was live.',
      'The day it went live.',
      "What isn't live yet. Some of it may be waiting longer.",
      F
    ],
    rel: [
      'Everything that went out: a new version in the stores, a change on the server, or both. Beside each one stands how many tickets went live with it.',
      'The day it went live. With both, the later day counts.',
      'Test versions that only testers get.',
      F
    ],
    vd: [
      'How many days each version took, from the first work on it to its last release.',
      'All days of the version, also those outside the chosen days.',
      'How long agents really worked. That is under Agentic time.',
      'For versions begun before the recording, the first day comes from their commits and can be too late, because few commits named their ticket.'
    ],
    s2: ['New lines that reached the main branch, "main".', C, 'Documents, plans and deleted lines. They stand below, counted apart.', G],
    'ln-impl': ['Lines of the app and the server themselves: what runs on phones and on our server.', C, 'Lines of tests.', G],
    'ln-pen': [
      'Lines of small programs that attack the new part on purpose, to see if it holds. That is penetration testing.',
      C,
      'The repairs after such an attack. They are lines of the implementation.',
      G
    ],
    'ln-e2e': ['Lines of e2e tests. e2e means end to end: the test uses the app like a person, it opens, taps, types and looks.', C, 'Unit tests.', G],
    'ln-unit': ['Lines of unit tests. A unit test checks one small piece of the code by itself.', C, 'e2e tests.', G],
    'ln-docs': ['Lines in documents and plans.', C, 'They are not part of the lines of code above.', G],
    'ln-del': [
      'Lines that were taken out of the code.',
      C,
      'They are not subtracted from the lines of code above.',
      G,
      'A line that is changed counts as one deleted and one new line.'
    ],
    'ln-none': [
      "Lines whose commit doesn't name a ticket, so nobody can say which version they belong to.",
      C,
      "Documents, plans and deleted lines of these commits. They aren't shown with a version chosen.",
      G
    ],
    s3: [
      'Tokens are the small pieces of text a model reads and writes. A short word is one token, a long one is several. Here are all tokens agents used on tickets.',
      B,
      'Tokens used outside of tickets, for example for talking in Slack.',
      from('tokens')
    ],
    'tk-plan': ['Tokens for writing the plan: what will be built, and how.', B, 'The other steps, and tokens used outside of tickets.', from('tokens')],
    'tk-code': [
      'Tokens for writing the code, and for the repairs after a "no" from the expert.',
      B,
      'The other steps, and tokens used outside of tickets.',
      from('tokens')
    ],
    'tk-review': [
      "Tokens the expert used to read plans and code. The expert is a second agent that didn't write them.",
      B,
      'The other steps, and tokens used outside of tickets.',
      from('tokens')
    ],
    'tk-tests': [
      'Tokens for writing tests and for the penetration testing, where an agent attacks the new part on purpose.',
      B,
      'The other steps, and tokens used outside of tickets.',
      from('tokens')
    ],
    'tk-n': ['What the model read for the first time, and everything it wrote.', B, seen, from('tokens')],
    'tk-c': [
      'Text the model had read before and got again from a store, the cache. At every step it reads the whole work so far again, so this is by far the bigger part.',
      B,
      'Text it saw for the first time.',
      from('tokens')
    ],
    'tk-b': ['New and read again from the cache, added up.', B, 'Tokens used outside of tickets.', from('tokens')],
    'tk-all': ['All tokens agents used on tickets, all lines above added up.', B, 'Tokens used outside of tickets.', from('tokens')],
    tkt: [
      'All tokens used on the tasks finished in the chosen days, divided by the number of these tasks.',
      'The day the task was merged. The whole work on it counts, also the part before the chosen days.',
      'Bugs, and tasks begun before the recording, because their first steps were not recorded.',
      from('tokens')
    ],
    s4: [
      'The hours agents worked on tickets, added up over all agents.',
      W,
      'Waiting for a person, for another agent, or in the queue for a test. The session of a lead agent itself: only the agents it starts are counted. On the ticket in Notion the hours are larger, because the waiting is in them there.',
      QW,
      'Two agents that work at the same time for one hour make two hours.'
    ],
    'at-planning': ['Reading what is asked for, and writing the plan: what will be built, and how.', W, 'Waiting until the plan is accepted.', QW],
    'at-implementation': ['Writing the code of the task or of the fix.', W, 'Repairs after a "no", and writing tests. They have their own lines.', QW],
    'at-review': [
      "The expert reads the plan or the code and says yes or no. The expert is a second agent that didn't write it.",
      W,
      'The repairs that follow a "no".',
      QW
    ],
    'at-repairs': [
      'When the expert says no, the agent corrects the plan or the code and hands it in again. This is the time for these corrections.',
      W,
      'The first version of the plan and the code.',
      QW
    ],
    'at-attack': ['An agent attacks the new part on purpose, before anybody else can, to see if it holds.', W, 'Repairs of what the attack found.', QW],
    'at-writing tests': ['Writing the tests that check the new part from now on.', W, 'Running the tests. That is under Tests.', QW],
    'at-not recorded': ['Hours of work where nobody wrote down which step it was.', W, 'Hours whose step is known. They are in the lines above.', QW],
    ag: [
      'How many agents worked in the same minute. Every agent counts, helpers too.',
      'Every minute of the chosen days in which at least one agent worked.',
      'Minutes in which nobody worked. The version and ticket filters count here too.',
      QW
    ],
    'ag-avg': [
      'For every minute, count the agents that worked. This is the average over these minutes.',
      'Every minute with work in the chosen days.',
      'Minutes in which nobody worked.',
      QW
    ],
    'ag-max': ['The most agents that worked in the same minute.', 'Every minute of the chosen days.', 'Agents that only waited then.', QW],
    s5: [
      'Test runs of the agents: how long they waited in the queue, and how long they ran.',
      T,
      'Writing the tests. That is under Agentic time. And the runs of work that belongs to no ticket on purpose: they are never saved.',
      QT
    ],
    'ts-w': [
      'The time from the moment a run was asked for until it began. Few runs fit on the machine at once, so the others stand in a queue.',
      T,
      'The run itself.',
      QT
    ],
    'ts-r': ['The time from the beginning of a run to its end.', T, 'The waiting before it.', QT],
    'ts-e2e': [
      'e2e means end to end: the test uses the app like a person, it opens, taps, types and looks.',
      T,
      'The same tests on real phones. They have their own line.',
      QT
    ],
    'ts-unit': ['Unit tests check one small piece of the code by itself. They are quick, so there are many of them.', T, 'e2e tests.', QT],
    'ts-phones': ['The e2e tests on an iPhone and an Android phone.', T, 'What testers try by hand.', QT],
    'ts-attacks': [
      'Runs of the small programs that attack the new part on purpose, to see if it holds.',
      T,
      'Thinking of the attacks and writing them. That is under Agentic time.',
      QT
    ],
    'ts-other': [
      'Quick checks that stand in the same queue: whether the parts of the code fit together, its style, and tests with a mistake planted on purpose.',
      T,
      'The four kinds above.',
      QT
    ],
    'ts-all': ['All five kinds of test runs added up.', T, 'Writing the tests. That is under Agentic time.', QT],
    green: [
      'Of all test runs that ran for the first time, how many were green. Green means every test in it passed.',
      T,
      'Repeated runs. Tests with a mistake planted on purpose: they are meant to be red.',
      QR
    ],
    rep: [
      'Runs that were started again because the one before was not green.',
      'The day the repeated run began.',
      'First runs. Tests with a mistake planted on purpose: they are meant to be red.',
      QR
    ],
    s6: [
      'How long agents waited for an answer from a person. Added up over all tickets.',
      A,
      "Waiting for another agent. It has its own line below. And the hours on the ticket in Notion can be smaller: questions from the agents' own lists aren't in them.",
      QQ + " Questions from the agents' own lists are right to the hour.",
      'Two questions that are open at the same time for one hour count two hours.'
    ],
    'bl-w': [
      'Only the part of the waiting that falls into the working hours of the person who was asked.',
      A,
      'Nights, weekends and the hours before and after work.',
      QQ
    ],
    'bl-a': ['The whole time from the question to the answer, day and night.', A, 'Nothing is taken out, also not nights and weekends.', QQ],
    'bl-all': [
      'The waiting for all people, added up over all tickets.',
      A,
      'Waiting for another agent.',
      QQ,
      'Two questions that are open at the same time for one hour count two hours.'
    ],
    oldest: [
      'The question that has waited the longest and still has no answer.',
      `${who} The first chosen day changes nothing.`,
      'Questions that have an answer by then.',
      QQ
    ],
    agw: [
      'How long agents waited for another agent, for example for its part of the work.',
      'The days of the waiting.',
      'Waiting for a person. That is counted above.',
      QQ
    ],
    s7: [
      'How often work was right the first time, and what was found before and after the merge.',
      'Each line has its own rule, behind its own (i).',
      'Test runs. They are under Tests.',
      `Reviews and mistakes before the merge: ${QF.toLowerCase()} Bugs after the merge: the days before were filled in from Notion.`
    ],
    'q-all': [
      `Of all plans and code the expert said yes to, how many got the yes at the first review. The expert is a second agent that didn't write them. ${HANDOVER}`,
      Y,
      'What has no yes yet.',
      Q
    ],
    'q-plan': ['The same for plans only. A plan says what will be built, and how.', Y, 'Code. And bugs without a plan.', Q],
    'q-code': ['The same for code only.', Y, 'Plans.', Q],
    'q-r': [`How many reviews it took until the expert said yes, on average. 1.0 would mean: always at the first review. ${HANDOVER}`, Y, 'What has no yes yet.', Q],
    'q-rp': ['The same for plans only.', Y, 'Code.', Q],
    'q-rc': ['The same for code only.', Y, 'Plans.', Q],
    mis: [
      'Mistakes in a ticket that were found before its merge, so nobody outside saw them. By tests, it is every test run that was red first and green later.',
      P,
      'Bugs found after the merge. They are the next line.',
      QF
    ],
    'mis-expert': [
      "Mistakes the expert found while reading the plan or the code. The expert is a second agent that didn't write it.",
      P,
      'What the attack and the tests found.',
      QF
    ],
    'mis-attack': ['Mistakes found by the attack: an agent tries on purpose to break the new part.', P, 'What the expert and the tests found.', QF],
    'mis-tests': [
      'Test runs that were red first and green later in the same work. A new test counts too, though it has to be red once before the repair.',
      'The day of the red run.',
      'Tests with a mistake planted on purpose. And the reason a test was red, nobody writes it down.',
      QR
    ],
    aft: [
      'Bug tickets reported by a tester or a user.',
      R,
      "What is found before the merge: it belongs to its ticket and stands one line above. And bugs whose ticket doesn't say who found them.",
      F
    ],
    'aft-tester': ['Bugs found after the merge by a tester, a person who tries the app before everybody gets it.', R, 'Bugs a user found.', by],
    'aft-user': ['Bugs found after the merge by a user, a person who has the app from the store.', R, 'Bugs a tester found.', by],
    s8: [
      'How often agents had to move to another account, and the time they lost with it.',
      'The day of the switch.',
      'The version and ticket filters change nothing here, because a switch belongs to an agent and not to a ticket.',
      `${filled('their log')} The time standing still has its own days, behind its own (i).`
    ],
    sw: [
      'Every agent works with an account that can do a certain amount of work. When it is used up, the agent moves to another one. That is one switch.',
      'The day of the switch.',
      'Nothing: switches made in time, before the account was used up, count too.',
      filled('the log of the switches')
    ],
    stl: [
      'The time from the moment an account was used up until the agent worked again.',
      'The day the account was used up.',
      'Switches made in time. They cost no time.',
      logsSaid()
    ],
    cmp: [
      CX.cmpAll
        ? `The words "more" and "fewer" beside the numbers, and the gray line under them, compare the chosen days with the ${CX.n === 1 ? 'day' : CX.n + ' days'} right before them.`
        : 'Beside the numbers it would say "more" or "fewer" than in the days before.',
      CX.cmpAll ? `${fRange(CX.pre.a, CX.pre.b)}, the same number of days.` : `The days before would begin before ${fDY(FIRST)}, and there is no data.`,
      'Lines that were not recorded in the days before. They show no "more" or "fewer". "Better" and "worse" are written only where it is clear which one is better.',
      `Tasks, bugs, lines, releases and switches: the past is filled in. Time standing still: a different day for every agent. Everything else: ${from('steps').toLowerCase()}`
    ]
  });
}
const INFO = k => (k.startsWith('p~') ? INFO(k.slice(2)) : CI[k] || FIXED[k]);
const ib = (k, name) =>
  INFO(k)
    ? html`<button type="button" class="ib" data-i="${k}" aria-expanded="${String(S.info.has(k))}" aria-controls="i-${k}" aria-label="What does &quot;${name}&quot; mean?"><span aria-hidden="true">i</span></button>`
    : NONE;
const dtd = (h, t) => html`<div><dt>${h}</dt><dd>${t}</dd></div>`;
/* vs: the sentence "Compared with". more: further pairs */
const exIn = (k, vs, more = []) => {
  const x = INFO(k);
  if (Array.isArray(x[0])) return x.map(([h, t]) => dtd(h, t));
  const o = ['What it counts', 'For which days', "What isn't in it", 'Recorded since', 'Example'].map((h, i) => (x[i] ? dtd(h, x[i]) : NONE));
  if (vs) o.splice(2, 0, dtd('Compared with', vs));
  return [...o, ...more.map(([h, t]) => dtd(h, t))];
};
const ex = (k, vs, more) => (INFO(k) ? html`<div class="ex" id="i-${k}" ${S.info.has(k) ? NONE : html`hidden`}><dl>${exIn(k, vs, more)}</dl></div>` : NONE);

/* ---------- 4. area charts: one colour = one part, small and big from the same numbers ---------- */
/* the same thing has the same colour in every section. Neighbours in a stack were checked with a palette validator, light and dark */
const COL = {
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
  CH = {};
const inLine = (list, x) => {
  const i = list.indexOf(x);
  return i < 0 ? 0 : (i % 8) + 1;
};
const NICE = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10],
  NICEM = [
    1, 2, 5, 10, 15, 20, 30, 60, 90, 120, 180, 240, 300, 360, 480, 600, 720, 900, 1200, 1440, 1800, 2400, 3000, 3600, 4800, 6000, 9000, 12000, 18000, 24000,
    36000, 60000
  ];
function niceStep(mx, unit) {
  const half = mx / 2;
  if (unit === 'hours') return NICEM.find(m => m >= half) || half;
  const p = 10 ** Math.floor(Math.log10(half || 1));
  for (const f of NICE) {
    const s = f * p;
    if (s >= half - 1e-9 && (unit === 'tokens' || (s >= 1 && Number.isInteger(s)))) return s;
  }
  return Math.max(1, Math.ceil(half));
}
/* o: title, unit, word (for counts), tot (the number the page shows), parts [{name,c,e}]. Points before i0 and after i1 were not recorded */
function chart(id, o) {
  const t = o.tot,
    i0 = t.bars.findIndex(v => v != null),
    i1 = t.bars.findLastIndex(v => v != null);
  if (t.nr || i0 < 0 || !t.bars.some(v => v > 0)) {
    delete CH[id];
    return;
  }
  const vals = o.parts.map(p => p.e.bars.map(v => v || 0)),
    gone = o.parts.map(p => p.e.bars.map(v => v == null)), // drawn as nothing, and the numbers of the point say so
    tots = t.bars.map(v => v || 0),
    B = CX.bins.map(b => ({a: Math.max(b.a, t.first ?? b.a), b: b.b}));
  CH[id] = {...o, B, i0, i1, vals, gone, tots, mx: Math.max(...tots), flat: CX.n < 3 || i1 - i0 < 2, cut: t.first != null && t.first > V.a};
}
const stack = (c, mx) => {
  const n = c.B.length,
    x = i => +((i / (n - 1)) * 100).toFixed(2),
    y = v => +(100 - (v / mx) * 100).toFixed(2),
    cum = c.B.map(() => 0),
    out = [];
  for (let p = c.parts.length - 1; p >= 0; p--) {
    const lo = [...cum];
    for (let i = 0; i < n; i++) cum[i] += c.vals[p][i];
    const up = [],
      dn = [];
    for (let i = c.i0; i <= c.i1; i++) {
      up.push(x(i) + ' ' + y(cum[i]));
      dn.unshift(x(i) + ' ' + y(lo[i]));
    }
    out.push([
      html`<path class="ar" data-q="${p}" style="fill:var(--c${c.parts[p].c})" d="M${up.join('L')}L${dn.join('L')}Z"/>`,
      html`<path class="ed" d="M${up.join('L')}"/>`
    ]);
  }
  return [...out.map(o => o[0]), ...out.slice(0, -1).map(o => o[1])];
};
const per7 = () => CX.week;
const said = c =>
  `${c.title}, ${fRange(c.B[c.i0].a, c.B[c.i1].b)}: ${c.parts.map(p => p.name + ' ' + shown(p.e)).join(', ')}${c.parts.length > 1 ? ', together ' + shown(c.tot) : ''}. Left and right arrow keys choose the ${per7() ? 'week' : 'day'}, up and down the part.`;
function plot(id, cls, mx, inside = NONE) {
  const c = CH[id];
  if (c.flat)
    return html`<div class="ch ${cls} flat" data-ch="${id}" tabindex="0" role="group" aria-label="${said(c)}">${c.parts.map((p, i) => (p.e.raw > 0 ? html`<i class="sg" data-q="${i}" style="flex:${p.e.raw} 1 0;background:var(--c${p.c})"></i>` : NONE))}</div>`;
  /* the line stands on the true day, also when a point is a week */
  const b0 = CX.bins[0].b,
    rx = c.cut ? Math.max(0, +(((c.tot.first - b0) / (V.b - b0)) * 100).toFixed(2)) : 0;
  return html`<div class="ch ${cls}" data-ch="${id}" tabindex="0" role="group" aria-label="${said(c)}">${inside}<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">${stack(c, mx)}</svg>${c.cut ? html`<i class="rl" style="left:${rx}%"></i>${cls === 'bg' && rx >= 45 ? html`<span class="rt" style="right:${100 - rx}%">recorded since ${fD(c.tot.first)}</span>` : NONE}` : NONE}<i class="cu" hidden></i></div>`;
}
const small = (id, cap) =>
  CH[id] ? html`<div class="spk">${plot(id, 'sm', CH[id].mx * 1.04)}${cap ? html`<span class="cap">${cap}</span>` : NONE}</div>` : NONE;
function big(id) {
  const c = CH[id];
  if (!c) return null;
  const st = niceStep(c.mx, c.unit),
    top = st * 2,
    lab = v =>
      c.unit === 'hours'
        ? v === 0
          ? '0'
          : fMin(v)
        : c.unit === 'tokens'
          ? v === 0
            ? '0'
            : v >= 1e9
              ? +(v / 1e9).toFixed(2) + ' B'
              : +(v / 1e6).toFixed(2) + ' M'
          : th(v) + (v === top ? ' ' + c.word : '');
  /* dates in even steps, counted back from the last day */
  const n = c.B.length;
  let sp = Math.max(1, Math.floor((n - 1) / 4));
  if ((n - 1) / sp >= 6) sp++;
  const ti = [];
  for (let i = n - 1; i >= 0; i -= sp) ti.unshift(i);
  const leg = html`<ul class="lg">${c.parts.map((p, i) => html`<li data-lg="${id}" data-q="${i}"><i style="background:var(--c${p.c})"></i>${p.name} <b>${shown(p.e)}</b></li>`)}</ul>`;
  const what =
    (c.cut && (c.flat || (c.tot.first - CX.bins[0].b) / (V.b - CX.bins[0].b) < 0.45) ? `Recorded since ${fD(c.tot.first)}. ` : '') +
    (c.flat
      ? (c.i1 === c.i0 ? 'One ' + (per7() ? 'week' : 'day') : c.i1 - c.i0 === 1 ? 'Two ' + (per7() ? 'weeks' : 'days') : 'The chosen days') + ' in one bar'
      : `Each point is a ${per7() ? 'week, dated by its last day' : 'day'}`);
  CI['ch-' + id] = chi(id, c);
  const grid = html`<i class="gl" style="top:0"></i><i class="gl" style="top:50%"></i><i class="gl b" style="top:100%"></i>`;
  return html`<figure class="fig${c.flat ? ' isflat' : ''}"><figcaption><span class="ft"><h3>${c.title}</h3>${ib('ch-' + id, c.title)}</span><span>${what}</span></figcaption>${ex('ch-' + id)}<div class="area">${c.flat ? NONE : [top, st, 0].map((v, i) => html`<span class="yl" style="top:${i * 50}%">${lab(v)}</span>`)}${plot(id, 'bg', top, grid)}</div>${c.flat ? NONE : html`<div class="xs">${ti.map((i, j) => html`<span class="${i === 0 ? 'f' : i === n - 1 ? 'l' : ''}${(ti.length - 1 - j) % 2 ? ' o' : ''}" style="left:${(i / (n - 1)) * 100}%">${fD(CX.bins[i].b)}</span>`)}</div>`}${leg}</figure>`;
}
/* the (i) of a chart: height, colors, what isn't in it */
const CHT = id =>
  ({
    'c-tasks': ['How many tasks were merged.', 'Every color is a version.', 'Bugs. They have their own two charts.'],
    'c-new': [
      'How many bugs were reported.',
      D.start.bug_finders ? 'Every color says who found the bug.' : 'There is only one color: all bugs that were reported.',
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
      {step: 'Every color is a step of the work.', agent: 'Every color is an agent.', model: 'Every color is a model.'}[S.by],
      'Tokens used outside of tickets.'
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
const chi = (id, c) => {
  const [h, col, not] = CHT(id),
    w = per7();
  return [
    [c.flat ? 'What the length shows' : 'What the height shows', h],
    [
      'What the colors are',
      col + (c.parts.length > 1 ? ` The colored parts ${c.flat ? 'stand beside' : 'lie on top of'} each other and add up to everything together.` : '')
    ],
    [
      c.flat ? 'What the bar stands for' : 'What one point stands for',
      c.flat
        ? 'All the chosen days in one bar. With fewer than 3 ' + (w ? 'weeks' : 'days') + ' there is no line to draw.'
        : w
          ? 'One week, dated by its last day. With fewer than 60 days, a point is one day.'
          : 'One day. From 60 days on, a point is a week.'
    ],
    ["What isn't in it", not + (c.cut ? ` And the days before ${fD(c.tot.first)}: they were not recorded.` : '')]
  ];
};
const figs = (...ids) => {
  const h = ids.map(big).filter(Boolean);
  return h.length ? html`<div class="figs${h.length > 1 ? ' two' : ''}">${h}</div>` : NONE;
};

/* the numbers of one point; the parts are handed out so that they add up to the total */
function point(c, i) {
  if (c.flat) return {t: fRange(c.B[c.i0].a, c.B[c.i1].b), ps: c.parts.map(p => shown(p.e)), tot: shown(c.tot)};
  const u = U[c.unit],
    raw = c.tots[i],
    q = u.pq(u.q(raw)),
    n = Math.round(raw / q),
    a = alloc(
      c.vals.map(v => v[i]),
      n
    ),
    off = i < c.i0 || i > c.i1,
    b = off ? CX.bins[i] : c.B[i],
    d = b.b - b.a + 1,
    z = (k, r) => (k === 0 ? (r > 0 ? (c.unit === 'hours' ? 'under 1 min' : 'under ' + u.f(1, q)) : '0') : u.f(k, q));
  return {
    t: fRange(b.a, b.b) + (per7() && d < 7 ? `, only ${d} ${plural(d, 'day')}` : ''),
    ps: a.map((k, p) => (c.gone[p][i] ? 'not recorded' : z(k, c.vals[p][i]))),
    tot: z(n, raw),
    off: !off ? '' : i < c.i0 && c.tot.first != null ? `not recorded, only since ${fD(c.tot.first)}` : 'not recorded'
  };
}
let HV = null; /* the chart under the pointer: {el,id,i,p} */
let LG = 0; /* a word under a chart is */
function hideTip() {
  if (!HV) return;
  const el = HV.el;
  HV = null;
  el.classList.remove('hv');
  $('#tip').hidden = true;
  const c = $('.cu', el);
  if (c) c.hidden = true;
}
function light(id, p) {
  $$('.dim').forEach(x => x.classList.remove('dim'));
  $$('.lit').forEach(x => x.classList.remove('lit'));
  if (p == null) return;
  $$(`[data-ch="${id}"]`).forEach(e => {
    e.classList.add('dim');
    $$(`[data-q="${p}"]`, e).forEach(x => x.classList.add('lit'));
  });
  $$(`[data-lg="${id}"][data-q="${p}"]`).forEach(x => x.classList.add('lit'));
}
function showTip(el, i, p, cx, say) {
  const id = el.dataset.ch,
    c = CH[id];
  if (!c) return;
  const x = point(c, i),
    t = $('#tip'),
    r = el.getBoundingClientRect(),
    n = c.B.length;
  if (HV && HV.el !== el) {
    HV.el.classList.remove('hv');
    const o = $('.cu', HV.el);
    if (o) o.hidden = true;
  }
  HV = {el, id, i, p};
  light(id, p);
  el.classList.add('hv');
  const px = c.flat ? (cx ?? r.left + r.width / 2) : r.left + (i / (n - 1)) * r.width,
    cu = $('.cu', el);
  if (cu) {
    cu.hidden = false;
    cu.style.left = (i / (n - 1)) * 100 + '%';
  }
  put(
    t,
    html`<p>${x.t}</p>${x.off ? html`<div class="t0">${x.off}</div>` : html`<table>${c.parts.map((q, k) => html`<tr class="${k === p ? 'on' : ''}"><td><i style="background:var(--c${q.c})"></i>${q.name}</td><td>${x.ps[k]}</td></tr>`)}${c.parts.length > 1 ? html`<tr class="tt"><td>Together</td><td>${x.tot}</td></tr>` : NONE}</table>`}`
  );
  t.hidden = false;
  const w = t.offsetWidth,
    h = t.offsetHeight,
    hd = $('.top .bar').getBoundingClientRect().bottom;
  /* inside the column of the list; beside the pointer if there is room on one side, otherwise above or below the chart */
  const col = $('main').getBoundingClientRect(),
    lo = col.left + 16,
    hi = col.right - 16,
    right = px + 14 + w <= hi,
    left = px - 14 - w >= lo,
    side = r.height > 100 && (right || left);
  const L = right ? px + 14 : left ? px - 14 - w : Math.max(lo, Math.min(hi - w, px - w / 2));
  let Tp = side ? r.top + 8 : r.top - h - 10;
  if (!side && Tp < (innerWidth < 620 ? 8 : hd)) Tp = r.bottom + 10;
  t.style.left = L + 'px';
  t.style.top = Math.max(8, Math.min(innerHeight - h - 8, Tp)) + 'px';
  if (say)
    $('#say').textContent =
      x.t +
      ': ' +
      (x.off ||
        (p != null ? c.parts[p].name + ' ' + x.ps[p] + '. ' : '') +
          c.parts.map((q, k) => q.name + ' ' + x.ps[k]).join(', ') +
          (c.parts.length > 1 ? ', together ' + x.tot : ''));
}
/* which day, and which part, is under the pointer */
function hit(el, e) {
  const c = CH[el.dataset.ch],
    r = el.getBoundingClientRect(),
    n = c.B.length;
  if (c.flat) {
    const g = e.target.closest('[data-q]');
    return [c.i0, g ? +g.dataset.q : null];
  }
  const f = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * (n - 1),
    i = Math.round(f),
    lo = Math.floor(f),
    w = f - lo,
    hi = Math.min(n - 1, lo + 1);
  if (f < c.i0 || f > c.i1) return [i, null];
  const mx = el.classList.contains('bg') ? niceStep(c.mx, c.unit) * 2 : c.mx * 1.04,
    v = (1 - (e.clientY - r.top) / r.height) * mx;
  let s = 0;
  for (let p = c.parts.length - 1; p >= 0; p--) {
    s += c.vals[p][lo] * (1 - w) + c.vals[p][hi] * w;
    if (v <= s && s > 0 && c.vals[p][lo] + c.vals[p][hi] > 0) return [i, p];
  }
  return [i, null];
}
function onPoint(e) {
  if (e.target.closest?.('.zc')) return;
  const el = e.target.closest?.('.ch'),
    lg = e.target.closest?.('[data-lg]');
  if (el && CH[el.dataset.ch]) {
    const [i, p] = hit(el, e);
    showTip(el, i, p, e.clientX);
    return;
  }
  if (lg) {
    if (HV) hideTip();
    light(lg.dataset.lg, +lg.dataset.q);
    LG = 1;
    return;
  }
  if (e.type === 'pointermove' && e.pointerType === 'touch') return;
  if ((HV && !(document.activeElement === HV.el && HV.key)) || LG) {
    hideTip();
    light();
    LG = 0;
  }
}
function chartKey(e) {
  const el = document.activeElement?.closest?.('.ch');
  if (!el) return false;
  const c = CH[el.dataset.ch];
  if (!c) return false;
  const n = c.B.length;
  if (e.key === 'Escape' && HV) {
    hideTip();
    light();
    return true;
  }
  if (!/^(Arrow|Home$|End$)/.test(e.key)) return false;
  let i = HV && HV.el === el ? HV.i : c.i1,
    p = HV && HV.el === el ? HV.p : null;
  if (!c.flat) {
    if (e.key === 'ArrowLeft') i--;
    if (e.key === 'ArrowRight') i++;
    if (e.key === 'Home') i = c.i0;
    if (e.key === 'End') i = n - 1;
  }
  i = Math.max(c.i0, Math.min(c.i1, i));
  const m = c.parts.length;
  if (e.key === 'ArrowDown') p = p == null ? 0 : (p + 1) % m;
  if (e.key === 'ArrowUp') p = p == null ? m - 1 : (p + m - 1) % m;
  showTip(el, i, p, null, 1);
  HV.key = 1;
  return true;
}

/* ---------- 5. one zoom for every time chart: Machines and the history of a ticket ----------
   Z[group] = {lo, hi: the widest view in real hours, a, b: the view now, paint(), tip(el,t) -> {html, say, at | range}, step(dir,t)} */
const Z = {},
  ZMIN = 1;
/* "Jan 12, 2:00 pm to 6:00 pm", from hours on the wall */
const fWhen = (a, b) => {
  a = Math.round(a * 60) / 60;
  b = Math.round(b * 60) / 60;
  const da = day(a + 1e-6),
    db = day(b - 1e-6),
    mid = h => Math.abs(h / 24 - Math.round(h / 24)) < 1e-6,
    end = mid(b) ? 'midnight' : fC(b);
  if (mid(a) && mid(b)) return fRange(da, db);
  if (mid(a) && b >= wh(READ) - 1e-6 && db > da) return fRange(da, db) + ', ' + fC(b);
  return da === db ? `${fD(da)}, ${fC(a)} to ${end}` : `${fD(da)}, ${fC(a)} to ${fD(db)}, ${end}`;
};
const least = z => Math.min(ZMIN, z.hi - z.lo),
  most = z => Math.min(z.hi - z.lo, z.wmax || 1e9);
const zfull = z => z.b - z.a >= most(z) - 1e-6,
  zall = z => z.b - z.a >= z.hi - z.lo - 1e-6;
function zset(g, a, b) {
  const z = Z[g];
  if (!z) return;
  const w = Math.max(least(z), Math.min(most(z), b - a));
  a = Math.max(z.lo, Math.min(z.hi - w, a));
  z.a = a;
  z.b = a + w;
  zpaint(g);
}
function zoom(g, k, f = 0.5) {
  const z = Z[g],
    w = z.b - z.a,
    t = z.a + f * w,
    n = Math.max(least(z), Math.min(most(z), w * k));
  zset(g, t - f * n, t - f * n + n);
}
function zpaint(g) {
  const z = Z[g];
  z.paint();
  $$(`[data-zt="${g}"]`).forEach(e => (e.textContent = fWhen(wh(z.a), wh(z.b))));
  $$(`[data-zg="${g}"]`).forEach(b => b.setAttribute('aria-disabled', String(b.dataset.do === 'in' ? z.b - z.a <= least(z) + 1e-6 : zfull(z))));
}
const zb = g =>
  html`<span class="zb" role="group" aria-label="Zoom"><button type="button" data-zg="${g}" data-do="out" aria-label="Zoom out">−</button><button type="button" data-zg="${g}" data-do="in" aria-label="Zoom in">+</button><button type="button" data-zg="${g}" data-do="all" class="za">All days</button></span>`;
function zdo(b) {
  const g = b.dataset.zg,
    z = Z[g];
  zhide();
  if (b.dataset.do === 'all') zset(g, z.lo, z.hi);
  else zoom(g, b.dataset.do === 'in' ? 0.5 : 2);
}
/* labels of the time axis: quarter hours, hours or days, never closer than they are wide */
const ZST = [0.25, 0.5, 1, 2, 3, 6, 12, 24, 48, 72, 96, 168, 336, 720, 1440, 2880];
function zticks(a, b, W) {
  const px = W / (b - a),
    s = ZST.find(s => s * px >= (s >= 24 ? 54 : 64)) || ZST.at(-1),
    o = [];
  for (let t = Math.ceil(wh(a) / s - 1e-6) * s; rh(t) <= b + 1e-6; t += s) {
    const x = (rh(t) - a) * px,
      dy = Math.abs(t / 24 - Math.round(t / 24)) < 1e-6;
    if (x >= 26 && x <= W - 26 && Math.abs(wh(rh(t)) - t) < 1e-6)
      o.push({x, dy, l: s >= 24 || dy ? fD(Math.round(t / 24)) : Number.isInteger(t) && s >= 1 ? fHr(t) : fC(t)});
  }
  return o;
}
const zaxis = (a, b, W) => html`${zticks(a, b, W).map(k => html`<span class="${k.dy ? 'dy' : ''}" style="left:${k.x.toFixed(1)}px">${k.l}</span>`)}`;
/* the box with the numbers, and the mark in the chart */
let ZT = null; /* {el,t,key} */
function zhide() {
  if (!ZT) return;
  const el = ZT.el;
  ZT = null;
  $('#tip').hidden = true;
  $$('.zcu,.zmk', el).forEach(x => (x.hidden = true));
}
function zshow(el, t, how = {}) {
  const g = el.dataset.z,
    z = Z[g];
  if (!z) return;
  t = Math.max(z.a, Math.min(z.b - 1e-6, t));
  const x = z.tip(el, t);
  if (!x) {
    zhide();
    return;
  }
  if (ZT && ZT.el !== el) zhide();
  if (HV) hideTip();
  ZT = {el, t, key: how.key};
  const r = el.getBoundingClientRect(),
    W = r.width,
    px = W / (z.b - z.a),
    cu = $('.zcu', el),
    mk = $('.zmk', el),
    mid = x.range ? ((Math.max(x.range[0], z.a) + Math.min(x.range[1], z.b)) / 2 - z.a) * px : (x.at - z.a) * px;
  if (cu) {
    cu.hidden = !!x.range;
    if (!x.range) cu.style.left = mid + 'px';
  }
  if (mk) {
    mk.hidden = !x.range;
    if (x.range) {
      const l = Math.max(0, (x.range[0] - z.a) * px),
        q = Math.min(W, (x.range[1] - z.a) * px);
      mk.style.left = l + 'px';
      mk.style.width = Math.max(2, q - l) + 'px';
    }
  }
  const p = $('#tip');
  put(p, x.html);
  p.hidden = false;
  const w = p.offsetWidth,
    h = p.offsetHeight,
    box = (el.closest('#panel') || $('main')).getBoundingClientRect(),
    lo = Math.max(6, box.left + 6),
    hi = Math.min(innerWidth - 6, box.right - 6);
  /* above the chart, otherwise below it, otherwise beside the pointer */
  let T = r.top - h - 8,
    Lx = Math.max(lo, Math.min(hi - w, r.left + mid - w / 2));
  if (T < 6) T = r.bottom + 26;
  if (T + h > innerHeight - 6) {
    T = Math.max(6, Math.min(innerHeight - h - 6, r.top));
    const R = r.left + mid + 16;
    Lx = R + w <= hi ? R : Math.max(lo, r.left + mid - 16 - w);
  }
  p.style.left = Lx + 'px';
  p.style.top = T + 'px';
  if (how.say) $('#say').textContent = x.say;
}
const ztime = (el, cx) => {
  const z = Z[el.dataset.z],
    r = el.getBoundingClientRect();
  return z.a + Math.max(0, Math.min(1, (cx - r.left) / r.width)) * (z.b - z.a);
};
/* wheel: around the pointer. A movement that began outside the chart goes on scrolling the page, and so does every turn outwards when the widest view is reached */
let WL = -1e9,
  WI = false;
document.addEventListener(
  'wheel',
  e => {
    const el = e.target.closest?.('.zc'),
      n = e.timeStamp;
    if (n - WL > 220) WI = !!el;
    WL = n;
    if (!el || !WI || !Z[el.dataset.z]) return;
    const g = el.dataset.z,
      z = Z[g],
      r = el.getBoundingClientRect(),
      w = z.b - z.a,
      un = e.deltaMode === 1 ? 16 : e.deltaMode === 2 ? 400 : 1;
    if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) {
      if (!zall(z)) {
        e.preventDefault();
        zhide();
        zset(g, z.a + ((e.deltaX * un) / r.width) * w, z.a + ((e.deltaX * un) / r.width) * w + w);
      }
      return;
    }
    if (!e.deltaY || (e.deltaY > 0 && zfull(z))) return;
    e.preventDefault();
    zoom(g, Math.exp(Math.max(-150, Math.min(150, e.deltaY * un)) * 0.0022), (e.clientX - r.left) / r.width);
    zshow(el, ztime(el, e.clientX));
  },
  {passive: false}
);
/* drag with the mouse; on a touch screen one finger sideways moves, two fingers zoom. Up and down stays with the page (touch-action) */
const PT = new Map();
let DR = null;
const mean = p => p.reduce((s, q) => s + q.x, 0) / p.length,
  apart = p => Math.max(20, Math.abs(p[0].x - p[1].x), Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y));
const zgrip = () => {
  const p = [...PT.values()],
    z = Z[DR.g];
  DR.a = z.a;
  DR.w = z.b - z.a;
  DR.x = mean(p);
  DR.d = p.length > 1 ? apart(p) : 0;
};
document.addEventListener('pointerdown', e => {
  const el = e.target.closest?.('.zc');
  if (!el || !Z[el.dataset.z]) {
    if (ZT) zhide();
    return;
  }
  if (e.button) return;
  PT.set(e.pointerId, {x: e.clientX, y: e.clientY});
  if (!DR) DR = {el, g: el.dataset.z, x0: e.clientX, moved: false};
  if (e.pointerType !== 'touch') el.setPointerCapture?.(e.pointerId);
  zgrip();
});
document.addEventListener('pointermove', e => {
  if (DR && PT.has(e.pointerId)) {
    if (!Z[DR.g]) {
      PT.clear();
      DR = null;
      return;
    }
    PT.set(e.pointerId, {x: e.clientX, y: e.clientY});
    const p = [...PT.values()],
      z = Z[DR.g],
      {width: W, left: L} = DR.el.getBoundingClientRect(),
      x = mean(p);
    if (!DR.moved && p.length < 2 && Math.abs(e.clientX - DR.x0) < 5) return;
    if (!DR.moved) {
      DR.moved = true;
      zhide();
      DR.el.classList.add('dg');
    }
    if (p.length > 1) {
      const n = Math.max(least(z), Math.min(most(z), (DR.w * DR.d) / apart(p))),
        t = DR.a + ((DR.x - L) / W) * DR.w;
      zset(DR.g, t - ((x - L) / W) * n, t - ((x - L) / W) * n + n);
    } else zset(DR.g, DR.a - ((x - DR.x) / W) * DR.w, DR.a - ((x - DR.x) / W) * DR.w + DR.w);
    return;
  }
  if (e.pointerType === 'touch') return;
  const el = e.target.closest?.('.zc');
  if (el) zshow(el, ztime(el, e.clientX));
  else if (ZT && !ZT.key) zhide();
});
const zup = e => {
  if (!PT.delete(e.pointerId) || !DR) return;
  if (PT.size) {
    zgrip();
    return;
  }
  const d = DR;
  DR = null;
  d.el.classList.remove('dg');
  if (e.type === 'pointerup' && !d.moved) zshow(d.el, ztime(d.el, e.clientX), {say: 1});
};
document.addEventListener('pointerup', zup);
document.addEventListener('pointercancel', zup);
/* keys: + and - zoom, the arrows move the mark and, zoomed in, the time under it */
function zkey(e) {
  const el = document.activeElement?.closest?.('.zc');
  if (!el || !Z[el.dataset.z] || e.ctrlKey || e.metaKey || e.altKey) return false;
  const g = el.dataset.z,
    z = Z[g],
    w = z.b - z.a,
    t = ZT && ZT.el === el ? ZT.t : null,
    f = t == null ? 0.5 : Math.max(0, Math.min(1, (t - z.a) / w));
  if (e.key === 'Escape') {
    if (!ZT) return false;
    zhide();
    return true;
  }
  const k = {'+': 0.5, '=': 0.5, '-': 2, _: 2}[e.key];
  if (k) {
    zoom(g, k, f);
    zshow(el, t ?? (z.a + z.b) / 2, {key: 1, say: 1});
    return true;
  }
  const d = {ArrowLeft: -1, ArrowRight: 1}[e.key];
  if (!d && e.key !== 'Home' && e.key !== 'End') return false;
  let n = e.key === 'Home' ? z.lo : e.key === 'End' ? z.hi - 1e-3 : t == null ? (d > 0 ? z.a : z.b - 1e-3) : z.step(d, t, el);
  n = Math.max(z.lo, Math.min(z.hi - 1e-3, n));
  if (!zall(z) && t != null) zset(g, n - w / 2, n + w / 2);
  zshow(el, n, {key: 1, say: 1});
  return true;
}
/* charts that draw themselves by their width */
const ZO = new ResizeObserver(l => {
  for (const g of new Set(l.map(x => x.target.dataset.z))) if (Z[g]) zpaint(g);
});
const zwatch = () => {
  ZO.disconnect();
  $$('.zc').forEach(e => ZO.observe(e));
};

document.addEventListener('pointermove', onPoint);
document.addEventListener('pointerdown', onPoint);
document.addEventListener('pointerleave', e => {
  if (e.pointerType !== 'touch') {
    hideTip();
    light();
  }
});
document.addEventListener(
  'scroll',
  () => {
    if (HV && !HV.key) {
      hideTip();
      light();
    }
    if (ZT && !ZT.key) zhide();
  },
  {passive: true, capture: true}
);
document.addEventListener('focusin', e => {
  const el = e.target.closest?.('.ch'),
    z = e.target.closest?.('.zc');
  if (el && el.matches(':focus-visible') && CH[el.dataset.ch]) {
    showTip(el, CH[el.dataset.ch].i1, null, null, 1);
    HV.key = 1;
  } else if (!el && HV) {
    hideTip();
    light();
  }
  if (!z && ZT && ZT.key) zhide();
  if (z && z.matches(':focus-visible') && !DR && Z[z.dataset.z]) {
    const x = Z[z.dataset.z];
    zshow(z, x.first(), {key: 1, say: 1});
  }
});
document.addEventListener('focusout', e => {
  if (e.target.closest?.('.ch')) {
    hideTip();
    light();
  }
  if (e.target.closest?.('.zc') && ZT && ZT.key) zhide();
});
addEventListener('resize', zhide);

/* ---------- 6. the nine sections ---------- */
const ICON = (w, h, d, sw) =>
  html`<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="${sw}" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const ARR = up => ICON(9, 10, up ? 'M4.5 9V1.4M1 4.8 4.5 1.3 8 4.8' : 'M4.5 1v7.6M1 5.2l3.5 3.5L8 5.2', 1.5),
  CHEV = ICON(16, 16, 'M6 3.5 10.5 8 6 12.5', 1.6),
  BACK = ICON(16, 16, 'M10 3.5 5.5 8l4.5 4.5', 1.6);
const X = ICON(10, 10, 'M1.5 1.5l7 7M8.5 1.5l-7 7', 1.6),
  DOWN = ICON(10, 10, 'M1.8 3.4 5 6.6l3.2-3.2', 1.5),
  TICK = ICON(10, 10, 'M1.6 5.2 4 7.6l4.4-5', 1.8);
/* every comparison names its days: the change on the first line, the days on the second. Its markup carries the sentence for the (i) (vs) and which way is better (judge) */
const BEF = () => fRange(CX.pre.a, CX.pre.b),
  why = e => (e.first != null && e.first > CX.pre.a ? `nothing recorded before ${fD(e.first)}` : 'not all days before were recorded'),
  NF = "some bugs don't say who found them",
  NM = "some reviews don't say how many they found";
const as = (v, u) =>
  v == null
    ? 'none'
    : u === 'points'
      ? Math.round(v) + '%'
      : u === 'dur'
        ? v < 0.01
          ? 'the same day'
          : fDur(v)
        : u === 'rounds'
          ? v.toFixed(1)
          : (q => shown({n: Math.round(v / q), raw: v, q, unit: u}))(U[u].q(v));
const vsT = (now, bef) => `${BEF()}: ${bef}. ${CX.n === 1 ? 'This day' : 'These days'}: ${now}.`,
  noT = y => `Nothing to compare with: ${y}.`;
const X0 = html`<span class="chg x0"></span>`,
  NR = html`<span class="off">not recorded</span>`,
  NYT = html`<span class="off">not yet</span>`;
const two = (cls, w, sm, vs, judge) => Object.assign(html`<span class="chg ${cls}"><span class="c1">${w}</span><small>${sm}</small></span>`, {vs, judge});
function chg(c, p, o = {}) {
  /* o: unit, judge 'more'|'less' = which one is better, cmp, why, now, top, some: there is something now, also when it took no time */
  const y = o.why || 'not all days before were recorded',
    D = BEF(),
    J = o.judge;
  if (!o.cmp) return o.top ? two('nc', 'nothing to compare with', y, noT(y), J) : Object.assign(html`<span class="chg x0"></span>`, {vs: noT(y)});
  if (c == null) return X0;
  const vs = vsT(o.now || as(c, o.unit), as(p, o.unit)),
    nothing = () => (c || o.some ? two('', 'there were none', 'from ' + D, vs, J) : two('', 'none, the same', 'as ' + D, vs, J));
  if (p == null) return nothing();
  const d = c - p,
    u = o.unit;
  let w = '',
    more = d > 0,
    than = 'than ';
  if (u === 'points') {
    const n = Math.round(c) - Math.round(p);
    w = n ? Math.abs(n) + ' ' + plural(Math.abs(n), 'point') + (n > 0 ? ' higher' : ' lower') : '';
  } else if (u === 'dur') w = Math.abs(d) < 0.5 ? '' : fDur(Math.abs(d)) + (more ? ' longer' : ' shorter');
  else if (u === 'rounds') {
    const n = Math.abs(Math.round(c * 10) - Math.round(p * 10)) / 10;
    w = n ? n.toFixed(1) + (more ? ' more' : ' fewer') : '';
  } else {
    const few = u === 'count' || u === 'lines' ? ' fewer' : ' less';
    if (!p) return nothing();
    if (u === 'count' && (p < 20 || !c)) w = d ? th(Math.abs(d)) + (more ? ' more' : few) : '';
    else {
      const pc = Math.round((d / p) * 100);
      if (pc >= 300) {
        w = Math.round(c / p) + ' times as ' + (few === ' fewer' ? 'many' : 'much');
        than = 'as ';
      } else w = pc ? Math.abs(pc) + '%' + (more ? ' more' : few) : '';
    }
  }
  if (!w) return two('', d ? 'about the same' : 'the same', 'as ' + D, vs, J);
  const j = J ? ((J === 'more') === more ? 'better' : 'worse') : '';
  return two(j === 'better' ? 'good' : j === 'worse' ? 'bad' : '', html`${ARR(more)}<span>${w}${j ? ', ' + j : ''}</span>`, than + D, vs, J);
}
/* a number you can click. REG says what the pane shows for it */
const REG = {};
function num(id, text, def) {
  REG[id] = {...def, text};
  return html`<button type="button" class="n" data-n="${id}" aria-haspopup="dialog" aria-label="${text}: ${def.title}. Show what it is made of">${text}</button>`;
}
const cell = (body, cls = 'num') => html`<span class="${cls}">${body}</span>`;
const sumNum = (id, e, title, how, extra = {}) => (e.nr ? NR : num(id, shown(e), {type: 'sum', e, title, how, ...extra}));
const evChg = (e, judge, top) => {
  if (judge) e.judge = judge;
  return e.nr ? X0 : chg(e.raw, e.prev, {unit: e.unit, judge, cmp: e.cmp, why: e.why || why(e), now: shown(e), top});
};
/* the sentence "Compared with" for the (i) of a line, taken from its own comparisons */
const vsOf = (rest, l = []) => {
  const a = [rest]
    .flat(9)
    .map(m => m?.vs)
    .filter(Boolean);
  return new Set(a).size < 2 ? a[0] || '' : a.map((s, i) => l[i] + ', ' + s.replace(/^N/, c => (/^Nothing/.test(s) ? 'n' : c))).join(' ');
};
function row(name, rest, o = {}) {
  const kid = o.id,
    op = kid && S.open.has(kid),
    vs = o.vs ?? vsOf(rest, ['Waiting', 'Running']),
    said = o.it || (name instanceof Markup ? 'this line' : name);
  const nm = kid
    ? html`<button type="button" class="tog" aria-expanded="${String(op)}" aria-controls="k-${kid}" data-k="${kid}">${CHEV}<span>${name}</span></button>`
    : html`<span class="sp"></span><span>${name}</span>`;
  return html`<div class="row ${o.cls || ''}"><div class="name">${nm}${o.info ? ib(o.info, said) : NONE}</div>${rest}</div>${o.info ? ex(o.info, vs) : NONE}${kid ? html`<div class="kids" id="k-${kid}" ${op ? NONE : html`hidden`}>${o.kids}</div>` : NONE}`;
}
/* a plain summed row */
const line = (name, id, e, o = {}) =>
  row(name, [cell(sumNum(id, e, o.title || (name instanceof Markup ? o.it : name), o.how)), evChg(e, o.judge)], {info: id, it: o.title || o.it, ...o.row});
function sec(k, name, heads, body, o = {}) {
  const op = S.open.has(k),
    cs = [];
  const hs = heads.map((h, i) => {
    const K = `v-${k}-${i}`,
      vs = vsOf(h.chg),
      j = h.chg.judge,
      what = h.lab ? h.lab[0].toUpperCase() + h.lab.slice(1) : name;
    if (vs) {
      cs.push(K);
      CI[K] = [
        [
          'What it compares',
          CX.cmpAll
            ? `${what}: the chosen days with the ${CX.n === 1 ? 'day' : CX.n + ' days'} right before them.`
            : `${what}: the chosen days with the same number of days before them.`
        ],
        ['Compared with', vs],
        [
          'Better or worse',
          {more: 'More is better here.', less: 'Less is better here.'}[j] || "It isn't written here, because more isn't better or worse by itself."
        ],
        [
          "What isn't in it",
          isLast() ? `The last day isn't over yet, so ${fD(LAST)} counts only up to ${fC(wh(READ))}.` : 'All days outside of these two periods.'
        ]
      ];
    }
    return html`<div class="hl"><span class="hn">${h.lab ? html`<span class="lab">${h.lab}</span>` : NONE}${cell(h.num)}</span><div class="cw">${h.chg}${vs ? ib(K, what + ', compared') : NONE}</div></div>`;
  });
  const late = o.first != null && o.first > V.a && o.first <= V.b,
    ended = o.last != null && o.last < V.b && o.last >= V.a, // its source stopped answering
    pt = ended
      ? html`<small>recorded ${late && o.first < o.last ? fD(o.first) + ' to' : 'until'} ${fD(o.last)}</small>`
      : late
        ? html`<small>recorded since ${fD(o.first)}</small>`
        : NONE,
    more = o.smt
      ? [['The small chart', o.smt]]
      : o.ch && CH[o.ch]
        ? [['The small chart', `${CH[o.ch].title}. The same as the big chart below, only smaller.`]]
        : [];
  return html`<section class="sec" id="sec-${k}"><div class="row ${heads.length > 1 ? 'two' : ''}"><div class="name"><h2><button type="button" class="tog" aria-expanded="${String(op)}" aria-controls="b-${k}" data-k="${k}">${CHEV}<span>${name}${pt}</span></button></h2>${ib(k, name)}</div>${o.sm || (o.ch ? small(o.ch, o.cap) : NONE)}${hs}</div>${ex(k, '', more)}${cs.map(c => ex(c))}<div class="body ${o.cls || ''}" id="b-${k}" ${op ? NONE : html`hidden`}>${o.figs || NONE}${body}</div></section>`;
}
const HNR = {num: html`<span class="off nr">not recorded</span>`, chg: X0};
const NOTE = (what, first, last) => {
  const when = first == null ? "aren't recorded yet" : last != null && last < V.a ? `are recorded from ${fDY(first)} to ${fDY(last)}` : 'are recorded since ' + fDY(first);
  return html`<p class="note nrl">Not recorded for these days. ${what} ${when}.</p>`;
};
/* begins before the recording, and nothing since: not a zero */
const NOTE0 = (what, first) => html`<p class="note nrl">Nothing since ${fDY(first)}. ${what} were not recorded before that day.</p>`;
/* a section that has nothing to show, or null */
const empty = (k, name, what, e) =>
  e.nr
    ? sec(k, name, [HNR], NOTE(what, e.first, e.last))
    : e.first != null && e.first > V.a && !e.raw
      ? sec(k, name, [HNR], NOTE0(what, e.first), {first: e.first, last: e.last})
      : null;
/* a line whose own recording began after the first chosen day */
const begun = (name, first) =>
  first != null && first > V.a && first <= V.b ? html`${name}<span class="oldq">recorded since ${fD(first)}</span>` : name;
/* the same for a part whose sum began earlier */
const late = (name, e, sum) => (e.first !== sum.first ? begun(name, e.first) : name);
/* the parts of a sum that nobody recorded for all of the chosen days. first: a day, or null for never */
const gaps = parts => {
  const late = parts.filter(p => p.first == null || p.first > V.a),
    days = [...new Set(late.map(p => p.first))].sort((a, b) => (a ?? Infinity) - (b ?? Infinity));
  return late.length
    ? html`<span class="oldq">Not recorded: ${days.map(d => and(late.filter(p => p.first === d).map(p => p.name)) + (d == null ? ' at all' : ' before ' + fD(d).replace(' ', '\u00a0'))).join(', ')}</span>`
    : NONE;
};
/* what couldn't be counted, in words */
const LEFT = {
  'without a day': (n, w) => `${n} finished ${plural(n, w)} ${plural(n, 'has', 'have')} no day of the merge, so ${plural(n, "it isn't", "they aren't")} in it.`,
  'runs without an end': n => `${n} test ${plural(n, 'run has', 'runs have')} no recorded end, so ${plural(n, "its time isn't", "their time isn't")} in it.`,
  'runs without a work or a command': n =>
    `${n} test ${plural(n, "run doesn't", "runs don't")} say what ${plural(n, 'it', 'they')} belonged to, so nobody knows if ${plural(n, 'it was a repeated one', 'they were repeated ones')}. The last two lines are without ${plural(n, 'it', 'them')}.`,
  'questions without working hours': n =>
    `For ${n} ${plural(n, 'question')} nobody recorded the working hours, so ${plural(n, "it isn't", "they aren't")} in that column.`,
  'reviews without a number': n => `${n} "no" of the expert ${plural(n, "doesn't", "don't")} say how many mistakes ${plural(n, 'it', 'they')} found, so ${plural(n, "it isn't", "they aren't")} in it.`,
  'attacks without a number': n => `${n} ${plural(n, "attack doesn't", "attacks don't")} say how many mistakes ${plural(n, 'it', 'they')} found, so ${plural(n, "it isn't", "they aren't")} in it.`,
  'logs that are gone': n => `The logs of ${n} ${plural(n, 'step')} are gone, so ${plural(n, 'its', 'their')} tokens aren't in it.`
};
const left = (e, word) => e.left.filter(x => LEFT[x.why]).map(x => html`<p class="note un">${LEFT[x.why](x.count, word)}</p>`);

/* ---- tasks ---- */
const fT = w => (w.whole_days ? (w.days ? w.days / 86400 + ' d' : 'same day') : fDur(w.seconds / 3600));
const FOUND = {tester: 'By a tester', agent: 'By an agent', user: 'By a user', '': 'Finder not recorded'};
/* from the request to the merge, or until it was live */
function dur(id, w, name, word) {
  const c = w.tickets,
    how = `From the request until the ticket was ${word}, for tickets that got ${word} in these dates.`,
    mi = Math.ceil(c.length / 2) - 1,
    m = c[mi],
    x = c[c.length - 1],
    p = w.before;
  const nd = w.left_out.reduce((s, l) => s + l.count, 0),
    gone = where =>
      nd ? html`<p class="${where ? 'nd' : 'note un'}">${nd} finished ${plural(nd, 'ticket has', 'tickets have')} no day, so ${plural(nd, "it isn't", "they aren't")} in ${where || 'it'}.</p>` : NONE,
    first = w.first == null ? null : dnum(w.first);
  if (!w.recorded) return row(name, [cell(NR), X0], {info: id});
  if (!c.length) return [row(begun(name, first), [html`<span class="val off">nothing ${word}</span>`, X0], {info: id, it: name}), gone()];
  const cd = (k, top) => {
    const pair = w.compared[k];
    return chg(pair ? pair[0] / 3600 : (k === 'middle' ? m : x).seconds / 3600, pair ? pair[1] / 3600 : null, {
      unit: 'dur',
      some: true,
      judge: 'less',
      cmp: w.recorded_before,
      why: why({first}),
      now: fT(k === 'middle' ? m : x),
      top
    });
  };
  const M = s => num(id + '-mid' + s, fT(m), {type: 'mid', items: c, mark: mi, title: name + ', the middle', how, cg: () => cd('middle', 1)}),
    X2 = s => num(id + '-max' + s, fT(x), {type: 'max', items: c, mark: c.length - 1, title: name + ', the slowest', how, cg: () => cd('slowest', 1)});
  const half = t => `half ${t.seconds === 0 ? 'on the' : 'within'} ${fT(t)}`,
    list = html`<div class="full"><p>All ${c.length} ${plural(c.length, 'ticket')}, fastest first</p><ol id="fl-${id}">${c.map((t, i) => html`<li class="fl${i === mi && c.length > 2 ? ' mk' : ''}"><button type="button" data-tk="${t.code}" data-r="${fT(t)}"><span class="pl1">${i + 1}</span><span class="nm"><span>${t.code}</span> ${TBY[t.code]?.name}${i === c.length - 1 && i > 0 ? html`<small>slowest</small>` : i === mi && c.length > 2 ? html`<small>half are done by here</small>` : NONE}</span><span class="v">${fT(t)}</span><span class="dd">${fRange(dnum(t.asked), dnum(t.done))}${CHEV}</span></button></li>`)}</ol>${gone('the list')}</div>`;
  return row(begun(name, first), html`<span class="sum">half ${m.seconds === 0 ? 'on the' : 'within'} ${M('s')}, slowest ${X2('s')}</span>`, {
    id,
    info: id,
    it: name,
    vs: w.recorded_before ? vsT(`${half(m)}, the slowest ${fT(x)}`, p ? `${half(p.middle)}, the slowest ${fT(p.slowest)}` : 'none') : noT(why({first})),
    kids: [
      row('Half are done within', [cell(M('')), cd('middle')], {info: id + '-mid'}),
      row('The slowest took', [cell(X2('')), cd('slowest')], {info: id + '-max'}),
      list
    ]
  });
}
const RELS = {both: 'Store version and server', stores: 'Store version', server: 'Server'};
function sTasks() {
  const N = D.numbers.numbers,
    how = 'Counted on the day a ticket was merged.',
    hr = 'Counted on the day a bug was reported.';
  const tasks = ev('tasks', 'count'),
    fixed = ev('fixed', 'count'),
    nw = ev('reported', 'count');
  if (nw.nr) return empty('s1', 'Tasks', 'Tickets', nw);
  const open = E({...N.open, first: N.reported.first}, 'count'),
    vs = ordered(
      'tasks',
      VERS.map(v => v.name)
    ),
    tv = split(
      tasks,
      vs.map(v => ev('tasks', 'count', v))
    ),
    unsure = open.left.reduce((s, x) => s + x.count, 0),
    known = D.start.bug_finders,
    who = known ? ['tester', 'agent', 'user', ''] : [],
    by = split(
      nw,
      who.map(b => ev('reported', 'count', b))
    );
  if (N.open.left_out_before) open.why = `${N.open.left_out_before} finished ${plural(N.open.left_out_before, 'bug has', 'bugs have')} no day of the merge`;
  /* with bugs that name no finder on either side, "more" or "fewer" by finder would say something false */
  if (known && (by[3].raw || by[3].prev))
    by.forEach(e => {
      if (e.cmp) {
        e.cmp = false;
        e.why = NF;
      }
    });
  const shownBy = known ? who.map((b, i) => [b, by[i]]).filter(([b, e]) => b || e.raw || e.prev) : [];
  chart('c-tasks', {
    title: 'Tasks finished',
    unit: 'count',
    word: 'tasks',
    tot: tasks,
    parts: vs.map((v, i) => ({
      name: label(v),
      c: inLine(
        VERS.map(x => x.name),
        v
      ),
      e: tv[i]
    }))
  });
  chart('c-new', {
    title: 'Bugs reported',
    unit: 'count',
    word: 'bugs',
    tot: nw,
    parts: known ? shownBy.map(([b, e]) => ({name: FOUND[b], c: COL[b], e})) : [{name: 'Bugs reported', c: COL.agent, e: nw}]
  });
  chart('c-fix', {title: 'Bugs fixed', unit: 'count', word: 'bugs', tot: fixed, parts: [{name: 'Bugs fixed', c: COL.fixed, e: fixed}]});
  vs.forEach(
    v =>
      (CI['tasks-' + v] = [
        `Finished tasks that belong to ${label(v)}. The version is the one written on the ticket.`,
        FIXED.tasks[1],
        'Bugs, and tasks of the other versions.',
        FIXED.tasks[3]
      ])
  );
  const ended = isLast() ? 'now' : 'at the end of ' + fD(V.b),
    openN = (id, t) =>
      open.nr ? NR : num(id, shown(open), {type: 'open', items: N.open.list, title: t, how: 'Reported, and not merged yet.', cg: () => evChg(open, 'less', 1)});
  const h = [
    line(begun('Tasks finished', tasks.first), 'tasks', tasks, {
      title: 'Tasks finished',
      judge: 'more',
      how,
      row: vs.length ? {id: 'k-tasks', kids: vs.map((v, i) => line(label(v), 'tasks-' + v, tv[i], {title: 'Tasks finished, ' + label(v), how}))} : {}
    })
  ];
  const newRow = line('Reported', 'bnew', nw, {
    title: 'Bugs reported',
    judge: 'less',
    how: hr,
    row: known
      ? {
          id: 'k-new',
          kids: shownBy.map(([b, e]) =>
            line(b ? 'Found ' + FOUND[b].toLowerCase() : html`<span class="off">Not recorded</span>`, 'bby-' + b, e, {
              title: 'Bugs reported, ' + (b ? 'found ' + FOUND[b].toLowerCase() : 'finder not recorded'),
              judge: b === 'user' ? 'less' : null,
              how: b ? hr : "The ticket doesn't say who found the bug."
            })
          )
        }
      : {}
  });
  h.push(
    row(
      'Bugs',
      html`<span class="sum">${sumNum('bfixs', fixed, 'Bugs fixed', how)} fixed, ${sumNum('bnews', nw, 'Bugs reported', hr)} reported, ${openN('bopens', 'Bugs still open ' + ended)} open</span>`,
      {
        id: 'k-bugs',
        info: 'bugs',
        vs:
          fixed.cmp && nw.cmp && open.cmp
            ? vsT(`${fixed.n} fixed, ${nw.n} reported, ${open.n} open at the end`, `${fixed.prev} fixed, ${nw.prev} reported, ${open.prev} open at the end`)
            : noT(fixed.cmp && nw.cmp ? open.why || why(open) : why(fixed)),
        kids: [
          line(begun('Fixed', fixed.first), 'bfix', fixed, {title: 'Bugs fixed', judge: 'more', how}),
          newRow,
          row('Still open ' + ended, [cell(openN('bopen', 'Bugs still open ' + ended)), evChg(open, 'less')], {info: 'bopen'}),
          unsure
            ? html`<p class="note un">${unsure} finished ${plural(unsure, 'bug has', 'bugs have')} no day of the merge, so nobody knows if ${plural(unsure, 'it was', 'they were')} still open then.</p>`
            : NONE
        ]
      }
    )
  );
  h.push(dur('dm', N.merged, 'From request to merged', 'merged'), dur('dl', N.live, 'From request to live', 'live'));
  const R = E(N.releases, 'count'),
    list = N.releases.list,
    rn = r => (/^\d/.test(r.name) ? 'Version ' : '') + r.name;
  h.push(
    row(
      'Releases',
      [
        cell(
          R.nr
            ? NR
            : num('rel', shown(R), {type: 'rel', items: list, title: 'Releases', how: 'Counted on the day a release went live.', cg: () => evChg(R, null, 1)})
        ),
        evChg(R)
      ],
      {
        info: 'rel',
        ...(list.length
          ? {
              id: 'k-rel',
              kids: list.map(
                (r, i) =>
                  html`<div class="row rl1"><div class="name"><span class="sp"></span><span>${rn(r)}</span></div><span class="wh">${RELS[r.what]}</span><span class="val">${fD(dnum(r.day))}</span><span class="rlt">${r.codes.length ? num('relt-' + i, `${r.codes.length} ${plural(r.codes.length, 'ticket')}`, {type: 'codes', codes: r.codes, ik: 'rel', title: 'Tickets of ' + rn(r), how: `It went live on ${fD(dnum(r.day))}.`}) : html`<span class="off">no ticket</span>`}</span></div>`
              )
            }
          : {})
      }
    )
  );
  const SF = N.releases.stores_first;
  if (!R.nr && (SF == null || dnum(SF) > V.a))
    h.push(html`<p class="note un">Since when a version is in the stores isn't recorded ${SF == null ? 'yet' : 'before ' + fD(dnum(SF))}.</p>`);
  const vd = N.versions;
  if (vd.length) {
    const vn = (id, v) => num(id, v.days + ' d', {type: 'vdays', ver: v, title: label(v.name) + ', days'});
    vd.forEach(
      v =>
        (CI['vd-' + v.name] = [`The days from the first work on ${label(v.name)} to its last release, or to today if it is still going.`, ...FIXED.vd.slice(1)])
    );
    h.push(
      row('Days per version', html`<span class="sum">${vd.map((v, i) => html`${i ? ', ' : ''}${v.name}: ${vn('vds-' + v.name, v)}`)}</span>`, {
        id: 'k-vd',
        info: 'vd',
        kids: vd.map(v =>
          row(
            html`${label(v.name)}<span class="oldq">${fD(dnum(v.first))} to ${v.done ? fD(dnum(v.last)) : 'today, still going'}</span>`,
            [cell(vn('vd-' + v.name, v)), X0],
            {info: 'vd-' + v.name, it: 'Days of ' + label(v.name)}
          )
        )
      })
    );
  }
  h.push(left(tasks, 'task'), left(fixed, 'bug'));
  return sec(
    's1',
    'Tasks',
    [
      {lab: 'tasks finished', num: sumNum('h-tasks', tasks, 'Tasks finished', how), chg: evChg(tasks, 'more', 1)},
      {lab: 'bugs fixed', num: sumNum('h-bugs', fixed, 'Bugs fixed', how), chg: evChg(fixed, 'more', 1)}
    ],
    h,
    {first: nw.first, last: nw.last, ch: 'c-tasks', cap: 'Tasks finished', figs: [figs('c-tasks'), figs('c-new', 'c-fix')]}
  );
}

/* ---- lines of code ---- */
const LINES = [
  ['implementation', 'Implementation', 'impl'],
  ['penetration testing', 'Penetration testing', 'pen'],
  ['e2e tests', 'e2e tests', 'e2e'],
  ['unit tests', 'Unit tests', 'unit']
];
function sLines() {
  const how = 'New lines, counted on the day of their commit.',
    all = ev('lines', 'lines'),
    no = empty('s2', 'Lines of code', 'Lines', all);
  if (no) return no;
  const ks = split(
    all,
    LINES.map(([k]) => ev('lines', 'lines', k))
  );
  chart('c-lines', {title: 'Lines of code', unit: 'lines', word: 'lines', tot: all, parts: LINES.map(([k, l], i) => ({name: l, c: COL[k], e: ks[i]}))});
  const h = [
    LINES.map(([, l, id], i) => line(l, 'ln-' + id, ks[i], {title: 'Lines of code, ' + l, how})),
    html`<div class="apart">${line('Documents and plans, counted apart', 'ln-docs', ev('lines_documents', 'lines'), {title: 'Lines in documents and plans', how: 'Not part of the lines of code. ' + how})}${line('Deleted lines', 'ln-del', ev('lines_deleted', 'lines'), {how: 'Not part of the lines of code. Counted on the day of their commit.'})}${V.versions.size || V.tickets.size ? line('No ticket named', 'ln-none', ev('lines_no_ticket', 'lines'), {title: 'Lines, no ticket named', how: 'Not part of the lines of code above, because nobody can say which version they belong to. ' + how, row: {cls: 'gr'}}) : NONE}</div>`
  ];
  return sec('s2', 'Lines of code', [{num: sumNum('h-lines', all, 'Lines of code', how), chg: evChg(all, null, 1)}], h, {
    first: all.first,
    last: all.last,
    ch: 'c-lines',
    figs: figs('c-lines')
  });
}

/* ---- tokens ---- */
const TSTEP = {plan: 'Plan', code: 'Code', review: 'Review', tests: 'Tests'};
function sTokens() {
  const how = 'Counted on the day the step began.',
    by = S.by,
    all = ev('tokens_by_' + by, 'tokens'),
    no = empty('s3', 'Tokens', 'Tokens', all);
  if (no && !all.nr) return no;
  if (ev('tokens_by_step', 'tokens').nr) return no;
  const seg = html`<div class="seg" role="radiogroup" aria-label="Look at the tokens">${[
    ['step', 'By step'],
    ['agent', 'By agent'],
    ['model', 'By model']
  ].map(
    ([k, l]) => html`<button type="button" role="radio" aria-checked="${String(by === k)}" tabindex="${by === k ? 0 : -1}" data-by="${k}">${l}</button>`
  )}</div>`;
  if (all.nr) return sec('s3', 'Tokens', [HNR], [seg, NOTE('Tokens by ' + by, all.first, all.last)], {cls: 'tk'});
  const [A, B] = split(all, [ev('new_by_' + by, 'tokens'), ev('read_by_' + by, 'tokens')]),
    list = {step: Object.keys(TSTEP), agent: AGENTS, model: D.start.models}[by],
    keys = by === 'model' ? ordered('tokens_by_model', list) : by === 'agent' ? [...list, ...partsOf('tokens_by_agent').filter(x => !list.includes(x))] : list;
  const ge = keys.map((k, i) => ({
    k,
    l: by === 'step' ? TSTEP[k] : by === 'agent' ? agentName(k) : modelName(k),
    c: by === 'step' ? COL[k] : inLine(list, k),
    info: by === 'step' ? 'tk-' + k : 'tk' + i,
    e: ev('tokens_by_' + by, 'tokens', k),
    a: ev('new_by_' + by, 'tokens', k),
    b: ev('read_by_' + by, 'tokens', k)
  }));
  ge.forEach(g => {
    if (by === 'agent')
      CI[g.info] = [
        `All tokens ${g.l} used on tickets.`,
        FIXED['tk-b'][1],
        'Tokens used outside of tickets, for example for talking in Slack.',
        FIXED['tk-b'][3]
      ];
    if (by === 'model')
      CI[g.info] = [
        `All tokens used with the model ${g.l}. ${MODELS[g.k.match(/opus|sonnet|haiku/)?.[0]] || ''}`,
        FIXED['tk-b'][1],
        'Tokens used outside of tickets.',
        `Whole days from ${fDL(all.first)}.`
      ];
  });
  split(
    A,
    ge.map(g => g.a)
  );
  split(
    B,
    ge.map(g => g.b)
  );
  ge.forEach(g => {
    g.e.n = g.a.n + g.b.n;
    g.e.q = all.q;
  });
  chart('c-tok', {title: 'Tokens by ' + by, unit: 'tokens', tot: all, parts: ge.filter(g => !g.e.nr).map(g => ({name: g.l, c: g.c, e: g.e}))});
  const pair = (a, b) => html`<span class="parts"><span class="cell" data-l="New">${a}</span><span class="cell" data-l="Read again">${b}</span></span>`;
  const three = (id, info, title, name, e, a, b, cls = '') =>
    row(
      name,
      [
        pair(sumNum(id + '-n', a, title + ', new', how), sumNum(id + '-c', b, title + ', read again from the cache', how)),
        cell(sumNum(id, e, title, how)),
        evChg(e)
      ],
      {cls, info, it: title}
    );
  const h = [
    seg,
    figs('c-tok'),
    html`<div class="row head"><div class="name"></div><span class="parts"><span class="cell">New${ib('tk-n', 'New')}</span><span class="cell"><span>Read again <br>from the cache</span>${ib('tk-c', 'Read again from the cache')}</span></span><span class="cell" style="grid-column:5">Both${ib('tk-b', 'Both')}</span></div>${ex('tk-n')}${ex('tk-c')}${ex('tk-b')}`,
    ge.map((g, i) => three('tk' + i, g.info, 'Tokens, ' + g.l, late(g.l, g.e, all), g.e, g.a, g.b)),
    three('tk-all', 'tk-all', 'Tokens', 'Together', all, A, B, 'tot'),
    by === 'step' ? html`<p class="note">Code includes the repairs after a "no". Tests include the penetration testing.</p>` : NONE,
    left(all)
  ];
  /* for each finished task: only tasks recorded from their first step on */
  const T = D.numbers.numbers.for_a_task,
    t0 = {info: 'tkt'};
  let per;
  if (!T) per = row('Per finished task', [cell(NR), X0], t0);
  else if (!T.of) per = row('Per finished task', [html`<span class="val off">none finished</span>`, X0], t0);
  else {
    const mk = k => ({raw: T[k] / T.of, unit: 'tokens'}),
      e = mk('tokens'),
      a = mk('new'),
      b = mk('read'),
      lo = T.left_out.reduce((s, x) => s + x.count, 0),
      p = T.before;
    e.q = U.tokens.q(e.raw);
    e.n = Math.round(e.raw / e.q);
    split(e, [a, b]);
    const text =
      'All the work on tasks finished in these dates.' +
      (lo
        ? ` ${lo} ${plural(lo, 'task')} begun before ${fD(dnum(T.first))} ${plural(lo, 'is', 'are')} left out, because ${plural(lo, 'its', 'their')} first steps were not recorded.`
        : '');
    const tc = top => chg(e.raw, p && p.of ? p.tokens / p.of : null, {unit: 'tokens', cmp: !!p, why: why({first: dnum(T.first)}), now: shown(e), top}),
      nn = (id, x, k, t) =>
        num(id, shown(x), {
          type: 'avg',
          items: T.codes.map(([code, n, c]) => ({code, v: k === 'new' ? n : k === 'read' ? c : n + c})),
          raw: T[k],
          cnt: T.of,
          title: t,
          how: text,
          cg: id === 'tkt' ? () => tc(1) : null
        });
    per = row(
      'Per finished task',
      [
        pair(nn('tkt-n', a, 'new', 'Tokens per finished task, new'), nn('tkt-c', b, 'read', 'Tokens per finished task, read again from the cache')),
        cell(nn('tkt', e, 'tokens', 'Tokens per finished task')),
        tc()
      ],
      t0
    );
  }
  return sec('s3', 'Tokens', [{num: sumNum('h-tok', all, 'Tokens', how), chg: evChg(all, null, 1)}], [h, html`<div class="apart">${per}</div>`], {
    first: all.first,
    last: all.last,
    cls: 'tk',
    ch: 'c-tok'
  });
}

/* ---- agentic time ---- */
const STEPS = [
  ['planning', 'Planning'],
  ['implementation', 'Implementation'],
  ['review', 'Review'],
  ['repairs', 'Repairs after a "no"'],
  ['attack', 'Penetration testing'],
  ['writing tests', 'Writing tests'],
  ['not recorded', 'Step not recorded']
];
function sTime() {
  const how = 'Hours an agent worked, counted on the day of the work.',
    all = ev('time', 'hours'),
    no = empty('s4', 'Agentic time', 'Step times', all);
  if (no) return no;
  const steps = STEPS.map(([k, l]) => [k, l, ev('time', 'hours', k)]).filter(([k, , e]) => k !== 'not recorded' || e.raw || e.prev);
  split(
    all,
    steps.map(s => s[2])
  );
  chart('c-time', {title: 'Agentic time by step', unit: 'hours', tot: all, parts: steps.filter(([, , e]) => !e.nr).map(([k, l, e]) => ({name: l, c: COL[k], e}))});
  const c = D.numbers.numbers.together,
    n = c.now,
    p = c.before,
    avg = x => (x && x.of ? x.sum / x.of : null),
    NAME = 'Agents working at the same time';
  let ag;
  if (!n) ag = row(NAME, [cell(NR), X0], {info: 'ag'});
  else if (!n.of) ag = row(NAME, [html`<span class="val off">nobody worked</span>`, X0], {info: 'ag'});
  else {
    const y = why({first: dnum(c.first)}),
      ca = top => chg(avg(n), avg(p), {unit: 'rounds', cmp: !!p, why: y, top}),
      cm = top => chg(n.most, p && p.of ? p.most : null, {unit: 'count', cmp: !!p, why: y, top}),
      hv = x => (x.of ? `${avg(x).toFixed(1)} on average, ${x.most} at most` : 'nobody worked');
    const a = x => num('ag-avg' + x, avg(n).toFixed(1), {type: 'agavg', ask: ['together'], title: 'Agents at the same time, on average', cg: () => ca(1)}),
      m = x => num('ag-max' + x, String(n.most), {type: 'agmax', ask: ['together'], title: 'Agents at the same time, at most', cg: () => cm(1)});
    ag = row(NAME, html`<span class="sum">${a('s')} on average, ${m('s')} at most</span>`, {
      id: 'k-ag',
      info: 'ag',
      vs: p ? vsT(hv(n), hv(p)) : noT(y),
      kids: [row('On average, while somebody worked', [cell(a('')), ca()], {info: 'ag-avg'}), row('At most', [cell(m('')), cm()], {info: 'ag-max'})]
    });
  }
  return sec(
    's4',
    'Agentic time',
    [{num: sumNum('h-time', all, 'Agentic time', how), chg: evChg(all, null, 1)}],
    [
      steps.map(([k, l, e]) => line(late(l, e, all), 'at-' + k, e, {title: 'Agentic time, ' + l, judge: k === 'repairs' ? 'less' : null, how})),
      html`<div class="apart">${ag}</div>`
    ],
    {first: all.first, last: all.last, ch: 'c-time', figs: figs('c-time')}
  );
}

/* a share: x is {good, of, before}, the same for the days before */
function pct(id, x, first, title, how, ask, unitword) {
  if (!x || x.of == null) return {num: NR, chg: () => X0};
  if (!x.of) return {num: html`<span class="off">none in these dates</span>`, chg: () => X0};
  const v = (x.good / x.of) * 100,
    p = x.before,
    cc = top => chg(v, p && p.of ? (p.good / p.of) * 100 : null, {unit: 'points', judge: 'more', cmp: !!p, why: why({first}), top});
  return {num: num(id, Math.round(v) + '%', {type: 'pct', ask, k: x.good, n: x.of, title, how, unitword, cg: () => cc(1)}), chg: cc};
}

/* ---- tests ---- */
const TESTS = [
  ['e2e', 'e2e'],
  ['unit', 'Unit'],
  ['phones', 'Phones'],
  ['attacks', 'Attacks'],
  ['other', 'Other checks']
];
function sTests() {
  const HW = 'Time a test run waited in the queue before it began.',
    HR = 'Time a test run took, without the waiting.',
    W = ev('waiting', 'hours'),
    R = ev('running', 'hours'),
    no = empty('s5', 'Tests', 'Test times', R);
  if (no) return no;
  const ws = split(
      W,
      TESTS.map(([k]) => ev('waiting', 'hours', k))
    ),
    rs = split(
      R,
      TESTS.map(([k]) => ev('running', 'hours', k))
    );
  [
    ['c-wait', 'Waiting in the queue', W, ws],
    ['c-run', 'Running', R, rs]
  ].forEach(([id, title, tot, x]) => chart(id, {title, unit: 'hours', tot, parts: TESTS.map(([k, l], i) => ({name: l, c: COL[k], e: x[i]}))}));
  const tr = (l, id, w, r, cls = '') => {
    const a = evChg(w, 'less'),
      b = evChg(r);
    return row(
      l,
      html`<span class="pair"><span class="cell" data-l="Waiting">${sumNum(id + '-w', w, 'Waiting in the queue, ' + l, HW)}</span>${a}</span><span class="pair"><span class="cell" data-l="Running">${sumNum(id + '-r', r, 'Running, ' + l, HR)}</span>${b}</span>`,
      {cls: 't ' + cls, info: id, vs: vsOf([a, b], ['Waiting', 'Running']), it: l === 'Other checks' ? l : l + ' tests'}
    );
  };
  const g = D.numbers.numbers.green,
    first = g.first == null ? null : dnum(g.first),
    G = pct(
      'green',
      g,
      first,
      'Green the first time',
      'First runs only. Repeated runs and tests with a mistake planted on purpose are not counted here.',
      ['green'],
      'first runs were green'
    );
  const h = [
    html`<div class="row t head"><div class="name"></div><span class="pair"><span class="cell"><span>Waiting <br>in the queue</span>${ib('ts-w', 'Waiting in the queue')}</span><span></span></span><span class="pair"><span class="cell">Running${ib('ts-r', 'Running')}</span><span></span></span></div>${ex('ts-w')}${ex('ts-r')}`,
    TESTS.map(([k, l], i) => tr(l, 'ts-' + k, ws[i], rs[i])),
    tr('Together', 'ts-all', W, R, 'tot'),
    html`<div class="apart">${row('Green the first time', [cell(G.num), G.chg()], {info: 'green'})}${line('Runs that had to be repeated', 'rep', ev('repeats', 'count'), {judge: 'less', how: 'Runs started again because the one before was not green.'})}</div>`,
    left(R),
    left(ev('repeats', 'count'))
  ];
  return sec(
    's5',
    'Tests',
    [
      {lab: 'waiting', num: sumNum('h-wait', W, 'Tests, waiting in the queue', HW), chg: evChg(W, 'less', 1)},
      {lab: 'running', num: sumNum('h-run', R, 'Tests, running', HR), chg: evChg(R, null, 1)}
    ],
    h,
    {first: R.first, cls: 'ts', ch: 'c-wait', cap: 'Only the waiting in the queue', figs: figs('c-wait', 'c-run')}
  );
}

/* ---- blocked time ---- */
const personName = p => p || 'Person not known';
function sBlocked() {
  const HA = 'From the question until the answer, day and night.',
    HW = p => `Only the part of the waiting that falls into ${p ? p + "'s" : 'their'} working hours.`,
    A = ev('blocked', 'hours'),
    no = empty('s6', 'Blocked time', 'Questions', A);
  if (no) return no;
  const W = ev('blocked_working', 'hours'),
    people = ordered('blocked', D.start.people),
    as = split(
      A,
      people.map(p => ev('blocked', 'hours', p))
    ),
    ws = split(
      W,
      people.map(p => ev('blocked_working', 'hours', p))
    );
  chart('c-bl', {
    title: 'Blocked time by person, all hours',
    unit: 'hours',
    tot: A,
    parts: people.map((p, i) => ({name: personName(p), c: inLine(D.start.people, p), e: as[i]}))
  });
  people.forEach(
    (p, i) =>
      (CI['bl-' + i] = [
        `How long agents waited for an answer from ${personName(p)}, from the question to the answer.`,
        FIXED['bl-all'][1],
        'Questions to other people, and waiting for another agent.',
        FIXED['bl-all'][3]
      ])
  );
  const r3 = (l, id, w, a, cls = '') =>
    row(
      l,
      [
        html`<span class="parts"><span class="cell" data-l="In working hours">${sumNum(id + '-w', w, 'Blocked time, ' + l + ', working hours', HW(cls ? '' : l))}</span></span>`,
        cell(sumNum(id, a, 'Blocked time, ' + l, HA)),
        evChg(a, 'less')
      ],
      {cls, info: id}
    );
  const op = D.numbers.numbers.oldest,
    lb = 'The oldest question still open' + (isLast() ? '' : ' on ' + fD(V.b));
  const old = !op
    ? row(lb, [cell(NR), X0], {info: 'oldest'})
    : !op.length
      ? row(lb, [html`<span class="val off">none open</span>`, X0], {info: 'oldest'})
      : row(
          html`${lb}<span class="oldq">${personName(op[0].person)}, asked ${fD(dnum(op[0].day))}</span>`,
          [cell(num('oldest', fDur(op[0].seconds / 3600), {type: 'oldest', items: op, title: lb})), X0],
          {info: 'oldest', it: lb}
        );
  const h = [
    html`<div class="row head"><div class="name"></div><span class="parts"><span class="cell"><span>Only their <br>working hours</span>${ib('bl-w', 'Only their working hours')}</span></span><span class="cell" style="grid-column:4">All hours${ib('bl-a', 'All hours')}</span></div>${ex('bl-w')}${ex('bl-a')}`,
    people.map((p, i) => r3(personName(p), 'bl-' + i, ws[i], as[i])),
    r3('Together', 'bl-all', W, A, 'tot'),
    html`<p class="note">Added up over all tickets.</p>`,
    left(W),
    html`<div class="apart">${old}${line('Waiting for another agent', 'agw', ev('agents_wait', 'hours'), {judge: 'less', how: 'Not part of the blocked time above, which counts people only.'})}</div>`
  ];
  return sec('s6', 'Blocked time', [{num: sumNum('h-bl', A, 'Blocked time, all hours', HA), chg: evChg(A, 'less', 1)}], h, {
    first: A.first,
    last: A.last,
    cls: 'bl',
    ch: 'c-bl',
    figs: figs('c-bl')
  });
}

/* ---- quality ---- */
function sQuality() {
  const q = D.numbers.numbers.accepted,
    first = q.first == null ? null : dnum(q.first),
    nr = !q.all,
    WHAT = 'Accepted means the first review said yes. Counted on the day of the yes.',
    HB = 'Counted on the day the bug was reported.';
  const P = (id, w, t) => pct(id, q[w], first, t, WHAT, ['accepted', w === 'all' ? null : w], 'were accepted the first time'),
    pr = (l, o, x, info) => row(l, [cell(o.num), o.chg()], {info, ...x}),
    h = [];
  if (!nr) {
    h.push(
      pr(
        'Accepted the first time',
        P('q-all', 'all', 'Plans and code accepted the first time'),
        {
          id: 'k-acc',
          kids: [
            pr('Plans', P('q-plan', 'plan', 'Plans accepted the first time'), {it: 'Plans accepted the first time'}, 'q-plan'),
            pr('Code', P('q-code', 'code', 'Code accepted the first time'), {it: 'Code accepted the first time'}, 'q-code')
          ]
        },
        'q-all'
      )
    );
    const rd = (id, w, t) => {
      const x = q[w],
        b = x.before;
      if (!x.of) return {num: html`<span class="off">none in these dates</span>`, chg: () => X0};
      const cc = top => chg(x.rounds / x.of, b && b.of ? b.rounds / b.of : null, {unit: 'rounds', judge: 'less', cmp: !!b, why: why({first}), top});
      return {
        num: num(id, (x.rounds / x.of).toFixed(1), {
          type: 'rounds',
          ask: ['accepted', w === 'all' ? null : w],
          sum: x.rounds,
          cnt: x.of,
          title: t,
          how: 'One round means yes at the first review.',
          cg: () => cc(1)
        }),
        chg: cc
      };
    };
    h.push(
      pr(
        'Rounds until the yes, on average',
        rd('q-r', 'all', 'Rounds until the yes'),
        {
          id: 'k-rnd',
          kids: [
            pr('Plans', rd('q-rp', 'plan', 'Rounds until the yes, plans'), {it: 'Rounds until the yes, plans'}, 'q-rp'),
            pr('Code', rd('q-rc', 'code', 'Rounds until the yes, code'), {it: 'Rounds until the yes, code'}, 'q-rc')
          ]
        },
        'q-r'
      )
    );
  }
  const M = ev('mistakes', 'count'),
    mk = [
      ['expert', 'By the expert'],
      ['attack', 'By the attack'],
      ['tests', 'By tests']
    ],
    ms = split(
      M,
      mk.map(([b]) => ev('mistakes', 'count', b))
    );
  /* a "no" without a number means at least one mistake, so "more" or "fewer" would say something false */
  const lack = {expert: 'reviews without a number', attack: 'attacks without a number'},
    lacks = [...M.left.map(x => x.why), ...D.numbers.numbers.mistakes.left_out_before];
  mk.forEach(([b], i) => {
    if (lacks.includes(lack[b]))
      [M, ms[i]].forEach(e => {
        if (e.cmp) {
          e.cmp = false;
          e.why = NM;
        }
      });
  });
  chart('c-mis', {
    title: 'Mistakes found before the merge',
    unit: 'count',
    word: 'mistakes',
    tot: M,
    parts: mk.map(([b, l], i) => ({name: l, c: COL[b], e: ms[i]})).filter(p => !p.e.nr)
  });
  if (!M.nr)
    h.push(
      line(html`Mistakes found before the merge${gaps(mk.map(([, l], i) => ({name: low(l), first: ms[i].first})))}`, 'mis', M, {
        title: 'Mistakes found before the merge',
        how: 'Counted on the day they were found.',
        row: {
          id: 'k-mis',
          kids: mk.map(([b, l], i) =>
            line(begun(l, ms[i].first), 'mis-' + b, ms[i], {
              title: 'Mistakes found before the merge, ' + l.toLowerCase(),
              how: b === 'tests' ? 'Counted on the day of the red run.' : 'Counted on the day they were found.'
            })
          )
        }
      }),
      ...left(M)
    );
  /* a bug ticket by a tester or a user counts. Without a finder nobody can say, so those stand under it, and then "more" or "fewer" would say something false */
  const AF = ev('found_after', 'count'),
    un = AF.left.reduce((s, x) => s + x.count, 0),
    as = split(
      AF,
      ['tester', 'user'].map(b => ev('found_after', 'count', b))
    );
  if (un || D.numbers.numbers.found_after.left_out_before.length)
    [AF, ...as].forEach(e => {
      if (e.cmp) {
        e.cmp = false;
        e.why = NF;
      }
    });
  chart('c-aft', {
    title: 'Bugs found after the merge',
    unit: 'count',
    word: 'bugs',
    tot: AF,
    parts: ['tester', 'user'].map((b, i) => ({name: FOUND[b], c: COL[b], e: as[i]}))
  });
  h.push(
    line('Bugs found after the merge', 'aft', AF, {
      judge: 'less',
      how: HB,
      row: AF.nr
        ? {}
        : {
            id: 'k-aft',
            kids: ['tester', 'user'].map((b, i) =>
              line(FOUND[b], 'aft-' + b, as[i], {title: 'Bugs found after the merge, ' + FOUND[b].toLowerCase(), judge: 'less', how: HB})
            )
          }
    })
  );
  if (un) h.push(html`<p class="note un">${un} ${AF.nr ? '' : 'more '}${plural(un, "bug doesn't say who found it", "bugs don't say who found them")}.</p>`);
  const f = figs('c-mis', 'c-aft');
  if (nr) return sec('s7', 'Quality', [HNR], [h, NOTE('Reviews and mistakes found before the merge', first)], {figs: f});
  const H = P('h-q', 'all', 'Plans and code accepted the first time');
  return sec('s7', 'Quality', [{lab: 'accepted the first time', num: H.num, chg: H.chg(1)}], h, {
    first,
    ch: 'c-mis',
    cap: 'Mistakes found before the merge',
    figs: f
  });
}

/* ---- accounts ---- */
function sAccounts() {
  const how = 'An agent moves to another account when its own is used up.',
    all = ev('switches', 'count'),
    st = ev('standstill', 'hours'),
    no = empty('s8', 'Accounts', 'Account switches', all);
  if (no) return no;
  const agents = [...AGENTS.filter(a => !V.agents.size || V.agents.has(a)), ...partsOf('switches').filter(a => !AGENTS.includes(a))],
    ks = split(
      all,
      agents.map(a => ev('switches', 'count', a))
    );
  chart('c-sw', {
    title: 'Account switches by agent',
    unit: 'count',
    word: 'switches',
    tot: all,
    parts: agents.map((a, i) => ({name: agentName(a), c: inLine(AGENTS, a), e: ks[i]}))
  });
  agents.forEach(
    a =>
      (CI['sw-' + a] = [
        `How often ${agentName(a)} moved to another account, used up or in time.`,
        'The day of the switch.',
        'The other agents. The version and ticket filters change nothing here.',
        FIXED.sw[3]
      ])
  );
  /* every agent's log begins on another day: what comes before is not recorded, never 0 */
  const gap = st.nr ? NONE : gaps(D.numbers.numbers.standstill.parts.map(p => ({name: agentName(p.name), first: p.first == null ? null : dnum(p.first)})));
  if (!st.cmp) st.why = 'some logs begin later than ' + fD(CX.pre.a);
  const h = [
    line('Account switches', 'sw', all, {
      judge: 'less',
      how,
      row: {id: 'k-sw', kids: agents.map((a, i) => line(agentName(a), 'sw-' + a, ks[i], {title: 'Account switches, ' + agentName(a), judge: 'less', how}))}
    }),
    line(html`Time standing still because an account was used up${gap}`, 'stl', st, {
      title: 'Time standing still',
      judge: 'less',
      how: 'From the moment an account was used up until the agent worked again.'
    })
  ];
  if (V.versions.size || V.tickets.size)
    h.push(html`<p class="note">A switch belongs to an agent, not to a ticket, so the version and ticket filters change nothing here.</p>`);
  return sec('s8', 'Accounts', [{lab: 'switches', num: sumNum('h-sw', all, 'Account switches', how), chg: evChg(all, 'less', 1)}], h, {
    first: all.first,
    last: all.last,
    ch: 'c-sw',
    figs: figs('c-sw')
  });
}

/* ---- the machines ---- */
const MT = [
    ['Processor', '--m1'],
    ['Memory', '--m2'],
    ['Storage', '--m3']
  ],
  MH = 200;
let MACH = [],
  M0 = 0,
  MP = 1 / 12; /* the machines; the real hour of the first look, and the hours from one point to the next */
const mTm = i => M0 + i * MP,
  gib = b => Math.round(b / 2 ** 30),
  tera = b => +(b / 1e12).toFixed(b < 1e12 ? 2 : 1);
const mAbs = (m, k, v) =>
  k === 0
    ? `${Math.round(v * m.cores)} of ${m.cores} threads`
    : k === 1
      ? `${gib(v * m.memory)} of ${gib(m.memory)} GB`
      : `${((v * m.storage) / 1e12).toFixed(2)} of ${tera(m.storage)} TB`;
/* the lines break where nothing was measured for more than 10 minutes. One missing look between two others is not such a gap */
function tookMachines(x) {
  M0 = real(x.from);
  MP = x.every / 60;
  MACH = x.machines.map(m => {
    const n = Math.max(...m.looks.map(l => l.length)),
      has = i => m.looks.some(l => l[i] != null),
      runs = [],
      gaps = [],
      near = x.every <= 5 ? 2 : 1;
    for (let i = 0; i < n; i++)
      if (has(i)) {
        const l = runs[runs.length - 1];
        if (l && i - l[1] <= near) l[1] = i;
        else runs.push([i, i]);
      }
    const end = (real(x.to) - M0) / MP;
    runs.forEach((r, k) => gaps.push([k ? mTm(runs[k - 1][1]) : M0, mTm(r[0])]));
    if (end - runs[runs.length - 1][1] > 3) gaps.push([mTm(runs[runs.length - 1][1]), mTm(end)]);
    const what = [m.cores && m.cores + ' processor threads', m.memory && gib(m.memory) + ' GB memory', m.storage && tera(m.storage) + ' TB storage']
      .filter(Boolean)
      .join(', ');
    return {...m, n, runs, gaps: gaps.filter(g => g[1] - g[0] > Math.max(MP, 1 / 6) + 1e-6), what};
  });
}
/* one point stands for st looks, on full clock times, and shows the highest of them. A stretch without a break is a line of its own */
function mPts(m, a, b, st) {
  const o = [],
    i0 = Math.max(0, Math.ceil((a - M0) / MP - st - 1e-6)),
    i1 = Math.min(m.n - 1, Math.ceil((b - M0) / MP + st - 1e-6) - 1);
  for (const [r0, r1] of m.runs) {
    const x = Math.max(r0, i0),
      y = Math.min(r1, i1);
    if (x > y) continue;
    const p = [];
    for (let i = x; i <= y;) {
      const q = mOne(m, i, st, r0, r1);
      p.push(q);
      i = (Math.floor(i / st) + 1) * st;
    }
    o.push(p);
  }
  return o;
}
function mOne(m, i, st, r0, r1) {
  const k = Math.floor(i / st),
    a = Math.max(r0, k * st),
    b = Math.min(r1, (k + 1) * st - 1),
    v = [null, null, null];
  let n = 0;
  for (let q = a; q <= b; q++) {
    n += m.counts ? m.counts[q] : m.looks.some(l => l[q] != null) ? 1 : 0;
    for (let j = 0; j < 3; j++) {
      const x = m.looks[j][q];
      if (x != null && (v[j] == null || x > v[j])) v[j] = x;
    }
  }
  return {a, b, n, v, t: st === 1 ? mTm(a) : Math.max(mTm(r0), Math.min(mTm(r1), mTm((k + 0.5) * st))), from: mTm(k * st), to: mTm((k + 1) * st)};
}
const mStep = (w, W) => [1, 2, 3, 6, 12, 24, 36, 72, 144, 288].find(s => w / MP / s <= Math.min(400, Math.max(60, W / 2))) || 288;
const mPath = (P, k, X, Y) =>
  P.map(p => {
    let d = '',
      on = false;
    for (const q of p) {
      if (q.v[k] == null) {
        on = false;
        continue;
      }
      d += (on ? 'L' : 'M') + X(q.t) + ' ' + Y(q.v[k]) + (on ? '' : 'h.1');
      on = true;
    }
    return d;
  }).join('');
function machZoom(lo, hi) {
  const o = Z.mach,
    same = o && o.lo === lo && o.hi === hi;
  Z.mach = {
    lo,
    hi,
    a: same ? o.a : lo,
    b: same ? o.b : hi,
    first() {
      return Math.min(this.b - 1e-3, Math.max(...MACH.map(m => mTm(m.runs[m.runs.length - 1][1]))));
    },
    paint() {
      const z = this;
      $$('.mc').forEach(el => {
        const W = el.clientWidth;
        if (!W) return;
        const m = MACH[+el.dataset.m],
          px = W / (z.b - z.a),
          st = (z.st = mStep(z.b - z.a, W)),
          P = mPts(m, z.a, z.b, st),
          x = t => ((t - z.a) * px).toFixed(1),
          y = v => (MH - 1 - v * (MH - 2)).toFixed(1);
        put(
          $('.mgap', el),
          html`${m.gaps.map(([a, b]) => {
            const l = Math.max(0, (a - z.a) * px),
              r = Math.min(W, (b - z.a) * px);
            return b <= z.a || a >= z.b || r - l < 1.5
              ? NONE
              : html`<span class="gp5" style="left:${l.toFixed(1)}px;width:${(r - l).toFixed(1)}px">${r - l > 88 ? html`<span>not recorded</span>` : NONE}</span>`;
          })}`
        );
        const s = $('svg', el);
        s.setAttribute('viewBox', `0 0 ${W} ${MH}`);
        put(s, html`${[2, 1, 0].map(k => html`<path style="stroke:var(${MT[k][1]})" d="${mPath(P, k, x, y)}"/>`)}`);
        put($('.zx', el.parentNode.parentNode), zaxis(z.a, z.b, W));
      });
    },
    /* what stands at a moment: a point, or a gap */
    at(m, t) {
      const st = this.st || 1;
      for (const [a, b] of m.gaps) if (t > a + MP / 2 && t < b - MP / 2) return {gap: [a, b]};
      let i = Math.max(0, Math.min(m.n - 1, st === 1 ? Math.round((t - M0) / MP) : Math.floor((t - M0) / MP + 1e-6))),
        r = m.runs.find(r => i >= r[0] && i <= r[1]);
      if (!r) {
        r = m.runs.reduce((o, r) => (Math.min(Math.abs(r[0] - i), Math.abs(r[1] - i)) < Math.min(Math.abs(o[0] - i), Math.abs(o[1] - i)) ? r : o));
        i = Math.abs(r[0] - i) < Math.abs(r[1] - i) ? r[0] : r[1];
      }
      if (st === 1 && m.looks.every(l => l[i] == null)) i--;
      return mOne(m, i, st, r[0], r[1]);
    },
    tip(el, t) {
      const m = MACH[+el.dataset.m],
        q = this.at(m, t);
      if (q.gap) {
        const w = fWhen(wh(Math.max(q.gap[0], this.lo)), wh(q.gap[1]));
        return {range: q.gap, html: html`<p>Not recorded</p><div class="t0">${w}</div>`, say: `${m.name}: not recorded, ${w}`};
      }
      const w = q.n < 2 && this.st === 1 ? `${fD(day(wh(q.t) + 1e-6))}, ${fC(wh(q.t))}` : fWhen(wh(q.from), wh(Math.min(q.to, this.hi))),
        R = MT.map(([l, c], k) => [l, c, q.v[k] == null ? 'not recorded' : `${Math.round(q.v[k] * 100)}%`, q.v[k] == null ? '' : ` (${mAbs(m, k, q.v[k])})`]);
      return {
        at: Math.max(this.a, Math.min(this.b, q.t)),
        html: html`<p>${w}</p><table>${R.map(([l, c, p, a]) => html`<tr><td><i style="background:var(${c})"></i>${l}</td><td><b>${p}</b>${a}</td></tr>`)}</table>${q.n > 1 ? html`<div class="t0">The highest of ${q.n} measurements</div>` : NONE}`,
        say: `${m.name}, ${w}: ${R.map(([l, , p, a]) => `${l} ${p}${a}`).join('. ')}`
      };
    },
    step(d, t, el) {
      const st = (this.st || 1) * MP,
        q = this.at(MACH[+el.dataset.m], t);
      if (q.gap) return d > 0 ? q.gap[1] + 1e-3 : q.gap[0] - 1e-3;
      return (this.st === 1 ? q.t : q.from + st / 2) + d * st;
    }
  };
}
function sMach() {
  const x = D.machines,
    first = x.first ? dayOf(x.first) : null,
    n5 = 'Agents, versions and tickets change nothing here: a machine works for all of them.',
    how = 'How busy the machines are: processor, memory and storage, measured every 5 minutes.';
  CI.s9 = [
    [
      'What it measures',
      'How busy the processor is, how much memory is in use, and how full the storage is, for every machine. Each is a part of 100%, what the machine has.'
    ],
    ['How often', `Every ${x.looked_every || 5} minutes. The processor is the average over those minutes. Memory and storage are the value at that moment.`],
    ['For which days', 'The chosen days. ' + n5],
    ['What a gap means', 'The machine or the recorder was off. Such a time is never shown as 0.'],
    ['The number above', 'The fullest storage of all machines in the chosen days, at its highest moment.'],
    ['Recorded since', x.first ? `${stamp(x.first)}, when the recorder began to run.` : 'Not recorded yet.']
  ];
  const full = MACH.filter(m => m.fullest).sort((a, b) => b.fullest.value - a.fullest.value),
    top1 = full[0];
  if (!top1) {
    delete Z.mach;
    CI.s9 = [how, 'The chosen days.', 'The days before the recording. Nobody wrote them down.', x.first ? stamp(x.first) + '.' : 'Not recorded yet.'];
    return sec('s9', 'Machines', [HNR], NOTE('The machines', first));
  }
  const lo = M0,
    hi = real(x.to);
  machZoom(lo, hi);
  const pr = full.filter(m => m.before != null).map(m => m.before),
    v = top1.fullest.value * 100;
  const G = top =>
    chg(v, pr.length ? Math.max(...pr) * 100 : null, {
      unit: 'points',
      judge: 'less',
      cmp: pr.length > 0,
      why: why({first}),
      top,
      now: Math.round(v) + '%, ' + top1.name
    });
  const st = mStep(hi - lo, 240),
    px = 240 / (hi - lo),
    sm = html`<div class="spk"><div class="sm"><svg viewBox="0 0 240 56" preserveAspectRatio="none" aria-hidden="true"><path class="ln" d="${mPath(
      mPts(MACH[0], lo, hi, st),
      1,
      t => Math.max(0, Math.min(240, (t - lo) * px)).toFixed(1),
      v => (55 - v * 54).toFixed(1)
    )}"/></svg></div><span class="cap">Memory of ${MACH[0].name}</span></div>`;
  const body = MACH.map((m, i) => {
    CI['m-' + i] = [
      ['What the height shows', 'How much is in use, from 0 to 100%. ' + m.what + '.'],
      [
        'What the colors are',
        'Blue is the processor, purple the memory, yellow-brown the storage. The words under the chart show the last measurement of the chosen days.'
      ],
      [
        'What one point stands for',
        `Zoomed in, one measurement: 5 minutes. Zoomed out, a point stands for several measurements and shows the highest of them, for each line by itself.${x.every > 5 ? ` With so many days, a point is never less than ${fMin(x.every)}.` : ''}`
      ],
      ["What isn't in it", 'The times when nothing was measured for more than 10 minutes. There the line stops.'],
      CI.s9[5]
    ];
    return html`<figure class="fig mach"><figcaption><span class="ft"><h3>${m.name}</h3>${ib('m-' + i, m.name)}</span><span>${m.what}</span></figcaption>${ex('m-' + i)}<div class="zh"><span class="zt" data-zt="mach"></span>${zb('mach')}</div>
<div class="mw"><div class="my" aria-hidden="true"><span>100%</span><span>50%</span><span>0</span></div><div class="zc mc" data-z="mach" data-m="${i}" tabindex="0" role="group" aria-label="${m.name}: processor, memory and storage over time. Plus and minus keys zoom, left and right arrow keys move."><i class="gl" style="bottom:100%"></i><i class="gl" style="bottom:50%"></i><div class="mgap"></div><svg preserveAspectRatio="none" aria-hidden="true"></svg><i class="zcu" hidden></i><i class="zmk" hidden></i></div></div><div class="zx mx" aria-hidden="true"></div>
<ul class="lg">${MT.map(([n, c], k) => html`<li><i style="background:var(${c})"></i>${n} <b>${m.last.values[k] == null ? 'not recorded' : Math.round(m.last.values[k] * 100) + '%'}</b></li>`)}<li>last measured ${stamp(m.last.at)}</li></ul></figure>`;
  });
  return sec(
    's9',
    'Machines',
    [
      {
        lab: 'highest storage, ' + top1.name,
        num: num('h-mach', Math.round(v) + '%', {
          type: 'mach',
          title: 'Highest storage',
          how: 'The highest moment of every machine in these days.',
          cg: () => G(1)
        }),
        chg: G(1)
      }
    ],
    [html`<p class="note n9">${n5}</p>`, body],
    {sm, smt: `The memory of ${MACH[0].name} over the chosen days, from 0 to 100%.`, first}
  );
}

/* ---------- 7. the pane: what is behind a number ---------- */
const codesOf = c => (c && c.length ? c : null);
/* the whole row of a ticket is a button that opens its details. Work on several tickets has a button for each */
function li(r, right, o = {}) {
  const c = codesOf(r.codes),
    one = c && c.length === 1 && TBY[c[0]],
    who = r.agent === undefined ? NONE : html`<span>${agentName(r.agent)}</span>`;
  const nm = !c
    ? html`<span class="nm">${o.name || 'No ticket'}</span>`
    : c.length === 1
      ? html`<span class="nm"><span>${c[0]}</span>${TBY[c[0]]?.name}</span>`
      : html`<span class="nm">${c.map(x => (TBY[x] ? html`<button type="button" data-tk="${x}" data-r="${right}">${x} ${TBY[x].name}</button>` : html`<span>${x}</span>`))}</span>`;
  const b = html`${nm}<span class="v">${right}</span>${o.q ? html`<span class="q">${o.q}</span>` : NONE}<span class="m">${who}${r.day ? html`<span>${fD(dnum(r.day))}</span>` : NONE}${o.note ? html`<span>${o.note}</span>` : NONE}</span>`;
  return html`<li class="it${o.mark ? ' mark' : ''}">${one ? html`<button type="button" class="g" data-tk="${c[0]}" data-r="${right}">${b}${CHEV}</button>` : html`<div class="g">${b}</div>`}${o.link ? html`<a class="lk" href="${o.link}" target="_blank" rel="noopener noreferrer">Open in Slack</a>` : NONE}</li>`;
}
const li2 = (a, b, m) =>
  html`<li class="it"><div class="g"><span class="nm">${a}</span><span class="v">${b}</span>${m ? html`<span class="m"><span>${m}</span></span>` : NONE}</div></li>`;
const QUESTIONS = ['blocked', 'blocked_working', 'agents_wait'],
  RUNNING = ['waiting', 'running', 'repeats'],
  askedWhom = q => (q.asked_agent ? agentName(q.asked_agent) : personName(q.person)) + ' was asked';
/* r: what REG holds; x: the server's rows, for the numbers that ask for them. Gives [the sentence above the list, the list] */
function panelBody(r, x) {
  const T = r.type,
    e = r.e;
  if (T === 'sum') {
    const rows = [...x.with_ticket, ...x.without_ticket],
      f = e.unit === 'hours' ? 60 : 1,
      pq = U[e.unit].pq(e.q),
      n = Math.round(e.raw / pq);
    if (!rows.length) return ['', html`<li class="none">Nothing in these dates.</li>`];
    /* the rows that weren't sent keep their share, so the shown ones still add up with them */
    const vals = rows.map(i => i.value / f),
      rest = Math.max(0, e.raw - vals.reduce((a, b) => a + b, 0)),
      a = alloc([...vals, rest], n),
      say = k => (k === 0 ? (e.unit === 'hours' ? 'under 1 min' : e.unit === 'tokens' ? 'under ' + U.tokens.f(1, pq) : '0') : U[e.unit].f(k, pq)),
      tail = x.more ? html`<li class="none">and ${th(x.more)} more</li>` : NONE;
    if (e.name === 'switches')
      return [
        `${rows.length} ${plural(rows.length, 'switch', 'switches')}`,
        html`${[...rows].sort((a, b) => (a.at < b.at ? 1 : -1)).map(i => li2(agentName(i.agent), fD(dayOf(i.at)), `${fC(wall(i.at))}, ${i.stood_still ? 'stood still for ' + fMin(i.stood_still / 60) : i.stood_still === null ? 'standing still not recorded' : 'went on at once'}`))}${tail}`
      ];
    if (e.name === 'standstill')
      return [
        `${rows.length} ${plural(rows.length, 'time')} ${plural(rows.length, 'adds', 'add')} up to ${say(n)}`,
        html`${rows.map((i, k) => li2(agentName(i.agent), say(a[k]), stamp(i.at) + (i.went_on ? '' : ', not over yet')))}${tail}`
      ];
    if (QUESTIONS.includes(e.name))
      return [
        `${rows.length} ${plural(rows.length, 'question')} ${plural(rows.length, 'adds', 'add')} up to ${say(n)}`,
        html`${rows.map((i, k) => li({...i, day: null}, say(a[k]), {q: `${askedWhom(i)}, ${stamp(i.asked)}`, link: i.link, note: codesOf(i.codes) ? null : i.why}))}${tail}`
      ];
    const tk = new Set(x.with_ticket.flatMap(i => i.codes)).size,
      runs = RUNNING.includes(e.name) ? x.without_ticket.reduce((s, i) => s + (e.name === 'repeats' ? i.value : i.count), 0) : 0,
      no = !x.without_ticket.length ? '' : runs ? `${th(runs)} ${plural(runs, 'run')} without a ticket` : 'work without a ticket';
    const w = [tk ? `${th(tk)} ${plural(tk, 'ticket')}` : '', no].filter(Boolean).join(' and '),
      each = e.unit === 'count' && rows.every(i => i.value === 1);
    return [
      x.more ? '' : each ? w : `${w} ${plural((tk && no) || tk > 1 || runs > 1 ? 2 : 1, 'adds', 'add')} up to ${say(n)}`,
      html`${rows.map((i, k) => (codesOf(i.codes) ? li(i, say(a[k])) : li({...i, day: null}, say(a[k]), {note: [runs && `${th(e.name === 'repeats' ? i.value : i.count)} ${plural(e.name === 'repeats' ? i.value : i.count, 'run')}`, i.why].filter(Boolean).join(', ')})))}${tail}`
    ];
  }
  const tickets = (l, right, o = () => ({})) =>
    html`${l.map((i, k) => li({codes: [i.code], agent: TBY[i.code]?.agent, day: i.done || i.day}, right(i), o(i, k)))}`;
  if (T === 'codes')
    return [
      `${r.codes.length} ${plural(r.codes.length, 'ticket')}`,
      tickets(
        r.codes.map(code => ({code})),
        () => ''
      )
    ];
  if (T === 'open')
    return [
      `${r.items.length} ${plural(r.items.length, 'ticket')}`,
      r.items.length
        ? tickets(
            r.items,
            i => (i.seconds == null ? i.days + ' d' : fDur(i.seconds / 3600)),
            () => ({note: 'open since then'})
          )
        : html`<li class="none">Nothing in these dates.</li>`
    ];
  if (T === 'rel')
    return [
      `${r.items.length} ${plural(r.items.length, 'release')}`,
      html`${r.items.map(i => li2(i.name, fD(dnum(i.day)), `${label(i.version || '')}, ${i.codes.length} ${plural(i.codes.length, 'ticket')}`))}`
    ];
  if (T === 'avg') {
    const it = [...r.items].sort((a, b) => b.v - a.v),
      q = U.tokens.q(r.raw),
      pq = U.tokens.pq(q),
      n = Math.round(r.raw / q),
      a = alloc(
        it.map(i => i.v),
        Math.round(r.raw / pq)
      );
    return [
      `${U.tokens.f(n, q)} in ${r.cnt} ${plural(r.cnt, 'task')} make ${r.text} each`,
      html`${it.map((i, k) => li({codes: [i.code], agent: TBY[i.code]?.agent}, a[k] ? U.tokens.f(a[k], pq) : 'under ' + U.tokens.f(1, pq)))}`
    ];
  }
  if (T === 'rounds' || (T === 'pct' && r.ask[0] === 'accepted')) {
    const rows = [...x.with_ticket, ...x.without_ticket],
      o = i => ({note: i.what === 'plan' ? 'Plan' : 'Code'}),
      rd = i => i.value + ' ' + plural(i.value, 'round'),
      it = rows.sort((a, b) => (T === 'rounds' ? b.value - a.value : a.value - b.value));
    return T === 'rounds'
      ? [`${r.sum} rounds in ${r.cnt} ${plural(r.cnt, 'review')} make ${r.text} each`, html`${it.map(i => li(i, rd(i), o(i)))}`]
      : [`${r.k} of ${r.n} ${r.unitword}`, html`${it.map(i => li(i, i.value === 1 ? 'first time' : rd(i).replace('round', 'round'), o(i)))}`];
  }
  if (T === 'pct')
    return [
      `${th(r.k)} of ${th(r.n)} ${r.unitword}`,
      html`${[...x.with_ticket, ...x.without_ticket].map(i => li(codesOf(i.codes) ? i : {...i, day: null}, `${th(i.good)} of ${th(i.value)} green`, {note: codesOf(i.codes) ? null : i.why}))}${x.more ? html`<li class="none">and ${th(x.more)} more</li>` : NONE}`
    ];
  if (T === 'mid' || T === 'max') {
    const it = [...r.items].reverse(),
      m = it.length - 1 - r.mark,
      v = r.items[r.mark].seconds,
      k = r.items.filter(i => i.seconds <= v).length;
    return [
      T === 'max'
        ? `The slowest of ${it.length} ${plural(it.length, 'ticket')}, slowest first`
        : `${k} of ${it.length} tickets took ${r.text} or less. The marked one is in the middle`,
      tickets(it, fT, (i, n) => ({mark: n === m}))
    ];
  }
  if (T === 'oldest')
    return [
      `${r.items.length} open ${plural(r.items.length, 'question')}, oldest first`,
      html`${r.items.map(i => li({...i, day: null}, fDur(i.seconds / 3600), {q: `${askedWhom(i)}, ${stamp(i.asked)}${i.last_seen ? ', last seen ' + stamp(i.last_seen) : ''}`, link: i.link}))}`
    ];
  if (T === 'agmax')
    return [
      `The busiest ${plural(x.busiest.length + x.more, 'hour')}: ${x.busiest.length + x.more} with ${x.most} ${plural(x.most, 'agent')} at the same time`,
      html`${x.busiest.map(h => li2(`${fD(day(wall(h)))}, ${fHr(wall(h))} to ${fHr(wh(real(h) + 1))}`, x.most + ' ' + plural(x.most, 'agent')))}${x.more ? html`<li class="none">and ${x.more} more hours</li>` : NONE}`
    ];
  if (T === 'agavg')
    return [
      `${fMin(x.minutes)} in which at least one agent worked`,
      html`${x.spread.map(([n, k]) => li2(`${n} ${plural(n, 'agent')} at the same time`, fMin(k)))}`
    ];
  if (T === 'mach')
    return [
      'Every machine at its fullest moment',
      html`${MACH.filter(m => m.fullest)
        .sort((a, b) => b.fullest.value - a.fullest.value)
        .map(m => li2(m.name, Math.round(m.fullest.value * 100) + '%', `${mAbs(m, 2, m.fullest.value)}, ${stamp(m.fullest.at)}`))}`
    ];
  if (T === 'vdays') {
    const v = r.ver,
      a = dnum(v.first),
      b = dnum(v.last);
    return [
      `From ${fD(a)} to ${v.done ? 'the last release on ' + fD(b) : 'today, still going'}`,
      html`${li2('First work', fD(a), 'day 1')}${v.releases.map(x => li2('Release ' + x.name, fD(dnum(x.day)), 'day ' + (dnum(x.day) - a + 1)))}${v.done ? NONE : li2('Today', fD(b), 'day ' + (b - a + 1))}`
    ];
  }
  return ['', NONE];
}
async function fillPanel() {
  const id = S.panel,
    r = REG[id];
  $('#pt').textContent = r.title;
  $('#pv').textContent = r.text;
  put($('#pi'), r.ik ? ib('p~' + r.ik, r.title) : NONE);
  put($('#px'), r.ik ? ex('p~' + r.ik) : NONE);
  const g = r.cg ? r.cg() : r.type === 'sum' ? evChg(r.e, r.e.judge, 1) : null;
  put($('#pg'), g || NONE);
  $('#pg').hidden = !g;
  $('#pd').textContent = fRange(V.a, V.b) + (only() ? '. Only ' + only() : '');
  $('#ph').textContent = r.how || '';
  $('#ph').hidden = !r.how;
  $('#pa').hidden = true;
  $('#plw').scrollTop = 0;
  $$('.n.cur').forEach(b => b.classList.remove('cur'));
  $(`[data-n="${quoted(id)}"]`)?.classList.add('cur');
  const what = r.ask || (r.type === 'sum' ? [r.e.name, r.e.part] : null);
  if (what && !r.rows) {
    put($('#pl'), html`<li class="none">Loading</li>`);
    try {
      r.rows = await ask('/behind', [['number', what[0]], ...(what[1] == null ? [] : [['part', what[1]]]), ...asked(V)]);
    } catch {
      if (S.panel === id && REG[id] === r)
        put($('#pl'), html`<li class="none">Couldn't load the list. <button type="button" class="txt" data-again="list">Retry</button></li>`);
      return;
    }
    if (S.panel !== id || REG[id] !== r) return;
  }
  const [adds, body] = panelBody(r, r.rows);
  $('#pa').textContent = adds;
  $('#pa').hidden = !adds;
  put($('#pl'), body);
}

/* ---- one ticket ---- */
let TK = null; /* {code, list: opened from a list in the pane, y: where that list was, ret: where the focus goes back to, right: its number there} */
let GOT = {}; /* the tickets that were fetched since the last loading */
/* THE ORDER in which a minute of a ticket counts, as the server has it (MINUTES in dashboard_numbers.py): name, color, group: t = a test runs, w = somebody works, y = the reason why nothing happens */
const HP = [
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
  ['Finished', '--q0']
];
const ORDER = HP.slice(0, 7),
  BLOCK = 6,
  IDLE = 7,
  NOREC = 8,
  POST = 11,
  quiet = p => p > NOREC,
  low = s => (/^e2e/.test(s) ? s : s[0].toLowerCase() + s.slice(1));
const wn = k => k.map((p, i) => (i ? low(HP[p][0]) : HP[p][0])).join(' and ');
const besides = x =>
  x.beside.map(
    ([g, m, k]) =>
      (g === 'tests'
        ? `${wn(k)} went on beside the tests`
        : g === 'work'
          ? `Tests ran beside the ${low(wn(k))}`
          : `${wn(k)} went on beside the ${low(HP[+g][0])}`) + ` for ${fMin(m)}`
  );
const hName = (H, p, w) => (p === BLOCK && w ? 'Blocked on ' + personName(H.people[w - 1]) : p === POST && !H.finished ? 'Still to come' : HP[p][0]);
const sw = p => (HP[p][1] === 'ha' ? html`<i class="ha"></i>` : html`<i style="background:var(${HP[p][1]})"></i>`),
  bg = p => (HP[p][1] === 'ha' ? '' : `background:var(${HP[p][1]})`);
const dayRows = (H, x) =>
  HP.flatMap((q, p) => (!x.sums[p] ? [] : p === BLOCK ? x.people.flatMap((m, k) => (m ? [[p, hName(H, p, k + 1), m]] : [])) : [[p, hName(H, p), x.sums[p]]]));
function histZoom(H, keep) {
  const days = H.days.map(x => ({...x, d: dnum(x.day), a: x.from / 60, b: x.to / 60, len: x.to - x.from})),
    segs = H.pieces.map(([p, w, a, b]) => ({p, w, a, b})),
    max = Math.max(1440, ...days.map(x => x.len)),
    lo = days[0].a,
    hi = days[days.length - 1].b,
    strip = z => z.b - z.a <= 48 && !zall(z);
  Z.hist = {
    lo,
    hi,
    a: lo,
    b: hi,
    first: () => Z.hist.a + 1e-3,
    paint() {
      const el = $('#hc');
      if (!el) return;
      const z = this,
        W = el.clientWidth || 380;
      z.wmax = Math.max(24, (W / 7) * 24);
      if (z.b - z.a > z.wmax) z.a = z.b - z.wmax;
      const px = W / (z.b - z.a),
        h = [];
      let ax = [];
      el.classList.toggle('st', strip(z));
      $('#hy').hidden = strip(z);
      if (strip(z)) {
        for (const s of segs) {
          const l = Math.max(0, (s.a / 60 - z.a) * px),
            r = Math.min(W, (s.b / 60 - z.a) * px);
          if (r > 0 && l < W)
            h.push(
              html`<i class="sgm ${HP[s.p][1] === 'ha' ? 'ha' : ''}" data-pt="${s.p}" style="left:${l.toFixed(2)}px;width:${Math.max(0.6, r - l - (r - l > 3 && r < W ? 1 : 0)).toFixed(2)}px;${bg(s.p)}"></i>`
            );
        }
        days.forEach(x => {
          if (x.a > z.a && x.a < z.b) h.push(html`<i class="dl" style="left:${((x.a - z.a) * px).toFixed(1)}px"></i>`);
        });
        ax = zaxis(z.a, z.b, W);
      } else {
        const sl = 24 * px,
          bw = Math.min(56, Math.max(6, sl - (sl > 14 ? 4 : sl > 8.5 ? 2 : 1))),
          k = Math.max(1, Math.ceil(46 / sl)),
          T = (1440 / max) * 100;
        put(
          $('#hy'),
          html`${[
            [T, '24 h'],
            [T / 2, '12 h'],
            [0, '0']
          ].map(([y, l]) => html`<span style="top:${100 - y}%">${l}</span>`)}`
        );
        h.push(html`<i class="gl" style="bottom:${T}%"></i><i class="gl" style="bottom:${T / 2}%"></i>`);
        days.forEach((x, i) => {
          const c = ((x.a + x.b) / 2 - z.a) * px;
          if (c < -bw / 2 || c > W + bw / 2) return;
          let y = 0;
          const q = [];
          x.sums.forEach((m, p) => {
            if (!m) return;
            const v = (m / max) * 100;
            q.push(
              html`<i class="${HP[p][1] === 'ha' ? 'ha' : ''}${v > 1.2 && y + v < (x.len / max) * 100 - 0.01 ? ' gp' : ''}" data-pt="${p}" style="bottom:${y.toFixed(3)}%;height:${v.toFixed(3)}%;${bg(p)}"></i>`
            );
            y += v;
          });
          h.push(html`<span class="by" style="left:${(c - bw / 2).toFixed(1)}px;width:${bw.toFixed(1)}px">${q}</span>`);
          if ((i % k === 0 && c >= 20 && c <= W - 20) || days.length === 1) ax.push(html`<span style="left:${c.toFixed(1)}px">${fD(x.d)}</span>`);
        });
      }
      put($('.hin', el), html`${h}`);
      put($('#hx'), html`${ax}`);
    },
    tip(el, t) {
      if (strip(this)) {
        const m = Math.floor(t * 60 + 1e-6),
          s = segs.find(s => m >= s.a && m < s.b) || segs[segs.length - 1],
          n = hName(H, s.p, s.w),
          w = fWhen(wh(s.a / 60), wh(s.b / 60)),
          l = fMin(s.b - s.a);
        return {range: [s.a / 60, s.b / 60], html: html`<p>${sw(s.p)}${n}</p><table><tr><td>${w}</td><td>${l}</td></tr></table>`, say: `${n}, ${w}, ${l}`};
      }
      const x = days.find(x => t < x.b) || days[days.length - 1],
        R = dayRows(H, x),
        tot = fMin(x.len) + (x.len === 1440 ? '' : ', the clocks changed'),
        more = besides(x);
      return {
        range: [x.a, x.b],
        html: html`<p>${fD(x.d)}</p><table>${R.map(([p, n, m]) => html`<tr><td>${sw(p)}${n}</td><td>${fMin(m)}</td></tr>`)}<tr class="tt"><td>Together</td><td>${tot}</td></tr></table>${more.map(s => html`<div class="t0">${s}</div>`)}`,
        say: `${fD(x.d)}: ${R.map(([, n, m]) => n + ' ' + fMin(m)).join(', ')}, together ${tot}. ${more.join('. ')}`
      };
    },
    step(d, t) {
      if (!strip(this)) {
        const i = days.findIndex(x => t < x.b),
          x = days[Math.max(0, Math.min(days.length - 1, (i < 0 ? days.length - 1 : i) + d))];
        return (x.a + x.b) / 2;
      }
      const m = Math.floor(t * 60 + 1e-6),
        i = segs.findIndex(s => m >= s.a && m < s.b),
        s = segs[Math.max(0, Math.min(segs.length - 1, i + d))];
      return (s.a + s.b) / 120;
    }
  };
  if (keep) {
    Z.hist.a = Math.max(lo, keep[0]);
    Z.hist.b = Math.min(hi, keep[1]);
  }
}
const kv = a => html`<dl class="kv">${a.filter(Boolean).map(([k, v, c]) => html`<div class="${c || ''}"><dt>${k}</dt><dd>${v}</dd></div>`)}</dl>`,
  sub = (v, s) => html`${v}<small>${s}</small>`;
const tb = (k, h, body) =>
  html`<section class="tb"><div class="th"><h3>${h}</h3>${k ? ib('tv-' + k, h) : NONE}</div>${k ? ex('tv-' + k) : NONE}${body}</section>`;
function tvInfo(t) {
  const RT = D.start.recorded_from ? stamp(D.start.recorded_from) : null,
    H = RT ? RT + '.' : 'Not recorded yet.',
    W = FIXED.tasks[3],
    E = D.start.recorded_from ? fD(dayOf(D.start.recorded_from)) : '',
    whole = since('steps') == null ? '' : ` The sections count whole days from ${fD(since('steps'))}, so the hours before it on ${E} are only here.`;
  CI['tv-when'] = [
    [
      'What it shows',
      `When ${t.bug ? 'the bug was reported' : 'somebody asked for the ticket'}, when the work began, when it was merged into the branch of its release, and when it was live. In between stands how long it took.`
    ],
    ["What isn't in it", 'Why it took that long. That is in the history below.'],
    ['Recorded since', W + ' Some of them have no times.']
  ];
  CI['tv-hist'] = [
    [
      'What it counts',
      `Every minute counts once: first what was happening in it, and only then why nothing was. It counts for the first of these that is true: ${ORDER.map(p => low(p[0])).join(', ')}, idle.`
    ],
    [
      'What the height shows',
      `One bar is one ${D.start.zone} day, and every day is 24 hours high, or 23 and 25 on the two days a year when the clocks change. Zoomed in, the days turn into a strip of real time.`
    ],
    [
      'What the colors are',
      "Building: an engineer, a tester or another agent was working in this ticket's folder. Reviewing: its technical expert or an attacker was working in it. Other checks: runs of attacks, tests on real phones, and all checks that are neither e2e nor unit tests. Idle: nobody worked in its folder, no test of it ran, and no question about it was open." +
        (t.finished ? '' : ' Still to come is the time since the numbers were last read.')
    ],
    [
      "What isn't in it",
      "What went on beside something else isn't added on top. Under Agentic time, Tests and Blocked time it is, so the numbers there can be larger. Test runs without a recorded end are left out."
    ],
    ['Recorded since', H]
  ];
  CI['tv-time'] = [
    ['What it counts', 'The minutes of the history, added up over all its days.'],
    [
      "What isn't in it",
      'Time that overlaps counts once. Under Agentic time, Tests and Blocked time every agent, every run and every question counts by itself, so two agents make twice the time there. The last line adds up only the agents, without the test runs that go on by themselves.' +
        whole
    ],
    ['Recorded since', H]
  ];
  CI['tv-rev'] = [
    [
      'What it counts',
      `How many reviews it took until the expert said yes, and the mistakes found before the merge. The expert is a second agent that didn't write it. ${HANDOVER}`
    ],
    ["What isn't in it", 'Bugs found after the merge. They have tickets of their own.'],
    ['Recorded since', H]
  ];
  CI['tv-size'] = [
    ['What it counts', 'All lines of the commits that name this ticket, and all tokens agents used on it.'],
    ['For which days', 'All days, also those outside of the chosen ones.'],
    ["What isn't in it", 'Lines that haven\'t reached "main" yet, and commits that don\'t name the ticket.'],
    ['Recorded since', `Lines: ${FIXED.s2[3].toLowerCase()} Tokens: ${H}${whole}`]
  ];
}
const kinds = o =>
  Object.entries(o)
    .sort((a, b) => b[1] - a[1])
    .map(([k, n]) => `${n} ${k ? k.replace(/-/g, ' ') : 'agent'}${n > 1 ? 's' : ''}`)
    .join(', ');
function ticketHtml(t) {
  const {bug, merged_at: M, live_at: L, started_at: B, history: H} = t,
    part = !!H && H.since_before,
    SI = `since ${D.start.recorded_from ? stamp(D.start.recorded_from) : ''}`,
    over = M || t.finished,
    before = (!B && over) || part;
  const st = L
    ? ['Live since ' + fD(dayOf(L)), 'l']
    : M
      ? ['Merged, not live yet', 'm']
      : t.finished
        ? [t.status, 'm']
        : B
          ? ['In work', 'w']
          : [t.status || 'Not started yet', 'n'];
  /* asked for */
  const ask1 = kv([
      [bug ? 'Reported by' : 'Asked for by', t.asked_by || NR],
      ['When', t.asked_at ? stamp(t.asked_at) : NR]
    ]),
    ask = [
      ask1,
      t.words
        ? html`<blockquote id="tq5"><p>${t.words}</p></blockquote><button type="button" class="txt" id="tmore" aria-expanded="false" hidden>more</button>`
        : kv([['In their words', NR]]),
      t.link ? html`<a class="lk" href="${t.link}" target="_blank" rel="noopener noreferrer">Open in Slack</a>` : kv([['Message in Slack', NR]])
    ];
  const later = over || part ? NR : NYT,
    who = kv([
      ['Worked on it', t.leads.length ? sub(and(t.leads), kinds(t.worked)) : B || over ? NR : NYT],
      ['Reviewed it', Object.keys(t.reviewed).length ? kinds(t.reviewed) : later],
      ['Tested it', t.tested_by ? sub(t.tested_by, 'a tester') : over ? NR : NYT]
    ]);
  /* when */
  const steps = [
      [bug ? 'Reported' : 'Asked', t.asked_at],
      ['Started', B, !B && over],
      ['Merged', M, !M && t.finished],
      ['Live', L, !L && t.released]
    ],
    LI = [];
  let pr = null;
  steps.forEach(([n, x, nr], i) => {
    if (i) LI.push(html`<li class="gap">${x && pr ? gapT(pr, x) : NONE}</li>`);
    LI.push(html`<li class="pt${x ? '' : ' no'}"><b>${n}</b><span>${x ? stamp(x) : nr ? NR : NYT}</span></li>`);
    pr = x || null;
  });
  const tot = [M && t.asked_at && ['From request to merged', spanT(t.asked_at, M)], L && t.asked_at && ['From request to live', spanT(t.asked_at, L)]].filter(
    Boolean
  );
  /* history and time */
  const N5 = ['Building, reviewing and running tests', ...ORDER.filter(p => p[2] === 'y').map(p => p[0]), 'Idle'];
  let hi, ti;
  if (!H) {
    hi = html`<p class="note5">${over ? 'Not recorded before ' + (D.start.recorded_from ? fD(dayOf(D.start.recorded_from)) : 'today') + '.' : 'No work on it is recorded.'}</p>`;
    ti = kv(N5.map(n => [n, over ? NR : NYT]));
  } else {
    const p = H.all.sums,
      w = ORDER.reduce((x, q, i) => (q[2] === 'y' ? x : x + p[i]), 0),
      all = p.reduce((x, m, i) => (quiet(i) ? x : x + m), 0),
      ppl = H.all.people.map((m, k) => (m ? `${personName(H.people[k])} ${fMin(m)}` : '')).filter(Boolean),
      z = m => (m ? fMin(m) : 'none'),
      hrs = t.hours_of_agents,
      asked = [...ppl, H.questions_since ? 'recorded since ' + stamp(H.questions_since) : ''].filter(Boolean).join(', '),
      blocked = !H.questions_recorded ? NR : asked ? sub(z(p[BLOCK]), asked) : z(p[BLOCK]);
    hi = html`<div class="zh"><span class="zt" data-zt="hist"></span>${zb('hist')}</div><div class="hw"><div id="hy" aria-hidden="true"></div><div class="zc hb" id="hc" data-z="hist" tabindex="0" role="group" aria-label="History of ${t.code}, one bar for each day. Plus and minus keys zoom, left and right arrow keys move."><div class="hin"></div><i class="zmk" hidden></i></div></div><div class="zx" id="hx" aria-hidden="true"></div>
<p class="lgh">Whole ticket</p><ul class="lg">${HP.map((q, i) => (p[i] ? html`<li>${sw(i)}${hName(H, i)}${quiet(i) ? NONE : html` <b>${fMin(p[i])}</b>`}</li>` : NONE))}</ul>${t.gone ? html`<p class="note5">${t.gone} test ${plural(t.gone, 'run has', 'runs have')} no recorded end, so ${plural(t.gone, "it isn't", "they aren't")} in this chart.</p>` : NONE}`;
    ti = kv([
      [N5[0], z(w)],
      ...ORDER.flatMap((q, i) => (q[2] === 'y' ? [[q[0], i === BLOCK ? blocked : z(p[i])]] : [])),
      ['Idle', z(p[IDLE])],
      p[NOREC] ? ['Not recorded', sub(fMin(p[NOREC]), 'before ' + SI.slice(6))] : null,
      [
        'Together',
        sub(fMin(all), `from ${part ? 'the day the work began' : 'the start'} until ${H.finished ? 'its end' : 'the numbers were last read'}`),
        'sumr'
      ],
      ['Hours of all agents, one by one', hrs ? (part ? sub(fMin(hrs / 60), SI) : fMin(hrs / 60)) : 'none']
    ]);
  }
  /* reviews and size */
  const rd = w => {
    const r = t.rounds[w];
    return r
      ? r === 1
        ? sub(1, 'yes at the first review')
        : sub(r, 'until the yes')
      : w === 'plan' && bug
        ? html`<span class="off">bugs have no plan</span>`
        : over || (part && w === 'plan')
          ? NR
          : NYT;
  };
  const f = t.found,
    n = f ? f.expert + f.attack + f.tests : 0,
    nn = f ? f.without_a_number : 0,
    tr = !!H && H.results_recorded,
    mb = f
      ? [
          ['expert', 'by the expert'],
          ['attack', 'by the attack'],
          ['tests', 'by tests']
        ]
          .filter(([k]) => f[k])
          .map(([k, l]) => f[k] + ' ' + l)
          .concat(
            nn ? `${nn} ${plural(nn, "review doesn't", "reviews don't")} say how many` : [],
            tr ? (H.results_since ? 'tests recorded since ' + stamp(H.results_since) : []) : 'tests not recorded'
          )
      : [],
    s = t.size,
    ln = v => (v == null ? (over ? NR : NYT) : th(v));
  const re = kv([
    ['Reviews of the plan', rd('plan')],
    ['Reviews of the code', rd('code')],
    ['Mistakes found before the merge', !f ? (over ? NR : NYT) : !n && (nn || !tr) ? NR : mb.length || part ? sub(n || 'none', [...mb, part ? SI : ''].filter(Boolean).join(', ')) : 'none']
  ]);
  const si = kv([
      ['New lines of code', ln(s.lines)],
      ['Lines in documents and plans', ln(s.documents)],
      ['Deleted lines', ln(s.deleted)],
      [
        'Tokens',
        s.new == null
          ? B || over
            ? NR
            : NYT
          : sub(as(s.new + s.read, 'tokens'), `${as(s.new, 'tokens')} new, ${as(s.read, 'tokens')} read again from the cache${s.lost_logs ? `, the logs of ${s.lost_logs} ${plural(s.lost_logs, 'step')} are gone` : ''}${part ? ', ' + SI : ''}`)
      ]
    ]),
    only1 = V.tickets.size === 1 && V.tickets.has(t.code);
  return html`<div class="ph tkh"><div class="l1">${TK.list ? html`<button type="button" class="close bk" id="bk">${BACK}Back to the list</button>` : html`<span></span>`}<button type="button" class="close" data-close>${X}Close</button></div>
<h2 id="tt" tabindex="-1">${t.name || t.code}</h2><p class="cd">${t.code}, ${bug ? 'bug' : 'task'}, ${label(t.version || '')}</p><p class="st5 ${st[1]}"><i></i>${st[0]}</p></div>
<div class="pl" id="tvs">${TK.right && TK.right !== '1' ? html`<p class="ctx">In the list: <b>${TK.right}</b>. Below are the numbers of the whole ticket, all days together.</p>` : NONE}
${tb('', bug ? 'Reported' : 'Asked for', ask)}${tb('', 'Who', who)}${tb('when', 'When', html`<ol class="tl5">${LI}</ol>${tot.length ? kv(tot) : NONE}`)}${tb('hist', 'History', hi)}${tb('time', 'Time', ti)}${tb('rev', 'Reviews', re)}${tb('size', 'Size', si)}
<div class="end5">${t.page ? html`<a class="lk" href="${t.page}" target="_blank" rel="noopener noreferrer">Full text in Notion</a>` : html`<span></span>`}<button type="button" class="txt" id="ton">${only1 ? 'Show all tickets on the page again' : 'Show only this ticket on the page'}</button></div></div>`;
}
/* between two times. Where one of them is only a day, whole days count */
const spanT = (a, b) => {
  if (a.length === 19 && b.length === 19) return fDur(Math.max(0, real(b) - real(a)));
  const d = Math.max(0, dayOf(b) - dayOf(a));
  return d ? d + ' d' : 'same day';
};
const gapT = (a, b) => {
  const s = spanT(a, b),
    d = s.match(/^(\d+) d$/);
  return s === 'same day' ? 'the same day' : (d && (a.length !== 19 || b.length !== 19) ? d[1] + ' ' + plural(+d[1], 'day') : s) + ' later';
};
function showPane(on) {
  $('#panel').hidden = !on;
  document.body.classList.toggle('po', on);
  if (!on) document.body.classList.remove('pw');
  $('#panel').setAttribute('aria-modal', String(innerWidth < 900));
  $('.page').inert = on && innerWidth < 900;
}
function markRow(c) {
  $$('[data-tk].cur').forEach(b => {
    b.classList.remove('cur');
    b.removeAttribute('aria-current');
  });
  if (c)
    $$(`[data-tk="${quoted(c)}"]`).forEach(b => {
      b.classList.add('cur');
      b.setAttribute('aria-current', 'true');
    });
}
function openTicket(code, b) {
  const inL = !!b?.closest('#pl'),
    ol = b?.closest('ol'),
    at = ` [data-tk="${quoted(code)}"]`,
    ret = inL ? '#pl' + at : !b || b.id === 'tq' ? '#tq' : (ol ? '#' + ol.id : '#list') + at,
    y = inL ? $('#plw').scrollTop : 0;
  hold(b, () => {
    if (!inL) {
      S.panel = null;
      $$('.n.cur').forEach(x => x.classList.remove('cur'));
    }
    TK = {code, list: inL, y, ret, right: b?.dataset.r};
    showPane(true);
  });
  fillTicket(1);
}
async function fillTicket(focus) {
  const code = TK.code,
    v = $('#tv');
  $('#lv').hidden = true;
  v.hidden = false;
  $('#panel').setAttribute('aria-labelledby', 'tt');
  markRow(code);
  if (!GOT[code]) {
    v.dataset.c = '';
    zhide();
    delete Z.hist;
    const t = TBY[code],
      head = body =>
        put(
          v,
          html`<div class="ph tkh"><div class="l1"><span></span><button type="button" class="close" data-close>${X}Close</button></div><h2 id="tt" tabindex="-1">${t?.name || code}</h2><p class="cd">${code}</p></div><div class="pl"><p class="note5">${body}</p></div>`
        );
    head('Loading');
    if (focus) $('#tt').focus({preventScroll: true});
    try {
      GOT[code] = await ask('/ticket', [['code', code]]);
    } catch {
      if (TK?.code === code) head(html`Couldn't load the ticket. <button type="button" class="txt" data-again="ticket">Retry</button>`);
      return;
    }
    if (TK?.code !== code) return;
  }
  const t = GOT[code],
    H = t.history,
    y = $('#tvs')?.scrollTop || 0,
    same = v.dataset.c === code,
    z = same && Z.hist ? [Z.hist.a, Z.hist.b] : null;
  tvInfo(t);
  v.dataset.c = code;
  document.body.classList.toggle('pw', !!H && H.days.length >= 20);
  put(v, ticketHtml(t));
  zhide();
  delete Z.hist;
  if (H) {
    histZoom(H, z);
    zpaint('hist');
  }
  zwatch();
  $('#tvs').scrollTop = same ? y : 0;
  if (focus) $('#tt').focus({preventScroll: true});
  const q = $('#tq5 p');
  if (q && q.scrollHeight > q.clientHeight + 2) $('#tmore').hidden = false;
}
function noTicket() {
  TK = null;
  zhide();
  delete Z.hist;
  const v = $('#tv');
  v.hidden = true;
  put(v, NONE);
  v.dataset.c = '';
  $('#lv').hidden = false;
  $('#panel').setAttribute('aria-labelledby', 'pt');
  document.body.classList.remove('pw');
}
function backToList() {
  const {ret, y} = TK;
  noTicket();
  markRow();
  $('#plw').scrollTop = y;
  $(ret)?.focus({preventScroll: true});
}
/* what was clicked stays where it is while the page makes room for the pane */
function hold(el, f) {
  const y = el?.getBoundingClientRect().top;
  f();
  if (el && el.offsetParent && innerWidth >= 900) {
    const d = el.getBoundingClientRect().top - y;
    if (Math.abs(d) > 1) scrollBy({top: d, behavior: 'instant'});
  }
}
function openPanel(id) {
  const b = $(`[data-n="${quoted(id)}"]`);
  hold(b, () => {
    if (TK) {
      noTicket();
      markRow();
    }
    S.panel = id;
    showPane(true);
  });
  fillPanel();
  $('#pt').focus({preventScroll: true});
}
/* the X closes everything; the focus goes back to where the pane was opened from */
function closePanel(back = true) {
  const id = S.panel,
    tk = TK;
  if (!id && !tk) return;
  S.panel = null;
  const b = tk && !tk.list ? $(tk.ret) : $(`[data-n="${quoted(id || '')}"]`);
  if (tk) noTicket();
  markRow();
  $('.page').inert = false;
  hold(b, () => showPane(false));
  $$('.n.cur').forEach(x => x.classList.remove('cur'));
  if (back && b) b.focus({preventScroll: true});
}

/* ---------- 8. loading, controls, keys ---------- */
/* before the first numbers: the gray blocks with their headings, at the height they have later */
const NAMES = [
  ['Tasks', 2],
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
  const b = bars ? html`<span class="bar1"></span>` : NONE;
  $('#list').classList.add('wait');
  put(
    $('#list'),
    html`${NAMES.map(([n, k]) => html`<section class="sec"><div class="row ${k > 1 ? 'two' : ''}"><div class="name"><h2><span>${CHEV}${n}</span></h2></div>${bars ? html`<div class="spk">${b}</div>` : NONE}${Array.from({length: k}, () => html`<div class="hl"><span class="hn"><span class="num">${b}</span></span><div class="cw">${b}</div></div>`)}</div></section>`)}`
  );
}
/* the one line under the header: nothing, or what is wrong, and whether trying again can help */
function tell(text, retry) {
  const s = $('#state');
  s.hidden = !text;
  put(s, text ? html`<span>${text}</span>${retry ? html`<button type="button" class="ctl" data-again="numbers">Retry</button>` : NONE}` : NONE);
}
const when = () => (dayOf(D.start.until) === dayOf(new Date().toISOString().slice(0, 19).replace('T', ' ')) ? fC(wall(D.start.until)) : stamp(D.start.until));
let SEQ = 0,
  LOADED = 0;
/* fetches what the controls say and draws it. While it is on its way, and when it fails, the numbers before stay */
async function load(fresh) {
  const my = ++SEQ,
    start = !D.start || fresh;
  $('#list').setAttribute('aria-busy', 'true');
  if (D.start) drawHead();
  try {
    const st = start ? await ask('/start') : null;
    if (my !== SEQ) return;
    if (st) {
      const was = LAST;
      took(st);
      if (!V) {
        S.b = LAST;
        S.a = Math.max(FIRST, LAST - 29);
      } else if (was !== LAST && S.b === was) {
        const n = S.b - S.a;
        S.b = LAST;
        S.a = Math.max(FIRST, LAST - n);
      }
      for (const [k, has] of [
        ['agents', x => AGENTS.includes(x)],
        ['versions', x => st.tickets.some(t => t.version === x)],
        ['tickets', x => TBY[x]]
      ])
        S[k] = new Set([...S[k]].filter(has));
      drawHead();
    }
    const v = view(),
      days = asked(v).slice(0, 2),
      [numbers, machines] = await Promise.all([ask('/numbers', asked(v)), ask('/machines', days)]);
    if (my !== SEQ) return;
    /* a new file came in between: the days and names of the first answer may be old */
    if (numbers.until !== D.start.until && !fresh) return load(true);
    D = {...D, numbers, machines};
    V = v;
    GOT = {};
    LOADED = Date.now();
    $('#list').classList.remove('wait');
    $('#list').setAttribute('aria-busy', 'false');
    tell(D.start.late ? `These numbers are from ${stamp(D.start.until)}. Nothing newer has come in.` : '');
    draw();
    drawMenus();
  } catch (e) {
    if (my !== SEQ) return;
    $('#list').setAttribute('aria-busy', 'false');
    if (!('status' in e)) console.error(e); // a mistake of this page, and not of the way

    if (e.status === 403) {
      V = null;
      D = {};
      closePanel(false);
      $('#cmp').textContent = '';
      for (const x of ['#cmpi', '#cmpx']) put($(x), NONE);
      drawHead();
      drawWaiting(false);
      tell("This page isn't open for you on this device." + (e.said.address ? ` If it should be, pass on the address of this device: ${e.said.address}` : ''));
      return;
    }
    if (e.status === 503 && e.said.state === 'loading' && !V) {
      setTimeout(() => {
        if (my === SEQ) load(true);
      }, 2000);
      return;
    }
    if (!V) {
      drawWaiting(false);
      tell("Couldn't load the numbers.", 1);
      return;
    }
    Object.assign(S, {a: V.a, b: V.b}, Object.fromEntries(FILTERS.map(k => [k, new Set(V[k])])));
    drawHead();
    drawMenus();
    tell(`Couldn't load new numbers. These are from ${when()}.`, 1);
  }
}
/* the controls, from S */
const PRE = () => ({today: [LAST, LAST], d7: [Math.max(FIRST, LAST - 6), LAST], d30: [Math.max(FIRST, LAST - 29), LAST]});
function drawHead() {
  $('#from b').textContent = fDY(S.a);
  $('#to b').textContent = fDY(S.b);
  $('#zone').textContent = D.start ? `${D.start.zone} days, midnight to midnight` : '';
  const pre = D.start ? PRE() : {};
  $$('[data-p]').forEach(b => b.setAttribute('aria-pressed', String(!!pre[b.dataset.p] && pre[b.dataset.p][0] === S.a && pre[b.dataset.p][1] === S.b)));
  const dv = VERS.find(v => S.versions.size === 1 && S.versions.has(v.name) && S.a === v.a && S.b === v.b);
  $('#dv span').textContent = 'Dates of ' + (dv ? dv.name : 'a version');
  $('#dv').setAttribute('aria-pressed', String(!!dv));
  const c = [
    ...[...S.agents].map(x => ['agents', x, agentName(x)]),
    ...[...S.versions].map(x => ['versions', x, label(x)]),
    ...[...S.tickets].map(x => ['tickets', x, x])
  ];
  put(
    $('#chips'),
    html`${c.map(([k, v, l]) => html`<button type="button" class="chip" data-rm="${k}" data-v="${v}" aria-label="Remove the filter ${l}">${l}${X}</button>`)}${c.length ? html`<button type="button" class="txt" id="clear">Clear all</button>` : NONE}`
  );
  $('#chips').hidden = !c.length;
  put($('#fbtn'), html`Filters${c.length ? ` (${c.length})` : ''}${DOWN}`);
}
/* the numbers, from V */
function draw() {
  if (!V) return;
  for (const o of [REG, CH, CI]) for (const k in o) delete o[k];
  hideTip();
  const N = D.numbers,
    pre = {a: dnum(N.before_from), b: dnum(N.before_to)},
    bins = N.bars.map(([a, b]) => ({a: dnum(a), b: dnum(b)}));
  V.a = dnum(N.from);
  V.b = dnum(N.to);
  CX = {n: N.days, pre, bins, week: bins.some(b => b.b > b.a), cmpAll: pre.a >= FIRST};
  texts();
  tookMachines(D.machines);
  const list = [sTasks, sLines, sTokens, sTime, sTests, sBlocked, sQuality, sAccounts, sMach].map(f => f());
  put($('#list'), html`${list}`);
  if (Z.mach) zpaint('mach');
  zwatch();
  /* a number opened in the side panel shows the (i) of its line there too */
  $$('#list [data-n]').forEach(b => {
    const w = b.closest('.row'),
      i = w && ($(':scope>.name [data-i]', w) || $('[data-i]', w));
    if (i && REG[b.dataset.n]) REG[b.dataset.n].ik = i.dataset.i;
  });
  const cmp = CX.cmpAll ? `Compared with ${fRange(pre.a, pre.b)}` : `Nothing to compare with: the data begins on ${fDY(FIRST)}`;
  $('#cmp').textContent = cmp;
  put($('#cmpi'), ib('cmp', cmp));
  put($('#cmpx'), ex('cmp'));
  drawHead();
  if (S.panel && !REG[S.panel]) {
    if (TK) {
      S.panel = null;
      TK.list = false;
      TK.ret = '#tq';
    } else closePanel(false);
  }
  if (S.panel && !(TK && TK.list)) fillPanel();
  if (TK) fillTicket();
}
/* after a change of the controls. The focus goes to `to` once the page is drawn, unless somebody moved it meanwhile */
const go = async to => {
  await load();
  if (to && (document.activeElement === document.body || !document.activeElement)) $(to)?.focus({preventScroll: true});
};

/* calendar */
let CAL = null;
function closePops(except) {
  if (CAL && except !== 'cal') {
    $('#cal')?.remove();
    $('#from').setAttribute('aria-expanded', 'false');
    $('#to').setAttribute('aria-expanded', 'false');
    CAL = null;
  }
  if (except !== 'menu') {
    $$('.pop.menu').forEach(p => (p.hidden = true));
    $$('[data-menu]').forEach(b => b.setAttribute('aria-expanded', 'false'));
  }
  if (except !== 'tix') {
    $('#tl').hidden = true;
    $('#tq').setAttribute('aria-expanded', 'false');
  }
}
function openCal(w) {
  closePops();
  CAL = {w, f: w === 'from' ? S.a : S.b};
  $('#' + w).setAttribute('aria-expanded', 'true');
  const p = document.createElement('div');
  p.id = 'cal';
  p.className = 'pop cal' + (w === 'to' && $('.page').clientWidth < 480 ? ' right' : '');
  p.setAttribute('role', 'dialog');
  p.setAttribute('aria-label', w === 'from' ? 'First day' : 'Last day');
  $('#' + w).after(p);
  drawCal();
  focusDay();
}
const focusDay = () => $(`#cal [data-d="${CAL.f}"]`)?.focus({preventScroll: true}),
  inDays = d => Math.max(FIRST, Math.min(LAST, d));
function drawCal() {
  const d = dt(CAL.f),
    y = d.getUTCFullYear(),
    m = d.getUTCMonth(),
    first = dIdx(y, m, 1),
    len = new Date(Date.UTC(y, m + 1, 0)).getUTCDate(),
    off = (dt(first).getUTCDay() + 6) % 7,
    rows = [];
  for (let i = 1 - off; i <= len;) {
    const r = [];
    for (let k = 0; k < 7; k++, i++) {
      if (i < 1 || i > len) {
        r.push(html`<td></td>`);
        continue;
      }
      const x = first + i - 1,
        cl = [x >= S.a && x <= S.b ? 'in' : '', x === S.a ? 'a' : '', x === S.b ? 'b' : '', x === LAST ? 'today' : ''].join(' ');
      r.push(
        html`<td class="${cl}" role="gridcell" aria-selected="${String(x >= S.a && x <= S.b)}"><button type="button" data-d="${x}" tabindex="${x === CAL.f ? 0 : -1}" ${x > LAST || x < FIRST ? html`disabled` : NONE} aria-label="${WD[k]}, ${MONL[m]} ${i}, ${y}">${i}</button></td>`
      );
    }
    rows.push(html`<tr>${r}</tr>`);
  }
  put(
    $('#cal'),
    html`<div class="calh"><button type="button" data-mv="-1" aria-label="Previous month" ${first <= FIRST ? html`disabled` : NONE}><span style="transform:rotate(180deg)">${CHEV}</span></button><strong aria-live="polite">${MONL[m]} ${y}</strong><button type="button" data-mv="1" aria-label="Next month" ${first + len > LAST ? html`disabled` : NONE}>${CHEV}</button></div><table role="grid"><thead><tr>${WD.map(w => html`<th scope="col">${w}</th>`)}</tr></thead><tbody>${rows}</tbody></table>`
  );
}
const calMonth = n => {
  const d = dt(CAL.f),
    y = d.getUTCFullYear(),
    m = d.getUTCMonth() + n,
    l = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  CAL.f = inDays(dIdx(y, m, Math.min(d.getUTCDate(), l)));
  drawCal();
};
function pickDay(d) {
  const w = CAL.w;
  if (w === 'from') {
    S.a = d;
    if (S.b < d) S.b = d;
  } else {
    S.b = d;
    if (S.a > d) S.a = d;
  }
  closePops();
  $('#' + w).focus();
  go();
}

/* filters */
function drawMenus() {
  const box = (k, v, l) =>
    html`<button type="button" class="opt" role="menuitemcheckbox" aria-checked="${String(S[k].has(v))}" data-f="${k}" data-v="${v}"><span class="box">${TICK}</span>${l}</button>`;
  put($('#m-agent'), html`${AGENTS.map(a => box('agents', a, agentName(a)))}`);
  put($('#m-ver'), html`${[...VERS].reverse().map(v => box('versions', v.name, v.label))}`);
  put(
    $('#m-span'),
    html`${[...VERS]
      .reverse()
      .filter(v => v.first && v.last)
      .map(
        v => html`<button type="button" class="opt" role="menuitem" data-span="${v.name}"><span>${v.label}<small>${fRange(v.a, v.b)}</small></span></button>`
      )}`
  );
}
let TI = 0,
  TM = [];
function drawTix() {
  const q = $('#tq').value.trim().toLowerCase();
  TM =
    q && D.start
      ? D.start.tickets
          .filter(t => (t.code + ' ' + (t.name || '')).toLowerCase().includes(q) && !S.tickets.has(t.code))
          .sort((a, b) => b.code.toLowerCase().startsWith(q) - a.code.toLowerCase().startsWith(q))
          .slice(0, 8)
      : [];
  TI = Math.min(TI, Math.max(0, TM.length - 1));
  const l = $('#tl');
  l.hidden = !q;
  $('#tq').setAttribute('aria-expanded', String(!!q));
  put(
    l,
    TM.length
      ? html`${TM.map((t, i) => html`<div class="opt${i === TI ? ' on' : ''}" role="option" id="to${i}" aria-selected="false" data-t="${t.code}"><span>${t.name}<small>${[t.code, label(t.version || ''), t.agent && agentName(t.agent)].filter(Boolean).join(', ')}</small></span></div>`)}`
      : html`<div class="none">No ticket with these words.</div>`
  );
  $('#tq').setAttribute('aria-activedescendant', TM.length && q ? 'to' + TI : '');
}
/* a ticket in the finder opens its pane. The button in the pane shows only this ticket on the page */
const addT = c => {
  closePops();
  if (V) openTicket(c, $('#tq'));
};

document.addEventListener('keydown', e => {
  const on = document.activeElement;
  if (chartKey(e) || zkey(e)) {
    e.preventDefault();
    return;
  }
  if (CAL && $('#cal').contains(on) && on.dataset.d != null) {
    const wd = (dt(CAL.f).getUTCDay() + 6) % 7,
      mv = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7, Home: -wd, End: 6 - wd}[e.key];
    if (mv != null) {
      e.preventDefault();
      CAL.f = inDays(CAL.f + mv);
      drawCal();
      focusDay();
      return;
    }
    if (e.key === 'PageUp' || e.key === 'PageDown') {
      e.preventDefault();
      calMonth(e.key === 'PageUp' ? -1 : 1);
      focusDay();
      return;
    }
  }
  if (e.key === 'Escape') {
    if (CAL) {
      const w = CAL.w;
      closePops();
      $('#' + w).focus();
      return;
    }
    const m = $$('.pop.menu').find(p => !p.hidden);
    if (m) {
      closePops();
      $(`[data-menu="${m.id}"]`).focus();
      return;
    }
    if (!$('#tl').hidden) {
      closePops();
      return;
    }
    if (S.panel || TK) {
      TK && TK.list ? backToList() : closePanel();
      return;
    }
    if (S.info.size) {
      const f = on?.closest?.('.ex')?.id.slice(2) || on?.dataset?.i,
        k = S.info.has(f) ? f : [...S.info].pop();
      info(k, false, true);
      return;
    }
  }
  const o = on?.closest?.('.pop.menu');
  if (o && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
    e.preventDefault();
    const l = $$('.opt', o),
      i = l.indexOf(on);
    l[(i + (e.key === 'ArrowDown' ? 1 : -1) + l.length) % l.length].focus();
  }
  const r = on?.closest?.('.seg');
  if (r && /Arrow(Left|Right)/.test(e.key)) {
    e.preventDefault();
    const l = ['step', 'agent', 'model'];
    setBy(l[(l.indexOf(S.by) + (e.key === 'ArrowRight' ? 1 : 2)) % 3]);
  }
  if (e.key === 'Tab' && (S.panel || TK) && innerWidth < 900) {
    const f = $$('button,a,[tabindex="0"]', $('#panel')).filter(b => b.checkVisibility());
    if (e.shiftKey && (on === f[0] || on.id === 'pt' || on.id === 'tt')) {
      e.preventDefault();
      f[f.length - 1].focus();
    } else if (!e.shiftKey && on === f[f.length - 1]) {
      e.preventDefault();
      f[0].focus();
    }
  }
});
document.addEventListener('focusin', e => {
  if (CAL && !e.target.closest('#cal,#from,#to')) closePops();
  else if ($$('.pop.menu').some(p => !p.hidden) && !e.target.closest('.pick')) closePops();
});
const setBy = k => {
  S.by = k;
  draw();
  $(`[data-by="${k}"]`)?.focus({preventScroll: true});
};
const CLICKS = [
  ['[data-i]', b => info(b.dataset.i, !S.info.has(b.dataset.i))],
  ['[data-n]', b => openPanel(b.dataset.n)],
  ['[data-tk]', b => openTicket(b.dataset.tk, b)],
  [
    '[data-zg]',
    b => {
      if (b.getAttribute('aria-disabled') !== 'true') zdo(b);
    }
  ],
  ['#bk', backToList],
  ['[data-again]', b => ({list: fillPanel, ticket: () => fillTicket(1), numbers: () => load(true)})[b.dataset.again]()],
  [
    '#tmore',
    b => {
      const o = $('#tq5').classList.toggle('all');
      b.textContent = o ? 'less' : 'more';
      b.setAttribute('aria-expanded', String(o));
    }
  ],
  [
    '#ton',
    () => {
      const c = TK.code,
        o = S.tickets.size === 1 && S.tickets.has(c);
      S.tickets = new Set(o ? [] : [c]);
      if (innerWidth < 900) {
        TK.ret = '#tq';
        closePanel();
      }
      go('#ton');
    }
  ],
  [
    '[data-k]',
    b => {
      const k = b.dataset.k,
        o = !S.open.has(k);
      o ? S.open.add(k) : S.open.delete(k);
      b.setAttribute('aria-expanded', String(o));
      document.getElementById(b.getAttribute('aria-controls')).hidden = !o;
    }
  ],
  [
    '#from,#to',
    b => {
      if (!D.start) return;
      if (CAL && CAL.w === b.id) closePops();
      else openCal(b.id);
    }
  ],
  [
    '[data-mv]',
    b => {
      const n = b.dataset.mv;
      calMonth(+n);
      const x = $(`#cal [data-mv="${n}"]`);
      (x.disabled ? $(`#cal [data-d="${CAL.f}"]`) : x).focus();
    }
  ],
  ['[data-d]', b => pickDay(+b.dataset.d)],
  [
    '[data-p]',
    b => {
      if (D.start) {
        [S.a, S.b] = PRE()[b.dataset.p];
        go();
      }
    }
  ],
  [
    '[data-menu]',
    b => {
      const p = $('#' + b.dataset.menu),
        o = p.hidden && D.start;
      closePops();
      if (o) {
        drawMenus();
        p.hidden = false;
        b.setAttribute('aria-expanded', 'true');
        $('.opt', p)?.focus();
      }
    }
  ],
  [
    '[data-f]',
    b => {
      const s = S[b.dataset.f],
        v = b.dataset.v;
      s.has(v) ? s.delete(v) : s.add(v);
      b.setAttribute('aria-checked', String(s.has(v)));
      go();
    }
  ],
  [
    '[data-span]',
    b => {
      const v = VBY[b.dataset.span];
      S.a = inDays(v.a);
      S.b = inDays(v.b);
      S.versions = new Set([v.name]);
      S.tickets.clear();
      closePops();
      $('#dv').focus();
      go();
    }
  ],
  ['[data-t]', b => addT(b.dataset.t)],
  [
    '[data-rm]',
    b => {
      S[b.dataset.rm].delete(b.dataset.v);
      go('#chips button');
    }
  ],
  [
    '#clear',
    () => {
      FILTERS.forEach(k => S[k].clear());
      go('#all');
    }
  ],
  ['[data-by]', b => setBy(b.dataset.by)],
  [
    '#all',
    () => {
      S.open = new Set($$('[data-k]').map(x => x.dataset.k));
      draw();
    }
  ],
  [
    '#none',
    () => {
      S.open.clear();
      draw();
    }
  ],
  ['#fbtn', b => b.setAttribute('aria-expanded', String($('.tools').classList.toggle('show')))],
  ['#pc,[data-close]', () => closePanel()]
];
document.addEventListener('click', e => {
  const g = s => e.target.closest(s);
  if ((S.panel || TK) && !g('#panel') && !g('[data-n],[data-tk],[data-t],.zc,[data-zg]')) closePanel(false);
  if (!g('.pick')) closePops();
  for (const [s, f] of CLICKS) {
    const b = g(s);
    if (b) {
      if (!b.disabled) f(b);
      return;
    }
  }
});
/* open or close one explanation */
function info(k, on, back) {
  on ? S.info.add(k) : S.info.delete(k);
  const x = document.getElementById('i-' + k),
    b = $(`[data-i="${quoted(k)}"]`);
  if (x) x.hidden = !on;
  if (b) {
    b.setAttribute('aria-expanded', String(on));
    if (back) b.focus({preventScroll: true});
  }
}
$('#tq').addEventListener('input', () => {
  TI = 0;
  closePops('tix');
  drawTix();
});
$('#tq').addEventListener('keydown', e => {
  if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
    e.preventDefault();
    TI = Math.max(0, Math.min(TM.length - 1, TI + (e.key === 'ArrowDown' ? 1 : -1)));
    drawTix();
  } else if (e.key === 'Enter' && TM[TI]) addT(TM[TI].code);
});
/* new numbers come every hour. A page that was left open takes them when somebody looks at it again */
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && V && Date.now() - LOADED > 6e5) load(true);
});

/* the days of this device until the server says from when to when it has numbers */
const now = new Date();
S.b = dIdx(now.getFullYear(), now.getMonth(), now.getDate());
S.a = S.b - 29;
put($('#pc'), html`${X}Close`);
$$('[data-menu]').forEach(b =>
  b.append(
    ...(() => {
      const s = document.createElement('span');
      put(s, DOWN);
      return s.childNodes;
    })()
  )
);
drawHead();
drawWaiting(true);
load();
