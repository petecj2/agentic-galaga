"""Per-game records, written into the game's run directory.

    controls.bin   1 byte per frame: Control.code() of what was held (0 outside play)
    events.jsonl   one game event per line, from the tracker
    summary.json   the game's result, written last
    ram.bin        optional (--ram): 5,120 bytes per frame, the blocks the bridge
                   sent. About 100 MB for a five-minute game, so off by default.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .agents.base import Control
from .game.tracker import Event


class Recorder:
    def __init__(self, game_dir: Path, *, ram: bool = False) -> None:
        game_dir.mkdir(parents=True, exist_ok=True)
        self.dir = game_dir
        self._ram = (game_dir / "ram.bin").open("wb") if ram else None
        self._controls = (game_dir / "controls.bin").open("wb")
        self._events = (game_dir / "events.jsonl").open("w")

    def frame(self, ram: bytes, control: Control | None) -> None:
        if self._ram is not None:
            self._ram.write(ram)
        self._controls.write(bytes([control.code() if control else 0]))

    def events(self, events: list[tuple[int, Event, dict]]) -> None:
        for f, event, data in events:
            self._events.write(json.dumps({"frame": f, "event": event.value, **data}) + "\n")

    def close(self, summary: dict[str, Any]) -> None:
        for fh in (self._ram, self._controls, self._events):
            if fh is not None:
                fh.close()
        (self.dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
