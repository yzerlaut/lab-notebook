# ---------------------------------------------------------------------------
# screen sessions and sshfs mounts on another computer
#
# <host> is an ssh alias from ~/.ssh/config (or user@host).
#
#   create_screen_on  <host> <name>   new screen session named <name>, started
#                                     in the current folder (relative to ~)
#   list_screen_on    <host>          list the screen sessions of the host
#   connect_screen_on <host> <name>   re-attach to the session <name>
#   mount_on          <host> [<remote path>] [<mount point>]
#                                     sshfs mount of <remote path> (default: /)
#                                     on <mount point> (default: ~/mnt/<host>)
#   unmount_on        <host> [<mount point>]
#
# Works in bash and zsh.
# ---------------------------------------------------------------------------

# current folder relative to ~ (fails if outside ~)
_rs_rel() {
    case "$PWD" in
        "$HOME")   printf '.\n' ;;
        "$HOME"/*) printf '%s\n' "${PWD#"$HOME"/}" ;;
        *) echo "$PWD is not inside your home folder ($HOME)" >&2; return 1 ;;
    esac
}

# quote a string for the remote shell
_rs_q() { printf "'%s'" "$(printf '%s' "$1" | sed "s/'/'\\\\''/g")"; }

create_screen_on() {
    [ -n "$2" ] || { echo "usage: create_screen_on <host> <name>" >&2; return 1; }
    local rel; rel=$(_rs_rel) || return 1
    ssh -t "$1" "source ~/.bashrc; cd $(_rs_q "$rel") && screen -S $(_rs_q "$2")"
}

list_screen_on() {
    [ -n "$1" ] || { echo "usage: list_screen_on <host>" >&2; return 1; }
    ssh -t "$1" "screen -ls"
}

connect_screen_on() {
    [ -n "$2" ] || { echo "usage: connect_screen_on <host> <name>" >&2; return 1; }
    ssh -t "$1" "screen -r $(_rs_q "$2")"
}

mount_on() {
    [ -n "$1" ] || { echo "usage: mount_on <host> [<remote path>] [<mount point>]" >&2; return 1; }
    local dir="${3:-$HOME/mnt/$1}"
    mkdir -p "$dir" &&
        sshfs -o default_permissions "$1:${2:-/}" "$dir" &&
        echo "$1:${2:-/} mounted on $dir"
}

unmount_on() {
    [ -n "$1" ] || { echo "usage: unmount_on <host> [<mount point>]" >&2; return 1; }
    local dir="${2:-$HOME/mnt/$1}"
    case "$OSTYPE" in
        darwin*) umount "$dir" ;;
        *)       fusermount -u "$dir" ;;
    esac
}
