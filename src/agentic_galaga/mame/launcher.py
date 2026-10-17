"""Spawn and tear down the MAME subprocess.

MAME starts *after* the bridge server is listening, and its output goes to
``<run>/mame.log`` rather than the terminal, where it would bury the report.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import TracebackType

from ..config import BRIDGE_LUA, ROM_ZIPS, SYSTEM, BridgeConfig, missing_roms


class MameNotFound(Exception):
    """No MAME binary."""


class RomNotFound(Exception):
    """A Galaga romset zip is missing. Not something this project can supply."""


INSTALL_HINT = """MAME is not installed. On macOS:

    brew install mame

If MAME is already somewhere unusual, point at it instead:

    export MAME_BIN=/path/to/mame
"""


def check_prerequisites(cfg: BridgeConfig) -> list[str]:
    """Raise on anything fatal; return warnings for anything merely suspicious."""
    if cfg.mame_bin is None:
        raise MameNotFound(INSTALL_HINT)
    missing = missing_roms(cfg.rom_dir)
    if missing:
        raise RomNotFound(
            f"missing from {cfg.rom_dir}: {', '.join(missing)}\n\n"
            "Galaga is copyrighted and is not distributed with this project.\n"
            f"Place your own {', '.join(ROM_ZIPS)} in {cfg.rom_dir}: the board set, and\n"
            "the Namco 51xx and 54xx MCU sets MAME keeps as separate devices.\n"
            f"Check them with:  mame -rompath {cfg.rom_dir} -verifyroms {SYSTEM}"
        )
    return []


def build_argv(cfg: BridgeConfig, run_dir: Path) -> list[str]:
    """Assemble the MAME command line.

    nvram/cfg/diff/snapshot directories go into the run directory so nothing
    leaks between runs. ``-autoboot_delay 0`` starts the script at power-on, so
    frame counts are from power-on too: the seeded perturbation counts on that.
    Galaga's own self-test then takes about 865 frames.
    """
    assert cfg.mame_bin is not None, "call check_prerequisites() first"
    argv = [
        str(cfg.mame_bin),
        SYSTEM,
        "-rompath", str(cfg.rom_dir),
        "-autoboot_script", str(BRIDGE_LUA),
        "-autoboot_delay", "0",
        "-nvram_directory", str(run_dir / "nvram"),
        "-cfg_directory", str(run_dir / "cfg"),
        "-diff_directory", str(run_dir / "diff"),
        "-snapshot_directory", str(run_dir / "snap"),
        "-skip_gameinfo",
    ]
    argv += ["-nothrottle"] if cfg.speed <= 0 else ["-speed", f"{cfg.speed:g}"]
    # -video none on its own makes MAME warn about a missing -seconds_to_run;
    # the bridge ends the session itself, so give it a backstop of ~28 hours.
    argv += ["-window", "-nomaximize"] if cfg.window else ["-video", "none", "-seconds_to_run", "100000"]
    if not cfg.sound:
        argv += ["-sound", "none"]
    if cfg.avi:
        argv += ["-aviwrite", cfg.avi]
    return argv


def bridge_env(cfg: BridgeConfig) -> dict[str, str]:
    """``-autoboot_script`` takes no arguments, so configuration reaches the Lua
    side through the environment. These names are read by mame/bridge.lua."""
    return os.environ | {
        "GALAGA_BRIDGE_HOST": cfg.host,
        "GALAGA_BRIDGE_PORT": str(cfg.port),
        "GALAGA_BRIDGE_MECHANISM": cfg.mechanism,
        "GALAGA_BRIDGE_FRAME_SKIP": str(cfg.frame_skip),
    }


class MameProcess:
    """A running MAME, torn down on context exit."""

    def __init__(self, cfg: BridgeConfig, run_dir: Path) -> None:
        self.cfg = cfg
        self.run_dir = run_dir
        self.argv = build_argv(cfg, run_dir)
        self.log_path = run_dir / "mame.log"
        self._proc: subprocess.Popen[bytes] | None = None
        self._log = None

    def start(self) -> None:
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self._log = self.log_path.open("wb")
        self._proc = subprocess.Popen(
            self.argv,
            stdout=self._log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            env=bridge_env(self.cfg),
            cwd=str(self.run_dir),
        )

    def poll(self) -> int | None:
        """Exit code if MAME has died, else None."""
        return self._proc.poll() if self._proc else None

    def tail_log(self, lines: int = 25) -> str:
        if not self.log_path.is_file():
            return "(no MAME log)"
        text = self.log_path.read_text(errors="replace").splitlines()
        return "\n".join(text[-lines:]) or "(MAME log is empty)"

    def stop(self, timeout: float = 5.0) -> None:
        if self._proc is not None and self._proc.poll() is None:
            # Give bridge.lua's machine:exit() a moment before terminating.
            try:
                self._proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self._proc.terminate()
                try:
                    self._proc.wait(timeout)
                except subprocess.TimeoutExpired:
                    self._proc.kill()
                    self._proc.wait(timeout)
        if self._log is not None:
            self._log.close()
            self._log = None

    def __enter__(self) -> "MameProcess":
        self.start()
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.stop()
