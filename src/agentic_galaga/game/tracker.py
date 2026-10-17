"""The game state machine: what is happening, decoded from RAM.

Rules read off spike s2 (spike/RESULTS.md), not assumed:

* After power-on the board runs a RAM/ROM self-test that scribbles over all of
  RAM until about frame 865; ``$9201`` is meaningless until it reads 1. The
  test passes through other small values (2 among them), so the tracker waits
  for BOOT_SETTLE consecutive frames of 1 before trusting it.
* ``$9201`` is 1 in attract mode, 2 once a coin is in, 3 from the Start press
  until game over, then 1 again (about 640 frames after the last ship is lost).
* Reserve ships (``$9820``) start at 2 in a three-ship game and fall by one
  about 100 frames after each loss; losing the last ship makes it $FF.
* ``$99BF`` goes to 1 on the frame the fighter is hit and back to 0 when the
  next one is ready. A ship can also be lost to the tractor beam; that drops a
  reserve ship without a hit.
* The stage counter goes 0 -> 1 when stage 1's intro ends.
* The player record (ships, stage, hits, shots) is written on the frame
  *after* ``$9201`` goes to 3; until then it holds the attract demo's values.

The tracker also records **anomalies**: transitions the model above says
cannot happen. A whole game with none is the evidence the model is right.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

from . import memory_map as mm
from .objects import Field, read_field

#: The high score a freshly powered-on cabinet shows. Beating it is the
#: project's threshold, as the badge was Enduro's.
CABINET_HIGH_SCORE = 20_000

#: Consecutive frames of attract mode that end the self-test.
BOOT_SETTLE = 30


class Mode(StrEnum):
    BOOT = "boot"            # self-test; RAM is garbage
    ATTRACT = "attract"
    CREDITED = "credited"    # coin in, Start not yet pressed
    PLAYING = "playing"
    GAME_OVER = "game_over"


class Event(StrEnum):
    GAME_START = "game_start"
    STAGE_START = "stage_start"
    HIT = "hit"                  # the fighter was hit
    SHIP_LOST = "ship_lost"      # a reserve ship was used up (hit or captured)
    EXTRA_SHIP = "extra_ship"
    BEAT_CABINET = "beat_cabinet"  # score passed CABINET_HIGH_SCORE
    GAME_OVER = "game_over"


@dataclass(frozen=True, slots=True)
class GameView:
    """One frame, decoded. What agents see."""

    frame: int
    mode: Mode
    stage: int
    score: int
    ships: int           # reserve ships; -1 once the last is lost
    field: Field
    ram: bytes

    @property
    def challenge(self) -> bool:
        return mm.read(self.ram, mm.NOT_CHALLENGE) == 0


@dataclass(slots=True)
class StageRecord:
    stage: int
    start_frame: int
    score_start: int
    hits_start: int
    shots_start: int
    end_frame: int | None = None
    score: int = 0          # points scored in the stage
    hits: int = 0
    shots: int = 0
    ships_lost: int = 0


@dataclass(slots=True)
class GameTracker:
    """Feed it every frame's RAM; it keeps the mode and emits events."""

    played: bool = False
    view: GameView | None = None
    stages: list[StageRecord] = field(default_factory=list)
    events: list[tuple[int, Event, dict]] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)
    hit_frames: list[int] = field(default_factory=list)
    _booted: bool = False
    _attract_run: int = 0
    _start_frame: int | None = None

    #: Frames after Start before the player record can be trusted.
    SETTLE = 2

    def update(self, frame: int, ram: bytes) -> list[Event]:
        prev = self.view
        view = self._decode(frame, ram)
        self.view = view
        if prev is None:
            return []
        return self._transitions(prev, view)

    @property
    def mode(self) -> Mode:
        return self.view.mode if self.view else Mode.BOOT

    @property
    def stage(self) -> StageRecord | None:
        return self.stages[-1] if self.stages else None

    # -- decoding -----------------------------------------------------------

    def _decode(self, frame: int, ram: bytes) -> GameView:
        state = mm.read(ram, mm.GAME_STATE)
        if not self._booted:
            self._attract_run = self._attract_run + 1 if state == 1 else 0
            self._booted = self._attract_run >= BOOT_SETTLE
        if not self._booted:
            mode = Mode.BOOT
        elif state == 3:
            mode = Mode.GAME_OVER if self.played and mm.ships(ram) < 0 else Mode.PLAYING
        elif state == 2:
            mode = Mode.CREDITED
        elif state == 1:
            mode = Mode.GAME_OVER if self.played else Mode.ATTRACT
        else:
            mode = self.mode
            self.anomalies.append(f"f{frame}: unknown game state {state}")
        if mode is Mode.PLAYING:
            self.played = True
        return GameView(frame=frame, mode=mode, stage=mm.read(ram, mm.STAGE),
                        score=mm.score(ram), ships=mm.ships(ram),
                        field=read_field(ram), ram=ram)

    # -- transitions ----------------------------------------------------------

    def _emit(self, frame: int, event: Event, **data) -> Event:
        self.events.append((frame, event, data))
        return event

    def _odd(self, frame: int, msg: str) -> None:
        self.anomalies.append(f"f{frame}: {msg}")

    def _transitions(self, a: GameView, b: GameView) -> list[Event]:
        out: list[Event] = []
        f = b.frame
        if a.mode is not b.mode:
            legal = {
                (Mode.BOOT, Mode.ATTRACT),
                (Mode.ATTRACT, Mode.CREDITED),
                (Mode.CREDITED, Mode.PLAYING),
                (Mode.PLAYING, Mode.GAME_OVER),
            }
            if (a.mode, b.mode) not in legal:
                self._odd(f, f"illegal mode change {a.mode} -> {b.mode}")
            if b.mode is Mode.PLAYING:
                self._start_frame = f
                out.append(self._emit(f, Event.GAME_START))
            if b.mode is Mode.GAME_OVER:
                if b.ships < a.ships and self.stage is not None:
                    self.stage.ships_lost += 1
                    out.append(self._emit(f, Event.SHIP_LOST, ships=b.ships))
                self._close_stage(f, b)
                out.append(self._emit(f, Event.GAME_OVER, score=b.score, stage=b.stage))
            return out
        if b.mode is not Mode.PLAYING:
            return out
        assert self._start_frame is not None
        if f - self._start_frame <= self.SETTLE:
            if f - self._start_frame == self.SETTLE and (b.ships < 0 or b.stage != 0):
                self._odd(f, f"game started with {b.ships} reserve ships on stage {b.stage}")
            return out

        if b.stage != a.stage:
            if b.stage != a.stage + 1:
                self._odd(f, f"stage went {a.stage} -> {b.stage}")
            self._close_stage(f, b)
            self.stages.append(StageRecord(
                stage=b.stage, start_frame=f, score_start=b.score,
                hits_start=mm.word(b.ram, mm.HITS), shots_start=mm.word(b.ram, mm.SHOTS)))
            out.append(self._emit(f, Event.STAGE_START, stage=b.stage, score=b.score))

        if mm.read(b.ram, mm.SHIP_HIT) and not mm.read(a.ram, mm.SHIP_HIT):
            self.hit_frames.append(f)
            out.append(self._emit(f, Event.HIT, x=a.field.fighter_x, stage=b.stage))
        if b.ships < a.ships:
            if b.ships != a.ships - 1:
                self._odd(f, f"ships went {a.ships} -> {b.ships}")
            if self.stage is not None:
                self.stage.ships_lost += 1
            out.append(self._emit(f, Event.SHIP_LOST, ships=b.ships))
        elif b.ships > a.ships:
            out.append(self._emit(f, Event.EXTRA_SHIP, ships=b.ships, score=b.score))

        if b.score < a.score:
            self._odd(f, f"score fell {a.score} -> {b.score}")
        if a.score <= CABINET_HIGH_SCORE < b.score:
            out.append(self._emit(f, Event.BEAT_CABINET, score=b.score))
        return out

    def _close_stage(self, frame: int, view: GameView) -> None:
        s = self.stage
        if s is None or s.end_frame is not None:
            return
        s.end_frame = frame
        s.score = view.score - s.score_start
        s.hits = mm.word(view.ram, mm.HITS) - s.hits_start
        s.shots = mm.word(view.ram, mm.SHOTS) - s.shots_start
