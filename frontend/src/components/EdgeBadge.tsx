interface Props {
  direction: 'YES' | 'NO' | 'NONE';
  edge: number;
}

export function EdgeBadge({ direction, edge }: Props) {
  const pct = (Math.abs(edge) * 100).toFixed(1);

  if (direction === 'YES') {
    return (
      <span className="inline-flex items-center px-3 py-1 rounded-pill bg-mint text-canvas font-mono text-sm font-bold uppercase tracking-wider">
        YES +{pct}%
      </span>
    );
  }
  if (direction === 'NO') {
    return (
      <span className="inline-flex items-center px-3 py-1 rounded-pill bg-ultraviolet text-white font-mono text-sm font-bold uppercase tracking-wider">
        NO -{pct}%
      </span>
    );
  }
  return (
    <span className="inline-flex items-center px-3 py-1 rounded-pill bg-slate text-gray-400 font-mono text-sm font-bold uppercase tracking-wider">
      SKIP
    </span>
  );
}
