"""Run spike/runner.lua headless and unthrottled. Usage: run.py OUT FRAMES 'f:INPUT=1;...'"""
import os, subprocess, sys, tempfile
from pathlib import Path
root = Path(__file__).resolve().parents[1]
out, frames, sched = sys.argv[1], sys.argv[2], sys.argv[3]
tmp = tempfile.mkdtemp()
env = os.environ | {"SPIKE_OUT": str(Path(out).resolve()), "SPIKE_FRAMES": frames, "SPIKE_SCHEDULE": sched}
subprocess.run(["mame", "galaga", "-rompath", str(root / "roms"), "-autoboot_script", str(root / "spike/runner.lua"),
                "-autoboot_delay", "0", "-video", "none", "-sound", "none", "-nothrottle", "-seconds_to_run", "100000",
                "-skip_gameinfo", "-nvram_directory", f"{tmp}/nv", "-cfg_directory", f"{tmp}/cfg"], env=env, check=True)
