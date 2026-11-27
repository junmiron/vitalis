import { useEffect, useRef, useState } from 'react';
import * as echarts from 'echarts/core';
import { LineChart } from 'echarts/charts';
import { DataZoomComponent, GridComponent, TooltipComponent } from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';
import type { SeriesPointRow } from '../api/schema.generated';
import { useI18n } from '../i18n/LanguageProvider';

echarts.use([LineChart, GridComponent, TooltipComponent, DataZoomComponent, CanvasRenderer]);

type ChartInstance = ReturnType<typeof echarts.init>;

interface Props {
  points: SeriesPointRow[];
  label: string;
  unit: string;
}

export function TrendChart({ points, label, unit }: Props) {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<ChartInstance | null>(null);
  const [zoom, setZoom] = useState({ start: 0, end: 100 });

  useEffect(() => {
    if (!containerRef.current) return;
    const chart = echarts.init(containerRef.current, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    const onResize = () => chart.resize();
    const onZoom = (evt: unknown) => {
      const payload = evt as { start?: number; end?: number; batch?: Array<{ start?: number; end?: number }> };
      const first = payload.batch?.[0] ?? payload;
      if (typeof first.start === 'number' && typeof first.end === 'number') {
        setZoom({ start: first.start, end: first.end });
      }
    };
    chart.on('datazoom', onZoom);
    window.addEventListener('resize', onResize);
    return () => {
      window.removeEventListener('resize', onResize);
      chart.off('datazoom', onZoom);
      chart.dispose();
      chartRef.current = null;
    };
  }, []);

  useEffect(() => {
    setZoom({ start: 0, end: 100 });
    const chart = chartRef.current;
    if (!chart) return;
    const dates = points.map((p) => p.date);
    const values = points.map((p) => (p.value == null ? null : Number(p.value)));

    chart.setOption({
      grid: { left: 52, right: 16, top: 28, bottom: 56 },
      tooltip: {
        trigger: 'axis',
        backgroundColor: '#0f172a',
        borderColor: '#334155',
        textStyle: { color: '#f8fafc', fontSize: 12 },
        valueFormatter: (value: unknown) =>
          value == null ? '—' : `${Number(value).toFixed(2)}${unit ? ` ${unit}` : ''}`,
      },
      xAxis: {
        type: 'category',
        data: dates,
        boundaryGap: false,
        axisLine: { lineStyle: { color: '#334155' } },
        axisLabel: { color: '#94a3b8' },
      },
      yAxis: {
        type: 'value',
        scale: true,
        name: unit,
        nameTextStyle: { color: '#94a3b8' },
        splitLine: { lineStyle: { color: '#1e293b' } },
        axisLabel: { color: '#94a3b8' },
      },
      dataZoom: [
        { type: 'inside', start: 0, end: 100 },
        {
          type: 'slider',
          height: 18,
          bottom: 6,
          start: 0,
          end: 100,
          borderColor: '#1e293b',
          fillerColor: 'rgba(52, 211, 153, 0.15)',
          textStyle: { color: '#94a3b8', fontSize: 11 },
        },
      ],
      series: [
        {
          name: label,
          type: 'line',
          data: values,
          showSymbol: false,
          sampling: 'lttb',
          connectNulls: false,
          lineStyle: { width: 2, color: '#34d399' },
          areaStyle: { color: 'rgba(52, 211, 153, 0.12)' },
        },
      ],
    });
  }, [points, label, unit]);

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
    <div>
      <div className="flex justify-end gap-2">
        <button
          type="button"
          onClick={() => zoomBy(0.5)}
          className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:bg-slate-800"
        >
          {t('chartZoomIn')}
        </button>
        <button
          type="button"
          onClick={() => zoomBy(2)}
          className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:bg-slate-800"
        >
          {t('chartZoomOut')}
        </button>
        <button
          type="button"
          onClick={() => applyZoom(0, 100)}
          className="rounded border border-slate-700 px-2 py-1 text-xs text-slate-300 hover:bg-slate-800"
        >
          {t('chartZoomReset')}
        </button>
      </div>
      <div role="img" aria-label={summary}>
        <div ref={containerRef} className="h-[340px] w-full" aria-hidden="true" />
      </div>
      {first && (
        <details className="mt-2">
          <summary className="cursor-pointer text-xs text-slate-400 hover:text-slate-200">
            {label} — {t('chartDataTable')} ({points.length})
          </summary>
          <div className="mt-2 max-h-48 overflow-auto">
            <table className="w-full text-left text-xs text-slate-300">
              <thead className="sticky top-0 bg-slate-900">
                <tr>
                  <th scope="col" className="px-2 py-1">
                    {t('chartDate')}
                  </th>
                  <th scope="col" className="px-2 py-1">
                    {unit}
                  </th>
                </tr>
              </thead>
              <tbody>
                {points.map((p) => (
                  <tr key={p.date} className="border-t border-slate-800/70">
                    <td className="px-2 py-1 whitespace-nowrap">{p.date}</td>
                    <td className="px-2 py-1 tabular-nums">{p.value ?? '—'}</td>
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
