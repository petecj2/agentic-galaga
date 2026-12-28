# Agentic Galaga

An agent that plays Namco's *Galaga* (arcade, 1981) in MAME and tries to **beat the
cabinet**, outscoring the 20,000 high score a freshly powered-on machine shows, in a
three-ship game at the default settings.

## The result so far

**`dodger` beats 20,000 in 93% of games (95% CI 86–97%)** over 100 seeds it was never
tuned on, averaging 75,934 points and stage 14, best 116,400. **There is no language
model in it.**

| Agent | What it does | Beat 20,000 | Mean score | Stage |
|---|---|---|---|---|
| `sweeper` | wall to wall, firing all the time | 0% (0–7%) | 6,907 | 1.8 |
| `dodger:smooth=1` | lookahead, one-frame threat velocities | 74% (65–82%) | 34,426 | 7.6 |
| **`dodger`** | lookahead, velocities averaged over six frames | **93% (86–97%)** | **75,934** | **14.0** |

(`sweeper` is from a 50-seed run on seeds 1000–1049; the two `dodger` rows are paired on
seeds 2000–2099. Details and every rung in [AGENT-LADDER.md](AGENT-LADDER.md).)

The finding so far echoes Enduro's: **accurate eyes and a short lookahead beat the
cabinet without any strategy.** The one change that mattered most was measuring threat
velocity over six frames instead of one, worth +41,508 points a game on the same seeds.

## How it works

- **MAME + Lua bridge.** A Lua script inside MAME sends the four blocks of RAM the
  three Z80s share (5,120 bytes) to Python every frame and holds whatever move and fire
  button Python sends back, plus Coin and Start pulses. Python does all the interpreting.
- **A RAM map from a disassembly, checked in the emulator.** Glenn Neidermeier's
  commented disassembly of the rev. B ROMs ([neiderm/arcade](https://github.com/neiderm/arcade))
  named the addresses; a spike confirmed each against a recorded game: game state,
  credits, ships, stage, hits, shots, the score tiles, and the object tables that hold
  every alien, shot and bomb ([spike/RESULTS.md](spike/RESULTS.md)).
- **A tracker** (`game/tracker.py`) that turns RAM into modes and events (game start,
  stage start, hit, ship lost, extra ship, beat the cabinet, game over) and records
  anything its rules say can't happen. Every game played so far: zero anomalies.
- **A lookahead agent** (`agents/dodger.py`), the same idea as Enduro's driver: roll 15
  move plans 45 frames ahead against every bomb and diver, keep the safe one that lines
  up a shot, and fire when an alien will be there when the shot arrives.

## Running it

You need MAME (0.289 was used: `brew install mame`), [uv](https://docs.astral.sh/uv/),
and your own ROMs in `roms/`: **`galaga.zip`, `namco51.zip` and `namco54.zip`**. MAME
keeps the 51xx and 54xx custom-chip ROMs as separate sets and won't start Galaga without
them. The ROMs are copyrighted and not included.

```bash
uv sync
uv run galaga-agent doctor                     # MAME, the three ROM sets (verifyroms), the bridge
uv run galaga-agent mock-handshake             # the Python side, with no emulator
uv run galaga-agent handshake --headless --speed 0

# Watch a game at normal speed (Esc in the MAME window quits)
uv run galaga-agent play --agent dodger --seed 2001 --speed 1 --sound

# The eval: matched seeds, cabinet rate and score with intervals; resumable with --out
uv run galaga-agent eval --agent sweeper --agent dodger --games 100 --seed 2000

# Record a game to video, then compress it
uv run galaga-agent play --agent dodger --seed 2001 --headless --speed 0 --sound --avi game.avi
ffmpeg -i runs/<run>/seed-2001/snap/game.avi \
       -c:v libx264 -crf 20 -pix_fmt yuv420p -c:a aac -movflags +faststart game.mp4

uv run pytest                                  # no emulator needed
```

`galaga-agent agents` lists every policy. Parameters are set with `--param key=value` on
`play` and `agent:key=value` on `eval`. Games run in lockstep and are deterministic per
seed.

## Documents

- [PLAN.md](PLAN.md): the goal, what is known about the game and where from, and the build steps.
- [AGENT-LADDER.md](AGENT-LADDER.md): each agent, what it established, and the measured results.
- [spike/RESULTS.md](spike/RESULTS.md): the first emulator spike and the RAM map's verification.

A companion to [agentic-pac-man](https://github.com/petecj2/agentic-pac-man) and
[agentic-activision-enduro](https://github.com/petecj2/agentic-activision-enduro), whose
harness this reuses.

## Part of the Agentic Arcade white paper

This is the paper's short corroboration of the Enduro result: *Research code where it's
fast. Models where it's uncertain. Memory where it's repeatable.* The paper's three main
projects are [agentic-pac-man](https://github.com/petecj2/agentic-pac-man),
[agentic-activision-enduro](https://github.com/petecj2/agentic-activision-enduro) and
[agentic-intellivision-utopia](https://github.com/petecj2/agentic-intellivision-utopia).

## Licence

MIT. See [LICENSE](LICENSE). The game itself is not included.
