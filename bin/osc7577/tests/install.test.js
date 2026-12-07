import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { spawnSync } from "node:child_process";
import { Installation } from "../install.js";
import { temporary } from "./fixtures.js";

function fixture(t, overrides = {}) {
  const home = temporary(t);
  const root = path.resolve(import.meta.dirname, "..");
  const env = { HOME: home, PATH: `${home}/.local/share/osc7577/bin:/usr/bin:/bin`, ...overrides };
  return { home, root, env, installation: new Installation(root, env, { execve: true }), log: () => {} };
}

function symlink(source, target) {
  fs.mkdirSync(path.dirname(target), { recursive: true });
  fs.symlinkSync(source, target);
}

function oldInstall(fixture) {
  const { home, installation } = fixture;
  symlink("/old/checkout/bin/opencode_osc7577/bin", path.join(installation.oldShare, "bin"));
  symlink("/old/checkout/bin/opencode_osc7577/plugin", installation.oldPlugin);
  symlink("/old/checkout/bin/opencode_osc7577/bin/opencode", installation.legacy);
  for (const file of installation.loginFiles) {
    fs.writeFileSync(file, `export PATH="$HOME/.local/bin:$PATH"\n${Installation.oldLoginComment}\n${Installation.oldLoginLine}\n`);
  }
  return home;
}

function savedState(fixture, content, name = "session") {
  const directory = path.join(fixture.installation.state, name);
  fs.mkdirSync(directory, { recursive: true });
  const file = path.join(directory, "terminals.json");
  fs.writeFileSync(file, content);
  return file;
}

test("independent installs add only selected links and are idempotent", (t) => {
  for (const first of ["opencode", "agy"]) {
    const context = fixture(t);
    context.installation.install(first, context.log);
    assert.deepEqual(fs.readdirSync(context.installation.bin), [first]);
    const stat = fs.lstatSync(path.join(context.installation.bin, first));
    context.installation.install(first, context.log);
    assert.equal(fs.lstatSync(path.join(context.installation.bin, first)).ino, stat.ino);
    context.installation.install(first === "agy" ? "opencode" : "agy", context.log);
    assert.deepEqual(fs.readdirSync(context.installation.bin).sort(), ["agy", "opencode"]);
    assert.equal(context.installation.verify(null, context.log), true);
  }
});

test("agy runtime failures refuse installation before mutation and fail read-only verification", (t) => {
  for (const failure of ["capability", "missing", "directory"]) {
    const context = fixture(t);
    context.installation.install("agy", context.log);
    if (failure === "capability") context.installation.runtime = { execve: false };
    else {
      context.installation.root = path.join(context.home, "source");
      if (failure === "directory") fs.mkdirSync(path.join(context.installation.root, "plugins/agy/runtime/agy"), { recursive: true });
    }
    const before = fs.readlinkSync(path.join(context.installation.bin, "agy"));
    assert.throws(() => context.installation.install("agy", context.log), /Node 22.15|runtime/);
    assert.equal(fs.readlinkSync(path.join(context.installation.bin, "agy")), before);
    assert.equal(context.installation.verify("agy", context.log), false);
  }
});

test("managed migration replaces old links and puts one shared block last in login files", (t) => {
  const context = fixture(t);
  oldInstall(context);
  context.installation.install(null, context.log);
  assert.equal(fs.readlinkSync(path.join(context.installation.oldShare, "bin")), context.installation.bin);
  assert.equal(fs.existsSync(context.installation.oldPlugin), false);
  assert.equal(fs.existsSync(context.installation.legacy), false);
  assert.equal(fs.realpathSync(path.join(context.installation.bin, "opencode")), context.installation.wrapper("opencode"));
  const first = fs.readFileSync(path.join(context.home, ".profile"), "utf8");
  context.installation.install(null, context.log);
  assert.equal(fs.readFileSync(path.join(context.home, ".profile"), "utf8"), first);
  assert.equal(context.installation.verify("opencode", context.log), true);
});

test("captured old server PATH still launches the wrapper with token isolation after migration", (t) => {
  const context = fixture(t);
  oldInstall(context);
  const real = path.join(context.home, "real");
  fs.mkdirSync(real);
  fs.writeFileSync(path.join(real, "opencode"), `#!/bin/sh
printf '%s\\n' "\${OSC7577_TOKEN-unset}" "\${OPENCODE_OSC7577_FD-unset}"
`, { mode: 0o755 });
  const capturedPath = `${context.installation.oldShare}/bin:${real}:/usr/bin:/bin`;
  context.installation.install("agy", context.log);
  const launched = spawnSync("opencode", [], {
    env: { PATH: capturedPath, OSC7577_TOKEN: "k".repeat(32) }, encoding: "utf8",
  });
  assert.equal(launched.status, 0, launched.stderr);
  assert.match(launched.stdout, /^unset\n3:\d+\n$/);
  assert.equal(fs.realpathSync(path.join(context.installation.oldShare, "bin/agy")), context.installation.wrapper("agy"));
});

test("old PATH cleanup requires staged migration and a refreshed caller, then removes only the bridge", (t) => {
  const context = fixture(t);
  oldInstall(context);
  assert.throws(() => context.installation.install(null, context.log, true), /Run migrate-cleanup/);
  context.installation.install(null, context.log);
  const refreshed = context.installation.path;
  context.installation.path = `${context.installation.oldShare}/bin:/usr/bin:/bin`;
  assert.throws(() => context.installation.install(null, context.log, true), /Current PATH is not refreshed/);
  assert.equal(fs.readlinkSync(path.join(context.installation.oldShare, "bin")), context.installation.bin);
  context.installation.path = refreshed;
  context.installation.install(null, context.log, true);
  assert.equal(fs.existsSync(context.installation.oldShare), false);
  assert.equal(context.installation.verify("opencode", context.log), true);
  context.installation.install(null, context.log, true);
});

test("a shared old PATH bridge does not reinstall an independently retired OpenCode plugin", (t) => {
  const context = fixture(t);
  oldInstall(context);
  context.installation.install("agy", context.log);
  fs.unlinkSync(path.join(context.installation.bin, "opencode"));
  fs.unlinkSync(context.installation.pluginLink());
  context.installation.install("agy", context.log);
  assert.deepEqual(fs.readdirSync(context.installation.bin), ["agy"]);
  assert.equal(context.installation.verify("agy", context.log), true);
});

test("legacy record inspection protects both the alias and the PATH bridge during final cleanup", (t) => {
  const context = fixture(t);
  oldInstall(context);
  const file = savedState(context, JSON.stringify([{ address: "term:a", resume: { argv: ["opencode-osc7577"] } }]));
  context.installation.install(null, context.log);
  fs.writeFileSync(file, "bad json");
  assert.throws(() => context.installation.install(null, context.log, true), /Cannot inspect/);
  assert.equal(fs.readlinkSync(path.join(context.installation.oldShare, "bin")), context.installation.bin);
  assert.equal(fs.realpathSync(context.installation.legacy), context.installation.wrapper("opencode"));
  fs.writeFileSync(file, JSON.stringify([{ address: "term:a", resume: { argv: ["opencode-osc7577"] } }]));
  context.installation.install(null, context.log, true);
  assert.equal(fs.existsSync(context.installation.oldShare), false);
  assert.equal(fs.realpathSync(context.installation.legacy), context.installation.wrapper("opencode"));
});

test("legacy records in array/object containers retain a working alias without rewriting state", (t) => {
  for (const container of ["array", "object"]) {
    const context = fixture(t);
    oldInstall(context);
    const terminal = { address: "term:a", resume: { words: { 42: { record: { argv: ["opencode-osc7577", "--session", "s"] } } } } };
    const content = JSON.stringify({ terminals: container === "array" ? [terminal] : { a: terminal } });
    const file = savedState(context, content);
    context.installation.install(null, context.log);
    assert.equal(fs.realpathSync(context.installation.legacy), context.installation.wrapper("opencode"));
    assert.equal(fs.readFileSync(file, "utf8"), content);
    assert.equal(context.installation.verify("opencode", context.log), true);
    fs.writeFileSync(file, JSON.stringify({ terminals: [{ ...terminal, resume: { argv: ["opencode"] } }] }));
    context.installation.install(null, context.log);
    assert.equal(fs.existsSync(context.installation.legacy), false);
  }
});

test("invalid or unreadable state refuses cleanup before any mutation", (t) => {
  for (const invalid of ["bad json", "null", '{"terminals":17}']) {
    const context = fixture(t);
    oldInstall(context);
    savedState(context, invalid);
    assert.throws(() => context.installation.install(null, context.log), /inspect|Invalid/);
    assert.equal(fs.lstatSync(context.installation.legacy).isSymbolicLink(), true);
    assert.equal(fs.existsSync(context.installation.bin), false);
    assert.equal(fs.readFileSync(path.join(context.home, ".profile"), "utf8").includes(Installation.oldLoginLine), true);
  }
  const context = fixture(t);
  oldInstall(context);
  const file = savedState(context, "{}");
  fs.unlinkSync(file);
  fs.mkdirSync(file);
  assert.throws(() => context.installation.install(null, context.log), /Cannot inspect/);
  assert.equal(fs.lstatSync(context.installation.legacy).isSymbolicLink(), true);
});

test("symlinked session directories cannot hide legacy records", (t) => {
  const context = fixture(t);
  oldInstall(context);
  const external = path.join(context.home, "saved-session");
  fs.mkdirSync(external);
  fs.writeFileSync(path.join(external, "terminals.json"), JSON.stringify([
    { address: "term:linked", resume: { argv: ["opencode-osc7577"] } },
  ]));
  symlink(external, path.join(context.installation.state, "linked"));
  context.installation.install(null, context.log);
  assert.equal(fs.realpathSync(context.installation.legacy), context.installation.wrapper("opencode"));
});

test("unmanaged files, links and extra old directory contents refuse preflight", (t) => {
  for (const artifact of ["file", "link", "extra", "shared-link", "other-plugin"]) {
    const context = fixture(t);
    oldInstall(context);
    if (artifact === "file") {
      fs.unlinkSync(context.installation.oldPlugin);
      fs.writeFileSync(context.installation.oldPlugin, "unmanaged");
    } else if (artifact === "link") {
      fs.unlinkSync(context.installation.legacy);
      fs.symlinkSync("/unrelated", context.installation.legacy);
    } else if (artifact === "extra") fs.writeFileSync(path.join(context.installation.oldShare, "keep"), "user work");
    else if (artifact === "shared-link") symlink("/unrelated", context.installation.bin);
    else symlink("/unrelated/agy", path.join(context.installation.bin, "agy"));
    assert.throws(() => context.installation.install("opencode", context.log), /Unmanaged|Unexpected/);
    assert.equal(fs.lstatSync(path.join(context.installation.oldShare, "bin")).isSymbolicLink(), true);
  }
});

test("login edits preserve symlink identity/permissions/unrelated lines and do not create missing files", (t) => {
  const context = fixture(t);
  const actual = path.join(context.home, "login-source");
  fs.writeFileSync(actual, `export PATH=/custom:$PATH\n# opencode-osc7577 custom note\n${Installation.oldLoginLine}\n`, { mode: 0o640 });
  fs.symlinkSync(actual, path.join(context.home, ".profile"));
  context.installation.install("agy", context.log);
  assert.equal(fs.lstatSync(path.join(context.home, ".profile")).isSymbolicLink(), true);
  assert.equal(fs.statSync(actual).mode & 0o777, 0o640);
  const content = fs.readFileSync(actual, "utf8");
  assert.ok(content.includes("export PATH=/custom:$PATH"));
  assert.ok(content.includes("# opencode-osc7577 custom note"));
  assert.equal(fs.existsSync(path.join(context.home, ".zprofile")), false);
  assert.equal(context.installation.verify("agy", context.log), false);
});

test("verification rejects wrong/broken links, PATH precedence, login placement and legacy leftovers", (t) => {
  for (const failure of ["link", "broken", "path", "login", "legacy"]) {
    const context = fixture(t);
    fs.writeFileSync(path.join(context.home, ".profile"), "export PATH=/custom:$PATH\n");
    context.installation.install("agy", context.log);
    assert.equal(context.installation.verify("agy", context.log), true);
    if (failure === "link" || failure === "broken") {
      const file = path.join(context.installation.bin, "agy");
      fs.unlinkSync(file);
      fs.symlinkSync(failure === "broken" ? "/missing" : process.execPath, file);
    } else if (failure === "path") context.installation.path = "/usr/bin:/bin";
    else if (failure === "login") fs.appendFileSync(path.join(context.home, ".profile"), "export PATH=/other:$PATH\n");
    else symlink(context.installation.wrapper("opencode"), context.installation.legacy);
    assert.equal(context.installation.verify("agy", context.log), false, failure);
  }
});

test("XDG and ZDOTDIR host paths are honored", (t) => {
  const home = temporary(t);
  const context = fixture(t, { XDG_CONFIG_HOME: path.join(home, "config"), XDG_STATE_HOME: path.join(home, "state"), ZDOTDIR: home });
  fs.writeFileSync(path.join(home, ".zprofile"), "# local\n");
  context.installation.install("opencode", context.log);
  assert.equal(fs.realpathSync(context.installation.pluginLink()), path.join(context.root, "plugins/opencode"));
  assert.ok(fs.readFileSync(path.join(home, ".zprofile"), "utf8").endsWith(`${Installation.loginLine}\n`));
});

test("package install/verification recipes work in a disposable home", (t) => {
  const context = fixture(t);
  oldInstall(context);
  const nodeDirectory = path.dirname(process.execPath);
  const env = { ...process.env, ...context.env, XDG_CONFIG_HOME: `${context.home}/.config`, XDG_STATE_HOME: `${context.home}/.local/state`,
    ZDOTDIR: context.home, PATH: `${context.env.PATH}:${nodeDirectory}:${process.env.PATH}` };
  const installed = spawnSync("just", ["--justfile", path.join(context.root, "justfile"), "install-agy"], { env, encoding: "utf8" });
  assert.equal(installed.status, 0, installed.stderr);
  const checked = spawnSync("just", ["--justfile", path.join(context.root, "justfile"), "verify", "agy"], { env, encoding: "utf8" });
  assert.equal(checked.status, 0, checked.stdout + checked.stderr);
  const cleaned = spawnSync("just", ["--justfile", path.join(context.root, "justfile"), "cleanup-old-path"], { env, encoding: "utf8" });
  assert.equal(cleaned.status, 0, cleaned.stdout + cleaned.stderr);
  assert.equal(fs.existsSync(context.installation.oldShare), false);
});

test("managed POSIX and Bash setup puts both wrappers ahead of real tools", (t) => {
  const context = fixture(t);
  context.installation.install("opencode", context.log);
  context.installation.install("agy", context.log);
  const zshenv = path.resolve(context.root, "../../zsh/.zshenv");
  for (const shell of ["/bin/sh", "/bin/bash"]) {
    const result = spawnSync(shell, ["-c", '. "$1"; command -v opencode; command -v agy', "sh", zshenv],
      { env: context.env, encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, `${context.installation.bin}/opencode\n${context.installation.bin}/agy\n`);
  }
});

function interactiveFixture(t, { mise, wrappers }) {
  const context = fixture(t);
  if (wrappers) {
    context.installation.install("opencode", context.log);
    context.installation.install("agy", context.log);
  }
  const localBin = path.join(context.home, ".local/bin");
  const toolBin = path.join(context.home, ".local/share/mise/installs/agy/latest");
  const shims = path.join(context.home, ".local/share/mise/shims");
  const zinit = path.join(context.home, ".local/share/zinit/zinit.git");
  for (const directory of [localBin, toolBin, shims, path.join(zinit, ".git")]) {
    fs.mkdirSync(directory, { recursive: true });
  }
  fs.writeFileSync(path.join(zinit, "zinit.zsh"), "zinit() { :; }\n");
  fs.writeFileSync(path.join(localBin, "zoxide"), "#!/bin/sh\nprintf ':\\n'\n", { mode: 0o755 });
  for (const name of ["agy", "opencode"]) {
    fs.writeFileSync(path.join(toolBin, name), "#!/bin/sh\nexit 0\n", { mode: 0o755 });
    fs.writeFileSync(path.join(shims, name), "#!/bin/sh\nexit 0\n", { mode: 0o755 });
  }
  if (mise) {
    fs.writeFileSync(path.join(localBin, "mise"), '#!/bin/sh\n/bin/cat "$HOME/mise-activation.zsh"\n', { mode: 0o755 });
    fs.writeFileSync(path.join(context.home, "mise-activation.zsh"), `
autoload -Uz add-zsh-hook
_mise_hook() {
  local tools="$HOME/.local/share/mise/installs/agy/latest"
  local shims="$HOME/.local/share/mise/shims"
  path=(\${path:#$tools})
  path=("$tools" "$shims" \${path:#$shims})
}
add-zsh-hook precmd _mise_hook
add-zsh-hook chpwd _mise_hook
_mise_hook
`);
  }
  return { ...context, toolBin, shims };
}

test("interactive prompt and directory hooks keep wrappers first after mise PATH changes", (t) => {
  const context = interactiveFixture(t, { mise: true, wrappers: true });
  const result = spawnSync("/bin/zsh", ["-d", "-f", "-i", "-c", `
source "$1"
source "$2"
check_wrappers() {
  local -a wrapper_entries=(\${(M)path:#$osc7577_bin})
  local -a remaining_entries=(\${path:#$osc7577_bin})
  remaining_entries=(\${remaining_entries:#$HOME/.local/share/mise/installs/agy/latest})
  remaining_entries=(\${remaining_entries:#$HOME/.local/share/mise/shims})
  [[ "$(command -v agy)" == "$osc7577_bin/agy" ]] || return 1
  [[ "$(command -v opencode)" == "$osc7577_bin/opencode" ]] || return 2
  [[ "$path[1]" == "$osc7577_bin" ]] || return 3
  (( \${#wrapper_entries} == 1 )) || return 4
  [[ "\${(j.:.)remaining_entries}" == "$remaining_path" ]] || {
    print -u2 -- "remaining PATH: \${(j.:.)remaining_entries}"
    print -u2 -- "expected PATH: $remaining_path"
    return 5
  }
}
remaining_entries=(\${path:#$osc7577_bin})
remaining_entries=(\${remaining_entries:#$HOME/.local/share/mise/installs/agy/latest})
remaining_entries=(\${remaining_entries:#$HOME/.local/share/mise/shims})
remaining_path="\${(j.:.)remaining_entries}"
check_wrappers || exit $?
for iteration in 1 2 3; do
  for hook in $precmd_functions; do "$hook" || exit $?; done
  check_wrappers || exit $?
  cd "$HOME/.local" || exit $?
  check_wrappers || exit $?
  cd "$HOME" || exit $?
  check_wrappers || exit $?
done
source "$2"
remaining_entries=(\${path:#$osc7577_bin})
remaining_entries=(\${remaining_entries:#$HOME/.local/share/mise/installs/agy/latest})
remaining_entries=(\${remaining_entries:#$HOME/.local/share/mise/shims})
remaining_path="\${(j.:.)remaining_entries}"
precmd_wrappers=(\${(M)precmd_functions:#_osc7577_prepend_bin})
chpwd_wrappers=(\${(M)chpwd_functions:#_osc7577_prepend_bin})
(( \${#precmd_wrappers} == 1 )) || exit 6
(( \${#chpwd_wrappers} == 1 )) || exit 7
for hook in $precmd_functions; do "$hook" || exit $?; done
check_wrappers || exit $?
command -v agy
command -v opencode
`, "zsh", path.resolve(context.root, "../../zsh/.zshenv"), path.resolve(context.root, "../../zsh/.zshrc")],
  { env: { ...context.env, PATH: `/usr/bin:/bin:${context.installation.bin}` }, encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr || `shell invariant failed: ${result.status}`);
  assert.equal(result.stdout, `${context.installation.bin}/agy\n${context.installation.bin}/opencode\n`);
});

test("interactive wrapper hooks work without mise and leave PATH alone without wrappers", (t) => {
  for (const wrappers of [true, false]) {
    const context = interactiveFixture(t, { mise: false, wrappers });
    const result = spawnSync("/bin/zsh", ["-d", "-f", "-i", "-c", `
source "$1"
source "$2"
initial_path="$PATH"
for hook in $precmd_functions; do "$hook" || exit $?; done
cd "$HOME/.local" || exit $?
[[ "$PATH" == "$initial_path" ]] || exit 1
command -v agy
command -v opencode
`, "zsh", path.resolve(context.root, "../../zsh/.zshenv"), path.resolve(context.root, "../../zsh/.zshrc")],
    { env: { ...context.env, PATH: `/usr/bin:/bin:${context.toolBin}` }, encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    const first = wrappers ? context.installation.bin : context.shims;
    assert.equal(result.stdout, `${first}/agy\n${first}/opencode\n`);
  }
});
