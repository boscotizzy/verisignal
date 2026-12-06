"""Strictly proper scoring and anti-copycat/Sybil emission weighting."""

from scoring.proper_scoring import (
    MinerEpochResult,
    bounded_log_loss,
    brier_loss,
    compute_epoch_weights,
    pairwise_similarity,
    proper_skill_score,
    timeliness_factor,
)

__all__ = [
    "MinerEpochResult",
    "bounded_log_loss",
    "brier_loss",
    "compute_epoch_weights",
    "pairwise_similarity",
    "proper_skill_score",
    "timeliness_factor",
]
