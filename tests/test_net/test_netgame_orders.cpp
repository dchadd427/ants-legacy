// Tests of the game's side of the tick of an order (protocol 30, docs/NETWORK_PORT.md "Protocol 30: the tick of an order"), in a match of real NetGames on the local network: the game stamps every order
// with the tick that its screen applied it at, the host answers it and executes it there when that tick is still open, and the numbers of the orders go on when the prediction is made again; and the round trip of the other people that a hosting game measures (protocol 31).
#include "netgame_fixtures.hpp"

namespace {

// A match of a host (seat 0) and one guest (seat 1) that is running
struct OrderMatch {
    Table t;
    bool ok{false};
    Machine* host{nullptr};
    Machine* guest{nullptr};

    OrderMatch() {
        Machine& alice = t.add("Alice");
        if (!alice.net.host(0, "Alice", true)) return;
        alice.net.set_map("TINY.LVL");
        Machine& bob = t.add("Bob");
        if (!bob.net.join("127.0.0.1", alice.net.listen_port(), "Bob")) return;
        host = &alice;
        guest = &bob;
        if (!t.run_until([&]() { return bob.net.phase() == NetGame::Phase::Room && bob.net.my_seat() == 1 && alice.net.can_start(); }, 8000)) return;
        uint64_t hash = 0;
        if (!hash_file(maps_dir() + "TINY.LVL", hash) || !host->net.start_match(11, hash)) return;
        ok = t.run_until([&]() { return everybody_running(t); }, kUntilRunning);
    }
    uint32_t own_ant() { return first_ant(*guest, 1); }
};

void run_order_cases() {
    TEST_CASE("N25.6 The Game Stamps Its Orders (Protocol 30): The Host Answers Every Order, And The Host Executes The Order At That Tick When It Is Still Open (A Lead That The Answers Have Raised Covers The Lag)") {
        OrderMatch m;
        ASSERT_TRUE(m.ok);
        m.t.run(2500);                                                                   // (turns arrive)
        ASSERT_TRUE(m.guest->net.predicting());
        const uint32_t ant = m.own_ant();
        std::vector<uint64_t> stamped;
        for (uint32_t j = 0; j < 18; ++j) {
            ASSERT_EQ(m.guest->net.submit(order(1, ant, static_cast<int16_t>(10 + j), 12)).status, sim::CommandResult::Status::Applied);
            stamped.push_back(m.guest->net.prediction()->last_order_tick());
            m.t.run(230 + 31 * (j % 3));                                                 // (the orders are given at different moments of the tick)
        }
        m.t.run(500);
        ASSERT_EQ(m.guest->net.prediction()->stats().order_acks, uint64_t{18});          // (the host answered every order)
        size_t at_stamp = 0;
        for (size_t i = 0; i < stamped.size(); ++i) {
            for (const auto& executed : m.host->applied) {
                if (executed.second.issuer == 1 && executed.second.tile_x == static_cast<int16_t>(10 + i) && executed.first == stamped[i]) ++at_stamp;
            }
        }
        ASSERT_TRUE(at_stamp >= 14u);                                                    // (the first orders may be late, before the answers have taught the lead)
    } TEST_END();

    TEST_CASE("N25.8 A Hosting Game Stamps Its Own Orders Too (The Sequencer Is Its Own Host: Its Answer Is Given At Once): Every Order Of The Host's Player Is Answered, The Prediction Learns The Lag From It, And The Order Is Executed At The Tick That It Was Stamped With Once The Lead Covers The Lag") {
        OrderMatch m;
        ASSERT_TRUE(m.ok);
        m.t.run(2500);
        ASSERT_TRUE(m.host->net.predicting());
        const uint32_t ant = first_ant(*m.host, 0);
        std::vector<uint64_t> stamped;
        for (uint32_t j = 0; j < 14; ++j) {
            ASSERT_EQ(m.host->net.submit(order(0, ant, static_cast<int16_t>(10 + j), 12)).status, sim::CommandResult::Status::Applied);
            stamped.push_back(m.host->net.prediction()->last_order_tick());
            m.t.run(230 + 31 * (j % 3));
        }
        m.t.run(500);
        const Prediction::Stats& st = m.host->net.prediction()->stats();
        ASSERT_EQ(st.order_acks, uint64_t{14});                                          // (every order was answered, at once)
        ASSERT_TRUE(m.host->net.prediction()->learned_lag_ticks() >= 1u);                // (and the lag is learned from the answers)
        size_t at_stamp = 0;
        for (size_t i = 0; i < stamped.size(); ++i) {
            for (const auto& executed : m.host->applied) {
                if (executed.second.issuer == 0 && executed.second.tile_x == static_cast<int16_t>(10 + i) && executed.first == stamped[i]) ++at_stamp;
            }
        }
        ASSERT_TRUE(at_stamp >= 11u);                                                    // (the first orders may be late, before the answers have taught the lead)
    } TEST_END();

    TEST_CASE("N25.9 The Numbers Of The Orders Go On When The Prediction Is Made Again In The Same Match (Switched Off And On): The Answer That Was On Its Way When It Went Off Is About An Order Of The Old Prediction, And No Order Of The New One Has Its Number; Only The Orders Of The Match Are Counted") {
        OrderMatch m;
        ASSERT_TRUE(m.ok);
        m.t.run(2500);
        ASSERT_TRUE(m.guest->net.predicting());
        const uint32_t ant = m.own_ant();
        for (int16_t j = 0; j < 3; ++j) {
            ASSERT_EQ(m.guest->net.submit(order(1, ant, static_cast<int16_t>(10 + j), 12)).status, sim::CommandResult::Status::Applied);
            m.t.run(200);
        }
        ASSERT_EQ(m.guest->net.prediction()->last_order_seq(), 3u);
        m.guest->net.set_prediction_enabled(false);                                      // (the player switches it off: the prediction is gone, and so is its count)
        m.t.run(300);
        ASSERT_TRUE(m.guest->net.prediction() == nullptr);
        ASSERT_EQ(m.guest->net.submit(order(1, ant, 20, 12)).status, sim::CommandResult::Status::Applied);       // (an order with no prediction carries no number)
        m.t.run(200);
        m.guest->net.set_prediction_enabled(true);
        m.t.run(600);
        ASSERT_TRUE(m.guest->net.predicting());
        ASSERT_EQ(m.guest->net.submit(order(1, ant, 21, 12)).status, sim::CommandResult::Status::Applied);
        ASSERT_EQ(m.guest->net.prediction()->last_order_seq(), 4u);                      // the number after the last one of the old prediction, not 1 again
        m.t.run(400);
        ASSERT_EQ(m.guest->net.prediction()->stats().order_acks, uint64_t{1});          // (and the host's answer to it is the only one that this prediction took)
    } TEST_END();

    TEST_CASE("N25.10 The Round Trip Of The Other People (Protocol 31): A Hosting Game Measures The Round Trip Of Its Guest; The Guest Is Told 0 For The Host's Own Seat (The Host Is Its Server: Its Own Corner Says 0 Too), And Has None For Itself Or For An Empty Seat") {
        OrderMatch m;
        ASSERT_TRUE(m.ok);
        ASSERT_TRUE(m.t.run_until([&]() { return m.host->net.peer_rtt_ms(1) >= 0; }, 4000));             // (a Ping every second and its Pong)
        ASSERT_TRUE(m.host->net.peer_rtt_ms(1) < 999);
        ASSERT_EQ(m.host->net.peer_rtt_ms(0), -1);                                       // (the host's own seat: no number for oneself)
        ASSERT_EQ(m.host->net.peer_rtt_ms(2), -1);                                       // (nobody there)
        ASSERT_EQ(m.host->net.peer_rtt_ms(200), -1);                                     // (no such seat)
        m.t.run(2500);                                                                    // (the Pings message of the host has been to the guest by now)
        ASSERT_EQ(m.guest->net.peer_rtt_ms(1), -1);                                      // (its own number is its own ping)
        ASSERT_EQ(m.guest->net.peer_rtt_ms(0), 0);                                       // (the host holds a seat: it tells 0 for it, its round trip to itself, so the guest's row of the host is "0 ms" and not "-- ms")
        ASSERT_EQ(m.host->net.ping_ms().value_or(999u), 0u);                             // (and that is what the host's own corner says of itself)
        ASSERT_EQ(m.guest->net.peer_rtt_ms(3), -1);
    } TEST_END();
}

}  // namespace

void run_order_netgame_tests() { run_order_cases(); }
