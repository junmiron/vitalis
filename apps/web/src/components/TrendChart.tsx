import { useEffect, useMemo, useRef, useState } from 'react';
import type { SeriesPointRow } from '../api/schema.generated';
import { computeHistogram, computeRollingBand, downsamplePoints } from '../charts/stats';
import {
  AXIS_LABEL_STYLE,
  AXIS_LINE_STYLE,
  CHART_PALETTES,
  SPLIT_LINE_STYLE,
  TOOLTIP_STYLE,
  buildIsometricBarSeries,
  hexToRgba,
  prefersReducedMotion,
  verticalGradient,
  type ChartPaletteId,
} from '../charts/theme';
import { useEChart } from '../charts/useEChart';
import { useI18n } from '../i18n/LanguageProvider';
import { formatNumber } from '../lib/format';
import { SegmentedControl } from './SegmentedControl';

type TrendMode = 'trajectory' | 'bars3d' | 'histogram' | 'calendar';

interface Props {
  points: SeriesPointRow[];
  label: string;
  unit: string;
  color?: string;
  heightClass?: string;
  syncGroupId?: string;
  showControls?: boolean;
}

export function TrendChart({
  points,
  label,
  unit,
  color,
  heightClass = 'h-[350px]',
  syncGroupId,
  showControls = true,
}: Props) {
  const { t, lang } = useI18n();
  const containerRef = useRef<HTMLDivElement>(null);
  const [mode, setMode] = useState<TrendMode>('trajectory');
  const [paletteId, setPaletteId] = useState<ChartPaletteId>('aurora');
  const [zoom, setZoom] = useState({ start: 0, end: 100 });

  const chartRef = useEChart(containerRef, points.length > 0, {
    syncGroupId,
    onDataZoom: (start, end) => setZoom({ start, end }),
  });

  const palette = CHART_PALETTES[paletteId];
  const primaryColor = color ?? palette.primary;

  const rolling = useMemo(() => computeRollingBand(points, 7), [points]);
  const downsampled = useMemo(() => downsamplePoints(points, 45), [points]);
  const histogram = useMemo(
    () =>
      computeHistogram(
        points.map((p) => Number(p.value)).filter((v) => Number.isFinite(v)),
      ),
    [points],
  );

  useEffect(() => {
    setZoom({ start: 0, end: 100 });
    const chart = chartRef.current;
    if (!chart || points.length === 0) return;

    const anim = !prefersReducedMotion();
    const dates = points.map((p) => p.date);
    const values = points.map((p) => (p.value == null ? null : Number(p.value)));

    if (mode === 'trajectory') {
      chart.setOption(
        {
          animation: anim,
          grid: { left: 56, right: 20, top: 38, bottom: 58 },
          legend: {
            top: 2,
            textStyle: { color: '#cbd5e1', fontSize: 11 },
          },
          tooltip: {
            trigger: 'axis',
            ...TOOLTIP_STYLE,
            valueFormatter: (val: unknown) =>
              val == null ? '-' : `${formatNumber(Number(val), 2, lang)}${unit ? ` ${unit}` : ''}`,
          },
          xAxis: {
            type: 'category',
            data: dates,
            boundaryGap: false,
            axisLine: AXIS_LINE_STYLE,
            axisLabel: AXIS_LABEL_STYLE,
          },
          yAxis: {
            type: 'value',
            scale: true,
            name: unit,
            nameTextStyle: { color: '#94a3b8', fontSize: 11 },
            splitLine: SPLIT_LINE_STYLE,
            axisLabel: AXIS_LABEL_STYLE,
          },
          dataZoom: [
            { type: 'inside', start: 0, end: 100 },
            {
              type: 'slider',
              height: 18,
              bottom: 6,
              start: 0,
              end: 100,
              borderColor: 'rgba(148, 163, 184, 0.16)',
              fillerColor: hexToRgba(primaryColor, 0.16),
              textStyle: { color: '#94a3b8', fontSize: 11 },
            },
          ],
          series: [
            {
              id: 'band-base',
              name: t('bandLabel'),
              type: 'line',
              stack: 'sigma-band',
              symbol: 'none',
              silent: true,
              lineStyle: { opacity: 0 },
              areaStyle: { opacity: 0 },
              tooltip: { show: false },
              data: rolling.lowerBand,
            },
            {
              id: 'band-span',
              name: t('bandLabel'),
              type: 'line',
              stack: 'sigma-band',
              symbol: 'none',
              silent: true,
              lineStyle: { opacity: 0 },
              areaStyle: { color: hexToRgba(palette.secondary, 0.14) },
              tooltip: { show: false },
              data: rolling.bandSpan,
            },
            {
              id: 'raw-series',
              name: `${label} (${t('observedRawLabel')})`,
              type: 'line',
              data: values,
              showSymbol: points.length <= 45,
              symbolSize: 5,
              sampling: 'lttb',
              connectNulls: false,
              lineStyle: { width: 1.4, color: hexToRgba(primaryColor, 0.45) },
              itemStyle: { color: primaryColor },
              markPoint:
                rolling.outliers.length > 0 && rolling.outliers.length <= 12
                  ? {
                      symbol: 'diamond',
                      symbolSize: 10,
                      itemStyle: { color: palette.accent, borderColor: '#060911', borderWidth: 1 },
                      label: { show: false },
                      data: rolling.outliers.map((o) => ({
                        name: t('outlierLabel'),
                        coord: [o.date, o.value],
                        value: o.value,
                      })),
                    }
                  : undefined,
            },
            {
              id: 'rolling-mean',
              name: t('rollingMeanLabel'),
              type: 'line',
              smooth: 0.35,
              showSymbol: false,
              universalTransition: true,
              data: rolling.rollingMean,
              lineStyle: {
                width: 2.6,
                color: primaryColor,
                shadowBlur: 10,
                shadowColor: hexToRgba(primaryColor, 0.45),
              },
              itemStyle: { color: primaryColor },
              areaStyle: { color: verticalGradient(primaryColor, 0.28, 0.01) },
            },
          ],
        },
        true,
      );
      return;
    }

    if (mode === 'bars3d') {
      const barDates = downsampled.map((p) => p.date);
      const barVals = downsampled.map((p) => (p.value == null ? null : Number(p.value)));
      chart.setOption(
        {
          animation: anim,
          grid: { left: 56, right: 20, top: 32, bottom: 38 },
          tooltip: {
            trigger: 'axis',
            ...TOOLTIP_STYLE,
            valueFormatter: (val: unknown) =>
              val == null ? '-' : `${formatNumber(Number(val), 2, lang)}${unit ? ` ${unit}` : ''}`,
          },
          xAxis: {
            type: 'category',
            data: barDates,
            axisLine: AXIS_LINE_STYLE,
            axisLabel: AXIS_LABEL_STYLE,
          },
          yAxis: {
            type: 'value',
            name: unit,
            nameTextStyle: { color: '#94a3b8', fontSize: 11 },
            splitLine: SPLIT_LINE_STYLE,
            axisLabel: AXIS_LABEL_STYLE,
          },
          series: [
            buildIsometricBarSeries({
              id: 'rolling-mean',
              name: label,
              data: barVals,
              color: primaryColor,
            }),
          ],
        },
        true,
      );
      return;
    }

    if (mode === 'histogram') {
      chart.setOption(
        {
          animation: anim,
          grid: { left: 52, right: 20, top: 36, bottom: 48 },
          tooltip: {
            trigger: 'axis',
            ...TOOLTIP_STYLE,
            valueFormatter: (val: unknown) => `${val ?? 0} ${t('frequencyLabel')}`,
          },
          xAxis: {
            type: 'category',
            name: unit,
            nameLocation: 'middle',
            nameGap: 30,
            nameTextStyle: { color: '#94a3b8', fontSize: 11 },
            data: histogram.labels,
            axisLine: AXIS_LINE_STYLE,
            axisLabel: { ...AXIS_LABEL_STYLE, rotate: histogram.labels.length > 8 ? 22 : 0 },
          },
          yAxis: {
            type: 'value',
            name: t('frequencyLabel'),
            nameTextStyle: { color: '#94a3b8', fontSize: 11 },
            splitLine: SPLIT_LINE_STYLE,
            axisLabel: AXIS_LABEL_STYLE,
          },
          series: [
            {
              id: 'hist-bars',
              name: label,
              type: 'bar',
              universalTransition: true,
              barMaxWidth: 42,
              itemStyle: {
                borderRadius: [5, 5, 0, 0],
                color: verticalGradient(primaryColor, 0.92, 0.35),
              },
              data: histogram.counts,
            },
          ],
        },
        true,
      );
      return;
    }

    // Calendar Heatmap
    const firstDate = dates[0];
    const lastDate = dates[dates.length - 1];
    const validVals = values.filter((v): v is number => v !== null && Number.isFinite(v));
    const minVal = validVals.length ? Math.min(...validVals) : 0;
    const maxVal = validVals.length ? Math.max(...validVals) : 1;

    chart.setOption(
      {
        animation: anim,
        tooltip: {
          ...TOOLTIP_STYLE,
          formatter: (params: unknown) => {
            const p = params as { value?: [string, number] };
            const d = p.value?.[0] ?? '';
            const v = p.value?.[1];
            return `${d}: <strong>${v != null ? formatNumber(v, 2, lang) : '-'} ${unit}</strong>`;
          },
        },
        visualMap: {
          min: minVal,
          max: maxVal === minVal ? minVal + 1 : maxVal,
          orient: 'horizontal',
          left: 'center',
          bottom: 4,
          textStyle: { color: '#94a3b8', fontSize: 11 },
          inRange: { color: palette.heatRamp },
        },
        calendar: {
          top: 34,
          left: 34,
          right: 18,
          bottom: 46,
          cellSize: ['auto', 18],
          range: firstDate === lastDate ? firstDate.slice(0, 7) : [firstDate, lastDate],
          splitLine: { show: true, lineStyle: { color: 'rgba(148, 163, 184, 0.25)', width: 1 } },
          itemStyle: { color: '#0b1120', borderColor: 'rgba(255, 255, 255, 0.06)', borderWidth: 1 },
          yearLabel: { color: '#cbd5e1', fontSize: 11 },
          monthLabel: { color: '#94a3b8', fontSize: 11 },
          dayLabel: { color: '#64748b', fontSize: 10 },
        },
        series: [
          {
            id: 'cal-heat',
            type: 'heatmap',
            coordinateSystem: 'calendar',
            data: points
              .filter((p) => p.value != null && Number.isFinite(Number(p.value)))
              .map((p) => [p.date, Number(p.value)]),
          },
        ],
      },
      true,
    );
  }, [chartRef, points, downsampled, rolling, histogram, label, unit, mode, primaryColor, palette, t]);

  function applyZoom(start: number, end: number) {
    const next = { start: Math.max(0, Math.min(100, start)), end: Math.max(0, Math.min(100, end)) };
    setZoom(next);
    chartRef.current?.dispatchAction({ type: 'dataZoom', start: next.start, end: next.end });
  }

  function zoomBy(factor: number) {
    const width = Math.max(5, Math.min(100, (zoom.end - zoom.start) * factor));
    const center = (zoom.start + zoom.end) / 2;
    applyZoom(center - width / 2, center + width / 2);
  }

  const first = points[0];
  const last = points[points.length - 1];
  const summary = first
    ? `${label}: ${first.date} – ${last?.date ?? first.date}, ${points.length} ${t('chartPoints')}`
    : `${label}: ${t('chartNoData')}`;

  return (
    <div className="space-y-3">
      {showControls && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedControl
              ariaLabel={label}
              value={mode}
              onChange={setMode}
              options={[
                { value: 'trajectory', label: t('chartModeTrajectory') },
                { value: 'bars3d', label: t('chartMode3DBars') },
                { value: 'histogram', label: t('chartModeHistogram') },
                { value: 'calendar', label: t('chartModeCalendar') },
              ]}
            />
            {!color && (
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
            )}
          </div>
          {mode === 'trajectory' && (
            <div className="flex gap-1.5">
              <button
                type="button"
                onClick={() => zoomBy(0.5)}
                className="rounded-md border border-white/[0.1] bg-white/[0.03] px-2 py-1 text-xs text-slate-300 hover:bg-white/[0.08]"
              >
                {t('chartZoomIn')}
              </button>
              <button
                type="button"
                onClick={() => zoomBy(2)}
                className="rounded-md border border-white/[0.1] bg-white/[0.03] px-2 py-1 text-xs text-slate-300 hover:bg-white/[0.08]"
              >
                {t('chartZoomOut')}
              </button>
              <button
                type="button"
                onClick={() => applyZoom(0, 100)}
                className="rounded-md border border-white/[0.1] bg-white/[0.03] px-2 py-1 text-xs text-slate-300 hover:bg-white/[0.08]"
              >
                {t('chartZoomReset')}
              </button>
            </div>
          )}
        </div>
      )}

      <div role="img" aria-label={summary}>
        <div ref={containerRef} className={`${heightClass} w-full`} aria-hidden="true" />
      </div>

      {first && (
        <details className="mt-1">
          <summary className="cursor-pointer text-xs text-slate-400 hover:text-slate-200">
            {label} — {t('chartDataTable')} ({points.length})
          </summary>
          <div className="mt-2 max-h-48 overflow-auto rounded-lg border border-white/[0.07]">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="sticky top-0 bg-[#0b1120]">
                <tr>
                  <th scope="col" className="px-3 py-1.5">
                    {t('chartDate')}
                  </th>
                  <th scope="col" className="px-3 py-1.5">
                    {unit}
                  </th>
                </tr>
              </thead>
              <tbody>
                {points.map((p) => (
                  <tr key={p.date} className="border-t border-white/[0.05]">
                    <td className="px-3 py-1 whitespace-nowrap">{p.date}</td>
                    <td className="px-3 py-1 tabular-nums">{p.value ?? '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </div>
  );
}
