"""The playfield, decoded from the object tables: aliens, the fighter, shots, bombs.

Every object has an even slot number L that indexes four tables (memory_map):
a state at $8800+L, and a sprite code, x and 9-bit y in the sprite registers.

    $00-$5E  48 aliens       $62  the fighter (player 1)      $60  its captured twin
    $64,$66  the two shots   $68-$76  eight bombs

Coordinates are the sprite registers': x runs 17..225 across the fighter's
track, with 122 the start; y grows *down* the screen, and the fighter sits at
y = 297. Measured in spike s2 (spike/RESULTS.md):

* a shot appears 4 frames after the button and climbs 6 px a frame; it is free
  again when it leaves the top (y < 40) or hits something. At most two fly.
* a bomb falls about 2.5 px a frame and drifts up to ~0.6 px a frame sideways.
* the fighter moves 1.5 px a frame (alternately 1 and 2).

Alien states, from the disassembly's dispatch table (gg1-3.s d_23FF_jp_tbl):
$80 inactive, 1 in formation, 2 returning to formation, 3 and 7 flying in
(7 on the first frame of a stage), 4 exploding, 5 showing a score, 9 diving.
Shots and bombs use 6 while live. A spent shot keeps state 6 and has its x
zeroed (the disassembly's rocket manager returns early "if 0 == rocket.x"), so a
missile is live only with a non-zero x; a free bomb reads $80.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum

from . import memory_map as mm

ALIEN_SLOTS = range(0x00, 0x60, 2)
FIGHTER_SLOT = 0x62
CAPTURED_SLOT = 0x60
SHOT_SLOTS = (0x64, 0x66)
BOMB_SLOTS = range(0x68, 0x78, 2)

FIGHTER_Y = 297
X_MIN, X_MAX, X_START = 17, 225, 122

#: The game's own collision box against the fighter, from hitd_det_fghtr: a
#: hit when |dy| < 6 and dx in about -6..+5. Agents add their own margin.
HIT_DX = 6
HIT_DY = 6

INACTIVE = 0x80
LIVE_MISSILE = 0x06


class AlienState(IntEnum):
    FORMATION = 1
    RETURNING = 2
    ARRIVING = 3
    EXPLODING = 4
    SCORE = 5
    SPAWNING = 7
    CAPTURING = 8
    DIVING = 9


@dataclass(frozen=True, slots=True)
class Obj:
    slot: int
    state: int
    x: int
    y: int
    code: int

    @property
    def dangerous(self) -> bool:
        """Can it still hit the fighter? Exploding aliens and score bitmaps can't."""
        return self.state not in (INACTIVE, AlienState.EXPLODING, AlienState.SCORE)


def read_obj(ram: bytes, slot: int) -> Obj:
    y = mm.read(ram, mm.SPRITE_POSN + slot + 1) | ((mm.read(ram, mm.SPRITE_CTRL + slot + 1) & 1) << 8)
    return Obj(slot=slot, state=mm.read(ram, mm.OBJ_STATE + slot),
               x=mm.read(ram, mm.SPRITE_POSN + slot), y=y,
               code=mm.read(ram, mm.SPRITE_CODE + slot))


@dataclass(frozen=True, slots=True)
class Field:
    """Everything on the playfield in one frame."""

    fighter_x: int
    #: The fighter is drawn and can be hit (not exploding, not respawning).
    fighter_alive: bool
    aliens: tuple[Obj, ...]
    shots: tuple[Obj, ...]
    bombs: tuple[Obj, ...]

    @property
    def free_shots(self) -> int:
        return 2 - len(self.shots)

    def in_formation(self) -> tuple[Obj, ...]:
        return tuple(a for a in self.aliens if a.state == AlienState.FORMATION)

    def flying(self) -> tuple[Obj, ...]:
        return tuple(a for a in self.aliens
                     if a.dangerous and a.state != AlienState.FORMATION)


def _live_missile(o: Obj) -> bool:
    return o.state != INACTIVE and o.x != 0


def read_field(ram: bytes) -> Field:
    aliens = tuple(o for o in (read_obj(ram, s) for s in ALIEN_SLOTS) if o.state != INACTIVE)
    shots = tuple(o for o in (read_obj(ram, s) for s in SHOT_SLOTS) if _live_missile(o))
    bombs = tuple(o for o in (read_obj(ram, s) for s in BOMB_SLOTS) if _live_missile(o))
    fighter = read_obj(ram, FIGHTER_SLOT)
    alive = (fighter.x != 0 and mm.read(ram, mm.SHIP_HIT) == 0
             and mm.read(ram, mm.ATTACK_ENABLE) == 1)
    return Field(fighter_x=fighter.x, fighter_alive=alive, aliens=aliens, shots=shots, bombs=bombs)
