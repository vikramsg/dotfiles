# NOTE: Guardrail for just recipes in this repo:
# - Use $VAR for shell variable references.
# - Use $(...) for command substitution.
# - Do NOT use $$VAR for variable references.
# - $$ expands to shell PID and can corrupt paths (for example 721854CONFIG_FILE).
# - Use {{...}} only for just-level interpolation.

set positional-arguments := true

# List available commands
default:
    @just --list

# Bootstrap Homebrew and install tools from Brewfile
brew:
    @echo "Ensuring Homebrew is installed..."
    @if ! command -v brew > /dev/null; then \
        echo "Homebrew not found. Installing..."; \
        NONINTERACTIVE=1 /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"; \
    fi
    @if [ -x /opt/homebrew/bin/brew ]; then \
        eval "$(/opt/homebrew/bin/brew shellenv)"; \
    elif [ -x /home/linuxbrew/.linuxbrew/bin/brew ]; then \
        eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv)"; \
    elif [ -x /usr/local/bin/brew ]; then \
        eval "$(/usr/local/bin/brew shellenv)"; \
    fi; \
    brew bundle check --file "{{justfile_directory()}}/Brewfile" || brew bundle --file "{{justfile_directory()}}/Brewfile"

# Configure npm global installs to place binaries in ~/.local/bin
npm-global-bin:
    @echo "Configuring npm global binary directory..."
    mkdir -p ~/.local/bin
    NPM_CONFIG_PREFIX="$HOME/.local" npm config set prefix "$HOME/.local"
    @PREFIX="$(NPM_CONFIG_PREFIX="$HOME/.local" npm config get prefix)"; \
        EXPECTED_PREFIX="$HOME/.local"; \
        if [ "$PREFIX" != "$EXPECTED_PREFIX" ]; then \
            echo "ERROR: npm prefix is $PREFIX, expected $EXPECTED_PREFIX"; \
            exit 1; \
        fi
    @echo "npm global binaries will install to ~/.local/bin"

# Set up Neovim symlink
nvim:
    @echo "Setting up Neovim symlink..."
    mkdir -p ~/.config
    ln -sfn {{justfile_directory()}}/nvim ~/.config/nvim
    @echo "Neovim symlink created at ~/.config/nvim -> {{justfile_directory()}}/nvim"

# Install mise and link the shared global tool configuration.
mise:
    #!/usr/bin/env bash
    set -euo pipefail
    export PATH="$HOME/.local/bin:$PATH"
    if ! command -v mise >/dev/null; then
        curl -fsSL https://mise.run | sh
    fi
    SOURCE="{{justfile_directory()}}/mise/config.toml"
    CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/mise"
    TARGET="$CONFIG_DIR/config.toml"
    mkdir -p "$CONFIG_DIR"
    if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then
        :
    elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
        echo "ERROR: $TARGET is unmanaged; migrate it before running just mise."
        exit 1
    else
        ln -s "$SOURCE" "$TARGET"
    fi
    mise install

# Link reviewr's config; mise installs reviewr, which the Herdr app's sidebar runs on every machine
reviewr: mise
    @SOURCE="{{justfile_directory()}}/reviewr/config.toml"; \
        TARGET="$HOME/.config/reviewr/config.toml"; \
        mkdir -p "$(dirname "$TARGET")"; \
        if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then \
            :; \
        elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."; \
            exit 1; \
        else \
            ln -s "$SOURCE" "$TARGET"; \
        fi; \
        echo "reviewr config symlinked at $TARGET -> $SOURCE"

# Link herdr-core's settings; the core runs the Herdr app's terminals on every machine
herdr-core:
    @SOURCE="{{justfile_directory()}}/herdr-core/config.toml"; \
        TARGET="$HOME/.config/herdr-core/config.toml"; \
        mkdir -p "$(dirname "$TARGET")"; \
        if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then \
            :; \
        elif [ -f "$TARGET" ] && [ ! -L "$TARGET" ] && cmp -s "$TARGET" "$SOURCE"; then \
            ln -sfn "$SOURCE" "$TARGET"; \
        elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."; \
            exit 1; \
        else \
            ln -s "$SOURCE" "$TARGET"; \
        fi; \
        echo "herdr-core config symlinked at $TARGET -> $SOURCE"

# Link the Herdr desktop app's settings and keys, then install its pinned mods
herdr-app:
    @if [ "$(uname)" != "Darwin" ]; then \
        echo "Skipping Herdr app: it is only used on macOS."; \
        exit 0; \
    fi; \
    APP_HOME="$HOME/.config/herdr-app"; \
    if [ -L "$APP_HOME" ]; then \
        echo "ERROR: $APP_HOME is a symlink; the Herdr app needs a normal home directory."; \
        exit 1; \
    fi; \
    mkdir -p "$APP_HOME/mods"; \
    NAMES="settings.json keys.json"; \
    for MOD in "{{justfile_directory()}}"/herdr-app/mods/*/; do \
        [ -d "$MOD" ] && NAMES="$NAMES mods/$(basename "$MOD")"; \
    done; \
    mkdir -p "$APP_HOME/themes"; \
    for THEME in "{{justfile_directory()}}"/herdr-app/themes/*.json; do \
        [ -f "$THEME" ] && NAMES="$NAMES themes/$(basename "$THEME")"; \
    done; \
    for NAME in $NAMES; do \
        SOURCE="{{justfile_directory()}}/herdr-app/$NAME"; \
        TARGET="$APP_HOME/$NAME"; \
        if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then \
            :; \
        elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."; \
            exit 1; \
        else \
            ln -s "$SOURCE" "$TARGET"; \
        fi; \
        echo "Herdr app $NAME symlinked at $TARGET -> $SOURCE"; \
    done; \
    SOURCE="{{justfile_directory()}}/herdr-app/gitview.toml"; \
    TARGET="$HOME/.config/herdr/plugins/config/chmarax.gitview/config.toml"; \
    mkdir -p "$(dirname "$TARGET")"; \
    if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then \
        :; \
    elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then \
        echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."; \
        exit 1; \
    else \
        ln -s "$SOURCE" "$TARGET"; \
    fi; \
    echo "gitview config symlinked at $TARGET -> $SOURCE"; \
    just --justfile "{{justfile_directory()}}/herdr-app/justfile" install; \
    SOURCE="{{justfile_directory()}}/herdr-app/keys.json"; \
    TARGET="$APP_HOME/keys.json"; \
    if [ -f "$TARGET" ] && [ ! -L "$TARGET" ]; then \
        cp "$TARGET" "$SOURCE" && rm "$TARGET" && ln -s "$SOURCE" "$TARGET"; \
        echo "Herdr app keys.json: kept the installers' keys in $SOURCE and relinked it"; \
    fi

# Set up Opencode symlink
opencode: npm-global-bin
    @echo "Setting up Opencode symlink..."
    NPM_CONFIG_PREFIX="$HOME/.local" npm i -g @opencode/cli
    mkdir -p ~/.config
    mkdir -p ~/.config/opencode
    mkdir -p ~/.config/opencode/skills
    ln -sfn {{justfile_directory()}}/opencode/opencode.json ~/.config/opencode/opencode.json
    ln -sfn {{justfile_directory()}}/opencode/cli.json ~/.config/opencode/cli.json
    ln -sfn {{justfile_directory()}}/opencode/AGENTS.md ~/.config/opencode/AGENTS.md
    ln -sfn {{justfile_directory()}}/opencode/agents ~/.config/opencode/agents
    ln -sfn {{justfile_directory()}}/opencode/commands ~/.config/opencode/commands
    just --justfile "{{justfile_directory()}}/bin/opencode_split/justfile" install
    ln -sfn {{justfile_directory()}}/skills/show-me ~/.config/opencode/skills/show-me
    ln -sfn {{justfile_directory()}}/skills/herdr ~/.config/opencode/skills/herdr
    ln -sfn {{justfile_directory()}}/skills/reflect ~/.config/opencode/skills/reflect
    ln -sfn {{justfile_directory()}}/skills/socratic-tutor ~/.config/opencode/skills/socratic-tutor
    @echo "Opencode symlink created at ~/.config/opencode/opencode.json -> {{justfile_directory()}}/opencode/opencode.json"
    @echo "OpenCode 2 CLI config symlinked to ~/.config/opencode/cli.json"
    @echo "OpenCode instructions symlinked to ~/.config/opencode/AGENTS.md"
    @echo "Opencode agent directory symlinked to ~/.config/opencode/agents"
    @echo "Opencode commands directory symlinked to ~/.config/opencode/commands"
    @echo "OpenCode show-me skill symlinked to ~/.config/opencode/skills/show-me"
    @echo "OpenCode Herdr skill symlinked to ~/.config/opencode/skills/herdr"
    @echo "OpenCode reflect skill symlinked to ~/.config/opencode/skills/reflect"
    @echo "OpenCode socratic-tutor skill symlinked to ~/.config/opencode/skills/socratic-tutor"
    @echo "OpenCode plugin/config changes only apply to newly started OpenCode processes."
    @echo "If you have an already-running OpenCode session, restart it after running 'just opencode'."

# Install GitHub pull request statistics tool
gh-stats:
    uv tool install "{{justfile_directory()}}/bin/gh_stats" --force --no-cache

# Install standalone OpenCode API cost reporting
ocost:
    just --justfile "{{justfile_directory()}}/bin/ocost/justfile" install

# Install herdr-profile, which sets up, opens and removes Herdr app profiles
herdr-profile:
    just --justfile "{{justfile_directory()}}/bin/herdr_profile/justfile" install

# Install opencode-resume and its lch service, which saves each Herdr terminal's OpenCode session
opencode-resume: lch
    just --justfile "{{justfile_directory()}}/bin/opencode_resume/justfile" install

# Set up Ghostty symlink
ghostty:
    @echo "Setting up Ghostty symlink..."
    mkdir -p ~/.config/ghostty
    ln -sfn {{justfile_directory()}}/ghostty/config ~/.config/ghostty/config
    @echo "Ghostty symlink created at ~/.config/ghostty/config -> {{justfile_directory()}}/ghostty/config"

# Link the Rex config directory, then check and reload it on the local Rex server
rex:
    just --justfile "{{justfile_directory()}}/rex/justfile" link

# Verify independently owned screenshot paths before installing either tool.
[private]
validate-screenshot-directories:
    #!/usr/bin/env bash
    set -euo pipefail
    SCREENSHOT_CONFIG="${SCREENSHOT_CONFIG:-{{justfile_directory()}}/screenshot/config.json}"
    MACFLOW_CONFIG="${MACFLOW_CONFIG:-{{justfile_directory()}}/macflow/config.json}"
    SCREENSHOT_DIR=$(jq -er '.screenshot_dir' "$SCREENSHOT_CONFIG")
    MACFLOW_CAPTURE_DIR=$(jq -er '.screenshots.directory' "$MACFLOW_CONFIG")
    if [[ "$MACFLOW_CAPTURE_DIR" != "$SCREENSHOT_DIR" ]]; then
        printf 'ERROR: Macflow capture directory (%s) does not match screenshot directory (%s).\n' "$MACFLOW_CAPTURE_DIR" "$SCREENSHOT_DIR" >&2
        exit 1
    fi
    MACFLOW_LOCAL_DIR=$(jq -er '.shelves.screenshots.sources[] | select(.id == "local") | .directory' "$MACFLOW_CONFIG")
    if [[ "$MACFLOW_LOCAL_DIR" != "$SCREENSHOT_DIR" ]]; then
        printf 'ERROR: Macflow local shelf directory (%s) does not match screenshot directory (%s).\n' "$MACFLOW_LOCAL_DIR" "$SCREENSHOT_DIR" >&2
        exit 1
    fi
    MACFLOW_WEB_LOCAL_DIR=$(jq -er '.surfaces["screenshots-web"].configuration.sources[] | select(.id == "local") | .directory' "$MACFLOW_CONFIG")
    if [[ "$MACFLOW_WEB_LOCAL_DIR" != "$SCREENSHOT_DIR" ]]; then
        printf 'ERROR: Macflow WebKit local shelf directory (%s) does not match screenshot directory (%s).\n' "$MACFLOW_WEB_LOCAL_DIR" "$SCREENSHOT_DIR" >&2
        exit 1
    fi

# Set up screenshot config symlink, install tool, and apply macOS location
screenshot: validate-screenshot-directories
    @echo "Setting up screenshot config symlink and tool..."
    mkdir -p ~/.config/screenshot
    ln -sfn {{justfile_directory()}}/screenshot/config.json ~/.config/screenshot/config.json
    uv tool install ./bin/screenshot --force --no-cache
    @if [ "$(uname)" = "Darwin" ]; then \
        "$HOME/.local/bin/screenshot" macos apply; \
    fi
    @echo "screenshot config symlink created at ~/.config/screenshot/config.json -> {{justfile_directory()}}/screenshot/config.json"


# Set up lch config symlink and install tool
lch:
    @echo "Setting up lch config symlink and tool..."
    mkdir -p ~/.config/lch
    ln -sfn {{justfile_directory()}}/lch/config.toml ~/.config/lch/config.toml
    uv tool install ./bin/lch --force --no-cache
    @if [ "$(uname)" = "Darwin" ]; then \
        SCREENSHOT="$HOME/.local/bin/screenshot"; \
        LCH="$HOME/.local/bin/lch"; \
        for source_id in $("$SCREENSHOT" sync list); do \
            watch_path=$("$SCREENSHOT" sync watch-path "$source_id"); \
            "$LCH" install-watcher \
                "lch-screenshot-sync-$source_id" \
                "$watch_path" \
                "$SCREENSHOT" sync run "$source_id"; \
        done; \
    elif [ "$(uname)" = "Linux" ]; then \
        "$HOME/.local/bin/lch" install lch-screenshot-clipboard; \
    fi
    @echo "lch config symlink created at ~/.config/lch/config.toml -> {{justfile_directory()}}/lch/config.toml"

# Install the browser-opener binary and its config without reinstalling LCH.
[private]
opener-tunnel-install:
    @if [ "$(uname)" != "Darwin" ]; then \
        echo "ERROR: opener-tunnel setup requires macOS."; \
        exit 1; \
    fi; \
    mkdir -p "$HOME/.config/opener-tunnel"; \
    ln -sfn "{{justfile_directory()}}/opener_tunnel/config.toml" "$HOME/.config/opener-tunnel/config.toml"; \
    uv tool install "{{justfile_directory()}}/bin/opener_tunnel" --force --no-cache; \
    "$HOME/.local/bin/lch" install lch-opener-tunnel

# Install the config-driven macOS browser-opener service.
opener-tunnel: lch opener-tunnel-install

# Install the browser-opener service from `all` only on supported hosts.
[private]
opener-tunnel-if-supported:
    @if [ "$(uname)" = "Darwin" ]; then \
        just --justfile "{{justfile()}}" opener-tunnel-install; \
    else \
        echo "Skipping opener-tunnel: setup requires macOS."; \
    fi


# Set up custom bin symlinks
bin:
    @echo "Setting up custom bin symlinks..."
    mkdir -p ~/.local/bin
    ln -sfn {{justfile_directory()}}/bin/pbcopy ~/.local/bin/pbcopy
    ln -sfn {{justfile_directory()}}/bin/xdg-open ~/.local/bin/xdg-open
    @echo "bin symlinks created at ~/.local/bin"

# Set up lazygit symlink
lazygit:
    @echo "Setting up lazygit symlinks..."; \
    mkdir -p ~/.config/lazygit; \
    ln -sfn {{justfile_directory()}}/lazygit/config.yml ~/.config/lazygit/config.yml; \
    echo "lazygit symlink created at ~/.config/lazygit/config.yml"; \
    if [ "$(uname)" = "Darwin" ]; then \
        mkdir -p "$HOME/Library/Application Support/lazygit"; \
        ln -sfn {{justfile_directory()}}/lazygit/config.yml "$HOME/Library/Application Support/lazygit/config.yml"; \
        echo "lazygit symlink created at ~/Library/Application Support/lazygit/config.yml"; \
    fi

# Install Pax with mise, turn off its Herdr integration and notifications, and set high effort
pax: mise
    just --justfile "{{justfile_directory()}}/bin/pax/justfile" configure

# Set up the Ziggity config symlink that ZIGGITY_CONFIG points at
ziggity:
    mkdir -p ~/.config/ziggity
    ln -sfn {{justfile_directory()}}/ziggity/config.ini ~/.config/ziggity/config.ini
    @echo "ziggity symlink created at ~/.config/ziggity/config.ini"

# Link Macflow configuration without building or restarting the service.
[private]
link-macflow-config:
    #!/usr/bin/env bash
    set -euo pipefail
    CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
    CONFIG_DIR="$CONFIG_HOME/macflow"
    UI_SOURCE="{{justfile_directory()}}/macflow/ui"
    UI_TARGET="$CONFIG_DIR/ui"
    mkdir -p "$CONFIG_DIR"
    ln -sfn "{{justfile_directory()}}/macflow/config.json" "$CONFIG_DIR/config.json"
    if [ -e "$UI_TARGET" ] && [ ! -L "$UI_TARGET" ]; then
        echo "ERROR: $UI_TARGET exists and is not a symlink."
        exit 1
    fi
    ln -sfn "$UI_SOURCE" "$UI_TARGET"

# Link macflow configuration and delegate installation to its package.
macflow: validate-screenshot-directories link-macflow-config
    just --justfile "{{justfile_directory()}}/bin/macflow/justfile" link-skill "$HOME/.config/opencode/skills/macflow"
    just --justfile "{{justfile_directory()}}/bin/macflow/justfile" install

# Set up zsh and prompt configuration symlinks
zsh:
    @echo "Setting up zsh and prompt configuration symlinks..."
    mkdir -p ~/.config
    @SOURCE="{{justfile_directory()}}/zsh/.zshenv"; TARGET="$HOME/.zshenv"; \
        if [ -L "$TARGET" ]; then \
            if [ "$(readlink "$TARGET")" != "$SOURCE" ]; then \
                echo "ERROR: $TARGET points to another file; migrate it before running just zsh."; \
                exit 1; \
            fi; \
        elif [ -e "$TARGET" ]; then \
            echo "ERROR: $TARGET is unmanaged; migrate it before running just zsh."; \
            exit 1; \
        fi; \
        ln -sfn "$SOURCE" "$TARGET"
    just --justfile "{{justfile_directory()}}/zsh/justfile" link-bash-env
    ln -sfn {{justfile_directory()}}/zsh/.zshrc ~/.zshrc
    ln -sfn {{justfile_directory()}}/zsh/.zsh_script ~/.zsh_script
    ln -sfn {{justfile_directory()}}/zsh/starship.toml ~/.config/starship.toml
    @echo ".zshrc symlink created at ~/.zshrc -> {{justfile_directory()}}/zsh/.zshrc"
    @echo ".zshenv symlink created at ~/.zshenv -> {{justfile_directory()}}/zsh/.zshenv"
    @echo ".zsh_script symlink created at ~/.zsh_script -> {{justfile_directory()}}/zsh/.zsh_script"
    @echo "starship.toml symlink created at ~/.config/starship.toml -> {{justfile_directory()}}/zsh/starship.toml"
    @if [ "$(uname)" = "Linux" ]; then \
        if command -v loginctl >/dev/null 2>&1; then \
            echo "Linux detected: Enabling systemd lingering to preserve background processes (like herdr-core) across SSH disconnects..."; \
            loginctl enable-linger $USER; \
            echo "Check current status by doing - loginctl show-user \$USER --property=Linger"; \
        fi \
    fi

# Set up SSH shared config symlink
ssh:
    @echo "Setting up SSH shared VM config symlink..."
    mkdir -p ~/.ssh
    ln -sfn {{justfile_directory()}}/ssh/config.vm.shared ~/.ssh/config.vm.shared
    @echo "SSH shared config symlink created at ~/.ssh/config.vm.shared -> {{justfile_directory()}}/ssh/config.vm.shared"

# Set up Git config symlink without storing identity in the repo
git:
    @echo "Setting up Git config symlink..."
    mkdir -p ~/.config/git
    @CONFIG_FILE="{{justfile_directory()}}/git/config"; \
        TARGET="$HOME/.gitconfig"; \
        IDENTITY_FILE="$HOME/.config/git/identity.local"; \
        if [ -L "$TARGET" ]; then \
            CURRENT_TARGET="$(readlink "$TARGET")"; \
            if [ "$CURRENT_TARGET" != "$CONFIG_FILE" ]; then \
                echo "ERROR: $TARGET is a symlink to $CURRENT_TARGET"; \
                echo "Update it manually before running this recipe."; \
                exit 1; \
            fi; \
        elif [ -e "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink."; \
            echo "Move private identity values to $IDENTITY_FILE, then replace $TARGET with a symlink to $CONFIG_FILE."; \
            exit 1; \
        fi; \
        ln -sfn "$CONFIG_FILE" "$TARGET"; \
        echo "Git config symlink created at $TARGET -> $CONFIG_FILE"; \
        if [ ! -f "$IDENTITY_FILE" ]; then \
            echo "WARNING: Missing private Git identity file at $IDENTITY_FILE"; \
            echo "Create it from {{justfile_directory()}}/git/identity.local.example without committing it."; \
        fi

# Verify Git config symlink and non-PII behavior
git-doctor:
    @CONFIG_FILE="{{justfile_directory()}}/git/config"; \
        TARGET="$HOME/.gitconfig"; \
        IDENTITY_FILE="$HOME/.config/git/identity.local"; \
        if [ ! -L "$TARGET" ]; then \
            echo "ERROR: $TARGET is not a symlink."; \
            exit 1; \
        fi; \
        CURRENT_TARGET="$(readlink "$TARGET")"; \
        if [ "$CURRENT_TARGET" != "$CONFIG_FILE" ]; then \
            echo "ERROR: $TARGET points to $CURRENT_TARGET"; \
            echo "Expected: $CONFIG_FILE"; \
            exit 1; \
        fi; \
        PUSH_DEFAULT="$(git config --global --get push.default || true)"; \
        AUTO_SETUP_MERGE="$(git config --global --get branch.autoSetupMerge || true)"; \
        if [ "$PUSH_DEFAULT" != "current" ]; then \
            echo "ERROR: Expected push.default=current, got '$PUSH_DEFAULT'"; \
            exit 1; \
        fi; \
        if [ "$AUTO_SETUP_MERGE" != "simple" ]; then \
            echo "ERROR: Expected branch.autoSetupMerge=simple, got '$AUTO_SETUP_MERGE'"; \
            exit 1; \
        fi; \
        if [ ! -f "$IDENTITY_FILE" ]; then \
            echo "ERROR: Missing private Git identity file at $IDENTITY_FILE"; \
            exit 1; \
        fi; \
        if ! git config --global --includes --get user.name > /dev/null; then \
            echo "ERROR: Git user.name is not configured."; \
            exit 1; \
        fi; \
        if ! git config --global --includes --get user.email > /dev/null; then \
            echo "ERROR: Git user.email is not configured."; \
            exit 1; \
        fi; \
        echo "Git config symlink is correct."; \
        echo "Git push.default and branch.autoSetupMerge are correct."; \
        echo "Git identity resolves without printing PII."

# Install the principles CLI (on mise ruby@3.4), wrapper binary, and OpenCode skill
principles:
    #!/usr/bin/env bash
    set -euo pipefail
    if ! command -v mise >/dev/null 2>&1; then
        echo "ERROR: mise is required to install principles on Ruby 3.4." >&2
        exit 1
    fi
    GEM_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/principles-gem"
    echo "Ensuring Ruby 3.4 is installed via mise..."
    mise install ruby@3.4
    RUBY_PREFIX="$(mise where ruby@3.4)"
    echo "Installing principles gem into $GEM_DIR..."
    env -u GEM_PATH -u RUBYOPT -u RUBYLIB -u BUNDLE_GEMFILE \
        GEM_HOME="$GEM_DIR" \
        "$RUBY_PREFIX/bin/gem" install principles --no-document
    mkdir -p "$HOME/.local/bin" "$HOME/.config/opencode/skills"
    ln -sfn "{{justfile_directory()}}/bin/principles" "$HOME/.local/bin/principles"
    ln -sfn "{{justfile_directory()}}/skills/principles" "$HOME/.config/opencode/skills/principles"
    echo "principles wrapper symlinked at ~/.local/bin/principles -> {{justfile_directory()}}/bin/principles"
    echo "OpenCode principles skill symlinked at ~/.config/opencode/skills/principles -> {{justfile_directory()}}/skills/principles"

# Set up all symlinks
all: npm-global-bin nvim herdr-core herdr-app reviewr opencode ghostty rex screenshot lch macflow opener-tunnel-if-supported gh-stats ocost opencode-resume herdr-profile bin zsh lazygit ziggity pax
    @echo "All dotfiles symlinked successfully!"

# FIXME: remove once this has run on every machine (Mac and vm-us)
# Undo what the archived tmux, herdr, zed, zwm and harlequin recipes installed on this machine,
# remove gh installs other than mise's, then remove dangling links into this checkout or the
# old Experiments conf. Run it from the checkout the links point to, after `just mise`, and
# after `just opener-tunnel` on the Mac. Safe to rerun.
cleanup-archived:
    #!/usr/bin/env bash
    set -uo pipefail
    REPO="{{justfile_directory()}}"
    OLD_CONF="$HOME/Projects/Experiments/Experiments/conf"
    FAILED=0
    removed() { echo "removed $1"; }
    skipped() { echo "skipped $1: $2"; }
    failed() { echo "failed $1: $2"; FAILED=1; }

    # Removes the link at $1 only when it points exactly at $2.
    remove_link() {
        if [ -L "$1" ]; then
            if [ "$(readlink "$1")" = "$2" ]; then
                if rm "$1"; then removed "$1"; else failed "$1" "rm failed"; fi
            else
                skipped "$1" "points to $(readlink "$1")"
            fi
        elif [ -e "$1" ]; then
            skipped "$1" "not a symlink, left in place"
        else
            skipped "$1" "absent"
        fi
    }

    tmux_has_sessions() { command -v tmux >/dev/null && tmux ls >/dev/null 2>&1; }

    echo "== 1. leftover opener-tunnel tmux session"
    TMUX_BLOCKED=0
    if ! command -v tmux >/dev/null; then
        skipped "tmux session lch-opener-tunnel" "tmux not installed"
    elif ! tmux has-session -t "=lch-opener-tunnel" 2>/dev/null; then
        skipped "tmux session lch-opener-tunnel" "not running"
    else
        SUPERVISOR="$(find "$(uv tool dir 2>/dev/null || echo /nonexistent)/opener-tunnel" -path '*/opener_tunnel/supervisor.py' 2>/dev/null | head -n 1)"
        if [ -n "$SUPERVISOR" ] && grep -q TmuxController "$SUPERVISOR"; then
            failed "tmux session lch-opener-tunnel" "the installed opener-tunnel still uses tmux; run just opener-tunnel first, then rerun"
            TMUX_BLOCKED=1
        elif tmux kill-session -t "=lch-opener-tunnel"; then
            removed "tmux session lch-opener-tunnel"
        else
            failed "tmux session lch-opener-tunnel" "kill-session failed"
        fi
    fi

    echo "== 2. Herdr CLI plugins, integration and binary"
    # The repo no longer pins the CLI in mise, so its shim may not resolve: use the install path.
    HERDR=""
    if command -v mise >/dev/null; then
        HERDR_DIR="$(mise ls --installed --json github:herdrdev/herdr 2>/dev/null | jq -r '.[0].install_path // empty' 2>/dev/null)"
        if [ -n "$HERDR_DIR" ] && [ -x "$HERDR_DIR/herdr" ]; then HERDR="$HERDR_DIR/herdr"; fi
    fi
    if [ -z "$HERDR" ] && command -v herdr >/dev/null && herdr --version >/dev/null 2>&1; then
        HERDR="$(command -v herdr)"
    fi
    if [ -z "$HERDR" ]; then
        skipped "Herdr CLI plugins and integration" "Herdr CLI not installed"
    elif ! PLUGINS="$("$HERDR" plugin list --json 2>/dev/null)"; then
        failed "Herdr CLI plugins" "herdr plugin list failed"
    else
        for ID in dotfiles.nav-wrap dotfiles.herdr-sidebar; do
            if printf '%s' "$PLUGINS" | jq -e --arg id "$ID" '.result.plugins[] | select(.plugin_id == $id)' >/dev/null; then
                if "$HERDR" plugin unlink "$ID"; then removed "Herdr plugin link $ID"; else failed "Herdr plugin link $ID" "unlink failed"; fi
            else
                skipped "Herdr plugin link $ID" "not registered"
            fi
        done
        IDS="$(printf '%s' "$PLUGINS" | jq -r '.result.plugins[] | select(.plugin_id == "chmarax.herdr-nvim" or .plugin_id == "persiyanov.reviewr" or (.source.owner // "" | ascii_downcase) + "/" + (.source.repo // "" | ascii_downcase) == "thanhdat77/herdr-navigator") | .plugin_id')"
        if [ -z "$IDS" ]; then
            skipped "Herdr plugins herdr-nvim, reviewr, herdr-navigator" "not installed"
        fi
        for ID in $IDS; do
            if "$HERDR" plugin uninstall "$ID"; then removed "Herdr plugin $ID"; else failed "Herdr plugin $ID" "uninstall failed"; fi
        done
        if "$HERDR" integration status 2>/dev/null | grep -q '^opencode: installed'; then
            if "$HERDR" integration uninstall opencode; then removed "Herdr OpenCode integration"; else failed "Herdr OpenCode integration" "uninstall failed"; fi
        else
            skipped "Herdr OpenCode integration" "not installed"
        fi
    fi
    # Reviewr's plugin build linked its binary here; mise now provides herdr-reviewr.
    LINK="$HOME/.local/bin/herdr-reviewr"
    if [ -L "$LINK" ]; then
        case "$(readlink "$LINK")" in
            "$HOME/.config/herdr/plugins/"*) if rm "$LINK"; then removed "$LINK"; else failed "$LINK" "rm failed"; fi ;;
            *) skipped "$LINK" "points to $(readlink "$LINK")" ;;
        esac
    else
        skipped "$LINK" "absent or not a symlink"
    fi
    HERDR_SERVERS="$(ps -axo pid=,command= | awk '$2 ~ /(^|\/)herdr$/ && / server( |$)/')"
    if ! command -v mise >/dev/null || ! mise ls --installed --json github:herdrdev/herdr 2>/dev/null | jq -e 'length > 0' >/dev/null 2>&1; then
        skipped "mise github:herdrdev/herdr" "not installed by mise"
    elif [ -n "$HERDR_SERVERS" ]; then
        failed "mise github:herdrdev/herdr" "Herdr CLI servers are running; stop them, then rerun:"
        printf '    %s\n' "$HERDR_SERVERS"
    elif mise uninstall --all github:herdrdev/herdr; then
        removed "mise github:herdrdev/herdr"
    else
        failed "mise github:herdrdev/herdr" "mise uninstall failed"
    fi
    echo "note: ~/.config/herdr is left in place; the Herdr app's gitview config lives there"

    echo "== 3. links created by the archived recipes"
    remove_link "$HOME/.config/tmux" "$REPO/tmux"
    remove_link "$HOME/.config/herdr/config.toml" "$REPO/herdr/config.toml"
    if [ "$(uname)" = "Darwin" ]; then
        remove_link "$HOME/.config/herdr/config-gpui.local.toml" "$REPO/herdr/config-gpui.local.toml"
    fi
    remove_link "$HOME/.config/herdr/plugins/config/herdr-navigator/config.toml" "$REPO/herdr/navigator.toml"
    remove_link "$HOME/.config/herdr/plugins/config/persiyanov.reviewr/config.toml" "$REPO/herdr/reviewr.toml"
    remove_link "$HOME/.config/herdr-nav-wrap" "$REPO/herdr/plugin/nav_wrap"
    remove_link "$HOME/.config/herdr-sidebar" "$REPO/bin/herdr_sidebar"
    remove_link "$HOME/.config/zed/settings.json" "$REPO/zed/settings.json"
    remove_link "$HOME/.config/zed/keymap.json" "$REPO/zed/keymap.json"
    remove_link "$HOME/.config/zwm/config.json" "$REPO/zwm/config.json"
    remove_link "$HOME/.config/harlequin/config.toml" "$REPO/harlequin/config.toml"
    if [ -f "$REPO/harlequin/config.toml" ]; then
        echo "note: Harlequin credentials left at $REPO/harlequin/config.toml"
    fi

    echo "== 4. installs"
    if ! command -v brew >/dev/null; then
        for BREW in /opt/homebrew/bin/brew /home/linuxbrew/.linuxbrew/bin/brew /usr/local/bin/brew; do
            if [ -x "$BREW" ]; then eval "$("$BREW" shellenv)"; break; fi
        done
    fi
    if ! command -v brew >/dev/null; then
        skipped "brew gitmux and tmux" "brew not installed"
    else
        if brew list --formula gitmux >/dev/null 2>&1; then
            if brew uninstall gitmux; then removed "brew gitmux"; else failed "brew gitmux" "uninstall failed"; fi
        else
            skipped "brew gitmux" "not installed"
        fi
        if ! brew list --formula tmux >/dev/null 2>&1; then
            if command -v tmux >/dev/null; then
                skipped "tmux" "$(command -v tmux) was not installed by brew, left in place"
            else
                skipped "brew tmux" "not installed"
            fi
        elif [ "$TMUX_BLOCKED" = 1 ]; then
            skipped "brew tmux" "the opener-tunnel session is still owned by the old service (step 1)"
        elif tmux_has_sessions; then
            failed "brew tmux" "tmux sessions are running; end them, then rerun:"
            tmux ls | sed 's/^/    /'
        elif brew uninstall tmux; then
            removed "brew tmux"
        else
            failed "brew tmux" "uninstall failed"
        fi
    fi
    PLUGIN_DIR="$HOME/.tmux/plugins"
    TPM_NAMES="tpm tmux-sensible tmux-resurrect tmux-continuum tmux vim-tmux-navigator"
    for NAME in $TPM_NAMES; do
        DIR="$PLUGIN_DIR/$NAME"
        if [ -d "$DIR" ] && [ ! -L "$DIR" ] && [ -e "$DIR/.git" ]; then
            if rm -rf "$DIR"; then removed "$DIR"; else failed "$DIR" "rm failed"; fi
        elif [ -e "$DIR" ] || [ -L "$DIR" ]; then
            skipped "$DIR" "not a TPM git checkout, left in place"
        else
            skipped "$DIR" "absent"
        fi
    done
    if [ -d "$PLUGIN_DIR" ] && [ ! -L "$PLUGIN_DIR" ]; then
        if rmdir "$PLUGIN_DIR" 2>/dev/null; then
            removed "$PLUGIN_DIR"
        else
            for ENTRY in "$PLUGIN_DIR"/* "$PLUGIN_DIR"/.[!.]*; do
                case " $TPM_NAMES " in *" $(basename "$ENTRY") "*) continue ;; esac
                if [ -e "$ENTRY" ] || [ -L "$ENTRY" ]; then skipped "$ENTRY" "not installed by the tmux recipe, left in place"; fi
            done
        fi
    fi
    if [ -e "$HOME/.tmux/resurrect" ]; then
        skipped "$HOME/.tmux/resurrect" "saved tmux sessions, left in place"
    fi
    # The zwm recipe installed the lch-zwm launchd job, which lch no longer knows and launchd
    # restarts every 10 seconds, the zwm binary it built and the directory step 3 emptied.
    ZWM_PLIST="$HOME/Library/LaunchAgents/com.vikramsg.dotfiles.lch-zwm.plist"
    if [ ! -e "$ZWM_PLIST" ]; then
        skipped "launchd job lch-zwm" "not installed"
    elif "$HOME/.local/bin/lch" uninstall lch-zwm >/dev/null; then
        removed "launchd job lch-zwm"
    else
        failed "launchd job lch-zwm" "lch uninstall failed"
    fi
    if [ -f "$HOME/.local/bin/zwm" ] && [ ! -L "$HOME/.local/bin/zwm" ]; then
        if rm "$HOME/.local/bin/zwm"; then removed "$HOME/.local/bin/zwm"; else failed "$HOME/.local/bin/zwm" "rm failed"; fi
    else
        skipped "$HOME/.local/bin/zwm" "absent"
    fi
    if [ -d "$HOME/.config/zwm" ]; then
        if rmdir "$HOME/.config/zwm" 2>/dev/null; then removed "$HOME/.config/zwm"; else skipped "$HOME/.config/zwm" "not empty, left in place"; fi
    fi
    echo "note: not uninstalled: rust, Zed.app, VS Code.app, Sheprd.app, ~/.local/bin/zed"

    echo "== 5. gh installs other than mise's"
    # mise installs gh (mise/config.toml). A Homebrew or apt gh shadows it on some PATHs, such
    # as a bare /usr/bin:/bin, so they go, but only once mise's gh runs.
    if ! command -v mise >/dev/null || ! MISE_GH="$(mise which gh 2>/dev/null)" || ! "$MISE_GH" --version >/dev/null 2>&1; then
        failed "gh from Homebrew and apt" "mise's gh does not run; run just mise, then rerun"
    else
        if command -v brew >/dev/null && brew list --formula gh >/dev/null 2>&1; then
            if brew uninstall gh; then removed "brew gh"; else failed "brew gh" "uninstall failed"; fi
        else
            skipped "brew gh" "not installed"
        fi
        if [ "$(uname)" != "Linux" ]; then
            skipped "apt gh" "not Linux"
        else
            if dpkg -s gh >/dev/null 2>&1; then
                if sudo apt-get remove -y gh; then removed "apt gh"; else failed "apt gh" "apt-get remove failed"; fi
            else
                skipped "apt gh" "not installed"
            fi
            # GitHub's apt repository and its key, so apt does not install or upgrade gh again.
            for FILE in /etc/apt/sources.list.d/github-cli.list /etc/apt/keyrings/githubcli-archive-keyring.gpg; do
                if [ -e "$FILE" ]; then
                    if sudo rm "$FILE"; then removed "$FILE"; else failed "$FILE" "rm failed"; fi
                else
                    skipped "$FILE" "absent"
                fi
            done
        fi
    fi

    echo "== 6. dangling links into this checkout or the old Experiments conf"
    for SPEC in "$HOME:1" "$HOME/.config:3" "$HOME/.local/bin:1"; do
        DIR="${SPEC%:*}"
        DEPTH="${SPEC##*:}"
        [ -d "$DIR" ] || continue
        while IFS= read -r LINK; do
            # Anything that still resolves is never touched.
            [ -e "$LINK" ] && continue
            TARGET="$(readlink "$LINK")"
            case "$TARGET" in
                "$REPO/"* | "$OLD_CONF/"*)
                    if rm "$LINK"; then removed "$LINK (dangling -> $TARGET)"; else failed "$LINK" "rm failed"; fi
                    ;;
                *) skipped "$LINK" "dangling, points to $TARGET outside this checkout" ;;
            esac
        done < <(find -P "$DIR" -mindepth 1 -maxdepth "$DEPTH" -type l 2>/dev/null)
    done

    if [ "$FAILED" = 1 ]; then
        echo "Some steps failed; see the failed lines above."
        exit 1
    fi

# Run Python tests
python-tests:
    @echo "Running Python tests using uv dev group..."
    uv run --group dev pytest


# Configure remote sshd for resilient autossh reconnects (Linux only)
# Run this on the REMOTE VM from its dotfiles checkout.
setup-ssh-forwarding:
    @if [ "$(uname)" = "Linux" ]; then \
        CONFIG_DIR="/etc/ssh/sshd_config.d"; \
        CONFIG_FILE="$CONFIG_DIR/05-vm-resilience.conf"; \
        echo "Writing SSH resilience config to $CONFIG_FILE..."; \
        sudo mkdir -p "$CONFIG_DIR"; \
        printf '%s\n' \
            '# Managed by: just setup-ssh-forwarding' \
            '# Purpose: make sleep/wake autossh reconnects fast and predictable.' \
            '' \
            '# Remove stale Unix domain socket forwards cleanly.' \
            'StreamLocalBindUnlink yes' \
            '' \
            '# Server-side keepalive: detect dead laptop clients quickly.' \
            '# 15s * 3 misses = 45s until ghost connections are dropped.' \
            'ClientAliveInterval 15' \
            'ClientAliveCountMax 3' \
            | sudo tee "$CONFIG_FILE" > /dev/null; \
        echo "Validating sshd config..."; \
        if sudo sshd -t 2>/dev/null || sudo /usr/sbin/sshd -t 2>/dev/null; then \
            echo "Config valid. Restarting sshd..."; \
            if sudo systemctl restart ssh 2>/dev/null; then \
                true; \
            elif sudo systemctl restart sshd 2>/dev/null; then \
                true; \
            else \
                echo "ERROR: Could not restart ssh.service or sshd.service."; \
                exit 1; \
            fi; \
            echo "Applied. Active values:"; \
            EFFECTIVE_VALUES="$(sudo sshd -T 2>/dev/null || sudo /usr/sbin/sshd -T 2>/dev/null)"; \
            printf '%s\n' "$EFFECTIVE_VALUES" | grep -E '^(streamlocalbindunlink|clientaliveinterval|clientalivecountmax) '; \
            EFFECTIVE_INTERVAL="$(printf '%s\n' "$EFFECTIVE_VALUES" | grep -E '^clientaliveinterval ' | cut -d' ' -f2)"; \
            EFFECTIVE_COUNTMAX="$(printf '%s\n' "$EFFECTIVE_VALUES" | grep -E '^clientalivecountmax ' | cut -d' ' -f2)"; \
            EFFECTIVE_UNLINK="$(printf '%s\n' "$EFFECTIVE_VALUES" | grep -E '^streamlocalbindunlink ' | cut -d' ' -f2)"; \
            if [ "$EFFECTIVE_INTERVAL" != "15" ] || [ "$EFFECTIVE_COUNTMAX" != "3" ] || [ "$EFFECTIVE_UNLINK" != "yes" ]; then \
                echo "WARNING: Effective sshd values differ from desired settings."; \
                echo "Desired: clientaliveinterval=15 clientalivecountmax=3 streamlocalbindunlink=yes"; \
                echo "Effective: clientaliveinterval=$EFFECTIVE_INTERVAL clientalivecountmax=$EFFECTIVE_COUNTMAX streamlocalbindunlink=$EFFECTIVE_UNLINK"; \
                echo "Hint: sshd uses first-matching values from included drop-ins. Use an earlier filename if needed."; \
            fi; \
        else \
            echo "ERROR: sshd config validation failed. Not restarting sshd."; \
            exit 1; \
        fi \
    else \
        echo "Skipping SSH forwarding setup on non-Linux OS"; \
    fi
