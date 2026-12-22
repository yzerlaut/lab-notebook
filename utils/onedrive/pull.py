#!/usr/bin/env python3
"""
OneDrive pull: OneDrive  ->  local folders (via rclone)

    python pull.py                               update the subfolders present here
    python pull.py DATA/physion_Demo-Datasets    this folder, with all it has on OneDrive
    python pull.py Notebook                      every subfolder of the Notebook
    python pull.py -n                            dry run (show what would be done)

The mirrored folders are listed in common.py (MIRRORS), as for push.py:
    OneDrive:Notebook  ->  ~/Documents/Notebook
    OneDrive:DATA      ->  ~/DATA
What is pulled:
  - no target: each subfolder that exists here (e.g. ~/DATA/Sally), with
    everything new or changed inside it on OneDrive; subfolders that exist
    only on OneDrive are not downloaded (DATA is only partly present on each
    machine)
  - a mirrored folder (Notebook, DATA): all its subfolders on OneDrive
  - a subfolder (DATA/physion_Demo-Datasets): that folder, created here if
    needed
How:
  - one-way (OneDrive -> here); a file that is newer here is never
    overwritten (rclone --update); push.py goes the other way
  - nothing is ever deleted here (rclone copy, whatever the mirror's mode)
  - files overwritten here are kept in <local folder>/.sync-trash/<date_time>/
  - hidden folders (.sync-trash, ...) at the top level of the OneDrive folder
    are not pulled; git material and system files are skipped everywhere
Shared folders (SHARED in common.py, folders others share with us):
    python pull.py shared            all of them (also pulled with no target)
    python pull.py shared/Movitz     only this one
  - the local copy is made identical to the shared folder (rclone sync):
    files changed or removed there are changed or removed here too, the old
    versions are kept in the trash folder of the mirror holding the copy
    (e.g. ~/Documents/Notebook/.sync-trash/<date_time>/Lab-Notebooks/Movitz)
  - its hidden top-level folders (.obsidian, ...) are not pulled
  - push.py never uploads it
"""

import argparse
import datetime
import subprocess

from common import (EXCLUDES, MIRRORS, SHARED, SHARED_EXCLUDES, TRASH,
                    TIMESTAMP_FORMAT, add_common_args, check_rclone, fail,
                    shared_inside, shared_remote, split_target)

SCRIPT = "onedrive pull"


def remote_subfolders(remote, mirror):
    """Non-hidden subfolders of OneDrive:<mirror>."""
    res = subprocess.run(["rclone", "lsf", "--dirs-only", f"{remote}:{mirror}"],
                         capture_output=True, text=True)
    if res.returncode != 0:
        fail(SCRIPT, f"cannot list {remote}:{mirror}\n{res.stderr.strip()}")
    names = [line.rstrip("/") for line in res.stdout.splitlines()]
    return sorted(n for n in names if n and not n.startswith("."))


def remote_is_dir(remote, path):
    res = subprocess.run(["rclone", "lsjson", "--stat", f"{remote}:{path}"],
                         capture_output=True, text=True)
    return res.returncode == 0 and '"IsDir":true' in res.stdout.replace(" ", "")


def jobs_from_targets(remote, targets):
    """
    [(mirror, relative path)] and [shared folder names] for the targets
    (see the docstring).
    """
    jobs, shared = [], []
    if not targets:
        for mirror, (src, _) in MIRRORS.items():
            if src.is_dir():
                jobs += [(mirror, p.name) for p in sorted(src.iterdir())
                         if p.is_dir() and not p.name.startswith(".")]
        return jobs, list(SHARED)
    for target in targets:
        head, _, name = target.strip("/").partition("/")
        if head == "shared":
            if name and name not in SHARED:
                fail(SCRIPT, f"no shared folder '{name}' "
                             f"(known: {', '.join(SHARED) or 'none'})")
            shared += [name] if name else list(SHARED)
            continue
        mirror, rest = split_target(SCRIPT, target)
        if rest is None:
            jobs += [(mirror, name) for name in remote_subfolders(remote, mirror)]
        elif rest.split("/")[0].startswith("."):
            fail(SCRIPT, f"'{target}' is a hidden folder")
        elif remote_is_dir(remote, f"{mirror}/{rest}"):
            jobs.append((mirror, rest))
        else:
            fail(SCRIPT, f"no folder {remote}:{mirror}/{rest}")
    return jobs, shared


def pull_folder(remote, mirror, rel, stamp, dry_run):
    """Copy one OneDrive folder here. Returns True on success."""
    local = MIRRORS[mirror][0]
    print(f"\n=== {remote}:{mirror}/{rel}  ->  {local / rel}", flush=True)
    cmd = ["rclone", "copy", f"{remote}:{mirror}/{rel}", str(local / rel),
           "--update",
           "--backup-dir", str(local / TRASH / stamp / rel),
           "--create-empty-src-dirs",
           "--stats-one-line", "--stats", "0",
           "-v"]
    for pattern in EXCLUDES + shared_inside(local / rel):
        cmd += ["--exclude", pattern]
    if dry_run:
        cmd.append("--dry-run")
    return subprocess.run(cmd).returncode == 0


def trash_for(local, stamp):
    """Where to keep the files a shared pull replaces or removes in `local`."""
    for mirror_local, _ in MIRRORS.values():
        if local.is_relative_to(mirror_local):
            return mirror_local / TRASH / stamp / local.relative_to(mirror_local)
    return local.parent / TRASH / stamp / local.name


def pull_shared(remote, name, stamp, dry_run):
    """Make the local copy of a shared folder identical to it. True on success."""
    src, local = shared_remote(remote, name), SHARED[name][2]
    print(f"\n=== shared '{name}': {src}  ->  {local}", flush=True)
    cmd = ["rclone", "sync", src, str(local),
           "--backup-dir", str(trash_for(local, stamp)),
           "--create-empty-src-dirs",
           "--stats-one-line", "--stats", "0",
           "-v"]
    for pattern in EXCLUDES + SHARED_EXCLUDES:
        cmd += ["--exclude", pattern]
    if dry_run:
        cmd.append("--dry-run")
    return subprocess.run(cmd).returncode == 0


def main():
    parser = argparse.ArgumentParser(
        description="Copy OneDrive folders here (see MIRRORS in common.py).")
    parser.add_argument("targets", nargs="*",
                        help="what to pull: a mirrored folder (Notebook, DATA), "
                             "one of its subfolders (DATA/Sally), 'shared' or "
                             "'shared/<name>' (SHARED in common.py); default: "
                             "the subfolders present here and the shared folders")
    add_common_args(parser)
    args = parser.parse_args()

    check_rclone(SCRIPT, args.remote)
    jobs, shared = jobs_from_targets(args.remote, args.targets)
    stamp = datetime.datetime.now().strftime(TIMESTAMP_FORMAT)

    failed = [f"{mirror}/{rel}" for mirror, rel in jobs
              if not pull_folder(args.remote, mirror, rel, stamp, args.dry_run)]
    failed += [f"shared/{name}" for name in shared
               if not pull_shared(args.remote, name, stamp, args.dry_run)]

    print()
    if failed:
        fail(SCRIPT, f"failed for {', '.join(failed)}")
    label = "dry run done" if args.dry_run else "done"
    print(f"{SCRIPT}: {label} ({len(jobs) + len(shared)} folder(s))")


if __name__ == "__main__":
    main()
