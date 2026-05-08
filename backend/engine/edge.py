from dataclasses import dataclass
from enum import Enum


class Direction(str, Enum):
    YES = "YES"
    NO = "NO"
    NONE = "NONE"


@dataclass
class EdgeResult:
    edge: float
    direction: Direction
    p_model: float
    p_market: float


def compute_edge(
    p_model: float,
    p_market: float,
    threshold: float = 0.05,
) -> EdgeResult:
    """Compute edge between model and market probability.

    Raises ValueError if inputs are outside [0, 1].
    Direction is NONE when |edge| < threshold (default 0.05).
    Threshold boundary is inclusive: |edge| == threshold → YES or NO.
    """
    if not 0 <= p_model <= 1:
        raise ValueError(f"p_model must be in [0, 1], got {p_model}")
    if not 0 <= p_market <= 1:
        raise ValueError(f"p_market must be in [0, 1], got {p_market}")

    edge = p_model - p_market

    if abs(edge) < threshold:
        direction = Direction.NONE
    elif edge > 0:
        direction = Direction.YES
    else:
        direction = Direction.NO

    return EdgeResult(edge=edge, direction=direction, p_model=p_model, p_market=p_market)
