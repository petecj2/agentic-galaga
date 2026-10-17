"""The eval harness's statistics and bookkeeping (no emulator)."""

from __future__ import annotations

import json
import random

from agentic_galaga import evaluate
from agentic_galaga.evaluate import Arm


def game(score: int, stage: int = 2, anomalies=()):
    return {"score": score, "stage_reached": stage, "beat_cabinet": score > 20_000,
            "hits": 10, "shots": 20, "ended": "game_over", "anomalies": list(anomalies),
            "wall_s": 5.0}


def test_arm_labels_round_trip():
    arm = Arm.parse("dodger:horizon=60,bomb_margin=5.5")
    assert arm.params == (("horizon", 60), ("bomb_margin", 5.5))
    assert arm.label == "dodger[horizon=60,bomb_margin=5.5]"
    assert Arm.parse("sweeper").label == "sweeper"


def test_wilson_interval():
    lo, hi = evaluate.wilson(50, 100)
    assert 0.40 < lo < 0.41 and 0.59 < hi < 0.60


def test_cabinet_rate_and_means():
    s = evaluate.stats("x", {1: game(5_000), 2: game(25_000, 6), 3: game(30_000, 7)},
                       random.Random(0))
    assert s.cabinets == 2 and s.n == 3 and s.score_best == 30_000
    assert abs(s.stage_mean - 5.0) < 1e-9 and abs(s.accuracy - 0.5) < 1e-9


def test_paired_comparison_counts_discordant_seeds():
    a = {s: game(10_000) for s in range(10)}
    b = {s: game(25_000 if s < 7 else 5_000) for s in range(10)}
    p = evaluate.pair("a", "b", a, b, random.Random(0))
    assert (p.only_a, p.only_b, p.n, p.b_scored_more) == (0, 7, 10, 7)
    assert abs(p.cabinet_diff - 0.7) < 1e-9


def test_resume_skips_finished_games(tmp_path):
    arm = Arm("dodger")
    d = tmp_path / arm.label / "seed-5"
    d.mkdir(parents=True)
    (d / "summary.json").write_text(json.dumps(game(4_000)))
    assert evaluate.done(tmp_path, arm, 5)["score"] == 4_000
    assert evaluate.done(tmp_path, arm, 6) is None
    (d / "summary.json").write_text(json.dumps({**game(1), "ended": "error"}))
    assert evaluate.done(tmp_path, arm, 5) is None   # errors are replayed


def test_report_renders():
    results = {"a": {s: game(10_000) for s in range(5)}, "b": {s: game(25_000) for s in range(5)}}
    text, data = evaluate.report(results)
    assert "beat 20,000" in text and "b vs a" in text
    assert data["arms"]["b"]["cabinets"] == 5
