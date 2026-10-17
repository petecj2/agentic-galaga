"""Play whole games: start MAME, coin up, press Start, hand the stick to an agent.

One MAME process per game, so each starts from power-on, and in lockstep a game
is a pure function of its seed and its agent.

The seed varies the game through when things happen: a seeded wait after the
self-test before the coin, a seeded wait before Start, and a seeded opening move
that overrides the agent's for the first frames the fighter is controllable.
Galaga's random number generator runs every frame, so those offsets change
which attacks come when (spike/RESULTS.md measures how much).
"""

from __future__ import annotations

import random
import time
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any

from . import agents
from .agents.base import Control
from .config import BridgeConfig
from .game import memory_map as mm
from .game.tracker import CABINET_HIGH_SCORE, Event, GameTracker, Mode
from .mame import protocol
from .mame.bridge import BridgeServer
from .mame.launcher import MameProcess
from .mame.protocol import Move, Pulse
from .recording import Recorder

#: Frames to keep running after game over, so the record shows it settle.
AFTER_GAME_OVER = 60

#: The perturbation's ranges.
COIN_DELAY = (0, 120)        # frames after the self-test ends
START_DELAY = (10, 70)       # frames after the credit registers
OPENING_FRAMES = (0, 30)     # frames of seeded move once the fighter is live

#: Matches bridge.lua's PULSE_FRAMES.
PULSE = 6


@dataclass(slots=True)
class Perturbation:
    coin_delay: int
    start_delay: int
    opening_move: Move
    opening_frames: int

    @classmethod
    def from_seed(cls, seed: int) -> "Perturbation":
        rng = random.Random(seed)
        return cls(
            coin_delay=rng.randrange(*COIN_DELAY),
            start_delay=rng.randrange(*START_DELAY),
            opening_frames=rng.randrange(*OPENING_FRAMES),
            opening_move=rng.choice([Move.LEFT, Move.RIGHT]),
        )


@dataclass(slots=True)
class GameResult:
    agent: str
    seed: int
    perturbation: dict[str, Any]
    params: dict[str, Any] = field(default_factory=dict)
    frames: int = 0
    play_frames: int = 0
    wall_s: float = 0.0
    ended: str = "unknown"          # game_over | max_frames | error
    error: str | None = None
    score: int = 0
    stage_reached: int = 0
    hits: int = 0
    shots: int = 0
    ships_lost: int = 0
    extra_ships: int = 0
    beat_cabinet: bool = False
    stages: list[dict[str, Any]] = field(default_factory=list)
    event_counts: dict[str, int] = field(default_factory=dict)
    anomalies: list[str] = field(default_factory=list)

    @property
    def accuracy(self) -> float:
        return self.hits / self.shots if self.shots else 0.0


def play_session(server: BridgeServer, agent: agents.Agent, seed: int, recorder: Recorder,
                 *, max_frames: int, step_timeout: float = 30.0) -> GameResult:
    """Drive one connected bridge through one game. Shared by MAME and tests."""
    pert = Perturbation.from_seed(seed)
    result = GameResult(agent=agent.name, seed=seed, perturbation={
        "coin_delay": pert.coin_delay, "start_delay": pert.start_delay,
        "opening_move": pert.opening_move.value, "opening_frames": pert.opening_frames})
    tracker = GameTracker()
    agent.reset(seed)
    t0 = time.monotonic()
    booted_at: int | None = None
    credited_at: int | None = None
    coined = started = False
    live_frames = 0
    over_at: int | None = None
    held: Control | None = None
    try:
        server.wait_for_hello(timeout=step_timeout)
        for i in range(max_frames):
            state = server.recv_state(timeout=step_timeout)
            n_events = len(tracker.events)
            tracker.update(state.frame, state.ram)
            recorder.events(tracker.events[n_events:])
            view = tracker.view
            assert view is not None

            control: Control | None = None
            pulse: Pulse | None = None
            if view.mode is Mode.ATTRACT:
                booted_at = i if booted_at is None else booted_at
                if not coined and i >= booted_at + pert.coin_delay:
                    pulse, coined = Pulse.COIN, True
            elif view.mode is Mode.CREDITED:
                credited_at = i if credited_at is None else credited_at
                if not started and i >= credited_at + pert.start_delay:
                    pulse, started = Pulse.START, True
            elif view.mode is Mode.PLAYING:
                result.play_frames += 1
                control = agent.act(view)
                if view.field.fighter_alive and live_frames < pert.opening_frames:
                    control = Control(pert.opening_move, control.fire)
                live_frames += view.field.fighter_alive
            elif view.mode is Mode.GAME_OVER:
                control = Control()
                over_at = i if over_at is None else over_at

            recorder.frame(state.ram, control)
            result.frames = i + 1
            if over_at is not None and i - over_at >= AFTER_GAME_OVER:
                result.ended = "game_over"
                break
            if control != held or pulse:
                c = control or Control()
                server.send(protocol.action(c.move, c.fire, pulse=pulse))
                held = control
            else:
                server.send(protocol.action())
        else:
            result.ended = "max_frames"
    except Exception as exc:
        result.ended = "error"
        result.error = f"{type(exc).__name__}: {exc}"
    try:
        server.send(protocol.quit_())
    except Exception:
        pass

    result.wall_s = round(time.monotonic() - t0, 2)
    _summarise(result, tracker)
    return result


def _summarise(result: GameResult, tracker: GameTracker) -> None:
    view = tracker.view
    if view is not None and tracker.played:
        result.score = view.score
        result.stage_reached = view.stage
        result.hits = mm.word(view.ram, mm.HITS)
        result.shots = mm.word(view.ram, mm.SHOTS)
    result.beat_cabinet = result.score > CABINET_HIGH_SCORE
    result.stages = [asdict(s) for s in tracker.stages]
    counts: dict[str, int] = {}
    for _, e, _ in tracker.events:
        counts[e.value] = counts.get(e.value, 0) + 1
    result.event_counts = counts
    result.ships_lost = counts.get(Event.SHIP_LOST.value, 0)
    result.extra_ships = counts.get(Event.EXTRA_SHIP.value, 0)
    result.anomalies = tracker.anomalies


def play_game(cfg: BridgeConfig, agent_name: str, seed: int, game_dir: Path, *,
              max_frames: int, record_ram: bool = False,
              params: dict[str, Any] | None = None) -> GameResult:
    """One game in its own MAME process."""
    agent = agents.make(agent_name, **(params or {}))
    recorder = Recorder(game_dir, ram=record_ram)
    with BridgeServer(cfg.host, 0) as server:
        with MameProcess(replace(cfg, port=server.port), game_dir) as mame:
            try:
                server.accept(timeout=cfg.connect_timeout)
            except Exception as exc:
                result = GameResult(agent=agent_name, seed=seed, perturbation={}, ended="error",
                                    error=f"bridge never connected: {exc}\n{mame.tail_log()}")
                recorder.close(asdict(result))
                return result
            result = play_session(server, agent, seed, recorder,
                                  max_frames=max_frames, step_timeout=cfg.step_timeout)
            result.params = params or {}
    recorder.close(asdict(result))
    return result


def format_result(r: GameResult) -> str:
    lines = [f"{r.agent} seed={r.seed}: {r.ended} after {r.frames} frames ({r.wall_s}s); "
             f"score {r.score:,}, stage {r.stage_reached}, "
             f"hits {r.hits}/{r.shots} shots ({r.accuracy:.0%})"]
    if r.beat_cabinet:
        lines.append(f"  BEAT THE CABINET: {r.score:,} > {CABINET_HIGH_SCORE:,}")
    if r.error:
        lines.append(f"  error: {r.error}")
    for s in r.stages:
        lines.append(f"  stage {s['stage']}: {s['score']:,} points, {s['hits']} hits / "
                     f"{s['shots']} shots, {s['ships_lost']} ships lost")
    lines.append(f"  anomalies: {len(r.anomalies)}" + "".join(f"\n    ! {a}" for a in r.anomalies[:5]))
    return "\n".join(lines)
