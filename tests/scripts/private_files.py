"""The private files that a public test may read when they are there (the helper of the tests of tests/scripts; export/README.md, "The hooks").

The public tree is the game, its pages and their tests: it has no game server, no site, no image and no stack. A test that is public holds a rule of the game and runs in both trees. Some of those
tests also compare the public file with a private one (the front page, the match pages, the Dockerfile, the web server's configuration): that comparison is a part of a rule whose other half is
private, and in a tree without the private file it is skipped, with the file's name as the reason, by whichever of these says so:

    private_text("web", "lobby.html")        the text of the file, or None when this tree has no such file (the caller decides what a missing file means)
    needs("web/lobby.html", "Dockerfile")    a decorator for a test or a class: skipped, with the names of the files that are not here as its reason, when any of them is not in this tree
    require("web", "lobby.html")             the text of the file, or the skip of the test that asks for it (a call inside a test)
    present("web/lobby.html")                whether the file is here

A skip is allowed only where the checked thing is the private file itself. A rule of a public file is checked in the public tree: a test that holds both is split in two, the first of which needs
nothing private.
"""
import os
import unittest

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _parts(path):
    return path.split("/")


def present(path):
    """Whether this tree has the file at `path` (relative to the repository root, written with slashes)"""
    return os.path.isfile(os.path.join(REPO, *_parts(path)))


def private_text(*parts):
    """The text of the file at `parts` (relative to the repository root: private_text("web", "lobby.html")), or None when this tree does not have it"""
    path = os.path.join(REPO, *parts)
    if not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as f:
        return f.read()


def _missing(paths):
    return [p for p in paths if not present(p)]


def reason(missing):
    return "not in this tree (private files): " + ", ".join(missing)


def needs(*paths):
    """A decorator for a test method or a class: it runs only in a tree that has all of `paths` (written with slashes, relative to the repository root)"""
    missing = _missing(paths)
    return unittest.skipIf(bool(missing), reason(missing))


def require(*parts):
    """The text of the file at `parts`, or, in a tree that has no such file, the skip of the test that is running (raise unittest.SkipTest)"""
    text = private_text(*parts)
    if text is None:
        raise unittest.SkipTest(reason(["/".join(parts)]))
    return text
