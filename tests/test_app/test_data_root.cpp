// Tests of where a game that was unpacked from a download finds its data (include/ants_app/data_root.hpp, docs/DOWNLOAD_AND_CLIENT.md "Where the game finds its data"): the real lookup on folders in
// the shape of each package (the Windows folder, the Linux download with its `bin`, the macOS bundle's `Resources`), the working folder that holds the data and so wins, a program with no data
// near it, and a real headless Application that starts from a working folder that has no data at all because the config names the package's folder.
#include "ants_app/application.hpp"
#include "ants_app/data_root.hpp"
#include "ants_test_paths.hpp"

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iomanip>
#include <iostream>
#include <random>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
#include "../common/test_assert.hpp"

#if defined(_WIN32)
#include <process.h>
#define getpid _getpid
#else
#include <unistd.h>
#endif

using namespace ants;
using namespace ants::app;
namespace fs = std::filesystem;

static int g_test_count = 0;
static int g_test_failures = 0;
static int g_assert_count = 0;

inline void run_test_case(const std::string& name, const std::function<void()>& fn) {
    // ANTS_TEST_FILTER=text runs only the cases whose title contains the text (for working on one test and for mutation runs; run_tests.sh clears it)
    if (const char* filter = std::getenv("ANTS_TEST_FILTER")) {
        if (name.find(filter) == std::string::npos) return;
    }
    ++g_test_count;
    std::cout << "  RUNNING: " << std::left << std::setw(110) << name.substr(0, 110) << " ... " << std::flush;
    const int prev = g_test_failures;
    try {
        fn();
    } catch (const std::exception& e) {
        std::cout << "FAILED! Exception: " << e.what() << "\n";
        ++g_test_failures;
        return;
    }
    if (g_test_failures == prev) std::cout << "PASS\n";
}

namespace {

// A folder of this process alone, made new and removed with everything in it when the program ends
class Scratch {
public:
    Scratch() {
        std::random_device entropy;
        for (int attempt = 0; attempt < 1000; ++attempt) {
            char suffix[16];
            std::snprintf(suffix, sizeof suffix, "%06x", static_cast<unsigned>(entropy() & 0xFFFFFFu));
            const fs::path candidate = fs::temp_directory_path() / ("ants_data_root_" + std::to_string(static_cast<long>(getpid())) + "_" + suffix);
            std::error_code ec;
            if (fs::create_directory(candidate, ec) && !ec) {
                path_ = fs::canonical(candidate);
                return;
            }
        }
        throw std::runtime_error("cannot make a scratch folder");
    }
    ~Scratch() {
        std::error_code ec;
        fs::remove_all(path_, ec);
    }
    Scratch(const Scratch&) = delete;
    Scratch& operator=(const Scratch&) = delete;
    fs::path fresh(const std::string& tag) const {                  // an empty folder of its own
        const fs::path p = path_ / fs::u8path(tag);                  // (the tag is UTF-8: a test names folders with letters outside ASCII)
        std::error_code ec;
        fs::remove_all(p, ec);
        fs::create_directories(p);
        return p;
    }

private:
    fs::path path_;
};

Scratch& scratch() {
    static Scratch s;
    return s;
}

// A folder that holds the marker of the data (a small file in the archive's place: the lookup asks whether the file is there, nothing reads it)
fs::path with_marker(const fs::path& folder) {
    fs::create_directories(folder / "Original-Ants");
    std::ofstream(folder / kDataMarker, std::ios::binary) << "x";
    return folder;
}

// The folder's name as the lookup answers it: UTF-8, with a closing separator
std::string with_separator(const fs::path& folder) { return (folder / "").u8string(); }

// Every file and folder under a folder, as sorted names relative to it
std::vector<std::string> everything_under(const fs::path& folder) {
    std::vector<std::string> names;
    for (const fs::directory_entry& entry : fs::recursive_directory_iterator(folder)) names.push_back(fs::relative(entry.path(), folder).generic_string());
    std::sort(names.begin(), names.end());
    return names;
}

// The working folder of the process while a test case runs: another folder, then the old one back
class InFolder {
public:
    explicit InFolder(const fs::path& folder) : old_(fs::current_path()) { fs::current_path(folder); }
    ~InFolder() {
        std::error_code ec;
        fs::current_path(old_, ec);
    }
    InFolder(const InFolder&) = delete;
    InFolder& operator=(const InFolder&) = delete;

private:
    fs::path old_;
};

}  // namespace

int main(int argc, char* argv[]) {
    (void)argc;
    (void)argv;
    std::cout << "=== Where a downloaded game finds its data ===\n";

    TEST_CASE("DR1.1 A Windows folder: the data lies beside the program, and the working folder (a shortcut's, anywhere) has none") {
        const fs::path pkg = with_marker(scratch().fresh("windows"));
        const fs::path elsewhere = scratch().fresh("windows_cwd");
        ASSERT_EQ(find_data_root(elsewhere.string(), with_separator(pkg)), with_separator(pkg));
        ASSERT_EQ(find_data_root(elsewhere.string(), pkg.string()), with_separator(pkg));         // (a program folder with no closing separator is the same folder)
    } TEST_END();

    TEST_CASE("DR1.2 A Linux download: the program is in `bin`, the data is in the folder above it (the folder of the AppImage's usr, too)") {
        const fs::path pkg = with_marker(scratch().fresh("linux"));
        fs::create_directories(pkg / "bin");
        const fs::path elsewhere = scratch().fresh("linux_cwd");
        ASSERT_EQ(find_data_root(elsewhere.string(), with_separator(pkg / "bin")), with_separator(pkg));
    } TEST_END();

    TEST_CASE("DR1.3 A macOS bundle: SDL names the bundle's Resources folder, which holds the data") {
        const fs::path resources = with_marker(scratch().fresh("mac") / "Ants.app" / "Contents" / "Resources");
        const fs::path elsewhere = scratch().fresh("mac_cwd");
        ASSERT_EQ(find_data_root(elsewhere.string(), with_separator(resources)), with_separator(resources));
    } TEST_END();

    TEST_CASE("DR1.4 The folder above the program's is the last one that is looked in: the data two folders up is not found") {
        const fs::path pkg = with_marker(scratch().fresh("far"));
        fs::create_directories(pkg / "bin" / "deeper");
        const fs::path elsewhere = scratch().fresh("far_cwd");
        ASSERT_EQ(find_data_root(elsewhere.string(), with_separator(pkg / "bin" / "deeper")), std::string());
    } TEST_END();

    TEST_CASE("DR1.5 A working folder that holds the data wins, so a run from the repository, the start scripts and the tests are never moved") {
        const fs::path pkg = with_marker(scratch().fresh("both_pkg"));
        const fs::path repo = with_marker(scratch().fresh("both_repo"));
        ASSERT_EQ(find_data_root(repo.string(), with_separator(pkg)), std::string());
        ASSERT_EQ(find_data_root(repo.string(), std::string()), std::string());
    } TEST_END();

    TEST_CASE("DR1.6 The default working folder is the process's own: an empty name asks the folder that the process is in") {
        const fs::path pkg = with_marker(scratch().fresh("cwd_pkg"));
        const fs::path repo = with_marker(scratch().fresh("cwd_repo"));
        const fs::path empty = scratch().fresh("cwd_empty");
        {
            const InFolder in(repo);
            ASSERT_EQ(find_data_root(std::string(), with_separator(pkg)), std::string());
        }
        {
            const InFolder in(empty);
            ASSERT_EQ(find_data_root(std::string(), with_separator(pkg)), with_separator(pkg));
        }
    } TEST_END();

    TEST_CASE("DR1.7 No data near the program, no program folder at all, or a folder that does not exist: the paths stay as they are") {
        const fs::path nothing = scratch().fresh("nothing");
        const fs::path elsewhere = scratch().fresh("nothing_cwd");
        ASSERT_EQ(find_data_root(elsewhere.string(), with_separator(nothing)), std::string());
        ASSERT_EQ(find_data_root(elsewhere.string(), std::string()), std::string());
        ASSERT_EQ(find_data_root(elsewhere.string(), with_separator(nothing / "missing")), std::string());
    } TEST_END();

    TEST_CASE("DR1.8 A package folder with a letter outside ASCII in its path is found when the names are UTF-8, and is used where the game can open files by narrow names") {
        const std::string accented = std::string("Jos\xC3\xA9 Downloads");                                  // (a UTF-8 e with an acute accent: the folder of a player called Jose, as Windows spells it)
        const fs::path pkg = with_marker(scratch().fresh(accented + "/Ants-1.2.3"));
        const fs::path elsewhere = scratch().fresh("accent_cwd");
        std::string unusable = "not touched";
        const std::string root = find_data_root(elsewhere.u8string(), with_separator(pkg), &unusable);
#if defined(_WIN32)
        ASSERT_EQ(root, std::string());                                                                      // (the limit that data_root.hpp states: found, and not used, with its name given back)
        ASSERT_EQ(unusable, with_separator(pkg));
#else
        ASSERT_EQ(root, with_separator(pkg));
        ASSERT_TRUE(unusable.empty());
        ASSERT_TRUE(std::ifstream((root + kDataMarker).c_str(), std::ios::binary).good());                   // (the answer opens the archive's place by a narrow name)
#endif
    } TEST_END();

    TEST_CASE("DR1.9 A working folder with a letter outside ASCII in its name that holds the data wins, as any other") {
        const fs::path pkg = with_marker(scratch().fresh("accent_pkg"));
        const fs::path repo = with_marker(scratch().fresh(std::string("r\xC3\xA9po")));
        ASSERT_EQ(find_data_root(repo.u8string(), with_separator(pkg)), std::string());
    } TEST_END();

    TEST_CASE("DR2.1 A config's data paths go behind the folder, once, and every other path is left alone") {
        ApplicationConfig cfg;
        const ApplicationConfig plain{};
        cfg.settings_path = "my settings.ini";
        cfg.default_map_path = "my map.lvl";
        cfg.use_data_root("/pkg/");
        ASSERT_EQ(cfg.data_root, std::string("/pkg/"));
        ASSERT_EQ(cfg.chd_path, "/pkg/" + plain.chd_path);
        ASSERT_EQ(cfg.maps_dir, "/pkg/" + plain.maps_dir);
        ASSERT_EQ(cfg.midi_path, "/pkg/" + plain.midi_path);
        ASSERT_EQ(cfg.hud_art_dir, "/pkg/" + plain.hud_art_dir);
        ASSERT_EQ(cfg.settings_path, std::string("my settings.ini"));
        ASSERT_EQ(cfg.default_map_path, std::string("my map.lvl"));
        cfg.use_data_root("/pkg/");
        ASSERT_EQ(cfg.chd_path, "/pkg/" + plain.chd_path);                                          // (a second call does not put the folder in front twice)
    } TEST_END();

    TEST_CASE("DR3.1 A real application starts from a working folder that has no data when its config names the package's folder, and not without it") {
        const fs::path pkg = scratch().fresh("app_pkg");
        fs::create_directories(pkg / "Original-Ants" / "Maps");
        const fs::path source = fs::path(ORIGINAL_ASSETS_DIR);
        fs::copy_file(source / "ants.chd", pkg / kDataMarker);
        fs::copy_file(source / "Maps" / "TINY.LVL", pkg / "Original-Ants" / "Maps" / "TINY.LVL");
        for (const char* file : {"INTRO.MID", "LibreFranklin-Medium.ttf", "LibreFranklin-Black.ttf"}) fs::copy_file(source / file, pkg / "Original-Ants" / file);
        fs::create_directories(pkg / "assets");
        fs::copy(fs::path(ANTS_SOURCE_DIR) / "assets" / "hud_art", pkg / "assets" / "hud_art", fs::copy_options::recursive);
        const fs::path elsewhere = scratch().fresh("app_cwd");
        const InFolder in(elsewhere);
        ASSERT_EQ(find_data_root(std::string(), with_separator(pkg / "bin")), with_separator(pkg));
        {
            ApplicationConfig cfg;
            cfg.headless = true;
            cfg.lan_port = 0;
            Application app;
            ASSERT_FALSE(app.init(cfg));                                                            // (the relative paths point to a folder with no data: the old failure, as before)
        }
        ApplicationConfig cfg;
        cfg.headless = true;
        cfg.lan_port = 0;
        cfg.use_data_root(find_data_root(std::string(), with_separator(pkg / "bin")));
        const std::vector<std::string> before = everything_under(pkg);
        std::ostringstream log;                                                                      // (the renderer says where the numbers' face came from: the package's own Libre Franklin Black, by the path that the config's folder made; it says so whichever face draws the labels, which on Windows may be the system's Franklin Gothic)
        std::streambuf* const console = std::cout.rdbuf(log.rdbuf());
        Application app;
        const bool started = app.init(cfg);
        app.run_frame_with_delta(0.05f);
        std::cout.rdbuf(console);
        ASSERT_TRUE(started);
        ASSERT_TRUE(log.str().find("Numbers font: " + with_separator(pkg) + "Original-Ants/LibreFranklin-Black.ttf") != std::string::npos);
        ASSERT_TRUE(everything_under(pkg) == before);                                                // (nothing is written into the package: the settings and the rejoin keys go to the per-user folder)
    } TEST_END();

    std::cout << "\n" << g_test_count << " tests, " << g_assert_count << " assertions, " << g_test_failures << " failures\n";
    if (g_test_failures == 0) {
        std::cout << "ALL TESTS PASSED\n";
        return 0;
    }
    std::cout << "SOME TESTS FAILED\n";
    return 1;
}
