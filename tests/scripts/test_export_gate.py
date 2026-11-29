#!/usr/bin/env python3
"""The gate of the export (export/check_export.py --tree and --history; export/README.md, "The gate"): run by ./run_tests.sh --fast and by the CI.

On made-up trees with made-up lists, in a folder that holds the tree that export/make_tree.py makes (and then changed by the test): a tree that is what the lists say passes; a path that the public list does
not have, a path of every class of forbidden paths (also when the lists allow it), and a file of the list that is missing are findings; a word of the scan is a finding unless the kept list allows its kind in
that file, as many times as its count says (a count that is too high is named), and the kept list's own mistakes are refused; every kind of secret-looking string (also a local home folder, a password in a
URL, an API key, a password and an address that no book uses) is a finding in a file and in a line that a commit of the history added (also one that is gone from the tree, and one that only a merge added),
and what is printed of it is its first letters and its length; a link that lands nowhere, a document that README.md does not reach and a changelog that is not the file VERSION's are findings; the whole
history is read for paths too (not those of the private list) and for the message of every commit. And on this repository: no public file is of a forbidden class, every class is a real one (private files
are in it), and the kept list reads and names public files.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_export_lists import CHECK, EXPORT, REPO, Tree, classify, load, run, tracked_in_repo  # noqa: E402

MAKE_TREE = os.path.join(EXPORT, "make_tree.py")
check_export = load("export_check_gate", CHECK)

BASE = {
    "pub/a.cpp": "int main() { return 0; }\n",
    "docs/guide.md": "# Guide\n\nHow to play.\n",
    "VERSION": "1.0.0\n",
    "CHANGELOG.md": "# What's new\n\n## v1.0.0 - 2026-01-01 - First\n\n**For players:**\n- A game.\n\n**For operators:**\n- A restart.\n",
    "README.md": "work copy\n",
    "export/overlay/README.md": "# Game\n\n[the guide](docs/guide.md)\n",
    "priv/server.cpp": "int server();\n",
}
ALLOW = ["pub/**", "docs/**", "VERSION", "CHANGELOG.md", "export/overlay/**"]
PRIVATE = ["priv/**", "README.md", "export/**", "!export/overlay/**"]
GIT_ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@invalid", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@invalid")


def secret_samples():
    """One string of each kind of SECRETS, made from pieces (this file holds no string that looks like a secret)."""
    return {
        "github-token": "ghp_" + "a1B2c3D4" * 5,
        "aws-key": "AKIA" + "ABCDEFGH12345678",
        "slack-token": "xoxb-" + "1234567890-abcdefgh",
        "private-key": "-----BEGIN " + "RSA PRIVATE KEY-----",
        "webhook": "https://discord" + ".com/api/webhooks/123456789012345678/" + "abcDEF-ghi_JKL",
        "password-manager": "BW_" + "SESSION",
        "secret-value": "ANTS_SERVER_" + "SECRET=" + "s3cr3t-value-abcdef123",
        "local-path": "/Users/" + "alice/",
        "url-password": "https://bob:" + "hunter22@",
        "api-key": "api_" + "key=" + "abcd1234efgh5678",
        "password-value": 'pass' + 'word: "' + 'hunter2hunter2' + '"',
        "ipv4": "8.8" + ".8.8",
    }


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def history_of(folder, commits):
    """A git repository in `folder` with a commit for each item of `commits`: a dict of {path: text, or None to remove the file}, or such a dict and the message of the commit."""
    subprocess.run(["git", "init", "-q", folder], check=True)
    for n, item in enumerate(commits):
        files, message = item if isinstance(item, tuple) else (item, "commit %d" % n)
        for path, text in files.items():
            if text is None:
                os.remove(os.path.join(folder, *path.split("/")))
            else:
                write(os.path.join(folder, *path.split("/")), text)
        subprocess.run(["git", "-C", folder, "add", "-A", "-f"], check=True, env=GIT_ENV)
        subprocess.run(["git", "-C", folder, "commit", "-q", "--allow-empty", "-m", message], check=True, env=GIT_ENV, capture_output=True)


def merge_into(folder, merged):
    """On top of the history of `folder`: a branch `side` with one commit, merged back with a merge commit that also writes `merged` ({path: text}): a change that neither parent has."""
    def run(*args):
        subprocess.run(["git", "-C", folder, *args], check=True, env=GIT_ENV, capture_output=True)
    run("checkout", "-q", "-b", "side")
    write(os.path.join(folder, "pub", "side.cpp"), "side\n")
    run("add", "-A", "-f")
    run("commit", "-q", "-m", "side")
    run("checkout", "-q", "-")
    run("merge", "-q", "--no-ff", "--no-commit", "side")
    for path, text in merged.items():
        write(os.path.join(folder, *path.split("/")), text)
    run("add", "-A", "-f")
    run("commit", "-q", "-m", "merge")


class Gate(unittest.TestCase):
    """Makes the tree of BASE (changed by `files`, and `allow` and `private` for the lists) with make_tree.py, lets the test change it, and runs the gate on it."""

    def gate(self, files=None, tweak=None, kept=None, allow=None, private=None, history=None, base=None):
        files = dict(BASE if base is None else base, **(files or {}))
        with Tree(files, allow or ALLOW, PRIVATE if private is None else private) as t, tempfile.TemporaryDirectory() as out:
            dest = os.path.join(out, "tree")
            made = subprocess.run([sys.executable, MAKE_TREE, dest, *t.args()], capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stdout + made.stderr)
            for path, text in (tweak or {}).items():
                if text is None:
                    os.remove(os.path.join(dest, *path.split("/")))
                else:
                    write(os.path.join(dest, *path.split("/")), text)
            kept_file = os.path.join(out, "kept.txt")
            if kept is not None:
                write(kept_file, "\n".join(kept) + "\n")
            more = ["--history", history(out)] if history else []
            done = subprocess.run([sys.executable, CHECK, *t.args("--tree", dest, "--kept", kept_file, *more)], capture_output=True, text=True)
            return done.returncode, done.stdout, done.stderr


class TheTreeAndItsPaths(Gate):
    def test_a_tree_that_is_what_the_lists_say_passes(self):
        code, out, err = self.gate()
        self.assertEqual(code, 0, out + err)
        self.assertIn("export gate: 0 finding(s)", out)

    def test_a_file_that_the_public_list_does_not_have_is_a_finding(self):
        code, out, _ = self.gate(tweak={"priv/server.cpp": "int server();\n", "extra.txt": "x\n"})
        self.assertEqual(code, 1)
        self.assertIn("path            priv/server.cpp: not a file of the public list", out)
        self.assertIn("path            extra.txt: not a file of the public list", out)

    def test_a_file_of_the_public_list_that_the_tree_lacks_is_a_finding(self):
        code, out, _ = self.gate(tweak={"pub/a.cpp": None})
        self.assertEqual(code, 1)
        self.assertIn("missing         pub/a.cpp", out)

    def test_every_forbidden_class_is_found_even_where_the_lists_allow_the_path(self):
        plain = {"README.md": "# R\n", "VERSION": "1.0.0\n", "CHANGELOG.md": BASE["CHANGELOG.md"]}
        samples = {"export-folder": ["export/notes.txt"], "container-files": ["Dockerfile", "Dockerfile.server", "docker-compose.stack.yml", "docker/nginx.conf", "docker/deep/x.conf", ".dockerignore"],
                   "hub": ["hub/app.py"], "server-libraries": ["src/ants_server/room.cpp", "include/ants_db/db.hpp", "third_party/sqlite/sqlite3.c"],
                   "server-tests": ["tests/test_server/t.cpp", "tests/test_app_server/t.cpp", "tests/suites_server.sh"], "site-folders": ["web/home/index.html", "web/site/site_hooks.js", "imgconv/convert.py", "docs/private/X.md"],
                   "private-hooks": ["cmake/private.cmake", "tools/hygiene_private.py", "tests/scripts/costs_private.py", "tools/ci_light_private.sh"], "private-data": ["tests/data/bot_names_blocklist.txt"],
                   "private-tools": ["tools/changelog_to_html.py", "tools/web_without_docker.py", "tools/front_page_art/a.py", "tools/private/runner_mac.sh"]}
        for kind, paths in samples.items():
            for path in paths:
                with self.subTest(path):
                    code, out, _ = self.gate(files={path: "x\n"}, base=plain, allow=["README.md", "VERSION", "CHANGELOG.md", path], private=[])
                    self.assertEqual(code, 1, out)
                    self.assertIn("path            %s: a path of the class %s" % (path, kind), out)

    def test_the_one_container_file_of_the_public_tree_is_not_forbidden(self):
        plain = {"README.md": "# R\n", "VERSION": "1.0.0\n", "CHANGELOG.md": BASE["CHANGELOG.md"], "docker/resolve_build_id.sh": "echo id\n"}
        code, out, _ = self.gate(base=plain, allow=["README.md", "VERSION", "CHANGELOG.md", "docker/resolve_build_id.sh"], private=[])
        self.assertEqual(code, 0, out)


class TheWords(Gate):
    NAMES_IT = {"docs/guide.md": "# Guide\n\nThe rest is in SERVER.md.\n"}

    def test_a_word_of_the_scan_in_a_text_file_is_a_finding_that_names_its_kind(self):
        code, out, _ = self.gate(tweak=self.NAMES_IT)
        self.assertEqual(code, 1)
        self.assertRegex(out, r"words\s+docs/guide\.md: private-doc \(1\)")

    def test_the_kept_list_allows_a_kind_in_the_files_it_names_and_nowhere_else(self):
        self.assertEqual(self.gate(tweak=self.NAMES_IT, kept=["docs/guide.md | private-doc=1 | not cut yet"])[0], 0)
        self.assertEqual(self.gate(tweak=self.NAMES_IT, kept=["docs/*.md | private-doc=1"])[0], 0, "a pattern of the lists' syntax")
        self.assertEqual(self.gate(tweak=self.NAMES_IT, kept=["docs/guide.md | hub=1, private-doc=1"])[0], 0)
        self.assertEqual(self.gate(tweak=self.NAMES_IT, kept=["docs/guide.md | hub=1"])[0], 1, "another kind")
        self.assertEqual(self.gate(tweak=self.NAMES_IT, kept=["docs/other.md | private-doc=1"])[0], 1, "another file")
        code, out, _ = self.gate(tweak={"docs/guide.md": "# Guide\n\nSee SERVER.md and hub/app.py.\n"}, kept=["docs/guide.md | private-doc=1"])
        self.assertEqual(code, 1, "a second kind in the same file is new")
        self.assertRegex(out, r"words\s+docs/guide\.md: hub \(1\)")
        self.assertNotIn("private-doc (", out)

    def test_a_kind_that_a_file_holds_more_often_than_its_count_is_a_finding_and_a_count_that_is_too_high_is_named(self):
        twice = {"docs/guide.md": "# Guide\n\nSee SERVER.md and HUB.md.\n"}
        code, out, _ = self.gate(tweak=twice, kept=["docs/guide.md | private-doc=1"])
        self.assertEqual(code, 1, "one more than the count")
        self.assertRegex(out, r"words\s+docs/guide\.md: private-doc \(2\): .* \(the kept list allows 1\)")
        self.assertEqual(self.gate(tweak=twice, kept=["docs/guide.md | private-doc=2"])[0], 0, "as many as the count")
        code, out, _ = self.gate(tweak=twice, kept=["docs/guide.md | private-doc=5"])
        self.assertEqual(code, 0, out)
        self.assertIn("note: the kept list allows more than the tree holds (lower the count to 2): docs/guide.md | private-doc=5", out)
        code, out, _ = self.gate(tweak=twice, kept=["docs/guide.md | private-doc=2"])
        self.assertNotIn("lower the count", out, "a count that is the file's own is not named")
        self.assertEqual(self.gate(tweak=twice, kept=["docs/guide.md | private-doc=1", "docs/*.md | private-doc=3"])[0], 0, "of the lines that name the file, the highest count is the one")
        code, out, _ = self.gate(files={"docs/more.md": "# M\n\nSERVER.md and HUB.md and SITE_NAV.md.\n", "export/overlay/README.md": "# R\n\n[a](docs/guide.md) [b](docs/more.md)\n"}, tweak={"docs/guide.md": "# G\n\nSERVER.md.\n"}, kept=["docs/*.md | private-doc=3"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("lower the count", out, "the most that any of the files of a pattern holds is what counts")

    def test_a_line_of_the_kept_list_that_nothing_needs_is_named_and_does_not_fail(self):
        code, out, _ = self.gate(kept=["docs/guide.md | private-doc=1", "# a comment", ""])
        self.assertEqual(code, 0, out)
        self.assertIn("note: the kept list has a line that nothing needs (delete it): docs/guide.md | private-doc=1", out)

    def test_a_mistake_in_the_kept_list_is_refused(self):
        for line in ("docs/guide.md | no-such-kind=1", "docs/guide.md", "docs/guide.md |", " | hub=1", "docs/guide.md | private-doc", "docs/guide.md | private-doc=0", "docs/guide.md | private-doc=x",
                     "docs/guide.md | private-doc=-1", "docs/guide.md | private-doc=", "docs/guide.md | private-doc=1, private-doc=2", "docs/guide.md | hub=1,"):
            with self.subTest(line):
                code, out, err = self.gate(kept=[line])
                self.assertEqual(code, 2, out + err)
                self.assertRegex(err, r"kept\.txt:1: ")

    def test_the_kept_list_may_name_a_kind_of_secret_and_counts_it_as_well(self):
        text = {"docs/guide.md": "# Guide\n\nA test host 8.8.8.8 and 8.8.4.4.\n"}
        self.assertEqual(self.gate(tweak=text)[0], 1)
        code, out, _ = self.gate(tweak=text, kept=["docs/guide.md | ipv4=1"])
        self.assertEqual(code, 1, "two addresses, one allowed")
        self.assertRegex(out, r"secret\s+docs/guide\.md: ipv4: 8\.8\.\.\.\. \(7 characters\) \(2 of the kind, the kept list allows 1\)")
        self.assertEqual(self.gate(tweak=text, kept=["docs/guide.md | ipv4=2"])[0], 0)
        self.assertEqual(self.gate(tweak=text, kept=["docs/guide.md | local-path=2"])[0], 1, "another kind")

    def test_a_file_that_is_not_text_is_not_read_for_words(self):
        code, out, _ = self.gate(tweak={"pub/a.cpp": "ants_server\0\1\2"})
        self.assertEqual(code, 0, out)


class TheSecrets(Gate):
    def test_every_kind_of_secret_is_found_in_a_file_and_only_its_first_letters_are_printed(self):
        for kind, text in secret_samples().items():
            with self.subTest(kind):
                code, out, _ = self.gate(tweak={"docs/guide.md": "# Guide\n\nText %s text\n" % text})
                self.assertEqual(code, 1, out)
                self.assertIn("secret          docs/guide.md: %s: %s... (%d characters)" % (kind, text[:4], len(text)), out)
                self.assertNotIn(text, out)

    def test_the_name_of_a_setting_is_not_a_secret_and_neither_is_a_placeholder(self):
        text = "# G\n\nThe key ANTS_SERVER_SECRET is read. ANTS_SERVER_SECRET=<generate-a-long-random-string> and ANTS_X_TOKEN: ${ANTS_X_TOKEN:-} and ANTS_Y_SECRET=$(openssl rand -hex 32).\nNo value: ANTS_Z_PASSWORD=\n"
        code, out, _ = self.gate(tweak={"docs/guide.md": text})
        self.assertEqual(code, 0, out)

    def guide(self, text):
        return self.gate(tweak={"docs/guide.md": "# Guide\n\n%s\n" % text})

    def test_a_placeholder_a_reference_and_an_address_that_leaks_nothing_are_no_secrets(self):
        text = ("A home folder is /home/user/ or /Users/You/x or /home/runner/work or /Users/Shared/y and <user> or $HOME/x or ~/Users/y are no one's.\n"
                "The URLs https://user:pass@example.org/ and https://alice:${PASSWORD}@example.org and https://name:<password>@host and git@github.com:org/repo and https://host:8080/a@b have no password.\n"
                "api_key: <your key> and api_key=${API_KEY} and \"api_key\": \"your_api_key_here\" and api_key = get_the_key_from_env and api_key=short and api_key: \"short\" and API_KEY or the api key.\n"
                "password: ${PASSWORD} and password = args.password and password: \"\" and password=%s and password: \"changeme123\" and password=hunter2 and password: 'short' and password: \"abc\" and the passwords: a, b.\n"
                "Quoted references: password: \"${PASSWORD_VALUE}\" and password: \"<password>\" and password: \"{password}\" and password: \"%(password)s\" and password: \"********\" and password: \"...........\".\n"
                "Addresses 127.0.0.1 0.0.0.0 10.1.2.3 192.168.1.20 172.16.9.9 172.31.255.255 192.0.2.7 198.51.100.4 203.0.113.9 255.255.255.255 1.2.3.4 and a version 1.2.3.4.5 and 8.8.8.8.8.")
        code, out, _ = self.guide(text)
        self.assertEqual(code, 0, out)

    def test_the_sections_of_the_rfcs_in_a_vendored_library_are_no_addresses_and_anywhere_else_they_are(self):
        base = dict(BASE, **{"third_party/mbedtls/x509.h": "/* see section 4.2.1.6 */\n"})
        code, out, _ = self.gate(base=base, allow=ALLOW + ["third_party/mbedtls/**"])
        self.assertEqual(code, 0, out)
        code, out, _ = self.guide("See section 4.2.1.6.")
        self.assertEqual(code, 1, out)

    def test_a_secret_that_two_kinds_read_is_reported_once_as_the_first_kind(self):
        code, out, _ = self.guide("ANTS_X_API_" + "KEY=abcd1234efgh5678")
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("secret          docs/guide.md"), 1, out)
        self.assertIn("docs/guide.md: secret-value: ", out)

    def test_the_headers_of_a_vendored_library_may_name_a_key_block_and_nothing_else_there_may_be_one(self):
        base = dict(BASE, **{"third_party/mbedtls/pem.h": '#define BEGIN "%s"\n' % secret_samples()["private-key"]})
        code, out, _ = self.gate(base=base, allow=ALLOW + ["third_party/mbedtls/**"])
        self.assertEqual(code, 0, out)
        code, out, _ = self.gate(base=base, allow=ALLOW + ["third_party/mbedtls/**"], tweak={"third_party/mbedtls/pem.h": 'token %s\n' % secret_samples()["github-token"]})
        self.assertEqual(code, 1, out)
        self.assertIn("third_party/mbedtls/pem.h: github-token", out)


class TheSecretPatterns(unittest.TestCase):
    def test_every_kind_reads_as_a_secret_and_the_name_of_a_setting_does_not(self):
        for kind, text in secret_samples().items():
            self.assertEqual([k for k, _m in check_export.secrets_in("docs/x.md", text)][:1], [kind])
        self.assertEqual(check_export.secrets_in("docs/x.md", "`ANTS_SERVER_SECRET` and ANTS_TURN_SECRET: ${ANTS_TURN_SECRET:-}"), [])

    def kinds_of(self, text):
        return [k for k, _m in check_export.secrets_in("docs/x.md", text)]

    def test_a_home_folder_of_a_person_is_a_secret_on_every_system(self):
        for text in ("/Users/" + "mallory/Desktop/ants", "/home/" + "mallory/ants", "C:\\Users\\" + "mallory\\ants", "d:/Users/" + "mallory/ants", "C:\\\\Users\\\\" + "mallory\\\\ants", "in '/Users/" + "mallory/'"):
            with self.subTest(text):
                self.assertEqual(self.kinds_of("Run %s now." % text), ["local-path"])

    def test_a_password_in_an_address_is_a_secret_and_so_is_a_key_or_a_password_with_a_value(self):
        for kind, text in (("url-password", "postgres://app:s3" + "cret@db/x"), ("url-password", "ftp://x:y@host"), ("api-key", "bot_api_" + "key=abcd1234efgh5678"), ("api-key", "API-" + "KEY: \"abcdefghijklmnop\""),
                           ("api-key", "api" + "Key = 'x1y2z3w4v5u6t7'"), ("password-value", "password" + "=abcdefg123"), ("password-value", "PASS" + "WORD: 'longpassword'"), ("password-value", 'db_pass' + 'word = "correct-horse"'),
                           ("password-value", '"pass' + 'word": "hunter2hunter2"')):
            with self.subTest(text):
                self.assertEqual(self.kinds_of("See %s ." % text), [kind])

    def test_an_address_just_outside_a_range_that_leaks_nothing_is_a_secret(self):
        for address in ("128.0.0.1", "126.255.255.255", "11.0.0.1", "9.255.255.255", "172.15.255.255", "172.32.0.1", "192.167.0.1", "192.169.0.1", "198.51.101.1", "198.51.99.1", "203.0.114.1", "203.0.112.1", "192.0.3.1",
                        "192.0.1.1", "100.64.0.1", "169.254.1.1", "1.1.1.1", "2.3.4.5", "255.255.255.254", "0.0.0.1", "1.2.3.40", "141.0.0.0", "93.184.216.34"):
            with self.subTest(address):
                self.assertEqual([m for _k, m in check_export.secrets_in("docs/x.md", "The host %s." % address)], [address])

    def test_an_address_of_a_range_that_leaks_nothing_is_no_secret(self):
        for address in ("127.0.0.1", "127.255.255.254", "0.0.0.0", "10.0.0.0", "10.255.255.255", "172.16.0.0", "172.31.255.255", "192.168.0.1", "192.168.255.255", "192.0.2.0", "192.0.2.255", "198.51.100.0", "198.51.100.255",
                        "203.0.113.0", "203.0.113.255", "255.255.255.255", "1.2.3.4"):
            with self.subTest(address):
                self.assertEqual(self.kinds_of("The host %s." % address), [])

    def test_a_message_is_judged_by_the_same_words_and_secrets_and_reads_nothing_of_a_kept_list(self):
        self.assertEqual(check_export.message_problems("Fix the walk of an ant\n\nAnd the camera.\n"), [])
        problems = check_export.message_problems("Deploy through Portainer, see SERVER.md\n\n%s\n" % secret_samples()["github-token"])
        self.assertEqual(sorted(problems), sorted(["nginx/stack (1)", "private-doc (1)", "github-token: ghp_... (44 characters)"]))
        self.assertNotIn(secret_samples()["github-token"], " ".join(problems))


class TheLinks(Gate):
    def test_a_link_that_lands_nowhere_is_a_finding_of_the_tree_not_of_the_working_copy(self):
        code, out, _ = self.gate(tweak={"docs/guide.md": "# Guide\n\n[gone](missing.md)\n"})
        self.assertEqual(code, 1)
        self.assertIn("links           docs/guide.md:3: the link to docs/missing.md names a file that the exported tree does not have", out)
        code, out, _ = self.gate(tweak={"docs/guide.md": None})
        self.assertEqual(code, 1)
        self.assertIn("README.md:3: the link to docs/guide.md names a file that the exported tree does not have", out)

    def test_a_document_that_the_readme_does_not_reach_is_a_finding(self):
        code, out, _ = self.gate(tweak={"README.md": "# Game\n"})
        self.assertEqual(code, 1)
        self.assertIn("links           docs/guide.md: not reachable from README.md", out)

    def test_a_changelog_that_is_not_the_version_is_a_finding(self):
        code, out, _ = self.gate(tweak={"VERSION": "1.0.1\n"})
        self.assertEqual(code, 1)
        self.assertIn("the newest release of the exported changelog is v1.0.0, not the file VERSION (1.0.1)", out)


class TheHistory(Gate):
    CLEAN = [{"pub/a.cpp": "v1\n", "docs/guide.md": "# Guide\n", "VERSION": "1.0.0\n", "README.md": "# R\n"}, {"pub/a.cpp": "v2\n"}]

    def history(self, commits):
        def make(out):
            folder = os.path.join(out, "history")
            history_of(folder, commits)
            return folder
        return make

    def test_a_clean_history_passes_and_its_commits_are_counted(self):
        code, out, err = self.gate(history=self.history(self.CLEAN))
        self.assertEqual(code, 0, out + err)
        self.assertRegex(out, r"note: the history of .*history: 2 commits read")

    def test_a_secret_that_a_commit_added_is_found_though_the_tree_that_is_checked_is_clean(self):
        for kind, text in secret_samples().items():
            with self.subTest(kind):
                code, out, _ = self.gate(history=self.history(self.CLEAN + [{"pub/a.cpp": "x = '%s'\n" % text}]))
                self.assertEqual(code, 1, out)
                self.assertRegex(out, r"history-secret\s+pub/a\.cpp: commit [0-9a-f]{8} added %s: %s\.\.\. \(%d characters\)" % (kind, re.escape(text[:4]), len(text)))
                self.assertNotIn(text, out)

    def test_a_secret_that_is_added_again_and_again_is_one_finding(self):
        text = secret_samples()["github-token"]
        code, out, _ = self.gate(history=self.history(self.CLEAN + [{"pub/a.cpp": "x = '%s'\n" % text}, {"pub/a.cpp": "v2\n"}, {"pub/b.cpp": "x = '%s'\n" % text}, {"pub/a.cpp": "x = '%s'\n" % text}]))
        self.assertEqual(code, 1)
        self.assertEqual(out.count("history-secret"), 2, "one for each file, not one for each commit: " + out)

    def test_a_path_that_was_ever_touched_and_is_forbidden_or_not_of_the_list_is_found(self):
        for path, why in (("hub/app.py", "a path of the class hub"), ("export/x.txt", "a path of the class export-folder"), ("stray/notes.txt", "a path that is not on the public list")):
            with self.subTest(path):
                code, out, _ = self.gate(history=self.history(self.CLEAN + [{path: "x\n"}, {path: None}]))
                self.assertEqual(code, 1, out)
                self.assertRegex(out, r"history-path\s+%s: commit [0-9a-f]{7,} touched %s" % (re.escape(path), re.escape(why)))

    def test_a_file_of_the_list_that_the_tree_no_longer_has_is_no_finding_in_the_history(self):
        code, out, err = self.gate(history=self.history(self.CLEAN + [{"docs/other.md": "# Other\n"}, {"docs/other.md": None}]))
        self.assertEqual(code, 0, out + err)


class TheHistoryInDepth(Gate):
    """What the history holds besides plain commits: merges, the private list, messages and the kept list."""
    CLEAN = TheHistory.CLEAN
    history = TheHistory.history

    def merged(self, merged, commits=None):
        def make(out):
            folder = os.path.join(out, "history")
            history_of(folder, self.CLEAN if commits is None else commits)
            merge_into(folder, merged)
            return folder
        return make

    def test_what_only_a_merge_changed_is_read_too(self):
        text = secret_samples()["github-token"]
        code, out, _ = self.gate(history=self.merged({"pub/a.cpp": "x = '%s'\n" % text}))
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"history-secret\s+pub/a\.cpp: commit [0-9a-f]{8} added github-token: ghp_\.\.\. \(44 characters\)")
        code, out, _ = self.gate(history=self.merged({"stray/notes.txt": "x\n"}))
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"history-path\s+stray/notes\.txt: commit [0-9a-f]{7,} touched a path that is not on the public list")
        self.assertEqual(self.gate(history=self.merged({"pub/a.cpp": "v3\n"}))[0], 0, "a merge that changes nothing wrong is no finding")

    def test_a_path_that_the_private_list_has_is_not_one_of_the_history_though_the_public_list_has_it_too(self):
        lists = dict(allow=ALLOW + ["extra/**"], private=PRIVATE + ["extra/secret/**"])
        for path, code in (("extra/open/y.txt", 0), ("extra/secret/x.txt", 1)):
            with self.subTest(path):
                got, out, _ = self.gate(history=self.history(self.CLEAN + [{path: "x\n"}, {path: None}]), **lists)
                self.assertEqual(got, code, out)
                if code:
                    self.assertRegex(out, r"history-path\s+%s: commit [0-9a-f]{7,} touched a path that is not on the public list" % re.escape(path))

    def test_a_message_that_names_something_private_or_holds_a_secret_is_found_and_never_printed(self):
        text = secret_samples()["github-token"]
        for message, what in (("Deploy through Portainer", r"nginx/stack \(1\)"), ("What SERVER.md says", r"private-doc \(1\)"), ("A mistake: %s" % text, r"github-token: ghp_\.\.\. \(44 characters\)"),
                              ("Fix the camera\n\nSee hub/app.py and docker-compose.yml.\n", r"dockerfile \(1\), nginx/stack \(1\)|nginx/stack \(1\), dockerfile \(1\)|hub \(1\)")):
            with self.subTest(message):
                code, out, _ = self.gate(history=self.history(self.CLEAN + [({"pub/a.cpp": "v3\n"}, message)]))
                self.assertEqual(code, 1, out)
                self.assertRegex(out, r"history-message\s+[0-9a-f]{8}: the message of this commit holds .*%s" % what)
                self.assertNotIn(text, out)
                self.assertNotIn("Portainer", out)

    def test_the_message_of_a_commit_of_a_branch_that_is_not_merged_is_read_too(self):
        def make(out):
            folder = os.path.join(out, "history")
            history_of(folder, self.CLEAN)
            for args in (("checkout", "-q", "-b", "elsewhere"), ("commit", "-q", "--allow-empty", "-m", "Deploy through Portainer"), ("checkout", "-q", "-")):
                subprocess.run(["git", "-C", folder, *args], check=True, env=GIT_ENV, capture_output=True)
            return folder
        code, out, _ = self.gate(history=make)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"history-message\s+[0-9a-f]{8}: the message of this commit holds nginx/stack \(1\)")

    def test_the_message_of_a_merge_is_read_too(self):
        def make(out):
            folder = os.path.join(out, "history")
            history_of(folder, self.CLEAN)
            merge_into(folder, {})
            subprocess.run(["git", "-C", folder, "commit", "-q", "--amend", "-m", "Merge the Portainer stack"], check=True, env=GIT_ENV, capture_output=True)
            return folder
        code, out, _ = self.gate(history=make)
        self.assertEqual(code, 1, out)
        self.assertRegex(out, r"history-message\s+[0-9a-f]{8}: the message of this commit holds nginx/stack \(1\)")

    def test_a_secret_of_a_kind_that_the_kept_list_names_for_that_file_is_allowed_in_its_history_with_no_count(self):
        commits = self.CLEAN + [{"pub/a.cpp": "host 8.8.8.8\n"}, {"pub/a.cpp": "host 8.8.4.4\n"}, {"pub/a.cpp": "v3\n"}]
        code, out, _ = self.gate(history=self.history(commits))
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("history-secret"), 2)
        for kept in (["pub/b.cpp | ipv4=1"], ["pub/a.cpp | local-path=1"]):
            self.assertEqual(self.gate(history=self.history(commits), kept=kept)[0], 1, kept)
        code, out, _ = self.gate(history=self.history(commits), kept=["pub/a.cpp | ipv4=1 | the history only"])
        self.assertEqual(code, 0, out)
        self.assertNotIn("nothing needs", out, "the history needed the line, though the tree does not")
        code, out, _ = self.gate(history=self.history(self.CLEAN), kept=["pub/a.cpp | ipv4=1"])
        self.assertIn("nothing needs (delete it): pub/a.cpp | ipv4=1", out)


class TheRealRepository(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.allow = classify.read_list(os.path.join(EXPORT, "allowlist.txt"))
        cls.private = classify.read_list(os.path.join(EXPORT, "private.txt"))
        cls.pub, cls.priv, _n, _b, _a, _p = classify.classify(tracked_in_repo(), cls.allow, cls.private)

    def test_no_public_file_is_of_a_forbidden_class_and_every_class_has_private_files(self):
        self.assertEqual([(f, check_export.forbidden_kind(classify.public_name(f))) for f in self.pub if check_export.forbidden_kind(classify.public_name(f))], [])
        for kind, rx in check_export.FORBIDDEN_PATHS.items():
            self.assertTrue([f for f in self.priv if rx.search(f)], "no private file is of the class %s: it is a dead pattern" % kind)

    def test_the_kept_list_reads_and_every_line_names_a_public_file(self):
        kept = check_export.read_kept(check_export.KEPT_FILE)
        self.assertGreater(len(kept), 0)
        public = [classify.public_name(f) for f in self.pub]
        for pattern, rx, kinds in kept:
            self.assertTrue([f for f in public if rx.match(f)], "the kept list names %s, which is no public file" % pattern)


if __name__ == "__main__":
    unittest.main()
