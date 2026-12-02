# Downloads: the packages of a release

What a release's downloads are, how the game finds its data in one, how a release makes them and how to test one. The three downloads are built by the public repository's own workflow, from the source of the release's tag, with one tool, [`tools/package_game.py`](../tools/package_game.py). They are **not signed** (see below), and nothing on a page offers them yet (see "Next").

## The three downloads

| System | File | What it is | Needs |
|---|---|---|---|
| Windows | `Ants-X.Y.Z-windows-x86_64.zip` | a folder `Ants-X.Y.Z` with `AntsRemake.exe`, the SDL2 libraries and the data; the C runtime is linked into the program | Windows 10 or later, 64 bit |
| macOS | `Ants-X.Y.Z-macos-universal.dmg` | `Ants.app` for Apple silicon and Intel, with SDL2 and SDL2_ttf inside it (their run paths are inside the app) and the data in its `Resources`; signed ad hoc, which Apple silicon needs to start a program, and no more | macOS 11 or later |
| Linux | `Ants-X.Y.Z-linux-x86_64.tar.gz` | a folder `Ants-X.Y.Z` with a launcher `ants`, the program in `bin/`, the libraries it needs that a desktop may not have in `lib/` (SDL2, SDL2_ttf and theirs) and the data | a graphical desktop (X11 or Wayland), a sound server, and the C library of Ubuntu 22.04 or newer (Debian 12, Fedora 36) |

`SHA256SUMS` (the format of `sha256sum`) and `latest.json` list the files of the release. `latest.json` has the `version`, the `build_id` (the one that `ants --version` and the corner of the screen show) and, for each file, its `os`, `arch`, `name`, `bytes` and `sha256`; a download page and the game's check for a newer version read it.

The data is what the public repository holds for the game to run, chosen **by name** (`DATA` in the tool): `Original-Ants/ants.chd`, the maps `Original-Ants/Maps/*.LVL`, the music and the bundled fonts of `Original-Ants/`, and the HUD art `assets/hud_art/`. Nothing else of those folders can get in, so the original program, which may lie beside them on a developer's machine and is never part of the repository (`AGENTS.md`, rule 4), cannot; a download that holds a file called `Ants.exe` is refused. A download holds no server address but the game's own default, and no key or setting of anyone. The license and the notices of the parts (`LICENSE`, `THIRD_PARTY_NOTICES.md`) are in each, with a short `README.txt` for Windows and Linux (a note beside the app in the macOS image).

## Where the game finds its data

The game reads `Original-Ants/` and `assets/` by paths that are relative to one folder. [`data_root.hpp`](../include/ants_app/data_root.hpp) says which, in this order:

1. **The working folder, if it holds `Original-Ants/ants.chd`.** A run from the repository, the start scripts and the tests are never moved.
2. **The folder of the program** (SDL's base path: the folder of the executable; the `Resources` folder of a macOS app bundle), if it holds the data, **or the folder above it**, which is where the Linux download's `bin/ants` has it.
3. Else nothing changes: the paths stay relative, and the game stops with the path it looked for in its message, as it always has.

So the three downloads are laid out like this, and the same program starts from a desktop icon, a shortcut or any folder:

```text
Windows   Ants-X.Y.Z/AntsRemake.exe  SDL2.dll  SDL2_ttf.dll  Original-Ants/  assets/  LICENSE  THIRD_PARTY_NOTICES.md  README.txt
macOS     Ants.app/Contents/MacOS/ants  Frameworks/*.dylib  Resources/Original-Ants/  Resources/assets/  Resources/Ants.icns  Info.plist
Linux     Ants-X.Y.Z/ants (launcher)  bin/ants  lib/*.so*  Original-Ants/  assets/  LICENSE  THIRD_PARTY_NOTICES.md  README.txt
```

The Windows program is called `AntsRemake.exe` and not `ants.exe`: unpacked over the folder of the 1998 game, it must not replace that game's `Ants.exe`. An option that names a path (`--map`, `--settings`, `--screenshot`, `--replay`) means that path, as before.

**What a game writes** (the settings, the keys of a rejoin, the replays, the chat log) goes to the player's own folder that SDL names (`SDL_GetPrefPath("Ants", "Ants")`: `%APPDATA%\Ants\Ants` on Windows, `~/Library/Application Support/Ants/Ants` on a Mac, `~/.local/share/Ants/Ants` on Linux; `src/ants_app/config_store.cpp`), never into the download, which may be on a read-only disk image.

## How a release makes them

`.github/workflows/release-packages.yml` of the public repository runs when a release is published, and by hand (Actions, "Release packages", with the tag; **Attach** is off unless checked, so a first run can be looked at before a release gets files). One job per system builds the tag's source and runs the tool; the last job lists and attaches.

| Step | What it does |
|---|---|
| `package_game.py package --os OS --build-dir build --out dist` | makes the download and `NAME.package.json` beside it (version, build id, system, architecture). The version is the file `VERSION`, the build id the one that the build stamped into the program; a build of another version is refused. Two runs on the same files and the same `SOURCE_DATE_EPOCH` make the same bytes |
| `package_game.py check dist/FILE` | unpacks the download into a folder of its own, checks the file list, starts the program from an empty working folder with `--version` (the version and build of the file) and with `--headless --screenshot` (a page is drawn, and the font that the game loaded is inside the unpacked package), and fails if the program wrote anything into the package |
| `package_game.py manifest --dir dist` | `SHA256SUMS` and `latest.json`, from the packages of one version and one build; the release job then checks the sums with `sha256sum -c` |
| `gh release upload` | attaches the downloads, `SHA256SUMS` and `latest.json`; the only job with write access builds nothing |

Windows is built with the C runtime linked in (`/MT`), so a player needs no Visual C++ redistributable; if that does not link with the prebuilt SDL2 libraries, the job builds again with the DLL runtime and says so in a warning, and the download then needs the redistributable. macOS builds SDL2 2.32.10 and SDL2_ttf 2.24.0 from their releases (checked by hash, as the CI does) for both architectures, so that the program and its libraries have both. Linux builds on Ubuntu 22.04, the oldest runner, with the compiler's runtime linked in.

## Testing a package

```text
cmake --build build --target ants
python3 tools/package_game.py package --os macos --build-dir build --out dist --dry-run   # every file that it would hold; nothing is made (also for a system that this machine cannot build)
python3 tools/package_game.py package --os macos --build-dir build --out dist --stage-only # the unpacked folder, to start by hand
python3 tools/package_game.py package --os macos --build-dir build --out dist              # the download, and then
python3 tools/package_game.py check dist/Ants-*-macos-*.dmg
```

`tests/scripts/test_package_game.py` runs the tool on made-up trees (the layout of each system, what never gets in, the same bytes twice, the refusals, the list), on real programs that need a library of their own (macOS, universal files included, and Linux), and on the real game of this build, which it packages, starts from another folder and holds to write nothing into the package; `tests/scripts/test_release_packages_workflow.py` holds the workflow to its promises, and the suite 3.39 (`test_data_root`) the lookup of the data folder on folders in the shape of each package. The Windows download is made by the same code on any system and its layout is tested in the same way; running it is the workflow's job.

## What is not signed, and what a player sees

No download is signed with an identity, and the macOS app is not notarized. **Windows** may show the blue "Windows protected your PC" window the first time (More info, Run anyway); **macOS** stops the app the first time (System Settings, Privacy & Security, Open Anyway beside Ants; or Control-click the app, Open); **Linux** shows nothing. A checksum in `SHA256SUMS` tells that the file is the one that was released, not who made it. Signing is a later step: it needs accounts and certificates that the project does not have yet.

## Next

- A download page on the site (it picks the system, links the release's files and shows their checksums), a check at the game's start whether a newer version exists, and the setting "Fullscreen during matches" (windowed menus, full screen in a match). Each waits for an approved picture.
- A windowed client around the front page that starts the match in this game, full screen.
- An AppImage (the Linux folder is laid out as the inside of one), Linux and Windows builds for arm64, and signed and notarized downloads.
