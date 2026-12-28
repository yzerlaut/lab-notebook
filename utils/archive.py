# /// script
# requires-python = ">=3.10"
# dependencies = ["gitpython"]
# ///
"""
usage (from anywhere in the repo):
    uv run utils/archive.py your-script.py
"""
import datetime, pathlib
import os, shutil, argparse
import git # pip install gitpython

# repo root = parent of utils/ ; archives always land in <root>/_archives
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVE = os.path.join(ROOT, '_archives')

IGNORE = shutil.ignore_patterns('__pycache__', '*.pyc',
                                '.ipynb_checkpoints', '.DS_Store')

# only code gets committed/pushed: data and figures stay local (in _archives/)
CODE_EXTENSIONS = {'.py', '.sh', '.bash', '.zsh',
                   '.m', '.jl', '.r', '.c', '.cpp', '.h',
                   '.js', '.ts',
                   '.toml', '.yaml', '.yml', '.cfg'}

def is_code(path):
    return os.path.splitext(path)[1].lower() in CODE_EXTENSIONS

def get_archive_folder_and_timestamp():

    timestamp = \
        datetime.datetime.now().strftime("%d-")+\
        datetime.datetime.now().strftime("%A-")+\
        datetime.datetime.now().strftime("%H.%M.%S")

    folder = os.path.join(ARCHIVE,
                          datetime.datetime.now().strftime("%Y"),
                          datetime.datetime.now().strftime("%m-%B"))

    pathlib.Path(folder).mkdir(parents=True, exist_ok=True)

    return folder, timestamp


def commit_and_push(paths, message):

    paths = [p for p in paths if is_code(p)]
    if len(paths)==0:
        print('  [--] no code file to commit: kept local only')
        return

    # commit *only* the archived paths: anything else already staged
    # stays staged (index.commit would sweep the whole index in)
    repo.git.add('--', *paths)
    repo.git.commit('-m', message, '--only', '--', *paths)
    try:
        repo.remotes.origin.push()
        print('  [ok] successfully pushed')
    except BaseException as be:
        print('  [xx] not pushed ...')


def archive_file(args, test=False):

    folder, timestamp = get_archive_folder_and_timestamp()
    
    filename = '%s-%s' %(timestamp,
                         os.path.basename(args.filename))

    if not test:
        shutil.copy(args.filename,
                    os.path.join(folder, filename))

    print("""
        archiving '%s' as:
            %s 
          """ % (args.filename,
                 os.path.join(folder, filename)))

    if not test:
        commit_and_push([os.path.join(folder, filename)],
                        'add '+filename)


def archive_folder(args, test=False):
    """
    archive a whole folder of scripts as a single timestamped folder:
        _archives/YYYY/MM-Month/DD-Day-HH.MM.SS-folder-name/
    """

    folder, timestamp = get_archive_folder_and_timestamp()

    foldername = '%s-%s' %(timestamp,
                           os.path.basename(args.filename))
    target = os.path.join(folder, foldername)

    if not test:
        shutil.copytree(args.filename, target, ignore=IGNORE)

    print("""
        archiving the folder '%s' as:
            %s/ 
          """ % (args.filename, target))

    if not test:
        files = [os.path.join(root, f)\
                    for root, _, fs in os.walk(target) for f in fs]
        for f in sorted(files):
            print('            %s %s' % ('+' if is_code(f) else '-',
                                         os.path.relpath(f, target)))
        print('          (+ : committed and pushed, - : kept local only)')
        commit_and_push(files, 'add '+foldername)


def unarchive_file(args, test=False):

    filename =  os.path.basename(args.filename).split('.')[-2][3:]+\
            '.'+os.path.basename(args.filename).split('.')[-1]

    print("""
        bringing back the archive: '%s' 
            as:   ./%s 
          """ % (args.filename,
                 filename))

    if not test:
        shutil.copy(args.filename,
                    os.path.join('.', filename))

def unarchive_folder(args, test=False):

    # strip the "DD-Day-HH.MM.SS-" timestamp
    foldername = os.path.basename(args.filename).split('.', 2)[-1][3:]

    print("""
        bringing back the archived folder: '%s' 
            as:   ./%s/
          """ % (args.filename,
                 foldername))

    if not test:
        shutil.copytree(args.filename,
                        os.path.join('.', foldername),
                        ignore=IGNORE,
                        dirs_exist_ok=True)


def find_archives(pattern):
    """
    archived entries (files or folders) whose name contains `pattern`,
    i.e. the items of: _archives/YYYY/MM-Month/*  (oldest first)
    """
    matches = []
    for year in sorted(os.listdir(ARCHIVE)):
        ydir = os.path.join(ARCHIVE, year)
        if not os.path.isdir(ydir):
            continue
        for month in sorted(os.listdir(ydir)):
            mdir = os.path.join(ydir, month)
            if not os.path.isdir(mdir):
                continue
            for entry in sorted(os.listdir(mdir)):
                if pattern.lower() in entry.lower() and entry!='.DS_Store':
                    matches.append(os.path.join(mdir, entry))
    return matches


def search_and_unarchive(args):

    matches = find_archives(args.filename)

    if len(matches)==0:
        print("\n  [xx] no archive matching '%s'\n" % args.filename)
        return

    print("\n  archives matching '%s':\n" % args.filename)
    for i, m in enumerate(matches):
        print('    [%i] %s%s' % (i+1, os.path.relpath(m, ARCHIVE),
                                 '/' if os.path.isdir(m) else ''))

    try:
        choice = input('\n  which one to restore? [1-%i, Enter to cancel]: '\
                            % len(matches)).strip()
    except (KeyboardInterrupt, EOFError):
        print()
        return
    if choice=='':
        return
    if not choice.isdigit() or not (1<=int(choice)<=len(matches)):
        print("  [xx] invalid choice: '%s'" % choice)
        return

    args.filename = matches[int(choice)-1]
    if os.path.isdir(args.filename):
        unarchive_folder(args, test=args.debug)
    else:
        unarchive_file(args, test=args.debug)


def is_in_archive(path):
    archive = os.path.abspath(ARCHIVE)
    return os.path.commonpath([os.path.abspath(path), archive])==archive

if __name__=='__main__':

    repo = git.Repo(ROOT)

    parser=argparse.ArgumentParser(description="""

        archive a given script (or folder of scripts) in the lab notebook

        uv run utils/archive.py your-script.py
        uv run utils/archive.py your-folder-of-scripts/

        uv run utils/archive.py some-string
            -> lists the archives whose name contains "some-string"
               and asks which one to restore (in the current folder)

                                   """,
            formatter_class=argparse.RawTextHelpFormatter)

    parser.add_argument("filename")
    parser.add_argument('-d', "--debug", 
                        action="store_true")

    args = parser.parse_args()
    args.filename = os.path.normpath(args.filename) # drop trailing "/"
      
    if os.path.isdir(args.filename):

        if is_in_archive(args.filename):
            unarchive_folder(args, test=args.debug)
        else:
            archive_folder(args, test=args.debug)

    elif os.path.isfile(args.filename):

        if len(args.filename.split('.'))>=4:
            unarchive_file(args, test=args.debug)
        else:
            archive_file(args, test=args.debug)

    else:
        # not an existing path: search the archives for that string
        search_and_unarchive(args)


