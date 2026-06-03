export function formatProbabilityPrice(value: number | null | undefined): string {
  if (value === null || value === undefined || value <= 0) return '–';
  const cents = value * 100;
  if (cents < 0.5) return `${cents.toFixed(2)}¢`;
  return `${cents.toFixed(0)}¢`;
}
