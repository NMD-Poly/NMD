from pydantic import BaseModel, Field, field_validator
from enum import Enum


# --- Market ---

class MarketResponse(BaseModel):
    id: str
    question: str
    yes_price: float
    no_price: float
    volume: float
    volume_24h: float
    close_date: str
    slug: str | None = None
    token_id: str | None = None
    polymarket_url: str | None = None
    last_trade_price: float | None = None
    start_date: str | None = None   # event startTime from Gamma
    fee_rate: float | None = None
    fee_exponent: float | None = None
    best_bid: float | None = None
    best_ask: float | None = None
    spread: float | None = None
    active: bool = True
    closed: bool = False
    accepting_orders: bool | None = None
    uma_resolution_status: str | None = None
    closed_time: str | None = None
    is_tradable: bool = True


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
    # Optional CLOB token id — when provided the route fetches the orderbook
    # and folds OBI / VAMP / slippage into the response.
    token_id: str | None = None
    # Original horizon used at the time the position was first sized; only
    # relevant when callers want the gamma-reduced size to reflect decay vs the
    # initial sizing. Defaults to horizon_hours (no decay yet).
    initial_horizon_hours: float | None = None
    # Optional market id used to build the "Open in Polymarket" deep link.
    market_id: str | None = None
    market_slug: str | None = None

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


class MicrostructureBlock(BaseModel):
    obi: float
    vamp: float
    best_bid: float
    best_ask: float
    spread: float
    bid_size: float
    ask_size: float
    is_thin: bool
    slippage: float


class SignalResponse(BaseModel):
    edge: float                          # gross p_model - p_market
    direction: SignalDirection
    full_kelly: float
    kelly_fraction: float
    recommended_size: float              # bankroll × kelly_fraction (pre gamma)
    size_final: float                    # after gamma reduction
    gamma_factor: float                  # √(t_remaining / t_initial)
    p_model: float
    p_market: float
    bankroll: float
    # Fees + net edge
    fee: float
    net_edge: float                      # gross - fee
    ev_roi: float                        # gross EV ROI (legacy, kept for compat)
    ev_roi_net: float                    # net of fees
    ev_threshold: float
    # Horizon
    horizon_label: str
    horizon_hours: float
    initial_horizon_hours: float
    # Optional microstructure (only when token_id was supplied)
    microstructure: MicrostructureBlock | None = None
    # UI deep link for Mode B "Open in Polymarket" button
    polymarket_url: str | None = None
    # Strategy gates (e.g. "INSIDER_RISK", "BOOK_TOO_THIN")
    blocked_reason: str | None = None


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

    @field_validator("p_model", "p_market")
    @classmethod
    def probability_valid(cls, v: float) -> float:
        if v < 0 or v > 1:
            raise ValueError("probability must be between 0 and 1")
        return v

    @field_validator("direction")
    @classmethod
    def direction_valid(cls, v: str) -> str:
        if v not in ("BUY", "SKIP"):
            raise ValueError("direction must be BUY or SKIP")
        return v

    @field_validator("decision")
    @classmethod
    def decision_valid(cls, v: str) -> str:
        if v not in ("BUY", "SKIP"):
            raise ValueError("decision must be BUY or SKIP")
        return v


class DecisionRecord(BaseModel):
    id: str
    market_id: str
    question: str | None
    direction: str
    p_model: float
    p_market: float
    ev_roi: float | None
    recommended_size: float | None
    actual_size: float | None
    decision: str
    decided_at: str
    resolved_yes: bool | None
    pnl: float | None
    notes: str | None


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
    recent_decisions: list[DecisionRecord] = Field(default_factory=list)


# --- Paper Trading ---

class PaperTradeDirection(str, Enum):
    YES = "YES"
    NO = "NO"


class PaperTradeStatus(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"


class PaperTradeExitStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    EXPIRED = "expired"


class PaperTradeFillStatus(str, Enum):
    PENDING = "pending"
    OPENED = "opened"
    SUBMITTED = "submitted"
    FILLED = "filled"
    NO_FILL = "no_fill"


class PaperTradeStatusFilter(str, Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    ALL = "all"


class PaperTradeCreate(BaseModel):
    market_id: str
    event_slug: str | None = None
    strategy_id: str = "count_signal_hold_to_resolution"
    entry_reason: str | None = None
    bracket: str
    question: str = ""
    period_label: str = ""
    market_close_date: str | None = None
    tweets_so_far: int | None = None
    direction: PaperTradeDirection
    entry_price: float
    size: float
    p_model: float
    p_final: float | None = None
    p_market: float
    kelly: float | None = None
    signal_recorded_at: str | None = None
    quote_snapshot_id: str | None = None
    manual_opened_at: str | None = None
    manual_submitted_at: str | None = None
    manual_filled_at: str | None = None
    intended_size: float | None = None
    filled_size: float | None = None
    actual_fill_price: float | None = None
    fill_status: PaperTradeFillStatus = PaperTradeFillStatus.PENDING
    fill_failure_reason: str | None = None
    exit_status: PaperTradeExitStatus = PaperTradeExitStatus.OPEN
    exit_reason: str | None = None
    exit_price: float | None = None
    exit_signal_recorded_at: str | None = None
    exit_quote_snapshot_id: str | None = None
    exit_recorded_at: str | None = None
    round_trip_pnl: float | None = None

    @field_validator("entry_price")
    @classmethod
    def entry_price_valid(cls, v: float) -> float:
        if v <= 0 or v >= 1:
            raise ValueError("entry_price must be between 0 and 1")
        return v

    @field_validator("size")
    @classmethod
    def size_valid(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("size must be positive")
        return v

    @field_validator("tweets_so_far")
    @classmethod
    def tweets_so_far_valid(cls, v: int | None) -> int | None:
        if v is not None and v < 0:
            raise ValueError("tweets_so_far must be non-negative")
        return v

    @field_validator("p_model", "p_final", "p_market")
    @classmethod
    def probability_valid(cls, v: float | None) -> float | None:
        if v is None:
            return v
        if v < 0 or v > 1:
            raise ValueError("probability must be between 0 and 1")
        return v

    @field_validator("intended_size", "filled_size")
    @classmethod
    def fill_size_valid(cls, v: float | None) -> float | None:
        if v is not None and v <= 0:
            raise ValueError("fill size must be positive")
        return v

    @field_validator("actual_fill_price")
    @classmethod
    def actual_fill_price_valid(cls, v: float | None) -> float | None:
        if v is not None and (v <= 0 or v >= 1):
            raise ValueError("actual_fill_price must be between 0 and 1")
        return v

    @field_validator("exit_price")
    @classmethod
    def exit_price_valid(cls, v: float | None) -> float | None:
        if v is not None and (v <= 0 or v >= 1):
            raise ValueError("exit_price must be between 0 and 1")
        return v

    @field_validator("strategy_id")
    @classmethod
    def strategy_id_not_empty(cls, v: str) -> str:
        stripped = v.strip()
        if not stripped:
            raise ValueError("strategy_id cannot be empty")
        return stripped


class PaperTradeFillUpdate(BaseModel):
    manual_opened_at: str | None = None
    manual_submitted_at: str | None = None
    manual_filled_at: str | None = None
    intended_size: float | None = None
    filled_size: float | None = None
    actual_fill_price: float | None = None
    fill_status: PaperTradeFillStatus | None = None
    fill_failure_reason: str | None = None

    @field_validator("intended_size", "filled_size")
    @classmethod
    def fill_size_valid(cls, v: float | None) -> float | None:
        if v is not None and v <= 0:
            raise ValueError("fill size must be positive")
        return v

    @field_validator("actual_fill_price")
    @classmethod
    def actual_fill_price_valid(cls, v: float | None) -> float | None:
        if v is not None and (v <= 0 or v >= 1):
            raise ValueError("actual_fill_price must be between 0 and 1")
        return v


class PaperTradeResolve(BaseModel):
    resolved_yes: bool


class PaperTradeRecord(BaseModel):
    id: str
    market_id: str
    event_slug: str | None = None
    strategy_id: str = "count_signal_hold_to_resolution"
    entry_reason: str | None = None
    bracket: str
    question: str = ""
    period_label: str = ""
    market_close_date: str | None = None
    actual_bracket: str | None = None
    tweets_so_far: int | None = None
    resolved_count: int | None = None
    resolved_count_source: str | None = None
    resolved_count_recorded_at: str | None = None
    direction: PaperTradeDirection
    entry_price: float
    size: float
    p_model: float
    p_final: float | None = None
    p_market: float
    kelly: float | None
    bankroll_before: float
    created_at: str
    status: PaperTradeStatus
    resolved_yes: bool | None
    pnl: float | None
    signal_recorded_at: str | None = None
    quote_snapshot_id: str | None = None
    manual_opened_at: str | None = None
    manual_submitted_at: str | None = None
    manual_filled_at: str | None = None
    intended_size: float | None = None
    filled_size: float | None = None
    actual_fill_price: float | None = None
    fill_status: PaperTradeFillStatus = PaperTradeFillStatus.PENDING
    fill_failure_reason: str | None = None
    exit_status: PaperTradeExitStatus = PaperTradeExitStatus.OPEN
    exit_reason: str | None = None
    exit_price: float | None = None
    exit_signal_recorded_at: str | None = None
    exit_quote_snapshot_id: str | None = None
    exit_recorded_at: str | None = None
    round_trip_pnl: float | None = None


class DuplicateOpenGroup(BaseModel):
    market_id: str
    direction: PaperTradeDirection
    strategy_id: str = "count_signal_hold_to_resolution"
    open_count: int


class PaperTradeSummary(BaseModel):
    paper_bankroll: float
    total_pnl: float
    open_stakes: float = 0.0
    expected_bankroll: float | None = None
    bankroll_delta: float = 0.0
    bankroll_reconciled: bool = True
    expired_open_count: int = 0
    duplicate_open_group_count: int = 0
    duplicate_open_trade_count: int = 0
    duplicate_open_groups: list[DuplicateOpenGroup] = Field(default_factory=list)
    open_count: int
    resolved_count: int
    settled_count: int = 0
    void_count: int = 0
    wins: int = 0
    losses: int = 0
    win_rate: float | None
