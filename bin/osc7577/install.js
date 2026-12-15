import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

/** Host paths are supplied at the entry point, never read from the environment in workflows. */
export class Installation {
  static loginLine = 'if [ -d "$HOME/.local/share/osc7577/bin" ]; then PATH="$HOME/.local/share/osc7577/bin:$PATH"; fi';
  static loginComment = "# osc7577: program-resume wrappers first on PATH; keep while any plugin is installed.";

  constructor(root, env, runtime) {
    this.root = root;
    this.runtime = runtime;
    this.home = env.HOME;
    if (!this.home || !path.isAbsolute(this.home)) throw new Error("HOME must be an absolute path");
    this.bin = path.join(this.home, ".local/share/osc7577/bin");
    this.state = path.join(env.XDG_STATE_HOME || path.join(this.home, ".local/state"), "herdr-core");
    this.loginFiles = [...new Set([path.join(this.home, ".profile"), path.join(env.ZDOTDIR || this.home, ".zprofile")])];
    this.path = env.PATH || "";
  }

  wrapper() {
    return path.join(this.root, "plugins/agy/bin/agy");
  }

  executable() {
    return path.join(this.bin, "agy");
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

  resolve(program) {
    return this.path.split(":").map((dir) => path.resolve(dir || ".", program)).find((file) => {
      try { fs.accessSync(file, fs.constants.X_OK); return fs.statSync(file).isFile(); } catch { return false; }
    });
  }

  /** Preflight the managed link and login edits before the first filesystem mutation. */
  preflight() {
    const errors = this.agyRuntimeProblems();
    if (errors.length) throw new Error(errors.join("\n"));
    for (const directory of [path.dirname(this.bin), this.bin]) {
      const stat = entry(directory);
      if (stat && (!stat.isDirectory() || stat.isSymbolicLink())) throw new Error(`Unmanaged directory: ${directory}`);
    }
    managedLink(this.executable(), "/bin/osc7577/plugins/agy/bin/agy");
    return this.loginFiles.flatMap((file) => {
      if (!entry(file)) return [];
      const content = fs.readFileSync(file, "utf8");
      const lines = content.split("\n").filter((line) => ![Installation.loginLine, Installation.loginComment].includes(line));
      while (lines.at(-1) === "") lines.pop();
      const updated = `${lines.join("\n")}${lines.length ? "\n\n" : ""}${Installation.loginComment}\n${Installation.loginLine}\n`;
      if (content !== updated) fs.accessSync(file, fs.constants.W_OK);
      return [{ file, content, updated }];
    });
  }

  install(log) {
    const loginEdits = this.preflight();
    link(this.wrapper(), this.executable());
    log(`Installed agy: ${this.executable()}`);
    // Writing through a login symlink preserves both its identity and the target's permissions.
    for (const { file, content, updated } of loginEdits) {
      if (content !== updated) fs.writeFileSync(file, updated);
    }
  }

  /** Read-only filesystem/PATH checks do not establish live terminal report acceptance. */
  verify(log) {
    const errors = [];
    const check = (condition, message) => { if (!condition) errors.push(message); };
    const executable = this.executable();
    check(isLinkTo(executable, this.wrapper()), `Wrong or broken wrapper link: ${executable}`);
    check(this.resolve("agy") === executable, `agy does not resolve through ${this.bin} first on PATH`);
    errors.push(...this.agyRuntimeProblems());
    for (const file of this.loginFiles) {
      if (!entry(file)) continue;
      const lines = fs.readFileSync(file, "utf8").trimEnd().split("\n");
      check(lines.filter((line) => line === Installation.loginLine).length === 1 &&
        lines.at(-1) === Installation.loginLine && lines.at(-2) === Installation.loginComment,
      `Shared PATH block must occur once at the end of ${file}`);
    }
    for (const error of errors) log(`ERROR: ${error}`);
    if (!errors.length) log("OSC 7577 filesystem/PATH checks passed: agy");
    this.liveGuidance(log);
    return errors.length === 0;
  }

  liveGuidance(log) {
    log("Live checks (use existing agy panes; no tokens/environment dumps):");
    log("  rex block call -b <existing-block-id> program_resume_records");
    log(`  jq '(.terminals // .) | .. | objects | select(has("resume")) | {address, resume}' '${this.state}/<existing-session>/terminals.json'`);
    log("Check idle switches, cwd/flags, /clear, and clean quit. Records must omit --settings and initial prompts.");
    log("Terminal-loss preservation and restoration require an authorized restart; filesystem checks do not verify them.");
  }

  retire(log) {
    log("Once the installed agy reports OSC 7577 itself, remove:");
    log("  bin/osc7577/, and the osc7577 recipes and install-agy delegation in the root justfile");
    log("  the AGY_OSC7577_STATE publication in agy/statusline.sh");
    log("  the osc7577 PATH entries in zsh/.zshenv and zsh/.zshrc");
    log(`  ${this.executable()}, then ${this.bin} if it is empty`);
    log(`  the osc7577 lines at the end of ${this.loginFiles.join(" and ")}`);
    log("This command changes nothing.");
  }
}

function entry(file) {
  try { return fs.lstatSync(file); } catch (error) {
    if (error.code === "ENOENT") return null;
    throw error;
  }
}

function managedLink(file, suffix) {
  const stat = entry(file);
  if (!stat) return;
  if (!stat.isSymbolicLink() || !fs.readlinkSync(file).endsWith(suffix)) throw new Error(`Unmanaged artifact: ${file}`);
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
    const [action] = process.argv.slice(2);
    const installation = new Installation(path.dirname(fileURLToPath(import.meta.url)), process.env,
      { execve: typeof process.execve === "function" });
    const log = (text) => console.log(text);
    if (action === "install-agy") installation.install(log);
    else if (action === "verify") {
      if (!installation.verify(log)) process.exitCode = 1;
    } else if (action === "retire-agy") installation.retire(log);
    else throw new Error("Usage: node install.js install-agy|verify|retire-agy");
  } catch (error) {
    console.error(error.message);
    process.exitCode = 1;
  }
}
