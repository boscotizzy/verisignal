"""Strictly proper scoring rules, timeliness weighting, and Sybil/copycat discounting."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np


LN2 = math.log(2.0)


@dataclass(frozen=True)
class MinerEpochResult:
    uid: int
    hotkey: str
    brier_loss: float
    log_loss: float
    proper_skill: float
    timeliness: float
    uniqueness: float
    raw_score: float
    ema_score: float
    weight: float
    flagged_clone_cluster: int


def brier_loss(probs: np.ndarray, targets: np.ndarray) -> float:
    """Mean squared probability error in [0, 1]. Strictly proper."""
    diff = probs - targets
    return float(np.mean(diff * diff))


def bounded_log_loss(probs: np.ndarray, targets: np.ndarray, eps: float = 1e-4) -> float:
    """Clipped cross-entropy loss. Strictly proper inside (eps, 1 - eps)."""
    p = np.clip(probs, eps, 1.0 - eps)
    y = np.clip(targets, 0.0, 1.0)
    loss = -(y * np.log(p) + (1.0 - y) * np.log(1.0 - p))
    return float(np.mean(loss))


def proper_skill_score(probs: np.ndarray, targets: np.ndarray) -> tuple[float, float, float]:
    """Return (brier_loss, log_loss, combined_skill in [0, 1]).

    Normalized against the uninformative p=0.5 baseline on the realized targets
    so constant p=0.5 always achieves 0.0 skill regardless of target sharpness.
    """
    b_loss = brier_loss(probs, targets)
    l_loss = bounded_log_loss(probs, targets)
    ref_probs = np.full_like(targets, 0.5, dtype=float)
    ref_brier = max(1e-6, brier_loss(ref_probs, targets))
    ref_log = bounded_log_loss(ref_probs, targets)
    opt_log = bounded_log_loss(targets, targets)

    b_skill = max(0.0, 1.0 - (b_loss / ref_brier))
    l_skill = max(0.0, (ref_log - l_loss) / max(1e-6, ref_log - opt_log))
    skill = 0.6 * b_skill + 0.4 * l_skill
    return b_loss, l_loss, float(skill)


def timeliness_factor(latency_ms: float, soft_deadline_ms: float = 1500.0, hard_timeout_ms: float = 4000.0) -> float:
    """Return timeliness multiplier in [0.5, 1.0]; no penalty below soft_deadline_ms."""
    if latency_ms <= soft_deadline_ms:
        return 1.0
    if latency_ms >= hard_timeout_ms:
        return 0.5
    frac = (latency_ms - soft_deadline_ms) / max(1.0, hard_timeout_ms - soft_deadline_ms)
    return float(1.0 - 0.5 * frac)


def pairwise_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """Combined L1 proximity and centered cosine similarity in [0, 1]."""
    l1_prox = 1.0 - float(np.mean(np.abs(vec_a - vec_b)))
    ca = vec_a - 0.5
    cb = vec_b - 0.5
    norm_a = float(np.linalg.norm(ca))
    norm_b = float(np.linalg.norm(cb))
    if norm_a < 1e-8 or norm_b < 1e-8:
        cos_sim = 1.0 if norm_a < 1e-8 and norm_b < 1e-8 else 0.0
    else:
        cos_sim = max(0.0, float(np.dot(ca, cb) / (norm_a * norm_b)))
    return float(0.5 * l1_prox + 0.5 * cos_sim)


def compute_epoch_weights(
    miner_vectors: dict[int, np.ndarray],
    miner_hotkeys: dict[int, str],
    target_vector: np.ndarray,
    latencies_ms: dict[int, float] | None = None,
    arrival_order_ms: dict[int, float] | None = None,
    prev_ema: dict[int, float] | None = None,
    ema_alpha: float = 0.30,
    similarity_threshold: float = 0.985,
    penalty_strength: float = 0.85,
) -> tuple[list[MinerEpochResult], dict[int, float]]:
    """Compute strictly proper, anti-Sybil, EMA-smoothed weights for all responding miners."""
    uids = sorted(miner_vectors.keys())
    if not uids:
        return [], dict(prev_ema or {})

    latencies_ms = latencies_ms or {u: 250.0 for u in uids}
    arrival_order_ms = arrival_order_ms or {u: float(i) for i, u in enumerate(uids)}
    prev_ema = dict(prev_ema or {})

    # 1. Detect near-duplicate copycats & simultaneous Sybil clone rings.
    # An earlier distinct originator (with a clear lead over later peers) is protected
    # so copying an honest miner cannot grief the originator's score.
    uniqueness_map: dict[int, float] = {}
    cluster_sizes: dict[int, int] = {}
    simultaneous_eps_ms = 2.0
    for u in uids:
        v_u = miner_vectors[u]
        t_u = arrival_order_ms.get(u, 0.0)
        earlier_peers = 0
        simultaneous_peers = 0
        for v in uids:
            if u == v:
                continue
            sim = pairwise_similarity(v_u, miner_vectors[v])
            if sim >= similarity_threshold:
                t_v = arrival_order_ms.get(v, 0.0)
                if t_u - t_v > simultaneous_eps_ms:
                    earlier_peers += 1
                elif abs(t_u - t_v) <= simultaneous_eps_ms:
                    simultaneous_peers += 1
        # Only members with earlier or simultaneous clones belong to a penalized cluster
        penalized_peers = earlier_peers + simultaneous_peers
        cluster_sizes[u] = 1 + penalized_peers
        if penalized_peers == 0:
            uniqueness_map[u] = 1.0
        else:
            sybil_factor = 1.0 / ((1 + penalized_peers) ** 1.35)
            copycat_factor = max(0.05, 1.0 - penalty_strength * min(1.0, float(earlier_peers)))
            uniqueness_map[u] = float(sybil_factor * copycat_factor)

    # 2. Compute proper skill and EMA updates
    new_ema: dict[int, float] = dict(prev_ema)
    prelim: list[tuple[int, float, float, float, float, float, float, float]] = []
    for u in uids:
        probs = np.clip(miner_vectors[u], 0.0, 1.0)
        b_loss, l_loss, skill = proper_skill_score(probs, target_vector)
        t_fac = timeliness_factor(latencies_ms.get(u, 250.0))
        uniq = uniqueness_map[u]
        raw_score = float(skill * t_fac * uniq)
        old = prev_ema.get(u, raw_score)
        ema_val = float((1.0 - ema_alpha) * old + ema_alpha * raw_score)
        new_ema[u] = ema_val
        prelim.append((u, b_loss, l_loss, skill, t_fac, uniq, raw_score, ema_val))

    total_ema = sum(max(0.0, item[7]) for item in prelim)
    results: list[MinerEpochResult] = []
    for u, b_loss, l_loss, skill, t_fac, uniq, raw_score, ema_val in prelim:
        weight = (max(0.0, ema_val) / total_ema) if total_ema > 1e-12 else (1.0 / len(prelim))
        results.append(
            MinerEpochResult(
                uid=u,
                hotkey=miner_hotkeys.get(u, f"uid-{u}"),
                brier_loss=round(b_loss, 6),
                log_loss=round(l_loss, 6),
                proper_skill=round(skill, 6),
                timeliness=round(t_fac, 6),
                uniqueness=round(uniq, 6),
                raw_score=round(raw_score, 6),
                ema_score=round(ema_val, 6),
                weight=round(weight, 6),
                flagged_clone_cluster=cluster_sizes[u],
            )
        )
    return results, new_ema
