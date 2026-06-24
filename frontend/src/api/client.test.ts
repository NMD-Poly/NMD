import { beforeEach, describe, expect, it, vi } from 'vitest';

const axiosMocks = vi.hoisted(() => {
  const get = vi.fn();
  const post = vi.fn();
  const patch = vi.fn();
  const deleteRequest = vi.fn();
  const use = vi.fn();
  const create = vi.fn(() => ({
    get,
    post,
    patch,
    delete: deleteRequest,
    defaults: { headers: { common: {} as Record<string, string> } },
    interceptors: { response: { use } },
  }));

  return { create, deleteRequest, get, patch, post, use };
});

vi.mock('axios', () => ({
  default: {
    create: axiosMocks.create,
  },
}));

import { PolymarketAPI } from './client';

describe('PolymarketAPI market requests', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    axiosMocks.get.mockResolvedValue({ data: [] });
  });

  it('requests enough Musk markets to include short, weekly, and monthly windows', async () => {
    const api = new PolymarketAPI();

    await api.getMarkets({ musk_only: true });

    expect(axiosMocks.get).toHaveBeenCalledWith('/markets', {
      params: {
        include_recent_closed: true,
        limit: 500,
        musk_only: true,
        recent_closed_days: 14,
      },
    });
  });
});
