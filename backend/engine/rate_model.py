"""Gamma-Poisson Bayesian rate model for Musk tweet-count prediction.

Theory
------
  λ (tweets per effective-hour) ~ Gamma(α, β)          [prior]
  k tweets observed in h effective-hours
    → Posterior: λ ~ Gamma(α + k, β + h)

  Future tweets X in T effective-hours, marginalising over the posterior:
    X ~ NegativeBinomial(r = α+k, p = (β+h)/(β+h+T))

  This gives three things for free:
  1. Proper uncertainty in early window (wide NegBin when k is small).
  2. Overdispersion — models Musk's bursty behaviour without extra parameters.
  3. Converges to near-Poisson as more tweets are observed.

Effective-hours are produced by activity_profile.effective_hours(), which
integrates Musk's hourly-activity curve h(t) over a UTC time range.
Raw clock-hours and effective-hours are interchangeable when
activity_profile is unavailable (flat profile → multiplier = 1.0).

Defaults
--------
  α₀ = 5.2082, β₀ = 3.8610  → fallback mean rate ≈ 1.349 tweets/effective-hour.
  These constants are used only when fitting from historical windows is not
  possible. The live model is loaded from backend.data.historical_rates.load_model().
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date

# ── defaults ─────────────────────────────────────────────────────────────────
# Fallback constants. The production route loads a recency-weighted fitted model
# from backend.data.historical_rates.load_model(). Keep these conservative and
# treat them as a safe fallback, not as the current fitted live prior.
DEFAULT_ALPHA: float = 5.2082
DEFAULT_BETA:  float = 3.8610
DEFAULT_RECENCY_TAU_DAYS: float = 45.0


# ── NegBin CDF (no scipy) ────────────────────────────────────────────────────

def _norm_cdf(z: float) -> float:
    return float(math.erfc(-z / math.sqrt(2)) / 2)


def _negbin_cdf(k_max: int, r: float, p: float) -> float:
    """P(X ≤ k_max) for X ~ NegBin(r, p) — scipy convention.

    r  = number of 'successes' in Gamma prior (α after updating)
    p  = prob of NOT tweeting per trial = β/(β + T_rem)
    1-p = prob of a tweet = T_rem/(β + T_rem)

    Uses log-sum-exp for small params, Normal approx for large ones.
    """
    if k_max < 0:
        return 0.0
    if p <= 0.0:
        return 0.0
    if p >= 1.0:
        return 1.0

    mean = r * (1.0 - p) / p
    var  = mean / p          # = r*(1-p)/p²

    if r > 200 or mean > 150:
        std = math.sqrt(var)
        return _norm_cdf((k_max + 0.5 - mean) / std) if std > 0 else (1.0 if k_max >= mean else 0.0)

    log_p   = math.log(p)
    log_1mp = math.log1p(-p)

    log_probs: list[float] = []
    for k in range(k_max + 1):
        lp = (
            math.lgamma(k + r) - math.lgamma(r) - math.lgamma(k + 1)
            + r * log_p
            + k * log_1mp
        )
        log_probs.append(lp)

    m = max(log_probs)
    total = math.exp(m) * sum(math.exp(lp - m) for lp in log_probs)
    return float(min(1.0, max(0.0, total)))


# ── Model ────────────────────────────────────────────────────────────────────

@dataclass
class RateObservation:
    """Observed count window represented as rate moments.

    ``count_variance`` captures measurement uncertainty. Exact count windows use
    zero variance; interval-censored brackets should pass the count variance
    implied by their censoring model.
    """

    mean_count: float
    count_variance: float
    hours: float

    def __post_init__(self) -> None:
        if self.mean_count < 0:
            raise ValueError("mean_count must be non-negative")
        if self.count_variance < 0:
            raise ValueError("count_variance must be non-negative")
        if self.hours <= 0:
            raise ValueError("hours must be positive")

    @property
    def mean_rate(self) -> float:
        return self.mean_count / self.hours

    @property
    def rate_variance(self) -> float:
        return self.count_variance / (self.hours**2)


@dataclass
class GammaPoissonModel:
    """Gamma prior on Poisson rate λ (tweets per effective-hour).

    Parameters use the *rate* (not scale) parametrisation:
      mean(λ) = α / β,  var(λ) = α / β²
    """
    alpha: float = DEFAULT_ALPHA
    beta:  float = DEFAULT_BETA

    # ── introspection ────────────────────────────────────────────────────────

    @property
    def prior_mean_rate(self) -> float:
        """Expected tweets per effective-hour under this prior."""
        return self.alpha / self.beta

    @property
    def prior_std_rate(self) -> float:
        return math.sqrt(self.alpha) / self.beta

    # ── Bayesian update ──────────────────────────────────────────────────────

    def posterior(self, tweets_so_far: int, effective_elapsed: float) -> "GammaPoissonModel":
        """Return posterior after observing k tweets in h effective-hours."""
        return GammaPoissonModel(
            alpha=self.alpha + tweets_so_far,
            beta=self.beta + max(effective_elapsed, 1e-6),
        )

    # ── probability computation ──────────────────────────────────────────────

    def bracket_probability(
        self,
        tweets_so_far: int,
        effective_remaining: float,
        bracket_min: int,
        bracket_max: int | None,
    ) -> float:
        """P(final_count ∈ [bracket_min, bracket_max]) via NegBin marginal.

        bracket_max=None → open-ended upper bracket ("300+" style).
        """
        remaining_min = max(0, bracket_min - tweets_so_far)

        if effective_remaining <= 0.0:
            # Window is closed — deterministic
            in_bracket = (
                tweets_so_far >= bracket_min
                if bracket_max is None
                else bracket_min <= tweets_so_far <= bracket_max
            )
            return 1.0 if in_bracket else 0.0

        # NegBin(r=α, p=β/(β+T_rem))
        r = self.alpha
        p = self.beta / (self.beta + effective_remaining)

        if bracket_max is None:
            prob = 1.0 - _negbin_cdf(remaining_min - 1, r, p) if remaining_min > 0 else 1.0
        else:
            remaining_max = bracket_max - tweets_so_far
            if remaining_max < 0:
                prob = 0.0
            else:
                p_hi = _negbin_cdf(remaining_max, r, p)
                p_lo = _negbin_cdf(remaining_min - 1, r, p) if remaining_min > 0 else 0.0
                prob = max(0.0, p_hi - p_lo)

        return float(min(1.0, max(0.0, prob)))

    def expected_total(self, tweets_so_far: int, effective_remaining: float) -> float:
        """Posterior-mean expected final tweet count."""
        return tweets_so_far + self.prior_mean_rate * effective_remaining

    def ci(self, tweets_so_far: int, effective_remaining: float) -> tuple[float, float]:
        """~1-σ credible interval on final count (NegBin std)."""
        r = self.alpha
        p = self.beta / (self.beta + effective_remaining) if effective_remaining > 0 else 1.0
        mean_future = r * (1.0 - p) / p
        var_future  = mean_future / p
        std_future  = math.sqrt(var_future)
        lo = round(max(0.0, tweets_so_far + mean_future - std_future), 1)
        hi = round(tweets_so_far + mean_future + std_future, 1)
        return lo, hi

    # ── fitting ──────────────────────────────────────────────────────────────

    @classmethod
    def fit(cls, windows: list[tuple[int, float]]) -> "GammaPoissonModel":
        """Fit Gamma prior from resolved-market history via method of moments.

        Args:
            windows: list of (tweet_count, window_effective_hours) from past
                     resolved Polymarket tweet-count markets.

        Returns a model with calibrated α, β; falls back to defaults if data
        is insufficient (< 3 samples or zero variance).
        """
        valid = [(k, h) for k, h in windows if h > 0]
        if len(valid) < 3:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        rates = [k / h for k, h in valid]
        n = len(rates)
        mean_r = sum(rates) / n
        var_r  = sum((r - mean_r) ** 2 for r in rates) / (n - 1)

        if var_r <= 1e-9 or mean_r <= 0:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        alpha = (mean_r ** 2) / var_r
        beta  = mean_r / var_r
        return cls(alpha=round(alpha, 4), beta=round(beta, 4))

    @classmethod
    def fit_observations(
        cls,
        observations: list[RateObservation],
    ) -> "GammaPoissonModel":
        """Fit Gamma prior from exact or interval-censored count observations.

        Moment formulas:
          μ_i = E[count_i] / hours_i
          s_i² = Var[count_i] / hours_i²
          m = Σ μ_i / n
          v = Σ(s_i² + μ_i²) / n - m²
          α₀ = m² / v
          β₀ = m / v
        """
        valid = [observation for observation in observations if observation.hours > 0]
        if len(valid) < 3:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        mean_r = sum(observation.mean_rate for observation in valid) / len(valid)
        if mean_r <= 0:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        second_moment = sum(
            observation.rate_variance + observation.mean_rate**2
            for observation in valid
        ) / len(valid)
        var_r = second_moment - mean_r**2
        if var_r <= 1e-9:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        alpha = (mean_r**2) / var_r
        beta = mean_r / var_r
        return cls(alpha=round(alpha, 4), beta=round(beta, 4))

    @classmethod
    def fit_recency_weighted(
        cls,
        windows_with_dates: list[tuple[int, float, date]],
        reference_date: date,
        tau_days: float = DEFAULT_RECENCY_TAU_DAYS,
    ) -> "GammaPoissonModel":
        """Fit Gamma prior with exponential recency weighting.

        Formulas (Gemini-approved):
          r_i = representative_count_i / hours_i
          w_i = exp(-ln(2) * Δt_i / tau_days)
          Δt_i = days between window end and reference_date
          m_w = Σ w_i r_i / Σ w_i
          v_w = Σ w_i (r_i - m_w)^2 / Σ w_i
          α₀ = m_w² / v_w
          β₀ = m_w / v_w

        Windows with end > reference_date are skipped to prevent look-ahead.
        Falls back to defaults when data is insufficient or degenerate.
        """
        if tau_days <= 0:
            raise ValueError("tau_days must be > 0")

        observations = [
            (RateObservation(mean_count=count, count_variance=0.0, hours=hours), window_end)
            for count, hours, window_end in windows_with_dates
            if hours > 0 and count >= 0
        ]
        return cls.fit_recency_weighted_observations(
            observations,
            reference_date=reference_date,
            tau_days=tau_days,
        )

    @classmethod
    def fit_recency_weighted_observations(
        cls,
        observations_with_dates: list[tuple[RateObservation, date]],
        reference_date: date,
        tau_days: float = DEFAULT_RECENCY_TAU_DAYS,
    ) -> "GammaPoissonModel":
        """Fit Gamma prior with recency weighting and measurement variance.

        This is the interval-censored generalization of ``fit_recency_weighted``:
        exact counts have zero measurement variance, while resolved bracket
        observations contribute their within-bracket variance to the second
        moment.
        """
        if tau_days <= 0:
            raise ValueError("tau_days must be > 0")

        weighted_observations: list[tuple[RateObservation, float]] = []
        for observation, window_end in observations_with_dates:
            if window_end > reference_date:
                continue
            delta_days = (reference_date - window_end).days
            weight = math.exp(-math.log(2.0) * delta_days / tau_days)
            weighted_observations.append((observation, weight))

        if len(weighted_observations) < 3:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        sum_w = sum(weight for _, weight in weighted_observations)
        if sum_w <= 0:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        mean_r = sum(
            weight * observation.mean_rate
            for observation, weight in weighted_observations
        ) / sum_w
        if mean_r <= 0:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        second_moment = sum(
            weight * (observation.rate_variance + observation.mean_rate**2)
            for observation, weight in weighted_observations
        ) / sum_w
        var_r = second_moment - mean_r**2
        if var_r <= 1e-9:
            return cls(DEFAULT_ALPHA, DEFAULT_BETA)

        alpha = (mean_r ** 2) / var_r
        beta = mean_r / var_r
        return cls(alpha=round(alpha, 4), beta=round(beta, 4))

    def summary(self) -> dict:
        return {
            "alpha": self.alpha,
            "beta":  self.beta,
            "prior_mean_rate_per_hr": round(self.prior_mean_rate, 3),
            "prior_std_rate_per_hr":  round(self.prior_std_rate, 3),
            "implied_48h_mean":       round(self.prior_mean_rate * 48, 1),
        }


# ── module-level default ─────────────────────────────────────────────────────

def default_model() -> GammaPoissonModel:
    """Return the default (unfitted) model."""
    return GammaPoissonModel(DEFAULT_ALPHA, DEFAULT_BETA)
