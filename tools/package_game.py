#!/usr/bin/env python3
"""Packages a built game as the download of one system, and lists the downloads of a release (docs/DOWNLOAD_AND_CLIENT.md).

    package_game.py package  --os windows|macos|linux --build-dir DIR [--out DIR] [--arch NAME] [--build-id TEXT] [--binary FILE] [--stage-only] [--dry-run]
    package_game.py check    ARCHIVE
    package_game.py manifest --dir DIR

`package` turns the folder of a finished CMake build (and this source tree's data) into the one file that players download, in --out (default: dist/):

    windows   Ants-X.Y.Z-windows-ARCH.zip         AntsRemake.exe, the SDL2 DLLs that the build put beside the program, the data
    macos     Ants-X.Y.Z-macos-ARCH.dmg           Ants.app with SDL2 and SDL2_ttf inside (fixed rpaths), the data in its Resources, signed ad hoc (`codesign -s -`, no identity)
    linux     Ants-X.Y.Z-linux-ARCH.tar.gz        ants (a launcher), bin/ants, lib/ (SDL2 and what it needs that a system does not have), the data; the same shape is an AppDir's usr

and a small file beside it, NAME.package.json, which `manifest` reads. The data is exactly what the public repository holds for the game to run (AGENTS.md, rule 4): the files of DATA below,
chosen by name, so that nothing else of a folder (the original program above all) can get in. The version is the file VERSION; the build id is the one that the build stamped into the
program (build/generated/build_id.cpp), which is what `ants --version` and the corner of the screen show. Nothing is signed with an identity, notarized or sent anywhere.

--stage-only leaves the unpacked folder (--out/stage-OS) and makes no archive: the folder a player would get, to run it. --dry-run prints every file that the archive would hold and makes nothing
(a build that is not there is told, not an error: the layout can be read on a machine that cannot build it).

`check` is what a release does with each download before it is offered: it unpacks the archive into a folder of its own, checks the file list (the data files and nothing else of the data folders, the
license, the program, no program of the original game), starts the program from an empty working folder with `--version` and with `--headless --screenshot`, and fails unless the version and the
build are the archive's, the picture was drawn, the game read its data from inside the unpacked package, and nothing was written into the package.

`manifest` writes SHA256SUMS (the format of `sha256sum`) and latest.json (version, build id, and for each file its system, architecture, name, size and SHA-256) for the packages in --dir, which
the release's download page and the game's check for a newer version read. Every package must be of one version and one build.

Only the standard library; python 3.9 or newer. The macOS part needs a Mac (otool, install_name_tool, codesign, hdiutil), the Linux part needs ldd.
"""
from __future__ import annotations

import argparse
import fnmatch
import gzip
import hashlib
import io
import json
import os
import platform
import plistlib
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

PRODUCT = "Ants"
BUNDLE_ID = "org.playants.ants"            # (the reverse of the project's site: a name that only this program has)
WINDOWS_PROGRAM = "AntsRemake.exe"         # (not ants.exe: a download that is unpacked over the folder of the 1998 game must not replace that game's Ants.exe)
OS_NAMES = ("windows", "macos", "linux")
ICON_PNG = "web/app/icon-512.png"          # (the original's icon, 512 px: the macOS icon is made from it)

# What the game reads from its data folders, by name (relative to the repository, with the patterns of the files taken from each folder). A file that no pattern names is never packaged, so a folder
# that also holds the original program (Original-Ants/Ants.exe, ignored by git) or anything else that is only on one machine cannot put it in a download.
DATA = (
    ("Original-Ants", ("ants.chd", "*.MID", "*.mp3", "LibreFranklin-*.ttf", "LibreFranklin-OFL.txt")),
    ("Original-Ants/Maps", ("*.LVL",)),
    ("assets/hud_art", ("hud_art.txt", "sheet_*.png", "LibreBaskerville-*")),
)
NOTICES = ("LICENSE", "THIRD_PARTY_NOTICES.md")
DATA_ROOTS = ("Original-Ants", "assets")

# The libraries of a Linux system that the download leaves to the system: the C library and its loader, the compiler's runtime, the graphics drivers' side (OpenGL, EGL, Vulkan, DRM, GBM), the X11 and
# Wayland client libraries and the sound, device and bus libraries that every desktop has (a distribution's SDL2 is linked to them: they are what its program needs of the machine). Everything else
# that the program needs, directly or through another library, is copied into lib/ (SDL2, SDL2_ttf and what they need that a desktop may not have: freetype, libdecor, libXss, ...).
LINUX_SYSTEM_LIBRARIES = re.compile(
    r"^(ld-linux.*|linux-vdso.*|linux-gate.*|libc\.so.*|libm\.so.*|libdl\.so.*|libpthread\.so.*|librt\.so.*|libutil\.so.*|libresolv\.so.*|libnsl\.so.*|libanl\.so.*|libcrypt\.so.*"
    r"|libgcc_s\.so.*|libstdc\+\+\.so.*|libGL\.so.*|libGLX.*|libGLdispatch.*|libEGL.*|libOpenGL.*|libGLES.*|libvulkan.*|libdrm.*|libgbm.*"
    r"|libX11\.so.*|libX11-xcb.*|libXext\.so.*|libXcursor.*|libXi\.so.*|libXfixes.*|libXrandr.*|libXrender.*|libXinerama.*|libxcb.*|libXau.*|libXdmcp.*|libxkbcommon.*|libwayland.*"
    r"|libasound\.so.*|libpulse.*|libpipewire.*|libjack.*|libsndio.*|libudev\.so.*|libdbus-1\.so.*|libsystemd\.so.*)$")

PACKAGE_NAME = re.compile(r"^Ants-(\d+\.\d+\.\d+)-(windows|macos|linux)-([A-Za-z0-9_]+)\.(zip|dmg|tar\.gz)$")
SIDE_SUFFIX = ".package.json"


class PackageError(Exception):
    """Something that stops the packaging, said in a sentence."""


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- the version and the files

def read_version(repo: Path = REPO) -> str:
    """The version of the source tree: the first line of VERSION, MAJOR.MINOR.PATCH."""
    try:
        line = (repo / "VERSION").read_text(encoding="utf-8").splitlines()[0].strip()
    except (OSError, IndexError):
        raise PackageError("the file VERSION is missing or empty")
    if not re.fullmatch(r"\d+\.\d+\.\d+", line):
        raise PackageError("the first line of VERSION is not MAJOR.MINOR.PATCH: %r" % line)
    return line


def read_build(build_dir: Path, version: str) -> str:
    """The build id that the build stamped into the program, after checking that the build is of this VERSION. Raises PackageError for a folder that is no finished build."""
    stamped = build_dir / "generated" / "build_id.cpp"
    header = build_dir / "generated" / "ants_app" / "version.hpp"
    try:
        id_text = stamped.read_text(encoding="utf-8")
        built = header.read_text(encoding="utf-8")
    except OSError:
        raise PackageError("%s holds no build of the game (generated/build_id.cpp or generated/ants_app/version.hpp is missing): build it first" % build_dir)
    found = re.search(r'BUILD_ID\s*=\s*"([A-Za-z0-9._-]+)"', id_text)
    built_version = re.search(r'VERSION_STRING\s*=\s*"v(\d+\.\d+\.\d+)"', built)
    if not found or not built_version:
        raise PackageError("the generated files of %s do not say which build this is" % build_dir)
    if built_version.group(1) != version:
        raise PackageError("%s was built from version %s and the source tree is %s: build again" % (build_dir, built_version.group(1), version))
    return found.group(1)


def data_files(repo: Path = REPO) -> list[tuple[Path, str]]:
    """Every data file of a download as (the file, its path inside the package with forward slashes), by the patterns of DATA, sorted. PackageError when the game could not start with it."""
    files: list[tuple[Path, str]] = []
    for folder, patterns in DATA:
        here = repo / folder
        if not here.is_dir():
            continue
        for entry in sorted(here.iterdir(), key=lambda p: p.name):
            if entry.is_file() and not entry.name.startswith(".") and any(fnmatch.fnmatchcase(entry.name, pattern) for pattern in patterns):          # (never a hidden file: .DS_Store, a Mac's ._ copies)
                files.append((entry, "%s/%s" % (folder, entry.name)))
    names = {rel for _, rel in files}
    if "Original-Ants/ants.chd" not in names:
        raise PackageError("%s has no Original-Ants/ants.chd: the game cannot start without its archive" % repo)
    if not any(rel.startswith("Original-Ants/Maps/") for rel in names):
        raise PackageError("%s has no map (Original-Ants/Maps/*.LVL)" % repo)
    return files


def notice_files(repo: Path = REPO) -> list[tuple[Path, str]]:
    missing = [name for name in NOTICES if not (repo / name).is_file()]
    if missing:
        raise PackageError("a download carries the license and the notices of its parts: %s missing" % ", ".join(missing))
    return [(repo / name, name) for name in NOTICES]


def check_data_names(names) -> None:
    """The guard for a finished package. `names` are paths relative to the folder that holds Original-Ants/ and assets/ (and the program, the license ...): every file under a data folder is
    one that DATA names, so no other file of a folder rides along, and no program of the original game (a file called Ants.exe, whatever the case) is in it anywhere."""
    for name in names:
        parts = name.split("/")
        if parts[-1].lower() == "ants.exe":
            raise PackageError("%s: the original game's program is never part of a download" % name)
        if parts[0] in DATA_ROOTS and not any(
                name.startswith(folder + "/") and "/" not in name[len(folder) + 1:] and any(fnmatch.fnmatchcase(parts[-1], pattern) for pattern in patterns) for folder, patterns in DATA):
            raise PackageError("%s is not a file that the game reads from its data folders" % name)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- what goes in, per system

class Entry:
    """One file of the package: its path inside it, where its bytes come from (a file, or bytes made here) and whether it is a program."""

    def __init__(self, rel: str, source, executable: bool = False):
        self.rel = rel
        self.source = source
        self.executable = executable

    def size(self) -> int | None:
        if isinstance(self.source, (bytes, bytearray)):
            return len(self.source)
        return Path(self.source).stat().st_size if self.source is not None and Path(self.source).exists() else None


class Context:
    def __init__(self, os_name: str, repo: Path, build_dir: Path, out_dir: Path, version: str, build_id: str, arch: str, binary: Path | None, epoch: int):
        self.os_name, self.repo, self.build_dir, self.out_dir = os_name, repo, build_dir, out_dir
        self.version, self.build_id, self.arch, self.binary, self.epoch = version, build_id, arch, binary, epoch

    @property
    def stem(self) -> str:
        return "Ants-%s-%s-%s" % (self.version, self.os_name, self.arch)

    @property
    def top(self) -> str:
        return "Ants-%s" % self.version


def readme_text(ctx: Context) -> str:
    """The short text that lies in the download: how to start, where the player's files go, and that the download is not signed."""
    head = "Ants %s (build %s)\n\n" % (ctx.version, ctx.build_id)
    if ctx.os_name == "windows":
        body = ("Start AntsRemake.exe in this folder. The game reads its data from the folders Original-Ants and assets beside it and keeps your settings in %APPDATA%\\Ants\\Ants, never here.\n\n"
                "This download is not signed. Windows may show a blue \"Windows protected your PC\" window the first time: choose More info, then Run anyway.\n")
    elif ctx.os_name == "macos":
        body = ("Drag Ants to Applications and open it. The game keeps your settings in ~/Library/Application Support/Ants/Ants, never inside the app.\n\n"
                "This download is not notarized. macOS stops it the first time: open System Settings, Privacy & Security, and choose Open Anyway beside Ants (or Control-click the app and choose Open).\n")
    else:
        body = ("Run ./ants in this folder (it starts bin/ants with the libraries in lib/). The game reads its data from the folders Original-Ants and assets beside bin, and keeps your settings in ~/.local/share/Ants/Ants, never here.\n\n"
                "It needs a graphical desktop with X11 or Wayland and a sound server (PipeWire, PulseAudio or ALSA); those are the system's.\n")
    return head + body + "\nThe license and the notices of the parts are in LICENSE and THIRD_PARTY_NOTICES.md. More: docs/DOWNLOAD_AND_CLIENT.md in the project.\n"


def common_entries(ctx: Context, prefix: str) -> list[Entry]:
    """The data, the license and the notices, under `prefix` ("" or "Contents/Resources/")."""
    entries = [Entry(prefix + rel, src) for src, rel in data_files(ctx.repo)]
    entries += [Entry(prefix + rel, src) for src, rel in notice_files(ctx.repo)]
    return entries


def find_binary(ctx_build_dir: Path, os_name: str, explicit: Path | None = None) -> Path | None:
    """The program that the build made: --binary, else the places that CMake's generators put it. None when the build has none."""
    if explicit is not None:
        return explicit if explicit.is_file() else None
    name = "ants.exe" if os_name == "windows" else "ants"
    for sub in ("src/ants_app", "src/ants_app/Release", "src/ants_app/RelWithDebInfo", "bin", "."):
        candidate = ctx_build_dir / sub / name
        if candidate.is_file():
            return candidate
    return None


def plan_windows(ctx: Context) -> list[Entry]:
    entries = [Entry(WINDOWS_PROGRAM, ctx.binary, True)]
    if ctx.binary is not None:
        entries += [Entry(dll.name, dll) for dll in sorted(ctx.binary.parent.glob("*.dll"), key=lambda p: p.name.lower())]       # (the build copies SDL2.dll and SDL2_ttf.dll beside the program)
    entries += common_entries(ctx, "")
    entries.append(Entry("README.txt", readme_text(ctx).replace("\n", "\r\n").encode("utf-8")))
    return entries


LINUX_LAUNCHER = """#!/bin/sh
# Starts Ants from this folder: the program is bin/ants, and lib/ holds the libraries that it was built with.
here=$(CDPATH= cd -- "$(dirname -- "$(readlink -f -- "$0" 2>/dev/null || printf '%s' "$0")")" && pwd) || exit 1
LD_LIBRARY_PATH="$here/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export LD_LIBRARY_PATH
exec "$here/bin/ants" "$@"
"""


def plan_linux(ctx: Context) -> list[Entry]:
    entries = [Entry("ants", LINUX_LAUNCHER.encode("utf-8"), True), Entry("bin/ants", ctx.binary, True)]
    entries += common_entries(ctx, "")
    entries.append(Entry("README.txt", readme_text(ctx).encode("utf-8")))
    return entries


def info_plist(ctx: Context, minimum_system: str) -> bytes:
    return plistlib.dumps({
        "CFBundleDevelopmentRegion": "en",
        "CFBundleExecutable": "ants",
        "CFBundleIconFile": "Ants",
        "CFBundleIdentifier": BUNDLE_ID,
        "CFBundleInfoDictionaryVersion": "6.0",
        "CFBundleName": PRODUCT,
        "CFBundleDisplayName": PRODUCT,
        "CFBundlePackageType": "APPL",
        "CFBundleShortVersionString": ctx.version,
        "CFBundleVersion": ctx.version,
        "LSApplicationCategoryType": "public.app-category.games",
        "LSMinimumSystemVersion": minimum_system,
        "NSHighResolutionCapable": True,
        "NSHumanReadableCopyright": "Ants build %s" % ctx.build_id,
    }, fmt=plistlib.FMT_XML, sort_keys=True)


def png_size(data: bytes) -> tuple[int, int]:
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise PackageError("the icon is not a PNG file")
    return struct.unpack(">II", data[16:24])


def make_icns(png: bytes) -> bytes:
    """An icon file with the one picture of 512 x 512 px (the type ic09, which holds a PNG), which macOS shows at every size."""
    if png_size(png) != (512, 512):
        raise PackageError("the macOS icon is made from a 512 x 512 px PNG")
    chunk = b"ic09" + struct.pack(">I", 8 + len(png)) + png
    return b"icns" + struct.pack(">I", 8 + len(chunk)) + chunk


def plan_macos(ctx: Context, minimum_system: str = "11.0") -> list[Entry]:
    app = "Ants.app/Contents/"
    entries = [Entry(app + "MacOS/ants", ctx.binary, True)]
    entries.append(Entry(app + "Info.plist", info_plist(ctx, minimum_system)))
    entries.append(Entry(app + "Resources/Ants.icns", make_icns((ctx.repo / ICON_PNG).read_bytes())))
    entries += common_entries(ctx, app + "Resources/")
    return entries


def plan_for(ctx: Context) -> list[Entry]:
    return {"windows": plan_windows, "macos": plan_macos, "linux": plan_linux}[ctx.os_name](ctx)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- writing

def run(command: list[str], quiet: bool = False) -> str:
    done = subprocess.run([str(c) for c in command], capture_output=True, text=True)
    if done.returncode != 0:
        raise PackageError("%s failed (%d):\n%s%s" % (" ".join(str(c) for c in command), done.returncode, done.stdout, done.stderr))
    return done.stdout


def write_entries(entries: list[Entry], folder: Path) -> None:
    for entry in sorted(entries, key=lambda e: e.rel):
        target = folder / entry.rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(entry.source, (bytes, bytearray)):
            target.write_bytes(bytes(entry.source))
        else:
            shutil.copyfile(entry.source, target)
        target.chmod(0o755 if entry.executable else 0o644)


def folder_files(folder: Path) -> list[tuple[Path, str]]:
    """Every file under a folder as (file, path inside it), sorted by that path (a link to a file is the file's bytes)."""
    out = []
    for here, names, files in os.walk(folder):
        names.sort()
        for name in files:
            path = Path(here) / name
            out.append((path, path.relative_to(folder).as_posix()))
    return sorted(out, key=lambda pair: pair[1])


def zip_folder(folder: Path, top: str, target: Path, epoch: int, programs: set[str]) -> None:
    """The folder as a zip whose one top folder is `top`: sorted, with one date, so that two runs on the same files make the same bytes. `programs` are the paths that are marked to run (the
    mode comes from this list and not from the file system, which on Windows has no such mark)."""
    date = time.gmtime(max(epoch, 315532800))[:6]                       # (a zip cannot hold a date before 1980)
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path, rel in folder_files(folder):
            info = zipfile.ZipInfo("%s/%s" % (top, rel), date)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = ((0o755 if rel in programs else 0o644) | stat.S_IFREG) << 16
            z.writestr(info, path.read_bytes(), compresslevel=9)


def targz_folder(folder: Path, top: str, target: Path, epoch: int, programs: set[str]) -> None:
    """The folder as a .tar.gz whose one top folder is `top`: sorted, owned by nobody, with one date and one gzip header. `programs` are the paths that are marked to run."""
    directories = sorted({parent.as_posix() for _, rel in folder_files(folder) for parent in Path(rel).parents if parent.as_posix() != "."})
    with open(target, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=epoch, compresslevel=9) as gz, tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
        def meta(info: tarfile.TarInfo, mode: int) -> tarfile.TarInfo:
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            info.mtime = epoch
            info.mode = mode
            return info
        top_info = meta(tarfile.TarInfo(top), 0o755)
        top_info.type = tarfile.DIRTYPE
        tar.addfile(top_info)
        for name in directories:
            info = meta(tarfile.TarInfo("%s/%s" % (top, name)), 0o755)
            info.type = tarfile.DIRTYPE
            tar.addfile(info)
        for path, rel in folder_files(folder):
            data = path.read_bytes()
            info = meta(tarfile.TarInfo("%s/%s" % (top, rel)), 0o755 if rel in programs else 0o644)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def write_side_file(ctx: Context, archive: Path) -> Path:
    side = archive.with_name(archive.name + SIDE_SUFFIX)
    side.write_text(json.dumps({"version": ctx.version, "build_id": ctx.build_id, "os": ctx.os_name, "arch": ctx.arch, "name": archive.name}, indent=2) + "\n", encoding="utf-8")
    return side


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- Linux: the libraries

LDD_LINE = re.compile(r"^\s*(\S+)\s+=>\s+(\S+)\s+\(0x[0-9a-fA-F]+\)\s*$")
LDD_MISSING = re.compile(r"^\s*(\S+)\s+=>\s+not found\s*$")


def parse_ldd(text: str) -> tuple[list[tuple[str, str]], list[str]]:
    """The libraries that `ldd` lists as (name, file), and the names that it could not find."""
    found, missing = [], []
    for line in text.splitlines():
        match = LDD_LINE.match(line)
        if match:
            found.append((match.group(1), match.group(2)))
            continue
        match = LDD_MISSING.match(line)
        if match:
            missing.append(match.group(1))
    return found, missing


def direct_needs(file: Path) -> list[str]:
    """The libraries that a program or library names itself (its NEEDED entries, from readelf or else objdump)."""
    if shutil.which("readelf"):
        return re.findall(r"\(NEEDED\)\s+Shared library: \[(.+?)\]", run(["readelf", "-d", file]))
    if shutil.which("objdump"):
        return re.findall(r"^\s+NEEDED\s+(\S+)\s*$", run(["objdump", "-p", file]), re.M)
    raise PackageError("readelf or objdump (binutils) is needed to read what the program needs")


def linux_libraries(binary: Path, ldd_output: str | None = None, needs=None) -> list[tuple[str, Path]]:
    """The libraries of the program that the download carries: what it needs, directly or through another library that the download carries, and that a system does not always have
    (LINUX_SYSTEM_LIBRARIES). A library that the system provides is followed no further: what it needs is the system's too (a distribution's SDL2 is linked to the sound server's client, which needs
    a dozen more). `ldd_output` (where each name is) and `needs` (a function: file to names) are for tests."""
    text = ldd_output if ldd_output is not None else run(["ldd", binary])
    found, _ = parse_ldd(text)
    where = dict(found)
    names = needs if needs is not None else direct_needs
    carried: list[tuple[str, Path]] = []
    seen = set()
    todo = [binary]
    while todo:
        current = todo.pop(0)
        for name in names(current):
            if name in seen or LINUX_SYSTEM_LIBRARIES.match(name):
                continue
            seen.add(name)
            if name not in where:
                raise PackageError("%s needs %s, which this machine does not have" % (current.name, name))
            carried.append((name, Path(where[name])))
            todo.append(Path(where[name]))
    return sorted(carried)


def bundle_linux(folder: Path, ldd_output: str | None = None) -> list[str]:
    program = folder / "bin" / "ants"
    names = []
    for name, file in linux_libraries(program, ldd_output):
        target = folder / "lib" / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(file, target)
        target.chmod(0o644)
        names.append(name)
    (folder / "lib").mkdir(exist_ok=True)
    return sorted(names)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- macOS: the libraries and the signature

def parse_otool_libraries(text: str) -> list[str]:
    """The install names that `otool -L` lists (each once; a universal file lists them for each of its architectures)."""
    names = []
    for line in text.splitlines():
        match = re.match(r"^\s+(\S.*?) \(compatibility version", line)
        if match and match.group(1) not in names:
            names.append(match.group(1))
    return names


def parse_otool_id(text: str) -> list[str]:
    """The install names that `otool -D` gives a library (the lines that are not the file's own name)."""
    return [line.strip() for line in text.splitlines() if line.strip() and not line.rstrip().endswith(":") and not re.search(r"\(architecture \w+\):$", line)]


def parse_otool_rpaths(text: str) -> list[str]:
    found = []
    for match in re.finditer(r"cmd LC_RPATH\s+cmdsize \d+\s+path (.+?) \(offset \d+\)", text):
        if match.group(1) not in found:
            found.append(match.group(1))
    return found


def parse_otool_minos(text: str) -> str | None:
    """The oldest macOS that the program says it runs on (the highest of its architectures, which a universal file may differ in), or None. Read from the load commands that say it:
    LC_BUILD_VERSION (`minos`) and the older LC_VERSION_MIN_MACOSX (`version`)."""
    best = None
    wanted = None
    for line in text.splitlines():
        words = line.split()
        if len(words) == 2 and words[0] == "cmd":
            wanted = {"LC_BUILD_VERSION": "minos", "LC_VERSION_MIN_MACOSX": "version"}.get(words[1])
        elif wanted and len(words) == 2 and words[0] == wanted and re.fullmatch(r"\d+(\.\d+)+", words[1]):
            key = tuple(int(part) for part in words[1].split("."))
            if best is None or key > best[0]:
                best = (key, words[1])
            wanted = None
    return best[1] if best else None


def is_macos_system(path: str) -> bool:
    return path.startswith(("/usr/lib/", "/System/"))


def resolve_macos(dep: str, origin: Path, exe_dir: Path, rpaths: list[str]) -> Path | None:
    """The file that an install name means for a library that was loaded from `origin`'s folder by a program in `exe_dir`."""
    def expand(text: str) -> Path:
        return Path(text.replace("@loader_path", str(origin.parent)).replace("@executable_path", str(exe_dir)))
    if dep.startswith("@rpath/"):
        for rpath in rpaths:
            candidate = expand(rpath) / dep[len("@rpath/"):]
            if candidate.exists():
                return candidate
        return None
    if dep.startswith(("@loader_path/", "@executable_path/")):
        candidate = expand(dep)
        return candidate if candidate.exists() else None
    return Path(dep) if Path(dep).exists() else None


def bundle_macos_libraries(binary: Path, frameworks: Path) -> list[str]:
    """Copies every library that the program (in its place in the bundle) needs and the system does not have into `frameworks`, also the libraries that those need, and makes every reference
    `@rpath/NAME`: the program gets the one run path @executable_path/../Frameworks, each library @loader_path. A framework outside the system is refused, never half bundled. Returns the names."""
    frameworks.mkdir(parents=True, exist_ok=True)
    exe_dir = binary.parent
    main_rpaths = parse_otool_rpaths(run(["otool", "-l", binary]))
    origin: dict[Path, Path] = {binary: binary}
    bundled: dict[str, Path] = {}
    edits: dict[Path, dict[str, str]] = {}
    todo = [binary]
    while todo:
        current = todo.pop()
        own = set(parse_otool_id(run(["otool", "-D", current]))) if current != binary else set()
        rpaths = parse_otool_rpaths(run(["otool", "-l", origin[current]])) + main_rpaths
        for dep in parse_otool_libraries(run(["otool", "-L", current])):
            if dep in own or is_macos_system(dep):
                continue
            if ".framework/" in dep:
                raise PackageError("%s needs the framework %s: a framework is not bundled by this tool" % (current.name, dep))
            source = resolve_macos(dep, origin[current], exe_dir if current == binary else main_exe_dir(origin, binary), rpaths)
            if source is None:
                raise PackageError("%s needs %s, which is nowhere" % (current.name, dep))
            name = os.path.basename(dep)
            if name in bundled and origin[bundled[name]].resolve() != source.resolve():
                raise PackageError("two different libraries are both called %s" % name)
            if name not in bundled:
                target = frameworks / name
                shutil.copyfile(source, target)                       # (a link is followed: the file's bytes, under the name that was asked for)
                target.chmod(0o755)
                bundled[name] = target
                origin[target] = source
                todo.append(target)
            edits.setdefault(current, {})[dep] = "@rpath/" + name
    for current in [binary] + list(bundled.values()):
        command = ["install_name_tool"]
        if current != binary:
            command += ["-id", "@rpath/" + current.name]
        for old, new in sorted(edits.get(current, {}).items()):
            command += ["-change", old, new]
        for rpath in parse_otool_rpaths(run(["otool", "-l", current])):
            command += ["-delete_rpath", rpath]
        command += ["-add_rpath", "@executable_path/../Frameworks" if current == binary else "@loader_path", current]
        run(command)
    return sorted(bundled)


def main_exe_dir(origin: dict[Path, Path], binary: Path) -> Path:
    return origin[binary].parent


def sign_ad_hoc(app: Path) -> None:
    """Signs every library of the bundle and then the bundle with no identity (`codesign -s -`): Apple silicon runs only code that is signed, and an ad hoc signature is what this download has."""
    for library in sorted((app / "Contents" / "Frameworks").glob("*.dylib")):
        run(["codesign", "--force", "--sign", "-", "--timestamp=none", library])
    run(["codesign", "--force", "--sign", "-", "--timestamp=none", app])
    run(["codesign", "--verify", "--deep", "--strict", app])


def macos_architectures(binary: Path) -> list[str]:
    return sorted(run(["lipo", "-archs", binary]).split())


def stage_macos_app(ctx: Context, stage: Path) -> Path:
    app = stage / "Ants.app"
    write_entries(plan_macos(ctx, parse_otool_minos(run(["otool", "-l", ctx.binary])) or "11.0"), stage)
    program = app / "Contents" / "MacOS" / "ants"
    frameworks = app / "Contents" / "Frameworks"
    wanted = set(macos_architectures(program))
    for name in bundle_macos_libraries(program, frameworks):
        have = set(macos_architectures(frameworks / name))
        if not wanted <= have:                                                # (a library that lacks an architecture of the program ends the game of everyone who has that kind of Mac)
            raise PackageError("%s is built for %s, and the program for %s: build it for the same architectures" % (name, "/".join(sorted(have)), "/".join(sorted(wanted))))
    sign_ad_hoc(app)
    return app


def make_dmg(folder: Path, volume: str, target: Path) -> None:
    last = ""
    for attempt in range(3):                                                # (hdiutil now and then answers "Resource busy" on a busy machine)
        try:
            if target.exists():
                target.unlink()
            run(["hdiutil", "create", "-volname", volume, "-srcfolder", folder, "-fs", "HFS+", "-format", "UDZO", "-imagekey", "zlib-level=9", "-ov", target])
            return
        except PackageError as problem:
            last = str(problem)
            time.sleep(2 * (attempt + 1))
    raise PackageError(last)


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- the commands

def normal_arch(os_name: str, machine: str) -> str:
    table = {"amd64": "x86_64", "x86_64": "x86_64", "x64": "x86_64", "arm64": "arm64", "aarch64": "arm64" if os_name != "linux" else "aarch64"}
    return table.get(machine.lower(), re.sub(r"[^A-Za-z0-9_]", "_", machine.lower()))


def default_os() -> str:
    return {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")


def package(args) -> int:
    repo = Path(args.repo)
    os_name = args.os or default_os()
    version = read_version(repo)
    build_dir = Path(args.build_dir)
    out_dir = Path(args.out)
    binary = find_binary(build_dir, os_name, Path(args.binary) if args.binary else None)
    epoch = int(os.environ.get("SOURCE_DATE_EPOCH") or time.time())
    if args.dry_run:
        build_id = args.build_id or (read_build(build_dir, version) if (build_dir / "generated" / "build_id.cpp").is_file() else "unknown")
    else:
        if binary is None:
            raise PackageError("%s holds no program of the game (src/ants_app/%s): build the target ants first" % (build_dir, "ants.exe" if os_name == "windows" else "ants"))
        build_id = args.build_id or read_build(build_dir, version)
    if args.arch:
        arch = args.arch
    elif os_name == "macos" and binary is not None and shutil.which("lipo"):
        archs = macos_architectures(binary)
        arch = "universal" if len(archs) > 1 else normal_arch(os_name, archs[0])
    else:
        arch = normal_arch(os_name, platform.machine() or "x86_64") if os_name == default_os() else "x86_64"           # (a download for another system than this one is the common one)
    ctx = Context(os_name, repo, build_dir, out_dir, version, build_id, arch, binary, epoch)
    suffix = {"windows": "zip", "macos": "dmg", "linux": "tar.gz"}[os_name]
    archive = out_dir / ("%s.%s" % (ctx.stem, suffix))

    entries = plan_for(ctx)
    resources = "Ants.app/Contents/Resources/" if os_name == "macos" else ""
    check_data_names(e.rel[len(resources):] for e in entries if e.rel.startswith(resources))
    if args.dry_run:
        print("%s: version %s, build %s, %s, %s" % (archive.name, version, build_id, os_name, arch))
        top = "Ants-%s/" % version if os_name != "macos" else ""
        for entry in sorted(entries, key=lambda e: e.rel):
            size = entry.size()
            print("  %s%s  %s%s" % (top, entry.rel, "%d bytes" % size if size is not None else "(not built here)", "  [program]" if entry.executable else ""))
        extra = {"windows": "  plus every .dll beside the program in the build (SDL2.dll, SDL2_ttf.dll)", "macos": "  plus, from the program's libraries: Ants.app/Contents/Frameworks/*.dylib (SDL2, SDL2_ttf and what they need), signed ad hoc",
                 "linux": "  plus, from ldd: %s/lib/*.so* (every library of the program that LINUX_SYSTEM_LIBRARIES does not name)" % ctx.top}[os_name]
        if extra:
            print(extra)
        print("dry run: nothing was made")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    stage = out_dir / ("stage-%s" % os_name)
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir(parents=True)
    if os_name == "macos":
        app = stage_macos_app(ctx, stage)
        check_data_names(rel[len("Contents/Resources/"):] for _, rel in folder_files(app) if rel.startswith("Contents/Resources/"))
        readme = ("Ants %s\n\nDrag Ants to the Applications folder and open it.\n\nThis download is not notarized, so macOS stops it the first time: open System Settings, Privacy & Security, "
                  "and choose Open Anyway beside Ants (or Control-click the app and choose Open).\n" % version)
        if not args.stage_only:
            image = out_dir / ("%s-dmg-content" % ctx.stem)
            if image.exists():
                shutil.rmtree(image)
            image.mkdir()
            shutil.copytree(app, image / "Ants.app", symlinks=True)
            (image / "Applications").symlink_to("/Applications")
            (image / "Read me first.txt").write_text(readme, encoding="utf-8")
            make_dmg(image, "Ants %s" % version, archive)
            shutil.rmtree(image)
    else:
        root = stage / ctx.top
        write_entries(entries, root)
        if os_name == "linux":
            bundle_linux(root)
        check_data_names(rel for _, rel in folder_files(root))
        if not args.stage_only:
            (zip_folder if os_name == "windows" else targz_folder)(root, ctx.top, archive, epoch, {e.rel for e in entries if e.executable})
    if args.stage_only:
        print("staged: %s" % (stage / ("Ants.app" if os_name == "macos" else ctx.top)))
        return 0
    shutil.rmtree(stage)
    side = write_side_file(ctx, archive)
    print("%s: %d bytes, sha256 %s" % (archive, archive.stat().st_size, sha256_of(archive)))
    print("info: %s" % side)
    return 0


# ---------------------------------------------------------------------------------------------------------------------------------------------------------------- check

def unpack(archive: Path, folder: Path):
    """Unpacks a download into `folder` and returns (the paths of its files, relative to the folder that holds the program, the program, the folder that holds Original-Ants/). A disk image is
    copied out of its mount, which is left again."""
    found = PACKAGE_NAME.match(archive.name)
    version, os_name, kind = found.group(1), found.group(2), found.group(4)
    if kind == "zip":
        with zipfile.ZipFile(archive) as z:
            names = [i.filename for i in z.infolist() if not i.is_dir()]
            if any(n.startswith("/") or ".." in n.split("/") for n in names):
                raise PackageError("%s has a file outside its folder" % archive.name)
            z.extractall(folder)
            for info in z.infolist():
                mode = (info.external_attr >> 16) & 0o777
                if mode and not info.is_dir():
                    (folder / info.filename).chmod(mode)
    elif kind == "tar.gz":
        with tarfile.open(archive) as tar:
            members = tar.getmembers()
            if any(m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()) for m in members):
                raise PackageError("%s has a file outside its folder, or a link" % archive.name)
            names = [m.name for m in members if m.isfile()]
            try:
                tar.extractall(folder, filter="data")                       # (python 3.12 and later, and the fixes of earlier ones, filter what a tar may make)
            except TypeError:
                tar.extractall(folder)
    else:
        mount = folder / "mount"
        mount.mkdir()
        run(["hdiutil", "attach", "-nobrowse", "-readonly", "-noautoopen", "-mountpoint", mount, archive])
        try:
            shutil.copytree(mount / "Ants.app", folder / "Ants.app", symlinks=True)
        finally:
            run(["hdiutil", "detach", "-force", mount])
        names = ["Ants.app/" + rel for _, rel in folder_files(folder / "Ants.app")]
    if os_name == "macos":
        return names, folder / "Ants.app" / "Contents" / "MacOS" / "ants", folder / "Ants.app" / "Contents" / "Resources"
    top = "Ants-%s" % version
    return names, folder / top / (WINDOWS_PROGRAM if os_name == "windows" else "ants"), folder / top


def check(args) -> int:
    archive = Path(args.archive)
    match = PACKAGE_NAME.match(archive.name)
    if not match:
        raise PackageError("%s is not a package (Ants-X.Y.Z-OS-ARCH.zip, .dmg or .tar.gz)" % archive.name)
    version, os_name = match.group(1), match.group(2)
    side = archive.with_name(archive.name + SIDE_SUFFIX)
    build_id = json.loads(side.read_text(encoding="utf-8"))["build_id"] if side.is_file() else None
    problems: list[str] = []
    with tempfile.TemporaryDirectory(prefix="ants-check-") as work:
        folder = Path(work) / "unpacked"
        folder.mkdir()
        names, program, data_root = unpack(archive, folder)
        resources = "Ants.app/Contents/Resources/" if os_name == "macos" else "Ants-%s/" % version
        try:
            check_data_names([n[len(resources):] for n in names if n.startswith(resources)])
        except PackageError as problem:
            problems.append(str(problem))
        for needed in ("Original-Ants/ants.chd", "LICENSE", "THIRD_PARTY_NOTICES.md"):
            if not (data_root / needed).is_file():
                problems.append("%s is not in the package" % needed)
        if not program.is_file():
            problems.append("the program %s is not in the package" % program.name)
        if problems:
            raise PackageError("%s: %s" % (archive.name, "; ".join(problems)))
        elsewhere = Path(work) / "elsewhere"
        elsewhere.mkdir()
        env = dict(os.environ, SDL_VIDEODRIVER="dummy", SDL_AUDIODRIVER="dummy")
        before = sorted(rel for _, rel in folder_files(folder))
        said = subprocess.run([str(program), "--version"], capture_output=True, text=True, cwd=elsewhere, env=env, timeout=120)
        print(said.stdout.strip())
        if said.returncode != 0 or "ants v%s" % version not in said.stdout or (build_id and "build %s" % build_id not in said.stdout):
            problems.append("--version does not name version %s%s (exit %d): %s%s" % (version, " and build " + build_id if build_id else "", said.returncode, said.stdout.strip(), said.stderr.strip()))
        picture = elsewhere / "check.bmp"
        drew = subprocess.run([str(program), "--headless", "--screenshot", str(picture), "--frames", "3"], capture_output=True, text=True, cwd=elsewhere, env=env, timeout=300)
        if drew.returncode != 0:
            problems.append("the program did not start from another folder (exit %d): %s%s" % (drew.returncode, drew.stdout.strip()[-600:], drew.stderr.strip()[-600:]))
        elif not picture.is_file() or picture.stat().st_size < 1_000_000 or picture.read_bytes()[:2] != b"BM":
            problems.append("the program drew no page")
        loaded = re.findall(r"High-quality TrueType font loaded: (.+)", drew.stdout)
        if not loaded or not os.path.realpath(loaded[0].strip()).startswith(os.path.realpath(data_root)):
            problems.append("the program did not read its data from the package (the font it loaded: %s)" % (loaded[0].strip() if loaded else "none"))
        if sorted(rel for _, rel in folder_files(folder)) != before:
            problems.append("the program wrote into the package")
    if problems:
        raise PackageError("%s: %s" % (archive.name, "; ".join(problems)))
    print("%s: %d files, version %s%s, started from another folder, found its data in the package, drew a page, wrote nothing into it" % (archive.name, len(names), version, " build " + build_id if build_id else ""))
    return 0


def manifest(args) -> int:
    folder = Path(args.dir)
    archives = sorted(p for p in folder.iterdir() if PACKAGE_NAME.match(p.name))
    if not archives:
        raise PackageError("%s holds no package (Ants-X.Y.Z-OS-ARCH.zip, .dmg or .tar.gz)" % folder)
    files, versions, builds = [], set(), set()
    for archive in archives:
        side = archive.with_name(archive.name + SIDE_SUFFIX)
        if not side.is_file():
            raise PackageError("%s has no %s beside it: it was not made by this tool" % (archive.name, SIDE_SUFFIX))
        info = json.loads(side.read_text(encoding="utf-8"))
        name = PACKAGE_NAME.match(archive.name)
        if (info.get("name"), info.get("version"), info.get("os"), info.get("arch")) != (archive.name, name.group(1), name.group(2), name.group(3)):
            raise PackageError("%s does not say what the name of %s says" % (side.name, archive.name))
        versions.add(info["version"])
        builds.add(info["build_id"])
        files.append({"os": info["os"], "arch": info["arch"], "name": archive.name, "bytes": archive.stat().st_size, "sha256": sha256_of(archive)})
    if len(versions) != 1 or len(builds) != 1:
        raise PackageError("the packages are not of one version and one build: %s, %s" % (sorted(versions), sorted(builds)))
    (folder / "SHA256SUMS").write_text("".join("%s  %s\n" % (f["sha256"], f["name"]) for f in files), encoding="utf-8")
    (folder / "latest.json").write_text(json.dumps({"version": versions.pop(), "build_id": builds.pop(), "files": files}, indent=2) + "\n", encoding="utf-8")
    for f in files:
        print("%s  %d bytes  %s" % (f["sha256"], f["bytes"], f["name"]))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("package", help="make the download of one system from a finished build")
    p.add_argument("--os", choices=OS_NAMES, help="the system of the download (default: this one)")
    p.add_argument("--build-dir", default="build", help="the CMake build folder (default: build)")
    p.add_argument("--out", default="dist", help="where the download goes (default: dist)")
    p.add_argument("--arch", help="the architecture in the name (default: the program's)")
    p.add_argument("--build-id", help="the build id (default: the one that the build stamped)")
    p.add_argument("--binary", help="the program (default: where the build puts it)")
    p.add_argument("--repo", default=str(REPO), help=argparse.SUPPRESS)
    p.add_argument("--stage-only", action="store_true", help="leave the unpacked folder and make no archive")
    p.add_argument("--dry-run", action="store_true", help="list what the archive would hold and make nothing")
    c = sub.add_parser("check", help="unpack a download, start it from another folder and check what it does")
    c.add_argument("archive")
    m = sub.add_parser("manifest", help="write SHA256SUMS and latest.json for the packages of a folder")
    m.add_argument("--dir", default="dist")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return {"package": package, "check": check, "manifest": manifest}[args.command](args)
    except PackageError as problem:
        print("package_game: %s" % problem, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
