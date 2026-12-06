"""Tests for strictly proper scoring and anti-copycat/Sybil discounting."""

from __future__ import annotations

import numpy as np

from scoring.proper_scoring import compute_epoch_weights, proper_skill_score


def test_proper_skill_rewards_calibrated_over_uninformative() -> None:
    targets = np.array([1.0, 0.0, 1.0, 0.0, 1.0, 0.0])
    calibrated = np.array([0.88, 0.12, 0.84, 0.16, 0.90, 0.10])
    constant = np.full(6, 0.50)

    _, _, skill_cal = proper_skill_score(calibrated, targets)
    _, _, skill_const = proper_skill_score(constant, targets)

    assert skill_cal > 0.70
    assert skill_const == 0.0


def test_sybil_cloning_loses_emission_share_and_protects_originator() -> None:
    targets = np.array([1.0, 0.0, 1.0, 0.0, 1.0, 0.0])
    honest_a = np.array([0.85, 0.15, 0.82, 0.18, 0.88, 0.12])
    honest_b = np.array([0.66, 0.34, 0.64, 0.36, 0.68, 0.32])
    sybil_ring = np.array([0.84, 0.16, 0.81, 0.19, 0.87, 0.13])

    results, _ = compute_epoch_weights(
        miner_vectors={
            1: honest_a,
            2: honest_b,
            3: sybil_ring,
            4: sybil_ring,
            5: sybil_ring,
            6: sybil_ring,
        },
        miner_hotkeys={i: f"hk-{i}" for i in range(1, 7)},
        target_vector=targets,
        arrival_order_ms={1: 10.0, 2: 12.0, 3: 25.0, 4: 25.5, 5: 26.0, 6: 26.5},
    )

    by_uid = {r.uid: r for r in results}
    sybil_total = sum(by_uid[u].weight for u in (3, 4, 5, 6))
    # Originator honest_a stays unpenalized even though sybil_ring copied close to it later
    assert by_uid[1].uniqueness == 1.0
    assert by_uid[1].weight > sybil_total
    assert by_uid[3].flagged_clone_cluster == 5
