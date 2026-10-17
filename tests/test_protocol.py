"""Wire protocol: decoding is tolerant of shape, strict about the RAM blob."""

from __future__ import annotations

import json

import pytest

from agentic_galaga.game.memory_map import RAM_SIZE, REGIONS
from agentic_galaga.mame import protocol
from agentic_galaga.mame.protocol import Hello, Move, ProtocolError, Pulse, State

RAM = bytes(i % 256 for i in range(RAM_SIZE))


def test_state_decodes_ram_and_held_inputs():
    line = json.dumps({"type": "state", "frame": 5, "emu_frame": 7, "ram": RAM.hex(),
                       "move": "LEFT", "fire": True})
    state = protocol.decode(line)
    assert isinstance(state, State)
    assert state.frame == 5 and state.emu_frame == 7
    assert state.ram == RAM
    assert state.move is Move.LEFT and state.fire is True


@pytest.mark.parametrize("ram", [None, "zz" * RAM_SIZE, "00" * (RAM_SIZE - 1), "00" * (RAM_SIZE + 1)])
def test_a_bad_ram_blob_is_refused_not_padded(ram):
    """A short blob would shift every address; refuse it rather than guess."""
    with pytest.raises(ProtocolError):
        protocol.decode(json.dumps({"type": "state", "frame": 1, "ram": ram}))


def test_unknown_move_falls_back_to_neutral():
    state = protocol.decode(json.dumps({"type": "state", "ram": RAM.hex(), "move": "UP"}))
    assert state.move is Move.NONE and state.fire is False


def test_hello_reports_missing_inputs_and_regions():
    hello = protocol.decode(json.dumps({
        "type": "hello", "protocol": 1, "regions": [list(r) for r in REGIONS],
        "inputs": {"LEFT": ":IN0 P1 Left", "COIN": ""},
    }))
    assert isinstance(hello, Hello)
    assert hello.missing_inputs == ["COIN"]
    assert hello.regions_match


def test_hello_with_other_regions_does_not_match():
    hello = protocol.decode(json.dumps({"type": "hello", "regions": [[0x8000, 0x400]]}))
    assert not hello.regions_match


@pytest.mark.parametrize("line", ["not json", "[1,2]", '{"type":"nonsense"}'])
def test_garbage_raises_protocol_error(line):
    with pytest.raises(ProtocolError):
        protocol.decode(line)


def test_action_omits_what_it_does_not_change():
    """Absent fields mean "keep holding", so a bare action is a no-op."""
    assert protocol.action() == {"type": "action"}
    assert protocol.action(Move.RIGHT) == {"type": "action", "move": "RIGHT"}
    assert protocol.action(fire=False, pulse=Pulse.COIN) == {
        "type": "action", "fire": False, "pulse": "COIN"}


def test_encode_is_compact_and_newline_terminated():
    """The Lua parser was not written for whitespace."""
    out = protocol.encode(protocol.action(Move.LEFT, True))
    assert out.endswith(b"\n") and b" " not in out
