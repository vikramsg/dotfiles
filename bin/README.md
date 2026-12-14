# Custom Bin Scripts

This directory contains custom scripts for the dotfiles environment.

## Python Tools (uv)

Install tools from this repo with `uv`:

```bash
uv tool install ./bin/lch --force
uv tool install ./bin/opener_tunnel --force
uv tool install ./bin/gh_stats --force
```

Native tools with package-local build recipes are installed with `just`:

```bash
just macflow
```

Upgrade an installed local tool after changes:

```bash
uv tool install ./bin/lch --force --no-cache
uv tool install ./bin/opener_tunnel --force --no-cache
uv tool install ./bin/gh_stats --force --no-cache
```

Each tool keeps its own package-local tests under `bin/<tool>/tests`.

## macflow

Native macOS automation host and HTTP CLI for configured layouts, screenshot
capture, overlays, and the draggable screenshot shelf.

- Install: `just macflow`
- Test: `just --justfile bin/macflow/justfile test`
- Docs: `bin/macflow/README.md`, `macflow/README.md`

Run all Python tests from repo root:

```bash
uv run --all-packages --group dev pytest
```

## lch

Thin native lifecycle adapter that installs and manages launchd/systemd watchers and configured services.

- Install: `uv tool install ./bin/lch --force`
- Test: from `bin/lch`, run `uv run pytest`
- Docs: `bin/lch/README.md`, `lch/README.md`

## gh-stats

Summarize merged pull requests by week, repository, or both using the authenticated GitHub CLI.

- Install: `just gh-stats`
- Test: from repo root, run `uv run --package gh-stats pytest bin/gh_stats/tests`
- Docs: `bin/gh_stats/README.md`

## opener-tunnel and xdg-open

Run `just opener-tunnel` on the Mac to install the config-driven listener and
LCH service. The service uses the existing private `vm` SSH alias and writes the
SSH process's output to its LCH logs. The VM-side `xdg-open` wrapper continues
to send one newline-terminated URL to `~/.opener.sock` and requires the Mac's
success acknowledgement before returning success.

See `bin/opener_tunnel/README.md` and `opener_tunnel/config.toml`.

---

## pbcopy

Writes `stdin` as an OSC 52 clipboard sequence to the active terminal (`stdout` when it is a TTY, or `/dev/tty` otherwise), and exits non-zero when no terminal is attached. On local macOS sessions outside SSH, it delegates to `/usr/bin/pbcopy`.

Install into `~/.local/bin/pbcopy` with `just bin` so tools like `herdr-reviewr` that probe `pbcopy` before `xclip` forward clipboard copies through Herdr's terminal clipboard on headless Linux VMs.

## macos_codesign

Lets local profilers and debuggers on macOS, such as Python 3.15's `profiling.sampling`, py-spy, austin, memray and gdb, read other processes without `sudo`. It turns on developer mode, adds you to `_developer`, installs a self-signed `local-codesign` identity in the System keychain, and signs the binaries you name with debugger entitlements. It asks for `sudo` only for host steps that are missing.

- Set up the host and sign uv's Python 3.15: `just --justfile bin/macos_codesign/justfile setup --uv-python 3.15`
- See what is missing without changing anything: `just --justfile bin/macos_codesign/justfile check --uv-python 3.15`
- Test: `just --justfile bin/macos_codesign/justfile test`

uv replaces the Python binary on every upgrade or reinstall, and the new binary is unsigned: rerun `setup` with the same target afterwards. Other targets are binary paths passed as arguments; see `bin/macos_codesign/macos_codesign.py --help`.

## pax

Sets up Pax, which mise installs: `configure.py` turns off built-in plugins and sets the default model's reasoning effort through Pax's own settings store, run with the installed Pax's interpreter.

- Install and configure: `just pax`
- Test: `just --justfile bin/pax/justfile test`
- Docs: `pax/README.md`
