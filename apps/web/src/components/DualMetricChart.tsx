import { useEffect, useMemo, useRef, useState } from 'react';
import type { SeriesResponse } from '../api/client';
import { computeLagAlignedPairs } from '../charts/stats';
import {
  AXIS_LABEL_STYLE,
  AXIS_LINE_STYLE,
  CHART_PALETTES,
  SPLIT_LINE_STYLE,
  TOOLTIP_STYLE,
  hexToRgba,
  prefersReducedMotion,
  verticalGradient,
  type ChartPaletteId,
} from '../charts/theme';
import { useEChart } from '../charts/useEChart';
import { useI18n } from '../i18n/LanguageProvider';
import { Canvas3DPlot, type Point3D } from './Canvas3DPlot';
import { SegmentedControl } from './SegmentedControl';
import { TrendChart } from './TrendChart';

type AssocMode = 'overlapped' | 'scatter' | 'phase3d' | 'side-by-side';

interface Props {
  seriesA: SeriesResponse;
  seriesB: SeriesResponse;
  labelA: string;
  labelB: string;
  lagDays?: number;
}

export function DualMetricChart({ seriesA, seriesB, labelA, labelB, lagDays = 0 }: Props) {
  const { t } = useI18n();
  const [mode, setMode] = useState<AssocMode>('overlapped');
  const [paletteId, setPaletteId] = useState<ChartPaletteId>('aurora');
  const [shiftByLag, setShiftByLag] = useState(false);
  const containerRef = useRef<HTMLDivElement>(null);

  const echartsActive = mode === 'overlapped' || mode === 'scatter';
  const chartRef = useEChart(containerRef, echartsActive);
  const palette = CHART_PALETTES[paletteId];
  const effectiveLag = shiftByLag ? lagDays : 0;

  const aligned = useMemo(() => {
    const mapA = new Map<string, number>();
    for (const p of seriesA.points ?? []) mapA.set(p.date, Number(p.value));
    const mapB = new Map<string, number>();
    const msPerDay = 86_400_000;
    for (const p of seriesB.points ?? []) {
      const shiftedDate =
        effectiveLag === 0
          ? p.date
          : new Date(new Date(`${p.date}T00:00:00Z`).getTime() - effectiveLag * msPerDay)
              .toISOString()
              .slice(0, 10);
      mapB.set(shiftedDate, Number(p.value));
    }
    const dates = Array.from(new Set([...mapA.keys(), ...mapB.keys()])).sort();
    return {
      dates,
      valsA: dates.map((d) => mapA.get(d) ?? null),
      valsB: dates.map((d) => mapB.get(d) ?? null),
    };
  }, [seriesA, seriesB, effectiveLag]);

  const scatterData = useMemo(
    () => computeLagAlignedPairs(seriesA.points ?? [], seriesB.points ?? [], effectiveLag),
    [seriesA, seriesB, effectiveLag],
  );

  const points3D = useMemo<Point3D[]>(() => {
    return scatterData.pairs.map((p, idx) => ({
      x: idx,
      y: p.x,
      z: p.y,
      label: p.date,
      xDisplay: p.date,
      yDisplay: `${p.x.toFixed(2)} ${seriesA.unit}`.trim(),
      zDisplay: `${p.y.toFixed(2)} ${seriesB.unit}`.trim(),
    }));
  }, [scatterData.pairs, seriesA.unit, seriesB.unit]);

  useEffect(() => {
    if (!echartsActive) return;
    const chart = chartRef.current;
    if (!chart) return;

    const anim = !prefersReducedMotion();
    const unitA = seriesA.unit ? ` (${seriesA.unit})` : '';
    const unitB = seriesB.unit ? ` (${seriesB.unit})` : '';

    if (mode === 'overlapped') {
      chart.setOption(
        {
          animation: anim,
          grid: { left: 56, right: 56, top: 44, bottom: 56 },
          legend: {
            top: 4,
            textStyle: { color: '#cbd5e1', fontSize: 12 },
          },
          tooltip: {
            trigger: 'axis',
            ...TOOLTIP_STYLE,
          },
          xAxis: {
            type: 'category',
            data: aligned.dates,
            boundaryGap: false,
            axisLine: AXIS_LINE_STYLE,
            axisLabel: AXIS_LABEL_STYLE,
          },
          yAxis: [
            {
              type: 'value',
              scale: true,
              name: seriesA.unit,
              nameTextStyle: { color: palette.primary, fontSize: 11 },
              splitLine: SPLIT_LINE_STYLE,
              axisLabel: { color: palette.primary, fontSize: 11 },
            },
            {
              type: 'value',
              scale: true,
              name: seriesB.unit,
              nameTextStyle: { color: palette.secondary, fontSize: 11 },
              splitLine: { show: false },
              axisLabel: { color: palette.secondary, fontSize: 11 },
            },
          ],
          dataZoom: [
            { type: 'inside', start: 0, end: 100 },
            {
              type: 'slider',
              height: 18,
              bottom: 6,
              start: 0,
              end: 100,
              borderColor: 'rgba(148, 163, 184, 0.16)',
              fillerColor: hexToRgba(palette.secondary, 0.14),
              textStyle: { color: '#94a3b8', fontSize: 11 },
            },
          ],
          series: [
            {
              id: 'assoc-a',
              name: `${labelA}${unitA}`,
              type: 'line',
              smooth: 0.25,
              yAxisIndex: 0,
              data: aligned.valsA,
              showSymbol: false,
              connectNulls: false,
              lineStyle: {
                width: 2.2,
                color: palette.primary,
                shadowBlur: 8,
                shadowColor: hexToRgba(palette.primary, 0.35),
              },
              itemStyle: { color: palette.primary },
              areaStyle: { color: verticalGradient(palette.primary, 0.18, 0.0) },
            },
            {
              id: 'assoc-b',
              name: `${labelB}${unitB}`,
              type: 'line',
              smooth: 0.25,
              yAxisIndex: 1,
              data: aligned.valsB,
              showSymbol: false,
              connectNulls: false,
              lineStyle: {
                width: 2.2,
                color: palette.secondary,
                type: 'dashed',
              },
              itemStyle: { color: palette.secondary },
              areaStyle: { color: verticalGradient(palette.secondary, 0.14, 0.0) },
            },
          ],
        },
        true,
      );
      return;
    }

    // Scatter + OLS Linear Fit
    const maxOrder = Math.max(1, scatterData.pairs.length - 1);
    chart.setOption(
      {
        animation: anim,
        grid: { left: 60, right: 28, top: 44, bottom: 52 },
        legend: {
          top: 4,
          textStyle: { color: '#cbd5e1', fontSize: 12 },
        },
        tooltip: {
          trigger: 'item',
          ...TOOLTIP_STYLE,
          formatter: (params: unknown) => {
            const p = params as { value?: [number, number, number, string] };
            const v = p.value;
            if (!v) return '';
            return `<strong>${v[3] ?? ''}</strong><br/>${labelA}: ${v[0].toFixed(2)} ${seriesA.unit}<br/>${labelB}: ${v[1].toFixed(2)} ${seriesB.unit}`;
          },
        },
        visualMap: {
          show: false,
          dimension: 2,
          min: 0,
          max: maxOrder,
          inRange: { color: [palette.primary, palette.tertiary, palette.secondary] },
        },
        xAxis: {
          type: 'value',
          scale: true,
          name: `${labelA}${unitA}`,
          nameLocation: 'middle',
          nameGap: 30,
          nameTextStyle: { color: '#94a3b8', fontSize: 11 },
          splitLine: SPLIT_LINE_STYLE,
          axisLine: AXIS_LINE_STYLE,
          axisLabel: AXIS_LABEL_STYLE,
        },
        yAxis: {
          type: 'value',
          scale: true,
          name: `${labelB}${unitB}`,
          nameTextStyle: { color: '#94a3b8', fontSize: 11 },
          splitLine: SPLIT_LINE_STYLE,
          axisLabel: AXIS_LABEL_STYLE,
        },
        series: [
          {
            id: 'assoc-scatter',
            name: `${labelA} ↔ ${labelB}`,
            type: 'scatter',
            symbolSize: 9,
            itemStyle: { opacity: 0.85, borderColor: 'rgba(255,255,255,0.25)', borderWidth: 1 },
            data: scatterData.pairs.map((p) => [p.x, p.y, p.order, p.date]),
          },
          ...(scatterData.olsLine.length === 2
            ? [
                {
                  id: 'assoc-ols',
                  name: t('olsFitLabel'),
                  type: 'line',
                  symbol: 'none',
                  silent: true,
                  lineStyle: { width: 2, color: palette.accent, type: 'dashed' as const },
                  data: scatterData.olsLine,
                },
              ]
            : []),
        ],
      },
      true,
    );
  }, [
    chartRef,
    echartsActive,
    mode,
    aligned,
    scatterData,
    labelA,
    labelB,
    seriesA.unit,
    seriesB.unit,
    palette,
    t,
  ]);

  if (aligned.dates.length === 0) return null;

  return (
    <div className="glass-card space-y-3 rounded-xl p-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-sm font-semibold text-white">{t('associationChartTitle')}</h2>
          <p className="text-xs text-slate-400">
            {t('associationLagNote')}: {lagDays}d)
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {lagDays !== 0 && (mode === 'overlapped' || mode === 'scatter' || mode === 'phase3d') && (
            <button
              type="button"
              aria-pressed={shiftByLag}
              onClick={() => setShiftByLag((v) => !v)}
              className={`rounded-md border px-2.5 py-1 text-xs transition-colors ${
                shiftByLag
                  ? 'border-amber-400/50 bg-amber-500/15 text-amber-200'
                  : 'border-white/[0.1] bg-white/[0.03] text-slate-300 hover:bg-white/[0.06]'
              }`}
            >
              {t('applyLagShift')} ({lagDays}d)
            </button>
          )}
          <SegmentedControl
            ariaLabel={t('associationChartTitle')}
            value={mode}
            onChange={setMode}
            options={[
              { value: 'overlapped', label: t('assocModeDual') },
              { value: 'scatter', label: t('assocModeScatter') },
              { value: 'phase3d', label: t('assocMode3D') },
              { value: 'side-by-side', label: t('assocModeSideBySide') },
            ]}
          />
          <SegmentedControl
            ariaLabel={t('chartPaletteLabel')}
            value={paletteId}
            onChange={setPaletteId}
            options={[
              { value: 'aurora', label: t('paletteAurora') },
              { value: 'ocean', label: t('paletteOcean') },
              { value: 'solar', label: t('paletteSolar') },
            ]}
          />
        </div>
      </div>

      {mode === 'overlapped' || mode === 'scatter' ? (
        <div role="img" aria-label={`${labelA} vs ${labelB}`}>
          <div ref={containerRef} className="h-[350px] w-full" aria-hidden="true" />
        </div>
      ) : mode === 'phase3d' ? (
        <Canvas3DPlot
          title={`${labelA} × ${labelB} × Time`}
          points={points3D}
          xLabel={t('chartDate')}
          yLabel={labelA}
          zLabel={labelB}
          palette={palette}
          connectPath
        />
      ) : (
        <div className="grid gap-4 lg:grid-cols-2">
          <div className="rounded-lg border border-white/[0.08] bg-[#060911]/65 p-3">
            <div className="mb-2 text-xs font-medium" style={{ color: palette.primary }}>
              {labelA} ({seriesA.unit})
            </div>
            <TrendChart
              points={seriesA.points ?? []}
              label={labelA}
              unit={seriesA.unit}
              color={palette.primary}
              heightClass="h-[260px]"
              syncGroupId="assoc-pair"
              showControls={false}
            />
          </div>
          <div className="rounded-lg border border-white/[0.08] bg-[#060911]/65 p-3">
            <div className="mb-2 text-xs font-medium" style={{ color: palette.secondary }}>
              {labelB} ({seriesB.unit})
            </div>
            <TrendChart
              points={seriesB.points ?? []}
              label={labelB}
              unit={seriesB.unit}
              color={palette.secondary}
              heightClass="h-[260px]"
              syncGroupId="assoc-pair"
              showControls={false}
            />
          </div>
        </div>
      )}
    </div>
  );
}
