"""A made-up work repository with the export's tools in it, for the tests of export/first_export.sh and export/sync.py (tests/scripts/test_export_first.py, test_export_sync.py).

`WorkRepo` is a git repository (branch main) that has its own export/ folder: copies of the tools and of the scripts that these tests run (so that they run where they live, as in the real repository), its own
two lists, the overlay, the list of the files without history, and the kept list, and tools/check_hygiene.py, which check_export.py reads for the links. `base_history()` gives it a history that has what the
first export must cut: a commit that touches only private files, a branch that is merged, a branch that is not, a document whose old revisions name the stack, and the paragraphs for operators of the changelog.
"""
import os
import shutil
import subprocess
import sys
import tempfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EXPORT = os.path.join(REPO, "export")
TOOLS = ("classify.py", "check_export.py", "make_tree.py", "public_changelog.py", "first_export.sh", "sync.py")
HYGIENE = ("check_hygiene.py", "size_limits.py")
ENV = dict(os.environ, GIT_CONFIG_NOSYSTEM="1")       # (no author in the environment: each repository has its own user.name and user.email, as the real ones have)

ALLOW = ["CHANGELOG.md", "LICENSE", "VERSION", "src/**", "docs/*.md", "export/overlay/**", "!export/overlay/.gitkeep"]
PRIVATE = ["README.md", "server/**", "docs/private/**", "export/**", "!export/overlay/**", "tools/**"]
NO_HISTORY = ["# the files that enter without their old history", "CHANGELOG.md", "docs/SPLIT.md"]
OVERLAY_README = "# The game\n\n[the guide](docs/GUIDE.md) and [the split document](docs/SPLIT.md)\n"
ENTRY = "## v%(version)s - 2026-01-0%(day)d - %(title)s\n\n**For players:**\n- %(players)s\n\n**For operators:**\n- %(operators)s\n\n**Details:** [commits](https://example.invalid/compare/a...b)\n"
HEAD = "# What's new\n\nWhat changed.\n\n"


def git(where, *args, check=True, env=ENV):
    done = subprocess.run(["git", "-C", where] + list(args), capture_output=True, text=True, env=env)
    if check and done.returncode != 0:
        raise AssertionError("git %s failed in %s: %s" % (" ".join(args), where, done.stderr + done.stdout))
    return done.stdout.strip()


def have_filter_repo():
    try:
        return subprocess.run(["git", "filter-repo", "--version"], capture_output=True).returncode == 0
    except OSError:
        return False


def filter_repo_or_note():
    """Whether git filter-repo is installed. Where it is not, a loud line says what was not tested, except where ANTS_REQUIRE_FILTER_REPO=1 (the dry run of the export in the CI): there it is an ImportError."""
    if have_filter_repo():
        return True
    if os.environ.get("ANTS_REQUIRE_FILTER_REPO") == "1":
        raise ImportError("git filter-repo is not installed, and ANTS_REQUIRE_FILTER_REPO=1 says that this run needs it (pip install git-filter-repo)")
    print("SKIP: git filter-repo is not installed: the first export was NOT tested (the dry run of the export requires it: ANTS_REQUIRE_FILTER_REPO=1)")
    return False


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def changelog(*entries):
    return HEAD + "\n".join(ENTRY % dict(e) for e in entries)


def entry(version, title, players, operators="The server restarts on its own.", day=1):
    return {"version": version, "title": title, "players": players, "operators": operators, "day": day}


class WorkRepo(tempfile.TemporaryDirectory):
    """The repository `self.path` (a folder `work` in a temporary folder `self.name`)."""

    def __init__(self):
        super().__init__()
        self.path = os.path.join(self.name, "work")
        subprocess.run(["git", "init", "-q", "-b", "main", self.path], check=True)
        git(self.path, "config", "user.name", "Work")
        git(self.path, "config", "user.email", "work@invalid")

    def __enter__(self):
        return self

    def git(self, *args, **kw):
        return git(self.path, *args, **kw)

    def put(self, files):
        for rel, text in files.items():
            full = os.path.join(self.path, *rel.split("/"))
            if text is None:
                os.remove(full)
            else:
                write(full, text)

    def commit(self, message, files=None):
        """Writes the files ({path: text, or None to remove it}), commits everything and returns the commit."""
        self.put(files or {})
        self.git("add", "-A", "-f")
        self.git("commit", "-q", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def install_tools(self, kept=""):
        """The export folder: the tools, the lists, the overlay, the list of files without history, the kept list; the hygiene tool that the check of links reads. Not committed."""
        files = {"export/allowlist.txt": "\n".join(ALLOW) + "\n", "export/private.txt": "\n".join(PRIVATE) + "\n", "export/no_history.txt": "\n".join(NO_HISTORY) + "\n",
                 "export/public_remote.txt": "https://example.invalid/ants.git\n", "export/check_export_kept.txt": kept, "export/overlay/README.md": OVERLAY_README}
        self.put(files)
        os.makedirs(os.path.join(self.path, "export"), exist_ok=True)
        for name in TOOLS:
            shutil.copy2(os.path.join(EXPORT, name), os.path.join(self.path, "export", name))
        for name in HYGIENE:
            os.makedirs(os.path.join(self.path, "tools"), exist_ok=True)
            shutil.copy2(os.path.join(REPO, "tools", name), os.path.join(self.path, "tools", name))

    def base_history(self):
        """The history; returns the first commit."""
        first = self.commit("first", {"src/game.cpp": "one\n", "docs/GUIDE.md": "# Guide\n\nHow to play.\n", "docs/SPLIT.md": "# Split\n\nRun it behind Portainer with docker compose.\n", "README.md": "work copy\n",
                                      "server/main.cpp": "s1\n", "VERSION": "0.1.0\n", "LICENSE": "MIT\n", "CHANGELOG.md": changelog(entry("0.1.0", "First", "A game."))})
        self.commit("server: restart rules", {"server/main.cpp": "s2\n"})
        self.git("branch", "other")
        self.git("checkout", "-q", "other")
        self.commit("other: a branch that is not exported", {"src/other.cpp": "other\n"})
        self.git("checkout", "-q", "main")
        self.commit("game two", {"src/game.cpp": "two\n", "docs/GUIDE.md": "# Guide\n\nHow to play, in two sentences.\n"})
        self.git("checkout", "-q", "-b", "side")
        self.commit("side: an extra file", {"src/extra.cpp": "extra\n"})
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", "-m", "Merge side", "side")
        self.commit("split the document", {"docs/SPLIT.md": "# Split\n\nThe public half.\n", "docs/private/SPLIT_SERVER.md": "# Split, the server's half\n\nRun it behind Portainer with docker compose.\n"})
        self.install_tools()
        self.commit("the export tools", {})
        return first

    def release(self, version, title="Second", players="A second thing.", files=None, operators="The server restarts again."):
        """A release commit: VERSION, a new entry on top of the changelog, and the files; returns the commit."""
        text = self.read("CHANGELOG.md")
        entry_text = ENTRY % dict(entry(version, title, players, operators, 2))
        text = text.replace(HEAD, HEAD + entry_text + "\n", 1)
        return self.commit("release %s" % version, dict(files or {}, **{"VERSION": version + "\n", "CHANGELOG.md": text}))

    def read(self, rel):
        with open(os.path.join(self.path, *rel.split("/")), encoding="utf-8", newline="") as f:
            return f.read()

    def run_script(self, name, *args, cwd=None):
        """Runs export/NAME (a .py with python, a .sh with bash) from this repository's own export folder: (exit status, output, error output)."""
        script = os.path.join(self.path, "export", name)
        done = subprocess.run([sys.executable if name.endswith(".py") else "bash", script, *args], capture_output=True, text=True, env=ENV, cwd=cwd or self.name)
        return done.returncode, done.stdout, done.stderr


def seed_public(work, dest):
    """A public repository at `dest` (a plain git repository, branch main) with one commit: the tree that the export makes from the work repository as it is now. Returns the commit."""
    done = subprocess.run([sys.executable, os.path.join(work.path, "export", "make_tree.py"), dest, "--repo", work.path], capture_output=True, text=True, env=ENV)
    if done.returncode != 0:
        raise AssertionError(done.stdout + done.stderr)
    subprocess.run(["git", "init", "-q", "-b", "main", dest], check=True)
    git(dest, "config", "user.name", "Public")
    git(dest, "config", "user.email", "public@invalid")
    git(dest, "add", "-A", "-f")
    git(dest, "commit", "-q", "-m", "seed")
    return git(dest, "rev-parse", "HEAD")
