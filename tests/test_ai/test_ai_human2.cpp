// The bench bot `human2` and what `bot_arena --duel` counts (docs/BOT_DUEL.md). The scenes seat the bot at a rig of the real controller's Hard profile (a look
// every 4 ticks, a reaction of 8) on a 60 by 60 field of grass and let the engine play what it orders: seat 1's hill is the nearest to its own, so it is the victim, seat 2's is farther.
// Nothing here changes how a shipped bot plays.
//
//   AI62.1  the kind is known to the bench factory and not to make_bot; a whole match against two Hard bots as a team: every order allowed, the commands replay without a bot, played twice alike
//   AI62.2  a Fire Ant shuts its own thief hole with three fire walls
//   AI62.3  a Fire Ant puts out the walls that stand round its own gate
//   AI62.4  with the victim's hole walled, a Fire Ant puts a wall out and the waiting Thief raids; with no Fire Ant the Thief is given no raid
//   AI62.5  several Thieves raid the nearer enemy hill; they raid the farther one only while the nearer one's box shows too little
//   AI62.6  the wall round the victim's gate: none before its minute, walls after it
//   AI62.7  a Bomber lays the fence between its own hill and the victim's first, and bombs near the victim's gate only from their minute on
//   AI62.8  a Fire Ant fights an enemy ant near its own hill
//   AI62.9  a hurt ant is sent home early and a loaded ant that stands is clicked home
//   AI62.10 the attack runs of a match: where one ends, and who answered it
//   AI62.11 walled in: the ants of a seat can walk from their hill to no food
//   AI62.12 a match under the duel tally ends on the same state hash, and the summary of two sides counts the margin and the weaker of the pair
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <string>
#include <vector>

#include "ai_test.hpp"
#include "ants_ai/arena.hpp"
#include "ants_ai/standard_tasks.hpp"
#include "b41_helpers.hpp"
#include "bench_aggressor.hpp"
#include "duel_report.hpp"

using namespace ai_test;
using namespace ants;
using namespace ants::ai;
using namespace b41;

namespace {

constexpr TileCoord kHills[3] = {{4, 4}, {30, 4}, {4, 50}};          // seat 1 is the nearer enemy

// A field of grass with three hills and the bench bot at seat 0
class Scene {
public:
    sim::SimulationEngine sim;
    watch::PeopleObserver seen;

    explicit Scene(uint32_t seed) {
        sim.init_test_world(60, 60, seed, 14400 * sim::TICK_MS);
        for (uint8_t p = 0; p < 3; ++p) sim.grid_mut().set_anthill(p, kHills[p]);
    }
    void wall(TileCoord t, uint8_t owner) { sim.grid_mut().place_firewall(static_cast<uint32_t>(t.x), static_cast<uint32_t>(t.y), owner); }
    // the three tiles in front of the thief hole of the hill of `seat`
    static std::vector<TileCoord> hole(uint8_t seat) {
        return {TileCoord{kHills[seat].x + 4, kHills[seat].y + 1}, TileCoord{kHills[seat].x + 4, kHills[seat].y + 2}, TileCoord{kHills[seat].x + 4, kHills[seat].y + 3}};
    }
    size_t walls_among(const std::vector<TileCoord>& tiles) const {
        size_t n = 0;
        for (const TileCoord& t : tiles) n += sim.grid().has_fire_at(t) ? 1u : 0u;
        return n;
    }
    // The world must be built before start(): the rig analyses the map
    void start() { rig_ = std::make_unique<Rig>(sim, 0, Level::Hard, std::make_unique<bench::Human2Bot>(Level::Hard), 4, 8); }
    void run(uint64_t n) {
        for (uint64_t i = 0; i < n; ++i) {
            rig_->tick();
            seen.tick(sim);
        }
    }
    Rig& rig() { return *rig_; }
    bench::Human2Bot& bot() { return rig_->as<bench::Human2Bot>(); }
    // the special orders of `ant`, as (tick of the look, tile)
    std::vector<std::pair<uint64_t, TileCoord>> specials(uint32_t ant) const {
        std::vector<std::pair<uint64_t, TileCoord>> out;
        for (const auto& p : rig_->proposed) {
            if (p.second.type == CommandType::GroupSpecial && p.second.ants == std::vector<uint32_t>{ant}) out.emplace_back(p.first, TileCoord{p.second.tile_x, p.second.tile_y});
        }
        return out;
    }

private:
    std::unique_ptr<Rig> rig_;
};

bool on_mound(uint8_t seat, TileCoord t) { return t.x >= kHills[seat].x && t.x <= kHills[seat].x + 3 && t.y >= kHills[seat].y && t.y <= kHills[seat].y + 3; }

// A match on TREASURE: human2 at seat 0 against two standard Hard bots that start as a team
ArenaSpec duel_spec(uint32_t seed, uint64_t ticks) {
    ArenaSpec spec;
    spec.level = &level_of("TREASURE");
    spec.seed = seed;
    spec.max_ticks = ticks;
    for (uint8_t seat = 0; seat < 3; ++seat) {
        BotSpec b;
        b.seat = seat;
        b.kind = seat == 0 ? "human2" : "standard";
        b.level = Level::Hard;
        spec.bots.push_back(b);
    }
    spec.teams = sim::StartTeams{true, 1, 2};
    spec.extra_kinds = {"human2"};
    spec.factory = [](const BotSpec& b) -> std::unique_ptr<Bot> {
        std::unique_ptr<Bot> bench = bench::make_bench_bot(b.kind, b.level);
        return bench != nullptr ? std::move(bench) : make_bot(b);
    };
    return spec;
}

watch::Blow blow(uint64_t tick, uint8_t striker_seat, uint8_t victim_seat, TileCoord at = {10, 10}) {
    watch::Blow b;
    b.tick = tick;
    b.striker_seat = striker_seat;
    b.victim_seat = victim_seat;
    b.at = at;
    return b;
}

// the number that follows `key=` in the line that begins with `prefix`; a failure of the test (and -1) when there is none
double number_of(const std::vector<std::string>& lines, const std::string& prefix, const std::string& key) {
    for (const std::string& line : lines) {
        if (line.rfind(prefix, 0) != 0) continue;
        const size_t at = line.find(" " + key + "=");
        if (at != std::string::npos) return std::atof(line.c_str() + at + key.size() + 2);
    }
    return -1;
}

}  // namespace

void run_human2_tests() {
    TEST_CASE("AI62.1 The Bench Bot human2: Known To The Bench Factory And Not To make_bot; A Whole Match Against Two Hard Bots As A Team: Every Order Allowed, The Commands Replay Without A Bot, Played Twice Alike, And It Takes Its Types, Strikes, Raids, Bombs And Lights Walls") {
        ASSERT_FALSE(known_bot_kind("human2"));
        BotSpec spec;
        spec.kind = "human2";
        ASSERT_TRUE(make_bot(spec) == nullptr);
        ASSERT_EQ(bench::bench_kind_of("HUMAN2"), std::string("human2"));
        ASSERT_EQ(std::string(bench::make_bench_bot("human2", Level::Hard)->kind()), std::string("human2"));
        ArenaSpec match = duel_spec(5, 14400);
        match.record = true;
        const ArenaResult first = play_match(match);
        ASSERT_TRUE(first.error.empty());
        const ArenaSeatResult& lone = first.seats[0];
        ASSERT_EQ(lone.runs, std::string("human2"));
        ASSERT_EQ(lone.stats.filtered, 0u);
        ASSERT_EQ(lone.stats.rejected, 0u);
        ASSERT_TRUE(lone.banked > 0);
        ASSERT_TRUE(lone.attack_orders > 0);
        ASSERT_TRUE(lone.raids > 0);
        ASSERT_TRUE(lone.bombs_planted > 0);
        ASSERT_TRUE(lone.fires_lit >= 3u);
        for (const sim::AntType kind : {sim::AntType::Fire, sim::AntType::Thief, sim::AntType::Bomber}) ASSERT_TRUE(lone.took[static_cast<size_t>(kind)] >= 1u);
        const ReplayResult replay = replay_commands(match, first);
        ASSERT_TRUE(replay.ok);
        const ArenaResult second = play_match(duel_spec(5, 14400));
        ASSERT_EQ(first.hash, second.hash);
    } TEST_END();

    TEST_CASE("AI62.2 A Fire Ant Shuts Its Own Thief Hole With Three Fire Walls") {
        Scene s(622);
        s.sim.spawn_unit(0, sim::AntType::Fire, TileCoord{12, 7});
        s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 40});
        s.start();
        s.run(900);
        ASSERT_EQ(s.walls_among(Scene::hole(0)), size_t{3});
        ASSERT_TRUE(s.bot().counts().own_walls >= 3u);
        ASSERT_EQ(s.bot().victim(), 1);
    } TEST_END();

    TEST_CASE("AI62.3 A Fire Ant Puts Out The Walls That An Enemy Lit Round Its Own Gate") {
        Scene s(623);
        for (const TileCoord& t : Scene::hole(0)) s.wall(t, 0);
        const uint32_t fire = s.sim.spawn_unit(0, sim::AntType::Fire, TileCoord{12, 12});
        s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 40});
        // the row two tiles above the hill: part of the ring that seals the queue row
        const std::vector<TileCoord> ring = {{3, 2}, {4, 2}, {5, 2}, {6, 2}, {7, 2}};
        for (const TileCoord& t : ring) s.wall(t, 1);
        s.start();
        s.run(1500);
        ASSERT_EQ(s.walls_among(ring), size_t{0});
        ASSERT_TRUE(s.bot().counts().gate_cleared >= ring.size());
        ASSERT_FALSE(s.specials(fire).empty());
        ASSERT_EQ(s.walls_among(Scene::hole(0)), size_t{3});                                                    // its own hole stays shut
    } TEST_END();

    TEST_CASE("AI62.4 With The Victim's Hole Walled A Fire Ant Puts A Wall Out And The Waiting Thief Raids; With No Fire Ant The Thief Is Given No Raid") {
        for (const bool with_fire : {true, false}) {
            Scene s(624);
            for (const TileCoord& t : Scene::hole(0)) s.wall(t, 0);
            for (const TileCoord& t : Scene::hole(1)) s.wall(t, 1);
            const uint32_t thief = s.sim.spawn_unit(0, sim::AntType::Thief, TileCoord{40, 12});
            if (with_fire) s.sim.spawn_unit(0, sim::AntType::Fire, TileCoord{40, 6});
            s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 40});
            s.sim.set_player_score(1, 300);
            s.start();
            s.run(1200);
            if (with_fire) {
                ASSERT_TRUE(s.bot().counts().breaches >= 1u);
                ASSERT_TRUE(s.walls_among(Scene::hole(1)) < 3);
                ASSERT_TRUE(s.sim.get_player_score(1) < 300);                                                    // the raid went through
                ASSERT_TRUE(s.bot().counts().raid_orders >= 1u);
            } else {
                ASSERT_TRUE(s.specials(thief).empty());
                ASSERT_EQ(s.sim.get_player_score(1), 300);
            }
        }
    } TEST_END();

    TEST_CASE("AI62.5 Several Thieves Raid The Nearer Enemy Hill; They Raid The Farther One Only While The Nearer One's Box Shows Too Little") {
        for (const int32_t near_score : {600, 40}) {
            Scene s(625);
            for (const TileCoord& t : Scene::hole(0)) s.wall(t, 0);
            std::vector<uint32_t> thieves;
            for (const TileCoord t : {TileCoord{20, 20}, TileCoord{22, 20}, TileCoord{20, 22}}) thieves.push_back(s.sim.spawn_unit(0, sim::AntType::Thief, t));
            s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 40});
            s.sim.spawn_unit(2, sim::AntType::Worker, TileCoord{56, 56});
            s.sim.set_player_score(1, near_score);
            s.sim.set_player_score(2, 600);
            s.start();
            s.run(100);
            const uint8_t wanted = static_cast<uint8_t>(near_score >= 50 ? 1 : 2);
            for (const uint32_t id : thieves) {
                const auto orders = s.specials(id);
                ASSERT_FALSE(orders.empty());
                ASSERT_TRUE(on_mound(wanted, orders.front().second));
            }
        }
    } TEST_END();

    TEST_CASE("AI62.6 The Wall Round The Victim's Gate: No Wall Order There Before Its Minute, Walls On The Ring After It") {
        Scene s(626);
        for (const TileCoord& t : Scene::hole(0)) s.wall(t, 0);
        s.sim.spawn_unit(0, sim::AntType::Fire, TileCoord{22, 10});
        s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 56});
        s.start();
        s.run(bench::Human2Bot::kWallInFrom - 10);
        ASSERT_EQ(s.bot().counts().ring_walls, 0u);
        s.run(2000);
        HillInfo victim;
        victim.origin = kHills[1];
        size_t standing = 0;
        for (const TileCoord& t : SabotageTask::ring_of(victim)) standing += s.sim.grid().has_fire_at(t) ? 1u : 0u;
        ASSERT_TRUE(standing >= 6);
        ASSERT_TRUE(s.bot().counts().ring_walls >= 6u);
    } TEST_END();

    TEST_CASE("AI62.7 A Bomber Lays The Fence Between Its Own Hill And The Victim's First, And Bombs Near The Victim's Gate Only From Their Minute On") {
        Scene s(627);
        s.sim.spawn_unit(0, sim::AntType::Bomber, TileCoord{12, 12});
        s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 56});
        s.start();
        s.run(bench::Human2Bot::kVictimMinesFrom - 10);
        HillInfo own;
        own.entrance = TileCoord{kHills[0].x + 1, kHills[0].y + 1};
        HillInfo victim;
        victim.entrance = TileCoord{kHills[1].x + 1, kHills[1].y + 1};
        const std::vector<TileCoord> fence = bench::Human2Bot::fence_of(own, victim);
        size_t on_fence = 0;
        for (const TileCoord& t : fence) on_fence += s.sim.grid().has_bomb_at(t) ? 1u : 0u;
        ASSERT_TRUE(on_fence >= 6);
        for (const TileCoord& t : fence) ASSERT_TRUE(t.x > own.entrance.x && t.x < victim.entrance.x);          // across the way from one hill to the other
        ASSERT_EQ(s.bot().counts().victim_bombs, 0u);
        s.run(2400);
        ASSERT_TRUE(s.bot().counts().victim_bombs >= 1u);
        size_t near_gate = 0;
        for (int32_t y = 0; y < 12; ++y) {
            for (int32_t x = kHills[1].x - 3; x <= kHills[1].x + 6; ++x) near_gate += s.sim.grid().has_bomb_at(TileCoord{x, y}) ? 1u : 0u;
        }
        ASSERT_TRUE(near_gate >= 1);
    } TEST_END();

    TEST_CASE("AI62.8 A Fire Ant Fights An Enemy Ant Near Its Own Hill") {
        Scene s(628);
        for (const TileCoord& t : Scene::hole(0)) s.wall(t, 0);
        const uint32_t fire = s.sim.spawn_unit(0, sim::AntType::Fire, TileCoord{12, 8});
        const uint32_t foe = s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{9, 10});                        // 5 tiles from the entrance: every knock keeps it near home
        s.start();
        s.run(400);
        size_t blows = 0;
        if (s.seen.started()) {
            for (const watch::Blow& b : s.seen.people().blows()) blows += b.striker == fire && b.victim == foe ? 1u : 0u;
        }
        ASSERT_TRUE(blows >= 3);
    } TEST_END();

    TEST_CASE("AI62.9 A Hurt Ant With Six Hit Points Is Sent Home, And A Loaded Ant That Stands Is Clicked Home") {
        Scene s(629);
        const uint32_t hurt = s.sim.spawn_unit(0, sim::AntType::Worker, TileCoord{20, 20});
        const uint32_t fine = s.sim.spawn_unit(0, sim::AntType::Worker, TileCoord{24, 20});
        const uint32_t loaded = s.sim.spawn_unit(0, sim::AntType::Worker, TileCoord{28, 20});
        s.sim.spawn_unit(1, sim::AntType::Worker, TileCoord{56, 56});
        s.sim.get_unit(hurt).hp = 6;
        s.sim.get_unit(fine).hp = 7;
        s.sim.get_unit(loaded).pick_up_food();
        s.start();
        s.run(200);
        const TileCoord home = s.rig().map().hill(0).entrance;
        const auto sent_home = [&](uint32_t ant) {
            for (const auto& p : s.rig().proposed) {
                if (p.second.type == CommandType::GroupMove && p.second.ants == std::vector<uint32_t>{ant} && p.second.tile_x == home.x && p.second.tile_y == home.y) return true;
            }
            return false;
        };
        ASSERT_TRUE(sent_home(hurt));
        ASSERT_FALSE(sent_home(fine));
        ASSERT_TRUE(sent_home(loaded));
    } TEST_END();

    TEST_CASE("AI62.10 The Attack Runs Of A Match: A Run Ends After 8 Seconds Without A Blow; It Is Answered By The Seat, Else By An Ally That Strikes The Same Side Near It, Else By Nobody") {
        constexpr uint64_t kGap = watch::DuelTally::kRunGap;
        std::vector<watch::Blow> blows = {
            blow(100, 0, 1), blow(100 + kGap, 0, 1),                          // one run of two blows on seat 1 (the gap is exactly the limit) ...
            blow(100 + 2 * kGap, 1, 0),                                       // ... which seat 1 answers within the limit after its last blow
            blow(2000, 0, 1), blow(2050, 2, 0, TileCoord{18, 10}),            // a run that only the ally answers, 8 tiles from it
            blow(4000, 0, 1), blow(4050, 2, 0, TileCoord{30, 10}),            // the ally's blow is 20 tiles away: nobody answers
            blow(6000, 0, 1), blow(6000 + kGap + 1, 1, 0),                    // a blow back that comes a tick too late
        };
        const watch::DuelSeat seat1 = watch::DuelTally::counted_runs(blows, 1, 2);
        ASSERT_EQ(seat1.runs, 4u);
        ASSERT_EQ(seat1.answered_own, 1u);
        ASSERT_EQ(seat1.answered_ally, 1u);
        ASSERT_EQ(seat1.unanswered(), 2u);
        const watch::DuelSeat alone = watch::DuelTally::counted_runs(blows, 1, sim::ALLIANCE_NONE);
        ASSERT_EQ(alone.answered_ally, 0u);
        ASSERT_EQ(alone.unanswered(), 3u);
        const std::vector<watch::Blow> friendly = {blow(100, 2, 1)};                                             // a blow of an ally is no attack
        ASSERT_EQ(watch::DuelTally::counted_runs(friendly, 1, 2).runs, 0u);
    } TEST_END();

    TEST_CASE("AI62.11 Walled In: The Ants Of A Seat Can Walk From Their Hill To No Food (Fire Walls Round The Queue Row), And Again When One Wall Is Gone") {
        Scene s(6211);
        place_crackers(s.sim, 20, 20);
        s.sim.spawn_unit(0, sim::AntType::Worker, TileCoord{10, 12});
        watch::DuelTally tally;
        s.sim.tick();
        tally.tick(s.sim);
        ASSERT_FALSE(tally.walled_in(s.sim, 0));
        HillInfo own;
        own.origin = kHills[0];
        for (const TileCoord& t : SabotageTask::ring_of(own)) s.wall(t, 1);
        ASSERT_TRUE(tally.walled_in(s.sim, 0));
        for (int i = 0; i < 60; ++i) {                                                                          // the seconds are counted at one sample each
            s.sim.tick();
            tally.tick(s.sim);
        }
        tally.finish();
        ASSERT_EQ(tally.seat(0).walled_seconds, 3u);
        ASSERT_EQ(tally.seat(1).walled_seconds, 0u);
        s.sim.grid_mut().clear_firewall(4, 2);
        ASSERT_FALSE(tally.walled_in(s.sim, 0));
    } TEST_END();

    TEST_CASE("AI62.12 A Match Under The Duel Tally Ends On The Same State Hash, And The Summary Of A Seat Against A Pair Counts The Margin, The Wins And The Weaker Of The Pair") {
        const ArenaResult plain = play_match(duel_spec(7, 3600));
        watch::DuelTally tally;
        ArenaSpec watched = duel_spec(7, 3600);
        watched.on_tick = [&tally](const sim::SimulationEngine& sim) { tally.tick(sim); };
        const ArenaResult under = play_match(watched);
        tally.finish();
        ASSERT_TRUE(plain.error.empty());
        ASSERT_EQ(plain.hash, under.hash);
        ASSERT_TRUE(tally.seat(0).blows + tally.seat(1).blows + tally.seat(2).blows > 0u);
        watch::DuelSummary summary;
        const auto match = [](int64_t lone, int64_t a, int64_t b) {
            watch::DuelSummary::Match m;
            for (uint8_t seat = 0; seat < 3; ++seat) {
                watch::DuelRow row;
                row.seat = seat;
                row.v[0] = seat == 0 ? lone : (seat == 1 ? a : b);
                m.rows.push_back(row);
            }
            m.side_of = {1, 0, 0, 1};
            return m;
        };
        summary.add("one", match(1000, 2000, 500));                                                             // the pair by 1,500
        summary.add("two", match(2000, 1300, 0));                                                               // the lone seat by 700, a partner at 0
        const std::vector<std::string> lines = summary.lines(false);
        ASSERT_EQ(number_of(lines, "DUEL sides", "pair_margin"), 400.0);
        ASSERT_EQ(number_of(lines, "DUEL sides", "lone_score"), 1500.0);
        ASSERT_EQ(number_of(lines, "DUEL sides", "pair_score"), 1900.0);
        ASSERT_EQ(number_of(lines, "DUEL sides", "lone_wins"), 1.0);
        ASSERT_EQ(number_of(lines, "DUEL sides", "pair_wins"), 1.0);
        ASSERT_EQ(number_of(lines, "DUEL sides", "weaker_of_pair"), 250.0);
        ASSERT_EQ(number_of(lines, "DUEL sides", "matches_with_the_weaker_at_100_or_less"), 1.0);
        ASSERT_EQ(number_of(lines, "DUEL mean seat 0", "score"), 1500.0);
    } TEST_END();
}
