from dataclasses import dataclass


@dataclass
class KellyResult:
    full_kelly: float       # raw Kelly fraction f* = edge / (1 - p_market)
    kelly_fraction: float   # fractional Kelly applied (full_kelly × safety_factor)
    recommended_size: float # bankroll × kelly_fraction in currency units


def compute_kelly(
    p_model: float,
    p_market: float,
    bankroll: float,
    safety_factor: float = 0.25,
) -> KellyResult:
    """Compute fractional Kelly position size.

    Formula: f* = (p_model - p_market) / (1 - p_market)
    Fractional Kelly: f_frac = f* × safety_factor (default 0.25)
    Returns recommended_size = 0 when edge is zero or negative.

    Raises ValueError for inputs outside valid ranges.
    """
    if not 0 <= p_model <= 1:
        raise ValueError(f"p_model must be in [0, 1], got {p_model}")
    if not 0 < p_market < 1:
        raise ValueError(f"p_market must be in (0, 1), got {p_market}")
    if bankroll < 0:
        raise ValueError(f"bankroll must be non-negative, got {bankroll}")

    edge = p_model - p_market

    if edge <= 0:
        return KellyResult(full_kelly=0.0, kelly_fraction=0.0, recommended_size=0.0)

    full_kelly = edge / (1 - p_market)
    kelly_fraction = full_kelly * safety_factor
    recommended_size = bankroll * kelly_fraction

    return KellyResult(
        full_kelly=round(full_kelly, 6),
        kelly_fraction=round(kelly_fraction, 6),
        recommended_size=round(recommended_size, 2),
    )
