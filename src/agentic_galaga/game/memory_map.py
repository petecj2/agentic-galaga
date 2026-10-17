"""Galaga's RAM, and how sure we are of each address.

The three Z80s share one data space. A state packet carries four blocks of it,
5,120 bytes, concatenated in this order:

    $8000-$87FF  tile RAM ($8000) and colour RAM ($8400): the score lives here
    $8800-$8BFF  RAM0: object states, attack-wave tables, sprite codes
    $9000-$93FF  RAM1: tasks, stacks, game globals, sprite positions
    $9800-$9BFF  RAM2: player state, machine config, sound, sprite control

Names and meanings come from Glenn Neidermeier's commented disassembly of the
rev. B ROMs (github.com/neiderm/arcade, galag/galagao_ASxxx/rom0/mrw.s and
structs.inc). That is a head start, not a result: an address is VERIFIED only
once a spike run showed it behaving as described (spike/RESULTS.md).
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

#: (base, size) of each block, in packet order.
REGIONS: tuple[tuple[int, int], ...] = (
    (0x8000, 0x800),
    (0x8800, 0x400),
    (0x9000, 0x400),
    (0x9800, 0x400),
)
RAM_SIZE = sum(size for _, size in REGIONS)


class Status(StrEnum):
    VERIFIED = "verified"    # behaviour checked in the emulator
    CANDIDATE = "candidate"  # named by the disassembly; not yet checked


@dataclass(frozen=True, slots=True)
class Address:
    addr: int
    name: str
    meaning: str
    status: Status
    source: str


def offset(addr: int) -> int:
    """Index of ``addr`` in a state packet's RAM blob."""
    base_offset = 0
    for base, size in REGIONS:
        if base <= addr < base + size:
            return base_offset + addr - base
        base_offset += size
    raise KeyError(f"${addr:04X} is not in any block the bridge sends")


def read(ram: bytes, address: Address | int) -> int:
    addr = address.addr if isinstance(address, Address) else address
    return ram[offset(addr)]


GAME_STATE = Address(0x9201, "game_state",
                     "1 attract, 2 credited (ready to play), 3 playing; 0 briefly after the "
                     "boot self-test, garbage during it",
                     Status.VERIFIED, "disassembly b8_9201_game_state, spike s2")
CREDITS = Address(0x99B8, "credits", "credits in the machine; a coin adds one, Start takes one",
                  Status.VERIFIED, "disassembly b8_99B8_credit_cnt, spike s2")
SHIPS = Address(0x9820, "ships",
                "reserve ships, not counting the one in play: 2 at the start of a 3-ship game, "
                "$FF once the last ship is lost",
                Status.VERIFIED, "disassembly plyr_actv._b_nships, spike s2")
STAGE = Address(0x9821, "stage", "stage counter, 1-based; 0 until the first stage's intro ends",
                Status.VERIFIED, "disassembly plyr_actv._b_stgctr, spike s2")
NOT_CHALLENGE = Address(0x9825, "not_challenge", "0 on a challenging stage, else 1",
                        Status.CANDIDATE, "disassembly plyr_actv._b_not_chllg_stg")
TWO_SHIP = Address(0x9827, "two_ship", "1 while the player flies a rescued double fighter",
                   Status.CANDIDATE, "disassembly plyr_actv._b_2ship")
ATTACK_ENABLE = Address(0x9842, "attack_enable", "0 while the player's ship is respawning",
                        Status.VERIFIED, "disassembly plyr_actv._b_atk_wv_enbl, spike s2")
ENEMIES_LEFT = Address(0x9843, "enemies_left", "active enemies this stage",
                       Status.CANDIDATE, "disassembly plyr_actv._b_enmy_ct_actv")
HITS = Address(0x9844, "hits", "enemies hit this game, 16-bit little-endian",
               Status.VERIFIED, "disassembly plyr_actv._w_hit_ct, spike s2")
SHOTS = Address(0x9846, "shots", "shots fired this game, 16-bit little-endian",
                Status.VERIFIED, "disassembly plyr_actv._w_shot_ct, spike s2")
SHIP_HIT = Address(0x99BF, "ship_hit", "1 from the frame the fighter is hit until it respawns",
                   Status.VERIFIED, "disassembly b8_ship_collsn_detectd_status, spike s2")
TWO_PLAYER = Address(0x99B3, "two_player", "0 for a one-player game",
                     Status.VERIFIED, "disassembly b8_99B3_two_plyr_game, spike s2")

#: Score: six tiles, most significant at $83FD, units at $83F8 (always 0).
#: Tile codes 0-9 are digits; $24 is a blank.
SCORE_TILES = Address(0x83F8, "score_tiles", "player 1 score, units digit; up to $83FD",
                      Status.VERIFIED, "disassembly game_ctrl.s, spike s2 (970 after 8 hits)")
HIGH_SCORE_TILES = Address(0x83ED, "high_score_tiles", "high score, units digit; up to $83F2",
                           Status.VERIFIED, "disassembly gg1-4.s, spike s2 (20000)")
BLANK_TILE = 0x24

#: The object tables, indexed by an even slot number L:
#:   $8800+L  object state      $8B00+L  sprite code
#:   $9300+L  x                 $9301+L  y bits 0-7
#:   $9B01+L  bit 0: y bit 8
OBJ_STATE = 0x8800
SPRITE_CODE = 0x8B00
SPRITE_POSN = 0x9300
SPRITE_CTRL = 0x9B00

ALL = (GAME_STATE, CREDITS, SHIPS, STAGE, NOT_CHALLENGE, TWO_SHIP, ATTACK_ENABLE,
       ENEMIES_LEFT, HITS, SHOTS, SHIP_HIT, TWO_PLAYER, SCORE_TILES, HIGH_SCORE_TILES)


def word(ram: bytes, address: Address) -> int:
    return read(ram, address.addr) | (read(ram, address.addr + 1) << 8)


def digits(ram: bytes, units_addr: int, n: int = 6) -> int:
    """A score drawn as tiles, units first in memory. Blanks read as 0."""
    value = 0
    for addr in range(units_addr + n - 1, units_addr - 1, -1):
        tile = read(ram, addr)
        value = value * 10 + (tile if tile < 10 else 0)
    return value


def score(ram: bytes) -> int:
    return digits(ram, SCORE_TILES.addr)


def high_score(ram: bytes) -> int:
    return digits(ram, HIGH_SCORE_TILES.addr)


def ships(ram: bytes) -> int:
    """Reserve ships, with the $FF of a lost last ship read as -1."""
    v = read(ram, SHIPS)
    return v - 256 if v > 127 else v


def name_of(addr: int) -> str:
    for a in ALL:
        if a.addr == addr:
            return f"${addr:04X} {a.name}"
    return f"${addr:04X}"
