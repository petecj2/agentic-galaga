"""Bridge server behaviour, driven by a raw socket. Port 0 throughout."""

from __future__ import annotations

import json
import socket
import threading

import pytest

from agentic_galaga.mame import protocol
from agentic_galaga.mame.bridge import BridgeClosed, BridgeError, BridgeServer, BridgeTimeout
from agentic_galaga.game.memory_map import RAM_SIZE
from agentic_galaga.mame.protocol import Move

RAM_HEX = "00" * RAM_SIZE


def _state(frame: int) -> bytes:
    return json.dumps({"type": "state", "frame": frame, "ram": RAM_HEX}).encode() + b"\n"


@pytest.fixture
def connected():
    """A listening server and a raw client socket connected to it."""
    box: dict = {}
    with BridgeServer("127.0.0.1", 0) as server:
        t = threading.Thread(
            target=lambda: box.setdefault("sock", socket.create_connection(
                ("127.0.0.1", server.port), timeout=5)),
            daemon=True)
        t.start()
        server.accept(timeout=5)
        t.join(5)
        yield server, box["sock"]
        box["sock"].close()


def test_accept_times_out_when_nothing_connects():
    with BridgeServer("127.0.0.1", 0) as server:
        with pytest.raises(BridgeTimeout):
            server.accept(timeout=0.2)


def test_listen_before_accept_is_required():
    with pytest.raises(BridgeError):
        BridgeServer("127.0.0.1", 0).accept(timeout=0.1)


def test_hello_then_state(connected):
    server, client = connected
    client.sendall(b'{"type":"hello","protocol":1,"mame_version":"0.289"}\n' + _state(7))
    assert server.wait_for_hello(timeout=5).mame_version == "0.289"
    assert server.recv_state(timeout=5).frame == 7


def test_logs_are_absorbed_not_returned(connected):
    """Lua chatter must not be mistaken for a missed exchange."""
    server, client = connected
    client.sendall(b'{"type":"log","level":"error","msg":"no field for RESET"}\n' + _state(3))
    assert server.recv_state(timeout=5).frame == 3
    assert [entry.level for entry in server.drain_logs()] == ["error"]
    assert server.drain_logs() == []


def test_packets_split_across_tcp_segments_are_reassembled(connected):
    server, client = connected
    packet = _state(42)
    client.sendall(packet[:20])
    client.sendall(packet[20:])
    assert server.recv_state(timeout=5).frame == 42


def test_two_packets_in_one_segment_are_both_read(connected):
    server, client = connected
    client.sendall(_state(1) + _state(2))
    assert server.recv_state(timeout=5).frame == 1
    assert server.recv_state(timeout=5).frame == 2


def test_closed_connection_raises(connected):
    server, client = connected
    client.close()
    with pytest.raises(BridgeClosed):
        server.recv_state(timeout=5)


def test_send_reaches_the_client(connected):
    server, client = connected
    server.send(protocol.action(Move.RIGHT, True))
    assert json.loads(client.recv(4096)) == {"type": "action", "move": "RIGHT", "fire": True}


def test_wrong_packet_type_where_state_expected(connected):
    server, client = connected
    client.sendall(b'{"type":"hello","protocol":1}\n')
    with pytest.raises(BridgeError):
        server.recv_state(timeout=5)
