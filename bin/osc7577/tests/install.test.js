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

test("install adds the agy link and is idempotent", (t) => {
  const context = fixture(t);
  context.installation.install(context.log);
  assert.deepEqual(fs.readdirSync(context.installation.bin), ["agy"]);
  const stat = fs.lstatSync(context.installation.executable());
  context.installation.install(context.log);
  assert.equal(fs.lstatSync(context.installation.executable()).ino, stat.ino);
  assert.equal(context.installation.verify(context.log), true);
});

test("agy runtime failures refuse installation before mutation and fail read-only verification", (t) => {
  for (const failure of ["capability", "missing", "directory"]) {
    const context = fixture(t);
    context.installation.install(context.log);
    if (failure === "capability") context.installation.runtime = { execve: false };
    else {
      context.installation.root = path.join(context.home, "source");
      if (failure === "directory") fs.mkdirSync(path.join(context.installation.root, "plugins/agy/runtime/agy"), { recursive: true });
    }
    const before = fs.readlinkSync(context.installation.executable());
    assert.throws(() => context.installation.install(context.log), /Node 22.15|runtime/);
    assert.equal(fs.readlinkSync(context.installation.executable()), before);
    assert.equal(context.installation.verify(context.log), false);
  }
});

test("install puts one shared block last in login files", (t) => {
  const context = fixture(t);
  for (const file of context.installation.loginFiles) {
    fs.writeFileSync(file, `export PATH="$HOME/.local/bin:$PATH"\n${Installation.loginComment}\n${Installation.loginLine}\nexport PATH=/late:$PATH\n`);
  }
  context.installation.install(context.log);
  const first = fs.readFileSync(path.join(context.home, ".profile"), "utf8");
  assert.equal(first, `export PATH="$HOME/.local/bin:$PATH"\nexport PATH=/late:$PATH\n\n${Installation.loginComment}\n${Installation.loginLine}\n`);
  context.installation.install(context.log);
  assert.equal(fs.readFileSync(path.join(context.home, ".profile"), "utf8"), first);
  assert.equal(context.installation.verify(context.log), true);
});

test("unmanaged files and links refuse preflight", (t) => {
  for (const artifact of ["file", "link", "shared-link"]) {
    const context = fixture(t);
    fs.writeFileSync(path.join(context.home, ".profile"), "# local\n");
    if (artifact === "file") {
      fs.mkdirSync(context.installation.bin, { recursive: true });
      fs.writeFileSync(context.installation.executable(), "unmanaged");
    } else if (artifact === "link") symlink("/unrelated/agy", context.installation.executable());
    else symlink("/unrelated", context.installation.bin);
    assert.throws(() => context.installation.install(context.log), /Unmanaged/);
    assert.equal(fs.readFileSync(path.join(context.home, ".profile"), "utf8"), "# local\n");
  }
});

test("login edits preserve symlink identity/permissions/unrelated lines and do not create missing files", (t) => {
  const context = fixture(t);
  const actual = path.join(context.home, "login-source");
  fs.writeFileSync(actual, "export PATH=/custom:$PATH\n", { mode: 0o640 });
  fs.symlinkSync(actual, path.join(context.home, ".profile"));
  context.installation.install(context.log);
  assert.equal(fs.lstatSync(path.join(context.home, ".profile")).isSymbolicLink(), true);
  assert.equal(fs.statSync(actual).mode & 0o777, 0o640);
  assert.ok(fs.readFileSync(actual, "utf8").startsWith("export PATH=/custom:$PATH\n"));
  assert.equal(fs.existsSync(path.join(context.home, ".zprofile")), false);
  assert.equal(context.installation.verify(context.log), true);
});

test("verification rejects wrong/broken links, PATH precedence and login placement", (t) => {
  for (const failure of ["link", "broken", "path", "login"]) {
    const context = fixture(t);
    fs.writeFileSync(path.join(context.home, ".profile"), "export PATH=/custom:$PATH\n");
    context.installation.install(context.log);
    assert.equal(context.installation.verify(context.log), true);
    if (failure === "link" || failure === "broken") {
      const file = context.installation.executable();
      fs.unlinkSync(file);
      fs.symlinkSync(failure === "broken" ? "/missing" : process.execPath, file);
    } else if (failure === "path") context.installation.path = "/usr/bin:/bin";
    else fs.appendFileSync(path.join(context.home, ".profile"), "export PATH=/other:$PATH\n");
    assert.equal(context.installation.verify(context.log), false, failure);
  }
});

test("ZDOTDIR host path is honored", (t) => {
  const home = temporary(t);
  const context = fixture(t, { ZDOTDIR: home });
  fs.writeFileSync(path.join(home, ".zprofile"), "# local\n");
  context.installation.install(context.log);
  assert.ok(fs.readFileSync(path.join(home, ".zprofile"), "utf8").endsWith(`${Installation.loginLine}\n`));
});

test("package install/verification/retire recipes work in a disposable home", (t) => {
  const context = fixture(t);
  const nodeDirectory = path.dirname(process.execPath);
  const env = { ...process.env, ...context.env, XDG_CONFIG_HOME: `${context.home}/.config`, XDG_STATE_HOME: `${context.home}/.local/state`,
    ZDOTDIR: context.home, PATH: `${context.env.PATH}:${nodeDirectory}:${process.env.PATH}` };
  const justfile = path.join(context.root, "justfile");
  const installed = spawnSync("just", ["--justfile", justfile, "install-agy"], { env, encoding: "utf8" });
  assert.equal(installed.status, 0, installed.stderr);
  const checked = spawnSync("just", ["--justfile", justfile, "verify"], { env, encoding: "utf8" });
  assert.equal(checked.status, 0, checked.stdout + checked.stderr);
  const listing = fs.readdirSync(context.home, { recursive: true }).sort();
  const retired = spawnSync("just", ["--justfile", justfile, "retire-agy"], { env, encoding: "utf8" });
  assert.equal(retired.status, 0, retired.stderr);
  assert.deepEqual(fs.readdirSync(context.home, { recursive: true }).sort(), listing);
});

test("managed POSIX and Bash setup puts the wrapper ahead of the real tool", (t) => {
  const context = fixture(t);
  context.installation.install(context.log);
  const zshenv = path.resolve(context.root, "../../zsh/.zshenv");
  for (const shell of ["/bin/sh", "/bin/bash"]) {
    const result = spawnSync(shell, ["-c", '. "$1"; command -v agy', "sh", zshenv],
      { env: context.env, encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    assert.equal(result.stdout, `${context.installation.executable()}\n`);
  }
});

function interactiveFixture(t, { mise, wrappers }) {
  const context = fixture(t);
  if (wrappers) {
    context.installation.install(context.log);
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
  fs.writeFileSync(path.join(toolBin, "agy"), "#!/bin/sh\nexit 0\n", { mode: 0o755 });
  fs.writeFileSync(path.join(shims, "agy"), "#!/bin/sh\nexit 0\n", { mode: 0o755 });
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

test("interactive prompt and directory hooks keep the wrapper first after mise PATH changes", (t) => {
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
`, "zsh", path.resolve(context.root, "../../zsh/.zshenv"), path.resolve(context.root, "../../zsh/.zshrc")],
  { env: { ...context.env, PATH: `/usr/bin:/bin:${context.installation.bin}` }, encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr || `shell invariant failed: ${result.status}`);
  assert.equal(result.stdout, `${context.installation.bin}/agy\n`);
});

test("interactive wrapper hooks work without mise and leave PATH alone without the wrapper", (t) => {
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
`, "zsh", path.resolve(context.root, "../../zsh/.zshenv"), path.resolve(context.root, "../../zsh/.zshrc")],
    { env: { ...context.env, PATH: `/usr/bin:/bin:${context.toolBin}` }, encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    const first = wrappers ? context.installation.bin : context.shims;
    assert.equal(result.stdout, `${first}/agy\n`);
  }
});
