import { useQuery } from '@tanstack/react-query';
import { api, RealMoneyStatus, ReadinessLock, ReadinessLockStatus } from '../api/client';

const LOCK_ORDER = [
  'process',
  'system',
  'evidence_a',
  'evidence_b',
  'gemini_review',
  'maksym_approval',
];

export function readinessStatusTone(status: RealMoneyStatus): string {
  switch (status) {
    case 'APPROVED_TEST':
      return 'border-mint/60 bg-mint/[0.08] text-mint';
    case 'UNLOCK_REVIEW':
      return 'border-amber-300/50 bg-amber-300/[0.08] text-amber-200';
    case 'INTERNAL_READY':
      return 'border-ultraviolet/50 bg-ultraviolet/[0.08] text-ultraviolet';
    case 'BLOCKED':
    default:
      return 'border-danger/60 bg-danger/[0.08] text-danger';
  }
}

export function readinessSummary(locks: Record<string, ReadinessLock>): string {
  const values = Object.values(locks);
  const greenCount = values.filter((lock) => lock.status === 'green').length;
  return `${greenCount}/${values.length} locks green`;
}

function lockTone(status: ReadinessLockStatus): string {
  if (status === 'green') return 'border-mint/45 text-mint';
  if (status === 'yellow') return 'border-amber-300/45 text-amber-200';
  return 'border-danger/50 text-danger';
}

function statusDot(status: ReadinessLockStatus): string {
  if (status === 'green') return 'bg-mint';
  if (status === 'yellow') return 'bg-amber-300';
  return 'bg-danger';
}

function formatStatus(status: RealMoneyStatus): string {
  return status.replace(/_/g, ' ');
}

function formatKey(key: string): string {
  return key
    .replace(/_/g, ' ')
    .replace(/\b\w/g, (letter: string) => letter.toUpperCase());
}

function formatValue(value: number | string | boolean | null): string {
  if (value === null) return 'not observed';
  if (typeof value === 'boolean') return value ? 'yes' : 'no';
  if (typeof value === 'number') return Number.isInteger(value) ? String(value) : value.toFixed(3);
  return value;
}

function orderedLocks(locks: Record<string, ReadinessLock>): Array<[string, ReadinessLock]> {
  const entries = Object.entries(locks);
  return entries.sort(([a], [b]) => {
    const aIndex = LOCK_ORDER.indexOf(a);
    const bIndex = LOCK_ORDER.indexOf(b);
    if (aIndex >= 0 || bIndex >= 0) {
      if (aIndex === -1) return 1;
      if (bIndex === -1) return -1;
      return aIndex - bIndex;
    }
    return a.localeCompare(b);
  });
}

function FieldGrid({
  title,
  values,
}: {
  title: string;
  values: Record<string, number | string | boolean | null>;
}) {
  const entries = Object.entries(values);
  if (entries.length === 0) return null;

  return (
    <div>
      <p className="mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-gray-600">
        {title}
      </p>
      <div className="grid gap-1.5">
        {entries.map(([key, value]) => (
          <div key={key} className="flex items-center justify-between gap-3 text-xs">
            <span className="truncate text-gray-500">{formatKey(key)}</span>
            <span className="shrink-0 font-mono text-gray-200">{formatValue(value)}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

function ReasonList({ items, emptyLabel }: { items: string[]; emptyLabel: string }) {
  if (items.length === 0) {
    return <p className="font-mono text-xs text-gray-500">{emptyLabel}</p>;
  }

  return (
    <ul className="space-y-2">
      {items.map((item) => (
        <li key={item} className="flex gap-2 text-sm leading-5 text-gray-300">
          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-danger" />
          <span>{item}</span>
        </li>
      ))}
    </ul>
  );
}

export function ReadinessGatePanel() {
  const readinessQuery = useQuery({
    queryKey: ['trading-readiness'],
    queryFn: () => api.getTradingReadiness(),
    refetchInterval: 60_000,
  });

  const readiness = readinessQuery.data;
  const locks = readiness ? orderedLocks(readiness.locks) : [];
  const draftLimits = Object.entries(readiness?.draft_limits ?? {});

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden">
      <div className="shrink-0 border-b border-white/[0.08] px-5 py-4">
        <div className="flex flex-col gap-3 xl:flex-row xl:items-end xl:justify-between">
          <div>
            <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
              Real-money readiness gate
            </p>
            <h2 className="mt-1 text-lg font-semibold text-white">
              Unlock review controls
            </h2>
            <p className="mt-2 max-w-3xl text-sm leading-6 text-gray-400">
              Real money remains blocked until Process, System, Evidence A, Gemini, and
              Maksym are green. This panel never enables automated order placement.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`rounded-pill border px-3 py-1.5 font-mono text-[10px] font-bold uppercase tracking-[0.14em] ${
                readiness ? readinessStatusTone(readiness.real_money_status) : 'border-white/[0.12] text-gray-500'
              }`}
            >
              {readiness ? formatStatus(readiness.real_money_status) : 'Loading'}
            </span>
            <span className="rounded-pill border border-white/[0.08] px-3 py-1.5 font-mono text-[10px] uppercase tracking-[0.14em] text-gray-400">
              {readiness ? readinessSummary(readiness.locks) : 'Checking locks'}
            </span>
          </div>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {readinessQuery.isLoading && (
          <div className="flex items-center gap-2 font-mono text-xs text-gray-600">
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-mint border-t-transparent" />
            Loading readiness evidence...
          </div>
        )}

        {readinessQuery.error && (
          <div className="rounded-[10px] border border-danger/60 px-3 py-2 font-mono text-xs text-danger">
            Trading readiness failed to load.
          </div>
        )}

        {readiness && (
          <div className="space-y-5">
            <section className="grid gap-3 md:grid-cols-3">
              <Metric
                label="Live trading"
                value={readiness.live_trading_allowed ? 'Allowed by API' : 'Blocked'}
                className={readiness.live_trading_allowed ? 'text-amber-200' : 'text-danger'}
              />
              <Metric
                label="Approved mode"
                value={readiness.approved_mode ?? 'none'}
                className="text-white"
              />
              <Metric
                label="Safety invariants"
                value={String(readiness.safety.invariants.length)}
                className="text-mint"
              />
            </section>

            <section className="rounded-[10px] border border-danger/45 bg-danger/[0.04] p-4">
              <div className="mb-3 flex items-center justify-between gap-3">
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-danger">
                    Blocking reasons
                  </p>
                  <h3 className="mt-1 text-sm font-semibold text-white">Real-money blockers</h3>
                </div>
                <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-gray-500">
                  {readiness.blocking_reasons.length} active
                </span>
              </div>
              <ReasonList
                items={readiness.blocking_reasons}
                emptyLabel="No top-level blocking reasons reported by the readiness API."
              />
            </section>

            <section>
              <div className="mb-3 flex items-center justify-between gap-3">
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
                    Lock checks
                  </p>
                  <h3 className="mt-1 text-sm font-semibold text-white">{readinessSummary(readiness.locks)}</h3>
                </div>
                {readinessQuery.isFetching && (
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-gray-600">
                    Refreshing
                  </span>
                )}
              </div>

              <div className="grid gap-3 lg:grid-cols-2 xl:grid-cols-3">
                {locks.map(([key, lock]) => (
                  <article
                    key={key}
                    className="rounded-[10px] border border-white/[0.08] bg-white/[0.025] p-4"
                  >
                    <div className="mb-4 flex items-start justify-between gap-3">
                      <div>
                        <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-gray-600">
                          {formatKey(key)}
                        </p>
                        <h4 className="mt-1 text-sm font-semibold text-white">{lock.label}</h4>
                      </div>
                      <span
                        className={`inline-flex items-center gap-1.5 rounded-pill border px-2 py-1 font-mono text-[10px] uppercase tracking-[0.12em] ${lockTone(lock.status)}`}
                      >
                        <span className={`h-1.5 w-1.5 rounded-full ${statusDot(lock.status)}`} />
                        {lock.status}
                      </span>
                    </div>

                    <div className="grid gap-4">
                      <FieldGrid title="Required" values={lock.required} />
                      <FieldGrid title="Observed" values={lock.observed} />
                      {lock.blocking_reasons.length > 0 && (
                        <div>
                          <p className="mb-2 font-mono text-[10px] uppercase tracking-[0.16em] text-danger">
                            Lock blockers
                          </p>
                          <ReasonList items={lock.blocking_reasons} emptyLabel="" />
                        </div>
                      )}
                    </div>
                  </article>
                ))}
              </div>
            </section>

            <section className="grid gap-3 xl:grid-cols-[minmax(0,1fr)_minmax(280px,420px)]">
              <div className="rounded-[10px] border border-white/[0.08] bg-white/[0.025] p-4">
                <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
                  Draft execution-test limits
                </p>
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {draftLimits.length === 0 ? (
                    <p className="font-mono text-xs text-gray-500">No draft limits reported.</p>
                  ) : (
                    draftLimits.map(([key, value]) => (
                      <div
                        key={key}
                        className="rounded-md border border-white/[0.07] bg-canvas/30 px-3 py-2"
                      >
                        <p className="font-mono text-[10px] uppercase tracking-[0.14em] text-gray-600">
                          {formatKey(key)}
                        </p>
                        <p className="mt-1 font-mono text-xs text-gray-200">{value}</p>
                      </div>
                    ))
                  )}
                </div>
              </div>

              <div className="rounded-[10px] border border-white/[0.08] bg-white/[0.025] p-4">
                <p className="font-mono text-[10px] uppercase tracking-[0.18em] text-gray-600">
                  Safety notes
                </p>
                <div className="mt-3 space-y-3">
                  {readiness.warnings.length > 0 && (
                    <ReasonList items={readiness.warnings} emptyLabel="" />
                  )}
                  {readiness.safety.invariants.length > 0 && (
                    <ul className="space-y-2">
                      {readiness.safety.invariants.map((item) => (
                        <li key={item} className="flex gap-2 text-sm leading-5 text-gray-400">
                          <span className="mt-2 h-1.5 w-1.5 shrink-0 rounded-full bg-mint-dim" />
                          <span>{item}</span>
                        </li>
                      ))}
                    </ul>
                  )}
                  {readiness.warnings.length === 0 && readiness.safety.invariants.length === 0 && (
                    <p className="font-mono text-xs text-gray-500">No warnings or invariants reported.</p>
                  )}
                </div>
              </div>
            </section>
          </div>
        )}
      </div>
    </div>
  );
}

function Metric({ label, value, className }: { label: string; value: string; className: string }) {
  return (
    <div className="rounded-[10px] border border-white/[0.08] bg-white/[0.025] px-4 py-3">
      <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-gray-600">{label}</p>
      <p className={`mt-1 truncate font-mono text-sm font-bold ${className}`}>{value}</p>
    </div>
  );
}
