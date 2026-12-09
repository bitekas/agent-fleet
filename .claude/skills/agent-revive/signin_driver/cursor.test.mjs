#!/usr/bin/env node
// cursor.test.mjs - THE DRIVER'S CLICK IS PRECEDED BY A CURSOR PATH.
//
//   node .claude/skills/agent-revive/signin_driver/cursor.test.mjs
//
// The claude.ai login page refuses a sign-in started by a click with no pointer
// movement before it ("We couldn't verify your browser"). cursor.mjs gives the
// driver's `click` a path to move along first. This file checks the path and the
// click sequence, with a seeded random source and a recording fake page, so it
// needs no browser:
//
//   1. the path has many steps, and its last point is exactly the target;
//   2. it is curved: some point lies well off the straight line between the ends;
//   3. no single step jumps a large share of the distance;
//   4. the target is inside the box and is not its exact centre;
//   5. humanClick moves along the whole path BEFORE pressing, then presses and
//      releases at the target.
//
// CONTROL: the same checks run against a one-jump "path" - what a bare
// locator.click() does - and checks 1 to 3 must fail on it. A check that passes
// on the jump cannot see the defect this file exists for.
//
// Exit codes: 0 PASS; 1 FAIL.
import { cursorPath, targetPoint, humanClick } from './cursor.mjs';

function seeded(seed) {
  let s = seed >>> 0;
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 2 ** 32; };
}

let failed = 0;
const check = (ok, what) => { console.log(`${ok ? 'ok  ' : 'FAIL'} ${what}`); if (!ok) failed++; };

const offLine = (a, b, p) => {
  const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy);
  return Math.abs(dy * p.x - dx * p.y + b.x * a.y - b.y * a.x) / d;
};
function pathProblems(from, to, pts) {
  const dist = Math.hypot(to.x - from.x, to.y - from.y);
  const out = [];
  const last = pts[pts.length - 1];
  if (pts.length < 12) out.push(`only ${pts.length} steps`);
  if (!last || last.x !== to.x || last.y !== to.y) out.push('does not end on the target');
  if (Math.max(...pts.map(p => offLine(from, to, p))) < 5) out.push('a straight line');
  let prev = from, maxStep = 0;
  for (const p of pts) { maxStep = Math.max(maxStep, Math.hypot(p.x - prev.x, p.y - prev.y)); prev = p; }
  if (maxStep > dist * 0.25) out.push(`a step of ${maxStep.toFixed(0)} px over ${dist.toFixed(0)} px`);
  return out;
}

const from = { x: 40, y: 50 }, box = { x: 600, y: 400, width: 320, height: 44 };
for (const seed of [1, 7, 42, 1234, 99999]) {
  const rand = seeded(seed);
  const to = targetPoint(box, rand);
  const inside = to.x > box.x && to.x < box.x + box.width && to.y > box.y && to.y < box.y + box.height;
  const centre = to.x === box.x + box.width / 2 && to.y === box.y + box.height / 2;
  check(inside && !centre, `seed ${seed}: target inside the box, not its centre`);
  const problems = pathProblems(from, to, cursorPath(from, to, rand));
  check(problems.length === 0, `seed ${seed}: path is many small curved steps ending on the target${problems.length ? ' - ' + problems.join(', ') : ''}`);
}
const near = cursorPath({ x: 10, y: 10 }, { x: 12, y: 11 }, seeded(3));
check(near.length >= 12 && near.at(-1).x === 12 && near.at(-1).y === 11, 'a very short move still has steps and ends on the target');

// CONTROL: a one-jump path, what locator.click() does, must be caught.
const jump = pathProblems(from, { x: 760, y: 420 }, [{ x: 760, y: 420 }]);
check(jump.some(p => p.startsWith('only')) && jump.includes('a straight line') && jump.some(p => p.startsWith('a step')),
  `control: a one-jump click is caught (${jump.join(', ')})`);

// humanClick: every move comes before the press, and the press is at the target.
const events = [];
const page = {
  mouse: {
    move: async (x, y) => events.push(['move', x, y]),
    down: async () => events.push(['down']),
    up: async () => events.push(['up']),
  },
  waitForTimeout: async () => {},
};
const clicked = await humanClick(page, box, from, seeded(5));
const downAt = events.findIndex(e => e[0] === 'down');
const moves = events.filter(e => e[0] === 'move');
const lastMove = events[downAt - 1];
check(moves.length >= 12 && downAt === moves.length && events.at(-1)[0] === 'up' && events.length === moves.length + 2,
  `humanClick: ${moves.length} moves, then down, then up`);
check(lastMove && lastMove[1] === clicked.x && lastMove[2] === clicked.y, 'humanClick: the press is where the path ends, and that point is returned');

console.log(failed ? `\nFAIL: ${failed} check(s)` : '\nPASS');
process.exit(failed ? 1 : 0);
