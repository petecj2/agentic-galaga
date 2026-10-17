"""The blind rungs: no knowledge of the playfield, only of the controls."""

from __future__ import annotations

import random

from ..game.tracker import GameView
from ..mame.protocol import Move
from .base import Control, Trigger


class Idle:
    """Presses nothing. Does the harness end a game cleanly?"""

    name = "idle"

    def reset(self, seed: int) -> None:
        pass

    def act(self, view: GameView) -> Control:
        return Control()


class Turret:
    """Sits where it starts and fires as fast as the button allows."""

    name = "turret"

    def __init__(self) -> None:
        self._trigger = Trigger()

    def reset(self, seed: int) -> None:
        self._trigger.reset()

    def act(self, view: GameView) -> Control:
        return Control(fire=self._trigger(True))


class Sweeper:
    """Sweeps the fighter wall to wall, firing all the time: the arcade beginner."""

    name = "sweeper"

    def __init__(self, margin: int = 24) -> None:
        self.margin = margin
        self._trigger = Trigger()
        self._move = Move.RIGHT

    def reset(self, seed: int) -> None:
        self._trigger.reset()
        self._move = Move.RIGHT

    def act(self, view: GameView) -> Control:
        x = view.field.fighter_x
        if x and x >= 225 - self.margin:
            self._move = Move.LEFT
        elif x and x <= 17 + self.margin:
            self._move = Move.RIGHT
        return Control(self._move, self._trigger(True))


class RandomControls:
    """A random move held for ``hold`` frames (none 2 : left 1 : right 1), and the
    button tapped half the time. Seeded."""

    name = "random"

    def __init__(self, hold: int = 15) -> None:
        self.hold = hold
        self._rng = random.Random(0)
        self._trigger = Trigger()
        self._current = (Move.NONE, False)
        self._left = 0

    def reset(self, seed: int) -> None:
        self._rng = random.Random(seed)
        self._trigger.reset()
        self._left = 0

    def act(self, view: GameView) -> Control:
        if self._left == 0:
            move = self._rng.choices([Move.NONE, Move.LEFT, Move.RIGHT], [2, 1, 1])[0]
            self._current = (move, self._rng.random() < 0.5)
            self._left = self.hold
        self._left -= 1
        move, fire = self._current
        return Control(move, self._trigger(fire))
