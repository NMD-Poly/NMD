import React from 'react';
import { QueryProvider } from './providers/QueryProvider';

function App() {
  return (
    <QueryProvider>
      <div className="min-h-screen bg-gray-50">
        <header className="bg-white shadow">
          <div className="max-w-7xl mx-auto py-6 px-4 sm:px-6 lg:px-8">
            <h1 className="text-3xl font-bold text-gray-900">
              🎯 Polymarket Prediction System
            </h1>
            <p className="text-gray-600 mt-2">
              Estimate probabilities, identify edges, size positions with Kelly Criterion
            </p>
          </div>
        </header>

        <main className="max-w-7xl mx-auto py-6 sm:px-6 lg:px-8">
          <div className="px-4 py-6 sm:px-0">
            <div className="border-4 border-dashed border-gray-200 rounded-lg h-96 p-4">
              <p className="text-gray-500">
                Coming soon: Market list, probability gauge, edge detection, Kelly sizing
              </p>
              {/* TODO: Add MarketList, ProbabilityGauge, EdgeBadge, KellyOutput components */}
            </div>
          </div>
        </main>
      </div>
    </QueryProvider>
  );
}

export default App;

