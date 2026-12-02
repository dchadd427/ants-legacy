#!/usr/bin/env bash
# The dry run of the export: the check that a change made here does not break the export. CI runs its privacy check, --gate (the jobs "Quick tier" and "Tests"); the whole of it is run by hand.
#
#   bash export/dry_run.sh [--gate] [DIR]      DIR: where the full run makes the tree (default: a new folder under $RUNNER_TEMP, else $TMPDIR, else /tmp)
#
#   1. every tracked file is on exactly one list of the export (export/classify.py: 0 and 0)
#   2. the links of the tree that the export makes, and the scan of the words that must not read in it (export/check_export.py --links)
#   3. this version as a release (export/sync.py --dry-run) on a made-up public repository: the tree that the export would make is held to the gate (the paths, the words except the kept list,
#      the secret-looking strings, the links), and so is the commit message (the public changelog's entry); the commit and the diff's stat; nothing is left behind
#   --gate ends here: the privacy check, a few seconds and no build. The full run goes on:
#   4. the tests of the first export and of the export of a release, on made-up repositories (tests/scripts/test_export_first.py needs git filter-repo; CI runs both with the python tests)
#   5. the tree itself, in DIR, as a git repository (export/make_tree.py: the public files at their public names, the overlay in place, the public changelog) configures, builds with warnings as
#      errors and passes its quick tier (./run_tests.sh --fast, which builds it): what the public repository's CI would find first
# The first export and the export of a release (export/README.md) make the same tree and are held to the same checks. Exit status: the first step that fails.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
gate=0
if [ "${1:-}" = "--gate" ]; then gate=1; shift; fi
case "${1:-}" in -*) echo "usage: bash export/dry_run.sh [--gate] [DIR]" >&2; exit 2 ;; esac

echo "==> dry run: every tracked file is on one list"
python3 export/classify.py
echo "==> dry run: the links and the words of the tree that the export makes"
python3 export/check_export.py --links
echo "==> dry run: this version as a release, on a made-up public repository (export/sync.py --dry-run)"
seed="$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ants-public-seed.XXXXXX")"
git init -q -b main "$seed"
git -C "$seed" -c user.name=seed -c user.email=seed@invalid commit -q --allow-empty -m "seed"
python3 export/sync.py --release "v$(tr -d '[:space:]' < VERSION)" --public-repo "$seed" --dry-run
rm -rf "$seed"
if [ "$gate" -eq 1 ]; then
    echo "==> dry run: the privacy check passed (the full run, without --gate, also tests the export and builds the tree)"
    exit 0
fi
echo "==> dry run: the first export and the export of a release, on made-up repositories"
python3 tests/scripts/test_export_first.py
python3 tests/scripts/test_export_sync.py
tree="${1:-$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ants-public.XXXXXX")}"
echo "==> dry run: the tree, in $tree, built and held to its quick tier"
python3 export/make_tree.py "$tree" --git
cd "$tree"
./run_tests.sh --fast
echo "==> dry run: passed"
