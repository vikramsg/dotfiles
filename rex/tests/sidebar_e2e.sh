#!/usr/bin/env bash
# Exercise the sidebar on a disposable Rex server. Usage: bash sidebar_e2e.sh SNACKS_DIR
set -euo pipefail
snacks="$(cd "${1:-${XDG_DATA_HOME:-$HOME/.local/share}/nvim/lazy/snacks.nvim}" && pwd -P)"
config="$(cd "$(dirname "$0")/.." && pwd -P)"
# Rex, Neovim and the browser need short Unix socket paths on macOS.
scratch="$(mktemp -d /tmp/rex-e2e.XXXXXX)"
scratch="$(cd "$scratch" && pwd -P)"
pid=
cleanup() {
    local status=$?
    if [[ -n $pid ]]; then
        kill "$pid" 2>/dev/null || true
        wait "$pid" 2>/dev/null || true
    fi
    if [[ -d $scratch/r ]]; then
        terminal-browser shutdown >/dev/null 2>&1 || true
    fi
    if (( status )) && [[ -f $scratch/server.log ]]; then grep -Ei 'WARN|ERROR|restor' "$scratch/server.log" >&2 || true; fi
    rm -rf "$scratch"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

export REX_CONFIG="$config/init.lua"
export MISE_GLOBAL_CONFIG_FILE="${MISE_GLOBAL_CONFIG_FILE:-${XDG_CONFIG_HOME:-$HOME/.config}/mise/config.toml}"
export MISE_DATA_DIR="${MISE_DATA_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/mise}"
browser="$(mise which terminal-browser)"
export PATH="$(dirname "$browser"):$PATH"
export PATH="$config/../bin/rex_sidebar:$PATH"
export XDG_CONFIG_HOME="$scratch/config" XDG_STATE_HOME="$scratch" XDG_CACHE_HOME="$scratch/cache"
export XDG_DATA_HOME="$scratch/data" XDG_RUNTIME_DIR="$scratch/r" ZDOTDIR="$scratch"
export SIDEBAR_E2E_NVIM="$config/../nvim" SIDEBAR_E2E_SNACKS="$snacks"
# terminal-browser's first run can link agent skills outside XDG directories.
export HOME="$scratch/home" AGENT_SKILLS_HOME="$scratch/home/.agents/skills"
export TERMINAL_BROWSER_NO_TELEMETRY=1
unset REX_BLOCK REX_SESSION REX_CLIENT NVIM NVIM_APPNAME
mkdir -p "$HOME" "$XDG_CONFIG_HOME/nvim" "$scratch/repo"
mkdir -m 700 "$XDG_RUNTIME_DIR"
editor_root="$XDG_CONFIG_HOME"
if [[ $(uname -s) == Darwin ]]; then editor_root="$HOME/Library/Application Support"; fi
editor="$editor_root/Code/User"
mkdir -p "$editor/globalStorage"
touch "$editor/globalStorage/state.vscdb"
printf '{}\n' > "$editor/settings.json"
cat > "$XDG_CONFIG_HOME/nvim/init.lua" <<'LUA'
vim.opt.runtimepath:prepend(vim.env.SIDEBAR_E2E_SNACKS)
vim.opt.runtimepath:prepend(vim.env.SIDEBAR_E2E_NVIM)
vim.opt.swapfile = false
require("snacks").setup({ terminal = { enabled = true } })
LUA

cd "$scratch/repo"
git init -q -b main
printf "%s\n" "it's second.txt" >> .git/info/exclude
printf 'first\nsecond\nthird\nfourth\n' > sample.txt
git add sample.txt
git -c user.name=Rex -c user.email=rex@example.invalid -c commit.gpgsign=false commit -qm fixture
git switch -qc sidebar-test
printf 'first\nchanged\nthird\nfourth\n' > sample.txt

endpoint="unix://$scratch/rex.sock"
r() { rex --autostart=false -S "$endpoint" --timeout 30s "$@"; }
start_server() {
    rex server run --listen "$endpoint" --state-dir "$scratch/state" >>"$scratch/server.log" 2>&1 &
    pid=$!
    for (( i=0; i<100; i++ )); do
        if [[ -S $scratch/rex.sock ]] && r whoami >/dev/null 2>&1; then return; fi
        kill -0 "$pid"
        sleep 0.05
    done
    echo "Disposable Rex server did not start" >&2
    return 1
}
test_sidebar() { r do "$config/tests/sidebar_e2e.lua" "phase=$1" "cwd=$(pwd -P)"; }

start_server
test_sidebar hide
r config reload
test_sidebar exercise
test ! -e "$AGENT_SKILLS_HOME/terminal-browser"
printf '{}\n' | cmp - "$editor/settings.json"
# Rex batches Lua block state writes.
sleep 2.5
kill "$pid"
wait "$pid"
pid=
start_server
test_sidebar restored
