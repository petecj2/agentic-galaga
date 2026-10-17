"""Policies: the rungs of the ladder (AGENT-LADDER.md)."""

from __future__ import annotations

from .base import Agent, Control
from .dodger import Dodger
from .simple import Idle, RandomControls, Sweeper, Turret

#: name -> (factory, one-line description)
REGISTRY: dict[str, tuple[type[Agent], str]] = {
    "idle": (Idle, "presses nothing: does the harness end a game cleanly?"),
    "turret": (Turret, "never moves, fires as fast as the button allows"),
    "sweeper": (Sweeper, "sweeps wall to wall, firing all the time"),
    "random": (RandomControls, "random move held 15 frames, button tapped half the time"),
    "dodger": (Dodger, "rolls move plans ahead against bombs and divers; aims where aliens will be"),
}


def make(name: str, **params) -> Agent:
    """Build an agent. ``params`` go to its constructor (``--param`` on the CLI)."""
    try:
        cls, _ = REGISTRY[name]
    except KeyError:
        raise ValueError(f"unknown agent {name!r}; known: {', '.join(REGISTRY)}") from None
    return cls(**params)


__all__ = ["Agent", "Control", "REGISTRY", "make"]
