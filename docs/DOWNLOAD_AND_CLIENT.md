# Downloads: the packages of a release

What a release's downloads are, how the game finds its data in one, how a release makes them and how to test one. The three downloads are built by the public repository's own workflow, from the source of the release's tag, with one tool, [`tools/package_game.py`](../tools/package_game.py). They are **not signed** (see below).

## The three downloads

| System | File | What it is | Needs |
|---|---|---|---|
| Windows | `Ants-X.Y.Z-windows-x86_64.zip` | a folder `Ants-X.Y.Z` with `AntsRemake.exe`, the SDL2 libraries and the data; the C runtime is linked into the program | Windows 10 or later, 64 bit |
| macOS | `Ants-X.Y.Z-macos-universal.dmg` | `Ants.app` for Apple silicon and Intel, with SDL2 and SDL2_ttf inside it (their run paths are inside the app) and the data in its `Resources`; signed ad hoc, which Apple silicon needs to start a program, and no more | macOS 11 or later |
| Linux | `Ants-X.Y.Z-linux-x86_64.tar.gz` | a folder `Ants-X.Y.Z` with a launcher `ants`, the program in `bin/`, the libraries it needs that a desktop may not have in `lib/` (SDL2, SDL2_ttf and theirs) and the data | a graphical desktop (X11 or Wayland), a sound server, and the C library of Ubuntu 22.04 or newer (Debian 12, Fedora 36) |

`SHA256SUMS` (the format of `sha256sum`) and `latest.json` list the files of the release. `latest.json` has the `version`, the `build_id` (the one that `ants --version` and the corner of the screen show) and, for each file, its `os`, `arch`, `name`, `bytes` and `sha256`, and for the Windows file its `runtime` (`static`: the C runtime is linked into the program; `dynamic`: the download needs the Visual C++ runtime); a download page and the game's check for a newer version read it.

The data is what the public repository holds for the game to run, chosen **by name** (`DATA` in the tool): `Original-Ants/ants.chd`, the maps `Original-Ants/Maps/*.LVL`, the music and the bundled fonts of `Original-Ants/`, and the HUD art `assets/hud_art/`. Nothing else of those folders can get in, so the original program, which may lie beside them on a developer's machine and is never part of the repository (`AGENTS.md`, rule 4), cannot; a download that holds a file called `Ants.exe` is refused. Three more guards hold the same line when a name is not enough: the files are taken from the files that git tracks (in a checkout), so a file that only lies in the working folder never ships; a link is never followed or packaged (a link named `INTRO.mp3` that points to the program is no data); and the first bytes of every data file must be what its name says (an `.mp3` starts with an ID3 tag or an audio frame, a `.ttf` with a font header, a `.png` with the PNG signature) and never those of a program (`MZ` in the first bytes, an ELF or Mach-O file, a script). A download holds no server address but the game's own default, and no key or setting of anyone. The license and the notices of the parts (`LICENSE`, `THIRD_PARTY_NOTICES.md`) are in each, with a short `README.txt` for Windows and Linux (a note beside the app in the macOS image), and the license text of every library that the download carries is in `licenses/NAME/` (see "The licenses of the libraries").

## Where the game finds its data

The game reads `Original-Ants/` and `assets/` by paths that are relative to one folder. [`data_root.hpp`](../include/ants_app/data_root.hpp) says which, in this order:

1. **The working folder, if it holds `Original-Ants/ants.chd`.** A run from the repository, the start scripts and the tests are never moved.
2. **The folder of the program** (SDL's base path: the folder of the executable; the `Resources` folder of a macOS app bundle), if it holds the data, **or the folder above it**, which is where the Linux download's `bin/ants` has it.
3. Else nothing changes: the paths stay relative, and the game stops with the path it looked for in its message, as it always has.

The folder names are UTF-8 (SDL's own) and are read as such on every system, so a package in `C:\Users\José\Downloads\Ants-X.Y.Z\` is found from any working folder. The limit is Windows': the game opens its files by narrow names, which the C library reads in the system's code page and SDL (the fonts) in UTF-8, and the two agree only for plain ASCII. A package whose whole path has a letter outside ASCII is therefore found and **not used**, and the game says so at its start, with the folder it found (`startup_error`), instead of failing on a missing archive: move the folder to a plain path (for example `C:\Games\Ants`). Every other system uses such a folder as it is.

So the three downloads are laid out like this, and the same program starts from a desktop icon, a shortcut or any folder:

```text
Windows   Ants-X.Y.Z/AntsRemake.exe  SDL2.dll  SDL2_ttf.dll  Original-Ants/  assets/  licenses/  LICENSE  THIRD_PARTY_NOTICES.md  README.txt
macOS     Ants.app/Contents/MacOS/ants  Frameworks/*.dylib  Resources/Original-Ants/  Resources/assets/  Resources/licenses/  Resources/Ants.icns  Info.plist
Linux     Ants-X.Y.Z/ants (launcher)  bin/ants  lib/*.so*  Original-Ants/  assets/  licenses/  LICENSE  THIRD_PARTY_NOTICES.md  README.txt
```

The Windows program is called `AntsRemake.exe` and not `ants.exe`: unpacked over the folder of the 1998 game, it must not replace that game's `Ants.exe`. An option that names a path (`--map`, `--settings`, `--screenshot`, `--replay`) means that path, as before.

**What a game writes** (the settings, the keys of a rejoin, the replays, the chat log) goes to the player's own folder that SDL names (`SDL_GetPrefPath("Ants", "Ants")`: `%APPDATA%\Ants\Ants` on Windows, `~/Library/Application Support/Ants/Ants` on a Mac, `~/.local/share/Ants/Ants` on Linux; `src/ants_app/config_store.cpp`), never into the download, which may be on a read-only disk image.

## How a release makes them

`.github/workflows/release-packages.yml` of the public repository runs when a release is published, and by hand (Actions, "Release packages", with the tag; **Attach** is off unless checked, so a first run can be looked at before a release gets files). The first job resolves the tag (as `refs/tags/TAG`) to one commit, and every job after it builds that commit, so a tag that moves during a run changes nothing. One job per system builds that source and runs the tool; the last job lists and attaches.

| Step | What it does |
|---|---|
| `package_game.py package --os OS --build-dir build --out dist` | makes the download and `NAME.package.json` beside it (version, build id, system, architecture, and for Windows the runtime). The version is the file `VERSION`, the build id the one that the build stamped into the program; a build of another version is refused. Two runs on the same files and the same `SOURCE_DATE_EPOCH` make the same bytes of the zip and of the tar (the disk image that `hdiutil` makes is not reproducible) |
| `package_game.py check dist/FILE` | unpacks the download into a folder of its own, checks the file list (no link, the first bytes of the data files, a license text for every library), on a Mac verifies the signature of the app (`codesign --verify`), starts the program from an empty working folder with `--version` (the version and build of the file) and with `--headless --screenshot` (a page is drawn, and the line `[Renderer] Numbers font: ...` names the package's own `LibreFranklin-Black.ttf`: the face of the labels may be the system's own, Windows' Franklin Gothic comes first, but the numbers' face is always the package's file, so the line shows where the data came from), and fails if the program added, removed or changed any file of the package (compared by content, not by name) |
| `package_game.py manifest --dir dist` | `SHA256SUMS` and `latest.json`, from the packages of one version and one build; the release job then checks the sums with `sha256sum -c` and writes the list into the summary of the run |
| `gh release upload` | attaches the downloads, `SHA256SUMS` and `latest.json`; the only job with write access builds nothing |

Windows is built with the C runtime linked in (`/MT`), so a player needs no Visual C++ redistributable; if that does not link with the prebuilt SDL2 libraries, the job builds again with the DLL runtime and says so in a warning and in the summary of the run, and the download then needs the redistributable. Which of the two it is stands in `latest.json` (`runtime`: `static` or `dynamic`), so that a download page and the first reader of the run see it, and the job holds the claim against what the program imports (`dumpbin`). macOS builds SDL2 2.32.10 and SDL2_ttf 2.24.0 from their releases (checked by hash, as the CI does) for both architectures, so that the program and its libraries have both. Linux builds on Ubuntu 22.04, the oldest runner, with the compiler's runtime linked in.

## The licenses of the libraries

Each download has the license text of every library it carries, in `licenses/NAME/` (`licenses/` of the package; `Resources/licenses/` of the app), and `check` fails for a library with no text there. A library counts by its file name without `lib`, the extension and the version (`libSDL2-2.0.so.0`, `libSDL2-2.0.0.dylib` and `SDL2.dll` are all `SDL2`). The texts come from what the build has: for Windows and macOS from a folder that the workflow gives `--licenses` (`NAME/FILES`: the license files of the SDL2 and SDL2_ttf archives that were built with, and the FreeType and HarfBuzz files of the SDL2_ttf sources); for Linux from the Debian package that owns each library (`/usr/share/doc/PACKAGE/copyright`), else from the license files that lie beside the library's own folder (a Homebrew keg on a developer's Mac). SDL2_ttf of Windows and macOS carries FreeType and HarfBuzz inside it, so those two have a text of their own there. Which versions each download holds: `THIRD_PARTY_NOTICES.md`.

## Testing a package

```text
cmake --build build --target ants
python3 tools/package_game.py package --os macos --build-dir build --out dist --dry-run   # every file that it would hold; nothing is made (also for a system that this machine cannot build)
python3 tools/package_game.py package --os macos --build-dir build --out dist --stage-only # the unpacked folder, to start by hand
python3 tools/package_game.py package --os macos --build-dir build --out dist              # the download, and then
python3 tools/package_game.py check dist/Ants-*-macos-*.dmg
```

`tests/scripts/test_package_game.py` runs the tool on made-up trees (the layout of each system, what never gets in, the same bytes twice, the refusals, the list), on real programs that need a library of their own (macOS, universal files included, and Linux), and on the real game of this build, which it packages, starts from another folder and holds to write nothing into the package; `tests/scripts/test_release_packages_workflow.py` holds the parsed workflow to its properties (its triggers, its permissions, its pins, a hash for every download, one commit for every job), and the suite 3.39 (`test_data_root`) the lookup of the data folder on folders in the shape of each package. The Windows download is made by the same code on any system and its layout is tested in the same way; running it is the workflow's job.

## What is not signed, and what a player sees

No download is signed with an identity, and the macOS app is not notarized. **Windows** may show the blue "Windows protected your PC" window the first time (More info, Run anyway); **macOS** stops the app the first time, because it is not notarized (macOS 15 and later no longer let Control-click, Open past that: try to open Ants once, then System Settings, Privacy & Security, scroll to the message about Ants and choose Open Anyway); **Linux** shows nothing. A checksum in `SHA256SUMS` tells that the file is the one that was released, not who made it. Signing is a later step: it needs accounts and certificates that the project does not have yet.
