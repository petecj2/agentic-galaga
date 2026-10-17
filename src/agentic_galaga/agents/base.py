"""What an agent is: something that turns a GameView into a held move and fire button."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..game.tracker import GameView
from ..mame.protocol import Move

#: Recorder code order. Fixed here rather than taken from the enum, so that 0 is
#: "nothing held" and stays so if the enum is ever reordered.
_MOVES = (Move.NONE, Move.LEFT, Move.RIGHT)


@dataclass(frozen=True, slots=True)
class Control:
    move: Move = Move.NONE
    fire: bool = False

    def code(self) -> int:
        """One byte for the recorder: move * 2 + fire. 0 is nothing held."""
        return _MOVES.index(self.move) * 2 + int(self.fire)

    @classmethod
    def from_code(cls, code: int) -> "Control":
        return cls(_MOVES[code // 2], bool(code % 2))


class Agent(Protocol):
    name: str

    def reset(self, seed: int) -> None:
        """Called once per game, before it starts."""

    def act(self, view: GameView) -> Control:
        """Called every frame of play. The returned control is held for one frame."""


class Trigger:
    """Galaga has no autofire: a shot needs the button to go down. This turns
    "I want to fire" into presses ``down`` frames long with ``up`` frames between,
    the shortest pattern the board was seen to register (spike/RESULTS.md)."""

    def __init__(self, down: int = 2, up: int = 2) -> None:
        self.down, self.up = down, up
        self._t = 0

    def reset(self) -> None:
        self._t = 0

    def __call__(self, want: bool) -> bool:
        if not want and self._t == 0:
            return False
        held = self._t < self.down
        self._t = (self._t + 1) % (self.down + self.up)
        return held
