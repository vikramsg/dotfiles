// Gives the panes of a row or column equal widths or heights when a pane is added to it
// or removed from it, however that happened (a split key, terminal.open, mux-split-go, a
// close, `exit`). Herdr runs a mod only while it is shown, so main-modded shows this one as
// a floating block that draws nothing. What to equalize is decided in equalize.js; this
// watches panes() and reads and writes the app's layout document on the space's machine
// through `hc connect`, so it works for this Mac and for remote machines alike.

import { View, div } from "gpui-kit";
import { checking, exec, machines, notify, panes } from "herdr";
import { paneSets, plan, shapeOf, shapePanes } from "./equalize.js";

const DOC = "herdr-app";
// doc.set fails on a stale version when the app wrote the document in between; read it
// again and retry, this many times.
const ATTEMPTS = 5;
// panes() shows a pane gone before the app saves that in the document (about 0.6 s after
// Ctrl+D), so a read waits for the document to have panes()' panes: this many reads,
// READ_GAP_MS apart, after which it goes on with what it read.
const READS = 30;
const READ_GAP_MS = 100;

// One JSON-RPC call through `hc connect` on that machine, after its hello. exec has no
// stdin, so the two request lines go as arguments; a document is a few kB.
async function rpc(machine, method, params) {
  const calls = [
    { jsonrpc: "2.0", id: 0, method: "hello", params: {} },
    { jsonrpc: "2.0", id: 1, method, params },
  ].map((call) => JSON.stringify(call));
  const r = await exec("zsh", ["-lc", 'printf "%s\\n" "$1" "$2" | hc connect', "pane-equalize", ...calls], { on: machine });
  const reply = r.stdout
    .split("\n")
    .filter((line) => line.trim().startsWith("{"))
    .map((line) => JSON.parse(line))
    .find((message) => message.id === 1);
  if (!reply) throw new Error(`hc connect gave no reply to ${method}: ${(r.stderr || `exit ${r.code}`).trim()}`);
  return reply;
}

export default class PaneEqualize extends View {
  init() {
    // Per machine (null: this computer): the shape last seen, null until the first read;
    // ready, whether machines() has its layout; epoch, raised when it becomes ready
    // (startup or a connect) so an older sync's shape is dropped; running and again, so
    // syncs of one machine run one at a time.
    this.machines = new Map();
    // paneSets() of the last render, to see which machines' panes changed.
    this.seen = new Map();
  }

  state(machine) {
    if (!this.machines.has(machine)) this.machines.set(machine, { shape: null, epoch: 0, ready: false, running: false, again: false });
    return this.machines.get(machine);
  }

  sync(machine, cx) {
    const s = this.state(machine);
    if (s.running) {
      s.again = true;
      return;
    }
    s.running = true;
    cx.spawn(async (cx) => {
      try {
        do {
          s.again = false;
          await this.settle(machine, s, cx);
        } while (s.again);
      } catch (e) {
        notify({ title: "Could not equalize the panes", body: String(e?.message ?? e), level: "warning" });
      } finally {
        s.running = false;
      }
    });
  }

  // Reads the document; the first read of a machine only records its shape, so opening
  // the window or connecting a machine keeps the ratios it has.
  async settle(machine, s, cx) {
    const epoch = s.epoch;
    for (let attempt = 0; attempt < ATTEMPTS; attempt++) {
      const { value, version } = await this.read(machine, cx);
      const step = s.shape === null ? { doc: null, shape: shapeOf(value) } : plan(s.shape, value);
      if (step.doc !== null) {
        const set = await rpc(machine, "doc.set", { name: DOC, value: step.doc, version });
        if (set.error?.data?.kind === "conflict") continue;
        if (set.error) throw new Error(`doc.set: ${set.error.message}`);
      }
      if (s.epoch === epoch) s.shape = step.shape;
      return;
    }
    throw new Error(`doc.set kept losing to other writes on ${machine ?? "this computer"}`);
  }

  async read(machine, cx) {
    for (let read = 1; ; read++) {
      const got = await rpc(machine, "doc.get", { name: DOC });
      if (got.error) throw new Error(`doc.get: ${got.error.message}`);
      const shown = paneSets(panes()).get(machine) ?? "";
      if (read === READS || shapePanes(shapeOf(got.result.value), machine) === shown) return got.result;
      await cx.sleep(READ_GAP_MS);
    }
  }

  render(cx) {
    if (checking()) return div();
    const listed = machines();
    for (const [name, s] of this.machines) if (!listed.some((m) => m.name === name)) s.ready = false;
    for (const { name, layout } of listed) {
      const s = this.state(name);
      const ready = layout === "ready";
      if (ready && !s.ready) {
        s.shape = null;
        s.epoch++;
        this.sync(name, cx);
      }
      s.ready = ready;
    }
    const sets = paneSets(panes());
    for (const machine of new Set([...sets.keys(), ...this.seen.keys()])) {
      if ((sets.get(machine) ?? "") !== (this.seen.get(machine) ?? "") && this.state(machine).ready) this.sync(machine, cx);
    }
    this.seen = sets;
    return div();
  }
}
