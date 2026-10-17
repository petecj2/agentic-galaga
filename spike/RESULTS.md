# Step 0 spike: results

MAME 0.289, set `galaga` (Namco rev. B) with `namco51` and `namco54`; `mame -verifyroms galaga`
reports the set good. Measured 2026-10-16.

Tooling: `runner.lua` plays a schedule of inputs and dumps the four shared-RAM blocks
(5,120 bytes) every frame; `run.py` drives it headless and unthrottled; `ram.py` reads
the dumps. `discover.lua` lists ports, devices and screens. Dumps go in `spike/data/`
(gitignored); `tools/make_game_fixture.py` cuts the test fixture from one.

```bash
uv run python spike/run.py spike/data/s2.bin 15000 "1000:COIN=1;1006:COIN=0;1100:START=1;1106:START=0;..."
```

## Done criteria

| Criterion | Result |
|---|---|
| MAME boots Galaga | **Yes**, once `namco51.zip` and `namco54.zip` sit beside `galaga.zip`: MAME 0.289 keeps the 51xx and 54xx MCU ROMs as separate devices and refuses to start without them |
| Inputs from Lua | **Yes.** `:IN0` `P1 Left`/`P1 Right`; `:IN1` `P1 Button 1`, `Coin 1`, `1 Player Start`. `set_value(1)` presses, re-applied every frame |
| Read RAM | **Yes**, `:maincpu` `program` space; `read_range` exists, so a block is one call |
| Throughput | **~1,900 fps** headless with the raw dump runner (32× realtime); **~400–1,000 fps** through the full bridge, which hex-encodes 5,120 bytes a frame |
| Determinism | **Yes.** `dodger` seed 1000 replayed frame for frame (19,482 frames, 39,400 points) |
| Seeds vary games | **Yes, for agents that act**: 18/18 `dodger` games distinct, 16/18 `turret`. `idle` only varies its death timing (5 distinct of 18) |

## The boot

The board runs a RAM/ROM self-test that scribbles over all of RAM for the first ~865
frames. `$9201` reads garbage until then, including transient 2s, never a 1. A coin
or Start pressed during the test is lost (the first spike, `s1`, did exactly that and
recorded the attract demo). The tracker waits for 30 consecutive frames of attract mode.

## The RAM map, checked

Names come from Glenn Neidermeier's commented, compilable disassembly of the rev. B
ROMs ([neiderm/arcade](https://github.com/neiderm/arcade), `galag/galagao_ASxxx/rom0/mrw.s`,
`structs.inc`, `gg1-3.s`, `gg1-5.s`). Every address below was then checked against spike
`s2`: coin at 1000, Start at 1100, right 1800–2000, left 2000–2400, a tap every 16
frames from 1800.

| Address | Meaning | What s2 showed |
|---|---|---|
| `$9201` | game state | 1 attract from 865, 2 at 1004 (coin), 3 at 1104 (Start), 1 again at 4193 |
| `$99B8` | credits | 0 → 1 on the coin, 1 → 0 on Start |
| `$9820` | reserve ships | 2 at the start; 1, 0, then `$FF` ~100 frames after each hit |
| `$9821` | stage | 0 → 1 at 1342, when stage 1's intro ends |
| `$9842` | attack enable | 0 while the fighter respawns; 1 once it can act (1534) |
| `$9844`, `$9846` | hits, shots (16-bit) | 8 hits from 45 shots by game over; the demo keeps writing them in attract |
| `$99BF` | fighter hit | 1 on the frame of each of the three hits (2550, 3029, 3443) until respawn |
| `$83F8`–`$83FD` | score, as tiles, units first | 970 at game over; tile `$24` is a blank |
| `$83ED`–`$83F2` | high score | 20,000 |
| `$8800+L`, `$9300+L`, `$9301+L`, `$9B01+L` bit 0 | object state, x, y bits 0–7, y bit 8 | below |

**The player record lags Start by one frame.** On the frame `$9201` goes to 3, `$9820`
and `$9821` still hold the demo's values; they are written on the next frame.

**The fighter is controllable ~570 frames after Start**: stage 1 begins at ~250, the
fighter is drawn at ~350 and armed (attack enable) at ~430 after that.

## Objects

Even slots `L`: `$00`–`$5E` the 48 aliens, `$62` the fighter, `$60` a captured
fighter, `$64`/`$66` the two shots, `$68`–`$76` eight bombs. x runs 17–225 (start 122);
y is 9 bits and grows down the screen; the fighter sits at y = 297.

| Measured | Value |
|---|---|
| Fighter speed | 1.5 px a frame (alternately 1 and 2) |
| Button to shot | 4 frames |
| Shot speed | 6 px a frame, up |
| Bomb speed | ~2.5 px a frame down, up to ~0.6 sideways |
| Alien states | `$80` inactive, 1 formation, 2 returning, 3 and 7 arriving, 4 exploding, 5 score, 9 diving (disassembly; 1, 3, 9 seen) |
| Missile states | 6 live. **A spent shot keeps state 6 and has x zeroed**; a free bomb reads `$80` |

The spent-shot rule cost a bug: the first `dodger` read both shots as always in flight
and fired three times in 9,000 frames.

## Collision box

From the disassembly's `hitd_det_fghtr`: the fighter is hit when |dy| < ~6 and dx in
about −6..+5 (wider with a double fighter). The agents use it plus a margin.

## Not yet checked

- The tractor beam: which states a capturing boss and a captured fighter go through.
  Games show ships lost with no hit, which is the capture; the agents don't avoid it.
- Challenging stages (`$9825` = 0 is the disassembly's flag; unverified).
- Rescue and the double fighter (`$9827`).
- Name entry after a top-five score: games stop at game over, so it never matters yet.
