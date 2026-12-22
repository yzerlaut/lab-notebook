# ---------------------------------------------------------------------------
# Load all the shell helpers of this folder
#
#   source ~/code/yann/utils/bash/profile.sh      (e.g. in ~/.zshrc or ~/.bashrc)
#
# Sources every *.sh file next to this one, except this file and the standalone
# scripts (files starting with a shebang "#!", e.g. ipad_sync.sh, which runs
# the sync when executed and must not be sourced).
# Works in bash and zsh.
# ---------------------------------------------------------------------------

_utils_bash_load() {
    local dir f first
    if [ -n "$ZSH_VERSION" ]; then
        dir=$(eval 'echo ${${(%):-%x}:A:h}')   # this file, when sourced in zsh
    else
        dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
    fi
    for f in "$dir"/*.sh; do
        [ -f "$f" ] || continue                 # no match: the glob stays literal
        [ "$(basename "$f")" = "profile.sh" ] && continue
        IFS= read -r first < "$f"
        case "$first" in '#!'*) continue ;; esac
        . "$f"
    done
}
_utils_bash_load
unset -f _utils_bash_load

set -o vi

sleep 0.5s
clear


