from backend.engine.manual_execution_journal import (
    MANDATORY_DRY_RUN_FIELDS,
    journal_completeness,
)


def test_journal_completeness_requires_all_fields() -> None:
    rows = [
        {field: "filled" for field in MANDATORY_DRY_RUN_FIELDS},
        {field: "filled" for field in MANDATORY_DRY_RUN_FIELDS},
    ]
    rows[1]["fill_price"] = None

    result = journal_completeness(rows)
    required_fields = len(MANDATORY_DRY_RUN_FIELDS) * 2

    assert result == {
        "dry_run_rehearsals": 2,
        "required_fields": required_fields,
        "completed_fields": required_fields - 1,
        "completeness": round((required_fields - 1) / required_fields, 4),
        "missing_fields": {"fill_price": 1},
    }


def test_empty_journal_is_zero_complete() -> None:
    assert journal_completeness([]) == {
        "dry_run_rehearsals": 0,
        "required_fields": 0,
        "completed_fields": 0,
        "completeness": 0.0,
        "missing_fields": {},
    }
