"""Regression tests for policy-grid validation tooling."""

from backend.scripts.policy_grid_search import (
    DEFAULT_POLICY,
    run_policy_grid_search,
)


def test_policy_grid_search_uses_train_screen_and_oos_ci() -> None:
    result = run_policy_grid_search(
        p_floors=(DEFAULT_POLICY.p_floor,),
        delta_maxes=(DEFAULT_POLICY.delta_max,),
        min_observed_values=(DEFAULT_POLICY.min_observed,),
        max_spreads=(DEFAULT_POLICY.max_spread,),
        max_slippage_edge_ratios=(DEFAULT_POLICY.max_slippage_edge_ratio,),
        min_train_trades=1,
        min_validation_trades=1,
        train_candidate_count=1,
        bootstrap_samples=25,
        bootstrap_seed=7,
    )

    assert result.train_candidate_configs == frozenset({DEFAULT_POLICY})
    assert result.selected_validation.config == DEFAULT_POLICY
    assert result.selected_oos.config == DEFAULT_POLICY
    assert result.default_train.markets > result.default_validation.markets
    assert result.default_oos.markets > 0
    assert result.default_oos.pnl_ci_low is not None
    assert result.default_oos.pnl_ci_high is not None
    assert result.default_oos.pnl_ci_low <= result.default_oos.pnl_ci_high
    assert result.default_train.trades == 0
    assert result.default_validation.trades == 0
    assert result.default_oos.trades == 0
    assert result.default_oos_segments == ()
    assert result.selected_oos_segments == ()
