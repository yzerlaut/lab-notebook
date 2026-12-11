# ---------------------------------------------------------------------------
# Work in the same folder (relative to ~) on another computer
#
# <host> is an ssh alias from ~/.ssh/config (or user@host). The remote folder
# is the current one taken relative to ~, so ~/code/my-folder here is
# ~/code/my-folder there, whatever the home path on the host.
#
#   go_to       <host>                    ssh into the mirrored folder
#   work_on     <host>                    open two X-forwarded xterms on the host
#   rsync_to    <host> [-n]               copy the current folder to the host
#   rsync_from  <host> [-n]               copy the host folder here
#   copy_to     <host> <path> [<path> ..] scp files/folders to the host folder
#   copy_from   <host> <path> [<path> ..] scp files/folders from the host folder
#   pull_on     <host>                    git pull in the host folder
#   run_on      <host> <script> [args]    run a script in the host folder
#                                         (.py with python, .sh with bash)
#   print_on    <host> <file>             print a file with the host's printer
#
# rsync_to/from never delete files (no --delete). -n = dry run.
# Works in bash and zsh. Needs ssh access to the host (keys recommended).
# ---------------------------------------------------------------------------

REMOTE_PRINTER="${REMOTE_PRINTER:-Copieurs_Sharp}"   # printer name on the host (print_on)

# quote a string for the remote shell: abc'd -> 'abc'\''d'
_rm_q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

# escape a remote rsync/scp path for the remote shell: my folder -> my\ folder
_rm_e() { printf '%s' "$1" | sed 's/[^A-Za-z0-9_.\/+-]/\\&/g'; }

# current folder relative to ~ (fails if outside ~)
_rm_rel() {
    case "$PWD" in
        "$HOME")   printf '.\n' ;;
        "$HOME"/*) printf '%s\n' "${PWD#"$HOME"/}" ;;
        *) echo "$PWD is not inside your home folder ($HOME)" >&2; return 1 ;;
    esac
}

# _rm_check <function name> <host> <nb of args given> <min nb of args>
_rm_check() {
    if [ -z "$2" ] || [ "$3" -lt "$4" ]; then
        echo "usage: see the header of utils/bash/remote.sh ($1)" >&2; return 1
    fi
}

go_to() {
    _rm_check go_to "$1" $# 1 || return 1
    local rel; rel=$(_rm_rel) || return 1
    ssh -t "$1" "cd $(_rm_q "$rel") 2>/dev/null || echo 'no ~/$rel on $1, staying in ~'; exec \$SHELL -l"
}

work_on() {
    _rm_check work_on "$1" $# 1 || return 1
    ssh -fnXY "$1" 'xterm & xterm & wait'
}

rsync_to() {
    _rm_check rsync_to "$1" $# 1 || return 1
    local rel; rel=$(_rm_rel) || return 1
    [ "$2" = -n ] || ssh "$1" "mkdir -p $(_rm_q "$rel")" || return 1
    RSYNC_OLD_ARGS=1 rsync -avhP $2 ./ "$1:$(_rm_e "$rel")/"
}

rsync_from() {
    _rm_check rsync_from "$1" $# 1 || return 1
    local rel; rel=$(_rm_rel) || return 1
    RSYNC_OLD_ARGS=1 rsync -avhP $2 "$1:$(_rm_e "$rel")/" ./
}

copy_to() {
    _rm_check copy_to "$1" $# 2 || return 1
    local host="$1" rel p; rel=$(_rm_rel) || return 1; shift
    for p in "$@"; do
        p="${p%/}"
        [ -e "$p" ] || { echo "  ! not found: $p" >&2; continue; }
        ssh "$host" "mkdir -p $(_rm_q "$rel/$(dirname "$p")")" &&
            scp -r "$p" "$host:$(_rm_e "$rel/$(dirname "$p")")/"
    done
}

copy_from() {
    _rm_check copy_from "$1" $# 2 || return 1
    local host="$1" rel p; rel=$(_rm_rel) || return 1; shift
    for p in "$@"; do
        p="${p%/}"
        mkdir -p "$(dirname "$p")" && scp -r "$host:$(_rm_e "$rel/$p")" "$(dirname "$p")/"
    done
}

pull_on() {
    _rm_check pull_on "$1" $# 1 || return 1
    local rel; rel=$(_rm_rel) || return 1
    ssh -t "$1" "source ~/.bashrc; cd $(_rm_q "$rel") && git pull"
}

run_on() {
    _rm_check run_on "$1" $# 2 || return 1
    local host="$1" rel cmd a; rel=$(_rm_rel) || return 1; shift
    case "$1" in
        *.py) cmd="python" ;;
        *.sh) cmd="bash" ;;
        *)    cmd="" ;;
    esac
    for a in "$@"; do cmd="$cmd $(_rm_q "$a")"; done
    echo "== on $host, in ~/$rel:$cmd"
    ssh -t "$host" "source ~/.bashrc; cd $(_rm_q "$rel") &&$cmd"
}

print_on() {
    # needs a printer named $REMOTE_PRINTER configured on the host
    _rm_check print_on "$1" $# 2 || return 1
    local tmp=".print_on.$$.${2##*.}"
    scp "$2" "$1:$tmp" &&
        ssh -t "$1" "lp -d $(_rm_q "$REMOTE_PRINTER") ~/$tmp; sleep 3; rm -f ~/$tmp; echo done !"
}
