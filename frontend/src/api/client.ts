import axios, { AxiosInstance, AxiosError } from 'axios';

// Type definitions for API responses
export interface Market {
  id: string;
  question: string;
  yes_price: number;
  no_price: number;
  volume: number;
  close_date: string;
}

export interface Estimate {
  p_model: number;
  confidence: number;
  factors: string[];
  created_at: string;
}

export interface Signal {
  edge: number;
  direction: 'YES' | 'NO' | 'NONE';
  kelly_fraction: number;
  recommended_size: number;
}

export class PolymarketAPI {
  private client: AxiosInstance;

  constructor() {
    this.client = axios.create({
      baseURL: import.meta.env.VITE_API_URL || 'http://localhost:8000/api',
      timeout: parseInt(import.meta.env.VITE_API_TIMEOUT || '30000'),
      headers: {
        'Content-Type': 'application/json',
      },
    });

    // Error interceptor
    this.client.interceptors.response.use(
      (response) => response,
      (error: AxiosError) => {
        console.error('API Error:', error.message);
        return Promise.reject(error);
      }
    );
  }

  // Markets endpoints
  async getMarkets(): Promise<Market[]> {
    const response = await this.client.get('/markets');
    return response.data;
  }

  async getMarket(id: string): Promise<Market> {
    const response = await this.client.get(`/markets/${id}`);
    return response.data;
  }

  // Estimates endpoints
  async estimateProbability(marketId: string): Promise<Estimate> {
    const response = await this.client.post('/estimates', { market_id: marketId });
    return response.data;
  }

  // Signals endpoints
  async calculateSignal(estimateId: string, bankroll: number): Promise<Signal> {
    const response = await this.client.get(`/signals/${estimateId}`, {
      params: { bankroll },
    });
    return response.data;
  }

  // Health check
  async healthCheck(): Promise<{ status: string }> {
    const response = await this.client.get('/health');
    return response.data;
  }
}

export const api = new PolymarketAPI();

