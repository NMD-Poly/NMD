# Policy Gate Grid Validation

Date: 2026-06-06
Script: `PYTHONPATH=. python3 backend/scripts/policy_grid_search.py --top 8 --bootstrap-samples 2000`

## Purpose

This audit turns the previously manual policy numbers into an explicit
out-of-sample test surface:

- `P_FLOOR`
- `DELTA_MAX`
- `MIN_OBSERVED`
- max spread gate
- max slippage-to-edge gate

The script does not modify runtime constants. It only evaluates whether any
policy configuration is justified by held-out evidence.

## Method

- Fixture: `backend/tests/backtest/data/store/walk_forward_markets.json`
- Market split: chronological, not random.
- Split sizes: `train=40`, `validation=13`, `oos=14`.
- Grid size: `3000` configs.
- Selection discipline:
  - screen configs on train;
  - choose among train-screened configs by validation net PnL;
  - report OOS once for the selected config.
- Metrics:
  - tradable/executable bracket-points after fees, spread, slippage gate, and
    execution delay;
  - selected replay trades, one per market;
  - `p_final` vs `p_market` Brier on tradable subset;
  - realized edge vs market;
  - market-level bootstrap CI for OOS PnL.

## Current Default Policy

```text
floor=0.12, delta=0.15, obs=0.15, spread=0.05, slip/edge=0.50
```

| Split | Markets | Points | Trades | Wins | PnL | PnL CI | Brier market | Brier final | Brier delta | Realized edge vs market |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| train | 40 | 99 | 39 | 18 | -$212.30 | n/a | 0.1662 | 0.1747 | +0.0086 | +0.0120 |
| validation | 13 | 35 | 12 | 6 | +$13.62 | n/a | 0.1303 | 0.1316 | +0.0013 | -0.0399 |
| oos | 14 | 41 | 13 | 3 | -$53.79 | [-$161.39, +$70.62] | 0.1601 | 0.1653 | +0.0052 | -0.0123 |

Default verdict:

```text
DEFAULT_POLICY_UNVALIDATED
```

The current defaults do not beat market Brier on OOS tradable subset and do not
show positive OOS PnL with a positive bootstrap lower bound.

## Train-Screened / Validation-Selected Policy

```text
floor=0.12, delta=0.08, obs=0.00, spread=0.03, slip/edge=0.50
```

| Split | Markets | Points | Trades | Wins | PnL | PnL CI | Brier market | Brier final | Brier delta | Realized edge vs market |
|---|---:|---:|---:|---:|---:|---|---:|---:|---:|---:|
| train | 40 | 20 | 11 | 3 | +$63.08 | n/a | 0.2312 | 0.2220 | -0.0092 | +0.1480 |
| validation | 13 | 10 | 5 | 0 | -$28.36 | n/a | 0.1598 | 0.1572 | -0.0026 | +0.0469 |
| oos | 14 | 13 | 9 | 2 | -$1.54 | [-$72.02, +$93.21] | 0.1889 | 0.1831 | -0.0058 | +0.0462 |

Selected-policy verdict:

```text
NO_VALIDATED_POLICY
```

Even the train-screened / validation-selected policy does not clear OOS proof:
PnL is effectively flat/negative and the bootstrap confidence interval crosses
zero.

## Interpretation

The policy numbers are now testable and replayed, but they are not validated as
profitable. They must remain runtime defaults with the status:

```text
TESTED BUT NOT OOS-VALIDATED POLICY DEFAULTS
```

Do not promote any grid result into production constants unless a future run
shows:

- positive OOS net PnL;
- bootstrap lower CI bound above zero;
- `p_final` Brier below `p_market` Brier on the tradable subset;
- enough trades for the estimate to be meaningful;
- no leakage from OOS into selection.

## Next Work

1. Add real live-paper scheduler data, because 14 OOS markets is still a small
   sample.
2. Replace modeled historical spread with real bid/ask/depth snapshots wherever
   available.
3. Extend the grid to size-aware fill simulation instead of top-of-book spread
   proxy.
4. Re-run after CALIB-04 if `p_final` pooling changes.
