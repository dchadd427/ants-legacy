#include "ants_app/data_root.hpp"

#include <algorithm>
#include <filesystem>
#include <system_error>

#if !defined(__EMSCRIPTEN__)
  #if defined(__has_include)
    #if __has_include(<SDL.h>)
      #include <SDL.h>
    #elif __has_include(<SDL2/SDL.h>)
      #include <SDL2/SDL.h>
    #endif
  #else
    #include <SDL2/SDL.h>
  #endif
#endif

namespace ants::app {

namespace fs = std::filesystem;

std::string program_folder() {
#if defined(__EMSCRIPTEN__)
    return {};
#else
    char* base = SDL_GetBasePath();                       // (SDL_free'd: SDL's own memory)
    if (base == nullptr) return {};
    std::string folder = base;
    SDL_free(base);
    return folder;
#endif
}

std::string find_data_root(const std::string& working_folder, const std::string& program_dir, std::string* unusable) {
    if (unusable != nullptr) unusable->clear();
    std::error_code ec;
    const fs::path marker = fs::path(kDataMarker);
    if (fs::exists((working_folder.empty() ? fs::path(".") : fs::u8path(working_folder)) / marker, ec)) return {};
    if (program_dir.empty()) return {};
    fs::path here = fs::u8path(program_dir);                      // (SDL's base path is UTF-8: MSVC reads a narrow string as the system's code page, so fs::path(program_dir) would name another folder)
    if (!here.has_filename()) here = here.parent_path();          // ("/x/bin/" names the folder bin: its parent_path is "/x/bin")
    if (here.empty()) return {};
    for (const fs::path& candidate : {here, here.parent_path()}) {
        if (candidate.empty()) continue;
        if (!fs::exists(candidate / marker, ec)) continue;
        std::string root = (candidate / "").u8string();
#if defined(_WIN32)
        // The limit: the game opens its files by narrow names (std::ifstream, fopen: the system's code page on Windows; SDL and SDL_ttf: UTF-8), and the two read a letter outside ASCII differently. So
        // the folder is found, and a path with such a letter is not used (nothing is half used): the caller tells the player where the game looked.
        if (std::any_of(root.begin(), root.end(), [](char c) { return static_cast<unsigned char>(c) >= 0x80; })) {
            if (unusable != nullptr) *unusable = root;
            return {};
        }
#endif
        return root;
    }
    return {};
}

}  // namespace ants::app
