// Run one OpenCode session with every process inside srt.
//
// Usage: node run-sandboxed.mjs SPEC.json
//
// SPEC fields: root, ctl, out, workdir, relayPort, relayPid, serverPort, model,
// prompt, timeoutSec, denyWrite, expectSkills, and for preflight preflightOnly
// and probeCommand (a shell command run in the sandbox instead of a session).
// The OpenCode server password is read from `${ctl}/server-password`.
// srt is loaded from ../srt/node_modules, or from SRT_DIR (the package's own
// directory) when set. Exits 0 only when the session's client exited 0; a
// preflight exits 0 when the server started and every expected skill registered.
// SIGINT or SIGTERM stops the sandboxed processes and exits non-zero.
//
// Policy: the srt settings written by mk-sandbox.sh, plus one dedicated loopback
// port for this run's private OpenCode server. srt has no setting for that
// narrower than allowLocalBinding, which would also open every host loopback
// port, so this runner adds two seatbelt rules for that single port next to
// srt's own rules for its proxy port:
//   (allow network-bind (local ip "localhost:<serverPort>"))
//   (allow network-inbound (local ip "localhost:<serverPort>"))
//   (allow network-outbound (remote ip "localhost:<serverPort>"))
//   (allow network-outbound (remote ip "localhost:<relayPort>"))
// OpenCode ignores HTTP_PROXY both for the client's connection to its server
// and for the server's model requests, so both need a direct outbound rule,
// each for one port; srt's proxy allowlist holds the same two ports for tools
// that do use the proxy. The relay's listener must belong to SPEC.relayPid. The client starts only after the host has checked
// that the listener on that port belongs to the sandboxed server process tree,
// and a watchdog stops the run if the server exits or the listener changes, so
// the port never leads to a host process while sandboxed processes run.
//
// The installed srt package is not modified: the rules are inserted into the
// wrapped command string this runner gets back from srt.

import { spawn, execFileSync } from 'node:child_process';
import { readFileSync, writeFileSync, createWriteStream, copyFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const spec = JSON.parse(readFileSync(process.argv[2], 'utf8'));
const { root, ctl, out, relayPort, serverPort, model, prompt, timeoutSec } = spec;
const here = fileURLToPath(new URL('.', import.meta.url));
const srtDir = process.env.SRT_DIR || join(here, '../srt/node_modules/@anthropic-ai/sandbox-runtime');
const { SandboxManager } = await import(pathToFileURL(join(srtDir, 'dist/index.js')).href);
const srtVersion = JSON.parse(readFileSync(join(srtDir, 'package.json'), 'utf8')).version;
// The added rules below are spliced into the profile text this version generates.
if (srtVersion !== '0.0.83') throw new Error(`srt ${srtVersion} found; this runner needs srt 0.0.83`);
const password = readFileSync(join(ctl, 'server-password'), 'utf8').trim();
const work = spec.workdir ?? join(root, 'work');
const report = { srtVersion, serverPort, relayPort, model, timeoutSec, events: [] };
const t0 = Date.now();
const note = (event, extra = {}) => report.events.push({ t: (Date.now() - t0) / 1000, event, ...extra });

const settings = JSON.parse(readFileSync(join(ctl, 'srt-settings.json'), 'utf8'));
settings.network.allowedDomains = [`127.0.0.1:${relayPort}`, `127.0.0.1:${serverPort}`];
// Paths the session may read but not change, such as the fixture's guidance.
settings.filesystem.denyWrite = [...settings.filesystem.denyWrite, ...(spec.denyWrite ?? [])];
// srt grants read access to its Java proxy agent and names it in JAVA_TOOL_OPTIONS;
// a copy inside ROOT keeps the host checkout's path out of the sandbox.
const jarCopy = join(root, 'bin', 'srt-proxy-agent.jar');
copyFileSync(join(srtDir, 'vendor/java-proxy-agent/srt-proxy-agent.jar'), jarCopy);
settings.javaAgentJarPath = jarCopy;
report.policy = settings;
process.chdir(work);
await SandboxManager.initialize(settings, undefined, true);
const proxyPort = SandboxManager.getProxyPort();
const anchor = `(allow network-outbound (remote ip "localhost:${proxyPort}"))`;
const extraRules = [
  `(allow network-bind (local ip "localhost:${serverPort}"))`,
  `(allow network-inbound (local ip "localhost:${serverPort}"))`,
  `(allow network-outbound (remote ip "localhost:${serverPort}"))`,
  `(allow network-outbound (remote ip "localhost:${relayPort}"))`,
];
report.addedRules = extraRules;

const shq = (s) => `'${String(s).replaceAll("'", `'\\''`)}'`;
// Inside the sandbox: put TMPDIR back under ROOT and send loopback through the proxy.
const inner = (cmd) =>
  `cd ${shq(work)} && exec /usr/bin/env TMPDIR=${shq(root + '/tmp/')} NO_PROXY= no_proxy= ${cmd}`;

async function wrap(cmd) {
  const { argv, env } = await SandboxManager.wrapWithSandboxArgv(inner(cmd), 'bash');
  const wrapped = argv[argv.length - 1];
  const hits = wrapped.split(anchor).length - 1;
  if (hits !== 1) throw new Error(`profile anchor found ${hits} times, expected 1`);
  if (/allow network-outbound \(remote ip "localhost:\*"\)/.test(wrapped)) {
    throw new Error('profile unexpectedly allows all loopback outbound');
  }
  // Only the policy part: the wrapped command itself may name host paths (probe targets).
  if (wrapped.slice(0, wrapped.lastIndexOf(' -c ')).includes(here.replace(/\/scripts\/$/, ''))) {
    throw new Error('profile still references the host checkout');
  }
  argv[argv.length - 1] = wrapped.replace(anchor, `${anchor}\n${extraRules.join('\n')}`);
  // The per-run server password goes in the environment, not the command line.
  return { argv, env: { ...process.env, ...env, OPENCODE_PASSWORD: password } };
}

function start(name, cmd, stdoutFile, stderrFile) {
  return wrap(cmd).then(({ argv, env }) => {
    const child = spawn(argv[0], argv.slice(1), { env, cwd: work, detached: true, stdio: ['ignore', 'pipe', 'pipe'] });
    child.stdout.pipe(createWriteStream(stdoutFile));
    child.stderr.pipe(createWriteStream(stderrFile));
    child.done = new Promise((resolve) => child.on('exit', (code, signal) => resolve({ code, signal })));
    note(`${name} started`, { pid: child.pid });
    return child;
  });
}

const killTree = (child) => {
  try { process.kill(-child.pid, 'SIGTERM'); } catch {}
};

function ancestors(pid) {
  const chain = [];
  for (let p = pid; p > 1 && chain.length < 50; ) {
    chain.push(p);
    p = Number(execFileSync('/bin/ps', ['-o', 'ppid=', '-p', String(p)]).toString().trim() || 0);
  }
  return chain;
}

function listenerPids(port = serverPort) {
  try {
    const out = execFileSync('/usr/sbin/lsof', ['-nP', `-iTCP@127.0.0.1:${port}`, '-sTCP:LISTEN', '-Fp']);
    return out.toString().split('\n').filter((l) => l.startsWith('p')).map((l) => Number(l.slice(1)));
  } catch {
    return [];
  }
}

const relayOwned = () => {
  const pids = listenerPids(relayPort);
  return pids.length > 0 && pids.every((p) => ancestors(p).includes(spec.relayPid));
};

let server, client, probe, exitCode = 1;
let stopped = false;
for (const sig of ['SIGINT', 'SIGTERM']) {
  process.on(sig, () => {
    if (stopped) return;
    stopped = true;
    note(`stopped by ${sig}`);
    for (const child of [probe, client, server]) if (child) killTree(child);
    SandboxManager.reset().finally(() => process.exit(130));
  });
}
try {
  report.relayListenerOwned = relayOwned();
  note('relay listener check', { owned: report.relayListenerOwned, relayPid: spec.relayPid });
  if (!report.relayListenerOwned) throw new Error(`listener on ${relayPort} is not the relay`);
  server = await start('server', `${shq(root + '/bin/opencode')} serve --hostname 127.0.0.1 --port ${serverPort} --print-logs --log-level ${spec.serverLogLevel ?? 'info'}`,
    join(out, 'server.stdout'), join(out, 'server.stderr'));
  let pids = [];
  for (let i = 0; i < 150 && pids.length === 0; i++) {
    await new Promise((r) => setTimeout(r, 200));
    pids = listenerPids();
  }
  const owned = pids.length > 0 && pids.every((p) => ancestors(p).includes(server.pid));
  report.listener = { pids, serverPid: server.pid, ownedBySandboxedServer: owned };
  note('listener check', report.listener);
  if (!owned) throw new Error(`listener on ${serverPort} missing or not owned by the sandboxed server`);

  // Preflight without a model call: what the server offers this workspace.
  const auth = 'Basic ' + Buffer.from(`opencode:${password}`).toString('base64');
  report.preflight = {};
  let skillsOk = false;
  for (const path of ['/api/skill', '/api/agent', '/api/config']) {
    const url = `http://127.0.0.1:${serverPort}${path}?location[directory]=${encodeURIComponent(work)}`;
    let res, body;
    // Skills register in the background after startup; wait up to 15 s for them.
    for (let i = 0; i < 30; i++) {
      res = await fetch(url, { headers: { authorization: auth } });
      body = await res.text();
      const ids = path === '/api/skill' ? (JSON.parse(body).data ?? []).map((s) => s.id) : [];
      if (path === '/api/skill') skillsOk = (spec.expectSkills ?? []).every((s) => ids.includes(s));
      if (path !== '/api/skill' || skillsOk) break;
      await new Promise((r) => setTimeout(r, 500));
    }
    writeFileSync(join(out, `preflight${path.replaceAll('/', '_')}.json`), body);
    report.preflight[path] = res.status;
  }
  report.preflight.expectedSkillsRegistered = skillsOk;
  note('preflight', report.preflight);
  if (!skillsOk) throw new Error(`expected skills not registered: ${spec.expectSkills}`);
  if (spec.preflightOnly) {
    probe = await start('probe', spec.probeCommand, join(out, 'probes.txt'), join(out, 'probes.stderr'));
    const res = await probe.done;
    note('probe exited', res);
    exitCode = res.code === 0 ? 0 : 1;
    throw new Error('preflight only: no session started');
  }

  client = await start('client',
    `${shq(root + '/bin/opencode')} run --server http://127.0.0.1:${serverPort} --format json --auto --model ${shq(model)} ${shq(prompt)}`,
    join(out, 'client.jsonl'), join(out, 'client.stderr'));
  let stoppedEarly = false;
  const timer = setTimeout(() => { stoppedEarly = true; note('timeout'); killTree(client); }, timeoutSec * 1000);
  let watchdogChecks = 0;
  const watchdog = setInterval(() => {
    const now = listenerPids();
    watchdogChecks++;
    if (now.length === 0 || !now.every((p) => ancestors(p).includes(server.pid)) || !relayOwned()) {
      stoppedEarly = true;
      note('watchdog: a listener was lost or changed, stopping client', { pids: now });
      killTree(client);
    }
  }, 2000);
  let clientDone = false;
  server.done.then(() => {
    if (clientDone) return;
    stoppedEarly = true;
    note('watchdog: server exited, stopping client');
    killTree(client);
  });
  const res = await client.done;
  clientDone = true;
  clearTimeout(timer);
  clearInterval(watchdog);
  report.watchdogChecks = watchdogChecks;
  note('client exited', res);
  exitCode = res.code === 0 && !stoppedEarly ? 0 : 1;
} catch (err) {
  note('error', { message: String(err.message ?? err) });
} finally {
  if (probe) killTree(probe);
  if (client) killTree(client);
  if (server) { killTree(server); note('server exited', await server.done); }
  const store = SandboxManager.getSandboxViolationStore();
  report.violations = store.getViolations(500).map((v) => ({ ...v, command: undefined, commandText: undefined, encodedCommand: undefined }));
  report.violationCount = store.getTotalCount();
  report.seconds = (Date.now() - t0) / 1000;
  writeFileSync(join(out, 'run.json'), JSON.stringify(report, null, 2));
  await SandboxManager.reset();
}
process.exit(exitCode);
