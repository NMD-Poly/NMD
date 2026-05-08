from pydantic import BaseModel, field_validator
from enum import Enum


# --- Market ---

class MarketResponse(BaseModel):
    id: str
    question: str
    yes_price: float
    no_price: float
    volume: float
    close_date: str


# --- Estimate ---

class EstimateRequest(BaseModel):
    market_id: str
    tweet_id: str | None = None     # ID from the tweets table; enables tweet context
    bankroll: float = 1000.0
    use_llm: bool = True            # set False to get rule-based estimate only

    @field_validator("market_id")
    @classmethod
    def market_id_not_empty(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("market_id cannot be empty")
        return v.strip()

    @field_validator("bankroll")
    @classmethod
    def bankroll_positive(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"bankroll must be non-negative, got {v}")
        return v


class EstimateResponse(BaseModel):
    market_id: str
    question: str
    p_model: float
    confidence_low: float
    confidence_high: float
    factors: list[str]
    reasoning: str
    # Signal metadata
    source: str                          # "rule_based" or "llm"
    ev_roi: float
    ev_threshold: float
    requires_llm: bool
    horizon_hours: float
    horizon_label: str
    adversarial_counterpoint: str | None = None
    rule_estimate_details: dict | None = None  # raw rule scorer output


# --- Signal ---

class SignalDirection(str, Enum):
    YES = "YES"
    NO = "NO"
    NONE = "NONE"


class SignalRequest(BaseModel):
    p_model: float
    p_market: float
    bankroll: float = 1000.0
    horizon_hours: float = 720.0   # default 30 days; pass actual value for precise Kelly

    @field_validator("p_model", "p_market")
    @classmethod
    def probability_range(cls, v: float) -> float:
        if not 0 <= v <= 1:
            raise ValueError(f"probability must be in [0, 1], got {v}")
        return v

    @field_validator("bankroll")
    @classmethod
    def bankroll_positive(cls, v: float) -> float:
        if v < 0:
            raise ValueError(f"bankroll must be non-negative, got {v}")
        return v


class SignalResponse(BaseModel):
    edge: float
    direction: SignalDirection
    full_kelly: float
    kelly_fraction: float
    recommended_size: float
    p_model: float
    p_market: float
    bankroll: float
    ev_roi: float
    ev_threshold: float
    horizon_label: str
    horizon_hours: float


# --- Decisions ---

class DecisionRequest(BaseModel):
    market_id: str
    question: str | None = None
    direction: str
    p_model: float
    p_market: float
    ev_roi: float | None = None
    recommended_size: float | None = None
    actual_size: float | None = None
    decision: str  # "BUY" or "SKIP"
    notes: str | None = None

    @field_validator("decision")
    @classmethod
    def decision_valid(cls, v: str) -> str:
        if v not in ("BUY", "SKIP"):
            raise ValueError("decision must be BUY or SKIP")
        return v


class DecisionResolve(BaseModel):
    resolved_yes: bool
    pnl: float   # actual profit/loss in USD


class DecisionSummary(BaseModel):
    total_buys: int
    resolved: int
    wins: int
    losses: int
    win_rate: float | None
    total_pnl: float
    avg_ev_roi: float | None
    calibration_alert: bool  # True if win_rate < 0.55 over last 20 resolved
