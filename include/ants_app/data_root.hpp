// Where the game finds its own data files when it was installed as a package (docs/DOWNLOAD_AND_CLIENT.md, "Where the game finds its data").
//
// The game reads `Original-Ants/` (the archive, the maps, the music, the fonts) and `assets/` (the HUD art) by paths that are written relative to one folder. A run from the
// repository, the start scripts and the tests have that folder as their working folder, and nothing here changes it. A game that was unpacked from a download has the data next to
// its program, and is started from anywhere (a desktop icon has the system's own working folder), so it takes the folder of its program instead.
#pragma once

#include <string>

namespace ants::app {

/// The file whose presence makes a folder the data folder of the game.
inline constexpr const char* kDataMarker = "Original-Ants/ants.chd";

/// The folder of the program as SDL tells it, with a closing separator: the folder of the executable, but the `Resources` folder of a macOS application bundle. "" when the system
/// does not tell (and always in the web build, whose data is in its own file system).
std::string program_folder();

/// The data folder of a packaged game, with a closing separator, or "" for "the paths as they are, relative to the working folder".
///   1. A working folder that holds the data wins: "" (a run from the repository, the start scripts and the tests are never moved).
///   2. Else the first of these folders that holds the data: `program_dir`, and the folder above it (the download's `bin/ants` has its data in the folder above `bin`).
///   3. Else "": the game then fails the way it always has when the data is missing, with the path it looked for in its message.
/// `working_folder` is where the relative paths point to ("" is the process's working folder); `program_dir` is program_folder()'s answer (a parameter, so that a test can name a
/// package it made). Both are UTF-8, as SDL gives them, and are read as UTF-8 on every system (fs::u8path), so a package folder with an accented letter in its name is found.
/// The answer is UTF-8 too, the narrow name that the rest of the game opens files with. On Windows that holds for plain ASCII names only (the C library reads a narrow name in the system's code
/// page and SDL in UTF-8): a folder that has the data but a letter outside ASCII in its path is not used, the answer is "", and `*unusable` (when given) gets its name, so that the caller can say where
/// it looked. On every other system the answer is the folder, whatever its letters; `*unusable` stays empty.
std::string find_data_root(const std::string& working_folder, const std::string& program_dir, std::string* unusable = nullptr);

}  // namespace ants::app
