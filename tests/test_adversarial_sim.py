"""Tests for the multi-epoch adversarial simulation suite."""

from __future__ import annotations

from sim.adversarial import run_adversarial_simulation


def test_honest_specialists_dominate_adversaries() -> None:
    summary = run_adversarial_simulation(epochs=25)
    assert summary.honest_total_weight > 0.90
    assert summary.adversary_total_weight < 0.10
    assert summary.top_honest_role == "honest_ensemble"
    assert summary.final_weights_by_role["honest_ensemble"] > summary.final_weights_by_role["honest_baseline"]
    assert summary.final_weights_by_role["adv_lazy_constant"] == 0.0
