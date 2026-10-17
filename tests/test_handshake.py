"""The step 1 driver, end to end against the mock client, and its judgements."""

from __future__ import annotations

from dataclasses import replace

from agentic_galaga.mame import mock
from agentic_galaga.mame.bridge import BridgeServer
from agentic_galaga.mame.handshake import (
    FIGHTER_X,
    SCRIPT,
    Effect,
    Segment,
    SegmentResult,
    run_scripted_session,
)


def _session(script=SCRIPT, **mock_kwargs):
    with BridgeServer("127.0.0.1", 0) as server:
        mock.spawn(server.host, server.port, **mock_kwargs)
        server.accept(timeout=5)
        return run_scripted_session(server, script, step_timeout=5.0)


def test_scripted_session_against_mock_passes():
    report = _session()
    passed, problems = report.verdict()
    assert passed, problems
    assert report.booted_frame and report.game_frame and report.fighter_frame
    assert report.emu_frames_advanced == report.frames_advanced


def test_no_coin_means_no_game():
    script = tuple(replace(s, pulse=None) for s in SCRIPT)
    report = _session(script)
    passed, problems = report.verdict()
    assert not passed
    assert report.game_frame is None
    assert any("never began a game" in p for p in problems)
    assert any(p.startswith("coin:") for p in problems)


def test_early_hangup_is_reported_not_raised():
    """A dead emulator should produce a FAIL report, not a traceback."""
    report = _session(max_exchanges=5)
    passed, problems = report.verdict()
    assert not passed and problems


def _result(effect, start, low, high, frames=10):
    seg = Segment("x", frames, watch=FIGHTER_X, effect=effect)
    return SegmentResult(seg, start=start, end=start, low=low, high=high, frames=frames)


def test_effects_are_judged_on_the_extreme_reached():
    assert _result(Effect.RISES, start=122, low=120, high=200).passed is True
    assert _result(Effect.RISES, start=122, low=100, high=122).passed is False
    assert _result(Effect.FALLS, start=209, low=127, high=212).passed is True
    assert _result(Effect.NONE, start=1, low=1, high=1).passed is None
    assert _result(Effect.RISES, start=0, low=0, high=0, frames=0).passed is False
