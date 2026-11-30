#!/usr/bin/env node
// liveness.test.mjs - WHETHER `start` TAKES THE driver.sock IT FINDS FOR A LIVE DRIVER.
//
//   node .claude/skills/agent-revive/signin_driver/liveness.test.mjs
//
// `start` that finds a driver.sock in its run dir decides between two readings
// (signin.mjs, sockAlive): a live driver, and it refuses ("already listening") rather
// than launch a second driver into the same run dir; or a corpse, and it unlinks the
// file and starts. Only a REPLY reads as live. A completed connect is not a reply: the
// kernel completes a connect from a listening socket's backlog with no help from the
// process that owns it, and a SIGKILLed driver's socket keeps listening until the
// kernel closes the dead process's files - which it does AFTER /proc/<pid>/cmdline has
// gone empty (measured 2026-11-30 on Linux 7.0 with a SIGKILLed node listener: 30 of 30
// connects made the moment its cmdline emptied completed, and 30 of 30 made once it was
// reaped were refused).
//
// HOW: each case holds <run dir>/driver.sock with a listener of its own and runs the
// real client, `start --config <a path that does not exist> --no-xvfb`. A start that
// refuses exits 1 and launches nothing. A start that removes the socket launches a
// driver that refuses at once (exit 2, "cannot read config", the refusal log.test.mjs
// also uses), so no browser, no display and no network is involved, and the file runs
// the same on Linux and macOS, with or without the driver's npm install. Every client
// gets a HOME, a TMPDIR and a log of this run's own. The clients are spawned
// ASYNCHRONOUSLY: three listeners live in this process, and a spawnSync would block
// the event loop they answer on.
//
// ── THE CASES ────────────────────────────────────────────────────────────────
//   live     answers the probe with a reply envelope, once `ok: true` and once an
//            error (a driver whose page has closed still answers). start REFUSES. The
//            command it was sent is recorded and must be exactly `wait` for 0 ms,
//            which reads the page's URL and acts on nothing. (A `wait` with no `ms`
//            waits 3 s, past the probe's 2 s bound, and would make every live driver
//            read as dead.)
//   frozen   a SIGSTOPped listener: the connect completes from the backlog and no
//            reply ever comes - a SIGKILLed driver whose files are not yet closed.
//            start REMOVES the socket. Red on a probe that counts the connect.
//   hangup   accepts and closes without a word. start REMOVES. Red on a
//            connect-only probe too.
//   garbage  answers with a line that is not a reply envelope. start REMOVES.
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
//   - `live` is what makes the four REMOVES mean anything. A probe that can never read
//     a reply - a wrong op, a parse slip, a bound too short - removes all four and
//     passes them, while on a real host it unlinks a LIVE driver's socket and launches
//     a second driver into that driver's run dir. It is an assertion, not a control,
//     because that probe is a real defect; read every REMOVES below only beside it.
//   - frozen, hangup and garbage are each shown to COMPLETE A CONNECT before start
//     runs. Without that, "removed" is the plain ECONNREFUSED of `nobody` again and
//     says nothing about whether a reply was required. `nobody` is shown to REFUSE a
//     connect, so it is the case it claims to be; `frozen` is shown to be stopped.
//   - "removed" is read as the client's "removing a stale socket" line AND the
//     launched driver's "cannot read config" reaching the caller with its exit 2:
//     positive evidence that start got past the probe and launched, rather than dying
//     some other way that also leaves exit non-zero.
//   - the socket path must fit a unix socket address (103 bytes, macOS's limit; 107
//     on Linux): libuv truncates a longer path without a word, the listeners would sit
//     on a path the client never opens, and every case would read as `nobody`.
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

// A run dir of its own per case, and the socket path the client derives from it.
const runDir = name => { const rd = join(T, name); mkdirSync(rd, { mode: 0o700 }); return { rd, sock: join(rd, 'driver.sock') }; };

// The real client's `start` on run dir `rd`; resolves its exit status and output.
const start = rd => new Promise(res => {
  const c = spawn(process.execPath, [SIGNIN, 'livetest', 'start', '--config', join(T, 'no-such-config.json'),
    '--run-dir', rd, '--no-xvfb', '--log', join(T, 'client.log')], { env });
  let stdout = '', stderr = '';
  c.stdout.on('data', d => { stdout += d; });
  c.stderr.on('data', d => { stderr += d; });
  const kill = setTimeout(() => c.kill('SIGKILL'), 60000);
  c.on('close', status => { clearTimeout(kill); res({ status, stdout, stderr }); });
});

// What a connect to `sock` does: 'connect', an error code, or 'timeout'.
const connects = sock => new Promise(res => {
  const s = net.createConnection(sock);
  const t = setTimeout(() => { s.destroy(); res('timeout'); }, 2000);
  s.on('connect', () => { clearTimeout(t); s.end(); res('connect'); });
  s.on('error', e => { clearTimeout(t); res(e.code || e.message); });
});

// A listener in this process; `onLine(sock, line)` is called for each line it is sent.
const listenHere = (sock, onConn, onLine) => new Promise(res => {
  const srv = net.createServer(c => {
    c.on('error', () => {});
    if (onConn) onConn(c);
    let buf = '';
    c.on('data', d => {
      buf += d;
      for (let nl; (nl = buf.indexOf('\n')) >= 0; buf = buf.slice(nl + 1)) onLine?.(c, buf.slice(0, nl));
    });
  });
  srv.listen(sock, () => res(srv));
});

// A listener in a child process, so that it can be stopped or killed.
const listenChild = sock => new Promise((res, rej) => {
  const c = spawn(process.execPath, ['-e', "require('node:net').createServer(() => {}).listen(process.argv[1], () => console.log('ready'))", sock],
    { stdio: ['ignore', 'pipe', 'inherit'] });
  kids.add(c);
  c.stdout.once('data', () => res(c));
  c.once('exit', code => rej(new Error(`the listener exited ${code} before it was ready`)));
});
const exited = c => new Promise(res => { if (c.exitCode !== null || c.signalCode !== null) res(); else c.once('exit', () => res()); });

const refused = (what, r, sock) => {
  const yes = r.status === 1 && /already listening/.test(r.stderr);
  ok(`${what}: start refuses, exit 1, "already listening"${yes ? '' : ` - start said: ${JSON.stringify(r.stderr.trim().slice(0, 300))}`}`, yes, true);
  ok(`${what}: ...and leaves the socket and launches no driver`, existsSync(sock) && !/cannot read config/.test(r.stderr), true);
};
const removed = (what, r, sock) => {
  const yes = r.status === 2 && /removing a stale socket/.test(r.stderr) && /cannot read config/.test(r.stderr);
  ok(`${what}: start removes the socket and launches (exit 2 with the driver's config refusal)${yes ? '' : ` - start said: ${JSON.stringify(r.stderr.trim().slice(0, 300))}`}`, yes, true);
  ok(`${what}: ...and the socket file is gone`, existsSync(sock), false);
};

async function main() {
  const probe = runDir('pathcheck').sock;
  if (!control(`the socket path fits a unix socket address (${Buffer.byteLength(probe)} of 103 bytes)`, Buffer.byteLength(probe) <= 103, true)) return;

  // ── live: a reply envelope, so start refuses - an ERROR reply included, which is
  // what a driver whose page has closed answers `wait` with (driver.mjs, pg) ──
  for (const [name, reply] of [['live', '{"ok":true,"result":{"url":"about:blank"}}'], ['live, error reply', '{"ok":false,"error":"no open page at index 0"}']]) {
    const { rd, sock } = runDir(name.replace(/\W+/g, '-'));
    const lines = [];
    const srv = await listenHere(sock, null, (c, line) => { lines.push(line); c.write(`${reply}\n`); });
    const r = await start(rd);
    refused(name, r, sock);
    let cmd = null;
    try { cmd = JSON.parse(lines[0]); } catch {}
    ok(`${name}: the probe it sent is exactly one \`wait\` for 0 ms (reads a URL, acts on nothing, answers inside the 2 s bound)`,
      lines.length === 1 && cmd?.op === 'wait' && cmd?.ms === 0 && Object.keys(cmd).sort().join(',') === 'ms,op', true);
    srv.close();
  }

  // ── frozen: the connect completes, no reply ever comes ──
  {
    const { rd, sock } = runDir('frozen');
    const c = await listenChild(sock);
    c.kill('SIGSTOP');
    const state = (spawnSync('ps', ['-o', 'stat=', '-p', String(c.pid)], { encoding: 'utf8' }).stdout || '').trim();
    const stopped = control(`frozen: the listener is stopped (ps stat ${JSON.stringify(state)})`, state.startsWith('T'), true);
    const reached = control('frozen: a connect to it still completes (so this is the case a connect-only probe gets wrong)', await connects(sock), 'connect');
    if (stopped && reached) removed('frozen', await start(rd), sock);
    c.kill('SIGKILL');
    await exited(c);
  }

  // ── hangup: accepts, closes without a word ──
  {
    const { rd, sock } = runDir('hangup');
    const srv = await listenHere(sock, c => c.end(), null);
    if (control('hangup: a connect to it completes', await connects(sock), 'connect')) removed('hangup', await start(rd), sock);
    srv.close();
  }

  // ── garbage: a line that is not a reply envelope ──
  {
    const { rd, sock } = runDir('garbage');
    const srv = await listenHere(sock, null, (c, _line) => c.write('this is not a driver\n'));
    if (control('garbage: a connect to it completes', await connects(sock), 'connect')) removed('garbage', await start(rd), sock);
    srv.close();
  }

  // ── nobody: the socket file of a listener that was SIGKILLed and reaped ──
  {
    const { rd, sock } = runDir('nobody');
    const c = await listenChild(sock);
    c.kill('SIGKILL');
    await exited(c);
    if (control('nobody: the socket file outlives its SIGKILLed listener, and a connect to it is refused',
      existsSync(sock) && (await connects(sock)) === 'ECONNREFUSED', true)) removed('nobody', await start(rd), sock);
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
