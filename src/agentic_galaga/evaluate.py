"""Compare agents over many games on matched seeds: score and the cabinet rate, with intervals.

Every agent plays the same seeds, so each seed's timing is held fixed and the
differences are the agents'. Each game runs in its own MAME and its own process
(the planner is CPU-bound Python, which threads would serialise), and writes
``<out>/<label>/seed-<n>/summary.json`` as it finishes, so an interrupted eval
resumes by skipping what is already there.

The report:

* **Cabinet rate**: games that beat the 20,000 high score a freshly powered-on
  cabinet shows, with a 95% Wilson interval. Binary, like Enduro's badge.
* **Score** and **stage reached**: means with bootstrap intervals. They move
  with far fewer games, so they are the early signal.
* **Paired comparisons** on shared seeds: cabinet-rate and score differences
  with paired bootstrap intervals, and the discordant seeds.
* **Integrity**: anomalies and errors, which should both be zero.
"""

from __future__ import annotations

import json
import math
import random
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .config import BridgeConfig
from .play import play_game


@dataclass(frozen=True, slots=True)
class Arm:
    """An agent and its parameters: one column of the comparison."""

    agent: str
    params: tuple[tuple[str, Any], ...] = ()

    @property
    def label(self) -> str:
        if not self.params:
            return self.agent
        return f"{self.agent}[{','.join(f'{k}={v}' for k, v in self.params)}]"

    @classmethod
    def parse(cls, spec: str) -> "Arm":
        """``dodger`` or ``dodger:horizon=60,bomb_margin=6``."""
        name, _, rest = spec.partition(":")
        params = []
        for item in filter(None, rest.split(",")):
            key, _, raw = item.partition("=")
            params.append((key, _coerce(raw)))
        return cls(name, tuple(params))


def _coerce(raw: str) -> Any:
    if raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    for kind in (int, float):
        try:
            return kind(raw)
        except ValueError:
            pass
    return raw


# -- running -------------------------------------------------------------------


def _play_one(job: tuple[Arm, int, str, int]) -> tuple[str, int, dict]:
    arm, seed, out, max_frames = job
    cfg = BridgeConfig(window=False, speed=0, mechanism="block")
    game_dir = Path(out) / arm.label / f"seed-{seed}"
    result = play_game(cfg, arm.agent, seed, game_dir, max_frames=max_frames,
                       record_ram=False, params=dict(arm.params))
    return arm.label, seed, asdict(result)


def done(out: Path, arm: Arm, seed: int) -> dict | None:
    path = out / arm.label / f"seed-{seed}" / "summary.json"
    if not path.is_file():
        return None
    summary = json.loads(path.read_text())
    return summary if summary.get("ended") in ("game_over", "max_frames") else None


def run(arms: list[Arm], seeds: list[int], out: Path, *, workers: int, max_frames: int,
        progress=print) -> dict[str, dict[int, dict]]:
    """Play every (arm, seed) not already done; return all summaries."""
    out.mkdir(parents=True, exist_ok=True)
    (out / "eval.json").write_text(json.dumps(
        {"arms": [a.label for a in arms], "seeds": [seeds[0], seeds[-1]],
         "max_frames": max_frames}, indent=2))
    results: dict[str, dict[int, dict]] = {a.label: {} for a in arms}
    jobs = []
    for seed in seeds:                 # interleave arms, so a partial run stays matched
        for arm in arms:
            prior = done(out, arm, seed)
            if prior is not None:
                results[arm.label][seed] = prior
            else:
                jobs.append((arm, seed, str(out), max_frames))
    total = len(jobs)
    progress(f"{sum(len(r) for r in results.values())} games already done, {total} to play")
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_play_one, j) for j in jobs]
        for n, fut in enumerate(as_completed(futures), 1):
            label, seed, summary = fut.result()
            results[label][seed] = summary
            flag = "  BEAT THE CABINET" if summary["beat_cabinet"] else ""
            progress(f"[{n}/{total}] {label} seed {seed}: {summary['score']:,} on stage "
                     f"{summary['stage_reached']}{flag}")
    return results


# -- statistics ------------------------------------------------------------------


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def bootstrap(values: list[float], rng: random.Random, reps: int = 4000,
              level: float = 0.95) -> tuple[float, float]:
    if not values:
        return (float("nan"), float("nan"))
    means = sorted(sum(rng.choices(values, k=len(values))) / len(values) for _ in range(reps))
    lo = means[int((1 - level) / 2 * reps)]
    hi = means[int((1 + level) / 2 * reps) - 1]
    return (lo, hi)


@dataclass
class ArmStats:
    label: str
    n: int
    cabinets: int
    cabinet_ci: tuple[float, float]
    score_mean: float
    score_ci: tuple[float, float]
    score_best: int
    stage_mean: float
    stage_ci: tuple[float, float]
    accuracy: float
    anomalies: int
    errors: int
    wall_s: float

    @property
    def cabinet_rate(self) -> float:
        return self.cabinets / self.n if self.n else 0.0


@dataclass
class Pair:
    a: str
    b: str
    n: int
    cabinet_diff: float                 # b - a
    cabinet_diff_ci: tuple[float, float]
    only_a: int                         # seeds where only a beat the cabinet
    only_b: int
    score_diff: float
    score_diff_ci: tuple[float, float]
    b_scored_more: int                  # seeds where b outscored a


def stats(label: str, games: dict[int, dict], rng: random.Random) -> ArmStats:
    gs = list(games.values())
    scores = [g["score"] for g in gs]
    stages = [g["stage_reached"] for g in gs]
    cabinets = sum(g["beat_cabinet"] for g in gs)
    shots = sum(g["shots"] for g in gs)
    return ArmStats(
        label=label, n=len(gs), cabinets=cabinets, cabinet_ci=wilson(cabinets, len(gs)),
        score_mean=sum(scores) / max(1, len(gs)), score_ci=bootstrap([float(s) for s in scores], rng),
        score_best=max(scores, default=0),
        stage_mean=sum(stages) / max(1, len(gs)), stage_ci=bootstrap([float(s) for s in stages], rng),
        accuracy=sum(g["hits"] for g in gs) / shots if shots else 0.0,
        anomalies=sum(len(g["anomalies"]) for g in gs),
        errors=sum(g["ended"] not in ("game_over", "max_frames") for g in gs),
        wall_s=sum(g["wall_s"] for g in gs) / max(1, len(gs)),
    )


def pair(a: str, b: str, ga: dict[int, dict], gb: dict[int, dict], rng: random.Random) -> Pair:
    seeds = sorted(set(ga) & set(gb))
    ca = [bool(ga[s]["beat_cabinet"]) for s in seeds]
    cb = [bool(gb[s]["beat_cabinet"]) for s in seeds]
    cab_d = [float(y) - float(x) for x, y in zip(ca, cb)]
    score_d = [float(gb[s]["score"] - ga[s]["score"]) for s in seeds]
    n = len(seeds)
    return Pair(
        a=a, b=b, n=n,
        cabinet_diff=sum(cab_d) / max(1, n), cabinet_diff_ci=bootstrap(cab_d, rng),
        only_a=sum(x and not y for x, y in zip(ca, cb)),
        only_b=sum(y and not x for x, y in zip(ca, cb)),
        score_diff=sum(score_d) / max(1, n), score_diff_ci=bootstrap(score_d, rng),
        b_scored_more=sum(d > 0 for d in score_d),
    )


def report(results: dict[str, dict[int, dict]], seed: int = 0) -> tuple[str, dict]:
    rng = random.Random(seed)
    arms = {label: stats(label, games, rng) for label, games in results.items()}
    labels = list(results)
    pairs = [pair(a, b, results[a], results[b], rng)
             for i, a in enumerate(labels) for b in labels[i + 1:]]

    width = max(len(label) for label in labels)
    lines = [f"{'agent':<{width}}  {'games':>5}  {'beat 20,000 (95% CI)':<21}  "
             f"{'score, mean (95% CI)':<26}  {'best':>7}  {'stage (95% CI)':<17}  "
             f"{'acc':>4}  anomalies  errors"]
    for s in arms.values():
        lo, hi = s.cabinet_ci
        slo, shi = s.score_ci
        glo, ghi = s.stage_ci
        lines.append(
            f"{s.label:<{width}}  {s.n:>5}  {s.cabinet_rate:5.0%} ({lo:4.0%}-{hi:4.0%})       "
            f"{s.score_mean:7,.0f} ({slo:6,.0f}-{shi:6,.0f})  {s.score_best:7,}  "
            f"{s.stage_mean:4.1f} ({glo:4.1f}-{ghi:4.1f})  {s.accuracy:4.0%}  "
            f"{s.anomalies:9d}  {s.errors:6d}")
    if pairs:
        lines.append("")
        lines.append("paired on shared seeds, second minus first (95% bootstrap CI):")
        for p in pairs:
            lo, hi = p.cabinet_diff_ci
            slo, shi = p.score_diff_ci
            sig = "  *" if slo > 0 or shi < 0 else ""
            lines.append(
                f"  {p.b} vs {p.a}: score {p.score_diff:+,.0f} ({slo:+,.0f} to {shi:+,.0f}){sig}, "
                f"higher on {p.b_scored_more}/{p.n}; cabinet {p.cabinet_diff:+.0%} "
                f"({lo:+.0%} to {hi:+.0%}), only {p.a}: {p.only_a}, only {p.b}: {p.only_b}")
        lines.append("  * the score interval excludes zero")
    data = {"arms": {k: asdict(v) for k, v in arms.items()},
            "pairs": [asdict(p) for p in pairs]}
    return "\n".join(lines), data
