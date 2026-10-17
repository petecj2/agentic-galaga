"""A stand-in for bridge.lua, so the Python half can be validated with no ROM.

Speaks the exact wire protocol bridge.lua speaks and fakes just enough Galaga,
at the addresses memory_map.py names, to make the harness meaningful: a short
self-test, a coin that credits, a Start that begins a game, a fighter moved by
the joystick, shots fired on the button's down edge, one alien that scores when
a shot reaches it, and a bomb that falls on a fixed column every few seconds.

What it proves: framing, decode, the per-frame cadence, pulses, held inputs,
the tracker's events and the play loop's start sequence. What it cannot prove:
that MAME's Lua API binds, or that any address is right. Its hello says it is a
mock.
"""

from __future__ import annotations

import json
import socket
import threading
from dataclasses import dataclass, field

from ..game import memory_map as mm
from ..game import objects as ob

PROTOCOL = 1

#: Matches bridge.lua.
PULSE_FRAMES = 6

BOOT_FRAMES = 30          # the real self-test is ~865; the mock keeps tests fast
INTRO_FRAMES = 60         # Start to stage 1
SHOT_DELAY = 4            # button to shot, as measured
SHOT_SPEED = 6
BOMB_EVERY = 300
BOMB_X = 60
BOMB_SPEED = 3
RESPAWN = 100
ALIEN_X, ALIEN_Y = 122, 100


def _put(ram: bytearray, addr: int, value: int) -> None:
    ram[mm.offset(addr)] = value & 0xFF


def _get(ram: bytearray, addr: int) -> int:
    return ram[mm.offset(addr)]


@dataclass
class FakeGalaga:
    frame: int = 0
    ram: bytearray = field(default_factory=lambda: bytearray(mm.RAM_SIZE))
    move: str = "NONE"
    fire: bool = False
    pulse: str | None = None
    pulse_until: int = -1
    _fire_was: bool = False
    _shot_at: int | None = None
    _started_at: int | None = None
    _hit_at: int | None = None
    _over_at: int | None = None
    x: float = ob.X_START
    score: int = 0

    def __post_init__(self) -> None:
        # Self-test garbage.
        for i in range(0, len(self.ram), 7):
            self.ram[i] = (i * 37) & 0xFF
        for slot in range(0, 0x78, 2):
            _put(self.ram, mm.OBJ_STATE + slot, ob.INACTIVE)

    def press(self, pulse: str) -> None:
        self.pulse, self.pulse_until = pulse, self.frame + PULSE_FRAMES

    def _obj(self, slot: int, state: int, x: int, y: int) -> None:
        _put(self.ram, mm.OBJ_STATE + slot, state)
        _put(self.ram, mm.SPRITE_POSN + slot, x)
        _put(self.ram, mm.SPRITE_POSN + slot + 1, y & 0xFF)
        _put(self.ram, mm.SPRITE_CTRL + slot + 1, y >> 8)

    def _draw_score(self) -> None:
        s = self.score
        for i in range(6):
            digit = s % 10
            _put(self.ram, mm.SCORE_TILES.addr + i, digit if (s or i < 2) else mm.BLANK_TILE)
            s //= 10

    def tick(self) -> None:
        self.frame += 1
        f = self.frame
        pressed = self.pulse if f < self.pulse_until else None
        state = _get(self.ram, mm.GAME_STATE.addr)
        if f == BOOT_FRAMES:
            state = 1
            _put(self.ram, mm.CREDITS.addr, 0)
        elif f < BOOT_FRAMES:
            _put(self.ram, mm.GAME_STATE.addr, f * 13)
            return
        if pressed == "COIN" and f == self.pulse_until - PULSE_FRAMES + 1 and state in (1, 2):
            _put(self.ram, mm.CREDITS.addr, _get(self.ram, mm.CREDITS.addr) + 1)
            state = 2
        if pressed == "START" and state == 2 and self._started_at is None:
            _put(self.ram, mm.CREDITS.addr, _get(self.ram, mm.CREDITS.addr) - 1)
            state = 3
            self._started_at = f
        _put(self.ram, mm.GAME_STATE.addr, state)
        if self._started_at is None or self._over_at is not None:
            if self._over_at is not None and f - self._over_at > 60:
                _put(self.ram, mm.GAME_STATE.addr, 1)
            return

        since = f - self._started_at
        if since == 1:
            # The player record is written the frame after Start, as on the board.
            _put(self.ram, mm.SHIPS.addr, 2)
            _put(self.ram, mm.STAGE.addr, 0)
            _put(self.ram, mm.SHIP_HIT.addr, 0)
            _put(self.ram, mm.ATTACK_ENABLE.addr, 0)
            self._draw_score()
        if since == INTRO_FRAMES:
            _put(self.ram, mm.STAGE.addr, 1)
            _put(self.ram, mm.ATTACK_ENABLE.addr, 1)
            self._obj(0x00, ob.AlienState.FORMATION, ALIEN_X, ALIEN_Y)
        if since < INTRO_FRAMES:
            return

        alive = self._hit_at is None
        if alive:
            step = 1.5 if self.move != "NONE" else 0
            self.x += step if self.move == "RIGHT" else -step
            self.x = max(ob.X_MIN, min(ob.X_MAX, self.x))
        self._obj(ob.FIGHTER_SLOT, ob.INACTIVE, int(self.x) if alive else 0, ob.FIGHTER_Y)

        # Shots: one in flight, fired on the button's down edge.
        if alive and self.fire and not self._fire_was and self._shot_at is None:
            self._shot_at = f + SHOT_DELAY
            _put(self.ram, mm.SHOTS.addr, mm.word(self.ram, mm.SHOTS) + 1)
        self._fire_was = self.fire
        if self._shot_at is not None and f >= self._shot_at:
            y = ob.FIGHTER_Y - SHOT_SPEED * (f - self._shot_at + 1)
            sx = int(self.x)
            if y <= ALIEN_Y and abs(sx - ALIEN_X) < 8:
                self.score += 50
                self._draw_score()
                hits = mm.word(self.ram, mm.HITS) + 1
                _put(self.ram, mm.HITS.addr, hits)
            if y < 40 or y <= ALIEN_Y:
                self._obj(ob.SHOT_SLOTS[0], ob.INACTIVE, 0, 0)
                self._shot_at = None
            else:
                self._obj(ob.SHOT_SLOTS[0], ob.LIVE_MISSILE, sx, y)

        # A bomb down a fixed column.
        phase = since % BOMB_EVERY
        y = 120 + BOMB_SPEED * phase
        if y <= 320:
            self._obj(ob.BOMB_SLOTS[0], ob.LIVE_MISSILE, BOMB_X, y)
            if alive and abs(y - ob.FIGHTER_Y) < ob.HIT_DY and abs(self.x - BOMB_X) < ob.HIT_DX:
                self._hit_at = f
                _put(self.ram, mm.SHIP_HIT.addr, 1)
                _put(self.ram, mm.ATTACK_ENABLE.addr, 0)
        else:
            self._obj(ob.BOMB_SLOTS[0], ob.INACTIVE, 0, 0)

        if self._hit_at is not None and f - self._hit_at == RESPAWN:
            ships = mm.ships(self.ram) - 1
            _put(self.ram, mm.SHIPS.addr, ships)
            if ships < 0:
                self._over_at = f
                return
            self._hit_at = None
            self.x = ob.X_START
            _put(self.ram, mm.SHIP_HIT.addr, 0)
            _put(self.ram, mm.ATTACK_ENABLE.addr, 1)


class MockMame:
    """Connects to the bridge server and plays the role of bridge.lua."""

    def __init__(self, host: str = "127.0.0.1", port: int = 8900) -> None:
        self.host = host
        self.port = port
        self.game = FakeGalaga()
        self._sock: socket.socket | None = None
        self._buf = bytearray()
        self.stopped = False

    def connect(self, timeout: float = 10.0) -> None:
        self._sock = socket.create_connection((self.host, self.port), timeout=timeout)
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)

    def _send(self, packet: dict) -> None:
        assert self._sock is not None
        try:
            self._sock.sendall((json.dumps(packet, separators=(",", ":")) + "\n").encode())
        except OSError:
            # The server hangs up right after `quit`; bridge.lua swallows the
            # same race the same way.
            self.stopped = True

    def _recv_line(self, timeout: float) -> str | None:
        assert self._sock is not None
        self._sock.settimeout(timeout)
        while True:
            newline = self._buf.find(b"\n")
            if newline >= 0:
                line = self._buf[:newline]
                del self._buf[: newline + 1]
                return line.decode().strip()
            try:
                chunk = self._sock.recv(65536)
            except socket.timeout:
                return None
            if not chunk:
                return None
            self._buf.extend(chunk)

    def hello(self) -> None:
        self._send({
            "type": "hello",
            "protocol": PROTOCOL,
            "mame_version": "mock-0.0",
            "game": "galaga (mock)",
            "mechanism": "mock",
            "inputs": {
                "LEFT": ":IN0 P1 Left", "RIGHT": ":IN0 P1 Right",
                "FIRE": ":IN1 P1 Button 1", "COIN": ":IN1 Coin 1",
                "START": ":IN1 1 Player Start",
            },
            "api": {"machine": "mock"},
            "regions": [list(r) for r in mm.REGIONS],
        })

    def run(self, max_exchanges: int = 1_000_000, timeout: float = 10.0) -> None:
        """Exchange state for actions until told to quit or the peer goes away."""
        self.hello()
        for _ in range(max_exchanges):
            if self.stopped:
                return
            self.game.tick()
            self._send({
                "type": "state",
                "frame": self.game.frame,
                "emu_frame": self.game.frame,
                "ram": self.game.ram.hex(),
                "move": self.game.move,
                "fire": self.game.fire,
                "paused": False,
            })
            line = self._recv_line(timeout)
            if line is None or not self._handle(line):
                return

    def _handle(self, line: str) -> bool:
        """Apply one action. Returns False when the session should end."""
        try:
            act = json.loads(line)
        except json.JSONDecodeError:
            self._send({"type": "log", "level": "error", "msg": f"bad JSON: {line[:80]}"})
            return True
        kind = act.get("type")
        if kind == "quit":
            self._send({"type": "bye", "reason": "quit requested"})
            self.stopped = True
            return False
        if kind == "action":
            if "move" in act:
                self.game.move = act["move"]
            if "fire" in act:
                self.game.fire = bool(act["fire"])
            if act.get("pulse") in ("COIN", "START"):
                self.game.press(act["pulse"])
            return True
        self._send({"type": "log", "level": "warn", "msg": f"unknown action {kind!r}"})
        return True

    def close(self) -> None:
        if self._sock is not None:
            self._sock.close()
            self._sock = None


def spawn(host: str, port: int, **kwargs) -> threading.Thread:
    """Run a MockMame in a daemon thread. Used by the CLI and the tests."""

    def _target() -> None:
        mock = MockMame(host, port)
        try:
            mock.connect()
            mock.run(**kwargs)
        finally:
            mock.close()

    thread = threading.Thread(target=_target, name="mock-mame", daemon=True)
    thread.start()
    return thread
