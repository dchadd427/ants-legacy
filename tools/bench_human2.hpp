#pragma once

// The bench bot `human2`: a TEST-ONLY bot that is never in the registry (make_bot does not know it; bot_arena, bot_watch and the tests hand it to a match through the factory of
// bench_aggressor.hpp). It is the lone opponent of the 2-versus-1 bench: a script of the habits of two people who beat a pair of Hard bots. IT DOES NOT BEAT THE PAIR (docs/BOT_DUEL.md
// has the numbers and what is missing).
// Its VICTIM is the enemy hill that its own hill walks to at the least cost. At every look, in this order:
//
//   heal     an ant with six hit points or fewer and empty hands walks home and stays until nine; an ant that one blow of an enemy Combat Ant beside it would kill where it stands
//            (its last hit points, or the water behind it) steps out of the way, towards home
//   types    the power-ups by the clock: Fire, Thief and Bomber first; then a Combat Ant and a second Fire Ant and Thief; from kSwarmFrom any ant is sent for a Thief power-up,
//            up to kSwarmThieves
//   fire     a Fire Ant puts out the walls that an enemy lit round the own gate, and keeps the own thief hole shut with fire walls; when a Thief waits and walls shut the
//            victim's hole, a Fire Ant puts one of them out; from kWallInFrom a Fire Ant walls in the ring round the victim's gate, then the other enemy's
//   bombs    a Bomber lays a fence of bombs between its own hill and the victim's, and later a few bombs round the victim's gate and on its way to its food
//   raids    every Thief with empty hands raids the victim whenever its hole is open (the other enemy while the victim gave no loot); with the hole shut they wait in front of it
//   hit back an ant that lost hit points strikes the enemy beside it, and the ants near it help; an enemy near the own hill is struck too
//   hunt     Combat Ants, and Fire Ants with nothing else to do, hunt together: a blow that kills first (kill_shot: the last hit points, the water, a bomb), then the enemy Combat Ant
//            and the victim's ants, never into more enemy ants than hunt; until kWallInFrom only prey near the own hill, with no prey the Combat Ant stands on the victim's way
//   banking  a loaded ant that stands idle for two seconds is clicked home
//   economy  every other ant harvests (the standard bot's own harvest task)
//
// It is a client like every bot: the BotView, Orders and the controller's door, the profile of its level. It reads nothing that a player cannot see.

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <vector>

#include "ants_ai/bot.hpp"
#include "ants_ai/bot_view.hpp"
#include "ants_ai/knock.hpp"
#include "ants_ai/map_info.hpp"
#include "ants_ai/standard_bot.hpp"
#include "ants_ai/standard_tasks.hpp"
#include "ants_ai/tactics.hpp"
#include "ants_ai/tasks.hpp"
#include "bench_gang2.hpp"

namespace ants::ai::bench {

class Human2Bot final : public Bot {
public:
    explicit Human2Bot(Level level) : tactics_(make_tactics(level)), harvest_(StandardBot::kHarvest, harvest_params(level)), powerups_(StandardBot::kPowerUps, tactics_) {}
    // BOT_DIAG=1 in the environment prints what the bot did when it is destroyed
    ~Human2Bot() override {
        if (std::getenv("BOT_DIAG") != nullptr) {
            std::fprintf(stderr, "HUMAN2 seat=%u victim=%d gate_cleared=%u own_walls=%u breaches=%u ring_walls=%u fence_bombs=%u victim_bombs=%u raid_orders=%u swarm_trips=%u strike_orders=%u home_orders=%u pulls=%u\n",
                         static_cast<unsigned>(seat_), victim_, counts_.gate_cleared, counts_.own_walls, counts_.breaches, counts_.ring_walls, counts_.fence_bombs, counts_.victim_bombs, counts_.raid_orders,
                         counts_.swarm_trips, counts_.strike_orders, counts_.home_orders, counts_.pulls);
        }
    }

    struct Counts {
        uint32_t gate_cleared{0};        // orders to put out a wall that stands round the own gate
        uint32_t own_walls{0};           // orders to light a wall on the own thief hole
        uint32_t breaches{0};            // orders to put out a wall of an enemy hole
        uint32_t ring_walls{0};          // orders to light a wall of the ring round an enemy gate
        uint32_t fence_bombs{0};         // orders to plant a bomb of the own fence
        uint32_t victim_bombs{0};        // orders to plant a bomb round the victim's gate or on its way to its food
        uint32_t raid_orders{0};
        uint32_t swarm_trips{0};         // ants sent for a Thief power-up from kSwarmFrom on
        uint32_t strike_orders{0};
        uint32_t home_orders{0};         // hurt ants and standing carriers clicked home
        uint32_t pulls{0};               // ants that stepped out of the way of an enemy Combat Ant
    };

    static constexpr TaskId kHunt = 40;
    static constexpr TaskId kHeal = 41;
    static constexpr TaskId kRaid = 42;
    static constexpr TaskId kFire = 43;
    static constexpr TaskId kBomb = 44;
    static constexpr TaskId kSwarm = 45;
    static constexpr uint64_t kSecondTypesFrom = 1200;    // 1:00: the Combat Ant, the second Fire Ant and the second Thief
    static constexpr uint64_t kVictimMinesFrom = 3600;    // 3:00
    static constexpr uint64_t kWallInFrom = 7200;         // 6:00
    static constexpr uint64_t kSwarmFrom = 8400;          // 7:00
    static constexpr size_t kSwarmThieves = 4;

    const char* kind() const noexcept override { return "human2"; }
    void start(const BotContext& context) override {
        seat_ = context.seat;
        profile_ = context.profile;
        map_ = context.map;
        ledger_.set_rank(StandardBot::kHarvest, 1);
        ledger_.set_rank(kHunt, 3);
        ledger_.set_rank(kRaid, 4);
        ledger_.set_rank(kFire, 5);
        ledger_.set_rank(kBomb, 5);
        ledger_.set_rank(kSwarm, 6);
        ledger_.set_rank(kHeal, 7);
        ledger_.set_rank(StandardBot::kPowerUps, 8);
    }
    void on_command(const sim::Command& command, Fate fate, uint64_t tick) override {
        harvest_.on_command(command, fate, tick);
        powerups_.on_command(command, fate, tick);
    }

    void think(const BotView& view, Orders& orders) override {
        const MapInfo* map = view.map() != nullptr ? view.map() : map_;
        if (map == nullptr || !view.has_grid() || !map->hill(seat_).present) return;
        now_ = view.tick();
        if (view.invite_from() < sim::MAX_PLAYERS && now_ >= deny_after_) {                  // an invitation: say no (an alliance of all live teams would end the match)
            orders.deny(view.invite_from());
            deny_after_ = now_ + 100;
        }
        ledger_.forget_missing(view.mine());
        pick_victim(view, *map);
        note_hits(view);
        release_done(view);
        heal(view, orders, *map);
        types(view, orders, *map);
        TaskContext context{view, orders, ledger_, profile_, *map, seat_};
        powerups_.step(context);
        pull_back(view, orders, *map);
        hit_back(view, orders, *map);
        fire_work(view, orders, *map);
        bomb_work(view, orders, *map);
        raids(view, orders, *map);
        hunt(view, orders, *map);
        bank(view, orders, *map);
        harvest_.step(context);
    }

    // for the tests and the reports
    const Counts& counts() const noexcept { return counts_; }
    int victim() const noexcept { return victim_; }
    /// The tiles of the bomb fence between the own hill and the victim's: two staggered rows across the line from one to the other
    static std::vector<sim::TileCoord> fence_of(const HillInfo& own, const HillInfo& victim) {
        const int32_t dx = victim.entrance.x - own.entrance.x;
        const int32_t dy = victim.entrance.y - own.entrance.y;
        const bool down = std::abs(dy) >= std::abs(dx);
        const int32_t step = (down ? dy : dx) >= 0 ? 1 : -1;
        std::vector<sim::TileCoord> out;
        for (const int32_t across : {0, -2, 2, -4, 4, -1, 1, -3, 3}) {
            const int32_t along = kFenceOut + (std::abs(across) % 2);
            out.push_back(down ? sim::TileCoord{own.entrance.x + 1 + across, own.entrance.y + step * along} : sim::TileCoord{own.entrance.x + step * along, own.entrance.y + 1 + across});
        }
        return out;
    }

private:
    static constexpr uint8_t kHomeHp = 6;                 // go home early: a hurt ant that stays is followed and finished
    static constexpr uint8_t kRejoinHp = 9;
    static constexpr uint64_t kHealTicks = 1500;
    static constexpr uint64_t kBlowGap = 12;              // an ant that is idle again sooner than this after a blow of ours has not begun it
    static constexpr uint64_t kReorderGap = 24;           // an ant that walks to its prey is told again after this many ticks
    static constexpr uint64_t kJobTicks = 400;            // a special order that is not done after this long is given up
    static constexpr uint64_t kTileRetry = 200;           // a tile that was ordered is not ordered again sooner
    static constexpr uint64_t kBankAfter = 40;            // a loaded ant that stands this long is clicked home
    static constexpr uint64_t kDrainedFor = 900;          // a hill that gave no loot is left alone this long
    static constexpr uint64_t kRaidWindow = 700;          // no raid in the last 35 seconds
    static constexpr int32_t kHitReach = 2;               // the enemy that struck is within this many tiles
    static constexpr int32_t kHelpReach = 5;              // own ants this near a struck ant help it
    static constexpr int32_t kGuardReach = 7;             // an enemy this near the own hill is struck
    static constexpr int32_t kHuntReach = 14;             // prey this near a hunter ...
    static constexpr int32_t kPreyNearVictim = 12;        // ... or this near the victim's hill
    static constexpr int32_t kFightReach = 3;             // a Fire Ant at work leaves it for an enemy this near
    static constexpr int32_t kGuarded = 4;                // no raid, wall or bomb this near an enemy Combat Ant
    static constexpr int32_t kHomeHunt = 9;               // until kWallInFrom only prey this near the own hill is hunted
    static constexpr int32_t kPullReach = 3;              // an ant that an enemy Combat Ant this near would kill steps out of the way ...
    static constexpr uint64_t kPullTicks = 60;            // ... a hurt one is left out of the other jobs this long (a healed ant waits this long too)
    static constexpr uint64_t kPullGap = 40;              // the same ant is not told to step away again sooner
    static constexpr int32_t kFenceOut = 4;
    static constexpr size_t kFenceBombs = 8;
    static constexpr size_t kVictimBombs = 4;

    static Tactics make_tactics(Level level) {
        Tactics t;
        t.plan = plan_for(level);
        t.plan.steals = true;                              // the power-ups of the other sides are taken too
        t.plan.secure_side = false;
        t.plan.flower_sides = false;
        t.plan.flower_fire = false;
        t.plan.flower_recover = false;
        t.plan.flower_recall = false;
        t.plan.flower_watch = false;
        t.plan.idle_swap = false;
        t.plan.opening_order = {sim::AntType::Fire, sim::AntType::Thief, sim::AntType::Bomber, sim::AntType::Combat, sim::AntType::Swimmer};
        return t;
    }
    static HarvestTask::Params harvest_params(Level level) {
        const StandardBot probe(plan_for(level));
        HarvestTask::Params p = probe.harvest().params();
        p.extra_types = static_cast<uint8_t>((1u << static_cast<unsigned>(sim::AntType::Fire)) | (1u << static_cast<unsigned>(sim::AntType::Bomber)) |
                                             (1u << static_cast<unsigned>(sim::AntType::Thief)) | (1u << static_cast<unsigned>(sim::AntType::Combat)));
        p.rescue = true;
        p.gate_gap_ticks = HarvestTask::Params{}.gate_gap_ticks;
        return p;
    }
    static const AntView* find(const std::vector<AntView>& ants, uint32_t id) {
        const auto it = std::lower_bound(ants.begin(), ants.end(), id, [](const AntView& a, uint32_t want) { return a.id < want; });
        return it != ants.end() && it->id == id ? &*it : nullptr;
    }
    static bool carries(const AntView& a) { return a.holding || a.carried_points > 0; }
    static int32_t dist(sim::TileCoord a, sim::TileCoord b) { return a.chebyshev_dist(b); }
    static int64_t key_of(sim::TileCoord t) { return static_cast<int64_t>(t.y) * 4096 + t.x; }
    bool enemy_of(const BotView& view, const AntView& e) const { return e.team != seat_ && !(view.ally() < sim::MAX_PLAYERS && e.team == view.ally()); }
    // a walker of the seat that stands on `from` can walk to a tile next to `to`
    bool reaches(const MapInfo& map, sim::TileCoord from, sim::TileCoord to) const {
        const int32_t mine = map.ant_component(seat_, from);
        if (mine < 0) return false;
        for (int32_t dy = -1; dy <= 1; ++dy) {
            for (int32_t dx = -1; dx <= 1; ++dx) {
                if (map.component(seat_, sim::TileCoord{to.x + dx, to.y + dy}) == mine) return true;
            }
        }
        return false;
    }
    static bool ant_on(const BotView& view, sim::TileCoord t) {
        for (const AntView& a : view.mine()) {
            if (a.tile == t) return true;
        }
        for (const AntView& a : view.others()) {
            if (a.tile == t) return true;
        }
        return view.dying_at(t);
    }
    // whether the cursor would show the target cursor for the special order of the ant on the tile
    bool special_fits(const BotView& view, uint32_t ant, sim::TileCoord t) const {
        if (!view.grid().in_bounds(t) || ant_on(view, t) || view.powerup_at(t) != nullptr) return false;
        sim::Command probe;
        probe.type = sim::CommandType::GroupSpecial;
        probe.issuer = seat_;
        probe.tile_x = static_cast<int16_t>(t.x);
        probe.tile_y = static_cast<int16_t>(t.y);
        probe.ants = {ant};
        return view.predict_ack(probe) != 0;
    }
    // an ant that may be given a new job: it takes orders, carries nothing, is healthy and no task of a higher rank has it
    bool free_for(const AntView& a, TaskId task) const {
        if (!a.takes_orders() || a.state == sim::UnitState::Stunned || carries(a) || a.hp <= kHomeHp) return false;
        const TaskId owner = ledger_.owner(a.id);
        return owner == kNoTask || owner == task || ledger_.rank(owner) < ledger_.rank(task);
    }

    // ---- the victim: the enemy hill with the least walk from the own one --------------------------------------------------------------------------------------------
    void pick_victim(const BotView& view, const MapInfo& map) {
        if (victim_ >= 0 && !view.rows()[static_cast<size_t>(victim_)].dropped) return;
        victim_ = -1;
        other_ = -1;
        std::vector<std::pair<int32_t, int>> near;
        for (uint8_t t = 0; t < sim::MAX_PLAYERS; ++t) {
            const TeamRow& row = view.rows()[t];
            if (t == seat_ || !row.present || row.dropped || row.ally == seat_ || !map.hill(t).present) continue;
            const int32_t cost = map.walking_cost(seat_, map.hill(t).tile42);
            near.emplace_back(cost < 0 ? 1000000 + dist(map.hill(seat_).entrance, map.hill(t).entrance) : cost, t);
        }
        std::sort(near.begin(), near.end());
        if (!near.empty()) victim_ = near[0].second;
        if (near.size() > 1) other_ = near[1].second;
    }

    // ---- bookkeeping ----------------------------------------------------------------------------------------------------------------------------------------------
    void note_hits(const BotView& view) {
        struck_.clear();
        for (const AntView& a : view.mine()) {
            const auto it = hp_.find(a.id);
            if (it != hp_.end() && a.hp < it->second) struck_.push_back(a.id);
            hp_[a.id] = a.hp;
        }
    }
    // the jobs that are over give their ants back
    void release_done(const BotView& view) {
        for (auto it = jobs_.begin(); it != jobs_.end();) {
            const AntView* a = find(view.mine(), it->first);
            const bool over = a == nullptr || ledger_.owner(it->first) != it->second.task || now_ >= it->second.since + kJobTicks || (a->idle() && now_ >= it->second.since + 60);
            if (over) {
                if (a != nullptr) ledger_.release(it->first, it->second.task);
                it = jobs_.erase(it);
            } else {
                ++it;
            }
        }
        for (const uint32_t id : ledger_.ants_of(kHunt)) {
            const AntView* a = find(view.mine(), id);
            if (a != nullptr && (carries(*a) || (a->idle() && now_ >= ordered_[id] + 2 * kReorderGap))) ledger_.release(id, kHunt);
        }
    }
    bool busy(uint32_t ant) const { return jobs_.count(ant) != 0; }
    // one special order of one ant, with the claim of its job
    bool order_special(Orders& orders, const AntView& a, sim::TileCoord tile, TaskId task, uint32_t& counter) {
        if (!ledger_.take(a.id, task)) return false;
        orders.special(a.id, tile, Priority::Normal);
        jobs_[a.id] = Job{task, now_};
        tile_ordered_[key_of(tile)] = now_;
        ++counter;
        return true;
    }
    bool tile_due(sim::TileCoord t) const {
        const auto it = tile_ordered_.find(key_of(t));
        return it == tile_ordered_.end() || now_ >= it->second + kTileRetry;
    }

    // ---- heal -----------------------------------------------------------------------------------------------------------------------------------------------------
    void heal(const BotView& view, Orders& orders, const MapInfo& map) {
        for (const AntView& a : view.mine()) {
            const bool healing = ledger_.owner(a.id) == kHeal;
            if (!healing) {
                if (a.hp > kHomeHp || carries(a) || !a.takes_orders() || !view.hill_enterable() || !ledger_.take(a.id, kHeal)) continue;
                jobs_.erase(a.id);
                healing_[a.id] = Healing{now_, now_, false};
                orders.move({a.id}, map.hill(seat_).entrance, Priority::Urgent);
                ++counts_.home_orders;
                continue;
            }
            Healing& h = healing_[a.id];
            // (an ant that stepped out of the way and is healthy is free again at the next look)
            if ((a.hp >= kRejoinHp && (h.pulled || now_ >= h.since + kPullTicks)) || now_ >= h.since + (h.pulled ? kPullTicks : kHealTicks)) {
                ledger_.release(a.id, kHeal);
            } else if (a.idle() && now_ >= h.ordered + 60) {
                orders.move({a.id}, map.hill(seat_).entrance, Priority::Urgent);
                h.ordered = now_;
                ++counts_.home_orders;
            }
        }
    }

    // an ant that one blow of an enemy Combat Ant would kill where it stands walks towards home for a few seconds
    void pull_back(const BotView& view, Orders& orders, const MapInfo& map) {
        for (const AntView& a : view.mine()) {
            const auto last = pulled_.find(a.id);
            if (!a.takes_orders() || a.hp <= kHomeHp || ledger_.owner(a.id) == kHeal || !view.hill_enterable() || (last != pulled_.end() && now_ < last->second + kPullGap)) continue;
            for (const AntView& e : view.others()) {
                if (!enemy_of(view, e) || e.type != sim::AntType::Combat || dist(e.tile, a.tile) > kPullReach || !exposed(view, a, e)) continue;
                if (!ledger_.take(a.id, kHeal)) break;
                jobs_.erase(a.id);
                healing_[a.id] = Healing{now_, now_, true};
                pulled_[a.id] = now_;
                orders.move({a.id}, map.hill(seat_).entrance, Priority::Urgent);
                ++counts_.pulls;
                break;
            }
        }
    }

    // ---- the types of ant ------------------------------------------------------------------------------------------------------------------------------------------
    void types(const BotView& view, Orders& orders, const MapInfo& map) {
        tactics_.wants.fill(0);
        std::array<size_t, 6> have{};
        for (const AntView& a : view.mine()) ++have[static_cast<size_t>(a.type)];
        const bool second = now_ >= kSecondTypesFrom;
        tactics_.wants[static_cast<size_t>(sim::AntType::Fire)] = second ? 2 : 1;
        tactics_.wants[static_cast<size_t>(sim::AntType::Thief)] = second ? 2 : 1;
        tactics_.wants[static_cast<size_t>(sim::AntType::Bomber)] = 1;
        tactics_.wants[static_cast<size_t>(sim::AntType::Combat)] = second ? 1 : 0;
        // the swarm: any ant that is free (never the last Fire Ant) takes a Thief power-up that lies within reach
        if (now_ < kSwarmFrom || view.ticks_left() < kRaidWindow + 300) return;
        const size_t thief = static_cast<size_t>(sim::AntType::Thief);
        size_t on_the_way = ledger_.count(kSwarm);
        for (const auto& trip : powerups_.on_their_way()) on_the_way += trip.second == sim::AntType::Thief ? 1u : 0u;
        if (have[thief] + on_the_way >= kSwarmThieves) return;
        const AntView* who = nullptr;
        const PowerUpView* what = nullptr;
        int32_t best = 40;
        for (const PowerUpView& p : view.powerups()) {
            if (p.kind != sim::AntType::Thief || p.standing_ant != 0 || !tile_due(p.tile)) continue;
            for (const AntView& a : view.mine()) {
                if (a.type == sim::AntType::Thief || (a.type == sim::AntType::Fire && have[static_cast<size_t>(sim::AntType::Fire)] < 2) || !free_for(a, kSwarm) || busy(a.id)) continue;
                const int32_t d = dist(a.tile, p.tile);
                if (d < best && reaches(map, a.tile, p.tile)) {
                    best = d;
                    who = &a;
                    what = &p;
                }
            }
        }
        if (who == nullptr || !ledger_.take(who->id, kSwarm)) return;
        orders.pick_up(who->id, what->tile);
        jobs_[who->id] = Job{kSwarm, now_};
        tile_ordered_[key_of(what->tile)] = now_;
        ++counts_.swarm_trips;
    }

    // ---- hit back ----------------------------------------------------------------------------------------------------------------------------------------------------
    void strike(Orders& orders, const std::vector<uint32_t>& ants, const AntView& target) {
        if (ants.empty()) return;
        orders.attack(ants, target.tile, Priority::Urgent);
        ++counts_.strike_orders;
        for (const uint32_t id : ants) ordered_[id] = now_;
    }
    // whether one blow of `e` would kill `a` where it stands (the last hit points, the water, a bomb) while no blow of `a` would kill `e` first: no person strikes from there
    static bool exposed(const BotView& view, const AntView& a, const AntView& e) {
        return kill_shot(view.grid(), a.tile, a.hp, a.type, e.tile, e.type).kind != KillKind::None && e.hp > blow_hit_points(a.type);
    }
    // the ants within `reach` of `target` that are ready for a blow at it, at most `most`, nearest first; takes them for the hunt
    std::vector<uint32_t> ready(const BotView& view, const AntView& target, int32_t reach, size_t most) {
        std::vector<const AntView*> near;
        for (const AntView& a : view.mine()) {
            if (!free_for(a, kHunt) || busy(a.id) || dist(a.tile, target.tile) > reach || view.powerup_at(a.tile) != nullptr || exposed(view, a, target)) continue;
            const auto last = ordered_.find(a.id);
            const uint64_t gap = a.idle() ? kBlowGap : kReorderGap;
            if ((!a.idle() && a.state != sim::UnitState::Walking) || (last != ordered_.end() && now_ < last->second + gap)) continue;
            near.push_back(&a);
        }
        std::stable_sort(near.begin(), near.end(), [&](const AntView* x, const AntView* y) { return dist(x->tile, target.tile) < dist(y->tile, target.tile); });
        std::vector<uint32_t> out;
        for (const AntView* a : near) {
            if (out.size() >= most) break;
            if (ledger_.take(a->id, kHunt)) out.push_back(a->id);
        }
        return out;
    }
    void hit_back(const BotView& view, Orders& orders, const MapInfo& map) {
        for (const uint32_t id : struck_) {                                              // the enemy beside a struck ant
            const AntView* a = find(view.mine(), id);
            if (a == nullptr) continue;
            const AntView* striker = nullptr;
            for (const AntView& e : view.others()) {
                if (!enemy_of(view, e) || !attackable(view, e) || dist(e.tile, a->tile) > kHitReach) continue;
                if (striker == nullptr || e.hp < striker->hp) striker = &e;
            }
            if (striker == nullptr) continue;
            alarms_[striker->id] = now_;
        }
        const HillInfo& home = map.hill(seat_);
        for (const AntView& e : view.others()) {                                        // an enemy that stands near the own hill
            if (enemy_of(view, e) && dist(e.tile, home.entrance) <= kGuardReach) alarms_[e.id] = now_;
        }
        for (auto it = alarms_.begin(); it != alarms_.end();) {
            const AntView* e = find(view.others(), it->first);
            if (e == nullptr || now_ >= it->second + 200) {
                it = alarms_.erase(it);
                continue;
            }
            if (attackable(view, *e)) strike(orders, ready(view, *e, kHelpReach, 4), *e);
            ++it;
        }
    }
    // ---- the fire ants -----------------------------------------------------------------------------------------------------------------------------------------------
    bool enemy_near(const BotView& view, sim::TileCoord t, int32_t reach) const {
        for (const AntView& e : view.others()) {
            if (enemy_of(view, e) && !carries(e) && attackable(view, e) && dist(e.tile, t) <= reach) return true;
        }
        return false;
    }
    // whether an enemy Combat Ant stands within `reach` of the tile: no errand goes there, the hunt kills it first
    bool guarded(const BotView& view, sim::TileCoord t, int32_t reach = kGuarded) const {
        for (const AntView& e : view.others()) {
            if (enemy_of(view, e) && e.type == sim::AntType::Combat && dist(e.tile, t) <= reach) return true;
        }
        return false;
    }
    // the Fire Ant that is free for a job and nearest to the tile; an ant that has an enemy beside it fights first
    const AntView* fire_ant(const BotView& view, sim::TileCoord near) const {
        const AntView* best = nullptr;
        for (const AntView& a : view.mine()) {
            if (a.type != sim::AntType::Fire || !free_for(a, kFire) || busy(a.id) || enemy_near(view, a.tile, kFightReach)) continue;
            if (best == nullptr || dist(a.tile, near) < dist(best->tile, near)) best = &a;
        }
        return best;
    }
    bool fire_job(const BotView& view, Orders& orders, const std::vector<sim::TileCoord>& tiles, EastTile wanted, uint32_t& counter) {
        for (const sim::TileCoord& t : tiles) {
            if (!view.grid().in_bounds(t) || !tile_due(t) || classify_tile(view.grid(), t) != wanted || guarded(view, t)) continue;
            const AntView* a = fire_ant(view, t);
            if (a != nullptr && special_fits(view, a->id, t) && order_special(orders, *a, t, kFire, counter)) return true;
        }
        return false;
    }
    // whether fire walls (and what else stands there) shut the victim's thief hole
    bool holes_walled(const BotView& view, const MapInfo& map) const {
        if (victim_ < 0) return false;
        const EastState st = east_state(view.grid(), map.hill(static_cast<uint8_t>(victim_)));
        return st.shut() && st.walls() > 0;
    }
    bool thief_waits(const BotView& view) const {
        for (const AntView& a : view.mine()) {
            if (a.type == sim::AntType::Thief && !carries(a) && a.hp > kHomeHp) return true;
        }
        return false;
    }
    void fire_work(const BotView& view, Orders& orders, const MapInfo& map) {
        // 1. the walls that an enemy lit round the own gate are put out (the bot lights none there itself)
        const std::array<sim::TileCoord, 8> gate = SabotageTask::ring_of(map.hill(seat_));
        if (fire_job(view, orders, {gate.begin(), gate.end()}, EastTile::Wall, counts_.gate_cleared)) return;
        // 2. the own thief hole
        const std::array<sim::TileCoord, 3> own = east_tiles(map.hill(seat_));
        if (fire_job(view, orders, {own.begin(), own.end()}, EastTile::Open, counts_.own_walls)) return;
        // 3. a wall of the victim's hole is put out for the Thieves that wait
        if (victim_ >= 0 && thief_waits(view) && holes_walled(view, map)) {
            const std::array<sim::TileCoord, 3> theirs = east_tiles(map.hill(static_cast<uint8_t>(victim_)));
            std::vector<sim::TileCoord> walls(theirs.begin(), theirs.end());
            const std::vector<sim::TileCoord>::iterator middle = walls.begin() + 1;
            std::rotate(walls.begin(), middle, walls.end());                              // the middle tile first
            if (fire_job(view, orders, walls, EastTile::Wall, counts_.breaches)) return;
        }
        // 4. the wall round the gates
        if (now_ < kWallInFrom) return;
        for (const int team : {victim_, other_}) {
            if (team < 0 || view.rows()[static_cast<size_t>(team)].dropped) continue;
            const std::array<sim::TileCoord, 8> ring = SabotageTask::ring_of(map.hill(static_cast<uint8_t>(team)));
            if (fire_job(view, orders, {ring.begin(), ring.end()}, EastTile::Open, counts_.ring_walls)) return;
        }
    }

    // ---- the bombers --------------------------------------------------------------------------------------------------------------------------------------------------
    // the tiles for bombs round the victim: two rows north of its gate and its flanks, then the way from its hill to the nearest food
    std::vector<sim::TileCoord> victim_tiles(const BotView& view, const MapInfo& map) const {
        std::vector<sim::TileCoord> out;
        const HillInfo& hill = map.hill(static_cast<uint8_t>(victim_));
        const int32_t bx = hill.origin.x;
        const int32_t by = hill.origin.y;
        for (const int32_t dx : {1, -1, 3, 0, 2, 4, -2}) out.push_back(sim::TileCoord{bx + dx, by - 3 - (std::abs(dx) % 2)});
        for (const int32_t dy : {-1, 1, 3}) out.push_back(sim::TileCoord{bx - 2, by + dy});
        const PileView* pile = nullptr;
        int32_t cost = 0;
        for (const PileView& p : view.piles()) {
            const PileInfo* info = map.pile(p.index);
            if (info == nullptr || !info->approach[static_cast<size_t>(victim_)].reachable()) continue;
            if (pile == nullptr || info->approach[static_cast<size_t>(victim_)].cost < cost) {
                pile = &p;
                cost = info->approach[static_cast<size_t>(victim_)].cost;
            }
        }
        if (pile == nullptr) return out;
        const int32_t dx = pile->anchor.x - hill.queue.x;
        const int32_t dy = pile->anchor.y - hill.queue.y;
        const int32_t m = std::max(std::abs(dx), std::abs(dy));
        for (int32_t k = 5; m > 0 && k < m - 1; k += 2) {
            out.push_back(sim::TileCoord{hill.queue.x + dx * k / m, hill.queue.y + dy * k / m});
            out.push_back(sim::TileCoord{hill.queue.x + dx * k / m + 1, hill.queue.y + dy * k / m + 1});
        }
        return out;
    }
    size_t own_bombs_among(const BotView& view, const std::vector<sim::TileCoord>& tiles) const {
        size_t n = 0;
        for (const BombView& b : view.bombs()) n += b.owner == seat_ && std::find(tiles.begin(), tiles.end(), b.tile) != tiles.end() ? 1u : 0u;
        return n;
    }
    void bomb_work(const BotView& view, Orders& orders, const MapInfo& map) {
        if (victim_ < 0) return;
        const std::vector<sim::TileCoord> fence = fence_of(map.hill(seat_), map.hill(static_cast<uint8_t>(victim_)));
        const std::vector<sim::TileCoord> theirs = victim_tiles(view, map);
        const bool fence_wanted = own_bombs_among(view, fence) < kFenceBombs;
        const bool theirs_wanted = now_ >= kVictimMinesFrom && own_bombs_among(view, theirs) < kVictimBombs;
        for (const AntView& a : view.mine()) {
            if (a.type != sim::AntType::Bomber || !free_for(a, kBomb) || busy(a.id)) continue;
            const auto lay = [&](const std::vector<sim::TileCoord>& tiles, uint32_t& counter) {
                for (const sim::TileCoord& t : tiles) {
                    if (!tile_due(t) || guarded(view, t) || view.grid().has_bomb_at(t) || view.grid().has_fire_at(t) || !special_fits(view, a.id, t) || !reaches(map, a.tile, t)) continue;
                    return order_special(orders, a, t, kBomb, counter);
                }
                return false;
            };
            if (fence_wanted && (now_ < kVictimMinesFrom || !theirs_wanted) && lay(fence, counts_.fence_bombs)) continue;
            if (theirs_wanted) lay(theirs, counts_.victim_bombs);
        }
    }

    // ---- the raids --------------------------------------------------------------------------------------------------------------------------------------------------
    bool raidable(const BotView& view, const MapInfo& map, int team, const AntView& thief) const {
        if (team < 0) return false;
        const TeamRow& row = view.rows()[static_cast<size_t>(team)];
        const auto d = drained_.find(team);
        if (!row.present || row.dropped || row.ally == seat_ || row.score < 50 || (d != drained_.end() && d->second > now_)) return false;
        const HillInfo& hill = map.hill(static_cast<uint8_t>(team));
        if (!hill.present || east_state(view.grid(), hill).shut() || guarded(view, hill.raid)) return false;
        for (const sim::TileCoord& e : east_tiles(hill)) {
            if (reaches(map, thief.tile, e)) return true;
        }
        return false;
    }
    void raids(const BotView& view, Orders& orders, const MapInfo& map) {
        std::vector<uint32_t> waiting;
        for (const AntView& a : view.mine()) {
            if (a.type != sim::AntType::Thief) continue;
            const auto mine = raid_.find(a.id);
            if (mine != raid_.end()) {
                if (a.state == sim::UnitState::Infiltrating) mine->second.entered = true;
                if (carries(a)) {
                    raid_.erase(mine);                                                   // loot: it walks home
                } else if (mine->second.entered && a.idle() && now_ >= mine->second.since + 80) {
                    drained_[mine->second.team] = now_ + kDrainedFor;                    // it raided and came away with nothing
                    raid_.erase(mine);
                }
            }
            if (carries(a)) {
                if (ledger_.owner(a.id) == kRaid) ledger_.release(a.id, kRaid);
                continue;
            }
            if (!free_for(a, kRaid) || busy(a.id)) continue;
            const int team = raidable(view, map, victim_, a) ? victim_ : (raidable(view, map, other_, a) ? other_ : -1);
            if (team < 0 || view.ticks_left() < kRaidWindow) {
                if (ledger_.owner(a.id) == kRaid) ledger_.release(a.id, kRaid);
                if (a.idle() && holes_walled(view, map)) waiting.push_back(a.id);
                continue;
            }
            const auto last = raid_.find(a.id);
            if (last != raid_.end() && last->second.team == team && (!a.idle() || now_ < last->second.since + 80)) continue;   // on its way
            const sim::TileCoord click = Gang2Bot::raid_click(view, map.hill(static_cast<uint8_t>(team)));
            if (click.x < 0 || !ledger_.take(a.id, kRaid)) continue;
            orders.special(a.id, click, Priority::Urgent);
            ++counts_.raid_orders;
            raid_[a.id] = Raid{team, now_, false};
        }
        if (waiting.empty() || victim_ < 0 || now_ < staged_ + 100) return;
        const sim::TileCoord hole = east_tiles(map.hill(static_cast<uint8_t>(victim_)))[1];     // with a Fire Ant at work on the walls the Thieves wait three tiles in front of them
        std::vector<uint32_t> far;
        for (const uint32_t id : waiting) {
            const AntView* a = find(view.mine(), id);
            if (a != nullptr && dist(a->tile, hole) > 4) far.push_back(id);
        }
        sim::TileCoord stand;
        if (far.empty() || !free_tile_near(view, sim::TileCoord{hole.x + 3, hole.y}, stand)) return;
        orders.move(far, stand, Priority::Normal);
        staged_ = now_;
    }
    bool free_tile_near(const BotView& view, sim::TileCoord want, sim::TileCoord& out) const {
        for (int32_t r = 0; r <= 3; ++r) {
            for (int32_t dy = -r; dy <= r; ++dy) {
                for (int32_t dx = -r; dx <= r; ++dx) {
                    const sim::TileCoord t{want.x + dx, want.y + dy};
                    if (!view.grid().in_bounds(t) || !MapInfo::walkable(view.grid(), seat_, t, view.walk_context()) || view.grid().has_bomb_at(t) || view.powerup_at(t) != nullptr) continue;
                    out = t;
                    return true;
                }
            }
        }
        return false;
    }

    // ---- the hunt ------------------------------------------------------------------------------------------------------------------------------------------------------
    // how much a blow of `striker` from its side at `e` is worth: a kill first, then the victim's ants, the dangerous and the loaded, the weak and the near
    int32_t worth(const BotView& view, const AntView& striker, const AntView& e) const {
        const auto sign = [](int32_t v) { return v > 0 ? 1 : (v < 0 ? -1 : 0); };
        const sim::TileCoord stand{e.tile.x + sign(striker.tile.x - e.tile.x), e.tile.y + sign(striker.tile.y - e.tile.y)};
        const KillShot shot = kill_shot(view.grid(), e.tile, e.hp, e.type, stand, striker.type);
        int32_t v = shot.kind != KillKind::None ? 100 : 0;
        v += e.team == victim_ ? 20 : 0;
        v += e.type == sim::AntType::Combat ? 24 : (e.type == sim::AntType::Thief || e.type == sim::AntType::Fire ? 12 : (e.type == sim::AntType::Bomber ? 6 : 0));
        v += carries(e) ? 6 : 0;
        v += 10 - static_cast<int32_t>(e.hp);
        v -= 2 * dist(striker.tile, e.tile);
        return v;
    }
    void hunt(const BotView& view, Orders& orders, const MapInfo& map) {
        std::vector<const AntView*> pack;
        for (const AntView& a : view.mine()) {
            if ((a.type != sim::AntType::Combat && a.type != sim::AntType::Fire) || !free_for(a, kHunt) || busy(a.id) || view.powerup_at(a.tile) != nullptr) continue;
            pack.push_back(&a);
        }
        if (pack.empty() || victim_ < 0) return;
        const AntView* lead = pack.front();
        for (const AntView* a : pack) {
            if (a->type == sim::AntType::Combat) {
                lead = a;
                break;
            }
        }
        const sim::TileCoord gate = map.hill(static_cast<uint8_t>(victim_)).entrance;
        const AntView* prey = nullptr;
        int32_t best = 0;
        for (const AntView& e : view.others()) {
            if (!enemy_of(view, e) || !attackable(view, e) || !reaches(map, lead->tile, e.tile)) continue;
            if (dist(lead->tile, e.tile) > kHuntReach && dist(gate, e.tile) > kPreyNearVictim) continue;
            if (now_ < kWallInFrom && dist(map.hill(seat_).entrance, e.tile) > kHomeHunt) continue;
            size_t theirs = 0;                                                            // never into more enemy ants than hunt
            for (const AntView& f : view.others()) theirs += enemy_of(view, f) && !carries(f) && dist(f.tile, e.tile) <= 3 ? 1u : 0u;
            size_t ours = 0;
            for (const AntView& a : view.mine()) ours += !carries(a) && a.hp > kHomeHp && dist(a.tile, e.tile) <= 6 ? 1u : 0u;
            if (e.hp > 2 && theirs > std::max<size_t>(ours, pack.size()) ) continue;
            const int32_t v = worth(view, *lead, e) + (prey_ == e.id ? 15 : 0);          // (the ant it began with is finished first)
            if (prey == nullptr || v > best) {
                prey = &e;
                best = v;
            }
        }
        prey_ = prey != nullptr ? prey->id : 0;
        if (prey != nullptr) {
            std::vector<uint32_t> ants;
            for (const AntView* a : pack) {
                const auto last = ordered_.find(a->id);
                const uint64_t gap = a->idle() ? kBlowGap : kReorderGap;
                if ((!a->idle() && a->state != sim::UnitState::Walking) || (last != ordered_.end() && now_ < last->second + gap) || !reaches(map, a->tile, prey->tile) || exposed(view, *a, *prey)) continue;
                if (ledger_.take(a->id, kHunt)) ants.push_back(a->id);
            }
            strike(orders, ants, *prey);
            return;
        }
        // no prey: the Combat Ant stands on the victim's way to its food
        if (lead->type != sim::AntType::Combat || !lead->idle() || now_ < ordered_[lead->id] + 2 * kReorderGap) return;
        const HillInfo& hill = map.hill(static_cast<uint8_t>(victim_));
        sim::TileCoord post;
        if (!free_tile_near(view, sim::TileCoord{hill.queue.x, hill.queue.y - 4}, post) || dist(lead->tile, post) <= 2 || !reaches(map, lead->tile, post) || !ledger_.take(lead->id, kHunt)) return;
        orders.move({lead->id}, post, Priority::Normal);
        ordered_[lead->id] = now_;
    }

    // ---- banking ----------------------------------------------------------------------------------------------------------------------------------------------------------
    void bank(const BotView& view, Orders& orders, const MapInfo& map) {
        for (const AntView& a : view.mine()) {
            if (!carries(a) || !a.idle()) {
                standing_.erase(a.id);
                continue;
            }
            const auto first = standing_.emplace(a.id, now_).first;
            if (now_ < first->second + kBankAfter) continue;
            orders.move({a.id}, map.hill(seat_).entrance, Priority::Normal);
            ++counts_.home_orders;
            first->second = now_;
        }
    }

    struct Job {
        TaskId task{kNoTask};
        uint64_t since{0};
    };
    struct Healing {
        uint64_t since{0};
        uint64_t ordered{0};
        bool pulled{false};              // stepped out of a Combat Ant's way: free again when healthy, else after kPullTicks
    };
    struct Raid {
        int team{-1};
        uint64_t since{0};
        bool entered{false};
    };

    Tactics tactics_;
    HarvestTask harvest_;
    PowerUpTask powerups_;
    AntLedger ledger_;
    uint8_t seat_{0};
    Profile profile_{};
    const MapInfo* map_{nullptr};
    uint64_t now_{0};
    uint64_t deny_after_{0};
    uint64_t staged_{0};
    int victim_{-1};
    int other_{-1};
    uint32_t prey_{0};
    Counts counts_{};
    std::vector<uint32_t> struck_;                       // own ants that lost hit points since the last look
    std::map<uint32_t, uint8_t> hp_;                     // own ant -> its hit points at the last look
    std::map<uint32_t, Job> jobs_;                       // ant -> the special order or pick-up it is on
    std::map<int64_t, uint64_t> tile_ordered_;           // tile -> the tick of the last order onto it
    std::map<uint32_t, uint64_t> ordered_;               // ant -> the tick of its last blow or post order
    std::map<uint32_t, uint64_t> alarms_;                // enemy ant -> the last tick at which it struck or stood near the own hill
    std::map<uint32_t, Healing> healing_;
    std::map<uint32_t, uint64_t> pulled_;               // ant -> when it last stepped out of a Combat Ant's way
    std::map<uint32_t, Raid> raid_;                      // Thief -> its raid order
    std::map<int, uint64_t> drained_;                    // enemy team whose hill gave no loot -> until when it is left alone
    std::map<uint32_t, uint64_t> standing_;              // loaded ant -> since when it stands
};

}  // namespace ants::ai::bench
