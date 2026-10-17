# The agent ladder

The policies in this project, from one that presses nothing to the ones meant to beat
the cabinet. Each rung is a deliberate comparison with the one below it. The plan is
[PLAN.md](PLAN.md); the facts the agents stand on are in `src/agentic_galaga/game/` and
[spike/RESULTS.md](spike/RESULTS.md).

**The bar: beat 20,000**, the high score a freshly powered-on cabinet shows, in a
three-ship game at the default settings.

---

## 1. What an agent is

```python
class Agent(Protocol):
    name: str
    def reset(self, seed: int) -> None: ...         # once per game
    def act(self, view: GameView) -> Control: ...   # every frame of play, 60 Hz
```

`Control` is a held **move** (left, right, none) and a held **fire** button. Galaga
fires once per press, so agents tap: `Trigger` turns "I want to fire" into presses two
frames down, two up.

What an agent does **not** do: start the game. The harness (`play.py`) waits out the
self-test, waits a seeded 0–119 frames, drops a coin, waits a seeded 10–69 frames,
presses Start, and overrides the agent's move for a seeded 0–29 frames once the fighter
is first live. Galaga's random number generator runs every frame, so those offsets make
distinct games: 50 of 50 `dodger` games differ. Games run in lockstep and are
deterministic per seed.

`GameView` is one decoded frame:

| Field | Meaning | Source |
|---|---|---|
| `mode` | boot, attract, credited, playing, game over | `$9201` plus history |
| `stage`, `score`, `ships` | stage counter; score from the tiles; reserve ships (−1 when the last is lost) | `$9821`; `$83F8`–`$83FD`; `$9820` |
| `field.fighter_x`, `field.fighter_alive` | x 17–225; drawn, not hit, armed | `$9362`; `$99BF`; `$9842` |
| `field.aliens` | every active alien: state, x, y, sprite code | object tables |
| `field.shots`, `field.bombs` | live missiles | object tables |
| `challenge` | a challenging stage (unverified) | `$9825` |
| `ram` | all 5,120 bytes | |

---

## 2. The ladder

| Rung | What it does | Question it answers |
|---|---|---|
| `idle` | nothing | Does the harness run a game to game over cleanly? |
| `random` | random move held 15 frames, fire half the time | The blind baseline |
| `turret` | never moves, fires as fast as it can | What does shooting alone get? |
| `sweeper` | wall to wall, firing all the time | The arcade beginner |
| **`dodger`** | lookahead against bombs and divers; aims where aliens will be | Do eyes and reflexes beat the cabinet? **Yes: 93%** |
| `beam-aware` | planned: avoid or exploit the tractor beam | What do captures cost? |
| `strategist` | planned: target order, double fighter, challenging stages | Does strategy add to reflexes? |
| `model-strategist` | later: a model picks the strategy, code flies | Does a model beat the code control? |

### 2.1 The blind rungs

All four end every game cleanly with zero tracker anomalies. None ever beat 20,000.

- **`idle`** scores nothing. Its fighter sits at x = 122 and is bombed three times on
  stage 1. It proved the harness: boot, coin, Start, game over, teardown.
- **`random`** and **`turret`** both score about 3,000. Standing still and firing is
  slightly better than wandering (+236, 31 of 50 seeds).
- **`sweeper`** doubles them (6,907, best 18,150) and is the only blind rung to reach
  stage 2. Moving is a defence on its own: a bomb aimed at where you were misses.

### 2.2 `dodger`

`agents/dodger.py`. Every frame:

- **See** each bomb and each alien out of formation, with a velocity averaged over its
  last `smooth` frames.
- **Plan:** hold left or right for 0–60 frames, then stop: 15 plans. Roll each forward
  45 frames at 1.5 px a frame, move every threat in a straight line, and find the first
  frame a threat is inside the game's hit box plus a margin (4 px for bombs; 6 px for
  divers, growing 0.25 px a frame because they curve).
- **Choose:** a plan with no collision beats one with; a later collision beats an earlier
  one; then the plan that ends nearest the aim point; then the one that moves least.
- **Aim** at where an alien will be when a shot gets there (4 frames, then 6 px a frame):
  divers first, then the lowest alien in formation.
- **Fire** whenever a shot is free and some alien will be over the fighter when it lands.

**What it doesn't know:** the tractor beam, the curved paths divers fly, and anything
about stages beyond "shoot what is there".

#### The first version, and the bug in it

The first `dodger` read velocity from one frame. Positions are whole pixels and speeds
aren't: a bomb doing −1.5, +2.5 a frame reads −1/+2 one frame and −2/+3 the next. So it
under-predicted, and replaying its deaths through the planner showed it choosing a plan
that crossed in front of a bomb it had seen 30 frames earlier, then finding every plan
blocked 6 frames before the hit. Averaging over six frames fixed it. The one-frame
version is kept as `dodger:smooth=1`.

(An earlier bug: a spent shot keeps state 6 with x zeroed, so the agent saw both shots
always in flight and fired three times in 9,000 frames.)

---

## 3. Results

All games lockstep, unthrottled, at default dip switches, with zero tracker anomalies and
zero errors in every one of the 450.

### 3.1 The ladder, seeds 1000–1049

`runs/eval-ladder-1/report.txt`. `dodger` here is the one-frame-velocity version
(`dodger:smooth=1`).

| Agent | Beat 20,000 (95% CI) | Score, mean (95% CI) | Best | Stage reached | Accuracy |
|---|---|---|---|---|---|
| `idle` | 0% (0–7%) | 0 | 0 | 1.0 | – |
| `random` | 0% (0–7%) | 2,757 (2,558–2,979) | 5,380 | 1.0 | 39% |
| `turret` | 0% (0–7%) | 2,993 (2,880–3,106) | 3,850 | 1.0 | 43% |
| `sweeper` | 0% (0–7%) | 6,907 (5,949–7,981) | 18,150 | 1.8 | 35% |
| `dodger:smooth=1` | **60% (46–72%)** | 26,654 (22,202–31,297) | 61,780 | 5.7 | 52% |

### 3.2 Smoothing, on 100 fresh seeds (2000–2099)

The smoothing was found by replaying deaths on seeds 1002, 1004 and 1005, so it was
measured on seeds it had never seen. `runs/eval-dodger-smooth/report.txt`.

| Agent | Beat 20,000 (95% CI) | Score, mean (95% CI) | Best | Stage reached (95% CI) | Accuracy |
|---|---|---|---|---|---|
| `dodger:smooth=1` | 74% (65–82%) | 34,426 (31,393–37,702) | 89,700 | 7.6 (7.0–8.1) | 49% |
| **`dodger`** | **93% (86–97%)** | **75,934 (70,963–80,834)** | 116,400 | **14.0 (13.1–14.8)** | 60% |

Paired on the same seeds: **+41,508 points (+35,610 to +47,153)**, higher on 90 of 100;
cabinet rate +19 points (+9 to +29), beating 20,000 on 24 seeds where the one-frame
version didn't, and failing on 5 where it did.

**How it loses ships:** of 449 ships lost across the 100 games, 434 were hits and 15
were captures by the tractor beam. It earned 149 bonus ships. Challenging stages (3, 7,
11, …) never cost a ship.

### 3.3 What it says

- **Reflexes beat the cabinet.** As in Enduro, the step that mattered was seeing
  threats accurately and planning a few frames ahead. Nothing about strategy is in
  `dodger`, and it beats 20,000 93% of the time.
- **The bar is too low now.** The 20,000 cabinet score was the right first bar and is
  nearly saturated. The next bar should be a stage (say, 20) or the top of the default
  top-five table, with mean score alongside.
- **Captures are a small cost** (3% of losses), so the tractor beam is less urgent than
  PLAN step 6 assumed. Deaths are still mostly hits: the next thing to find out is
  whether they are bombs or divers, which decides between better bomb margins and
  modelling divers' curved paths (the disassembly has the flight tables).

```bash
uv run galaga-agent eval --agent idle --agent random --agent turret --agent sweeper \
    --agent dodger:smooth=1 --games 50 --seed 1000
uv run galaga-agent eval --agent dodger:smooth=1 --agent dodger --games 100 --seed 2000
```

