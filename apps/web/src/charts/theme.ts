import { echarts } from './echarts';

export type ChartPaletteId = 'aurora' | 'ocean' | 'solar';

export interface ChartPalette {
  id: ChartPaletteId;
  primary: string;
  secondary: string;
  tertiary: string;
  accent: string;
  heatRamp: [string, string, string, string, string];
  seriesList: [string, string, string, string];
}

export const CHART_PALETTES: Record<ChartPaletteId, ChartPalette> = {
  aurora: {
    id: 'aurora',
    primary: '#38bdf8',
    secondary: '#a78bfa',
    tertiary: '#2dd4bf',
    accent: '#fbbf24',
    heatRamp: ['#0b1120', '#1e3a8a', '#0284c7', '#2dd4bf', '#a78bfa'],
    seriesList: ['#38bdf8', '#a78bfa', '#2dd4bf', '#fbbf24'],
  },
  ocean: {
    id: 'ocean',
    primary: '#2dd4bf',
    secondary: '#60a5fa',
    tertiary: '#818cf8',
    accent: '#f59e0b',
    heatRamp: ['#0b1120', '#134e4a', '#0d9488', '#38bdf8', '#93c5fd'],
    seriesList: ['#2dd4bf', '#60a5fa', '#818cf8', '#f59e0b'],
  },
  solar: {
    id: 'solar',
    primary: '#fbbf24',
    secondary: '#38bdf8',
    tertiary: '#c084fc',
    accent: '#2dd4bf',
    heatRamp: ['#0b1120', '#78350f', '#d97706', '#fbbf24', '#fde68a'],
    seriesList: ['#fbbf24', '#38bdf8', '#c084fc', '#2dd4bf'],
  },
};

export const TOOLTIP_STYLE = {
  backgroundColor: 'rgba(11, 17, 32, 0.94)',
  borderColor: 'rgba(148, 163, 184, 0.25)',
  borderWidth: 1,
  textStyle: { color: '#f1f5f9', fontSize: 12 },
  extraCssText: 'backdrop-filter: blur(8px); box-shadow: 0 12px 28px -8px rgba(0, 0, 0, 0.7);',
};

export const AXIS_LINE_STYLE = { lineStyle: { color: 'rgba(148, 163, 184, 0.24)' } };
export const SPLIT_LINE_STYLE = { lineStyle: { color: 'rgba(148, 163, 184, 0.10)', type: 'dashed' as const } };
export const AXIS_LABEL_STYLE = { color: '#94a3b8', fontSize: 11 };

export function prefersReducedMotion(): boolean {
  if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return false;
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

export function hexToRgba(hex: string, alpha: number): string {
  const clean = hex.replace('#', '');
  const full = clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean;
  const num = Number.parseInt(full, 16);
  const r = (num >> 16) & 255;
  const g = (num >> 8) & 255;
  const b = num & 255;
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

export function shadeHex(hex: string, delta: number): string {
  const clean = hex.replace('#', '');
  const full = clean.length === 3 ? clean.split('').map((c) => c + c).join('') : clean;
  const num = Number.parseInt(full, 16);
  const clamp = (v: number) => Math.max(0, Math.min(255, v));
  const r = clamp(((num >> 16) & 255) + delta);
  const g = clamp(((num >> 8) & 255) + delta);
  const b = clamp((num & 255) + delta);
  return `#${((1 << 24) + (r << 16) + (g << 8) + b).toString(16).slice(1)}`;
}

export function verticalGradient(hex: string, topAlpha = 0.35, bottomAlpha = 0.02) {
  return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
    { offset: 0, color: hexToRgba(hex, topAlpha) },
    { offset: 1, color: hexToRgba(hex, bottomAlpha) },
  ]);
}

interface CustomApiLike {
  value: (dim: number) => number;
  coord: (val: [number, number]) => [number, number];
  size: (val: [number, number]) => [number, number];
}

export function buildIsometricBarSeries(opts: {
  id: string;
  name: string;
  data: Array<number | null>;
  color: string;
}) {
  const leftTop = shadeHex(opts.color, 18);
  const leftBottom = shadeHex(opts.color, -38);
  const rightTop = shadeHex(opts.color, -24);
  const rightBottom = shadeHex(opts.color, -78);
  const capColor = shadeHex(opts.color, 44);

  return {
    id: opts.id,
    name: opts.name,
    type: 'custom' as const,
    universalTransition: true,
    data: opts.data,
    renderItem: (_params: unknown, rawApi: unknown) => {
      const api = rawApi as CustomApiLike;
      const idx = api.value(0);
      const val = api.value(1);
      if (!Number.isFinite(val)) return null;

      const topPt = api.coord([idx, val]);
      const basePt = api.coord([idx, 0]);
      const catWidth = api.size([1, 0])[0];
      const halfW = Math.max(4, Math.min(18, catWidth * 0.28));
      const depth = Math.max(3, Math.min(9, halfW * 0.48));
      const x = topPt[0];
      const yTop = topPt[1];
      const yBase = basePt[1];
      if (yBase <= yTop) return null;

      return {
        type: 'group',
        children: [
          {
            type: 'polygon',
            shape: {
              points: [
                [x - halfW, yTop],
                [x, yTop + depth],
                [x, yBase + depth],
                [x - halfW, yBase],
              ],
            },
            style: {
              fill: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: leftTop },
                { offset: 1, color: leftBottom },
              ]),
            },
          },
          {
            type: 'polygon',
            shape: {
              points: [
                [x, yTop + depth],
                [x + halfW, yTop],
                [x + halfW, yBase],
                [x, yBase + depth],
              ],
            },
            style: {
              fill: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
                { offset: 0, color: rightTop },
                { offset: 1, color: rightBottom },
              ]),
            },
          },
          {
            type: 'polygon',
            shape: {
              points: [
                [x, yTop - depth],
                [x + halfW, yTop],
                [x, yTop + depth],
                [x - halfW, yTop],
              ],
            },
            style: {
              fill: capColor,
            },
          },
        ],
      };
    },
  };
}
