#pragma once

// What `bot_arena --duel` counts of a match between a lone seat and a pair, from the engine after every tick (docs/BOT_DUEL.md). Read-only: a match
// under the tally ends on the same state hash as without it.
//
//   attack runs   the blows of enemy ants on the ants of one seat, with no more than kRunGap ticks between two of them. A run is answered by the seat when one of its ants
//                 lands a blow on a side that struck, from the first blow of the run to kRunGap ticks after its last. It is answered by the ally when no ant of the seat did and
//                 an ant of the ally lands such a blow within kAllyTiles tiles of a blow of the run. Every other run is unanswered.
//   walled in     the seconds (a sample every 20 ticks) in which the ants of the seat could walk from their hill to no pile with units left, while the map still held food on a
//                 pile that the hill could walk to at the start
//
// The blows are those of the people numbers (bot_watch_people.hpp: an ant in its strike clip within two tiles of an ant that lost hit points).

#include <algorithm>
#include <array>
#include <cstdint>
#include <cstdlib>
#include <memory>
#include <vector>

#include "ants_ai/bot_view.hpp"
#include "ants_ai/map_info.hpp"
#include "ants_sim/sim_engine.hpp"
#include "bot_watch_people.hpp"

namespace ants::watch {

struct DuelSeat {
    uint32_t runs{0};                    // attack runs on the seat's ants
    uint32_t answered_own{0};            // ... that the seat answered
    uint32_t answered_ally{0};           // ... that only its ally answered
    uint32_t walled_seconds{0};
    uint32_t blows{0};                   // the blows that the seat's ants landed on enemy ants
    uint32_t bomb_hits{0};               // bombs of the seat that hurt an enemy ant
    uint32_t unanswered() const noexcept { return runs - answered_own - answered_ally; }
};

class DuelTally {
public:
    static constexpr uint64_t kRunGap = 160;         // 8 seconds
    static constexpr int32_t kAllyTiles = 10;
    static constexpr uint64_t kSample = 20;          // one second

    /// After every tick
    void tick(const sim::SimulationEngine& engine) {
        people_.tick(engine);
        const sim::WorldState& ws = engine.get_world_state();
        for (uint8_t s = 0; s < sim::MAX_PLAYERS; ++s) ally_[s] = ws.player_alliances[s];
        if (map_ == nullptr) map_ = std::make_unique<ai::MapInfo>(engine);
        if (engine.current_tick() % kSample != 0 || engine.is_match_over()) return;
        for (uint8_t s = 0; s < sim::MAX_PLAYERS; ++s) {
            if (map_->hill(s).present && walled_in(engine, s)) ++walled_[s];
        }
    }

    /// Whether the ants of `seat` can walk from their hill to no pile with units left, although a pile that the hill reached at the start still holds food
    bool walled_in(const sim::SimulationEngine& engine, uint8_t seat) const {
        const ai::BotView view = ai::BotView::build(engine, seat, map_.get());
        const std::vector<uint8_t>& mask = view.walkable_mask(seat);
        const ai::MapInfo::NowField field = map_->field_now(view.grid(), seat, view.walk_context(), mask);
        bool food_left = false;
        for (const ai::PileView& p : view.piles()) {
            const ai::PileInfo* info = map_->pile(p.index);
            food_left = food_left || (info != nullptr && info->approach[seat].reachable());
            if (map_->approach_now(view.grid(), p.index, field).reachable()) return false;
        }
        return food_left;
    }

    /// At the end of the match
    void finish() {
        people_.finish();
        for (DuelSeat& s : seats_) s = DuelSeat{};
        if (!people_.started()) return;
        const std::vector<Blow>& blows = people_.people().blows();
        const auto enemy = [&](uint8_t a, uint8_t b) { return a != b && ally_[a] != b; };
        for (uint8_t s = 0; s < sim::MAX_PLAYERS; ++s) {
            DuelSeat& out = seats_[s];
            out = counted_runs(blows, s, ally_[s]);
            out.walled_seconds = walled_[s];
            for (const Blow& b : blows) out.blows += b.striker_seat == s && enemy(s, b.victim_seat) ? 1u : 0u;
            out.bomb_hits = people_.people().seat(s).mine_hits_enemy;
        }
    }

    /// The attack runs on `seat` (whose ally is `ally`, sim::ALLIANCE_NONE: none) in the blows of a match, in order of their ticks
    static DuelSeat counted_runs(const std::vector<Blow>& blows, uint8_t seat, uint8_t ally) {
        DuelSeat out;
        const auto friendly = [&](uint8_t t) { return t == seat || t == ally; };
        size_t i = 0;
        while (i < blows.size()) {
            const auto on_seat = [&](const Blow& b) { return b.victim_seat == seat && !friendly(b.striker_seat); };
            if (!on_seat(blows[i])) {
                ++i;
                continue;
            }
            std::vector<const Blow*> run{&blows[i]};
            size_t j = i + 1;
            for (; j < blows.size() && blows[j].tick <= run.back()->tick + kRunGap; ++j) {
                if (on_seat(blows[j])) run.push_back(&blows[j]);
            }
            uint32_t sides = 0;                                          // the seats that struck in the run
            for (const Blow* b : run) sides |= 1u << b->striker_seat;
            bool own = false;
            bool helped = false;
            for (const Blow& b : blows) {
                if (b.tick < run.front()->tick || b.tick > run.back()->tick + kRunGap || ((sides >> b.victim_seat) & 1u) == 0) continue;
                own = own || b.striker_seat == seat;
                if (ally < sim::MAX_PLAYERS && b.striker_seat == ally) {
                    for (const Blow* r : run) helped = helped || std::max(std::abs(r->at.x - b.at.x), std::abs(r->at.y - b.at.y)) <= kAllyTiles;
                }
            }
            ++out.runs;
            out.answered_own += own ? 1u : 0u;
            out.answered_ally += !own && helped ? 1u : 0u;
            while (i < blows.size() && blows[i].tick <= run.back()->tick) ++i;      // the next run begins after the last blow of this one
        }
        return out;
    }

    const DuelSeat& seat(uint8_t s) const noexcept { return seats_[s < sim::MAX_PLAYERS ? s : 0]; }

private:
    PeopleObserver people_;
    std::unique_ptr<ai::MapInfo> map_;
    std::array<uint8_t, sim::MAX_PLAYERS> ally_{sim::ALLIANCE_NONE, sim::ALLIANCE_NONE, sim::ALLIANCE_NONE, sim::ALLIANCE_NONE};
    std::array<uint32_t, sim::MAX_PLAYERS> walled_{};
    std::array<DuelSeat, sim::MAX_PLAYERS> seats_{};
};

}  // namespace ants::watch
