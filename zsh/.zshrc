#########################################
# Load mise before plugins so interactive commands use the selected tool versions.
export PATH="$HOME/.local/bin:$PATH"
if command -v mise >/dev/null 2>&1; then
    eval "$(mise activate zsh)"
fi

#########################################
# Prefer Homebrew's Rustup installation on macOS.
if [[ -d /opt/homebrew/opt/rustup/bin ]]; then
    export PATH="/opt/homebrew/opt/rustup/bin:$PATH"
fi

#########################################
# Interactive shell settings
bindkey -e
# Default options for fzf. Opens preview on right and uses Tokyo Night
export FZF_DEFAULT_OPTS="--style full \
--color='fg:#c0caf5,bg:#1a1b26,hl:#ff9e64,fg+:#c0caf5,bg+:#292e42,hl+:#ff9e64,info:#7dcfff,prompt:#7aa2f7,pointer:#9ece6a,marker:#9ece6a,spinner:#bb9af7,header:#565f89,border:#3b4261,label:#bb9af7,query:#c0caf5' \
--preview 'fzf-preview.sh {}' \
--bind 'focus:transform-header:file --brief {}'"

##################################################################################
# The settings above are ones we need for fast setup
# They run before the plugins below load (e.g. Herdr-launched tabs).
##################################################################################
# Install zinit
# Home is $HOME/.local/share/zinit/
# Directly copied from https://github.com/zdharma-continuum/zinit
ZINIT_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}/zinit/zinit.git"
[ ! -d $ZINIT_HOME ] && mkdir -p "$(dirname $ZINIT_HOME)"
[ ! -d $ZINIT_HOME/.git ] && git clone https://github.com/zdharma-continuum/zinit.git "$ZINIT_HOME"
source "${ZINIT_HOME}/zinit.zsh"

#########################################
# Plugins

## Prompt
### Starship

#### The following will install and then use starship. No need to install separately
#### To configure use `starship config`

#### Load starship theme
#### line 1: `starship` binary as command, from github release
#### line 2: starship setup at clone(create init.zsh, completion)
#### line 3: pull behavior same as clone, source init.zsh
zinit ice as"command" from"gh-r" \
          atclone"./starship init zsh > init.zsh; ./starship completions zsh > _starship" \
          atpull"%atclone" src"init.zsh"
zinit light starship/starship

### Syntax highlighting

#### Plugin history-search-multi-word loaded with investigating.
zinit ice wait lucid
zinit load zdharma-continuum/history-search-multi-word

#### More plugins
zinit ice wait lucid
zinit light zsh-users/zsh-completions

zinit ice wait lucid
zinit light zsh-users/zsh-autosuggestions

zinit ice wait lucid
zinit light zdharma-continuum/fast-syntax-highlighting

#### Dotenv plugin for automatic .env loading
# Disable confirmation prompt and auto-load .env files
ZSH_DOTENV_PROMPT=false
zinit snippet OMZP::dotenv

# Enable completions
autoload -Uz compinit && compinit

# -q is for quiet; actually run all the `compdef's saved before `compinit` call
# (`compinit' declares the `compdef' function, so it cannot be used until
# `compinit' is ran; Zinit solves this via intercepting the `compdef'-calls and
# storing them for later use with `zinit cdreplay')

zinit cdreplay -q

#########################################
# History Configuration
HISTFILE="$HOME/.zsh_history"
HISTSIZE=10000               # How many lines to keep in the current session
SAVEHIST=10000               # How many lines to save in the history file
# History Options
setopt APPEND_HISTORY        # Append to the history file, don't overwrite
setopt SHARE_HISTORY         # Share history between different terminal sessions
setopt HIST_IGNORE_DUPS      # Don't record the same command twice in a row
setopt HIST_IGNORE_ALL_DUPS  # Remove older duplicate entries from history
setopt HIST_IGNORE_SPACE     # Don't record commands starting with a space
setopt HIST_REDUCE_BLANKS    # Remove extra blanks from commands

#########################################
# Common aliases
alias vi="nvim"
alias nvim13="mise exec neovim@0.13.0 -- nvim"
# Interactive `opencode` runs the Rust opencode-native and forwards all arguments to it. Only
# interactive shells read .zshrc, so scripts that call `opencode`, such as handoff.py's
# `opencode api`, still run the real binary; `command opencode` reaches it here.
alias opencode="opencode-native"

[[ -f ~/.zsh_script ]] && source ~/.zsh_script

# Replace standard ls with lsd, which adds icons and takes most of ls's flags, so `ls -lath` works.
# It rejects some macOS-only flags such as `-@`; run `/bin/ls` for those.
# The time sort with the newest at the bottom comes from lsd/config.yaml, not a `-t` here: lsd keeps `-t`
# even when `-S` is added, while a flag overrides the config's sort.
alias ls='lsd'
# One entry per line, files and folders, by full path: a path with a folder in it can be
# Cmd-clicked in Herdr to open it. lsd prints each path as given, so lsf passes it absolute paths.
# Usage: lsf [dir] [lsd flags]. The shell glob picks the entries, so hidden ones stay out even
# with `-a`. The null glob makes an empty directory print nothing, rather than lsd listing the
# current directory.
lsf() {
    local dir=${${1:-.}:A}
    [[ -d $dir ]] || { print -u2 "lsf: not a directory: ${1:-.}"; return 1 }
    local -a entries=( $dir/*(N) )
    (( $#entries )) || return 0
    lsd -1d "${@:2}" -- $entries
}

if [[ "$OSTYPE" == "linux-gnu"* ]]; then
    export BROWSER="xdg-open"
    export GH_BROWSER="xdg-open"
fi

# alias python="echo 'Do not use python\nUse uv for all Python related usage.'"
# alias python3="echo 'Do not use python3\nUse uv for all Python related usage.'"

#########################################
# Init zoxide
eval "$(zoxide init zsh)"

if [[ -f "$HOME/.zshrc.local" ]]; then
    source "$HOME/.zshrc.local"
fi

# Mise updates PATH on prompts and directory changes; restore wrappers after its hooks.
_osc7577_prepend_bin() {
    if [[ -d "$osc7577_bin" ]]; then
        path=("$osc7577_bin" ${path:#$osc7577_bin})
    fi
}
autoload -Uz add-zsh-hook
add-zsh-hook precmd _osc7577_prepend_bin
add-zsh-hook chpwd _osc7577_prepend_bin
_osc7577_prepend_bin
