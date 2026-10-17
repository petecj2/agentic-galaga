"""The tracker and decoders against a real recorded game (spike s2), and a few
hand-built frames for what the recording doesn't show."""

from __future__ import annotations

import lzma
from pathlib import Path

import pytest

from agentic_galaga.game import memory_map as mm
from agentic_galaga.game import objects as ob
from agentic_galaga.game.tracker import BOOT_SETTLE, Event, GameTracker, Mode

FIXTURE = Path(__file__).parent / "fixtures" / "s2_game.bin.xz"
#: The fixture starts at frame 841 of the spike run.
FIRST = 841


@pytest.fixture(scope="module")
def frames() -> list[bytes]:
    data = lzma.open(FIXTURE).read()
    return [data[i:i + mm.RAM_SIZE] for i in range(0, len(data), mm.RAM_SIZE)]


@pytest.fixture(scope="module")
def tracked(frames) -> GameTracker:
    t = GameTracker()
    for i, ram in enumerate(frames):
        t.update(FIRST + i, ram)
    return t


def test_regions_and_offsets():
    assert mm.RAM_SIZE == 5120
    assert mm.offset(0x8000) == 0 and mm.offset(0x8800) == 0x800
    assert mm.offset(0x9000) == 0xC00 and mm.offset(0x9BFF) == 5119
    with pytest.raises(KeyError):
        mm.offset(0x8C00)


def test_the_recorded_game_has_no_anomalies(tracked):
    assert tracked.anomalies == []


def test_the_recorded_game_events(tracked):
    """Coin at 1000, Start at 1100; three ships lost on stage 1 for 970 points."""
    kinds = [e.value for _, e, _ in tracked.events]
    assert kinds == ["game_start", "stage_start", "hit", "ship_lost", "hit", "ship_lost",
                     "hit", "ship_lost", "game_over"]
    frames = {e.value: f for f, e, _ in reversed(tracked.events)}
    assert frames["game_start"] == 1104 and frames["stage_start"] == 1342
    s = tracked.stages[0]
    assert (s.stage, s.score, s.hits, s.shots, s.ships_lost) == (1, 970, 8, 45, 3)
    assert tracked.mode is Mode.GAME_OVER


def test_score_and_high_score_decode(frames):
    last = frames[-1]
    assert mm.score(last) == 970
    assert mm.high_score(last) == 20_000


def test_fighter_moves_and_shots_fly(frames):
    """Right was held from 1800 to 2000 and left to 2400, firing every 16 frames."""
    at = lambda f: ob.read_field(frames[f - FIRST])
    assert at(1790).fighter_x == ob.X_START
    assert at(1900).fighter_x > at(1790).fighter_x
    assert at(2200).fighter_x < at(1900).fighter_x
    assert at(1790).free_shots == 2 and at(1810).free_shots == 1
    assert at(1790).fighter_alive and not at(2560).fighter_alive


def test_spent_shots_are_free(frames):
    """A spent shot keeps state 6 with x zeroed; it must not count as in flight."""
    f = next(ob.read_field(r) for r in frames[2400 - FIRST:] if
             all(ob.read_obj(r, s).state == ob.LIVE_MISSILE and ob.read_obj(r, s).x == 0
                 for s in ob.SHOT_SLOTS))
    assert f.free_shots == 2


def test_boot_needs_a_settled_attract_mode():
    """The self-test passes through small values; one stray 1 is not a boot."""
    ram = bytearray(mm.RAM_SIZE)
    t = GameTracker()
    ram[mm.offset(mm.GAME_STATE.addr)] = 1
    t.update(0, bytes(ram))
    ram[mm.offset(mm.GAME_STATE.addr)] = 2
    t.update(1, bytes(ram))
    assert t.mode is Mode.BOOT
    ram[mm.offset(mm.GAME_STATE.addr)] = 1
    for f in range(2, 2 + BOOT_SETTLE):
        t.update(f, bytes(ram))
    assert t.mode is Mode.ATTRACT and t.anomalies == []


def test_extra_ship_and_cabinet_events():
    ram = bytearray(mm.RAM_SIZE)
    t = GameTracker()
    put = lambda a, v: ram.__setitem__(mm.offset(a), v)
    put(mm.GAME_STATE.addr, 1)
    for f in range(BOOT_SETTLE):
        t.update(f, bytes(ram))
    put(mm.GAME_STATE.addr, 2)
    t.update(100, bytes(ram))
    put(mm.GAME_STATE.addr, 3)
    t.update(101, bytes(ram))
    put(mm.SHIPS.addr, 2)
    for f in (102, 103, 104):
        t.update(f, bytes(ram))
    put(mm.STAGE.addr, 1)
    t.update(105, bytes(ram))
    for i, d in enumerate([0, 1, 0, 0, 2, 0]):     # 20,010
        put(mm.SCORE_TILES.addr + i, d)
    put(mm.SHIPS.addr, 3)
    events = t.update(106, bytes(ram))
    assert Event.EXTRA_SHIP in events and Event.BEAT_CABINET in events
    assert t.anomalies == []
