"""Build step 1: prove the bridge round-trips and that input reaches Galaga.

The driver is shared by the real MAME path and the mock path, so a green mock
run exercises the same Python that will face the emulator; only the far end of
the socket differs.

Definition of done:
  1. bridge.lua connects; its hello reports every input bound and the RAM blocks
     memory_map.py expects.
  2. State packets arrive every frame, each with 5,120 bytes of RAM.
  3. RAM changes: emulation is running.
  4. After the self-test, Coin credits the machine and Start begins a game.
  5. Right raises the fighter's x and left lowers it.
  6. Tapping the button fires: the shot counter rises.

An effect is judged on the extreme reached within the segment, not its last
value, as in Enduro.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from ..game import memory_map as mm
from ..game import objects as ob
from ..game.tracker import BOOT_SETTLE
from . import protocol
from .bridge import BridgeServer
from .protocol import Hello, Move, Pulse, State


class Effect(StrEnum):
    RISES = "rises"
    FALLS = "falls"
    NONE = "-"


@dataclass(frozen=True, slots=True)
class Watch:
    name: str
    read: Callable[[bytes], int]


FIGHTER_X = Watch("fighter x", lambda ram: ob.read_obj(ram, ob.FIGHTER_SLOT).x)
SHOTS = Watch("shots fired", lambda ram: mm.word(ram, mm.SHOTS))
CREDITS = Watch("credits", lambda ram: mm.read(ram, mm.CREDITS))
GAME_STATE = Watch("game state", lambda ram: mm.read(ram, mm.GAME_STATE))


@dataclass(frozen=True, slots=True)
class Segment:
    name: str
    frames: int
    move: Move = Move.NONE
    pulse: Pulse | None = None
    #: Tap the button: down for this many frames, up for as many. 0 = no fire.
    tap: int = 0
    watch: Watch | None = None
    effect: Effect = Effect.NONE
    #: Frames to wait first for the game state to reach this value (boot, intro).
    wait_for_state: int | None = None
    wait_for_fighter: bool = False


#: Galaga's self-test takes ~865 frames, and the fighter is controllable ~570
#: frames after Start (stage 1 begins at ~250, the fighter is armed at ~570), so
#: the waits are generous. Fire taps 4 down, 4 up.
SCRIPT: tuple[Segment, ...] = (
    Segment("self-test", 1500, wait_for_state=1),
    Segment("coin", 60, pulse=Pulse.COIN, watch=CREDITS, effect=Effect.RISES),
    Segment("start", 60, pulse=Pulse.START, watch=GAME_STATE, effect=Effect.RISES),
    Segment("intro", 1200, wait_for_fighter=True),
    Segment("right", 60, move=Move.RIGHT, watch=FIGHTER_X, effect=Effect.RISES),
    Segment("left", 60, move=Move.LEFT, watch=FIGHTER_X, effect=Effect.FALLS),
    Segment("fire", 60, tap=4, watch=SHOTS, effect=Effect.RISES),
)


@dataclass(slots=True)
class SegmentResult:
    segment: Segment
    start: int = 0
    end: int = 0
    low: int = 0
    high: int = 0
    frames: int = 0

    @property
    def passed(self) -> bool | None:
        """None when the segment has no expectation; False if it never ran."""
        if self.segment.effect is Effect.NONE:
            return None
        if self.frames == 0:
            return False
        if self.segment.effect is Effect.RISES:
            return self.high > self.start
        return self.low < self.start


@dataclass(slots=True)
class HandshakeReport:
    hello: Hello | None = None
    exchanges: int = 0
    first_frame: int = 0
    last_frame: int = 0
    first_emu_frame: int = -1
    last_emu_frame: int = -1
    changed_bytes: int = 0
    _changed: set[int] = field(default_factory=set)
    _attract_run: int = 0
    segments: list[SegmentResult] = field(default_factory=list)
    booted_frame: int | None = None
    game_frame: int | None = None
    stage_frame: int | None = None
    fighter_frame: int | None = None
    lua_logs: list[str] = field(default_factory=list)
    error: str | None = None

    @property
    def frames_advanced(self) -> int:
        return self.last_frame - self.first_frame

    @property
    def emu_frames_advanced(self) -> int:
        return self.last_emu_frame - self.first_emu_frame

    def bridge_problems(self) -> list[str]:
        problems: list[str] = []
        if self.error:
            problems.append(self.error)
        if self.hello is None:
            problems.append("no hello packet: bridge.lua never identified itself")
        else:
            if self.hello.protocol != protocol.PROTOCOL_VERSION:
                problems.append(
                    f"protocol mismatch: Lua speaks v{self.hello.protocol}, "
                    f"Python speaks v{protocol.PROTOCOL_VERSION}")
            if not self.hello.regions_match:
                problems.append(f"RAM blocks are {self.hello.regions}, expected {list(mm.REGIONS)}")
        if self.exchanges == 0:
            problems.append("no state packets received")
        elif self.frames_advanced != self.exchanges - 1:
            problems.append(
                f"{self.exchanges} exchanges covered {self.frames_advanced + 1} frames: "
                "the exchange is not once per frame")
        if self.exchanges > 1 and not self.changed_bytes:
            problems.append("no RAM byte ever changed: emulation is not running")
        return problems

    def game_problems(self) -> list[str]:
        problems: list[str] = []
        if self.hello is not None and self.hello.missing_inputs:
            problems.append("unbound inputs: " + ", ".join(sorted(self.hello.missing_inputs)))
        if self.booted_frame is None:
            problems.append("the self-test never finished (game state never read 1)")
        if self.game_frame is None:
            problems.append("Coin then Start never began a game (game state never read 3)")
        if self.stage_frame is None:
            problems.append("stage 1 never began")
        if self.fighter_frame is None:
            problems.append("the fighter never became controllable")
        for r in self.segments:
            if r.passed is False:
                problems.append(
                    f"{r.segment.name}: {r.segment.watch.name} should "
                    f"{r.segment.effect.value.rstrip('s')} but went "
                    f"{r.start} -> [{r.low}..{r.high}] -> {r.end}")
        return problems

    def verdict(self) -> tuple[bool, list[str]]:
        problems = self.bridge_problems() + self.game_problems()
        return (not problems, problems)


def run_scripted_session(server: BridgeServer, script: tuple[Segment, ...] = SCRIPT, *,
                         step_timeout: float = 30.0) -> HandshakeReport:
    """Play ``script`` one segment at a time, recording what each one did."""
    report = HandshakeReport()
    try:
        report.hello = server.wait_for_hello(timeout=step_timeout)
    except Exception as exc:  # surfaced in the report, not raised
        report.error = f"{type(exc).__name__}: {exc}"
        return report

    prev: bytes | None = None
    try:
        for seg in script:
            result = SegmentResult(seg)
            report.segments.append(result)
            for i in range(seg.frames):
                state = server.recv_state(timeout=step_timeout)
                prev = _record(report, state, prev)
                if seg.watch is not None:
                    value = seg.watch.read(state.ram)
                    if i == 0:
                        result.start = result.low = result.high = value
                    result.end = value
                    result.low = min(result.low, value)
                    result.high = max(result.high, value)
                    result.frames += 1
                fire = (i // seg.tap) % 2 == 0 if seg.tap else False
                if i == 0:
                    packet = protocol.action(seg.move, fire, pulse=seg.pulse)
                elif seg.tap and i % seg.tap == 0:
                    packet = protocol.action(fire=fire)
                else:
                    packet = protocol.action()
                server.send(packet)
                if seg.wait_for_state is not None and report.booted_frame is not None:
                    break
                if seg.wait_for_fighter and report.fighter_frame is not None:
                    break
    except Exception as exc:
        report.error = f"{type(exc).__name__}: {exc} (after {report.exchanges} exchanges)"

    try:
        server.send(protocol.quit_())
    except Exception:
        pass  # MAME may already be gone; not a failure of the handshake

    report.lua_logs = [f"[{log.level}] {log.msg}" for log in server.drain_logs()]
    report.changed_bytes = len(report._changed)
    return report


def _record(report: HandshakeReport, state: State, prev: bytes | None) -> bytes:
    if report.exchanges == 0:
        report.first_frame = state.frame
        report.first_emu_frame = state.emu_frame
    report.last_frame = state.frame
    report.last_emu_frame = state.emu_frame
    report.exchanges += 1
    if prev is not None and len(report._changed) < mm.RAM_SIZE:
        report._changed.update(i for i, (a, b) in enumerate(zip(prev, state.ram)) if a != b)
    game_state = mm.read(state.ram, mm.GAME_STATE)
    if report.booted_frame is None:
        report._attract_run = report._attract_run + 1 if game_state == 1 else 0
        if report._attract_run >= BOOT_SETTLE:
            report.booted_frame = state.frame
    if report.booted_frame is not None:
        if report.game_frame is None and game_state == 3:
            report.game_frame = state.frame
        if (report.game_frame is not None and report.stage_frame is None
                and state.frame - report.game_frame > 2 and mm.read(state.ram, mm.STAGE) == 1):
            report.stage_frame = state.frame
        if (report.stage_frame is not None and report.fighter_frame is None
                and ob.read_field(state.ram).fighter_alive):
            report.fighter_frame = state.frame
    return state.ram


def format_report(report: HandshakeReport) -> str:
    """Human-readable summary, printed by the CLI."""
    lines: list[str] = []
    hello = report.hello
    if hello is not None:
        lines.append(f"MAME         {hello.mame_version}   system={hello.game}")
        lines.append(f"protocol     v{hello.protocol} (Python v{protocol.PROTOCOL_VERSION})")
        lines.append(f"mechanism    {hello.mechanism}")
        if hello.api:
            lines.append("Lua API      " + ", ".join(f"{k}={v}" for k, v in sorted(hello.api.items())))
        for name, bound in sorted(hello.inputs.items()):
            lines.append(f"input        {name:<6} {bound or 'UNBOUND'}")
        lines.append("")

    lines.append(
        f"exchanges    {report.exchanges}    frames {report.first_frame} -> "
        f"{report.last_frame} ({report.frames_advanced} advanced)")
    if report.first_emu_frame >= 0:
        lost = report.emu_frames_advanced - report.frames_advanced
        lines.append(
            f"emulated     {report.emu_frames_advanced} frames advanced"
            + (f" ({lost} went by between exchanges)" if lost else " (lockstep)"))
    lines.append(f"RAM          {report.changed_bytes} of {mm.RAM_SIZE} bytes changed at least once")
    for label, f in (("self-test", report.booted_frame), ("game", report.game_frame),
                     ("stage 1", report.stage_frame), ("fighter", report.fighter_frame)):
        if f is not None:
            lines.append(f"{label:<12} at frame {f}")
    lines.append("")

    if report.segments:
        lines.append(f"{'segment':<10} {'frames':>6}  {'watching':<12} {'start':>5} "
                     f"{'low':>5} {'high':>5} {'end':>5}  expect   result")
        lines.append("-" * 78)
        for r in report.segments:
            seg = r.segment
            if seg.watch is None:
                lines.append(f"{seg.name:<10}")
                continue
            result = {True: "ok", False: "FAIL", None: ""}[r.passed]
            lines.append(
                f"{seg.name:<10} {r.frames:>6}  {seg.watch.name:<12} "
                f"{r.start:>5} {r.low:>5} {r.high:>5} {r.end:>5}  "
                f"{seg.effect.value:<8} {result}")
        lines.append("")

    if report.lua_logs:
        lines.append("Lua reported:")
        lines.extend(f"  {entry}" for entry in report.lua_logs)
        lines.append("")

    passed, problems = report.verdict()
    lines.append("PASS: bridge round-trips and input reaches Galaga" if passed else "FAIL")
    lines.extend(f"  - {p}" for p in problems)
    return "\n".join(lines)
