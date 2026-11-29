export type Lang = 'en' | 'es';

export function formatNumber(v: unknown, digits: number, lang: Lang): string {
  return typeof v === 'number' && Number.isFinite(v)
    ? new Intl.NumberFormat(lang === 'es' ? 'es-ES' : 'en-GB', {
        minimumFractionDigits: digits,
        maximumFractionDigits: digits,
      }).format(v)
    : '-';
}
