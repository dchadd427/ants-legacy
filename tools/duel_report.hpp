#pragma once

// The text of `bot_arena --duel` (docs/BOT_DUEL.md): one line for each seat of a match, and at the end of a run the means of each seat and, for a
// match of two sides, of each side.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <map>
#include <string>
#include <utility>
#include <vector>

#include "ants_ai/arena.hpp"
#include "duel_tally.hpp"

namespace ants::watch {

/// The numbers of one seat in one match
struct DuelRow {
    static constexpr size_t kNumbers = 18;
    static const char* name(size_t i) noexcept {
        static const char* const kNames[kNumbers] = {"score",  "banked",  "loot_home", "raids",  "raid_points", "raided",  "hatched", "kills",    "ants_lost",
                                                     "blows",  "runs",    "own",       "ally",   "unanswered",  "walled_s", "bombs",   "bomb_hits", "fires"};
        return kNames[i];
    }
    uint8_t seat{0};
    std::array<int64_t, kNumbers> v{};
};

inline DuelRow duel_row(const ai::ArenaSeatResult& r, const DuelSeat& d) {
    DuelRow row;
    row.seat = r.spec.seat;
    row.v = {r.score,       r.banked,     r.steal_points,     r.raids,          r.raid_points, r.raided,       r.hatched,        r.kills,       r.losses,
             d.blows,       d.runs,       d.answered_own,      d.answered_ally,  d.unanswered(),     d.walled_seconds, r.bombs_planted, d.bomb_hits, r.fires_lit};
    return row;
}

inline std::string duel_line(const std::string& label, const DuelRow& row) {
    std::string out = "DUEL " + label;
    for (size_t i = 0; i < DuelRow::kNumbers; ++i) out += std::string(" ") + DuelRow::name(i) + "=" + std::to_string(row.v[i]);
    return out;
}

/// The matches of a run. `side_of[seat]` says which side a seat is on (the same number: one side).
class DuelSummary {
public:
    struct Match {
        std::vector<DuelRow> rows;
        std::array<uint8_t, 4> side_of{0, 1, 2, 3};
    };
    void add(const std::string& label_of_run, Match match) { matches_.emplace(label_of_run, std::move(match)); }
    bool empty() const noexcept { return matches_.empty(); }

    /// With `per_match` the lines of every match come first (in the order of the labels, whatever order the matches ended in)
    std::vector<std::string> lines(bool per_match) const {
        std::vector<std::string> out;
        if (matches_.empty()) return out;
        if (per_match) {
            for (const auto& m : matches_) {
                for (const DuelRow& row : m.second.rows) out.push_back(duel_line(m.first + " seat=" + std::to_string(static_cast<unsigned>(row.seat)), row));
            }
        }
        std::map<uint8_t, std::array<double, DuelRow::kNumbers>> seats;      // by seat: the sums
        std::map<uint8_t, uint32_t> seat_matches;
        for (const auto& m : matches_) {
            for (const DuelRow& row : m.second.rows) {
                for (size_t i = 0; i < DuelRow::kNumbers; ++i) seats[row.seat][i] += static_cast<double>(row.v[i]);
                ++seat_matches[row.seat];
            }
        }
        for (const auto& s : seats) out.push_back(means_line("seat " + std::to_string(static_cast<unsigned>(s.first)), s.second, seat_matches[s.first]));
        sides(out);
        return out;
    }

private:
    static std::string means_line(const std::string& who, const std::array<double, DuelRow::kNumbers>& sums, uint32_t n) {
        std::string out = "DUEL mean " + who + " (" + std::to_string(n) + " matches):";
        for (size_t i = 0; i < DuelRow::kNumbers; ++i) {
            char buf[64];
            std::snprintf(buf, sizeof buf, " %s=%.1f", DuelRow::name(i), sums[i] / static_cast<double>(std::max(n, 1u)));
            out += buf;
        }
        return out;
    }
    // A run of matches of two sides, one of one seat and one of two: the margin of the pair over the lone seat, who won, and what became of the weaker one of the pair
    void sides(std::vector<std::string>& out) const {
        std::vector<double> margins;
        double weaker = 0;
        double lone_score = 0;
        double pair_score = 0;
        uint32_t lone_wins = 0;
        uint32_t pair_wins = 0;
        uint32_t collapsed = 0;
        for (const auto& m : matches_) {
            std::map<uint8_t, std::vector<const DuelRow*>> by_side;
            for (const DuelRow& row : m.second.rows) by_side[m.second.side_of[row.seat & 3u]].push_back(&row);
            if (by_side.size() != 2) return;
            const std::vector<const DuelRow*>* lone = nullptr;
            const std::vector<const DuelRow*>* pair = nullptr;
            for (const auto& side : by_side) {
                if (side.second.size() == 1) lone = &side.second;
                if (side.second.size() == 2) pair = &side.second;
            }
            if (lone == nullptr || pair == nullptr) return;
            const int64_t a = lone->front()->v[0];
            const int64_t b = (*pair)[0]->v[0] + (*pair)[1]->v[0];
            const int64_t low = std::min((*pair)[0]->v[0], (*pair)[1]->v[0]);
            margins.push_back(static_cast<double>(b - a));
            lone_score += static_cast<double>(a);
            pair_score += static_cast<double>(b);
            weaker += static_cast<double>(low);
            lone_wins += a > b ? 1u : 0u;
            pair_wins += b > a ? 1u : 0u;
            collapsed += low <= kCollapsedScore ? 1u : 0u;
        }
        const double n = static_cast<double>(margins.size());
        double mean = 0;
        for (const double m : margins) mean += m / n;
        double square = 0;
        for (const double m : margins) square += (m - mean) * (m - mean);
        const double error = margins.size() > 1 ? std::sqrt(square / (n - 1) / n) : 0.0;
        char buf[400];
        std::snprintf(buf, sizeof buf,
                      "DUEL sides (%zu matches): lone_score=%.1f pair_score=%.1f pair_margin=%.1f (standard error %.1f) lone_wins=%u pair_wins=%u weaker_of_pair=%.1f "
                      "matches_with_the_weaker_at_%lld_or_less=%u",
                      margins.size(), lone_score / n, pair_score / n, mean, error, lone_wins, pair_wins, weaker / n, static_cast<long long>(kCollapsedScore), collapsed);
        out.push_back(buf);
    }

    static constexpr int64_t kCollapsedScore = 100;
    std::map<std::string, Match> matches_;       // by a label of the match: the lines come out the same for any number of threads
};

}  // namespace ants::watch
