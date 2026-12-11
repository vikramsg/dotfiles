import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** Host paths are supplied at the entry point, never read from the environment in workflows. */
export class Installation {
  static loginLine = 'if [ -d "$HOME/.local/share/osc7577/bin" ]; then PATH="$HOME/.local/share/osc7577/bin:$PATH"; fi';
  static loginComment = "# osc7577: program-resume wrappers first on PATH; keep while any plugin is installed.";
  static oldLoginLine = 'if [ -d "$HOME/.local/share/opencode-osc7577/bin" ]; then PATH="$HOME/.local/share/opencode-osc7577/bin:$PATH"; fi';
  static oldLoginComment = "# opencode-osc7577: the OSC 7577 wrapper first on PATH; remove with bin/opencode_osc7577.";

  constructor(root, env, runtime) {
    this.root = root;
    this.runtime = runtime;
    this.home = env.HOME;
    if (!this.home || !path.isAbsolute(this.home)) throw new Error("HOME must be an absolute path");
    this.bin = path.join(this.home, ".local/share/osc7577/bin");
    this.config = path.join(env.XDG_CONFIG_HOME || path.join(this.home, ".config"), "opencode");
    this.state = path.join(env.XDG_STATE_HOME || path.join(this.home, ".local/state"), "herdr-core");
    this.oldShare = path.join(this.home, ".local/share/opencode-osc7577");
    this.oldPlugin = path.join(this.config, "opencode-osc7577");
    this.legacy = path.join(this.home, ".local/bin/opencode-osc7577");
    this.loginFiles = [...new Set([path.join(this.home, ".profile"), path.join(env.ZDOTDIR || this.home, ".zprofile")])];
    this.path = env.PATH || "";
  }

  wrapper(plugin) {
    return path.join(this.root, "plugins", plugin, "bin", plugin);
  }

  agyRuntimeProblems() {
    const errors = [];
    if (!this.runtime.execve) errors.push("agy OSC 7577 requires Node 22.15+ with process.execve");
    const file = path.join(this.root, "plugins/agy/runtime/agy");
    try {
      if (!fs.lstatSync(file).isFile()) errors.push(`agy runtime must be a regular named module: ${file}`);
      fs.accessSync(file, fs.constants.R_OK);
    } catch { errors.push(`Missing or unreadable agy runtime: ${file}`); }
    return errors;
  }

  pluginLink() {
    return path.join(this.config, "osc7577-opencode");
  }

  resolve(program) {
    return this.path.split(":").map((dir) => path.resolve(dir || ".", program)).find((file) => {
      try { fs.accessSync(file, fs.constants.X_OK); return fs.statSync(file).isFile(); } catch { return false; }
    });
  }

  /** Inspect every saved state file before deciding that the legacy executable is disposable. */
  legacyRecords() {
    const records = [];
    if (!entry(this.state)) return records;
    for (const session of fs.readdirSync(this.state, { withFileTypes: true })) {
      if (!session.isDirectory() && !(session.isSymbolicLink() && fs.statSync(path.join(this.state, session.name)).isDirectory())) continue;
      const file = path.join(this.state, session.name, "terminals.json");
      if (!entry(file)) continue;
      let saved;
      try {
        saved = JSON.parse(fs.readFileSync(file, "utf8"));
      } catch (error) {
        throw new Error(`Cannot inspect ${file}: ${error.message}`);
      }
      const terminals = saved?.terminals ?? saved;
      if (!terminals || typeof terminals !== "object") throw new Error(`Invalid terminal state in ${file}`);
      for (const terminal of Object.values(terminals)) {
        if (!terminal || typeof terminal !== "object") throw new Error(`Invalid terminal in ${file}`);
        const visit = (value) => {
          if (!value || typeof value !== "object") return false;
          if (Array.isArray(value.argv) && value.argv[0] === "opencode-osc7577") return true;
          return Object.values(value).some(visit);
        };
        if (visit(terminal.resume)) records.push(`${session.name}: ${terminal.address ?? "(unknown address)"}`);
      }
    }
    return records;
  }

  /** Preflight managed artifacts and login edits before the first filesystem mutation. */
  preflight(plugin) {
    if (plugin === "agy") {
      const errors = this.agyRuntimeProblems();
      if (errors.length) throw new Error(errors.join("\n"));
    }
    const records = this.legacyRecords();
    for (const directory of [path.dirname(this.bin), this.bin]) {
      const stat = entry(directory);
      if (stat && (!stat.isDirectory() || stat.isSymbolicLink())) throw new Error(`Unmanaged directory: ${directory}`);
    }
    for (const plugin of ["opencode", "agy"]) {
      managedLink(path.join(this.bin, plugin), [`/bin/osc7577/plugins/${plugin}/bin/${plugin}`]);
    }
    managedLink(this.pluginLink(), ["/bin/osc7577/plugins/opencode"]);
    managedLink(this.oldPlugin, ["/bin/opencode_osc7577/plugin"]);
    managedLink(this.legacy, ["/bin/opencode_osc7577/bin/opencode", "/bin/osc7577/plugins/opencode/bin/opencode"]);
    const old = entry(this.oldShare);
    let oldPath = null;
    if (old) {
      if (!old.isDirectory() || old.isSymbolicLink()) throw new Error(`Unmanaged directory: ${this.oldShare}`);
      if (fs.readdirSync(this.oldShare).some((name) => name !== "bin")) throw new Error(`Unexpected contents: ${this.oldShare}`);
      const oldBin = path.join(this.oldShare, "bin");
      managedLink(oldBin, ["/bin/opencode_osc7577/bin"], [this.bin]);
      oldPath = entry(oldBin) && fs.readlinkSync(oldBin) === this.bin ? "bridge" : "original";
    }
    const loginEdits = this.loginFiles.flatMap((file) => {
      if (!entry(file)) return [];
      const content = fs.readFileSync(file, "utf8");
      const lines = content.split("\n").filter((line) => ![
        Installation.loginLine, Installation.loginComment, Installation.oldLoginLine, Installation.oldLoginComment,
      ].includes(line));
      while (lines.at(-1) === "") lines.pop();
      const updated = `${lines.join("\n")}${lines.length ? "\n\n" : ""}${Installation.loginComment}\n${Installation.loginLine}\n`;
      if (content !== updated) fs.accessSync(file, fs.constants.W_OK);
      return [{ file, content, updated }];
    });
    return { records, loginEdits, oldPath,
      oldOpenCode: Boolean(oldPath === "original" || entry(this.oldPlugin) || entry(this.legacy) || records.length) };
  }

  install(plugin, log, removeOldPath = false) {
    const prepared = this.preflight(plugin);
    if (removeOldPath) {
      if (!prepared.oldPath) {
        log("No legacy PATH bridge remains.");
        return;
      }
      if (prepared.oldPath !== "bridge") throw new Error("Run migrate-cleanup before refreshing launcher environments and cleaning the old PATH.");
      const freshPath = this.path.split(":").some((dir) => path.resolve(dir || ".") === this.bin);
      const installed = ["opencode", "agy"].filter((name) => entry(path.join(this.bin, name)));
      if (!freshPath || installed.some((name) => this.resolve(name) !== path.join(this.bin, name))) {
        throw new Error("Current PATH is not refreshed. Refresh all launcher environments, including terminal servers and shells, before cleaning the old PATH.");
      }
    }
    const plugins = new Set(plugin ? [plugin] : []);
    if (prepared.oldOpenCode) plugins.add("opencode");
    for (const name of plugins) {
      link(this.wrapper(name), path.join(this.bin, name));
      if (name === "opencode") link(path.join(this.root, "plugins/opencode"), this.pluginLink());
      log(`Installed ${name}: ${path.join(this.bin, name)}`);
    }
    if (prepared.records.length) {
      link(this.wrapper("opencode"), this.legacy);
      log(`Retained ${this.legacy}; reopen these saved terminals before rerunning migrate-cleanup:`);
      for (const record of prepared.records) log(`  ${record}`);
    } else if (entry(this.legacy)) fs.unlinkSync(this.legacy);
    if (entry(this.oldPlugin)) fs.unlinkSync(this.oldPlugin);
    if (prepared.oldPath && removeOldPath) {
      const oldBin = path.join(this.oldShare, "bin");
      fs.unlinkSync(oldBin);
      fs.rmdirSync(this.oldShare);
      log(`Removed legacy PATH bridge: ${this.oldShare}`);
    } else if (prepared.oldPath) {
      // Running terminal servers keep their captured PATH; do not bypass token isolation there.
      link(this.bin, path.join(this.oldShare, "bin"));
      log(`Retained PATH bridge: ${this.oldShare}/bin -> ${this.bin}`);
      log("After all launcher environments, including terminal servers and shells, are refreshed, run just osc7577-cleanup-old-path.");
    }
    // Writing through a login symlink preserves both its identity and the target's permissions.
    for (const { file, content, updated } of prepared.loginEdits) {
      if (content !== updated) fs.writeFileSync(file, updated);
      if (updated.includes("opencode-osc7577")) log(`Inspect unmanaged old-name lines in ${file}; they were preserved.`);
    }
  }

  /** Read-only filesystem/PATH checks do not establish live terminal report acceptance. */
  verify(plugin, log) {
    const errors = [];
    const check = (condition, message) => { if (!condition) errors.push(message); };
    const selected = plugin ? [plugin] : ["opencode", "agy"].filter((name) => entry(path.join(this.bin, name)));
    check(selected.length > 0, "No OSC 7577 plugins installed");
    for (const name of selected) {
      const executable = path.join(this.bin, name);
      check(isLinkTo(executable, this.wrapper(name)), `Wrong or broken wrapper link: ${executable}`);
      const resolved = this.resolve(name);
      check(resolved === executable, `${name} does not resolve through ${this.bin} first on PATH`);
      if (name === "opencode") check(isLinkTo(this.pluginLink(), path.join(this.root, "plugins/opencode")), `Wrong or broken plugin link: ${this.pluginLink()}`);
      if (name === "agy") errors.push(...this.agyRuntimeProblems());
    }
    const records = this.legacyRecords();
    const old = entry(this.oldShare);
    if (old) {
      const bridged = old.isDirectory() && !old.isSymbolicLink() &&
        fs.readdirSync(this.oldShare).every((name) => name === "bin") &&
        isLinkTo(path.join(this.oldShare, "bin"), this.bin);
      check(bridged, `Unmigrated or unmanaged legacy PATH: ${this.oldShare}`);
      if (bridged) log("Legacy PATH bridge retained until all launcher environments are refreshed; then run just osc7577-cleanup-old-path.");
    }
    check(!entry(this.oldPlugin), `Old plugin remains: ${this.oldPlugin}`);
    if (records.length) check(isLinkTo(this.legacy, this.wrapper("opencode")), "Legacy resume records need the compatibility alias");
    else check(!entry(this.legacy), `Unneeded legacy alias remains: ${this.legacy}`);
    for (const file of this.loginFiles) {
      if (!entry(file)) continue;
      const content = fs.readFileSync(file, "utf8");
      const lines = content.trimEnd().split("\n");
      check(lines.filter((line) => line === Installation.loginLine).length === 1 &&
        lines.at(-1) === Installation.loginLine && lines.at(-2) === Installation.loginComment,
      `Shared PATH block must occur once at the end of ${file}`);
      check(!content.includes("opencode-osc7577"), `Old login lines remain in ${file}`);
    }
    for (const error of errors) log(`ERROR: ${error}`);
    if (!errors.length) log(`OSC 7577 filesystem/PATH checks passed: ${selected.join(", ")}`);
    this.liveGuidance(log);
    return errors.length === 0;
  }

  liveGuidance(log) {
    log("Live checks (use existing panes for both opencode and agy; no tokens/environment dumps):");
    log("  rex block call -b <existing-block-id> program_resume_records");
    log(`  jq '(.terminals // .) | .. | objects | select(has("resume")) | {address, resume}' '${this.state}/<existing-session>/terminals.json'`);
    log("Check idle switches, cwd/flags, home or /clear, and clean quit. agy records must omit --settings and initial prompts.");
    log("Terminal-loss preservation and restoration require an authorized restart; filesystem checks do not verify them.");
  }

  retire(plugin, log) {
    log(`Retire ${plugin} only after the installed upstream reports OSC 7577 switches/home/quit and preserves terminal-loss records.`);
    if (plugin === "opencode") {
      const records = this.legacyRecords();
      if (records.length) {
        log("Legacy opencode-osc7577 records still need the compatibility alias:");
        for (const record of records) log(`  ${record}`);
      }
      log('Remove "./osc7577-opencode" from opencode/cli.json and its package link: ' + this.pluginLink());
      log(`Remove ${this.legacy} only after no legacy resume records remain.`);
    } else {
      log("agy/statusline.sh only publishes AGY_OSC7577_STATE: remove it, its link step in root just agy, and statusLine from agy/settings.json.");
      log("On each host, remove the ~/.gemini/antigravity-cli/statusline.sh symlink and statusLine from ~/.gemini/antigravity-cli/settings.json; the settings merge never deletes keys.");
    }
    log(`Remove plugins/${plugin}/, its plugin-specific tests, root just ${plugin}'s install-${plugin} delegation, and ${path.join(this.bin, plugin)}.`);
    log("Keep core/, shared PATH/login blocks and the other plugin. Remove shared setup only after the last plugin retires.");
    log("Keep any legacy PATH bridge until all launcher environments are refreshed; then run just osc7577-cleanup-old-path.");
    log("Modern records name opencode or agy and continue to work without the wrappers. This command changes nothing.");
  }
}

function entry(file) {
  try { return fs.lstatSync(file); } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}

function managedLink(file, suffixes, exactTargets = []) {
  const stat = entry(file);
  if (!stat) return;
  const target = stat.isSymbolicLink() ? fs.readlinkSync(file) : null;
  if (target === null || !(exactTargets.includes(target) || suffixes.some((suffix) => target.endsWith(suffix)))) {
    throw new Error(`Unmanaged artifact: ${file}`);
  }
}

function link(source, target) {
  fs.mkdirSync(path.dirname(target), { recursive: true });
  if (entry(target) && fs.readlinkSync(target) === source) return;
  const directory = fs.mkdtempSync(path.join(path.dirname(target), `.${path.basename(target)}-link-`));
  try {
    const staged = path.join(directory, "link");
    fs.symlinkSync(source, staged);
    // Keep the old executable lookup usable until the replacement is ready.
    fs.renameSync(staged, target);
  } finally {
    fs.rmSync(directory, { recursive: true, force: true });
  }
}

function isLinkTo(file, expected) {
  try {
    return fs.lstatSync(file).isSymbolicLink() && fs.readlinkSync(file) === expected &&
      fs.realpathSync(file) === fs.realpathSync(expected);
  } catch { return false; }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const [action, plugin] = process.argv.slice(2);
    const installation = new Installation(path.dirname(fileURLToPath(import.meta.url)), process.env,
      { execve: typeof process.execve === "function" });
    const log = (text) => console.log(text);
    if (action === "install-opencode" || action === "install-agy") installation.install(action.slice("install-".length), log);
    else if (action === "migrate-cleanup") installation.install(null, log);
    else if (action === "cleanup-old-path") installation.install(null, log, true);
    else if (action === "verify" && (!plugin || ["opencode", "agy"].includes(plugin))) {
      if (!installation.verify(plugin, log)) process.exitCode = 1;
    } else if (action === "retire-opencode" || action === "retire-agy") installation.retire(action.slice("retire-".length), log);
    else throw new Error("Usage: node install.js install-opencode|install-agy|migrate-cleanup|cleanup-old-path|verify [opencode|agy]|retire-opencode|retire-agy");
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
