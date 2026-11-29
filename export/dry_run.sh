#!/usr/bin/env bash
# The dry run of the export: the check that a change made here does not break the public tree. It is the "Export dry run" job of the CI (.github/workflows/ci.yml now; export/cutover/ci.yml
# when the workflows are split) and can be run by hand.
#
#   bash export/dry_run.sh [DIR]      DIR: where the tree is made (default: a new folder under $RUNNER_TEMP, else $TMPDIR, else /tmp)
#
#   1. every tracked file is on exactly one list of the export (export/classify.py: 0 and 0)
#   2. the links of the tree that the export makes, and the scan of the words that must not read in it (export/check_export.py --links)
#   3. the tree itself, in DIR, as a git repository (export/make_tree.py: the public files at their public names, the overlay in place, the public changelog)
#   4. that tree configures, builds with warnings as errors and passes its quick tier (./run_tests.sh --fast, which builds it): what the public repository's CI would find first
# The first export and the export of a release (export/README.md) make the same tree and are held to the same checks. Exit status: the first step that fails.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."
tree="${1:-$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ants-public.XXXXXX")}"

echo "==> dry run: every tracked file is on one list"
python3 export/classify.py
echo "==> dry run: the links and the words of the tree that the export makes"
python3 export/check_export.py --links
echo "==> dry run: the tree, in $tree"
python3 export/make_tree.py "$tree" --git
echo "==> dry run: the tree builds and passes its quick tier"
cd "$tree"
./run_tests.sh --fast
echo "==> dry run: passed"
