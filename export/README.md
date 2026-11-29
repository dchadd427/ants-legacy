# The export lists

Which files go to the public repository, and the checks that keep every file on exactly one side. Nothing here changes how the game, the server or the site are built or run.

| File | What it is |
|---|---|
| `allowlist.txt` | the paths that the export copies to the public repository (the game, its protocol, bots, replays, assets, the game page and the Map Maker page, and the tests of those) |
| `private.txt` | the paths that stay here and are never exported (the game server and its libraries, the history service, the hub, the site pages, the Docker stack and deploy files, the tests that need those, and this folder) |
| `classify.py` | the check: every tracked file is on exactly one of the two lists. It also prints the two path lists (`--list public`, `--list private`) and the allow-list as `git filter-repo` path regexes (`--filter-repo-paths`) |
| `check_export.py` | the scan of words: which public text files still name something private (**report only**: the count of what is left to cut), with `--links` the check of the links of the tree that the export makes, with the changelog as `public_changelog.py` writes it (not report only: see below), and with `--tree DIR` and `--history GIT_DIR` **the gate of the export** (below): paths, words, secret-looking strings and links of a folder, secret-looking lines and paths of a whole history; exit 1 on any finding |
| `check_export_kept.txt` | the mentions of private names that the public files still hold, and the few strings that look like a secret and are not (an address in a test), one line `PATTERN \| kind=n, kind=n \| why` each: n is the most mentions of that kind that one file of the pattern may hold, and the gate refuses every mention that is not on it or is above its n. A line is deleted when its mention is cut, and an n is lowered (the gate names both) |
| `first_export.sh` | the first export (below): the public repository's history, from a fresh clone of this one, with the overlay, the public changelog and the files of `no_history.txt` in the last commit; it runs the gate and never pushes |
| `no_history.txt` | the public files that enter the first export without their old revisions (the documents that were split into a public and a private half, and the changelog) |
| `sync.py` | the export of a release (below): one commit on top of the public repository's `main`, whose tree is `make_tree.py`'s; it runs the gate and never pushes |
| `public_remote.txt` | the address of the public repository, which `first_export.sh` and `sync.py` print in the push command that they never run |
| `public_changelog.py` | the public `CHANGELOG.md`, made from this one: it leaves out the paragraphs "For operators" and the lines "Details" (the commit range of this repository) and every entry that has nothing else; `check_export.py` reads its text. The first export and the sync of every release (step 13 of the split) write the public file with it; nobody keeps that file by hand |
| `split_mutants.py` | the split of a list of mutants into a public half and a private half (below); with no argument it checks every list and changes nothing |
| `make_tree.py` | the tree that the export makes, in a folder: the public files at their public names, the overlay in place, the public changelog; `--git` makes it a git repository with every file added |
| `dry_run.sh` | the dry run of the export, as the CI runs it and as it can be run by hand: the lists, the links and the words, then `make_tree.py`, then this version as a release (`sync.py --dry-run` on a made-up public repository), then the tests of the first export and of the export of a release, then that tree built and held to its own quick tier (`./run_tests.sh --fast`) |
| `cutover/ci.yml` | the private workflow of the work repository (Linux only), staged here until the cutover: it is not under `.github/workflows`, so it never runs; see "The two CI files" below |
| `overlay/` | public versions of files that must read differently in the public repository: `overlay/<path>` is exported as `<path>`. Today `README.md`, `AGENTS.md`, `SECURITY.md`, `.gitignore`, `.gitattributes`, `.github/CODEOWNERS`, `.github/dependabot.yml`, `.github/workflows/ci.yml` and `docs/ARCHITECTURE.md`, and files that only the public repository has (`ci/web_check.sh`, below); `overlay/.gitkeep` only keeps the folder and is never exported |

`export/` itself is private (`private.txt`): the public repository does not describe this one. The lists are the one place that says what is public; no other file repeats them.

## The check

```
python3 export/classify.py             # exit 1 and a line per file when a file is on neither list or on both
python3 export/classify.py --dead      # also the patterns that match no file
python3 export/check_export.py         # the scan of words (exit 0 always); --list names the files, --tsv FILE writes them
python3 export/check_export.py --links # also the links of the exported tree (exit 1 on a problem)
```

`./run_tests.sh --fast` runs both (with `--links`) as suite 5.3, and CI runs them in the Linux job. The check reads `git ls-files`, so a new file is checked once it is added to the index.
`tests/scripts/test_export_lists.py` runs the check on made-up trees (the pattern rules, the overlay, both failures, the links) and on this repository; `tests/scripts/test_export_docs.py` holds the root files and documents of the overlay to what they must say. The gate, the first export and the export of a release have a test file each (`test_export_gate.py`, `test_export_first.py`, `test_export_sync.py`; they run on made-up repositories that have the tools in them, built by `tests/scripts/export_fixture.py`), and `tests/data/export_gate_mutants.json` holds a mutant for each thing that they refuse.

## The first export, and the export of a release

Run both from a clean checkout of the release commit, with the login that opens the pull requests; neither pushes, both print the command that would.

```
bash export/first_export.sh [--branch main] [--work DIR]       # once: the history and the first commit
python3 export/sync.py --release vX.Y.Z [--public-repo CLONE]   # every release: one commit on a branch sync/vX.Y.Z (--dry-run: the message and the diff's stat, nothing left behind)
```

**The first export** makes a fresh clone (`--no-local --bare`, that one branch, no tags), keeps the paths of the public list with `git filter-repo` (`classify.py --filter-repo-paths`, commits that are empty then are dropped), then takes the files of `no_history.txt` out of the whole history in a second pass: the filter keeps or drops a path and never edits a line, and the old revisions of those files describe the host's set-up and the service's doors in prose. The message of a commit that names something private (a word of `KINDS`) or holds a secret-looking string is replaced, whole, by `Changes from the working repository` in the same pass (`check_export.message_problems` decides; a clean message stays as it is, and the last line of the run says how many were replaced). `DIR/public` is cloned from the result with `--no-local`, so that its `.git` holds the objects that its commits reach and none of the old, private history that the work clone keeps (a plain clone of a folder links every one of them); the script counts both and refuses when they differ. When this repository has an origin, the branch that is exported must be the one that origin has (asked at the start, not read from an old fetch). A last commit puts on top the tree that `make_tree.py` makes (the overlay at its public names, the public changelog, and those files at their present text), with a neutral message and the trailer `Export-Of: <this repository's commit>`. The result is `DIR/public` (branch `main`, no remote); `check_export.py --tree --history` reads it before anything is said about pushing. `git filter-repo` must be installed (`pip install git-filter-repo`); the paths of a rename keep their history only under the name that matches the lists today. A file that is on `no_history.txt` must be a public file; `test_export_lists.py` holds that every document that has a half in `docs/private/` is on it.

**The export of a release** checks the tree of the checked out release (its `VERSION` must be `X.Y.Z`, a tag `vX.Y.Z` of this repository must be on this commit) with the gate, and only then makes the commit, in a clone of the public repository (`--public-repo`: a clone, in which a branch `sync/vX.Y.Z` is started at its fetched `origin/main`, or its `main` when it has no origin; a folder that has changes, or a clone on a detached HEAD, is refused; no argument: a new clone of `public_remote.txt`). The whole tree is replaced, so a deletion needs no diff, and a change made in the public repository by hand is overwritten. The message is `vX.Y.Z - title`, the release's entry of the public changelog and the trailer `Export-Of:`, and is held to the scan of words too (it has no kept list). After the push of the branch: the pull request into `main`, the merge with a merge commit when the public checks are green, the tag, the release page.

## The gate

`check_export.py --tree DIR` (the exported tree) and `--history GIT_DIR` (every commit of every branch of a repository) exit 1, with a line for each finding, when:

- a path is not on the public list (`classify.py --list public`), is of a class that no public tree has whatever the lists say (`FORBIDDEN_PATHS`: the folder `export/`, container files, the game server's folders and libraries, the hub, the site's folders, the private hooks, the private tools and data), or a file of the list is missing; in a history, any path that was ever touched under such a name, or that the private list has (the public list alone does not make a path public)
- a text file names something of `KINDS` (the scan of words) more often than `check_export_kept.txt` allows for that kind in that file (no line, or a count below the file's: a finding; a line that nothing needs, and a count that is higher than any file's, are named, not failed)
- a file, or a line that a commit added (also the diff of a merge against its first parent), looks like a secret (`SECRETS`: a token, a key block, a webhook address, a variable of the password manager, a value after a name that ends in `SECRET`, `TOKEN` or `PASSWORD`, a home folder of a person (`/Users/NAME/`, `/home/NAME/`, `C:\Users\NAME\`), a password in an address, an `api_key` or a `password` with a value that is no placeholder, an IPv4 address that is not loopback, private, a documentation range, the broadcast or `1.2.3.4`); the name of a setting is not one, and only the first letters and the length of a find are printed. The kept list may name these kinds too, for a file whose mention is no secret (an address in a test): in a file by its count, in the history by the file and the kind alone (the history has no count; a line that only the history of the first export needs goes when that export is done). The numbers of the RFC sections in `third_party/mbedtls/` are not addresses
- a commit message of the history names something of `KINDS` or holds a secret-looking string (a message has no kept list; the first export replaces such messages, so that none is left)
- a link of a markdown file lands nowhere, `README.md` does not reach a document, or the changelog's newest release is not the file `VERSION`

The kept list holds what the public files still name today; a change never adds a line to make a new mention pass, it cuts the mention. `FORBIDDEN_PATHS` and `SECRETS` are the places to extend when a new private folder or kind of secret appears.

## Which list a file goes on

A new file that is on neither list fails the check, and nobody guesses: put it on one list, with the other list left alone (a pattern may be a path, `dir/**`, or a glob with `*`; a line that starts with `!` takes away what an earlier line of the same list matched).

- **Public** when it is part of the game: the simulation, the network protocol and the client's side of it, the bots, replays, assets, the application, the game page and the Map Maker page and their scripts, the original's data, the players' maps, and a test or document of those that runs and reads without anything private.
- **Private** when it belongs to the running service (the game server, the history service, the database, the control door, the hub, the site pages, the Docker stack, the deploy files), is a test or a document of those, or needs one of them to run (a test that starts a real server or links its library).
- A file that must read differently in the public repository is two files: the private one where it is, and the public one under `overlay/`.
- A list of mutants (`tests/data/NAME_mutants.json`) holds only mutants that a tree without the private files can run: see "Lists of mutants" below.
- A script or a test that only names a private file in a comment is still public: the scan of words lists it, and the change that cuts the mention is made on its own.

## Lists of mutants

A mutant is public when everything it touches is public: the file it changes, every path in its `test` command (a program, a script, a page or a data file that the command is given) and every CMake target in its `build`. A list that has public and private mutants is split by `python3 export/split_mutants.py --write NAME` (the table says what it will do; `--why` says why each mutant is private; `--public-note NAME=TEXT` or `--notes FILE` gives the public half its own note, which must not name anything private):

| File | Holds | List |
|---|---|---|
| `tests/data/NAME_mutants.json` | the public mutants, the note, and the `defaults` and `baseline` that they need | public: its line goes on `allowlist.txt` (and comes off `private.txt`, or gets a `!` line there when a pattern of that list matches it) |
| `tests/data/NAME_server_mutants.json` | the private mutants, byte for byte as they were, and the whole of the old note | private, by the one pattern `tests/data/*_server_mutants.json` |

A list with no public mutant stays whole, as `NAME_mutants.json`, on `private.txt`. `tools/mutate.py` reads `NAME_mutants.json` together with `NAME_server_mutants.json` when it is there (so does `tests/scripts/mutant_specs.py` for the tests that run some mutants themselves), and a tree that has only the first half runs that. `tests/scripts/test_mutant_specs.py` checks that every mutant of both halves applies; `tests/scripts/test_export_split_mutants.py` fails when a list is mixed or on the wrong list, which is how a new list with a private mutant in it is found.

## The two CI files

The public repository's workflow is `overlay/.github/workflows/ci.yml`: the five required checks on five platforms (Linux GCC, macOS Apple clang, Windows MSVC 2022 and 2026, and **Web (Emscripten)**, which runs `ci/web_check.sh` in the pinned Emscripten image), with the game's tests only: no server, no site, no image, no deploy, no secret. `tests/scripts/test_ci_workflow.py` holds it to its promises (the file it reads is the overlay's here and `.github/workflows/ci.yml` in the exported tree; the machinery that it shares with the tests below is `tests/scripts/ci_workflow.py`).

The work repository's own workflow is Linux only and stays staged in `cutover/ci.yml` until the cutover, because `main`'s branch protection needs the five names of the live `.github/workflows/ci.yml` (today's five-platform workflow) until then. It has the quick tier, the dry run of the export, the tests that CMake labels `private` (`ctest -L private`: `cmake/private.cmake` and `tests/test_app_server/CMakeLists.txt` give the labels), the server's script suites, the python tests of the files that `private.txt` lists (three slices), and the image legs, which are the live file's word for word. Its required names are "Quick tier", "Export dry run", "Linux (private tests)" and "Web (Docker images)". `tests/scripts/test_ci_workflow_private.py` holds the live file and the staged one; a job that both have (the image legs, the dry run) must read the same in both until the cutover, and the test fails when one changes alone.

The live file has one job of the future already: **Export dry run** (`dry_run.sh`), so that a change that breaks the public tree fails in its pull request. It is not a required check. At the cutover the staged file takes the live one's place and the five-platform jobs go to the public repository (steps 13 to 15 of the split).

## The web build, and the Web check of the public repository

`build_web.sh` is public and builds the game page, the Map Maker, the sprite and sound catalog and the map core into `dist/`; the pages load the stub `web/site_hooks.js` and nothing of a site. `build_site.sh` (private) is the site's build: it runs `build_web.sh`, reads the stamps that it left in `build_web/stamps.sh` and adds the site's files, with `web/site/` in the stub's place. `tools/serve_web.py` (public) serves a `dist/` of either with the headers and page addresses of the site.

`overlay/ci/web_check.sh` is the Web check that the public repository's CI runs, as `ci/web_check.sh`, in the pinned Emscripten image: a fresh `build_web.sh`, then `tests/scripts/web_dist_check.py` on the files and on what `tools/serve_web.py` answers, then the map core's module run in node with the Map Maker's checks, then the python tests of the game page, the replay pages and the Map Maker (`tests/scripts/test_web_game*`, `test_web_replay*` and `test_web_mapmaker*`, through `run_python_tests.py --only`, on the real map core of `dist/`). It is an overlay file because nothing under `export/` is exported (the check of the lists says so) and the public CI must have the script. `tests/scripts/test_web_build.py` runs it, and the public `build_web.sh`, on a tree of the public files alone with Emscripten stood in for; to run it on the exported tree for real, copy the files that `classify.py --list public` names to a folder (each from `overlay/<name>` when that file is there, else from `<name>`) and run `ci/web_check.sh` there (`ANTS_TREE=DIR` names the tree).

## The hooks: private files that the public files read when they are there

The exported tree has no server, so the build and the test runners of the public files never name one: each reads a private file if it exists, and a tree without the file is the game, its libraries, tools and tests.

| Private file | Read by | What it holds |
|---|---|---|
| `cmake/private.cmake` | `CMakeLists.txt` (`include(cmake/private.cmake OPTIONAL)`, at its end) | the game server's libraries, programs and tests: SQLite, the database layer, the control interface, the server, the history service, the picture maker, `tests/test_db`, `test_ctl`, `test_server`, and `test_app_server` (the application tests that run a real room manager); and the CTest label `private` on every one of those tests (`ctest -L private`), with `db`, `ctl`, `server` and `app_server` for the parts |
| `tests/suites_server.sh` | `run_tests.sh` (`define_suites`, before the E2E suite) | the `suite` lines of the server's tests and scripts; `--fast` and the tier options select them like any other |
| `tests/scripts/costs_private.py` | `tests/scripts/run_python_tests.py` (at import) | the `COSTS`, `SHARDS` and `LINUX_ONLY` entries of the python tests that the exported tree does not have |
| `tools/size_limits_private.py` | `tools/size_limits.py` (the end of the file adds its names when it is there) | the byte budgets of the pages that only this repository has (the front page, the match pages, the map pages, the Map Maker's site half and the tests of them) |
| `tools/hygiene_private.py` | `tools/check_hygiene.py` (its tables take the entries of this file when it is there) | `SPELLING_KEPT`: the places of the services, their pages and tests that still keep the older spelling of a record's key; `VENDORED_CODE`: the code of other people beside them |
| `tools/ci_light_private.sh` | `tools/ci_light.sh` (sourced when it is there; the script asks `is_read_by_skipped_jobs` first) | the files of the light kinds that a program of the jobs a light pull request skips reads (the server's script suite and C++ tests read some pages); a tree whose skipped jobs read none has no such file |
| `tools/gen_name_letters_private.py` | `tools/gen_name_letters.py` | where the table of the letters of a name has its home (the hub's module): without this file the generator holds the page's block to the game's table, which it reads back, and refuses a table that breaks its own rules |
| `web/site/site_hooks.js`, `web/site/mapmaker_site.js` | the pages: `web/shell.html`, `web/mapmaker.html` and `asset_catalog/index.html` load `/site_hooks.js` twice (the public file `web/site_hooks.js` is a stub that does nothing; the image's two `COPY web/site/...` lines and `build_web.sh` serve the folder's files at the root, so the site's file takes the stub's place) | the site's half of the seam ([`PLAY_IN_BROWSER.md`](../docs/PLAY_IN_BROWSER.md#the-seam-to-a-site)): the styles and scripts of the bar, the counter, the hub's socket, the match history and the Map Maker's AI and sending of maps; the hooks of the game page; the Map Maker's buttons |

`tests/scripts/test_runners_private.py` holds the checks of these two runners that name private suites or tests; `test_run_tests.py` and `test_run_python_tests.py` check the rest and the hooks themselves. The tools that read a hook have a private test beside the public one, for what the hook holds: `test_hygiene_private.py` (the older spelling's places, the vendored code, the container lines of the owners' file), `test_ci_light_private.py` (the private pages and the list of what the skipped jobs read, with the repositories and the made-up paths of `test_ci_light.py` as its base) and `test_name_letters_hub.py` (the table at its home). `tools/release.py` needs no hook: it reads the changelog the way the site's generator does when `tools/changelog_to_html.py` is there, and without it makes no refusal of an operator's line under "For players". `tests/scripts/test_web_site_hooks.py` holds the checks of the site's half of the seam (the other tests of the site's scripts read the pages with its tags written in, through `tests/scripts/site_pages.py`); `tests/scripts/test_web_seam.py` is public: it runs the pages with the stub alone and checks that every file that they name is in the public tree.

## Tests that read private files

A test of `tests/scripts` that is public holds a rule of the game, and runs in both trees. Some also compare a public file with a private one (the front page, the match pages, the Dockerfile, the web server's configuration, the CI's list of the image's files); `tests/scripts/private_files.py` is how they do it, and `tests/scripts/test_private_files.py` holds it:

| Call | What it is |
|---|---|
| `needs("web/lobby.html", "Dockerfile")` | a decorator for a test or a class: it is skipped, with the files that this tree does not have as its reason, when any of them is missing |
| `private_text("web", "lobby.html")` | the text of the file, or `None` when the tree has none (for a class that reads the file in its set-up) |
| `require("web", "lobby.html")` | the text, or the skip of the test that asks, when it is called inside a test |
| `present("web/lobby.html")` | whether the file is there (for a loop over the pages that a tree has, a floor that depends on them) |

A skip is allowed only where the checked thing is itself private (the front page, the Dockerfile, the work repository's workflow). A rule of a public file is checked in the public tree: a test that held both is split in two, the first of which needs nothing private, and a loop over pages or files runs over those that the tree has. `test_private_files.py` also holds that in the work repository (the tree that has this folder) every file that a test names to these calls is there, so that nothing is skipped where nothing is private. `run_python_tests.py` prints how many tests a run skipped.

What a browser check needs of a page or of the browser's own tools is public when the page is: `devtools_client.py` (the DevTools client, the search for a browser, a free port) and `web_live_rig.py` with `web_live_stub.js` (the fake door of the replay pages, the stand-in for the game, the waiting) are the libraries of the checks that serve the pages of `web/` themselves; `web_hidden_check.py` and `web_live_check.py` are private checks that import them. The opt-in rigs that need the site's pages (the update notice on every page, the Matches strip) are private; the others run on `dist/` with `tools/serve_web.py -- tests/scripts/test_web_X.sh`. What the work repository compares with its own files (the maker's name against the server's rules, `test_web_mapmaker_submit.py`; the letters of a name against the hub's table; the front page's look against the game page's) is a test of the private tree, or a method that skips in the public one.

## The scan of words

`check_export.py` counts, in every public text file, the mentions of private headers and targets, private paths and documents, private web files and tools, the program `ants_server`, the web server and the stack, and private test targets (the list `KINDS` in the script; add a name when a new private name appears). It prints the number of files and hits, by kind and by area. This report does not fail (`--strict` would); it is the count of what is left to cut. The gate of the export is `--tree` (above), which fails on any mention that `check_export_kept.txt` does not hold.

## The files that read differently

A file that must read differently in the public repository is two files: the working copy (on `private.txt`) and the public version under `overlay/`, which the export puts at the working copy's name. When one changes, ask whether the other must change with it:

| File | What the public version leaves out or says otherwise |
|---|---|
| `README.md` | the documents of the server and the site; the badge and the links of the public repository. Its "Current version" line moves with the working copy's (`tools/release.py` writes both) |
| `AGENTS.md` | the working repository's own workflow (branches, deploy, the maintainer's reports): it says that this repository is a copy; the rules keep their numbers, which the code cites |
| `SECURITY.md` | the scope: the game and the web client |
| `.gitignore`, `.gitattributes` | the lines of the server's and the site's folders (`test_export_docs.py` holds each to the working copy: the public one has only lines of it, and fewer) |
| `.github/CODEOWNERS`, `.github/dependabot.yml` | the maintainer on every line, no container file; GitHub Actions only |
| `.github/workflows/ci.yml` | the five platforms and the Web check of the public repository: no job for the game server, the images or the stack, and the python tests of the public files only (the work repository's own workflow is `cutover/ci.yml`) |
| `docs/ARCHITECTURE.md` | the folders, layers and programs of the server and the site (the one block of its tree mixes them); the same sections |

A file that is the same in both is written so that it names nothing private: `THIRD_PARTY_NOTICES.md` has no server code (`THIRD_PARTY_NOTICES_SERVER.md`, private, has it, and the site's Legal page names it for visitors), and a public document links no private one: where a private page holds the detail, the sentence says what it is in general terms ("the game server's documentation"), never a link or a file name. `CHANGELOG.md` is one file here and the public one is made from it by `public_changelog.py`, so it keeps its paragraphs for operators and its commit ranges; a line for players that links a private document is reworded in the file itself, because the links check reads the text that the script makes.

## Left over from the site seam (step 6)

What the seam left in the public files, for steps 7 to 9 of the split:

- `build_web.sh` copies private files (the bar's and the counter's among them, and the folder of the site's half) without asking whether they are there; a tree without them cannot build the web folder. Step 7 guards each copy.
- `web/front/player_name.js` asks the hub (`/hub/me`) for the name of a person who is logged in. Its checks need no hub (`web_player_name_check.js` runs it on a fake of the page's fetch and the NAME block of the game page, and the mutants of the script are public), and a tree with no hub gets a 404 there, which the script reads as a failed ask: the person plays as a guest. A hook for the ask is not needed until a public page has a login of its own.
- With the stub alone the bar's markup (Home, Matches, Map maker, Discord) stays in the pages and has no style, because the bar's CSS is the site's: a public bar is a decision for later.
- The CSS of the AI button and of the screens for sending a map is still in `web/front/mapmaker.css`, `MapStore.createSent` is still in `mapmaker_store.js`, the page's description names "submit it for approval", and the name step's markup of the game page still has the link to the login.
- The pages tell the scan of words (`check_export.py`, kind `site-seam`) nothing of the seam's files any more; a public file that names the site's half again is counted there.
- The browser checks that serve the pages themselves (`web_site_nav_browser.js`, `web_live_check.py`, and through `web_live_rig.py` the wake lock's) serve the site's folder at the root, as the image does; a tree without the folder runs them with the stub, and the hooks' checks then hold trivially.
