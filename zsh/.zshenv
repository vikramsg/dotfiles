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
# `opencode` through the OSC 7577 wrapper, so herdr-core can reopen its session after a restart.
# First on PATH, so every launcher that starts OpenCode by name goes through it; .zshrc puts it
# back in front for interactive shells.
# TEMPORARY: remove with bin/opencode_osc7577 once OpenCode reports OSC 7577 itself.
opencode_osc7577_bin="$HOME/.local/share/opencode-osc7577/bin"
if [ -d "$opencode_osc7577_bin" ]; then
    export PATH="$opencode_osc7577_bin:$PATH"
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
