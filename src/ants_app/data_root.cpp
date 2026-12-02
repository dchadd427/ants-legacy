#include "ants_app/data_root.hpp"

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

std::string find_data_root(const std::string& working_folder, const std::string& program_dir) {
    std::error_code ec;
    const fs::path marker = fs::path(kDataMarker);
    if (fs::exists((working_folder.empty() ? fs::path(".") : fs::path(working_folder)) / marker, ec)) return {};
    if (program_dir.empty()) return {};
    fs::path here(program_dir);
    if (!here.has_filename()) here = here.parent_path();          // ("/x/bin/" names the folder bin: its parent_path is "/x/bin")
    if (here.empty()) return {};
    for (const fs::path& candidate : {here, here.parent_path()}) {
        if (candidate.empty()) continue;
        if (fs::exists(candidate / marker, ec)) return (candidate / "").string();
    }
    return {};
}

}  // namespace ants::app
