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
# The Linux clipboard service is available to non-interactive shells too.
if [ "${DISPLAY+x}" != x ] && [ -S /tmp/.X11-unix/X99 ] && [ "$(uname -s)" = "Linux" ]; then
    export DISPLAY=:99
fi
# Program-resume wrappers precede real tools; .zshrc restores precedence after mise's hooks.
# Keep this shared entry while any bin/osc7577 plugin is installed.
osc7577_bin="$HOME/.local/share/osc7577/bin"
if [ -d "$osc7577_bin" ]; then
    export PATH="$osc7577_bin:$PATH"
fi

# Ziggity has no global config path of its own; see ziggity/config.ini.
export ZIGGITY_CONFIG="$HOME/.config/ziggity/config.ini"

# Keep OpenCode from automatically importing Claude's skills.
export OPENCODE_DISABLE_CLAUDE_CODE_SKILLS=1

if [ "$(uname -s)" = "Linux" ]; then
    # Match the Mac tunnel port for Browse's Host-header check and leave port 19988 for the Mac's local relay.
    export OPENCODE_BROWSER_PORT="${OPENCODE_BROWSER_PORT-19989}"
fi

export EDITOR="nvim"
export VISUAL="nvim"

# The VM's AWS CLI profile assumes an AWS role with its GCP identity. /etc/environment selects it only for login
# sessions, and herdr-core terminals do not inherit that. The Mac has no such file and keeps ~/.aws/config.
if [ -r /etc/aws/config ]; then
    export AWS_CONFIG_FILE=/etc/aws/config
fi
