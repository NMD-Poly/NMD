from backend.engine.readiness_policy import (
    DRAFT_EXECUTION_TEST_LIMITS,
    ReadinessInputs,
    evaluate_readiness,
)


def test_readiness_is_blocked_by_default() -> None:
    result = evaluate_readiness(ReadinessInputs())

    assert result["real_money_status"] == "BLOCKED"
    assert result["live_trading_allowed"] is False
    assert "process_lock_incomplete" in result["blocking_reasons"]
    assert "system_lock_incomplete" in result["blocking_reasons"]
    assert "evidence_lock_a_incomplete" in result["blocking_reasons"]
    assert "evidence_lock_b_incomplete" in result["blocking_reasons"]
    assert "gemini_review_missing" in result["blocking_reasons"]
    assert "maksym_approval_missing" in result["blocking_reasons"]


def test_all_local_locks_green_still_requires_review_and_approval() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            dry_run_rehearsals=5,
            dry_run_required_fields=110,
            dry_run_completed_fields=110,
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            scheduler_run_count=97,
            max_scheduler_gap_minutes=30.0,
            scheduler_error_count=0,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
            actionable_signals=20,
            paper_trades=10,
            resolved_paper_trades=50,
            fill_metadata_completeness=0.95,
            evidence_b_positive=True,
        )
    )

    assert result["real_money_status"] == "UNLOCK_REVIEW"
    assert result["live_trading_allowed"] is False
    assert result["locks"]["process"]["status"] == "green"
    assert result["locks"]["system"]["status"] == "green"
    assert result["locks"]["evidence_a"]["status"] == "green"
    assert result["locks"]["evidence_b"]["status"] == "green"
    assert result["locks"]["gemini_review"]["status"] == "red"
    assert result["locks"]["maksym_approval"]["status"] == "red"
    assert result["blocking_reasons"] == [
        "gemini_review_missing",
        "maksym_approval_missing",
    ]


def test_evidence_b_red_blocks_unlock_and_approval_statuses() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            dry_run_rehearsals=5,
            dry_run_required_fields=110,
            dry_run_completed_fields=110,
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            scheduler_run_count=97,
            max_scheduler_gap_minutes=30.0,
            scheduler_error_count=0,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
            actionable_signals=20,
            paper_trades=10,
            resolved_paper_trades=49,
            fill_metadata_completeness=0.94,
            evidence_b_positive=False,
            gemini_review_approved=True,
            maksym_approval_approved=True,
        )
    )

    assert result["real_money_status"] == "BLOCKED"
    assert result["approved_mode"] is None
    assert result["locks"]["evidence_b"]["status"] == "red"
    assert "evidence_lock_b_incomplete" in result["blocking_reasons"]
    assert result["warnings"] == []


def test_local_locks_and_approvals_only_approve_manual_execution_test() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            dry_run_rehearsals=5,
            dry_run_required_fields=110,
            dry_run_completed_fields=110,
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            scheduler_run_count=97,
            max_scheduler_gap_minutes=30.0,
            scheduler_error_count=0,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
            actionable_signals=20,
            paper_trades=10,
            resolved_paper_trades=50,
            fill_metadata_completeness=0.95,
            evidence_b_positive=True,
            gemini_review_approved=True,
            maksym_approval_approved=True,
        )
    )

    assert result["real_money_status"] == "APPROVED_TEST"
    assert result["approved_mode"] == "ultra_conservative_execution_test"
    assert result["live_trading_allowed"] is False
    assert result["blocking_reasons"] == []
    assert result["warnings"] == [
        "APPROVED_TEST permits only manual ultra-conservative execution testing; automated order placement remains disabled."
    ]


def test_system_lock_rejects_sparse_scheduler_runs() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            scheduler_run_count=2,
            max_scheduler_gap_minutes=2880.0,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
        )
    )

    assert result["locks"]["system"]["status"] == "red"
    assert "system_scheduler_gap_above_30m" in result["locks"]["system"]["blocking_reasons"]


def test_system_lock_rejects_scheduler_errors() -> None:
    result = evaluate_readiness(
        ReadinessInputs(
            continuous_collection_hours=48.0,
            scheduler_fresh=True,
            scheduler_run_count=97,
            max_scheduler_gap_minutes=30.0,
            scheduler_error_count=1,
            quote_snapshots_total=20,
            quote_snapshots_missing_unexplained=0,
        )
    )

    assert result["locks"]["system"]["status"] == "red"
    assert "system_scheduler_errors_present" in result["locks"]["system"]["blocking_reasons"]


def test_draft_limits_require_maksym_approval() -> None:
    assert DRAFT_EXECUTION_TEST_LIMITS == {
        "max_per_trade": "min($5, 0.25% bankroll)",
        "max_total_exposure": "min($20, 1.0% bankroll)",
        "max_total_loss": "min($10, 0.5% bankroll)",
        "approval_status": "draft_requires_maksym_approval",
    }
