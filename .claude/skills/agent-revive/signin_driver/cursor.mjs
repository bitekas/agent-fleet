// cursor.mjs - the pointer path the driver moves along before every click.
//
// A Playwright `locator.click()` puts the pointer on the target in one jump and
// presses at once: the page sees a click with no mouse movement before it. The
// claude.ai login page answers such a click with "We couldn't verify your
// browser" on the button that starts the sign-in - it judges how the button was
// pressed, not which browser pressed it. So the driver moves the pointer to the
// button along a curved path of many small steps, with uneven timing, lands on a
// point inside the button rather than its exact centre, and holds the press for a
// moment before releasing.
//
// Everything here is pure (the random source is injected) so `cursor.test.mjs`
// can check the path without a browser.

// A point inside the box, away from its edges, never its exact centre.
export function targetPoint(box, rand = Math.random) {
  const fx = 0.3 + 0.4 * rand();
  const fy = 0.35 + 0.3 * rand();
  return { x: box.x + box.width * fx, y: box.y + box.height * fy };
}

// A cubic Bezier from `from` to `to`, its two control points pushed sideways
// from the straight line, sampled with ease-in-out so the pointer speeds up and
// slows down. Returns the points AFTER `from`; the last one is exactly `to`.
export function cursorPath(from, to, rand = Math.random) {
  const dx = to.x - from.x, dy = to.y - from.y;
  const dist = Math.hypot(dx, dy);
  const steps = Math.max(12, Math.min(60, Math.round(dist / 12)));
  // unit normal to the straight line (any direction when the two points coincide)
  const nx = dist ? -dy / dist : 1, ny = dist ? dx / dist : 0;
  const bend = () => (rand() - 0.5) * Math.max(40, dist * 0.35);
  const c1 = { x: from.x + dx * 0.3 + nx * bend(), y: from.y + dy * 0.3 + ny * bend() };
  const c2 = { x: from.x + dx * 0.7 + nx * bend(), y: from.y + dy * 0.7 + ny * bend() };
  const pts = [];
  for (let i = 1; i <= steps; i++) {
    const s = i / steps;
    const t = s < 0.5 ? 2 * s * s : 1 - 2 * (1 - s) * (1 - s);
    const u = 1 - t;
    pts.push({
      x: u * u * u * from.x + 3 * u * u * t * c1.x + 3 * u * t * t * c2.x + t * t * t * to.x,
      y: u * u * u * from.y + 3 * u * u * t * c1.y + 3 * u * t * t * c2.y + t * t * t * to.y,
    });
  }
  pts[pts.length - 1] = { x: to.x, y: to.y };
  return pts;
}

// Milliseconds to wait between two path steps.
export const stepDelay = (rand = Math.random) => 6 + Math.round(rand() * 14);

// Move `page.mouse` from `from` to a point inside `box` and click there. Returns
// the point clicked, which is where the next move starts from.
export async function humanClick(page, box, from, rand = Math.random) {
  const to = targetPoint(box, rand);
  for (const p of cursorPath(from, to, rand)) {
    await page.mouse.move(p.x, p.y);
    await page.waitForTimeout(stepDelay(rand));
  }
  await page.waitForTimeout(80 + Math.round(rand() * 160));
  await page.mouse.down();
  await page.waitForTimeout(50 + Math.round(rand() * 70));
  await page.mouse.up();
  return to;
}
