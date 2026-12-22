#!/usr/bin/env python3
"""
OneDrive push: local folders  ->  OneDrive (via rclone)

    python push.py                          push every mirrored folder
    python push.py Notebook                 only the Notebook
    python push.py Notebook/Grants DATA/Sally   only these subfolders
    python push.py -n                       dry run (show what would be done)

The mirrored folders are listed in common.py (MIRRORS):
    ~/Documents/Notebook  ->  OneDrive:Notebook   (mode "sync")
    ~/DATA                ->  OneDrive:DATA       (mode "copy")
Each subfolder of a local folder goes to the subfolder of the same name on
OneDrive, without the OneDrive app:
  - one-way (here -> OneDrive); a file that is newer on OneDrive is never
    overwritten (rclone --update); pull.py goes the other way
  - mode "sync": files deleted here are removed from OneDrive, but moved to
    OneDrive:<folder>/.sync-trash/<date_time>/<subfolder>/
    mode "copy": nothing is ever removed from OneDrive
  - files overwritten on OneDrive are also kept in that trash folder
  - hidden folders (.obsidian, .git, ...) and files at the top level of the
    local folder are not synced; git material and system files are skipped
    everywhere
  - folders shared by others (SHARED in common.py, e.g.
    Notebook/Lab-Notebooks/Movitz) are never pushed: pull.py copies them here
"""

import argparse
import datetime
import subprocess

from common import (EXCLUDES, MIRRORS, TRASH, TIMESTAMP_FORMAT,
                    add_common_args, check_rclone, fail, shared_containing,
                    shared_inside, split_target)

SCRIPT = "onedrive push"


def jobs_from_targets(targets):
    """
    [(mirror, local subfolder)] for the targets ('Notebook', 'DATA/Sally', ...),
    or for every non-hidden subfolder of every mirror if there is none.
    """
    if not targets:
        targets = list(MIRRORS)
    jobs = []
    for target in targets:
        mirror, rest = split_target(SCRIPT, target)
        src = MIRRORS[mirror][0]
        if not src.is_dir():
            fail(SCRIPT, f"no folder {src}")
        if rest is None:
            jobs += [(mirror, p) for p in sorted(src.iterdir())
                     if p.is_dir() and not p.name.startswith(".")
                     and shared_containing(p) is None]
        elif shared_containing(src / rest) is not None:
            fail(SCRIPT, f"{src / rest} is a shared folder "
                         f"('{shared_containing(src / rest)}'), it is only pulled")
        elif (src / rest).is_dir():
            jobs.append((mirror, src / rest))
        else:
            fail(SCRIPT, f"no folder {src / rest}")
    return jobs


def push_folder(remote, mirror, folder, stamp, dry_run):
    """Mirror or copy one local folder to OneDrive. Returns True on success."""
    src, mode = MIRRORS[mirror]
    rel = folder.relative_to(src).as_posix()
    root = f"{remote}:{mirror}"
    print(f"\n=== {folder}  ->  {root}/{rel}  ({mode})", flush=True)
    cmd = ["rclone", mode, str(folder), f"{root}/{rel}",
           "--update",
           "--backup-dir", f"{root}/{TRASH}/{stamp}/{rel}",
           "--create-empty-src-dirs",
           "--stats-one-line", "--stats", "0",
           "-v"]
    for pattern in EXCLUDES + shared_inside(folder):
        cmd += ["--exclude", pattern]
    if dry_run:
        cmd.append("--dry-run")
    return subprocess.run(cmd).returncode == 0


def main():
    parser = argparse.ArgumentParser(
        description="Mirror local folders to OneDrive (see MIRRORS in common.py).")
    parser.add_argument("targets", nargs="*",
                        help="what to push: a mirrored folder (Notebook, DATA) or "
                             "one of its subfolders (Notebook/Grants); default: all")
    add_common_args(parser)
    args = parser.parse_args()

    jobs = jobs_from_targets(args.targets)
    check_rclone(SCRIPT, args.remote)
    stamp = datetime.datetime.now().strftime(TIMESTAMP_FORMAT)

    failed = [str(folder) for mirror, folder in jobs
              if not push_folder(args.remote, mirror, folder, stamp, args.dry_run)]

    print()
    if failed:
        fail(SCRIPT, f"failed for {', '.join(failed)}")
    label = "dry run done" if args.dry_run else "done"
    print(f"{SCRIPT}: {label} ({len(jobs)} folder(s))")


if __name__ == "__main__":
    main()
