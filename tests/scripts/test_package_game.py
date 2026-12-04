#!/usr/bin/env python3
"""Tests of the packaging tool (tools/package_game.py, docs/DOWNLOAD_AND_CLIENT.md; run by ./run_tests.sh --fast and by the CI):

  the download of each system   what goes in (the data, the license, the program and its libraries, the license text of each library), what never does (the original program, a file that no pattern
                                names, a hidden file, a link, a file that git does not track, a file whose first bytes are not what its name says), the layout, the refusals (no program, no
                                archive, a build of another version, a library with no license text), a dry run that makes nothing, the same bytes from the same files
  the macOS app                 (on a Mac) a real program that needs a library of its own is packaged, signed and run after its library is gone, universal files included
  the Linux download            the libraries that ldd names and the system's own left out, and (on Linux) a real program that needs a library of its own, run through the launcher
  the list of a release         SHA256SUMS and latest.json: the checksums, the fields, the refusals
  the check of a download       what a release does with each download: unpack it, look at the files (links, first bytes, license texts), start it from another folder, and hold it to writing
                                nothing into the package
  the packaged game             the real game of this build, packaged for this system and started from another folder with no data there: it finds its data in the package, draws a page and
                                writes nothing into the package

Windows cannot be packaged or run on the other systems' machines in full (the zip is made by the same code on any system, and its layout is tested here; the real run is the release workflow's).
"""
import hashlib
import io
import json
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
import unittest.mock
import zipfile

REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
TOOL = os.path.join(REPO, "tools", "package_game.py")
sys.path.insert(0, os.path.join(REPO, "tools"))
import package_game as pg  # noqa: E402

WINDOWS = sys.platform == "win32"
MAC = sys.platform == "darwin"
CC = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))


MP3_START = b"ID3\x04\x00\x00\x00\x00\x00\x00"
TTF_START = b"\x00\x01\x00\x00"
PNG_START = b"\x89PNG\r\n\x1a\n"
PROGRAM_BYTES = b"MZ\x90\x00 this was a Windows program"


def made_up_bytes(name):
    """Bytes for a made-up data file that start the way its kind does (an .mp3 with an ID3 tag, a .ttf with a font header, a .png with the signature)."""
    kind = name.rsplit(".", 1)[-1].lower()
    start = {"mp3": MP3_START, "ttf": TTF_START, "png": PNG_START}.get(kind, b"")
    return start + ("data " + name).encode("utf-8")


def make_licenses(folder, families=("SDL2", "SDL2_ttf", "freetype", "harfbuzz", "antsfake", "one", "two")):
    """A folder of license texts in the layout that --licenses reads: FOLDER/LIBRARY/LICENSE.txt."""
    for family in families:
        write(os.path.join(folder, family, "LICENSE.txt"), "the license text of %s\n" % family)


def make_source(root, version="1.2.3"):
    """A small source tree: the files that a download takes, and files that it must not take (the original program, notes, hidden files, a file of another kind in a data folder)."""
    write(os.path.join(root, "VERSION"), version + "\n")
    write(os.path.join(root, "LICENSE"), "license\n")
    write(os.path.join(root, "THIRD_PARTY_NOTICES.md"), "notices\n")
    os.makedirs(os.path.join(root, "web", "app"), exist_ok=True)
    shutil.copyfile(os.path.join(REPO, "web", "app", "icon-512.png"), os.path.join(root, "web", "app", "icon-512.png"))
    for name in ("ants.chd", "INTRO.MID", "INTRO.mp3", "LibreFranklin-Medium.ttf", "LibreFranklin-Black.ttf", "LibreFranklin-OFL.txt"):
        write(os.path.join(root, "Original-Ants", name), made_up_bytes(name))
    for name in ("TREASURE.LVL", "TINY.LVL"):
        write(os.path.join(root, "Original-Ants", "Maps", name), "map " + name)
    for name in ("hud_art.txt", "sheet_1x.png", "sheet_3x.png", "LibreBaskerville-Regular.ttf", "LibreBaskerville-OFL.txt"):
        write(os.path.join(root, "assets", "hud_art", name), made_up_bytes(name))
    for planted in ("Original-Ants/Ants.exe", "Original-Ants/ants.exe.c", "Original-Ants/notes.txt", "Original-Ants/.DS_Store", "Original-Ants/._INTRO.MID", "Original-Ants/Maps/readme.txt",
                    "assets/hud_art/draft.psd", "assets/other/extra.png", "docs/legacy/Ants.exe.c"):
        write(os.path.join(root, planted), "must not be packaged")


def make_build(build, version="1.2.3", build_id="abc1234", os_name="windows", program=b"MZ-fake-program"):
    write(os.path.join(build, "generated", "build_id.cpp"), 'namespace ants {\nconst std::string_view BUILD_ID = "%s";\n}\n' % build_id)
    write(os.path.join(build, "generated", "ants_app", "version.hpp"), 'inline constexpr std::string_view VERSION_STRING = "v%s";\n' % version)
    name = "ants.exe" if os_name == "windows" else "ants"
    write(os.path.join(build, "src", "ants_app", name), program)
    if os_name == "windows":
        write(os.path.join(build, "src", "ants_app", "SDL2.dll"), "dll one")
        write(os.path.join(build, "src", "ants_app", "SDL2_ttf.dll"), "dll two")


def run_tool(*args, env=None):
    return subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, text=True, env=env)


EXPECTED_DATA = {
    "Original-Ants/ants.chd", "Original-Ants/INTRO.MID", "Original-Ants/INTRO.mp3", "Original-Ants/LibreFranklin-Medium.ttf", "Original-Ants/LibreFranklin-Black.ttf",
    "Original-Ants/LibreFranklin-OFL.txt", "Original-Ants/Maps/TREASURE.LVL", "Original-Ants/Maps/TINY.LVL", "assets/hud_art/hud_art.txt", "assets/hud_art/sheet_1x.png",
    "assets/hud_art/sheet_3x.png", "assets/hud_art/LibreBaskerville-Regular.ttf", "assets/hud_art/LibreBaskerville-OFL.txt", "LICENSE", "THIRD_PARTY_NOTICES.md",
}


# The Windows download carries SDL2 and SDL2_ttf, and SDL2_ttf has FreeType and HarfBuzz inside it: a text for each
WINDOWS_LICENSES = {"licenses/%s/LICENSE.txt" % family for family in ("SDL2", "SDL2_ttf", "freetype", "harfbuzz")}


class Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "source")
        self.build = os.path.join(self.tmp.name, "build")
        self.out = os.path.join(self.tmp.name, "dist")
        self.licenses = os.path.join(self.tmp.name, "license-texts")
        make_source(self.root)
        make_licenses(self.licenses)

    def package(self, os_name, *extra, env=None, licenses=True):
        more = ["--licenses", self.licenses] if licenses else []
        return run_tool("package", "--os", os_name, "--repo", self.root, "--build-dir", self.build, "--out", self.out, *more, *extra, env=env)


class TheWindowsDownload(Folders):
    def setUp(self):
        super().setUp()
        make_build(self.build, os_name="windows")

    def make(self):
        result = self.package("windows")
        self.assertEqual(result.returncode, 0, result.stderr)
        return os.path.join(self.out, "Ants-1.2.3-windows-x86_64.zip")

    def test_the_zip_holds_the_program_the_dlls_the_data_and_the_notices_in_one_folder(self):
        with zipfile.ZipFile(self.make()) as z:
            names = {n[len("Ants-1.2.3/"):] for n in z.namelist()}
            self.assertTrue(all(n.startswith("Ants-1.2.3/") for n in z.namelist()))
        self.assertEqual(names, EXPECTED_DATA | WINDOWS_LICENSES | {"AntsRemake.exe", "SDL2.dll", "SDL2_ttf.dll", "README.txt"})

    def test_the_original_program_a_hidden_file_and_a_file_that_no_pattern_names_never_get_in(self):
        with zipfile.ZipFile(self.make()) as z:
            data = b"".join(z.read(n) for n in z.namelist())
            names = [n.lower() for n in z.namelist()]
        planted = ("/ants.exe", "ants.exe.c", ".ds_store", "/._", "original-ants/notes.txt", "original-ants/maps/readme.txt", ".psd", "extra.png", "legacy")
        self.assertFalse([n for n in names if any(p in n for p in planted)], names)
        self.assertNotIn(b"must not be packaged", data)

    def test_the_program_is_marked_to_run_and_the_files_are_not(self):
        with zipfile.ZipFile(self.make()) as z:
            mode = {i.filename: (i.external_attr >> 16) & 0o777 for i in z.infolist()}
        self.assertEqual(mode["Ants-1.2.3/AntsRemake.exe"], 0o755)
        self.assertEqual(mode["Ants-1.2.3/Original-Ants/ants.chd"], 0o644)

    def test_two_runs_on_the_same_files_make_the_same_bytes(self):
        env = dict(os.environ, SOURCE_DATE_EPOCH="1700000000")
        self.assertEqual(self.package("windows", env=env).returncode, 0)
        first = pg.sha256_of(pg.Path(self.out) / "Ants-1.2.3-windows-x86_64.zip")
        shutil.rmtree(self.out)
        self.assertEqual(self.package("windows", env=env).returncode, 0)
        self.assertEqual(pg.sha256_of(pg.Path(self.out) / "Ants-1.2.3-windows-x86_64.zip"), first)

    def test_the_file_beside_it_says_which_build_this_is_and_the_version_is_the_files(self):
        self.make()
        with open(os.path.join(self.out, "Ants-1.2.3-windows-x86_64.zip.package.json"), encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"version": "1.2.3", "build_id": "abc1234", "os": "windows", "arch": "x86_64", "name": "Ants-1.2.3-windows-x86_64.zip"})

    def test_a_build_of_another_version_a_folder_with_no_program_and_a_tree_without_its_archive_make_nothing(self):
        make_build(self.build, version="1.2.2")
        self.assertNotEqual(self.package("windows").returncode, 0)
        make_build(self.build)
        os.remove(os.path.join(self.build, "src", "ants_app", "ants.exe"))
        self.assertNotEqual(self.package("windows").returncode, 0)
        make_build(self.build)
        os.remove(os.path.join(self.root, "Original-Ants", "ants.chd"))
        result = self.package("windows")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ants.chd", result.stderr)
        self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))


    @unittest.skipIf(WINDOWS, "a link needs a privilege on Windows")
    def test_a_link_in_a_data_folder_is_never_followed_and_never_packaged(self):
        link = os.path.join(self.root, "Original-Ants", "INTRO.mp3")
        os.remove(link)
        os.symlink("Ants.exe", link)                                                       # (to the planted stand-in for the original program: a file whose name is on no list but whose bytes must not ride along)
        with zipfile.ZipFile(self.make()) as z:
            names = z.namelist()
            data = b"".join(z.read(n) for n in names)
        self.assertNotIn("Ants-1.2.3/Original-Ants/INTRO.mp3", names)
        self.assertNotIn(b"must not be packaged", data)

    def test_a_file_whose_first_bytes_are_not_what_its_name_says_is_refused_and_no_program_gets_in_under_a_data_name(self):
        elf, script = b"\x7fELF\x02\x01\x01", b"#!/bin/sh\nexit 0\n"
        wrong = (("Original-Ants/INTRO.mp3", PROGRAM_BYTES), ("Original-Ants/INTRO.mp3", b"just some text"), ("Original-Ants/LibreFranklin-Black.ttf", PROGRAM_BYTES),
                 ("Original-Ants/LibreFranklin-Medium.ttf", b"just some text"), ("assets/hud_art/sheet_1x.png", b"just some text"), ("assets/hud_art/sheet_3x.png", PNG_START + b"x" * 8 + b"MZ"),
                 ("Original-Ants/Maps/TINY.LVL", PROGRAM_BYTES), ("Original-Ants/LibreFranklin-OFL.txt", elf), ("assets/hud_art/hud_art.txt", script), ("LICENSE", PROGRAM_BYTES))
        for rel, content in wrong:
            with self.subTest(file=rel, starts=content[:4]):
                write(os.path.join(self.root, rel), content)
                result = self.package("windows")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(rel, result.stderr)
                self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))
                make_source(self.root)
        write(os.path.join(self.root, "Original-Ants", "INTRO.mp3"), b"\xff\xfb\x90\x00 an audio frame, no tag")
        self.make()                                                                         # (the other start that an MP3 file has)

    @unittest.skipUnless(shutil.which("git"), "needs git")
    def test_in_a_git_checkout_only_the_files_that_git_tracks_are_packaged(self):
        local = ("Original-Ants/EXTRA.mp3", "Original-Ants/Maps/LOCAL.LVL")                   # (a file that a pattern names and that only this machine has)
        for rel in local:
            write(os.path.join(self.root, rel), made_up_bytes(rel))
        with zipfile.ZipFile(self.make()) as z:
            plain = {n[len("Ants-1.2.3/"):] for n in z.namelist()}
        self.assertTrue(set(local) <= plain)                                                # (a tree that is no checkout: the names decide)
        shutil.rmtree(self.out)
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", self.root], check=True, env=env)
        subprocess.run(["git", "-C", self.root, "add", "--", *sorted(EXPECTED_DATA)], check=True, env=env)
        with zipfile.ZipFile(self.make()) as z:
            names = {n[len("Ants-1.2.3/"):] for n in z.namelist()}
        self.assertEqual(names, EXPECTED_DATA | WINDOWS_LICENSES | {"AntsRemake.exe", "SDL2.dll", "SDL2_ttf.dll", "README.txt"})

    def test_every_library_has_the_text_of_its_license_in_the_download_and_so_has_what_sdl2_ttf_carries_inside_it(self):
        with zipfile.ZipFile(self.make()) as z:
            for name in WINDOWS_LICENSES:
                self.assertIn("the license text of", z.read("Ants-1.2.3/" + name).decode("utf-8"), name)

    def test_a_library_with_no_license_text_stops_the_packaging_and_the_text_of_a_library_that_is_not_carried_is_left_out(self):
        shutil.rmtree(os.path.join(self.licenses, "harfbuzz"))
        result = self.package("windows")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("harfbuzz", result.stderr)
        self.assertFalse(os.path.exists(self.out) and os.listdir(self.out))
        result = self.package("windows", licenses=False)                                    # (none given: the program's own folder has none either)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SDL2", result.stderr)

    def test_the_runtime_of_the_program_is_in_the_file_beside_the_download_and_in_the_list_of_the_release(self):
        for runtime in ("static", "dynamic"):
            shutil.rmtree(self.out, ignore_errors=True)
            self.assertEqual(self.package("windows", "--runtime", runtime).returncode, 0)
            listed = run_tool("manifest", "--dir", self.out)
            self.assertEqual(listed.returncode, 0, listed.stderr)
            with open(os.path.join(self.out, "latest.json"), encoding="utf-8") as f:
                self.assertEqual([entry["runtime"] for entry in json.load(f)["files"]], [runtime])
            self.assertEqual("Visual C++" in listed.stdout, runtime == "dynamic")            # (the first reader of the run sees which download needs it)
        self.assertNotEqual(self.package("windows", "--runtime", "sometimes").returncode, 0)
        make_build(self.build, os_name="linux")
        self.assertNotEqual(self.package("linux", "--runtime", "static").returncode, 0)     # (a runtime of a Windows program says nothing about another system's)


class TheDryRun(Folders):
    def test_it_lists_the_files_of_every_system_and_makes_nothing_even_where_nothing_is_built(self):
        for os_name, program in (("windows", "AntsRemake.exe"), ("macos", "Ants.app/Contents/MacOS/ants"), ("linux", "Ants-1.2.3/bin/ants")):
            result = self.package(os_name, "--dry-run")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(program, result.stdout)
            self.assertIn("Original-Ants/ants.chd", result.stdout)
            self.assertNotIn("Ants.exe", result.stdout.replace("AntsRemake.exe", ""))
            self.assertFalse(os.path.exists(self.out))

    def test_it_lists_what_the_real_run_makes(self):
        make_build(self.build, os_name="windows")
        listed = {line.split()[0] for line in self.package("windows", "--dry-run").stdout.splitlines() if line.startswith("  Ants-1.2.3/")}
        self.assertEqual(self.package("windows").returncode, 0)
        with zipfile.ZipFile(os.path.join(self.out, "Ants-1.2.3-windows-x86_64.zip")) as z:
            self.assertEqual(listed, set(z.namelist()))


class TheGuards(unittest.TestCase):
    def test_a_file_that_the_game_does_not_read_from_its_data_folders_is_refused(self):
        pg.check_data_names(["Original-Ants/ants.chd", "Original-Ants/Maps/TINY.LVL", "assets/hud_art/sheet_1x.png", "AntsRemake.exe", "bin/ants", "lib/libSDL2-2.0.so.0"])
        for bad in ("Original-Ants/Ants.exe", "ants.EXE", "Ants.app/Contents/Ants.exe", "Original-Ants/notes.txt", "Original-Ants/Maps/sub/TINY.LVL", "assets/other.png", "assets/hud_art/a.psd"):
            with self.assertRaises(pg.PackageError, msg=bad):
                pg.check_data_names([bad])

    def test_a_license_text_goes_in_a_folder_of_its_library_and_nowhere_else(self):
        pg.check_data_names(["licenses/SDL2/LICENSE.txt", "licenses/freetype/FTL.TXT", "licenses/libsdl2-2.0-0/copyright"])
        for bad in ("licenses/LICENSE.txt", "licenses/SDL2/sub/LICENSE.txt", "licenses/SDL2/Ants.exe", "licenses/.hidden/LICENSE.txt", "licenses/SDL2/.DS_Store"):
            with self.assertRaises(pg.PackageError, msg=bad):
                pg.check_data_names([bad])

    @unittest.skipIf(WINDOWS, "a link needs a privilege on Windows")
    def test_a_link_is_refused_where_the_files_lie_on_disk_whatever_it_points_to(self):
        with tempfile.TemporaryDirectory() as tmp:
            write(os.path.join(tmp, "Original-Ants", "ants.chd"), "data")
            write(os.path.join(tmp, "elsewhere.mp3"), MP3_START + b"x")
            pg.check_data_names(["Original-Ants/ants.chd"], pg.Path(tmp))
            os.symlink(os.path.join(tmp, "elsewhere.mp3"), os.path.join(tmp, "Original-Ants", "INTRO.mp3"))
            pg.check_data_names(["Original-Ants/INTRO.mp3"])                                 # (the names alone are fine: it is the disk that tells)
            with self.assertRaises(pg.PackageError):
                pg.check_data_names(["Original-Ants/INTRO.mp3"], pg.Path(tmp))
            self.assertEqual(pg.folder_links(pg.Path(tmp)), ["Original-Ants/INTRO.mp3"])
            self.assertNotIn("Original-Ants/INTRO.mp3", [rel for _, rel in pg.folder_files(pg.Path(tmp))])

    def test_the_first_bytes_of_a_file_must_be_what_its_name_says_and_never_a_program(self):
        with tempfile.TemporaryDirectory() as tmp:
            def checks(rel, content):
                write(os.path.join(tmp, rel), content)
                try:
                    pg.check_content(pg.Path(tmp) / rel, rel)
                except pg.PackageError:
                    return False
                return True
            for rel, content in (("a.mp3", MP3_START), ("a.mp3", b"\xff\xfb\x90"), ("a.ttf", TTF_START), ("a.ttf", b"OTTO"), ("a.otf", b"OTTO"), ("a.png", PNG_START), ("a.LVL", b"\x08\x00\x00\x00"), ("a.txt", b"text")):
                self.assertTrue(checks(rel, content), (rel, content))
            for rel, content in (("a.mp3", b"text"), ("a.mp3", b"\xff\x00"), ("a.ttf", b"text"), ("a.png", b"text"), ("a.png", PROGRAM_BYTES), ("a.LVL", PROGRAM_BYTES), ("a.txt", b"\x00\x00MZ"),
                                 ("a.dat", b"\x7fELF"), ("a.dat", b"\xcf\xfa\xed\xfe"), ("a.dat", b"#!/bin/sh\n"), ("a.mp3", MP3_START + b"MZ")):
                self.assertFalse(checks(rel, content), (rel, content))

    def test_the_real_data_of_this_repository_passes_its_own_guard_and_holds_what_the_game_needs(self):
        files = pg.data_files(pg.Path(REPO))
        names = {rel for _, rel in files}
        pg.check_data_names(names, pg.Path(REPO))                                             # (the names, the links and the first bytes of the real files)
        for needed in ("Original-Ants/ants.chd", "Original-Ants/Maps/TREASURE.LVL", "Original-Ants/INTRO.MID", "assets/hud_art/hud_art.txt"):
            self.assertIn(needed, names)
        self.assertTrue(all(os.path.isfile(src) for src, _ in files))


class TheLinuxDownload(Folders):
    LDD = """\tlinux-vdso.so.1 (0x00007ffd1)
\tlibSDL2-2.0.so.0 => /l/libSDL2-2.0.so.0 (0x00007f1)
\tlibSDL2_ttf-2.0.so.0 => /l/libSDL2_ttf-2.0.so.0 (0x00007f2)
\tlibfreetype.so.6 => /l/libfreetype.so.6 (0x00007f3)
\tlibharfbuzz.so.0 => /l/libharfbuzz.so.0 (0x00007f4)
\tlibdecor-0.so.0 => /l/libdecor-0.so.0 (0x00007f5)
\tlibXss.so.1 => /l/libXss.so.1 (0x00007f6)
\tlibX11.so.6 => /l/libX11.so.6 (0x00007f7)
\tlibpulse.so.0 => /l/libpulse.so.0 (0x00007f8)
\tlibsndfile.so.1 => /l/libsndfile.so.1 (0x00007f9)
\tlibstdc++.so.6 => /l/libstdc++.so.6 (0x00007fa)
\tlibm.so.6 => /l/libm.so.6 (0x00007fb)
\tlibc.so.6 => /l/libc.so.6 (0x00007fc)
\tlibGL.so.1 => /l/libGL.so.1 (0x00007fd)
\t/lib64/ld-linux-x86-64.so.2 (0x00007fe)
"""
    NEEDS = {
        "program": ["libSDL2-2.0.so.0", "libSDL2_ttf-2.0.so.0", "libstdc++.so.6", "libm.so.6", "libc.so.6"],
        "/l/libSDL2-2.0.so.0": ["libpulse.so.0", "libX11.so.6", "libdecor-0.so.0", "libXss.so.1", "libGL.so.1", "libc.so.6"],
        "/l/libSDL2_ttf-2.0.so.0": ["libfreetype.so.6", "libharfbuzz.so.0", "libSDL2-2.0.so.0"],
        "/l/libharfbuzz.so.0": ["libfreetype.so.6", "libc.so.6"],
        "/l/libpulse.so.0": ["libsndfile.so.1"],
    }

    def libraries(self, ldd=LDD, needs=NEEDS):
        return [name for name, _ in pg.linux_libraries(pg.Path("program"), ldd, lambda file: needs.get(str(file), []))]

    def test_the_libraries_are_what_the_program_needs_that_a_desktop_may_not_have_and_the_systems_own_are_followed_no_further(self):
        # SDL's sound server client is the system's, and so is what that needs (libsndfile): never carried; the C library, the compiler's runtime, OpenGL and X11 are the system's; freetype,
        # harfbuzz, libdecor and libXss are not
        self.assertEqual(self.libraries(), ["libSDL2-2.0.so.0", "libSDL2_ttf-2.0.so.0", "libXss.so.1", "libdecor-0.so.0", "libfreetype.so.6", "libharfbuzz.so.0"])

    def test_a_library_that_this_machine_does_not_have_stops_the_packaging(self):
        with self.assertRaises(pg.PackageError):
            self.libraries(ldd="\tlibSDL2_ttf-2.0.so.0 => /l/libSDL2_ttf-2.0.so.0 (0x1)\n")
        with self.assertRaises(pg.PackageError):
            self.libraries(ldd=self.LDD + "\tlibmissing.so.1 => not found\n", needs=dict(self.NEEDS, program=self.NEEDS["program"] + ["libmissing.so.1"]))

    def test_the_tar_has_one_folder_modes_and_the_same_bytes_for_the_same_files(self):
        folder = os.path.join(self.tmp.name, "folder")
        write(os.path.join(folder, "ants"), "#!/bin/sh\n")
        os.chmod(os.path.join(folder, "ants"), 0o755)
        write(os.path.join(folder, "Original-Ants", "ants.chd"), "data")
        write(os.path.join(folder, "bin", "ants"), "elf")
        os.chmod(os.path.join(folder, "bin", "ants"), 0o755)
        made = []
        for n in range(2):
            target = os.path.join(self.tmp.name, "a%d.tar.gz" % n)
            pg.targz_folder(pg.Path(folder), "Ants-1.2.3", pg.Path(target), 1700000000, {"ants", "bin/ants"})
            made.append(target)
        self.assertEqual(pg.sha256_of(pg.Path(made[0])), pg.sha256_of(pg.Path(made[1])))
        with tarfile.open(made[0]) as tar:
            members = {m.name: m for m in tar.getmembers()}
        self.assertEqual(sorted(members), ["Ants-1.2.3", "Ants-1.2.3/Original-Ants", "Ants-1.2.3/Original-Ants/ants.chd", "Ants-1.2.3/ants", "Ants-1.2.3/bin", "Ants-1.2.3/bin/ants"])
        self.assertEqual(members["Ants-1.2.3/bin/ants"].mode, 0o755)
        self.assertEqual(members["Ants-1.2.3/Original-Ants/ants.chd"].mode, 0o644)
        self.assertEqual((members["Ants-1.2.3/ants"].uid, members["Ants-1.2.3/ants"].uname), (0, ""))

    @unittest.skipUnless(sys.platform.startswith("linux") and CC, "needs Linux, ldd and a C compiler")
    def test_a_real_program_that_needs_a_library_of_its_own_runs_from_the_download_when_the_library_is_gone(self):
        libs = os.path.join(self.tmp.name, "mylibs")
        write(os.path.join(libs, "fake.c"), 'int fake_value(void) { return 42; }\n')
        write(os.path.join(libs, "main.c"), '#include <stdio.h>\nint fake_value(void);\nint main(void) { printf("fake %d\\n", fake_value()); return 0; }\n')
        subprocess.run([CC, "-shared", "-fPIC", "-o", os.path.join(libs, "libantsfake.so"), os.path.join(libs, "fake.c")], check=True)
        make_build(self.build, os_name="linux")
        program = os.path.join(self.build, "src", "ants_app", "ants")
        self.assertTrue(shutil.which("readelf") or shutil.which("objdump"))
        subprocess.run([CC, "-o", program, os.path.join(libs, "main.c"), "-L" + libs, "-lantsfake", "-Wl,-rpath," + libs], check=True)
        full = self.package("linux")                                                           # (both packagings are made while the library is still where the program finds it)
        self.assertEqual(full.returncode, 0, full.stderr)
        with tarfile.open(os.path.join(self.out, "Ants-1.2.3-linux-%s.tar.gz" % pg.normal_arch("linux", os.uname().machine))) as tar:
            self.assertIn("Ants-1.2.3/lib/libantsfake.so", tar.getnames())
            self.assertIn("Ants-1.2.3/licenses/antsfake/LICENSE.txt", tar.getnames())            # (the library of its own has its license text, the system's libc and loader are not carried)
        result = self.package("linux", "--stage-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        stage = os.path.join(self.out, "stage-linux", "Ants-1.2.3")
        self.assertEqual(os.listdir(os.path.join(stage, "lib")), ["libantsfake.so"])             # (the library of its own, and none of the system's: not libc)
        self.assertEqual(os.listdir(os.path.join(stage, "licenses")), ["antsfake"])
        shutil.rmtree(libs)
        run = subprocess.run([os.path.join(stage, "ants")], capture_output=True, text=True, cwd=self.tmp.name)
        self.assertEqual((run.returncode, run.stdout), (0, "fake 42\n"), run.stderr)


@unittest.skipUnless(MAC and CC and shutil.which("install_name_tool") and shutil.which("codesign"), "needs a Mac with its developer tools")
class TheMacApp(Folders):
    def compile_pair(self, archs):
        libs = os.path.join(self.tmp.name, "mylibs")
        write(os.path.join(libs, "one.c"), "int one_value(void) { return 40; }\n")
        write(os.path.join(libs, "two.c"), "int one_value(void);\nint two_value(void) { return one_value() + 2; }\n")
        write(os.path.join(libs, "main.c"), '#include <stdio.h>\nint two_value(void);\nint main(void) { printf("fake %d\\n", two_value()); return 0; }\n')
        flags = [f for arch in archs for f in ("-arch", arch)]
        # one library by its absolute name, one by @rpath (with the run path in the program) that itself needs the first through @loader_path: the two ways that Homebrew and SDL's own builds name theirs
        subprocess.run([CC, *flags, "-dynamiclib", "-o", os.path.join(libs, "libone.dylib"), "-install_name", "@loader_path/libone.dylib", os.path.join(libs, "one.c")], check=True)
        subprocess.run([CC, *flags, "-dynamiclib", "-o", os.path.join(libs, "libtwo.dylib"), "-install_name", "@rpath/libtwo.dylib", os.path.join(libs, "two.c"), "-L" + libs, "-lone"], check=True)
        make_build(self.build, os_name="macos")
        program = os.path.join(self.build, "src", "ants_app", "ants")
        subprocess.run([CC, *flags, "-o", program, os.path.join(libs, "main.c"), "-L" + libs, "-ltwo", "-Wl,-rpath," + libs], check=True)
        return libs, program

    def test_a_program_with_libraries_of_its_own_is_bundled_signed_and_runs_after_they_are_gone(self):
        libs, _ = self.compile_pair(["arm64"] if os.uname().machine == "arm64" else ["x86_64"])
        result = self.package("macos", "--stage-only")
        self.assertEqual(result.returncode, 0, result.stderr)
        app = os.path.join(self.out, "stage-macos", "Ants.app")
        self.assertEqual(sorted(os.listdir(os.path.join(app, "Contents", "Frameworks"))), ["libone.dylib", "libtwo.dylib"])
        binary = os.path.join(app, "Contents", "MacOS", "ants")
        listed = subprocess.run(["otool", "-L", binary], capture_output=True, text=True).stdout
        self.assertNotIn(libs, listed)
        self.assertIn("@rpath/libtwo.dylib", listed)
        self.assertEqual(subprocess.run(["codesign", "--verify", "--deep", "--strict", app], capture_output=True).returncode, 0)
        shutil.rmtree(libs)
        run = subprocess.run([binary], capture_output=True, text=True, cwd=self.tmp.name)
        self.assertEqual((run.returncode, run.stdout), (0, "fake 42\n"), run.stderr)

    def test_the_bundle_says_what_it_is_and_has_an_icon_in_the_data_folder_the_game_looks_in(self):
        self.compile_pair(["arm64"] if os.uname().machine == "arm64" else ["x86_64"])
        self.assertEqual(self.package("macos", "--stage-only").returncode, 0)
        app = os.path.join(self.out, "stage-macos", "Ants.app", "Contents")
        with open(os.path.join(app, "Info.plist"), "rb") as f:
            info = plistlib.load(f)
        self.assertEqual((info["CFBundleExecutable"], info["CFBundleShortVersionString"], info["CFBundleIdentifier"]), ("ants", "1.2.3", pg.BUNDLE_ID))
        self.assertTrue(os.path.isfile(os.path.join(app, "MacOS", info["CFBundleExecutable"])))
        with open(os.path.join(app, "Resources", info["CFBundleIconFile"] + ".icns"), "rb") as f:
            icon = f.read()
        self.assertEqual(icon[:4], b"icns")
        self.assertEqual(int.from_bytes(icon[4:8], "big"), len(icon))
        self.assertTrue(os.path.isfile(os.path.join(app, "Resources", "Original-Ants", "ants.chd")))

    def test_a_universal_program_keeps_both_architectures_in_the_program_and_in_its_libraries(self):
        self.compile_pair(["arm64", "x86_64"])
        self.assertEqual(self.package("macos", "--stage-only").returncode, 0)
        app = os.path.join(self.out, "stage-macos", "Ants.app", "Contents")
        for part in ("MacOS/ants", "Frameworks/libone.dylib", "Frameworks/libtwo.dylib"):
            self.assertEqual(pg.macos_architectures(pg.Path(app) / part), ["arm64", "x86_64"], part)
        shutil.rmtree(os.path.join(self.tmp.name, "mylibs"))
        for command in ([os.path.join(app, "MacOS", "ants")], ["arch", "-x86_64", os.path.join(app, "MacOS", "ants")]):
            run = subprocess.run(command, capture_output=True, text=True, cwd=self.tmp.name)
            if "-x86_64" in command and run.returncode != 0 and "Bad CPU type" in run.stderr:
                continue                                                                           # (a Mac without Rosetta cannot run that half)
            self.assertEqual((run.returncode, run.stdout), (0, "fake 42\n"), run.stderr)

    def test_a_library_that_lacks_an_architecture_of_the_program_stops_the_packaging(self):
        libs, _ = self.compile_pair(["arm64", "x86_64"])
        thin = os.path.join(libs, "libtwo.thin")
        subprocess.run(["lipo", os.path.join(libs, "libtwo.dylib"), "-thin", "arm64", "-output", thin], check=True)
        os.replace(thin, os.path.join(libs, "libtwo.dylib"))
        result = self.package("macos", "--stage-only")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("libtwo.dylib", result.stderr)

    def test_the_disk_image_is_made_and_holds_the_app_and_the_way_to_the_applications_folder(self):
        self.compile_pair(["arm64"] if os.uname().machine == "arm64" else ["x86_64"])
        self.assertEqual(self.package("macos").returncode, 0)
        image = [n for n in os.listdir(self.out) if n.endswith(".dmg")]
        self.assertEqual(len(image), 1)
        self.assertEqual(subprocess.run(["hdiutil", "verify", os.path.join(self.out, image[0])], capture_output=True).returncode, 0)
        self.assertTrue(image[0].startswith("Ants-1.2.3-macos-"))


class TheLicenses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def path(self, *parts):
        return os.path.join(self.tmp.name, *parts)

    def test_one_library_has_one_folder_for_its_license_on_every_system_and_two_libraries_have_two(self):
        same = (("libSDL2-2.0.so.0", "libSDL2-2.0.0.dylib", "libSDL2.dylib", "SDL2.dll", "libSDL2.so"), ("libSDL2_ttf-2.0.so.0", "libSDL2_ttf-2.0.0.dylib", "SDL2_ttf.dll"),
                ("libfreetype.so.6", "libfreetype.6.dylib", "libfreetype.so"), ("libharfbuzz.so.0", "libharfbuzz.0.dylib"))
        for names in same:
            self.assertEqual(len({pg.library_family(name) for name in names}), 1, names)
        every = [name for names in same for name in names] + ["libpng16.so.16", "libz.so.1", "libglib-2.0.so.0", "libXss.so.1"]
        families = {pg.library_family(name) for name in every}
        self.assertEqual(len(families), len(same) + 4)
        self.assertTrue(all(pg.LICENSE_FAMILY.match(family) for family in families), families)

    def test_a_library_that_carries_others_brings_their_licenses_where_it_carries_them_and_only_there(self):
        self.assertEqual(pg.required_families("windows", ["SDL2.dll", "SDL2_ttf.dll"]), ["SDL2", "SDL2_ttf", "freetype", "harfbuzz"])
        self.assertEqual(pg.required_families("macos", ["libSDL2-2.0.0.dylib", "libSDL2_ttf-2.0.0.dylib"]), ["SDL2", "SDL2_ttf", "freetype", "harfbuzz"])
        self.assertEqual(pg.required_families("linux", ["libSDL2_ttf-2.0.so.0"]), ["SDL2_ttf"])               # (a distribution's SDL2_ttf links the two as libraries of their own, which are carried by name)
        self.assertEqual(pg.required_families("windows", ["SDL2.dll"]), ["SDL2"])
        self.assertEqual(pg.required_families("linux", []), [])

    def test_the_text_comes_from_the_folder_that_is_given_first_then_from_the_folder_above_the_library_and_an_empty_file_is_no_text(self):
        keg = self.path("keg")
        write(os.path.join(keg, "lib", "libx.dylib"), "lib")
        write(os.path.join(keg, "COPYING"), "the copying text\n")
        write(os.path.join(keg, "README"), "not a license\n")
        library = pg.Path(keg) / "lib" / "libx.dylib"
        self.assertEqual([name for _, name in pg.find_license_files("x", [library], [])], ["COPYING"])
        write(self.path("given", "x", "LICENSE.txt"), "the given text\n")
        write(self.path("given", "x", "EMPTY.txt"), "")
        found = pg.find_license_files("x", [library], [pg.Path(self.path("given"))])
        self.assertEqual([(name, src.read_text(encoding="utf-8")) for src, name in found], [("LICENSE.txt", "the given text\n")])
        write(self.path("given", "y", "EMPTY.txt"), "")
        self.assertEqual(pg.find_license_files("y", [], [pg.Path(self.path("given"))]), [])                  # (nowhere to look, and a file with nothing in it is no license)
        self.assertEqual(pg.find_license_files("z", [], []), [])

    def test_a_custom_prefix_with_a_licenses_folder_supplies_its_libraries_and_what_sdl2_ttf_carries_inside_it(self):
        prefix = self.path("sdl2")
        sdl = pg.Path(prefix) / "lib" / "libSDL2-2.0.0.dylib"
        ttf = pg.Path(prefix) / "lib" / "libSDL2_ttf-2.0.0.dylib"
        write(str(sdl), "dylib one")
        write(str(ttf), "dylib two")
        make_licenses(os.path.join(prefix, "licenses"), ("SDL2", "SDL2_ttf", "freetype", "harfbuzz"))
        ctx = pg.Context("macos", pg.Path(self.tmp.name), pg.Path(self.tmp.name), pg.Path(self.tmp.name), "1.2.3", "abc1234", "arm64", None, 0)
        libraries = {"libSDL2-2.0.0.dylib": sdl, "libSDL2_ttf-2.0.0.dylib": ttf}
        entries = pg.license_entries(ctx, libraries, "Ants.app/Contents/Resources/")
        self.assertEqual([e.rel for e in entries], [
            "Ants.app/Contents/Resources/licenses/SDL2/LICENSE.txt",
            "Ants.app/Contents/Resources/licenses/SDL2_ttf/LICENSE.txt",
            "Ants.app/Contents/Resources/licenses/freetype/LICENSE.txt",
            "Ants.app/Contents/Resources/licenses/harfbuzz/LICENSE.txt",
        ])
        # Explicit --licenses still takes precedence over the prefix's licenses/ folder
        override = self.path("override")
        write(os.path.join(override, "SDL2", "CUSTOM.txt"), "override text\n")
        ctx_override = pg.Context("macos", pg.Path(self.tmp.name), pg.Path(self.tmp.name), pg.Path(self.tmp.name), "1.2.3", "abc1234", "arm64", None, 0, [pg.Path(override)])
        overridden = {e.rel: e.source for e in pg.license_entries(ctx_override, libraries, "")}
        self.assertIn("licenses/SDL2/CUSTOM.txt", overridden)
        self.assertNotIn("licenses/SDL2/LICENSE.txt", overridden)
        self.assertIn("licenses/harfbuzz/LICENSE.txt", overridden)
        # Missing one carried family still stops packaging
        shutil.rmtree(os.path.join(prefix, "licenses", "harfbuzz"))
        with self.assertRaises(pg.PackageError) as raised:
            pg.license_entries(ctx, libraries, "")
        self.assertIn("harfbuzz", str(raised.exception))

    def test_the_copyright_file_of_the_debian_package_that_owns_a_library_is_its_license_text(self):
        docs = self.path("doc")
        write(os.path.join(docs, "libsdl2-2.0-0", "copyright"), "Copyright of SDL2\n")
        owned = subprocess.CompletedProcess([], 0, "libsdl2-2.0-0:amd64: /usr/lib/x86_64-linux-gnu/libSDL2-2.0.so.0\n", "")
        unowned = subprocess.CompletedProcess([], 1, "", "dpkg-query: no path found matching pattern /opt/x/libx.so\n")
        with unittest.mock.patch.object(pg.shutil, "which", return_value="/usr/bin/dpkg"), unittest.mock.patch.object(pg, "DEBIAN_DOCS", pg.Path(docs)):
            with unittest.mock.patch.object(pg.subprocess, "run", return_value=owned):
                found = pg.debian_copyright(pg.Path("/usr/lib/x86_64-linux-gnu/libSDL2-2.0.so.0"))
            with unittest.mock.patch.object(pg.subprocess, "run", return_value=unowned):
                nobody = pg.debian_copyright(pg.Path("/opt/x/libx.so"))
        self.assertEqual(found, pg.Path(os.path.realpath(os.path.join(docs, "libsdl2-2.0-0", "copyright"))))
        self.assertIsNone(nobody)
        with unittest.mock.patch.object(pg.shutil, "which", return_value=None):
            self.assertIsNone(pg.debian_copyright(pg.Path("/usr/lib/libx.so")))                                    # (no dpkg: another system)

    @unittest.skipUnless(sys.platform.startswith("linux") and shutil.which("dpkg") and shutil.which("ldd"), "needs a Debian system")
    def test_on_a_debian_system_a_real_library_as_ldd_names_it_finds_the_copyright_file_of_its_package(self):
        found_libraries, _ = pg.parse_ldd(subprocess.run(["ldd", os.path.realpath("/bin/sh")], capture_output=True, text=True).stdout)
        libc = dict(found_libraries).get("libc.so.6")                                                   # (ldd's name is the one that a merged /usr may not know as a package's file: /lib/... for /usr/lib/...)
        if libc is None or subprocess.run(["dpkg", "-S", os.path.realpath(libc)], capture_output=True).returncode != 0:
            self.skipTest("the C library is not owned by a package here")
        found = pg.debian_copyright(pg.Path(libc))
        self.assertIsNotNone(found)
        self.assertEqual(found.name, "copyright")
        self.assertGreater(found.stat().st_size, 0)


class TheList(Folders):
    def make_two(self):
        make_build(self.build, os_name="windows")
        self.assertEqual(self.package("windows").returncode, 0)
        shutil.copyfile(os.path.join(self.out, "Ants-1.2.3-windows-x86_64.zip"), os.path.join(self.out, "Ants-1.2.3-linux-x86_64.tar.gz"))
        with open(os.path.join(self.out, "Ants-1.2.3-linux-x86_64.tar.gz.package.json"), "w", encoding="utf-8") as f:
            json.dump({"version": "1.2.3", "build_id": "abc1234", "os": "linux", "arch": "x86_64", "name": "Ants-1.2.3-linux-x86_64.tar.gz"}, f)

    def test_the_sums_are_the_files_sha256_in_the_format_of_sha256sum_and_the_manifest_names_each_file(self):
        self.make_two()
        result = run_tool("manifest", "--dir", self.out)
        self.assertEqual(result.returncode, 0, result.stderr)
        with open(os.path.join(self.out, "SHA256SUMS"), encoding="utf-8") as f:
            lines = f.read().splitlines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            digest, name = line.split("  ")
            with open(os.path.join(self.out, name), "rb") as f:
                self.assertEqual(hashlib.sha256(f.read()).hexdigest(), digest)
        with open(os.path.join(self.out, "latest.json"), encoding="utf-8") as f:
            latest = json.load(f)
        self.assertEqual((latest["version"], latest["build_id"]), ("1.2.3", "abc1234"))
        self.assertEqual([(f["os"], f["arch"], f["name"]) for f in latest["files"]], [("linux", "x86_64", "Ants-1.2.3-linux-x86_64.tar.gz"), ("windows", "x86_64", "Ants-1.2.3-windows-x86_64.zip")])
        for entry in latest["files"]:
            path = os.path.join(self.out, entry["name"])
            self.assertEqual(entry["bytes"], os.path.getsize(path))
            self.assertEqual(entry["sha256"], pg.sha256_of(pg.Path(path)))
            self.assertEqual(set(entry), {"os", "arch", "name", "bytes", "sha256"})

    def test_packages_of_two_builds_a_package_nobody_made_and_an_empty_folder_are_refused(self):
        self.make_two()
        side = os.path.join(self.out, "Ants-1.2.3-linux-x86_64.tar.gz.package.json")
        with open(side, encoding="utf-8") as f:
            info = json.load(f)
        info["build_id"] = "other99"
        with open(side, "w", encoding="utf-8") as f:
            json.dump(info, f)
        self.assertNotEqual(run_tool("manifest", "--dir", self.out).returncode, 0)
        os.remove(side)
        self.assertNotEqual(run_tool("manifest", "--dir", self.out).returncode, 0)
        empty = os.path.join(self.tmp.name, "empty")
        os.makedirs(empty)
        self.assertNotEqual(run_tool("manifest", "--dir", empty).returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(empty, "latest.json")))


FAKE_GAME = """#!/bin/sh
# A stand-in for the game: says its version, and for --headless --screenshot prints the fonts that it "loaded" (on Windows the system's Franklin Gothic comes first, so the face of the labels is
# never the package's) and where the face of its numbers came from, and writes a picture
here=$(cd "$(dirname "$0")" && pwd)
case "$1" in --version) echo "ants v%(version)s build abc1234 (network protocol 1)"; exit 0;; esac
shot=""
while [ $# -gt 0 ]; do case "$1" in --screenshot) shot="$2"; shift;; esac; shift; done
echo "[Renderer] High-quality TrueType font loaded: /Windows/Fonts/framd.ttf"
echo "[Renderer] Numbers font: %(font)s/Original-Ants/LibreFranklin-Black.ttf"
%(extra)s
printf 'BM' > "$shot"
head -c 1500000 /dev/zero >> "$shot"
"""


@unittest.skipIf(WINDOWS, "the stand-in for the game is a shell script")
class TheCheck(Folders):
    """What a release does with each download: unpack it, look at the files, start it from another folder."""

    def download(self, version="1.2.3", font="$here", extra=":"):
        make_build(self.build, os_name="windows", program=(FAKE_GAME % {"version": version, "font": font, "extra": extra}).encode("utf-8"))
        result = self.package("windows")
        self.assertEqual(result.returncode, 0, result.stderr)
        return os.path.join(self.out, "Ants-1.2.3-windows-x86_64.zip")

    def check(self, archive):
        return run_tool("check", archive)

    def test_a_download_whose_program_finds_its_data_draws_a_page_and_writes_nothing_passes(self):
        result = self.check(self.download())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_program_that_says_another_version_fails(self):
        result = self.check(self.download(version="1.2.4"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--version", result.stderr)

    def test_a_program_that_reads_its_data_from_outside_the_package_fails(self):
        result = self.check(self.download(font="/somewhere/else"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("data", result.stderr)

    def test_a_program_that_writes_into_the_package_fails(self):
        result = self.check(self.download(extra='echo x > "$here/written.txt"'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wrote into the package", result.stderr)

    def altered(self, good, drop=(), replace=None, add=()):
        """A copy of a download (a zip) without the members that are named in `drop`, with other bytes for those in `replace`, and with the (ZipInfo, bytes) pairs of `add` at its end."""
        bad = os.path.join(self.tmp.name, "bad", os.path.basename(good))
        os.makedirs(os.path.dirname(bad), exist_ok=True)
        replace = replace or {}
        with zipfile.ZipFile(good) as source, zipfile.ZipFile(bad, "w") as target:
            for info in source.infolist():
                if info.filename not in drop and not any(info.filename.startswith(prefix) for prefix in drop if prefix.endswith("/")):
                    target.writestr(info, replace.get(info.filename, source.read(info.filename)))
            for info, data in add:
                target.writestr(info, data)
        return bad

    def test_a_download_with_the_original_program_or_a_file_of_another_kind_in_a_data_folder_fails(self):
        good = self.download()
        for extra in ("Ants-1.2.3/Original-Ants/Ants.exe", "Ants-1.2.3/assets/hud_art/notes.txt"):
            result = self.check(self.altered(good, add=[(zipfile.ZipInfo(extra), b"planted")]))
            self.assertNotEqual(result.returncode, 0, extra)
            self.assertIn(extra.split("/")[-1], result.stderr)

    def test_a_download_without_its_license_or_its_archive_fails(self):
        good = self.download()
        for missing in ("Ants-1.2.3/LICENSE", "Ants-1.2.3/Original-Ants/ants.chd"):
            self.assertNotEqual(self.check(self.altered(good, drop=(missing,))).returncode, 0, missing)

    def test_a_library_with_no_license_text_in_the_download_fails_and_so_does_what_sdl2_ttf_carries(self):
        good = self.download()
        for family in ("SDL2", "freetype"):
            result = self.check(self.altered(good, drop=("Ants-1.2.3/licenses/%s/" % family,)))
            self.assertNotEqual(result.returncode, 0, family)
            self.assertIn(family, result.stderr)
        result = self.check(self.altered(good, replace={"Ants-1.2.3/licenses/harfbuzz/LICENSE.txt": b""}))               # (a text with nothing in it is none)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("harfbuzz", result.stderr)

    def test_a_link_in_the_download_fails_and_is_not_followed(self):
        good = self.download()
        link = zipfile.ZipInfo("Ants-1.2.3/Original-Ants/INTRO.mp3")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        result = self.check(self.altered(good, drop=("Ants-1.2.3/Original-Ants/INTRO.mp3",), add=[(link, b"../AntsRemake.exe")]))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("link", result.stderr)

    def test_a_data_file_whose_first_bytes_are_not_what_its_name_says_fails(self):
        good = self.download()
        for member, content in (("Ants-1.2.3/Original-Ants/INTRO.mp3", PROGRAM_BYTES), ("Ants-1.2.3/Original-Ants/LibreFranklin-Medium.ttf", b"plain text"), ("Ants-1.2.3/assets/hud_art/sheet_1x.png", b"plain text"),
                                ("Ants-1.2.3/Original-Ants/ants.chd", PROGRAM_BYTES), ("Ants-1.2.3/licenses/SDL2/LICENSE.txt", PROGRAM_BYTES)):
            result = self.check(self.altered(good, replace={member: content}))
            self.assertNotEqual(result.returncode, 0, member)
            self.assertIn(member.split("/", 1)[1], result.stderr)

    def test_a_program_that_changes_a_file_of_the_package_without_adding_one_fails(self):
        result = self.check(self.download(extra='echo "one more line" >> "$here/LICENSE"'))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("wrote into the package", result.stderr)

    def test_the_face_of_the_labels_may_be_the_systems_own_and_the_check_still_finds_the_data_by_the_face_of_the_numbers(self):
        self.assertEqual(self.check(self.download()).returncode, 0)                                                      # (the stand-in loads the system's framd.ttf for its labels, as Windows has it)


def built_game():
    for sub in ("ants.exe", "ants"):
        path = os.path.join(REPO, "build", "src", "ants_app", sub)
        if os.path.isfile(path):
            return path
    return None


@unittest.skipUnless(built_game(), "the game is not built (build/src/ants_app/ants)")
class ThePackagedGame(unittest.TestCase):
    """The real program of this build, packaged for this system by the real tool with the real data, then started from a folder that has no data in it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = os.path.join(cls.tmp.name, "dist")
        os_name = pg.default_os()
        cls.licenses = []                                                                            # (the license texts that the libraries' own folders do not have: the DLLs of the Windows build lie beside the program, and nothing near them says what they are)
        if os_name == "windows":
            make_licenses(os.path.join(cls.tmp.name, "license-texts"), ("SDL2", "SDL2_ttf", "freetype", "harfbuzz"))
            cls.licenses = ["--licenses", os.path.join(cls.tmp.name, "license-texts")]
        result = run_tool("package", "--os", os_name, "--build-dir", os.path.join(REPO, "build"), "--out", cls.out, "--stage-only", *cls.licenses)
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        cls.folder = result.stdout.strip().splitlines()[-1].split("staged: ", 1)[1]
        cls.program = {"windows": os.path.join(cls.folder, pg.WINDOWS_PROGRAM), "macos": os.path.join(cls.folder, "Contents", "MacOS", "ants"),
                       "linux": os.path.join(cls.folder, "ants")}[os_name]
        cls.data_root = os.path.join(cls.folder, "Contents", "Resources") if os_name == "macos" else cls.folder

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def files(self):
        return sorted(os.path.relpath(os.path.join(here, n), self.folder) for here, dirs, names in os.walk(self.folder) for n in names + dirs)

    def start(self, *args, **extra):
        elsewhere = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(elsewhere, exist_ok=True)
        self.assertFalse(os.path.exists(os.path.join(elsewhere, "Original-Ants")))
        home = os.path.join(self.tmp.name, "home")
        os.makedirs(home, exist_ok=True)
        env = dict(os.environ, HOME=home, XDG_DATA_HOME=os.path.join(home, "share"), APPDATA=os.path.join(home, "AppData"), SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
        return subprocess.run([self.program, *args], capture_output=True, text=True, cwd=elsewhere, env=env, timeout=120, **extra), elsewhere

    def test_it_finds_its_archive_maps_and_fonts_beside_itself_and_draws_a_page_from_any_working_folder(self):
        shot = os.path.join(self.tmp.name, "page.bmp")                                             # (a .bmp is written as it is; a .png is converted by python and Pillow when the machine has them)
        result, _ = self.start("--headless", "--screenshot", shot, "--frames", "3")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        # (the face of the labels may be the system's own, which Windows has first; the face of the numbers is the package's file whichever face draws the labels)
        numbers = [line.split("Numbers font: ", 1)[1].strip() for line in result.stdout.splitlines() if "[Renderer] Numbers font: " in line]
        self.assertEqual([os.path.realpath(path) for path in numbers], [os.path.realpath(os.path.join(self.data_root, "Original-Ants", "LibreFranklin-Black.ttf"))])
        with open(shot, "rb") as f:
            picture = f.read()
        self.assertEqual(picture[:2], b"BM")
        self.assertGreater(len(picture), 1000000)                                                    # (960 x 540 x 4 bytes: a page was drawn, not a blank file)

    def test_without_the_package_next_to_it_the_same_program_fails_the_way_it_always_did(self):
        copy = os.path.join(self.tmp.name, "bare")
        os.makedirs(copy, exist_ok=True)
        shutil.copyfile(built_game(), os.path.join(copy, os.path.basename(built_game())))
        for dll in (n for n in os.listdir(os.path.dirname(built_game())) if n.endswith(".dll")):                          # (Windows: the libraries beside the program, so that it starts)
            shutil.copyfile(os.path.join(os.path.dirname(built_game()), dll), os.path.join(copy, dll))
        os.chmod(os.path.join(copy, os.path.basename(built_game())), 0o755)
        result = subprocess.run([os.path.join(copy, os.path.basename(built_game())), "--headless", "--screenshot", os.path.join(copy, "x.png")], capture_output=True, text=True, cwd=copy, timeout=60)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Original-Ants", result.stdout + result.stderr)

    def test_a_game_that_runs_as_a_window_writes_nothing_into_the_package_or_the_working_folder(self):
        # (its settings, rejoin keys, replays and chat log go to the per-user folder that SDL names, src/ants_app/config_store.cpp; the folder of this test has a home of its own)
        before = self.files()
        shot = os.path.join(self.tmp.name, "kept.bmp")
        result, elsewhere = self.start("--screenshot", shot, "--frames", "3", "--map-select")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.files(), before)
        self.assertEqual(os.listdir(elsewhere), [])

    def test_the_whole_download_of_this_system_passes_the_check_that_a_release_makes(self):
        out = os.path.join(self.tmp.name, "whole")
        made = run_tool("package", "--os", pg.default_os(), "--build-dir", os.path.join(REPO, "build"), "--out", out, *self.licenses)
        self.assertEqual(made.returncode, 0, made.stderr)
        archives = [n for n in os.listdir(out) if pg.PACKAGE_NAME.match(n)]
        self.assertEqual(len(archives), 1)
        checked = run_tool("check", os.path.join(out, archives[0]))
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)

    def test_the_version_is_the_one_of_the_build(self):
        result, _ = self.start("--version")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ants v" + pg.read_version(), result.stdout)
        self.assertIn("build " + pg.read_build(pg.Path(REPO) / "build", pg.read_version()), result.stdout)


if __name__ == "__main__":
    unittest.main()
