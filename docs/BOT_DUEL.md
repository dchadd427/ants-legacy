# The 2-versus-1 bench

People have beaten two Hard bots that play as a team on TREASURE. This page is the home of the bench that is meant to show that in the arena: a lone test opponent (`human2`) and the counts of a match of one seat against a pair. **It does not beat the pair yet.** It puts some of the same pressure on the nearer bot, but the pair won all 96 matches.

## Running it

```
cmake --build build --target bot_arena -j8
./build/bot_arena --map TREASURE --seeds 1..96 --seat 0=human2:hard --seat 1=standard:hard --seat 2=standard:hard --teams 1+2 --duel --quiet --threads 8
```

`--duel` prints one `DUEL` line for each seat of each match (left out with `--quiet`), the means of each seat and, for one seat against a pair, `DUEL sides`: both scores, the pair's margin with its standard error, the wins, the weaker bot's score and the matches in which it ended at 100 or less. On top of the arena's own numbers (score, banked, raids, raid points both ways, hatches, kills, ants lost, bombs, fire walls) it counts:

| Number | Meaning |
|---|---|
| `runs` | attack runs on the seat: the blows of enemy ants on its ants, with no more than 8 seconds between two of them |
| `own`, `ally`, `unanswered` | runs in which an ant of the seat struck back at a side that struck (from the first blow to 8 seconds after the last); else runs in which an ant of the ally did, within 10 tiles; else the rest |
| `walled_s` | seconds in which the seat's ants could walk from their hill to no pile with units left, although a pile that the hill reached at the start still held food |
| `blows`, `bomb_hits` | blows the seat's ants landed, and its bombs that hurt an enemy ant (as in the people numbers, [BOT_PEOPLE.md](BOT_PEOPLE.md#the-people-numbers)) |

The code is `tools/duel_tally.hpp` and `tools/duel_report.hpp`. It only reads the engine: a match under it ends on the same state hash (AI62.12).

## The bench bot `human2`

A test-only bot (`tools/bench_human2.hpp`; never in the registry, so no game, room or server can seat it). It is a client like every bot: the view, the orders, the controller and its level's profile. The header lists its habits in the order of a look. In short, against the enemy hill nearest to its own (the victim) it keeps its own thief hole walled and clears enemy walls off its gate; puts a wall of the victim's hole out with a Fire Ant for a waiting Thief; sends every Thief it has to raid; hunts with Combat and Fire Ants (first near home, from 6:00 anywhere), kills by water and bombs first; walls the victim's gate in from 6:00; lays a bomb fence across the way from the victim, then a few bombs round it; sends hurt ants home early; harvests with the rest.

Of the standard bot's tasks it runs only the harvest and power-up ones, as `gang2` does, so a change to the standard bot's fights, walls, raids or healing does not change the bench. A change to those two tasks, or to the values of the level's plan that they read, does.

## How close it comes

TREASURE, seeds 1 to 96, means per match; seat 0 is alone, seats 1 and 2 are a team; the arena's sink latency of 3 ticks. "People" are round figures of games in which a person beat the pair, counted by the same tally; the person's bombs and walls varied the most. "Nearer" is the bot whose hill is next to the lone one.

| measure | people | a Hard bot in the lone seat | `human2` |
|---|---|---|---|
| lone score | 1,750 to 2,600 | 1,669 | 524 |
| pair score together | 1,400 to 1,500 | 4,922 | 4,286 |
| pair margin (standard error) | -250 to -1,200 | +3,253 (95) | +3,762 (153) |
| weaker bot's score | about 0 | 2,293 | 1,493 |
| pair ants lost, nearer / farther | 12 to 13 together | 0.9 / 1.0 | 2.6 / 1.1 |
| pair kills | 0 to 1 | 3.4 | 4.3 |
| lone ants lost / kills | 0 to 1 / 12 to 13 | 3.4 / 1.9 | 4.3 / 3.6 |
| attack runs on the pair; answered by own / ally / nobody | about 20; 35% / 5% / 60% | 11; 55% / 6% / 39% | 21; 54% / 7% / 39% |
| seconds walled in, nearer / farther | 0 to 130 each | 0 / 4 | 35 / 6 |
| lone bombs (bombs that hurt) | 0 to 40 (up to 20) | 8 (3) | 35 (16) |
| lone raids / points they took | 17 to 34 / 850 to 1,600 | 2.5 / 124 | 5.9 / 285 |
| points the pair's raids took | 50 to 100 | 236 | 383 |

Single matches that look like the lost games are rare. In 96, the nearer bot lost 4 or more ants in 35 and 6 or more in 5; it ended at 500 or less in 12 and at 100 or less in 4; a bot of the pair was walled in for 100 seconds or more in 13. The pair's margin was under 2,000 in 16, and 95 at the closest. The choices below were made on seeds 1 to 48, where the margin is 3,393; on seeds 49 to 96 it is about 4,130, so judge a change on seeds that did not choose it.

**One against one** (sanity row; the same seeds, seat 0 against the nearer Hard bot alone): `human2` wins 60 of 96, margin +160 (standard error 172, so not clearly ahead). The Hard bot loses 4.1 ants, 528 points to raids and 125 seconds walled in; `human2` loses 2.3 ants and kills 4.1. A Hard bot in seat 0 of the same matches wins 39, margin -331 (130).

**What is missing.** `human2` loses about 4 ants a match where the people lost at most 1: its hurt ants are followed home and finished, and its hunters are knocked into the water. It raids 6 times, not 17 to 34: TREASURE has four Thief power-ups, it takes 2.2 a match (the swarm of four almost never forms), and the pair keeps its holes walled. It kills 3.6, not 12 to 13. The people did these things with a click for every ant at the right moment; a script with fixed rules does not. Against `human2` the pair also answers more of the attacks on it than in the lost games (54% against about 35%).

**For judging a fix** the margin against `human2` says little yet. Use the pressure numbers of the pair in the 2-versus-1 run (own and ally answers, nearer bot's ants lost and score, seconds walled in) and the one-against-one row, always as the same seeds before and after.

## What was tried

`human2` against the pair, one change at a time (lone score, pair margin; seeds 1 to 48 unless said; a difference under about 400 in the margin is within the noise).

| change | lone | margin |
|---|---|---|
| first version | 122 | 4,610 |
| + puts walls out round its own gate, no strike from a spot where one blow drowns it (96 seeds) | 235 | 4,238 |
| + no raid, wall or bomb beside an enemy Combat Ant (the base of the next two rows) | 326 | 3,911 |
| + home at 6 hit points (before: 3) | 428 | 3,670 |
| + steps out of a Combat Ant's way (the base of the next five rows) | 480 | 3,504 |
| ... no hunt at all | 633 | 3,807 |
| ... hunts only within 14 tiles of home, with no bombs round the victim | 673 | 3,566 |
| ... no fence at home | 177 | 4,643 |
| ... no bombs round the victim | 570 | 3,748 |
| ... walls the victim in from 2:00 | 277 | 3,831 |
| **shipped**: hunts within 9 tiles of home until 6:00, 4 bombs round the victim | 683 | 3,393 |

Also tried and no help: three stricter rules for the odds of the hunt, no post for the Combat Ant, a smaller group of helpers, no guard of the own hill (more food banked, but more than twice the points lost to raids), an earlier second Thief and swarm, home at 7 hit points.

**The same habits on the standard bot's body** (not shipped). A prototype ran the Hard bot itself and gave its Fire Ant, Bomber and Thieves to the habits through its ant ledger. Its best settings scored 1,670 to 1,790 with a margin of 2,950 to 3,010, which is within the noise of a plain Hard bot in the lone seat (1,775 and 3,138 on seeds 1 to 48). With every habit on, it scored 659 (margin 4,108): a Fire Ant that leaves for the other side leaves the own hole open. It would also change with every fix that the bench is meant to judge.

For comparison, on seeds 1 to 48 `gang2` in the lone seat scores 13 (margin 4,956) and `aggressor2` 1 (margin 5,239).

## Tests

`tests/test_ai/test_ai_human2.cpp` (suite 2.20, [TESTING_SUITES.md](TESTING_SUITES.md)), AI62.1 to AI62.12: a whole match with every order allowed that replays and repeats; scenes for the habits (not covered: stepping out of a Combat Ant's way and the choice of a prey that a blow kills); the counting rules of the tally; a match under the tally. `bot_arena --selftest` checks the `--duel` option.
