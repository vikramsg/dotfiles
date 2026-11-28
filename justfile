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

# Set up Tmux symlink
tmux:
    @echo "Setting up Tmux symlink..."
    mkdir -p ~/.config
    ln -sfn {{justfile_directory()}}/tmux ~/.config/tmux
    @echo "Tmux symlink created at ~/.config/tmux -> {{justfile_directory()}}/tmux"
    @if [ ! -d ~/.tmux/plugins/tpm ]; then \
        echo "Installing Tmux Plugin Manager (TPM)..."; \
        git clone https://github.com/tmux-plugins/tpm ~/.tmux/plugins/tpm; \
    else \
        echo "TPM is already installed."; \
    fi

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

# Set up Herdr config symlink while preserving its runtime directory
herdr: mise
    @CONFIG_FILE="{{justfile_directory()}}/herdr/config.toml"; \
        CONFIG_DIR="$HOME/.config/herdr"; \
        TARGET="$CONFIG_DIR/config.toml"; \
        echo "Herdr config source: $CONFIG_FILE"; \
        echo "Herdr config target: $TARGET"; \
        mkdir -p "$HOME/.config"; \
        if [ -L "$CONFIG_DIR" ]; then \
            echo "ERROR: $CONFIG_DIR is a symlink; Herdr requires a normal runtime directory."; \
            exit 1; \
        elif [ -e "$CONFIG_DIR" ] && [ ! -d "$CONFIG_DIR" ]; then \
            echo "ERROR: $CONFIG_DIR exists and is not a directory."; \
            exit 1; \
        fi; \
        mkdir -p "$CONFIG_DIR"; \
        if [ -L "$TARGET" ]; then \
            CURRENT_TARGET="$(readlink "$TARGET")"; \
            if [ "$CURRENT_TARGET" != "$CONFIG_FILE" ]; then \
                echo "ERROR: $TARGET is a symlink to $CURRENT_TARGET, not the managed config."; \
                exit 1; \
            fi; \
        elif [ -e "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink."; \
            echo "Move or migrate it manually before running this recipe."; \
            exit 1; \
        else \
            ln -s "$CONFIG_FILE" "$TARGET"; \
        fi; \
        echo "Herdr config symlink created at $TARGET -> $CONFIG_FILE"
    @if [ "$(uname)" = "Darwin" ]; then \
        SOURCE="{{justfile_directory()}}/herdr/config-gpui.local.toml"; \
        TARGET="$HOME/.config/herdr/config-gpui.local.toml"; \
        if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then \
            :; \
        elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."; \
            exit 1; \
        else \
            ln -s "$SOURCE" "$TARGET"; \
        fi; \
    fi
    @SOURCE="{{justfile_directory()}}/herdr/navigator.toml"; \
        CONFIG_DIR="$HOME/.config/herdr/plugins/config/herdr-navigator"; \
        TARGET="$CONFIG_DIR/config.toml"; \
        mkdir -p "$CONFIG_DIR"; \
        if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then \
            :; \
        elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then \
            echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."; \
            exit 1; \
        else \
            ln -s "$SOURCE" "$TARGET"; \
        fi
    PATH="$HOME/.local/bin:$PATH" mise exec -- just --justfile "{{justfile_directory()}}/herdr/plugin/nav_wrap/justfile" link
    PATH="$HOME/.local/bin:$PATH" mise exec -- just --justfile "{{justfile_directory()}}/bin/herdr_sidebar/justfile" link
    PATH="$HOME/.local/bin:$PATH" mise exec -- just --justfile "{{justfile_directory()}}/herdr/justfile" link-reviewr-config install integrations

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
    ln -sfn {{justfile_directory()}}/skills/browse ~/.config/opencode/skills/browse
    ln -sfn {{justfile_directory()}}/skills/reflect ~/.config/opencode/skills/reflect
    @echo "Opencode symlink created at ~/.config/opencode/opencode.json -> {{justfile_directory()}}/opencode/opencode.json"
    @echo "OpenCode 2 CLI config symlinked to ~/.config/opencode/cli.json"
    @echo "OpenCode instructions symlinked to ~/.config/opencode/AGENTS.md"
    @echo "Opencode agent directory symlinked to ~/.config/opencode/agents"
    @echo "Opencode commands directory symlinked to ~/.config/opencode/commands"
    @echo "OpenCode show-me skill symlinked to ~/.config/opencode/skills/show-me"
    @echo "OpenCode Herdr skill symlinked to ~/.config/opencode/skills/herdr"
    @echo "OpenCode browse skill symlinked to ~/.config/opencode/skills/browse"
    @echo "OpenCode reflect skill symlinked to ~/.config/opencode/skills/reflect"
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
    #!/usr/bin/env bash
    set -euo pipefail
    SOURCE="{{justfile_directory()}}/rex"
    TARGET="${XDG_CONFIG_HOME:-$HOME/.config}/rex"
    mkdir -p "$(dirname "$TARGET")"
    if [ -L "$TARGET" ] && [ "$(readlink "$TARGET")" = "$SOURCE" ]; then
        :
    elif [ -e "$TARGET" ] || [ -L "$TARGET" ]; then
        echo "ERROR: $TARGET exists and is not the managed symlink. Move or migrate it manually first."
        exit 1
    else
        ln -s "$SOURCE" "$TARGET"
    fi
    echo "Rex config symlinked at $TARGET -> $SOURCE"
    if ! command -v rex >/dev/null; then
        echo "Rex is not installed; skipping config check and reload."
        exit 0
    fi
    rex config check
    if rex --autostart=false whoami >/dev/null 2>&1; then
        rex config reload
    else
        echo "No Rex server is running; it reads the config when it starts."
    fi

# Set up Zed symlink
zed:
    @echo "Setting up Zed symlink..."
    mkdir -p ~/.config/zed
    ln -sfn {{justfile_directory()}}/zed/settings.json ~/.config/zed/settings.json
    ln -sfn {{justfile_directory()}}/zed/keymap.json ~/.config/zed/keymap.json
    @echo "Zed settings symlink created at ~/.config/zed/settings.json -> {{justfile_directory()}}/zed/settings.json"
    @echo "Zed keymap symlink created at ~/.config/zed/keymap.json -> {{justfile_directory()}}/zed/keymap.json"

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
            echo "Linux detected: Enabling systemd lingering to preserve background processes (like tmux) across SSH disconnects..."; \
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
        if ! git config --global --get user.name > /dev/null; then \
            echo "ERROR: Git user.name is not configured."; \
            exit 1; \
        fi; \
        if ! git config --global --get user.email > /dev/null; then \
            echo "ERROR: Git user.email is not configured."; \
            exit 1; \
        fi; \
        echo "Git config symlink is correct."; \
        echo "Git push.default and branch.autoSetupMerge are correct."; \
        echo "Git identity resolves without printing PII."


# Set up Harlequin symlink
harlequin:
    @echo "Setting up Harlequin symlink..."
    mkdir -p ~/.config/harlequin
    @if [ ! -f {{justfile_directory()}}/harlequin/config.toml ]; then \
        echo "Missing local Harlequin config: {{justfile_directory()}}/harlequin/config.toml"; \
        echo "Create it from harlequin/config.example.toml and fill in local credentials."; \
        exit 1; \
    fi
    ln -sfn {{justfile_directory()}}/harlequin/config.toml ~/.config/harlequin/config.toml
    @echo "Harlequin symlink created at ~/.config/harlequin/config.toml -> {{justfile_directory()}}/harlequin/config.toml"

# Keep `all` usable when the intentionally untracked local credentials are absent.
[private]
harlequin-if-configured:
    @if [ -f "{{justfile_directory()}}/harlequin/config.toml" ]; then \
        just --justfile "{{justfile()}}" harlequin; \
    else \
        echo "Skipping Harlequin: create harlequin/config.toml from config.example.toml to enable it."; \
    fi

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
all: npm-global-bin nvim tmux herdr herdr-core herdr-app opencode ghostty rex zed screenshot lch macflow opener-tunnel-if-supported gh-stats ocost opencode-resume herdr-profile bin zsh lazygit ziggity pax harlequin-if-configured
    @echo "All dotfiles symlinked successfully!"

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
