# SSH-launched daemons need these executable paths before interactive shells start.
# Keep this file POSIX-compatible: the OS Login VM also sources it from Bash.
if [ -d /home/linuxbrew/.linuxbrew/bin ]; then
    export PATH="/home/linuxbrew/.linuxbrew/bin:$PATH"
fi
# Cargo-installed tools such as uv.
if [ -d "$HOME/.cargo/bin" ]; then
    export PATH="$HOME/.cargo/bin:$PATH"
fi
export PATH="$HOME/.local/bin:$PATH"
# Mise shims make pinned tools available to SSH commands and non-interactive shells.
export PATH="${MISE_DATA_DIR:-$HOME/.local/share/mise}/shims:$PATH"
# Program-resume wrappers precede real tools; .zshrc restores precedence after interactive setup.
# Keep this shared entry while any bin/osc7577 plugin is installed.
osc7577_bin="$HOME/.local/share/osc7577/bin"
if [ -d "$osc7577_bin" ]; then
    export PATH="$osc7577_bin:$PATH"
fi

# Ziggity has no global config path of its own; see ziggity/config.ini.
export ZIGGITY_CONFIG="$HOME/.config/ziggity/config.ini"

# Keep OpenCode from automatically importing Claude's skills.
export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1

# Pax's default model, on the ChatGPT sign-in (`/login openai-codex`); see pax/README.md.
# `pax config set` refuses to change the model, so its default lives here.
export CLAI_MODEL="openai-codex:gpt-6.2-sol"

export EDITOR="nvim"
export VISUAL="nvim"
