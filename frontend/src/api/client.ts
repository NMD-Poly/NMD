import axios, { AxiosInstance, AxiosError } from 'axios';

export interface Market {
  id: string;
  question: string;
  yes_price: number;
  no_price: number;
  volume: number;
  volume_24h: number;
  close_date: string;
  slug: string | null;
  token_id: string | null;
  polymarket_url: string | null;
  last_trade_price: number | null;
  start_date: string | null; // event startTime — actual period start (e.g. 12pm ET)
  fee_rate: number | null;
  fee_exponent: number | null;
  best_bid: number | null;
  best_ask: number | null;
  spread: number | null;
  active: boolean;
  closed: boolean;
  accepting_orders: boolean | null;
  uma_resolution_status: string | null;
  closed_time: string | null;
  is_tradable: boolean;
}

export interface Tweet {
  id: string;
  text: string;
  timestamp: string;
  url: string;
  source: string;
  stale: boolean;
}

export interface Estimate {
  market_id: string;
  question: string;
  p_model: number;
  confidence_low: number;
  confidence_high: number;
  factors: string[];
  reasoning: string;
  source: string;
  ev_roi: number;
  ev_threshold: number;
  requires_llm: boolean;
  horizon_hours: number;
  horizon_label: string;
  adversarial_counterpoint: string | null;
  rule_estimate_details: Record<string, number> | null;
}

export interface MicrostructureBlock {
  obi: number;
  vamp: number;
  best_bid: number;
  best_ask: number;
  spread: number;
  bid_size: number;
  ask_size: number;
  is_thin: boolean;
  slippage: number;
}

export interface Signal {
  edge: number;
  direction: 'YES' | 'NO' | 'NONE';
  full_kelly: number;
  kelly_fraction: number;
  recommended_size: number;
  size_final: number;
  gamma_factor: number;
  p_model: number;
  p_market: number;
  bankroll: number;
  fee: number;
  net_edge: number;
  ev_roi: number;
  ev_roi_net: number;
  ev_threshold: number;
  horizon_label: string;
  horizon_hours: number;
  initial_horizon_hours: number;
  microstructure: MicrostructureBlock | null;
  polymarket_url: string | null;
  blocked_reason: string | null;
}

export interface CountSignal {
  market_id: string;
  question: string;
  bracket: string;
  bracket_min: number;
  bracket_max: number | null;
  tweets_so_far: number;
  hours_elapsed: number;
  hours_remaining: number;
  rate_per_hour: number;
  expected_total: number;
  ci_low: number;
  ci_high: number;
  p_model: number;
  p_final: number;
  execution_mode: 'paper_only';
  sizing_mode: 'simulation';
  p_market: number | null;
  edge: number | null;
  direction: 'YES' | 'NO' | 'NONE';
  fee: number | null;
  net_edge: number | null;
  ev_roi: number | null;
  ev_roi_net: number | null;
  ev_threshold: number | null; // null means infinity (< 6h markets — don't trade)
  kelly_fraction: number | null;
  recommended_size: number | null;
  size_final: number | null;
  gamma_factor: number;
  horizon_hours: number;
  horizon_label: string;
  polymarket_url: string | null;
  slug: string | null;
  count_source:
    | 'xtracker_posts'
    | 'xtracker_tracking_stats'
    | 'fallback'
    | 'prior'
    | 'market_status';
  count_quality: 'ok' | 'degraded';
  degrade_reason: string | null;
  window_status: 'not_started' | 'live' | 'closed';
  hours_until_start: number;
  blocked_reasons: string[];
  is_actionable: boolean;
  tradeability: {
    spread_ok: boolean;
    depth_ok: boolean;
    liquidity_ok: boolean;
    book_ok: boolean;
    slippage_ok: boolean;
  };
  microstructure: MicrostructureBlock | null;
  signal_recorded_at: string | null;
  quote_snapshot_id: string | null;
}

export interface Decision {
  id: string;
  decision: 'BUY' | 'SKIP';
  decided_at: string;
}

export interface DecisionRecord {
  id: string;
  market_id: string;
  question: string | null;
  direction: 'BUY' | 'SKIP';
  p_model: number;
  p_market: number;
  ev_roi: number | null;
  recommended_size: number | null;
  actual_size: number | null;
  decision: 'BUY' | 'SKIP';
  decided_at: string;
  resolved_yes: boolean | null;
  pnl: number | null;
  notes: string | null;
}

export interface DecisionRequest {
  market_id: string;
  question?: string;
  direction: 'BUY' | 'SKIP';
  p_model: number;
  p_market: number;
  ev_roi?: number;
  recommended_size?: number;
  actual_size?: number;
  decision: 'BUY' | 'SKIP';
  notes?: string;
}

export interface PnLSummary {
  total_buys: number;
  resolved: number;
  wins: number;
  losses: number;
  win_rate: number | null;
  total_pnl: number;
  avg_ev_roi: number | null;
  calibration_alert: boolean;
  recent_decisions: DecisionRecord[];
}

export interface PaperTradeSummary {
  paper_bankroll: number;
  total_pnl: number;
  open_stakes: number;
  expected_bankroll: number | null;
  bankroll_delta: number;
  bankroll_reconciled: boolean;
  open_count: number;
  resolved_count: number;
  settled_count: number;
  void_count: number;
  wins: number;
  losses: number;
  win_rate: number | null;
}

export interface PnLHistory {
  day: string;
  pnl: number;
  count: number;
}

export type RealMoneyStatus = 'BLOCKED' | 'INTERNAL_READY' | 'UNLOCK_REVIEW' | 'APPROVED_TEST';
export type ReadinessLockStatus = 'red' | 'yellow' | 'green';
export type ReadinessScalar = number | string | boolean;

export interface ReadinessLock {
  status: ReadinessLockStatus;
  label: string;
  required: Record<string, ReadinessScalar>;
  observed: Record<string, ReadinessScalar | null>;
  blocking_reasons: string[];
}

export interface TradingReadiness {
  real_money_status: RealMoneyStatus;
  approved_mode: string | null;
  live_trading_allowed: boolean;
  locks: Record<string, ReadinessLock>;
  draft_limits: Record<string, string>;
  blocking_reasons: string[];
  warnings: string[];
  evidence: Record<string, unknown>;
  safety: { invariants: string[] };
}

export class PolymarketAPI {
  private client: AxiosInstance;
  private rootClient: AxiosInstance;

  constructor() {
    // Use Vite proxy (/api → http://localhost:8000/api) to avoid CORS preflight issues.
    // VITE_API_URL can override for production deployments.
    const baseURL = import.meta.env.VITE_API_URL || '/api';
    const timeout = parseInt(import.meta.env.VITE_API_TIMEOUT || '30000');
    const headers = { 'Content-Type': 'application/json' };
    const API_KEY = import.meta.env.VITE_API_KEY ?? '';

    this.client = axios.create({ baseURL, timeout, headers });
    this.rootClient = axios.create({
      baseURL: baseURL === '/api' ? '/' : baseURL.replace(/\/api$/, ''),
      timeout,
      headers,
    });
    if (API_KEY) {
      this.client.defaults.headers.common['Authorization'] = `Bearer ${API_KEY}`;
    }

    const errorHandler = (error: AxiosError) => {
      console.error('API Error:', error.message);
      return Promise.reject(error);
    };
    this.client.interceptors.response.use((r) => r, errorHandler);
    this.rootClient.interceptors.response.use((r) => r, errorHandler);
  }

  async getMarkets(params?: {
    musk_only?: boolean;
    q?: string;
    limit?: number;
    include_recent_closed?: boolean;
    recent_closed_days?: number;
  }): Promise<Market[]> {
    const mergedParams = params?.musk_only
      ? {
          include_recent_closed: true,
          limit: 500,
          recent_closed_days: 14,
          ...params,
        }
      : params;
    const response = await this.client.get('/markets', { params: mergedParams });
    return response.data;
  }

  async getMarket(id: string): Promise<Market> {
    const response = await this.client.get(`/markets/${id}`);
    return response.data;
  }

  async estimateProbability(
    marketId: string,
    tweetId?: string,
    bankroll?: number,
    useLlm?: boolean
  ): Promise<Estimate> {
    const response = await this.client.post('/estimates', {
      market_id: marketId,
      tweet_id: tweetId ?? null,
      bankroll: bankroll ?? 1000,
      use_llm: useLlm ?? true,
    });
    return response.data;
  }

  async calculateSignal(
    p_model: number,
    p_market: number,
    bankroll: number,
    horizon_hours?: number,
    extras?: {
      token_id?: string;
      market_id?: string;
      market_slug?: string;
      initial_horizon_hours?: number;
    }
  ): Promise<Signal> {
    const response = await this.client.post('/signals', {
      p_model,
      p_market,
      bankroll,
      horizon_hours: horizon_hours ?? 720,
      ...(extras ?? {}),
    });
    return response.data;
  }

  async getLatestTweets(limit = 20): Promise<Tweet[]> {
    const response = await this.client.get('/tweets/latest', { params: { limit } });
    return response.data;
  }

  async logDecision(body: DecisionRequest): Promise<Decision> {
    const response = await this.client.post('/decisions', body);
    return response.data;
  }

  async resolveDecision(id: string, resolved_yes: boolean, pnl: number): Promise<void> {
    await this.client.patch(`/decisions/${id}/resolve`, { resolved_yes, pnl });
  }

  async getPnLSummary(): Promise<PnLSummary> {
    const response = await this.client.get('/decisions/summary');
    return response.data;
  }

  async getPnLHistory(days = 30): Promise<PnLHistory[]> {
    const response = await this.client.get('/decisions/history', { params: { days } });
    return response.data;
  }

  async getCountSignal(market: Market, bankroll: number): Promise<CountSignal> {
    // Gamma returns date-only strings; Polymarket closes at 12pm ET = 16:00 UTC
    const close_date = market.close_date.includes('T')
      ? market.close_date
      : `${market.close_date}T16:00:00Z`;
    const response = await this.client.post('/count-signals', {
      market_id: market.id,
      question: market.question,
      close_date,
      start_date: market.start_date,
      p_market: market.yes_price,
      polymarket_url: market.polymarket_url,
      slug: market.slug,
      fee_rate: market.fee_rate,
      fee_exponent: market.fee_exponent,
      best_bid: market.best_bid,
      best_ask: market.best_ask,
      volume_24h: market.volume_24h,
      token_id: market.token_id,
      active: market.active,
      closed: market.closed,
      accepting_orders: market.accepting_orders,
      is_tradable: market.is_tradable,
      bankroll,
    });
    return response.data;
  }

  async getTradingReadiness(): Promise<TradingReadiness> {
    const response = await this.client.get('/admin/trading-readiness');
    return response.data;
  }

  async get<T = unknown>(url: string, params?: Record<string, unknown>): Promise<T> {
    const response = await this.client.get<T>(url, { params });
    return response.data;
  }

  async post<T = unknown>(url: string, data?: unknown): Promise<T> {
    const response = await this.client.post<T>(url, data);
    return response.data;
  }

  async patch<T = unknown>(url: string, data?: unknown): Promise<T> {
    const response = await this.client.patch<T>(url, data);
    return response.data;
  }

  async delete<T = unknown>(url: string): Promise<T> {
    const response = await this.client.delete<T>(url);
    return response.data;
  }

  async healthCheck(): Promise<{ status: string }> {
    const response = await this.rootClient.get('/health');
    return response.data;
  }
}

export const api = new PolymarketAPI();
