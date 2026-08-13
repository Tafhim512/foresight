export interface CurrencyFormatOptions {
  currency: string;
  compact?: boolean;
}

const CURRENCY_SYMBOLS: Record<string, string> = {
  BDT: "Tk",
  USD: "$",
  EUR: "EUR ",
  GBP: "GBP ",
};

export function currencySymbol(currency: string): string {
  return CURRENCY_SYMBOLS[currency] || `${currency} `;
}

export function formatMoney(value: number, opts: CurrencyFormatOptions): string {
  const sym = currencySymbol(opts.currency);
  const abs = Math.abs(value);
  if (opts.compact === false) return `${sym}${value.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
  if (abs >= 1_000_000_000) return `${sym}${(value / 1_000_000_000).toFixed(2)}B`;
  if (abs >= 1_000_000) return `${sym}${(value / 1_000_000).toFixed(2)}M`;
  if (abs >= 1_000) return `${sym}${(value / 1_000).toFixed(1)}K`;
  return `${sym}${value.toFixed(0)}`;
}

export function formatNumber(value: number, digits = 0): string {
  return value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatPercent(fraction: number, digits = 1): string {
  return `${(fraction * 100).toFixed(digits)}%`;
}

export function formatHours(hours: number): string {
  if (hours >= 24) return `${(hours / 24).toFixed(1)} d`;
  return `${hours.toFixed(1)} h`;
}

export function formatDeltaPct(pct: number): string {
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

export function formatSignedMoney(value: number, opts: CurrencyFormatOptions): string {
  const s = formatMoney(Math.abs(value), opts);
  return value < 0 ? `-${s}` : `+${s}`;
}
