#!/usr/bin/env python3
"""Makes the tree that the export puts in the public repository, in a folder: the files of the public list (export/classify.py) at their public names (an overlay file in the place of the file
that it replaces), and the files that the export writes from the working copy instead of copying them (CHANGELOG.md, by public_changelog.py).

    export/make_tree.py DEST [--repo DIR] [--allow FILE] [--private FILE] [--git]

DEST must not exist, or be empty. With --git it is also a git repository with every file added (not committed), because the checks of a tree read the index, as `git ls-files` gives it.
Exit status: 0 when the tree is made; 2 when a tracked file is on neither list or on both (export/classify.py names them) or DEST is not empty.
The dry run (export/dry_run.sh) builds this tree and runs its quick tier; the export of a release and the first export make the same files.
"""
import argparse
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_export as X  # noqa: E402
import classify as C  # noqa: E402


def make(repo, dest, allow, private, git=False):
    """Makes the tree in `dest` and returns the number of files. ValueError when a tracked file is on neither list or on both, or `dest` is not empty."""
    files = C.tracked_files(repo)
    none, both = C.classify(files, allow, private)[2:4]
    if none or both:
        raise ValueError("%d files are on neither list or on both (python3 export/classify.py names them)" % (len(none) + len(both)))
    if os.path.isdir(dest) and os.listdir(dest):
        raise ValueError("%s is not empty" % dest)
    names = X.public_names(repo, allow, private)
    for name, tracked in sorted(names.items()):
        target = os.path.join(dest, *name.split("/"))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        source = os.path.join(repo, tracked)
        if tracked in X.DERIVED:
            with open(source, encoding="utf-8", newline="") as fh:
                text = X.DERIVED[tracked](fh.read())
            with open(target, "w", encoding="utf-8", newline="") as out:
                out.write(text)
        else:
            shutil.copy2(source, target)
    if git:
        subprocess.run(["git", "init", "-q", dest], check=True)
        subprocess.run(["git", "-C", dest, "add", "-A"], check=True)
    return len(names)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dest")
    ap.add_argument("--repo", default=os.path.dirname(HERE))
    ap.add_argument("--allow", default=os.path.join(HERE, "allowlist.txt"))
    ap.add_argument("--private", default=os.path.join(HERE, "private.txt"))
    ap.add_argument("--git", action="store_true", help="make the folder a git repository with every file added")
    args = ap.parse_args(argv)
    try:
        count = make(os.path.abspath(args.repo), os.path.abspath(args.dest), C.read_list(args.allow), C.read_list(args.private), args.git)
    except ValueError as error:
        print("make_tree: %s" % error, file=sys.stderr)
        return 2
    print("make_tree: %d files in %s" % (count, args.dest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
