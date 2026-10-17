"""Command line entry point.

argparse, so that bridge validation has no third-party dependency.

    galaga-agent doctor           # is MAME here, are the ROMs here and good
    galaga-agent mock-handshake   # step 1 with no emulator: validate the Python half
    galaga-agent handshake        # step 1: the real thing
    galaga-agent agents           # the policies that exist so far
    galaga-agent play             # whole games: coin, Start, then an agent flies
    galaga-agent eval             # agents over many matched seeds: score and cabinet rate
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor

import subprocess

from .config import BRIDGE_LUA, MECHANISMS, ROM_DIR, ROM_ZIPS, SYSTEM, BridgeConfig, find_mame, missing_roms
from .mame import mock
from .mame.bridge import BridgeServer
from .mame.handshake import format_report, run_scripted_session
from .mame.launcher import (
    INSTALL_HINT,
    MameNotFound,
    MameProcess,
    RomNotFound,
    build_argv,
    check_prerequisites,
)
from . import agents, evaluate
from pathlib import Path
from .play import format_result, play_game
from .runs import new_run_dir


def cmd_doctor(args: argparse.Namespace) -> int:
    """Report on everything the bridge needs before it is worth starting."""
    cfg = BridgeConfig()
    ok = True
    print("agentic-galaga doctor\n")

    mame = find_mame()
    print(f"  MAME          {mame or 'NOT FOUND'}")
    ok &= mame is not None

    missing = missing_roms()
    for name in ROM_ZIPS:
        print(f"  ROM           {ROM_DIR / name}{'  MISSING' if name in missing else ''}")
    ok &= not missing
    if mame is not None and not missing:
        out = subprocess.run([str(mame), "-rompath", str(ROM_DIR), "-verifyroms", SYSTEM],
                             capture_output=True, text=True).stdout.strip().splitlines()
        verdict = next((line for line in out if line.startswith("romset")), "no verdict")
        print(f"  verifyroms    {verdict}")
        ok &= "is good" in verdict or "is best available" in verdict

    print(f"  bridge.lua    {BRIDGE_LUA}{'' if BRIDGE_LUA.is_file() else '  MISSING'}")
    ok &= BRIDGE_LUA.is_file()
    print(f"  python        {sys.version.split()[0]}")
    print(f"  bridge        {cfg.host}:{cfg.port}  mechanism={cfg.mechanism}")

    if mame is None:
        print("\n" + INSTALL_HINT)
    if missing:
        print("\nGalaga is copyrighted and is not distributed with this project.\n"
              f"Place your own {', '.join(ROM_ZIPS)} in {ROM_DIR}.")
    print("\nready" if ok else "\nnot ready: see above")
    return 0 if ok else 1


def cmd_mock_handshake(args: argparse.Namespace) -> int:
    """Step 1 without an emulator: the same driver against a fake client."""
    cfg = BridgeConfig(port=args.port)
    with BridgeServer(cfg.host, cfg.port) as server:
        mock.spawn(cfg.host, server.port)
        server.accept(timeout=10.0)
        report = run_scripted_session(server, step_timeout=10.0)
    print(format_report(report))
    print("\n(mock run: proves the Python half only - no MAME, no real RAM)")
    return 0 if report.verdict()[0] else 1


def cmd_handshake(args: argparse.Namespace) -> int:
    """Step 1 for real: start MAME, coin up, start, fly, report what moved."""
    cfg = BridgeConfig(
        port=args.port,
        mechanism=args.mechanism,
        speed=args.speed,
        sound=args.sound,
        window=not args.headless,
    )
    try:
        warnings = check_prerequisites(cfg)
    except (MameNotFound, RomNotFound) as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    for w in warnings:
        print(f"WARNING: {w}")

    run_dir = new_run_dir("handshake")
    print(f"run dir      {run_dir}")

    # The server must be listening before MAME starts: bridge.lua connects out.
    with BridgeServer(cfg.host, cfg.port) as server:
        cfg.port = server.port
        mame = MameProcess(cfg, run_dir)
        print(f"launching    {' '.join(build_argv(cfg, run_dir))}\n")
        with mame:
            try:
                server.accept(timeout=cfg.connect_timeout)
            except Exception as exc:
                print(f"bridge never connected: {exc}\n", file=sys.stderr)
                print(f"MAME exit code: {mame.poll()}", file=sys.stderr)
                print(f"MAME log tail ({mame.log_path}):\n{mame.tail_log()}", file=sys.stderr)
                return 1
            report = run_scripted_session(server, step_timeout=cfg.step_timeout)

    print(format_report(report))
    passed = report.verdict()[0]
    if not passed:
        print(f"\nMAME log tail ({mame.log_path}):\n{mame.tail_log()}")
    return 0 if passed else 1


def _parse_params(items: list[str]) -> dict:
    """``--param target_speed=60 --param ram_view=true`` -> constructor kwargs."""
    out = {}
    for item in items:
        key, _, raw = item.partition("=")
        if not key or not raw:
            raise SystemExit(f"--param wants key=value, got {item!r}")
        low = raw.lower()
        if low in ("true", "false"):
            out[key] = low == "true"
        else:
            try:
                out[key] = int(raw)
            except ValueError:
                try:
                    out[key] = float(raw)
                except ValueError:
                    out[key] = raw
    return out


def cmd_agents(args: argparse.Namespace) -> int:
    for name, (_, description) in agents.REGISTRY.items():
        print(f"  {name:<10} {description}")
    return 0


def cmd_play(args: argparse.Namespace) -> int:
    """Whole games, one MAME per game, the seeds consecutive from --seed."""
    cfg = BridgeConfig(mechanism=args.mechanism, speed=args.speed, sound=args.sound,
                       window=not args.headless, avi=args.avi)
    try:
        for w in check_prerequisites(cfg):
            print(f"WARNING: {w}")
    except (MameNotFound, RomNotFound) as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    params = _parse_params(args.param)
    agents.make(args.agent, **params)  # fail fast on a bad name or parameter
    run_dir = new_run_dir(f"play-{args.agent}")
    if params:
        print(f"params       {params}")
    print(f"run dir      {run_dir}\n")
    seeds = range(args.seed, args.seed + args.games)

    def one(seed: int):
        return play_game(cfg, args.agent, seed, run_dir / f"seed-{seed}",
                         max_frames=args.max_frames, record_ram=args.ram, params=params)

    clean = True
    with ThreadPoolExecutor(max(1, args.workers)) as pool:
        for result in pool.map(one, seeds):
            print(format_result(result) + "\n")
            clean &= result.ended == "game_over" and not result.anomalies
    print("all games ended cleanly with no anomalies" if clean else "SOME GAMES DID NOT END CLEANLY")
    return 0 if clean else 1


def cmd_eval(args: argparse.Namespace) -> int:
    """Badge rate and days completed for each arm, on the same seeds."""
    cfg = BridgeConfig(window=False, speed=0)
    try:
        check_prerequisites(cfg)
    except (MameNotFound, RomNotFound) as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    arms = [evaluate.Arm.parse(spec) for spec in args.agent]
    for arm in arms:
        agents.make(arm.agent, **dict(arm.params))  # fail fast
    out = Path(args.out) if args.out else new_run_dir("eval")
    seeds = list(range(args.seed, args.seed + args.games))
    print(f"eval dir     {out}")
    print(f"arms         {', '.join(a.label for a in arms)}")
    print(f"seeds        {seeds[0]}..{seeds[-1]} ({len(seeds)} each), {args.workers} workers\n")
    results = evaluate.run(arms, seeds, out, workers=args.workers, max_frames=args.max_frames)
    text, data = evaluate.report(results)
    (out / "report.txt").write_text(text + "\n")
    (out / "report.json").write_text(json.dumps(data, indent=2) + "\n")
    print("\n" + text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="galaga-agent", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="check MAME, the ROMs and the bridge").set_defaults(
        func=cmd_doctor)

    mock_p = sub.add_parser("mock-handshake", help="step 1 against a fake client (no MAME)")
    mock_p.add_argument("--port", type=int, default=0, help="0 picks a free port")
    mock_p.set_defaults(func=cmd_mock_handshake)

    real_p = sub.add_parser("handshake", help="step 1: validate the bridge against MAME")
    real_p.add_argument("--port", type=int, default=0, help="0 picks a free port")
    real_p.add_argument("--mechanism", default="block", choices=list(MECHANISMS))
    real_p.add_argument("--speed", type=float, default=1.0,
                        help="multiple of realtime; 0 is unthrottled (lockstep only)")
    real_p.add_argument("--sound", action="store_true", help="enable sound (off by default)")
    real_p.add_argument("--headless", action="store_true", help="hide the window")
    real_p.set_defaults(func=cmd_handshake)

    sub.add_parser("agents", help="list the policies").set_defaults(func=cmd_agents)

    play_p = sub.add_parser("play", help="play whole games with an agent")
    play_p.add_argument("--agent", default="dodger", choices=list(agents.REGISTRY))
    play_p.add_argument("--param", action="append", default=[], metavar="KEY=VALUE",
                        help="agent constructor parameter, e.g. horizon=60; repeatable")
    play_p.add_argument("--games", type=int, default=1)
    play_p.add_argument("--seed", type=int, default=1, help="first seed; games use consecutive seeds")
    play_p.add_argument("--workers", type=int, default=1, help="games to run in parallel")
    play_p.add_argument("--max-frames", type=int, default=500_000,
                        help="backstop only; a game ends at game over")
    play_p.add_argument("--mechanism", default="block", choices=list(MECHANISMS))
    play_p.add_argument("--speed", type=float, default=1.0,
                        help="multiple of realtime; 0 is unthrottled (lockstep only)")
    play_p.add_argument("--sound", action="store_true")
    play_p.add_argument("--headless", action="store_true")
    play_p.add_argument("--ram", action="store_true",
                        help="record ram.bin, 5,120 bytes a frame (~100 MB per five minutes)")
    play_p.add_argument("--avi", default=None, metavar="NAME",
                        help="record video and audio to NAME.avi in the game's snap directory "
                             "(large: convert with ffmpeg)")
    play_p.set_defaults(func=cmd_play)

    eval_p = sub.add_parser("eval", help="compare agents over many matched seeds")
    eval_p.add_argument("--agent", action="append", required=True, metavar="NAME[:K=V,...]",
                        help="an arm, e.g. sweeper or dodger:horizon=60; repeatable")
    eval_p.add_argument("--games", type=int, default=100, help="seeds per arm")
    eval_p.add_argument("--seed", type=int, default=1000, help="first seed; every arm gets the same")
    eval_p.add_argument("--workers", type=int, default=12, help="games in parallel (processes)")
    eval_p.add_argument("--max-frames", type=int, default=500_000,
                        help="backstop only (~2.3 hours of game time); a game ends at game over")
    eval_p.add_argument("--out", default=None, help="an eval directory to resume")
    eval_p.set_defaults(func=cmd_eval)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\ninterrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
