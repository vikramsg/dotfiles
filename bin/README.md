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

Run the workspace's Python tests from repo root:

```bash
uv run --group dev pytest
```

## lch

Thin native lifecycle adapter that installs and manages launchd/systemd watchers and configured services.

- Install: `uv tool install ./bin/lch --force`
- Check and test: `just --justfile bin/lch/justfile check`
- Docs: `bin/lch/README.md`, `lch/README.md`

## gh-stats

Summarize merged pull requests by week, repository, or both using the authenticated GitHub CLI.

- Install: `just gh-stats`
- Check and test: `just --justfile bin/gh_stats/justfile check`
- Docs: `bin/gh_stats/README.md`

## opener-tunnel and xdg-open

Run `just opener-tunnel` on the Mac to install the config-driven listener and
LCH service. The service uses the existing private `vm` SSH alias and writes the
SSH process's output to its LCH logs. The VM-side `xdg-open` wrapper continues
to send one newline-terminated URL to `~/.opener.sock` and requires the Mac's
success acknowledgement before returning success.

See `bin/opener_tunnel/README.md` and `opener_tunnel/config.toml`.

- Check and test: `just --justfile bin/opener_tunnel/justfile check`

---

## pbcopy

Writes `stdin` as an OSC 52 clipboard sequence to the active terminal (`stdout` when it is a TTY, or `/dev/tty` otherwise), and exits non-zero when no terminal is attached. On local macOS sessions outside SSH, it delegates to `/usr/bin/pbcopy`.

Install into `~/.local/bin/pbcopy` with `just bin` so tools like `herdr-reviewr` that probe `pbcopy` before `xclip` forward clipboard copies through Herdr's terminal clipboard on headless Linux VMs.

## macos_codesign

Lets local profilers and debuggers on macOS, such as Python 3.15's `profiling.sampling`, py-spy, austin, memray and gdb, read other processes without `sudo`. Setup changes the whole Mac: it turns on developer mode, adds you to `_developer`, and trusts a self-signed `local-codesign` certificate for code signing in the System keychain. It asks for `sudo` only for those steps, and only when one is missing.

- Set up the host and sign uv's Python 3.15: `just --justfile bin/macos_codesign/justfile setup --uv-python 3.15`
- See what is missing without changing anything: `just --justfile bin/macos_codesign/justfile status --uv-python 3.15`
- Test: `just --justfile bin/macos_codesign/justfile test`

uv replaces the Python binary on every upgrade or reinstall, and the new binary is unsigned: rerun `setup` with the same target afterwards. For other targets, see `bin/macos_codesign/macos_codesign.py --help`.

## pax

Sets up Pax, which mise installs: `configure.py` turns off built-in plugins and sets the default model's reasoning effort through Pax's own settings store, run with the installed Pax's interpreter.

- Install and configure: `just pax`
- Test: `just --justfile bin/pax/justfile test`
- Docs: `pax/README.md`
