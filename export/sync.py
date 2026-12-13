#!/usr/bin/env python3
"""The export of a release: one commit on top of the public repository's main, which makes the public tree what this release's tree is. It never pushes: it prints the commands.

    export/sync.py --release vX.Y.Z [--public-repo PATH_OR_URL] [--dry-run]

Run it from a clean checkout of the release commit (the file VERSION must say X.Y.Z, and a tag vX.Y.Z of this repository, if there is one, must be on this commit). What it does:
  1. the tree of the release, in a folder: export/make_tree.py (the public files at their public names, the overlay in place, the public changelog), judged by export/check_export.py --tree
     (the paths, the words except the kept list, the secret-looking strings, the links); a finding stops it before the public repository is touched (exit 1)
  2. the public repository: --public-repo is a clone of it that the commit is made in (the branch sync/vX.Y.Z, started at origin/main after a fetch when the clone has an origin, else at main; the clone
     must have no changes and a branch checked out, not a detached HEAD), or a URL, or nothing (export/public_remote.txt): then a new clone in a new folder. A full replacement: every tracked file goes and the files of the tree come, so that a
     deletion or a rename needs no diff to apply, and a stray change made in the public repository is overwritten
  3. one commit: the subject `vX.Y.Z - <the title of the release's entry in the public changelog>`, the body is that entry as the public changelog has it (what a player sees, the rules, the fixes: nothing
     for operators, no commit range), and the trailer `Export-Of: <the commit of this repository>`. The author is the clone's (else this checkout's) user.name and user.email. The text of the message
     is held to the scan of words as well (it has no kept list)
  --dry-run  does all of it in a throwaway clone, prints the message and the diff's stat and leaves nothing behind (a dirty checkout is allowed then, and a missing identity is made up)
After a real run the last lines say what to run: the push of the branch, then (not done here) the pull request into main, the merge with a merge commit when the public checks are green, the tag vX.Y.Z and the release page.
Exit status: 0 when the commit is made (or the dry run is done, or there is nothing to export), 1 when a check refuses, 2 for a usage error or a step that failed.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import check_export as X  # noqa: E402
import classify as C  # noqa: E402
import make_tree as M  # noqa: E402

RELEASE = re.compile(r'^v(\d+\.\d+\.\d+)$')
HEADING = r'^## v%s - (\d{4}-\d{2}-\d{2}) - (.+)$'


class Stop(Exception):
    """A step that cannot go on: .code is the exit status (1: a check refused, 2: anything else)."""

    def __init__(self, text, code=2):
        super().__init__(text)
        self.code = code


def git(where, *args, check=True, env=None):
    """The output of `git -C where args` (text, no trailing newline); Stop when it fails and `check`."""
    done = subprocess.run(['git', '-C', where] + list(args), capture_output=True, text=True, env=env)
    if check and done.returncode != 0:
        raise Stop('git %s failed in %s: %s' % (' '.join(args), where, (done.stderr or done.stdout).strip()))
    return done.stdout.rstrip('\n') if check else done


def public_remote():
    with open(os.path.join(HERE, 'public_remote.txt'), encoding='utf-8') as fh:
        return fh.read().strip()


def entry_of(changelog, version):
    """(title, body) of the release's entry of a changelog text: the title of its heading, and the lines under it up to the next heading (no blank line at either end). Stop when there is no such entry."""
    lines = changelog.split('\n')
    for i, line in enumerate(lines):
        m = re.match(HEADING % re.escape(version), line)
        if m:
            end = next((j for j in range(i + 1, len(lines)) if lines[j].startswith('## ')), len(lines))
            return m.group(2).strip(), '\n'.join(lines[i + 1:end]).strip('\n')
    raise Stop('the public changelog has no entry for v%s (a release that has only lines for operators is left out of it, so it needs a line for players)' % version, 1)


def message_of(changelog, version, commit):
    title, body = entry_of(changelog, version)
    return 'v%s - %s\n\n%s\n\nExport-Of: %s\n' % (version, title, body, commit)


def identity(public, repo, dry_run):
    """(name, email) of the author: the public clone's configuration, else this checkout's, else (a dry run only) a made-up one."""
    for where in (public, repo):
        name, email = git(where, 'config', 'user.name', check=False).stdout.strip(), git(where, 'config', 'user.email', check=False).stdout.strip()
        if name and email:
            return name, email
    if dry_run:
        return 'Ants export (dry run)', 'export-dry-run@invalid'
    raise Stop('set user.name and user.email (in the public clone or in this checkout): the commit has an author')


def prepare_clone(args, scratch):
    """(the public clone, whether it was just cloned) per --public-repo and --dry-run."""
    source = args.public_repo or public_remote()
    if args.public_repo and not args.dry_run and os.path.isdir(source):
        where = os.path.abspath(source)
        if git(where, 'rev-parse', '--is-inside-work-tree', check=False).stdout.strip() != 'true':
            raise Stop('%s is not a git working clone of the public repository' % where)
        if git(where, 'status', '--porcelain', '--untracked-files=no'):
            raise Stop('%s has changes that are not committed: the commit is made in a clone with none' % where)
        if git(where, 'symbolic-ref', '-q', 'HEAD', check=False).returncode != 0:
            raise Stop('%s is on a detached HEAD, so there is no branch to go back to afterwards: check out main (or the branch it was on) first' % where)
        return where, False
    where = tempfile.mkdtemp(prefix='ants-sync-public-', dir=scratch if args.dry_run else None)
    done = subprocess.run(['git', 'clone', '-q', '--no-local', '--branch', 'main', '--single-branch', source, os.path.join(where, 'public')], capture_output=True, text=True)
    if done.returncode != 0:
        raise Stop('cannot clone %s (branch main): %s' % (source, done.stderr.strip()))
    return os.path.join(where, 'public'), True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--release', required=True, help='vX.Y.Z: the release, which must be the file VERSION of this checkout')
    ap.add_argument('--public-repo', help='a clone of the public repository (a folder) or its address; default: export/public_remote.txt, cloned into a new folder')
    ap.add_argument('--dry-run', action='store_true', help='do it in a throwaway clone, print the message and the diff stat, leave nothing')
    args = ap.parse_args(argv)
    scratch = tempfile.mkdtemp(prefix='ants-sync-')
    try:
        return sync(args, scratch)
    except Stop as stop:
        print('sync: %s' % stop, file=sys.stderr)
        return stop.code
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def sync(args, scratch):
    match = RELEASE.match(args.release)
    if not match:
        raise Stop('--release is vX.Y.Z (three numbers), not %r' % args.release)
    version = match.group(1)
    repo = os.path.dirname(HERE)
    head = git(repo, 'rev-parse', 'HEAD')
    if not args.dry_run and git(repo, 'status', '--porcelain', '--untracked-files=no'):
        raise Stop('this checkout has changes that are not committed: the release is the commit that is checked out, as it is')
    with open(os.path.join(repo, 'VERSION'), encoding='utf-8') as fh:
        if fh.read().strip() != version:
            raise Stop('the file VERSION of this checkout is not %s: check out the release first' % version)
    tag = git(repo, 'rev-parse', '-q', '--verify', 'refs/tags/%s^{commit}' % args.release, check=False).stdout.strip()
    if not args.dry_run and tag and tag != head:
        raise Stop('the tag %s of this repository is on %s, not on the checked out commit %s' % (args.release, tag[:12], head[:12]))

    allow, private = C.read_list(os.path.join(HERE, 'allowlist.txt')), C.read_list(os.path.join(HERE, 'private.txt'))
    try:
        kept = X.read_kept(X.KEPT_FILE)
        tree = os.path.join(scratch, 'tree')
        count = M.make(repo, tree, allow, private)
    except ValueError as error:
        raise Stop(str(error))
    use = X.KeptUse()
    findings = X.check_tree(tree, repo, allow, private, kept, use)
    text = None
    if not findings:
        with open(os.path.join(tree, 'CHANGELOG.md'), encoding='utf-8', newline='') as fh:
            text = message_of(fh.read(), version, head)
        findings += [X.Finding('message', 'the commit message', problem) for problem in X.message_problems(text)]
    if findings:
        for f in sorted(findings, key=lambda f: (f.kind, f.path))[:100]:
            print('%-15s %s: %s' % (f.kind, f.path, f.detail), file=sys.stderr)
        raise Stop('the tree of %s has %d finding(s): nothing was made. The causes are in this repository: fix them there and export again.' % (args.release, len(findings)), 1)
    print('==> %s: %d files, no finding (%d note(s) on the kept list: a line that nothing needs, or a count that is higher than any file holds)' % (args.release, count, len(X.kept_notes(kept, use))))

    public, fresh = prepare_clone(args, scratch)
    name, email = identity(public, repo, args.dry_run)
    has_origin = git(public, 'remote', check=False).stdout.split().count('origin') > 0
    if has_origin and not fresh:
        git(public, 'fetch', '-q', 'origin', 'main')
    base = 'origin/main' if has_origin else 'main'
    if git(public, 'rev-parse', '-q', '--verify', base + '^{commit}', check=False).returncode != 0:
        raise Stop('the public clone has no %s: the first export makes the first commit (export/first_export.sh)' % base)
    branch = 'sync/' + args.release
    previous = git(public, 'rev-parse', '--abbrev-ref', 'HEAD')
    git(public, 'checkout', '-q', '-B', branch, base)
    git(public, 'rm', '-r', '-q', '--ignore-unmatch', '.')
    shutil.copytree(tree, public, dirs_exist_ok=True)
    added = subprocess.run(['git', '-C', public, 'add', '-f', '--pathspec-from-file=-', '--pathspec-file-nul'], input='\0'.join(X.tree_files(tree)).encode('utf-8'), capture_output=True)    # the files of the tree and no others: an untracked or ignored file of the clone is not added
    if added.returncode != 0:
        raise Stop('git add failed in %s: %s' % (public, added.stderr.decode('utf-8', 'replace').strip()))
    if git(public, 'diff', '--cached', '--quiet', check=False).returncode == 0:
        git(public, 'checkout', '-q', previous)
        git(public, 'branch', '-q', '-D', branch)
        print('==> nothing to export: the public %s already has the tree of %s' % (base, args.release))
        return 0
    git(public, '-c', 'user.name=' + name, '-c', 'user.email=' + email, 'commit', '-q', '-m', text)
    print(git(public, 'diff', '--stat', '--stat-count=40', base, 'HEAD'))
    if args.dry_run:
        print('==> dry run: the commit on %s would be\n%s\n(nothing was left behind)' % (branch, text.rstrip('\n')))
        return 0
    remote = 'origin' if has_origin else public_remote()
    print('==> done: the commit %s is on the branch %s of %s (on top of %s)' % (git(public, 'rev-parse', '--short', 'HEAD'), branch, public, base))
    print('    it was NOT pushed. To publish it for the pull request into main, run:')
    print('      git -C "%s" push %s %s' % (public, remote, branch))
    print('    then: open the pull request, merge it with a merge commit when the public checks are green, tag %s on the merge and write the release page from the changelog entry.' % args.release)
    return 0


if __name__ == '__main__':
    sys.exit(main())
