import { useEffect, useMemo, useRef, useState } from 'react';
import type { PeriodComparisonResponse, SeriesPointRow } from '../api/client';
import { computeHistogram } from '../charts/stats';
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
import { SegmentedControl } from './SegmentedControl';
import { TrendChart } from './TrendChart';

type CompareMode = 'overlapped' | 'distribution' | 'side-by-side';
type WeekdayMode = 'bars3d' | 'radar' | 'polar';

interface Props {
  data: PeriodComparisonResponse;
  metricLabel: string;
  unit: string;
  days: number;
}

function buildAlignedSeries(
  seriesA: SeriesPointRow[],
  seriesB: SeriesPointRow[],
  startA: string,
  startB: string,
  days: number,
) {
  const tA = new Date(`${startA}T00:00:00Z`).getTime();
  const tB = new Date(`${startB}T00:00:00Z`).getTime();
  const msPerDay = 86_400_000;

  const mapA = new Map<number, SeriesPointRow>();
  for (const pt of seriesA) {
    const idx = Math.round((new Date(`${pt.date}T00:00:00Z`).getTime() - tA) / msPerDay) + 1;
    if (idx >= 1 && idx <= days) mapA.set(idx, pt);
  }
  const mapB = new Map<number, SeriesPointRow>();
  for (const pt of seriesB) {
    const idx = Math.round((new Date(`${pt.date}T00:00:00Z`).getTime() - tB) / msPerDay) + 1;
    if (idx >= 1 && idx <= days) mapB.set(idx, pt);
  }

  const indices = Array.from({ length: days }, (_, i) => i + 1);
  return {
    indices,
    valsA: indices.map((i) => mapA.get(i)?.value ?? null),
    valsB: indices.map((i) => mapB.get(i)?.value ?? null),
    datesA: indices.map((i) => mapA.get(i)?.date ?? ''),
    datesB: indices.map((i) => mapB.get(i)?.date ?? ''),
  };
}

export function CompareCharts({ data, metricLabel, unit, days }: Props) {
  const { t } = useI18n();
  const [mode, setMode] = useState<CompareMode>('overlapped');
  const [weekdayMode, setWeekdayMode] = useState<WeekdayMode>('bars3d');
  const [paletteId, setPaletteId] = useState<ChartPaletteId>('aurora');
  const overlapRef = useRef<HTMLDivElement>(null);
  const weekdayRef = useRef<HTMLDivElement>(null);

  const seriesA = data.series_a ?? [];
  const seriesB = data.series_b ?? [];
  const hasSeries = seriesA.length > 0 || seriesB.length > 0;
  const weekdays = data.weekday_profile ?? [];
  const hasWeekdays = weekdays.length > 0;

  const overlapChartRef = useEChart(overlapRef, hasSeries && mode !== 'side-by-side');
  const weekdayChartRef = useEChart(weekdayRef, hasWeekdays);

  const palette = CHART_PALETTES[paletteId];
  const priorColor = palette.accent;
  const recentColor = palette.primary;

  const aligned = useMemo(
    () => buildAlignedSeries(seriesA, seriesB, data.period_a_start, data.period_b_start, days),
    [seriesA, seriesB, data.period_a_start, data.period_b_start, days],
  );

  const distShift = useMemo(() => {
    const allVals = [...seriesA, ...seriesB]
      .map((p) => Number(p.value))
      .filter((v) => Number.isFinite(v));
    const overall = computeHistogram(allVals, 10);
    const countsA = new Array<number>(overall.edges.length).fill(0);
    const countsB = new Array<number>(overall.edges.length).fill(0);
    const place = (val: number, arr: number[]) => {
      for (let i = 0; i < overall.edges.length; i++) {
        const [lo, hi] = overall.edges[i];
        if ((val >= lo && val < hi) || (i === overall.edges.length - 1 && val >= lo && val <= hi)) {
          arr[i] += 1;
          return;
        }
      }
    };
    for (const p of seriesA) if (Number.isFinite(Number(p.value))) place(Number(p.value), countsA);
    for (const p of seriesB) if (Number.isFinite(Number(p.value))) place(Number(p.value), countsB);
    return { labels: overall.labels, countsA, countsB };
  }, [seriesA, seriesB]);

  useEffect(() => {
    if (!hasSeries || mode === 'side-by-side') return;
    const chart = overlapChartRef.current;
    if (!chart) return;

    const anim = !prefersReducedMotion();
    const priorName = `${t('priorPeriod')} (${data.period_a_start} – ${data.period_a_end})`;
    const recentName = `${t('recentPeriod')} (${data.period_b_start} – ${data.period_b_end})`;

    if (mode === 'overlapped') {
      chart.setOption(
        {
          animation: anim,
          grid: { left: 56, right: 24, top: 44, bottom: 34 },
          legend: {
            top: 4,
            textStyle: { color: '#cbd5e1', fontSize: 12 },
          },
          tooltip: {
            trigger: 'axis',
            ...TOOLTIP_STYLE,
            formatter: (params: unknown) => {
              const items = Array.isArray(params) ? params : [];
              if (items.length === 0) return '';
              const idx = Number((items[0] as { dataIndex?: number }).dataIndex ?? 0);
              const lines = [`<strong>${t('dayIndexLabel')} ${idx + 1}</strong>`];
              for (const item of items) {
                const p = item as { seriesIndex?: number; seriesName?: string; value?: unknown };
                const val = p.value == null ? '—' : `${Number(p.value).toFixed(2)} ${unit}`;
                const dt = p.seriesIndex === 0 ? aligned.datesA[idx] : aligned.datesB[idx];
                const dateTag = dt ? ` (${dt})` : '';
                lines.push(`${p.seriesName ?? ''}${dateTag}: <strong>${val}</strong>`);
              }
              return lines.join('<br/>');
            },
          },
          xAxis: {
            type: 'category',
            data: aligned.indices.map((i) => `${t('dayIndexLabel')} ${i}`),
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
          series: [
            {
              id: 'cmp-prior',
              name: priorName,
              type: 'line',
              smooth: 0.25,
              data: aligned.valsA,
              showSymbol: false,
              connectNulls: false,
              lineStyle: { width: 2, color: priorColor, type: 'dashed' },
              itemStyle: { color: priorColor },
              areaStyle: { color: verticalGradient(priorColor, 0.16, 0.01) },
              markLine:
                data.median_a != null
                  ? {
                      silent: true,
                      symbol: 'none',
                      lineStyle: { color: priorColor, opacity: 0.5, type: 'dotted' },
                      label: {
                        formatter: `${t('medianLabel')}: ${data.median_a.toFixed(1)}`,
                        color: priorColor,
                      },
                      data: [{ yAxis: data.median_a }],
                    }
                  : undefined,
            },
            {
              id: 'cmp-recent',
              name: recentName,
              type: 'line',
              smooth: 0.25,
              data: aligned.valsB,
              showSymbol: false,
              connectNulls: false,
              lineStyle: {
                width: 2.6,
                color: recentColor,
                shadowBlur: 10,
                shadowColor: hexToRgba(recentColor, 0.4),
              },
              itemStyle: { color: recentColor },
              areaStyle: { color: verticalGradient(recentColor, 0.24, 0.01) },
              markLine:
                data.median_b != null
                  ? {
                      silent: true,
                      symbol: 'none',
                      lineStyle: { color: recentColor, opacity: 0.55, type: 'dotted' },
                      label: {
                        formatter: `${t('medianLabel')}: ${data.median_b.toFixed(1)}`,
                        color: recentColor,
                      },
                      data: [{ yAxis: data.median_b }],
                    }
                  : undefined,
            },
          ],
        },
        true,
      );
      return;
    }

    // Distribution Shift (overlaid grouped histogram)
    chart.setOption(
      {
        animation: anim,
        grid: { left: 52, right: 24, top: 44, bottom: 48 },
        legend: {
          top: 4,
          textStyle: { color: '#cbd5e1', fontSize: 12 },
        },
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
          data: distShift.labels,
          axisLine: AXIS_LINE_STYLE,
          axisLabel: { ...AXIS_LABEL_STYLE, rotate: distShift.labels.length > 7 ? 20 : 0 },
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
            id: 'dist-prior',
            name: priorName,
            type: 'bar',
            barMaxWidth: 26,
            itemStyle: {
              borderRadius: [4, 4, 0, 0],
              color: verticalGradient(priorColor, 0.85, 0.3),
            },
            data: distShift.countsA,
          },
          {
            id: 'dist-recent',
            name: recentName,
            type: 'bar',
            barMaxWidth: 26,
            itemStyle: {
              borderRadius: [4, 4, 0, 0],
              color: verticalGradient(recentColor, 0.9, 0.32),
            },
            data: distShift.countsB,
          },
        ],
      },
      true,
    );
  }, [overlapChartRef, hasSeries, mode, aligned, distShift, data, unit, priorColor, recentColor, t]);

  useEffect(() => {
    if (!hasWeekdays) return;
    const chart = weekdayChartRef.current;
    if (!chart) return;

    const anim = !prefersReducedMotion();
    const labels = weekdays.map((w) => String(w.weekday));
    const medians = weekdays.map((w) => (typeof w.median === 'number' ? w.median : null));

    if (weekdayMode === 'bars3d') {
      chart.setOption(
        {
          animation: anim,
          grid: { left: 54, right: 20, top: 28, bottom: 32 },
          tooltip: {
            trigger: 'axis',
            ...TOOLTIP_STYLE,
            formatter: (params: unknown) => {
              const first = (Array.isArray(params) ? params[0] : params) as { dataIndex?: number };
              const idx = first?.dataIndex ?? 0;
              const row = weekdays[idx];
              if (!row) return '';
              const med = typeof row.median === 'number' ? row.median.toFixed(2) : '—';
              const iqr = typeof row.iqr === 'number' ? row.iqr.toFixed(2) : '—';
              return `<strong>${String(row.weekday)}</strong><br/>${t('medianLabel')}: ${med} ${unit}<br/>IQR: ${iqr} · n=${String(row.count)}`;
            },
          },
          xAxis: {
            type: 'category',
            data: labels,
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
              id: 'wk-3d',
              name: `${metricLabel} (${t('medianLabel')})`,
              data: medians,
              color: palette.secondary,
            }),
          ],
        },
        true,
      );
      return;
    }

    if (weekdayMode === 'radar') {
      const nums = medians.filter((v): v is number => v !== null && Number.isFinite(v));
      const maxVal = nums.length ? Math.max(...nums) * 1.12 : 100;
      const minVal = nums.length ? Math.max(0, Math.min(...nums) * 0.78) : 0;
      chart.setOption(
        {
          animation: anim,
          tooltip: {
            ...TOOLTIP_STYLE,
          },
          radar: {
            radius: '68%',
            indicator: labels.map((name) => ({ name, min: minVal, max: maxVal })),
            axisName: { color: '#cbd5e1', fontSize: 11 },
            splitLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.14)' } },
            splitArea: { areaStyle: { color: ['rgba(255,255,255,0.015)', 'rgba(255,255,255,0.03)'] } },
            axisLine: { lineStyle: { color: 'rgba(148, 163, 184, 0.2)' } },
          },
          series: [
            {
              id: 'wk-radar',
              type: 'radar',
              data: [
                {
                  value: medians.map((v) => v ?? 0),
                  name: `${metricLabel} (${t('medianLabel')})`,
                  lineStyle: { width: 2.4, color: palette.primary },
                  itemStyle: { color: palette.primary },
                  areaStyle: { color: hexToRgba(palette.primary, 0.25) },
                },
              ],
            },
          ],
        },
        true,
      );
      return;
    }

    // Polar Bars
    chart.setOption(
      {
        animation: anim,
        tooltip: {
          trigger: 'item',
          ...TOOLTIP_STYLE,
          valueFormatter: (val: unknown) =>
            val == null ? '—' : `${Number(val).toFixed(2)}${unit ? ` ${unit}` : ''}`,
        },
        polar: { radius: ['18%', '76%'] },
        angleAxis: {
          type: 'category',
          data: labels,
          startAngle: 90,
          axisLine: AXIS_LINE_STYLE,
          axisLabel: { color: '#cbd5e1', fontSize: 11 },
        },
        radiusAxis: {
          splitLine: SPLIT_LINE_STYLE,
          axisLabel: { color: '#64748b', fontSize: 10 },
        },
        series: [
          {
            id: 'wk-polar',
            type: 'bar',
            coordinateSystem: 'polar',
            roundCap: true,
            itemStyle: {
              color: verticalGradient(palette.tertiary, 0.92, 0.4),
            },
            data: medians,
          },
        ],
      },
      true,
    );
  }, [weekdayChartRef, hasWeekdays, weekdays, weekdayMode, metricLabel, unit, palette, t]);

  return (
    <div className="space-y-4">
      {hasSeries && (
        <div className="glass-card space-y-3 rounded-xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-semibold text-white">
              {t('compareChartTitle')} — {metricLabel}
            </h2>
            <div className="flex flex-wrap items-center gap-2">
              <SegmentedControl
                ariaLabel={t('compareChartTitle')}
                value={mode}
                onChange={setMode}
                options={[
                  { value: 'overlapped', label: t('compareModeRibbon') },
                  { value: 'distribution', label: t('compareModeDistribution') },
                  { value: 'side-by-side', label: t('viewSideBySide') },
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

          {mode !== 'side-by-side' ? (
            <div role="img" aria-label={`${t('compareChartTitle')}: ${metricLabel}`}>
              <div ref={overlapRef} className="h-[330px] w-full" aria-hidden="true" />
            </div>
          ) : (
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="rounded-lg border border-white/[0.08] bg-[#060911]/65 p-3">
                <div className="mb-2 text-xs font-medium" style={{ color: priorColor }}>
                  {t('priorPeriod')} ({data.period_a_start} – {data.period_a_end})
                </div>
                <TrendChart
                  points={seriesA}
                  label={t('priorPeriod')}
                  unit={unit}
                  color={priorColor}
                  heightClass="h-[250px]"
                  showControls={false}
                />
              </div>
              <div className="rounded-lg border border-white/[0.08] bg-[#060911]/65 p-3">
                <div className="mb-2 text-xs font-medium" style={{ color: recentColor }}>
                  {t('recentPeriod')} ({data.period_b_start} – {data.period_b_end})
                </div>
                <TrendChart
                  points={seriesB}
                  label={t('recentPeriod')}
                  unit={unit}
                  color={recentColor}
                  heightClass="h-[250px]"
                  showControls={false}
                />
              </div>
            </div>
          )}
        </div>
      )}

      {hasWeekdays && (
        <div className="glass-card rounded-xl p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-semibold text-white">{t('compareWeekdayChartTitle')}</h2>
            <SegmentedControl
              ariaLabel={t('compareWeekdayChartTitle')}
              value={weekdayMode}
              onChange={setWeekdayMode}
              options={[
                { value: 'bars3d', label: t('weekdayMode3D') },
                { value: 'radar', label: t('weekdayModeRadar') },
                { value: 'polar', label: t('weekdayModePolar') },
              ]}
            />
          </div>
          <div role="img" aria-label={t('compareWeekdayChartTitle')}>
            <div ref={weekdayRef} className="mt-2 h-[260px] w-full" aria-hidden="true" />
          </div>
        </div>
      )}
    </div>
  );
}
