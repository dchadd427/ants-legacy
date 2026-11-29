#!/usr/bin/env bash
# The first export: the public repository's history, made from this repository's branch. It never pushes (the last lines say what to run); run it from a clean checkout of the release.
#
#   bash export/first_export.sh [--branch NAME] [--work DIR]
#
#   --branch NAME  the branch whose history is exported (default main); the checkout must be at its tip, because the lists, the overlay and the changelog of the last commit are the checkout's
#   --work DIR     where the work is done (default: a new folder under $TMPDIR, else /tmp); it must not exist or be empty, and it is left in place: the result is DIR/public
#
#   1. a fresh clone (--no-local --bare, that one branch, no tags) of this repository, in DIR/history.git
#   2. git filter-repo keeps the paths of the public list (export/classify.py --filter-repo-paths) and drops the commits that are empty then; a second pass takes the files of export/no_history.txt
#      out of the whole history (their old revisions are not exported: they enter at their present text in the next step)
#   3. DIR/public is a clone of the result, branch main, and one more commit puts the tree that export/make_tree.py makes on top of it: the overlay at its public names, the changelog that
#      export/public_changelog.py writes, and the files of step 2 (message: neutral, trailer `Export-Of: <this repository's commit>`)
#   4. export/check_export.py --tree --history on DIR/public: the paths, the words, the secret-looking strings, the links; it reads the files and every line of the whole history, and a finding stops
#      the run (exit 1) before anything is said about pushing
# Needs git, python3 and git-filter-repo (pip install git-filter-repo, or the package of your system). Exit status: 0 when the result is clean, 1 when it is refused, 2 for a usage error or a step that failed.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/.." && pwd)"
branch=main
work=""

die() { echo "first_export: $*" >&2; exit 2; }

while [ $# -gt 0 ]; do
    case "$1" in
        --branch) [ $# -ge 2 ] || die "--branch needs a name"; branch="$2"; shift 2 ;;
        --work) [ $# -ge 2 ] || die "--work needs a folder"; work="$2"; shift 2 ;;
        -h|--help) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) die "unknown option $1" ;;
    esac
done

command -v git >/dev/null 2>&1 || die "git is not installed"
git filter-repo --version >/dev/null 2>&1 || die "git filter-repo is not installed (pip install git-filter-repo)"

# the checkout: clean, at the tip of the branch, every file on one list
[ -z "$(git -C "$repo" status --porcelain --untracked-files=no)" ] || die "the checkout has changes that are not committed: the lists and the overlay that are exported are the checkout's"
head="$(git -C "$repo" rev-parse HEAD)"
tip="$(git -C "$repo" rev-parse --verify "refs/heads/$branch^{commit}" 2>/dev/null)" || die "this repository has no branch $branch"
[ "$head" = "$tip" ] || die "the checkout is at ${head:0:12}, not at the tip of $branch (${tip:0:12}): check out the release first"
python3 "$here/classify.py" --repo "$repo" >/dev/null || { python3 "$here/classify.py" --repo "$repo" >&2 || true; die "a file is on neither list or on both (export/README.md)"; }
name="$(git -C "$repo" config user.name || true)"
email="$(git -C "$repo" config user.email || true)"
[ -n "$name" ] && [ -n "$email" ] || die "set user.name and user.email: the commit that ends the history has the author of this checkout"
version="$(tr -d '[:space:]' < "$repo/VERSION")"

[ -n "$work" ] || work="$(mktemp -d "${TMPDIR:-/tmp}/ants-first-export.XXXXXX")"
mkdir -p "$work"
work="$(cd "$work" && pwd -P)"
[ -z "$(ls -A "$work")" ] || die "$work is not empty"
case "$work/" in "$(cd "$repo" && pwd -P)/"*) die "$work is inside the checkout" ;; esac
history="$work/history.git"
public="$work/public"

echo "==> first export of $branch (${head:0:12}, v$version) in $work"
git clone -q --no-local --bare --single-branch --no-tags --branch "$branch" "$repo" "$history"
before="$(git -C "$history" rev-list --count "refs/heads/$branch")"

python3 "$here/classify.py" --repo "$repo" --filter-repo-paths > "$work/paths.txt"
sed -e 's/#.*//' -e '/^[[:space:]]*$/d' "$here/no_history.txt" > "$work/no_history.txt"

echo "==> history: the paths of the public list ($(wc -l < "$work/paths.txt" | tr -d ' ') patterns)"
(cd "$history" && git filter-repo --refs "refs/heads/$branch" --paths-from-file "$work/paths.txt" --prune-empty always --replace-refs delete-no-add)
if [ -s "$work/no_history.txt" ]; then
    echo "==> history: $(wc -l < "$work/no_history.txt" | tr -d ' ') files leave it (export/no_history.txt)"
    (cd "$history" && git filter-repo --force --refs "refs/heads/$branch" --invert-paths --paths-from-file "$work/no_history.txt" --prune-empty always --replace-refs delete-no-add)
fi

echo "==> the last commit: the overlay, the public changelog and the files without history"
git clone -q "$history" "$public"
[ "$(git -C "$public" rev-parse --abbrev-ref HEAD)" = main ] || git -C "$public" branch -m main
git -C "$public" remote remove origin
python3 "$here/make_tree.py" "$work/tree" --repo "$repo" >/dev/null
git -C "$public" rm -r -q --ignore-unmatch .
cp -R "$work/tree/." "$public/"
git -C "$public" add -A -f
{
    echo "The Ants remake $version"
    echo
    echo "The game, its network protocol, the bots, the replays, the assets and the browser pages, with the history of those files, at release $version. From here the repository changes once for each release."
    echo
    echo "Export-Of: $head"
} > "$work/message.txt"
if git -C "$public" diff --cached --quiet; then
    echo "    (the tree is the history's last tree: no last commit)"
else
    git -C "$public" -c user.name="$name" -c user.email="$email" commit -q -F "$work/message.txt"
fi
rm -rf "$work/tree"

echo "==> the check of the result (the paths, the words, the secret-looking strings, the links, the whole history)"
if ! python3 "$here/check_export.py" --repo "$repo" --tree "$public" --history "$public"; then
    echo "first_export: REFUSED: the result in $public is not clean. Nothing was pushed. The causes are in this repository: fix them there and export again." >&2
    exit 1
fi

after="$(git -C "$public" rev-list --count HEAD)"
echo "==> done: $after commits (this repository's branch has $before), pack $(git -C "$public" count-objects -vH | sed -n 's/^size-pack: //p'), $(git -C "$public" ls-files | wc -l | tr -d ' ') files"
echo "    the result: $public (branch main, last commit $(git -C "$public" rev-parse --short HEAD))"
echo "    it was NOT pushed. To publish it (the public repository must be empty), run:"
echo "      git -C \"$public\" push $(tr -d '[:space:]' < "$here/public_remote.txt") main"
