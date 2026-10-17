"""The play loop against the mock: boot, coin, Start, agent, recorder, game over."""

from __future__ import annotations

import json

import pytest

from agentic_galaga import agents
from agentic_galaga.agents.base import Control, Trigger
from agentic_galaga.mame import mock
from agentic_galaga.mame.bridge import BridgeServer
from agentic_galaga.mame.protocol import Move
from agentic_galaga.play import Perturbation, play_session
from agentic_galaga.recording import Recorder


class Parker:
    """Flies to the mock's bomb column and waits there, firing: dies on schedule."""

    name = "parker"

    def __init__(self) -> None:
        self._trigger = Trigger()

    def reset(self, seed: int) -> None:
        pass

    def act(self, view) -> Control:
        x = view.field.fighter_x
        move = Move.NONE if abs(x - mock.BOMB_X) < 2 else Move.LEFT if x > mock.BOMB_X else Move.RIGHT
        return Control(move, self._trigger(True))


def _play(tmp_path, agent="idle", seed=3, frames=5000):
    with BridgeServer("127.0.0.1", 0) as server:
        mock.spawn(server.host, server.port)
        server.accept(timeout=5)
        recorder = Recorder(tmp_path, ram=True)
        player = Parker() if agent == "parker" else agents.make(agent)
        result = play_session(server, player, seed, recorder,
                              max_frames=frames, step_timeout=5.0)
    recorder.close({"ended": result.ended})
    return result


def test_the_harness_coins_up_starts_and_hands_over(tmp_path):
    result = _play(tmp_path, agent="idle", frames=1500)
    assert result.error is None and result.anomalies == []
    assert result.ended == "max_frames"   # idle at x=122 is never under the bomb
    pert = Perturbation.from_seed(3)
    controls = (tmp_path / "controls.bin").read_bytes()
    assert set(controls[:mock.BOOT_FRAMES + pert.coin_delay]) == {0}
    events = [json.loads(line)["event"] for line in (tmp_path / "events.jsonl").read_text().splitlines()]
    assert events == ["game_start", "stage_start"]


def test_a_game_ends_after_three_ships(tmp_path):
    result = _play(tmp_path, agent="parker", frames=8000)
    assert result.ended == "game_over" and result.anomalies == []
    assert result.ships_lost == 3 and result.event_counts["hit"] == 3
    assert len((tmp_path / "controls.bin").read_bytes()) == result.frames
    assert (tmp_path / "ram.bin").stat().st_size == result.frames * 5120


def test_dodger_dodges_the_bomb(tmp_path):
    result = _play(tmp_path, agent="dodger", frames=4000)
    assert result.anomalies == [] and result.ships_lost == 0
    assert result.score > 0


def test_seeds_differ_and_repeat():
    assert Perturbation.from_seed(1) == Perturbation.from_seed(1)
    assert len({(p.coin_delay, p.start_delay) for p in map(Perturbation.from_seed, range(50))}) > 40


@pytest.mark.parametrize("code", range(6))
def test_control_codes_round_trip(code):
    assert Control.from_code(code).code() == code


def test_control_code_zero_is_nothing_held():
    assert Control().code() == 0 and Control.from_code(0) == Control()


def test_trigger_taps_and_finishes_a_press():
    t = Trigger(down=2, up=2)
    assert [t(True) for _ in range(6)] == [True, True, False, False, True, True]
    t.reset()
    assert [t(x) for x in (True, False, False, False, False)] == [True, True, False, False, False]
