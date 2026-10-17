"""dodger: roll move plans forward against every threat, keep the safe one that aims best.

The Galaga counterpart of Enduro's lookahead driver. Every frame:

* **See** each bomb and each alien out of formation, with a velocity averaged
  over its last ``smooth`` frames in the same slot and state. Positions are
  whole pixels and speeds aren't (a bomb does about -1.5, +2.5 a frame, read as
  -1/+2 then -2/+3), so a one-frame velocity under-predicts and the first
  version stepped in front of bombs it had seen. A jump bigger than MAX_STEP is a
  wrap or a respawn and restarts the history.
* **Plan**: hold left or right for 0-60 frames and then stop. Roll each plan
  ``horizon`` frames ahead at the fighter's measured 1.5 px a frame, moving
  every threat in a straight line, and find the first frame where a threat is
  inside the game's hit box plus a margin. Divers curve, so their margin grows
  with time; bombs fly straight and keep a small one.
* **Choose**: a plan that never collides beats one that does; among those that
  collide, the later collision wins. Among safe plans, the one that ends
  nearest the aim point, then the one that moves least.
* **Aim** where the chosen alien will be when a shot gets there: a shot
  appears 4 frames after the button and climbs 6 px a frame. Divers first
  (they are the threat, and worth double), then the lowest alien in formation.
* **Fire** whenever a shot is free and some alien will be over the fighter
  when the shot arrives.

What it does not know yet: the tractor beam (a boss can capture the fighter
without touching it), and the curved paths divers actually fly.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..game import objects as ob
from ..game.objects import AlienState, Obj
from ..game.tracker import GameView
from ..mame.protocol import Move
from .base import Control, Trigger

FIGHTER_SPEED = 1.5
SHOT_DELAY = 4
SHOT_SPEED = 6
#: A jump bigger than this between frames is a wrap or a respawn, not motion.
MAX_STEP = 16

HOLDS = (0, 4, 8, 14, 22, 32, 45, 60)


@dataclass(frozen=True, slots=True)
class Threat:
    x: float
    y: float
    vx: float
    vy: float
    margin: float      # extra pixels either side, at t = 0
    growth: float      # extra pixels per frame of lookahead


@dataclass(frozen=True, slots=True)
class Plan:
    move: Move
    hold: int

    def x_at(self, x0: float, t: int) -> float:
        if self.move is Move.NONE:
            return x0
        step = FIGHTER_SPEED * min(t, self.hold)
        x = x0 + step if self.move is Move.RIGHT else x0 - step
        return min(ob.X_MAX, max(ob.X_MIN, x))


PLANS = (Plan(Move.NONE, 0),) + tuple(
    Plan(m, h) for m in (Move.LEFT, Move.RIGHT) for h in HOLDS if h)


class Dodger:
    name = "dodger"

    def __init__(self, horizon: int = 45, bomb_margin: float = 4.0,
                 alien_margin: float = 6.0, alien_growth: float = 0.25,
                 aim_tolerance: float = 5.0, smooth: int = 6) -> None:
        self.horizon = horizon
        self.bomb_margin = bomb_margin
        self.alien_margin = alien_margin
        self.alien_growth = alien_growth
        self.aim_tolerance = aim_tolerance
        self.smooth = smooth
        self._trigger = Trigger()
        #: slot -> recent sightings, oldest first, all in one state and unbroken.
        self._seen: dict[int, list[Obj]] = {}
        self.last_plan: Plan = PLANS[0]
        self.last_collision: int | None = None

    def reset(self, seed: int) -> None:
        self._trigger.reset()
        self._seen = {}

    # -- seeing ----------------------------------------------------------------

    def _velocity(self, o: Obj) -> tuple[float, float]:
        history = self._seen.get(o.slot)
        if not history:
            return 0.0, 0.0
        first = history[0]
        n = len(history)
        return (o.x - first.x) / n, (o.y - first.y) / n

    def threats(self, view: GameView) -> list[Threat]:
        out = []
        for b in view.field.bombs:
            vx, vy = self._velocity(b)
            out.append(Threat(b.x, b.y, vx, vy, self.bomb_margin, 0.05))
        for a in view.field.flying():
            vx, vy = self._velocity(a)
            out.append(Threat(a.x, a.y, vx, vy, self.alien_margin, self.alien_growth))
        return out

    # -- planning --------------------------------------------------------------

    def first_collision(self, plan: Plan, x0: float, threats: list[Threat]) -> int | None:
        for t in range(1, self.horizon + 1):
            fx = plan.x_at(x0, t)
            for th in threats:
                pad = th.margin + th.growth * t
                if (abs(th.y + th.vy * t - ob.FIGHTER_Y) < ob.HIT_DY + pad
                        and abs(th.x + th.vx * t - fx) < ob.HIT_DX + pad):
                    return t
        return None

    def aim_point(self, view: GameView, x0: float) -> float | None:
        """Where to be so that a shot fired now meets an alien."""
        best: tuple[float, float] | None = None
        for a in view.field.aliens:
            if not a.dangerous or a.y >= ob.FIGHTER_Y - 8:
                continue
            vx, vy = self._velocity(a)
            # Time for a shot to reach the alien's row, approximately.
            t = SHOT_DELAY + (ob.FIGHTER_Y - a.y) / (SHOT_SPEED + max(vy, 0.0))
            x = a.x + vx * t
            if not ob.X_MIN <= x <= ob.X_MAX:
                continue
            priority = 0.0 if a.state != AlienState.FORMATION else 40.0 + (300 - a.y) * 0.2
            cost = abs(x - x0) + priority
            if best is None or cost < best[0]:
                best = (cost, x)
        return None if best is None else best[1]

    def choose(self, view: GameView) -> Plan:
        x0 = float(view.field.fighter_x)
        threats = self.threats(view)
        aim = self.aim_point(view, x0)

        def key(plan: Plan) -> tuple:
            hit = self.first_collision(plan, x0, threats)
            end = plan.x_at(x0, self.horizon)
            miss = abs(end - aim) if aim is not None else 0.0
            # Safe beats unsafe; later collision beats earlier; then aim; then stillness.
            return (hit is not None, -(hit or 0), round(miss / 3), plan.hold)

        best = min(PLANS, key=key)
        self.last_collision = self.first_collision(best, x0, threats)
        return best

    def wants_fire(self, view: GameView) -> bool:
        if view.field.free_shots == 0:
            return False
        x0 = view.field.fighter_x
        for a in view.field.aliens:
            if not a.dangerous or a.y >= ob.FIGHTER_Y - 8:
                continue
            vx, vy = self._velocity(a)
            t = SHOT_DELAY + (ob.FIGHTER_Y - a.y) / (SHOT_SPEED + max(vy, 0.0))
            if abs(a.x + vx * t - x0) <= self.aim_tolerance:
                return True
        return False

    # -- acting ----------------------------------------------------------------

    def act(self, view: GameView) -> Control:
        if not view.field.fighter_alive:
            self._remember(view)
            return Control(fire=self._trigger(False))
        plan = self.choose(view)
        self.last_plan = plan
        fire = self._trigger(self.wants_fire(view))
        self._remember(view)
        return Control(plan.move, fire)

    def _remember(self, view: GameView) -> None:
        f = view.field
        seen: dict[int, list[Obj]] = {}
        for o in (*f.aliens, *f.bombs):
            history = self._seen.get(o.slot, [])
            last = history[-1] if history else None
            if (last is None or last.state != o.state
                    or abs(o.x - last.x) > MAX_STEP or abs(o.y - last.y) > MAX_STEP):
                history = []
            seen[o.slot] = (history + [o])[-self.smooth:]
        self._seen = seen
