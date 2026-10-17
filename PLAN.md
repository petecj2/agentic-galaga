# Agentic Galaga: plan

An agent that plays Namco's **Galaga** (arcade, 1981) in MAME, reading game state from
RAM and pressing the cabinet's controls, with one headline goal: **beat the cabinet**,
outscoring the 20,000 high score a freshly powered-on machine shows.

This is the fourth project in the family, after [`../agentic-pac-man`](../agentic-pac-man)
and [`../agentic-activision-enduro`](../agentic-activision-enduro). It copies Enduro's
harness, which copied Pac-Man's, and adapts it.

Facts are tagged by source: **[disasm]** Glenn Neidermeier's commented, compilable
disassembly of the rev. B ROMs ([neiderm/arcade](https://github.com/neiderm/arcade));
**[MAME]** the 0.289 driver as seen from Lua; **[spike]** measured in step 0
([spike/RESULTS.md](spike/RESULTS.md)); **[eval]** measured over many games.
Pac-Man's lesson stands: a plausible unverified address is worse than none.

---

## 1. Goals

- **The headline:** a rate, the share of games that **beat 20,000**, with a confidence
  interval over matched seeds. Like Enduro's badge it is binary, the game itself puts
  the bar on screen, and a 1981 player would recognise it.
- **Alongside it:** score and stage reached, with intervals. They move with fewer games.
- Drive Galaga from Python through MAME, reading **RAM, never pixels**.
- **Code first.** Measure what deterministic agents reach before any model goes in the loop.

### Non-goals (for now)

- Reinforcement learning, computer vision.
- Two-player games, cocktail cabinets, the dip switches (defaults: 3 ships, bonus at
  20,000 and 70,000 then every 70,000, difficulty B). **[MAME]**
- Sharing a library with the siblings: copy and adapt.

---

## 2. The game

### 2.1 The board

Three Z80s sharing one RAM: the main CPU runs the game, the first sub-CPU moves
objects and detects collisions, the second runs sound. Namco custom chips handle
inputs and coins (51xx), explosions (54xx) and the I/O bus (06xx). **[disasm] [MAME]**
MAME 0.289 keeps the 51xx and 54xx MCU ROMs as separate sets: **`galaga.zip` alone does
not boot**; `namco51.zip` and `namco54.zip` must sit beside it. **[spike]**

| Block | Holds |
|---|---|
| `$8000`–`$87FF` | tile RAM and colour RAM: the score and high score are drawn here |
| `$8800`–`$8BFF` | object states, attack-wave tables, sprite codes |
| `$9000`–`$93FF` | task tables, stacks, game globals, sprite positions |
| `$9800`–`$9BFF` | player record, machine config, sound, sprite control |

The bridge sends all four, 5,120 bytes, every frame.

### 2.2 How a game runs

| | Fact | Source |
|---|---|---|
| Boot | a RAM/ROM self-test overwrites all RAM for ~865 frames; inputs are lost | [spike] |
| Start | Coin 1 credits (`$99B8`), 1 Player Start begins (`$9201`: 1 → 2 → 3) | [disasm] [spike] |
| Lives | 3 ships: `$9820` counts reserves, 2 → 1 → 0 → `$FF` | [spike] |
| Stages | `$9821`; stage 1 begins ~250 frames after Start, the fighter is armed ~320 later | [spike] |
| Challenging stages | 3, 7, 11, …: aliens fly through without firing or colliding | [eval: no hits ever on 3 or 7] |
| Losing a ship | a bomb, a collision with an alien, or the tractor beam (a boss captures the fighter) | [disasm] [eval] |
| Game over | `$9820` = `$FF`; `$9201` back to 1 about 640 frames later | [spike] |

### 2.3 The playfield

Objects live in parallel tables indexed by an even slot: 48 aliens, the fighter, its
captured twin, two shots, eight bombs. Each has a state, a sprite code, x, and a 9-bit y
that grows down the screen. **[disasm] [spike]** The fighter moves 1.5 px a frame along
y = 297 between x = 17 and 225; a shot appears 4 frames after the button and climbs 6 px
a frame, two at most; bombs fall ~2.5 px a frame with sideways drift. **[spike]**

There is **no autofire**: one press, one shot, and a third press while two shots fly
does nothing. **[spike]** The game's own collision box is about ±6 px. **[disasm]**

---

## 3. How this differs from the siblings

| | Pac-Man | Enduro | **Galaga** |
|---|---|---|---|
| Goal | score | reach day 5 | **beat 20,000** (and score) |
| Losing | 3 lives | miss a quota | **3 ships**, plus bonus ships |
| Control | 4-way, at junctions | steer + sticky speed | **left/right + a fire button you must tap** |
| Hardware | Z80, video RAM | 6507, 128 bytes | **3 Z80s, shared 5 KB** |
| The threat | 4 ghosts with known targeting | traffic in 7 slots | **up to 48 aliens and 8 bombs, diving on curved paths** |
| Information | full | fog hides cars | **full**: everything on screen is in RAM, and nothing is hidden |
| Strategy | which dots, when to hunt | pacing, posture per phase | **when to kill, when to dodge, whether to risk a capture for a double fighter** |

Galaga sits between the two: reflexes matter as in Enduro (a bomb can be 20 frames
from the fighter when it's released), and there is real strategy in which aliens to
shoot first, how to handle the tractor beam, and how to play challenging stages.

### 3.1 What carries over

The Lua bridge and its three wait mechanisms; the protocol shape; `doctor`,
`mock-handshake` and `handshake`; the play loop, recorder and seeded perturbation; the
eval harness with Wilson and bootstrap intervals, matched seeds and resume; the tracker's
anomaly discipline; Enduro's lookahead planner as the first serious agent.

### 3.2 What doesn't

- **A start sequence with a coin.** Pac-Man had one; Enduro didn't.
- **The self-test.** Nothing works for 865 frames.
- **No fixed clock.** A game lasts as long as the ships do.
- **A trigger the agent must pulse.** Holding fire fires once.

---

## 4. Build steps

| Step | What | Status |
|---|---|---|
| 0 | Spike: boot, inputs, RAM map against the disassembly | ✅ [spike/RESULTS.md](spike/RESULTS.md) |
| 1 | Bridge: `bridge.lua`, protocol, launcher, mock, scripted handshake | ✅ PASS against MAME |
| 2 | Tracker: modes, stages, hits, ships, score, anomalies; play loop; recorder | ✅ zero anomalies on every game so far |
| 3 | Blind rungs: `idle`, `turret`, `sweeper`, `random` | ✅ |
| 4 | `dodger`: lookahead against bombs and divers, aim where aliens will be | ✅ beats 20,000 in 93% of games |
| 5 | Eval harness: matched seeds, cabinet rate, score with intervals | ✅ |
| 6 | Tractor beam: decode the capture states, avoid or exploit capture | measured: only 3% of ships lost; lower priority |
| 7 | Better threat model: divers' curved paths (the disassembly has the flight tables) | next, once deaths are split into bombs and divers |
| 8 | Strategy: target order, double fighter, challenging-stage play | |
| 9 | A model in the strategy loop, measured against the code control, in realtime | later |

### What would change the plan

- **If `dodger` already beats 20,000 most of the time,** raise the bar to the
  top of the default top-five table, or to a stage, and put the effort into
  survival in later stages, where bombs thicken.
- **If captures are a large share of losses,** step 6 moves ahead of everything.
- **If deaths are mostly to divers, not bombs,** step 7 (curved paths) comes first.
