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

Folders that others share with us are kept here as read-only copies (`SHARED` in
`common.py`, see [Shared folders](#shared-folders)):

| shared folder                          | local copy                                 |
|----------------------------------------|--------------------------------------------|
| `Notebook` of Movitz Lenninger         | `~/Documents/Notebook/Lab-Notebooks/Movitz` |
| `Lab-Notebook` of Laura Gonzalez       | `~/Documents/Notebook/Lab-Notebooks/Sofia`  |
| `Lab-Notebook` of Pan Zhang            | `~/Documents/Notebook/Lab-Notebooks/Sally`  |

| script      | what it does                                                        |
|-------------|---------------------------------------------------------------------|
| `push.py`   | push the local folders to OneDrive                                  |
| `pull.py`   | pull OneDrive folders here (e.g. folders added by others)           |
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

## Push

```
python utils/onedrive/push.py -n                          # dry run (show what would be done)
python utils/onedrive/push.py                             # push every mirrored folder
python utils/onedrive/push.py Notebook                    # only the Notebook
python utils/onedrive/push.py Notebook/Grants DATA/Sally  # only these subfolders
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

## Pull

```
python utils/onedrive/pull.py -n                             # dry run (show what would be done)
python utils/onedrive/pull.py                                # update the subfolders present here
python utils/onedrive/pull.py DATA/physion_Demo-Datasets     # this folder, all it has on OneDrive
python utils/onedrive/pull.py Notebook                       # every subfolder of the Notebook
```

- no target: each subfolder that exists here (`~/DATA/Sally`) gets what is new or changed
  inside it on OneDrive; subfolders that exist only on OneDrive are not downloaded
  (`DATA` is only partly present on each machine): name them to get them
- one-way (OneDrive -> here): a file that is newer here is never overwritten
- nothing is ever deleted here, whatever the mode; files overwritten here are kept in
  `<local folder>/.sync-trash/<date_time>/` (e.g. `~/DATA/.sync-trash/`)
- not pulled: hidden folders at the top level of the OneDrive folder (`.sync-trash`, ...);
  git material and system files are skipped everywhere

## Shared folders

```
python utils/onedrive/pull.py shared          # all the shared folders (also done by pull.py with no target)
python utils/onedrive/pull.py shared/Movitz   # only this one
```

- the local copy is made identical to the shared folder: files changed or removed
  there are changed or removed here too; the old versions are kept in the trash
  folder of the mirror holding the copy (`~/Documents/Notebook/.sync-trash/<date_time>/Lab-Notebooks/Movitz`)
- not pulled: the hidden folders at its top level (the owner's `.obsidian`
  settings, which would make a vault inside the vault)
- never pushed: `push.py` skips it, even inside `Notebook`

Adding one: rclone cannot list "Shared with me", so get the id of the owner's
drive from Microsoft Graph, with the rclone token (`<owner>`: their ICM email,
`<folder>`: the shared folder's path in their OneDrive):
```
rclone about onedrive: > /dev/null    # refreshes the token
TOK=$(rclone config dump | python3 -c 'import json,sys; print(json.loads(json.load(sys.stdin)["onedrive"]["token"])["access_token"])')
curl -s -H "Authorization: Bearer $TOK" \
  "https://graph.microsoft.com/v1.0/users/<owner>/drive/root:/<folder>?select=parentReference" | python3 -m json.tool
```
then add a line to `SHARED` with its `driveId`, the folder and the local copy.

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
- only acts on OneDrive: also delete the local folder, or the next `push.py` uploads it again
- a whole mirrored folder (`Notebook`, `DATA`) cannot be deleted

All scripts accept `--remote <rclone remote>` (default `onedrive`, set in `common.py`).
