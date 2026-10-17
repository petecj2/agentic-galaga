"""Resolved paths and run configuration.

Stdlib-only, so that bridge validation needs nothing installed.
"""

from __future__ import annotations

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BRIDGE_LUA = PROJECT_ROOT / "mame" / "bridge.lua"
ROM_DIR = PROJECT_ROOT / "roms"
RUNS_DIR = PROJECT_ROOT / "runs"

#: The MAME set: Namco's rev. B, the one the commented disassembly this project's
#: RAM map comes from was built against (galag/galagao_ASxxx in neiderm/arcade).
SYSTEM = "galaga"

#: Zips MAME needs in ROM_DIR for SYSTEM: the board, plus the Namco 51xx (inputs
#: and coins) and 54xx (explosion sounds) custom MCUs, which MAME keeps as devices.
ROM_ZIPS = ("galaga.zip", "namco51.zip", "namco54.zip")

MAME_CANDIDATES = (
    "/opt/homebrew/bin/mame",
    "/usr/local/bin/mame",
    "/opt/local/bin/mame",
)

#: Ways bridge.lua can wait for a decision. See BridgeConfig.mechanism.
MECHANISMS = ("block", "pause", "realtime")


def find_mame() -> Path | None:
    """Locate a MAME binary: $MAME_BIN, then $PATH, then the usual places."""
    override = os.environ.get("MAME_BIN")
    if override:
        candidate = Path(override).expanduser()
        return candidate if candidate.is_file() else None
    on_path = shutil.which("mame")
    if on_path:
        return Path(on_path)
    for candidate in MAME_CANDIDATES:
        if Path(candidate).is_file():
            return Path(candidate)
    return None


def missing_roms(rom_dir: Path = ROM_DIR) -> list[str]:
    return [name for name in ROM_ZIPS if not (rom_dir / name).is_file()]


@dataclass(slots=True)
class BridgeConfig:
    """Everything the MAME subprocess and the socket server need to agree on."""

    host: str = "127.0.0.1"
    port: int = 8900

    #: Exchange a state/action pair every Nth emulated frame.
    frame_skip: int = 1

    #: How bridge.lua waits for a decision:
    #:   "block"    - never yield while waiting; emulation is frozen (lockstep).
    #:   "pause"    - as "block", but after 100 ms also pause and yield so the
    #:                window keeps redrawing. For slow agents.
    #:   "realtime" - yield while waiting; emulation keeps running.
    #:
    #: "block" is the default, as in Enduro: the first agents are code, and
    #: lockstep is fastest to evaluate.
    mechanism: str = "block"

    connect_timeout: float = 30.0
    step_timeout: float = 30.0

    mame_bin: Path | None = None
    rom_dir: Path = ROM_DIR
    window: bool = True
    sound: bool = False
    #: Multiple of realtime. 0 or less means unthrottled, which is only
    #: meaningful in lockstep.
    speed: float = 1.0
    #: Record the game to this AVI file name (MAME's -aviwrite), written into
    #: the run's snapshot directory.
    avi: str | None = None

    def __post_init__(self) -> None:
        if self.mame_bin is None:
            self.mame_bin = find_mame()
        if self.mechanism not in MECHANISMS:
            raise ValueError(
                f"mechanism must be one of {', '.join(MECHANISMS)}, got {self.mechanism!r}"
            )
        if self.frame_skip < 1:
            raise ValueError(f"frame_skip must be >= 1, got {self.frame_skip}")
