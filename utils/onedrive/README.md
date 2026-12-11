# OneDrive scripts

Scripts to mirror local folders on OneDrive without the OneDrive app
(they use [rclone](https://rclone.org)):

| local folder           | OneDrive folder | mode   |
|------------------------|-----------------|--------|
| `~/Documents/Notebook` | `Notebook`      | `sync` |
| `~/DATA`               | `DATA`          | `copy` |

- `sync`: exact mirror, files deleted here are removed from OneDrive (moved to a trash folder)
- `copy`: uploads new and changed files, never removes anything on OneDrive
  (for `DATA`, which is only partly present on each machine)

The table is `MIRRORS` in `common.py`: add a line there to mirror another folder.

| script      | what it does                                                        |
|-------------|---------------------------------------------------------------------|
| `sync.py`   | push the local folders to OneDrive                                  |
| `delete.py` | delete folder(s) on OneDrive (to a trash folder by default)         |
| `common.py` | shared settings (mirrored folders, rclone remote) and helpers       |

Setup (once per machine):
```
brew install rclone        # or: sudo apt install rclone / winget install Rclone.Rclone
rclone config
```
Answers to the `rclone config` prompts (wording varies a little between versions):

1. `n` (new remote), name: `onedrive` (the name the scripts expect)
2. storage: `onedrive` (Microsoft OneDrive)
3. `client_id`, `client_secret`: leave empty (Enter)
4. region: `global`
5. edit advanced config: `n`
6. use web browser to authenticate: `y`, then log in with the ICM account in the browser
7. config type: `onedrive` (OneDrive Personal or Business); it finds the drive on
   `instituteicm-my.sharepoint.com`, confirm with `y`
8. keep this remote: `y`, then `q` to quit

If the login asks for admin approval, the institution blocks rclone for this
account: ask IT to allow it.

Check the connection:
```
rclone lsd onedrive:       # lists the folders at the root of the OneDrive
```

## Sync

```
python utils/onedrive/sync.py -n                          # dry run (show what would be done)
python utils/onedrive/sync.py                             # sync every mirrored folder
python utils/onedrive/sync.py Notebook                    # only the Notebook
python utils/onedrive/sync.py Notebook/Grants DATA/Sally  # only these subfolders
```

- each subfolder of a local folder goes to the subfolder of the same name on OneDrive
  (`~/DATA/Sally` -> `DATA/Sally`)
- one-way (here -> OneDrive): a file that is newer on OneDrive is never overwritten
- `sync` mode: files deleted here are removed from OneDrive, but moved to
  `<folder>/.sync-trash/<date_time>/<subfolder>/` on OneDrive (e.g. `Notebook/.sync-trash/`);
  files overwritten on OneDrive are kept there too (in both modes)
- `copy` mode: nothing is ever removed from OneDrive, so a subfolder that exists only on
  OneDrive (or is empty here) is left as it is
- not synced: hidden folders (`.obsidian`, `.git`, ...) and files at the top level of
  the local folder; git material and system files (`.DS_Store`, ...) are skipped everywhere

## Delete

Paths start with the OneDrive folder (`Notebook`, `DATA`):
```
python utils/onedrive/delete.py Notebook/Projects/old-analysis -n   # dry run
python utils/onedrive/delete.py Notebook/Projects/old-analysis      # move to the trash folder
python utils/onedrive/delete.py Notebook/Talks/2024 DATA/Sofia -y   # several, no confirmation
python utils/onedrive/delete.py Notebook/.sync-trash --permanent    # empty a trash folder
```

- shows the size of each folder and asks for confirmation first (`-y` to skip)
- by default the folder is moved to `<folder>/.sync-trash/<date_time>/<path>/`;
  with `--permanent` it is purged (it then only remains in the OneDrive recycle bin)
- only acts on OneDrive: also delete the local folder, or the next `sync.py` uploads it again
- a whole mirrored folder (`Notebook`, `DATA`) cannot be deleted

Both scripts accept `--remote <rclone remote>` (default `onedrive`, set in `common.py`).
