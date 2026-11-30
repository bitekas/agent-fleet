#!/usr/bin/env node
// liveness.test.mjs - WHAT `start` DOES WITH THE driver.sock IT FINDS.
//
//   node .claude/skills/agent-revive/signin_driver/liveness.test.mjs
//
// `start` that finds a driver.sock in its run dir reads it as one of THREE things
// (signin.mjs, sockState): a live driver, which answered a probe, and it refuses
// ("already listening"); a corpse, which nothing holds any more, and it unlinks the
// file and starts; or something that holds the socket and does not answer, and it
// keeps the probe's connection until the kernel drops it - the holder has exited -
// and refuses ("does not answer"), leaving the socket in place, when that has not
// happened within SILENT_MS. Two facts make the third reading necessary:
//   - a completed connect is not an answer. The kernel completes a connect from a
//     listening socket's backlog with no help from the process that owns it, and a
//     SIGKILLed driver's socket keeps listening until the kernel closes the dead
//     process's files - which it does AFTER /proc/<pid>/cmdline has gone empty
//     (measured 2026-11-30 on Linux 7.0 with a SIGKILLed node listener: 30 of 30
//     connects made the moment its cmdline emptied completed, and 30 of 30 made once
//     it was reaped were refused). Counting the connect refused a corpse.
//   - no answer is not death. A live driver whose event loop is blocked - in its own
//     exit cleanup after `quit`, tearing a share down - answers nothing for as long
//     as that takes. Unlinking its socket - or reading its socket file's removal by
//     that cleanup as the end - starts a second driver into the run dir the first is
//     still wiping.
//
// HOW: each case holds <run dir>/driver.sock with a listener of its own and runs the
// real client, `start --config <a path that does not exist> --no-xvfb`. A start that
// refuses exits 1 and launches nothing. A start that removes the socket launches a
// driver that refuses at once (exit 2, "cannot read config", the refusal log.test.mjs
// also uses), so no browser, no display and no network is involved, and the file runs
// the same on Linux and macOS, with or without the driver's npm install. Every client
// gets a HOME, a TMPDIR and a log of this run's own. The clients are spawned
// ASYNCHRONOUSLY: two listeners live in this process, and a spawnSync would block the
// event loop they answer on. About 20 s, most of it the waits of dying, exiting,
// lingering and silent.
//
// ── THE CASES ────────────────────────────────────────────────────────────────
//   live     answers the probe with a reply envelope, once `ok: true` and once an
//            error (a driver whose page has closed still answers). start REFUSES,
//            "already listening". The command it was sent is recorded and must be
//            exactly `wait` for 0 ms, which reads the page's URL and acts on nothing.
//   dying    a SIGSTOPped listener, SIGKILLed DYING_AT ms after start was launched,
//            inside its wait. The connect completes and no reply comes, then the files
//            close: the SIGKILLed driver of share.test.mjs. start REMOVES the socket,
//            and the socket is still in place at the kill. Red on a probe that counts
//            the connect, and - while the client boots in under 1.5 s - on one that
//            unlinks after 2 s of silence.
//   exiting  a running listener that accepts and never answers. Once it has accepted
//            the probe's connection its socket FILE is removed (the driver's cleanup
//            wiping its run dir), and EXIT_AFTER ms later the process exits. start
//            REMOVES - and finishes only after the exit. This is the way through that
//            a correct client must find; it is not the discriminator, because a client
//            that reads the missing file as the end of the wait also finishes after
//            the exit whenever its own wait outlasts it.
//   lingering  the same, but the process outlives the whole wait. start REFUSES,
//            "does not answer", and launches nothing. Red on a probe that reads the
//            missing file as gone - after a poll or after a fixed wait - while the
//            process that holds the socket is still running its cleanup.
//   silent   a SIGSTOPped listener for the whole start: a driver blocked in its exit
//            cleanup, or wedged. start REFUSES, "does not answer", and leaves the
//            socket. Red on a probe that unlinks at the first silence.
//   garbage  answers with a line that is not a reply envelope. start REFUSES, "does not
//            answer" - not "already listening": what answered is not a driver.
//   nobody   a socket file no process listens on (a SIGKILLed listener, reaped).
//            start REMOVES - the case the probe was first written for, kept so a new
//            probe is shown not to have lost it.
//   and, structurally: driver.mjs gives every client connection an `error` listener.
//   A client that closes with a reply still unread in its socket - a probe that gave
//   up at 2 s just as the reply landed, an interrupted command - hands the driver
//   ECONNRESET, and unlistened that is an uncaught exception, which ends the driver
//   (its uncaughtException handler) in the middle of a sign-in. The behaviour needs a
//   browser to observe in driver.mjs itself, so the statement is pinned instead.
//
// ── WHY THE CONTROLS ARE LOAD-BEARING ────────────────────────────────────────
//   - `live` is what makes the REMOVES mean anything. A probe that can never read a
//     reply - a wrong op, a parse slip, a bound too short - passes `dying` and `nobody`
//     while on a real host it unlinks a LIVE driver's socket. It is an assertion, not
//     a control, because that probe is a real defect; read every REMOVES beside it.
//   - dying, exiting, lingering, silent and garbage are each shown to COMPLETE A CONNECT before
//     start runs, and the two stopped listeners to be stopped. Without that, "removed" is
//     the plain ECONNREFUSED of `nobody` again and says nothing about the probe.
//     `nobody` is shown to REFUSE a connect, so it is the case it claims to be.
//   - "removed" is read as the client's "removing a stale socket" line AND the
//     launched driver's "cannot read config" reaching the caller with its exit 2:
//     positive evidence that start got past the probe and launched, rather than dying
//     some other way that also leaves exit non-zero. "refused" requires its own
//     message, the socket still there (in `lingering`, whose file the test removed,
//     only no file the client made), and no driver launched.
//   - exiting and lingering time everything from the moment their listener ACCEPTS
//     the probe's connection, which it reports, never from the client's launch: a
//     slow client boot would otherwise start its probe after the file was gone and
//     test nothing.
//   - every case's socket path must fit a unix socket address (103 bytes, macOS's
//     limit; 107 on Linux): libuv truncates a longer path without a word, the
//     listeners would sit on a path the client never opens, and every case would read
//     as `nobody`. A path that does not fit is NO VERDICT.
//   - the structural pin first locates the connection handler by its `data` listener,
//     so a pin that finds no `error` listener is reading the handler, not an empty
//     slice of the file.
// Delete a control and the assertion beside it can no longer fail.
//
// ── EXIT CODES: THREE, NEVER TWO ─────────────────────────────────────────────
//   0  PASS        every property holds
//   1  FAIL        at least one property is broken - each one is named
//   3  NO VERDICT  a control misbehaved, so the instrument is not established

import { mkdtempSync, mkdirSync, rmSync, existsSync, readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { tmpdir } from 'node:os';
import { spawn, spawnSync } from 'node:child_process';
import net from 'node:net';

const HERE = dirname(fileURLToPath(import.meta.url));
const SIGNIN = join(HERE, 'signin.mjs');
// The dying listener is killed, and the exiting one exits, inside signin.mjs's
// SILENT_MS wait, and the lingering one outlives it - read from signin.mjs, not
// restated, so a change to the wait moves them with it. A client that names no SILENT_MS (one from before the wait) is measured
// against 5 s, and the run says so, so that it still FAILS for what it does rather than
// reporting no verdict for what it lacks.
const SILENT_FOUND = Number((readFileSync(SIGNIN, 'utf8').match(/^const SILENT_MS = (\d+);$/m) || [])[1]);
const SILENT_MS = SILENT_FOUND || 5000;
const DYING_AT = Math.round(SILENT_MS * 0.7);
// After the probe's connection is accepted: the file goes at once, the process later.
const EXIT_AFTER = Math.round(SILENT_MS * 0.5);

let pass = 0, fail = 0;
const inconclusive = [];
const ok = (what, got, want) => {
  if (got === want) { console.log(`ok   - ${what}`); pass++; }
  else { console.log(`FAIL - ${what}: expected ${JSON.stringify(want)}, got ${JSON.stringify(got)}`); fail++; }
};
const control = (what, got, want) => {
  if (got === want) { console.log(`ok   - control: ${what}`); pass++; return true; }
  console.log(`CONTROL BROKEN - ${what}: expected ${JSON.stringify(want)}, got ${JSON.stringify(got)}`); inconclusive.push(what); return false;
};

const T = mkdtempSync(join(tmpdir(), 'signin-live-'));
const kids = new Set();
process.on('exit', () => {
  for (const c of kids) { try { c.kill('SIGKILL'); } catch {} }
  try { rmSync(T, { recursive: true, force: true }); } catch {}
});
for (const d of ['home', 'tmp']) mkdirSync(join(T, d));
const env = { ...process.env, HOME: join(T, 'home'), TMPDIR: join(T, 'tmp') };
for (const k of ['DISPLAY', 'XDG_STATE_HOME']) delete env[k];

// A run dir of its own per case, and the socket path the client derives from it -
// which must fit a unix socket address, or the case would test a truncated path.
const runDir = name => {
  const rd = join(T, name);
  mkdirSync(rd, { mode: 0o700 });
  const sock = join(rd, 'driver.sock');
  const fits = control(`${name}: the socket path fits a unix socket address (${Buffer.byteLength(sock)} of 103 bytes)`, Buffer.byteLength(sock) <= 103, true);
  return { rd, sock, fits };
};

// The real client's `start` on run dir `rd`; resolves its exit status, output and time.
const start = rd => new Promise(res => {
  const t0 = Date.now();
  const c = spawn(process.execPath, [SIGNIN, 'livetest', 'start', '--config', join(T, 'no-such-config.json'),
    '--run-dir', rd, '--no-xvfb', '--log', join(T, 'client.log')], { env });
  let stdout = '', stderr = '';
  c.stdout.on('data', d => { stdout += d; });
  c.stderr.on('data', d => { stderr += d; });
  const kill = setTimeout(() => c.kill('SIGKILL'), 60000);
  c.on('close', status => { clearTimeout(kill); res({ status, stdout, stderr, ms: Date.now() - t0 }); });
});

// What a connect to `sock` does: 'connect', an error code, or 'timeout'.
const connects = sock => new Promise(res => {
  const s = net.createConnection(sock);
  const t = setTimeout(() => { s.destroy(); res('timeout'); }, 2000);
  s.on('connect', () => { clearTimeout(t); s.end(); res('connect'); });
  s.on('error', e => { clearTimeout(t); res(e.code || e.message); });
});

// A listener in this process; `onLine(conn, line)` is called for each line it is sent.
const listenHere = (sock, onLine) => new Promise(res => {
  const srv = net.createServer(c => {
    c.on('error', () => {});
    let buf = '';
    c.on('data', d => {
      buf += d;
      for (let nl; (nl = buf.indexOf('\n')) >= 0; buf = buf.slice(nl + 1)) onLine(c, buf.slice(0, nl));
    });
  });
  srv.listen(sock, () => res(srv));
});

// A listener in a child process, so that it can be stopped or killed. It accepts and
// never answers, and prints 'conn' for each connection it accepts; `c.accepted(n)`
// resolves once it has accepted n.
const listenChild = sock => new Promise((res, rej) => {
  const c = spawn(process.execPath, ['-e', "require('node:net').createServer(() => console.log('conn')).listen(process.argv[1], () => console.log('ready'))", sock],
    { stdio: ['ignore', 'pipe', 'inherit'] });
  kids.add(c);
  let out = '', count = 0;
  const waiters = [];
  const wake = () => { for (let i = waiters.length - 1; i >= 0; i--) if (count >= waiters[i].n) waiters.splice(i, 1)[0].r(); };
  c.accepted = n => new Promise(r => { waiters.push({ n, r }); wake(); });
  c.stdout.on('data', d => {
    out += d;
    if (out.includes('ready\n')) res(c);
    count = (out.match(/^conn$/gm) || []).length;
    wake();
  });
  c.once('exit', code => rej(new Error(`the listener exited ${code} before it was ready`)));
});
const exited = c => new Promise(res => { if (c.exitCode !== null || c.signalCode !== null) res(); else c.once('exit', () => res()); });
// A stopped listener: SIGSTOPped, shown stopped, and shown to complete a connect.
const stoppedChild = async (name, sock) => {
  const c = await listenChild(sock);
  c.kill('SIGSTOP');
  const state = (spawnSync('ps', ['-o', 'stat=', '-p', String(c.pid)], { encoding: 'utf8' }).stdout || '').trim();
  const stopped = control(`${name}: the listener is stopped (ps stat ${JSON.stringify(state)})`, state.startsWith('T'), true);
  const reached = control(`${name}: a connect to it still completes`, await connects(sock), 'connect');
  return { c, ready: stopped && reached };
};

const said = r => ` - start said: ${JSON.stringify(r.stderr.trim().slice(0, 300))}`;
const refused = (what, r, sock, re) => {
  const yes = r.status === 1 && re.test(r.stderr);
  ok(`${what}: start refuses, exit 1, ${re}${yes ? '' : said(r)}`, yes, true);
  ok(`${what}: ...and leaves the socket and launches no driver`, existsSync(sock) && !/cannot read config/.test(r.stderr), true);
};
const removed = (what, r, sock) => {
  const yes = r.status === 2 && /removing a stale socket/.test(r.stderr) && /cannot read config/.test(r.stderr);
  ok(`${what}: start removes the socket and launches (exit 2 with the driver's config refusal)${yes ? '' : said(r)}`, yes, true);
  ok(`${what}: ...and the socket file is gone`, existsSync(sock), false);
};
const LIVE = /already listening/;
const SILENT = /does not answer/;

async function main() {
  if (!SILENT_FOUND) console.log(`note: signin.mjs names no SILENT_MS; the dying listener dies at ${DYING_AT} ms and the exiting one ${EXIT_AFTER} ms after the probe, inside a ${SILENT_MS} ms wait`);
  else if (!control(`signin.mjs's SILENT_MS (${SILENT_MS} ms) is long enough to end the dying and exiting listeners inside it (at ${DYING_AT} ms, and ${EXIT_AFTER} ms after the probe)`, SILENT_MS >= 3000, true)) return;
  // ── live: a reply envelope, so start refuses - an ERROR reply included, which is
  // what a driver whose page has closed answers `wait` with (driver.mjs, pg) ──
  for (const [name, reply] of [['live', '{"ok":true,"result":{"url":"about:blank"}}'], ['live-error-reply', '{"ok":false,"error":"no open page at index 0"}']]) {
    const { rd, sock, fits } = runDir(name);
    if (!fits) continue;
    const lines = [];
    const srv = await listenHere(sock, (c, line) => { lines.push(line); c.write(`${reply}\n`); });
    refused(name, await start(rd), sock, LIVE);
    let cmd = null;
    try { cmd = JSON.parse(lines[0]); } catch {}
    ok(`${name}: the probe it sent is exactly one \`wait\` for 0 ms (reads a URL, acts on nothing, answers at once)`,
      lines.length === 1 && cmd?.op === 'wait' && cmd?.ms === 0 && Object.keys(cmd).sort().join(',') === 'ms,op', true);
    srv.close();
  }

  // ── dying: silent, then gone - removed, and only once it is gone ──
  {
    const { rd, sock, fits } = runDir('dying');
    const { c, ready } = fits ? await stoppedChild('dying', sock) : {};
    if (ready) {
      let atKill = null;
      const dies = setTimeout(() => { atKill = existsSync(sock); c.kill('SIGKILL'); }, DYING_AT);
      const r = await start(rd);
      clearTimeout(dies);
      removed('dying', r, sock);
      ok(`dying: ...and the socket was still in place when its listener died at ${DYING_AT} ms (start unlinked nothing still held)${atKill === null ? ' - start had finished before the kill' : ''}`, atKill, true);
    }
    if (c) { c.kill('SIGKILL'); await exited(c); }
  }

  // ── exiting / lingering: the socket file goes first; the process holding it exits
  // inside the wait, or outlives it ──
  for (const [name, exitAfter] of [['exiting', EXIT_AFTER], ['lingering', null]]) {
    const { rd, sock, fits } = runDir(name);
    const c = fits ? await listenChild(sock) : null;
    if (c && control(`${name}: a connect to it completes`, await connects(sock), 'connect')) {
      await c.accepted(1);
      let probedAt = null, exitedAt = null, ends;
      const t0 = Date.now();
      const run = start(rd);
      // The probe is the client's first connection, the listener's second.
      c.accepted(2).then(() => {
        probedAt = Date.now() - t0;
        try { rmSync(sock); } catch {}
        if (exitAfter !== null) ends = setTimeout(() => { exitedAt = Date.now() - t0; c.kill('SIGTERM'); }, exitAfter);
      });
      const r = await run;
      clearTimeout(ends);
      control(`${name}: the listener accepted the probe's connection (at ${probedAt} ms), so the file went while start waited on it`, probedAt !== null, true);
      if (exitAfter !== null) {
        removed(name, r, sock);
        ok(`${name}: ...and only after the process holding it exited (${r.ms} ms; the probe at ${probedAt}, the exit at ${exitedAt})`, exitedAt !== null && r.ms >= exitedAt, true);
      } else {
        const yes = r.status === 1 && SILENT.test(r.stderr);
        ok(`${name}: start refuses, exit 1, ${SILENT}${yes ? '' : said(r)}`, yes, true);
        ok(`${name}: ...and launches no driver, and makes no socket`, !/cannot read config/.test(r.stderr) && !existsSync(sock), true);
      }
    }
    if (c) { c.kill('SIGKILL'); await exited(c); }
  }

  // ── silent: held and silent throughout - refused, the socket left in place ──
  {
    const { rd, sock, fits } = runDir('silent');
    const { c, ready } = fits ? await stoppedChild('silent', sock) : {};
    if (ready) refused('silent', await start(rd), sock, SILENT);
    if (c) { c.kill('SIGKILL'); await exited(c); }
  }

  // ── garbage: a line that is not a reply envelope - not a driver, and not gone ──
  {
    const { rd, sock, fits } = runDir('garbage');
    if (fits) {
      const srv = await listenHere(sock, c => c.write('this is not a driver\n'));
      if (control('garbage: a connect to it completes', await connects(sock), 'connect')) refused('garbage', await start(rd), sock, SILENT);
      srv.close();
    }
  }

  // ── nobody: the socket file of a listener that was SIGKILLed and reaped ──
  {
    const { rd, sock, fits } = runDir('nobody');
    if (fits) {
      const c = await listenChild(sock);
      c.kill('SIGKILL');
      await exited(c);
      if (control('nobody: the socket file outlives its SIGKILLed listener, and a connect to it is refused',
        existsSync(sock) && (await connects(sock)) === 'ECONNREFUSED', true)) removed('nobody', await start(rd), sock);
    }
  }

  // ── structural: the driver survives a client that goes away first ──
  const drv = readFileSync(join(HERE, 'driver.mjs'), 'utf8');
  const from = drv.indexOf('net.createServer(sock => {');
  const handler = from < 0 ? '' : drv.slice(from, drv.indexOf('server.listen(', from));
  if (control("driver.mjs's connection handler is located (it holds the sock.on('data') listener)", /sock\.on\('data'/.test(handler), true)) {
    ok("driver.mjs gives every client connection an 'error' listener (a client that leaves first cannot end the driver)",
      /sock\.on\('error'/.test(handler), true);
  }
}

await main();
console.log('');
if (inconclusive.length) {
  console.log(`NO VERDICT - ${inconclusive.length} control(s) misbehaved, so the instrument is not established: ${inconclusive.join('; ')}`);
  console.log('Do NOT read this as a pass. Fix the control, then re-run.');
  process.exit(3);
}
console.log(`passed ${pass}, failed ${fail}`);
process.exit(fail === 0 ? 0 : 1);
