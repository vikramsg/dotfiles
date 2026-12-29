Configuration and custom tools for the Mac and the Linux VM `vm-us`. Each tool's config is symlinked from this repository into its config location, so edit it here.

## Install

1. Install `just`: on the Mac, install [Homebrew](https://brew.sh) and run `brew install just`; on Linux, run `sudo apt install just`.
2. Run the recipes in order:

   ```bash
   just brew   # Homebrew (Linuxbrew on Linux) and the Brewfile's tools
   just mise   # mise and the tools in mise/config.toml, such as gh, uv, leaf and agy
   just all    # links most tools' config and installs the custom tools (Mac only, see below)
   just git    # global git config
   just ssh    # shared VM SSH config
   ```

`just git` needs the private identity file described in [git/README.md](git/README.md); [ssh/README.md](ssh/README.md) covers the VM SSH aliases.

`just all` fails on Linux, because its `macflow` step needs macOS. There, run the other recipes `just --show all` lists one by one; `herdr-app` skips itself on Linux. `just all` also leaves out `brew`, `git` and `ssh`. `just` with no arguments lists every recipe.

## Map

| Folder | What it holds |
| --- | --- |
| [herdr-app/](herdr-app/README.md) | Herdr desktop app settings, keys, themes and mods (Mac) |
| [herdr-core/](herdr-core/README.md) | Herdr core (`hc`) config; the core runs the app's terminals on both machines |
| [rex/](rex/README.md) | Rex terminal config |
| [ghostty/](ghostty/README.md) | Ghostty terminal config |
| [nvim/](nvim/README.md) | Neovim config |
| [opencode/](opencode/README.md) | [OpenCode](https://github.com/anomalyco/opencode) config, agents and commands |
| [skills/](skills/README.md) | Global OpenCode skills, linked into `~/.config/opencode/skills/` |
| [zsh/](zsh/README.md), [git/](git/README.md), [ssh/](ssh/README.md) | Shell, git and SSH config |
| [mac/](mac/README.md) | macOS screenshot settings |
| [lch/](lch/README.md), [macflow/](macflow/README.md), [pax/](pax/README.md), [agy/](agy/README.md) | Config for the services lch runs, Macflow, Pax and Antigravity CLI |
| `leaf/`, `reviewr/`, `ziggity/`, `lsd/`, `mise/` | Config files only, linked by the recipe of the same name |
| [bin/](bin/README.md) | Custom tools and scripts |
| [docs/](docs/writing.md) | Writing rules, coding anti-patterns, and [Markdown and Python lint rules](docs/enforced-rules.md) |
| [.agents/evals/](.agents/evals/experiments/README.md) | Experiments that use [@vikramsg/evals](https://github.com/vikramsg/evals) to test whether changing an agent's context makes its sessions succeed |

## Custom tools

Custom tools use a split layout:

- `bin/<tool>/` contains the implementation, package-local build definition and `justfile`, tests, and implementation docs.
- `<tool>/` at the repository root contains user-editable configuration and user-facing configuration docs.
- `lch/config.toml` declares persistent service lifecycle.
- The root `justfile` only links tool configuration and delegates build and installation to `bin/<tool>/justfile`.

## Opening VM links in the Mac browser

Links opened on the remote VM, such as PR links from Reviewr, open in the Mac's browser:

```text
VM: program opens a URL
  -> bin/xdg-open wrapper (installed by `just bin`) writes it to ~/.opener.sock
  -> SSH reverse tunnel carries the socket to the Mac
  -> Mac: opener-tunnel listener checks it is http(s) and runs `open <url>`
  -> replies OK or ERROR, which xdg-open returns as its exit status
```

- Mac: `just opener-tunnel` installs the listener and the `lch-opener-tunnel` service that keeps the SSH tunnel up.
- VM: `just bin` installs the `xdg-open` wrapper; `reviewr/config.toml` points Reviewr's `url_opener` at it.
- Details: `bin/opener_tunnel/README.md` (listener), `bin/README.md` (wrapper), `ssh/README.md` (SSH side), `opener_tunnel/config.toml` (settings).
