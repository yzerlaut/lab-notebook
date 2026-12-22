"""
Shared settings and helpers for the OneDrive scripts (push.py, pull.py, delete.py).

All the scripts go through rclone (https://rclone.org/install/) with a
OneDrive remote, set up once with `rclone config` (see README.md).
"""

import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

REMOTE = "onedrive"                  # rclone remote name

# The local folders mirrored on OneDrive:
#   folder at the root of the OneDrive -> (local folder, mode)
# mode "sync": exact mirror, files deleted here are removed from OneDrive
#              (moved to the trash folder)
# mode "copy": upload new and changed files, never remove anything on
#              OneDrive (for folders only partly present here)
MIRRORS = {
    "Notebook": (Path.home() / "Documents" / "Notebook", "sync"),
    "DATA": (Path.home() / "DATA", "copy"),
}

# Folders shared with us by others, kept here as read-only copies (pull.py
# only, push.py never uploads them, even when they are inside a mirror):
#   name -> (drive id of the owner's OneDrive, folder in that drive, local folder)
# Finding the drive id of a new one: see README.md (Shared folders).
SHARED = {
    "Movitz": ("b!M79XiA7iaUKIVlhLyqcgdf6rnj9Y6hFIsb8FBBCabjRmmN3B_6sHSqIqg-p2E_Sg",
               "Notebook",
               Path.home() / "Documents" / "Notebook" / "Lab-Notebooks" / "Movitz"),
    "Sofia": ("b!KhMa_fdgqkmRJ10wOs78ZW0dq9S6DcZPos1DNWVUgspcPMLx5LJiS7dYMefn00bb",
              "Lab-Notebook",
              Path.home() / "Documents" / "Notebook" / "Lab-Notebooks" / "Sofia"),
    "Sally": ("b!g-jNWqcxVE-J5dGfUadQS1VDex7qcyhNvWNlCpZc7vz6CWeuau_uR5bDx5gMCTi0",
              "Lab-Notebook",
              Path.home() / "Documents" / "Notebook" / "Lab-Notebooks" / "Sally"),
}

# also skipped in shared folders: their hidden top-level folders (the
# owner's .obsidian settings, which would make a vault inside our vault)
SHARED_EXCLUDES = ["/.*/**"]

# skipped in both directions (git material, system files)
EXCLUDES = [
    ".git/**", ".gitignore", ".gitmodules", ".github/**",
    ".DS_Store", "._*", "Thumbs.db", "desktop.ini",
    "__pycache__/**", ".ipynb_checkpoints/**", "~$*",
]

TRASH = ".sync-trash"                # in each mirror, for removed files and folders

TIMESTAMP_FORMAT = "%Y-%m-%d_%H-%M-%S"


def fail(script, message):
    sys.exit(f"{script}: {message}")


def check_rclone(script, remote):
    """Exit with a hint if rclone or the remote is missing."""
    if shutil.which("rclone") is None:
        fail(script, "rclone not found, see https://rclone.org/install/")
    remotes = subprocess.run(["rclone", "listremotes"], capture_output=True,
                             text=True).stdout.split()
    if f"{remote}:" not in remotes:
        fail(script, f"no rclone remote named '{remote}' "
                     f"(found: {' '.join(remotes) or 'none'}), run: rclone config")


def shared_remote(remote, name):
    """rclone path of a shared folder (the remote, pointed at the owner's drive)."""
    drive_id, folder, _ = SHARED[name]
    return f'{remote},drive_id="{drive_id}":{folder}'


def shared_inside(folder):
    """rclone --exclude patterns for the shared local folders inside `folder`."""
    patterns = []
    for _, _, local in SHARED.values():
        if local.is_relative_to(folder) and local != folder:
            patterns.append(f"/{local.relative_to(folder).as_posix()}/**")
    return patterns


def shared_containing(folder):
    """Name of the shared folder that contains (or is) `folder`, else None."""
    for name, (_, _, local) in SHARED.items():
        if folder.is_relative_to(local):
            return name
    return None


def clean_relpath(path):
    """
    Normalise a relative path ('a/./b/' -> 'a/b').
    Returns None for an empty path or one that goes up ('..') past its start.
    """
    parts = []
    for part in PurePosixPath(path.replace("\\", "/")).parts:
        if part in ("", ".", "/"):
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
            continue
        parts.append(part)
    return "/".join(parts) or None


def split_target(script, target):
    """'Notebook/Grants/x' -> ('Notebook', 'Grants/x'); 'DATA' -> ('DATA', None)."""
    rel = clean_relpath(target)
    if rel is None:
        fail(script, f"invalid path '{target}'")
    mirror, _, rest = rel.partition("/")
    if mirror not in MIRRORS:
        fail(script, f"'{target}' does not start with a mirrored folder "
                     f"({', '.join(MIRRORS)})")
    return mirror, rest or None


def add_common_args(parser):
    parser.add_argument("-n", "--dry-run", action="store_true",
                        help="show what would be done")
    parser.add_argument("--remote", default=REMOTE,
                        help=f"rclone remote name (default: {REMOTE})")
