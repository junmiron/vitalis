import { useEffect, useRef } from 'react';
import type { AssistantChart } from '../api/client';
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
} from '../charts/theme';
import { useEChart } from '../charts/useEChart';

export function AssistantChartCard({ chart }: { chart: AssistantChart }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useEChart(containerRef, true);
  const palette = CHART_PALETTES.aurora.seriesList;

  useEffect(() => {
    const inst = instanceRef.current;
    if (!inst) return;
    const isBar = chart.chart_type === 'bar';
    const seriesList = chart.series ?? [];
    const anim = !prefersReducedMotion();

    inst.setOption(
      {
        animation: anim,
        grid: { left: 48, right: 16, top: seriesList.length > 1 ? 34 : 20, bottom: 34 },
        legend:
          seriesList.length > 1
            ? { top: 2, textStyle: { color: '#cbd5e1', fontSize: 11 } }
            : undefined,
        tooltip: {
          trigger: 'axis',
          ...TOOLTIP_STYLE,
        },
        xAxis: {
          type: 'category',
          data: chart.x_labels ?? [],
          boundaryGap: isBar,
          axisLine: AXIS_LINE_STYLE,
          axisLabel: { ...AXIS_LABEL_STYLE, fontSize: 10 },
        },
        yAxis: {
          type: 'value',
          scale: !isBar,
          splitLine: SPLIT_LINE_STYLE,
          axisLabel: { ...AXIS_LABEL_STYLE, fontSize: 10 },
        },
        series: seriesList.map((s, idx) => {
          const color = palette[idx % palette.length];
          const displayName = s.unit ? `${s.name} (${s.unit})` : s.name;
          if (isBar && seriesList.length === 1 && (chart.x_labels?.length ?? 0) <= 12) {
            return buildIsometricBarSeries({
              id: `asst-bar-${idx}`,
              name: displayName,
              data: s.data ?? [],
              color,
            });
          }
          return {
            name: displayName,
            type: isBar ? 'bar' : 'line',
            smooth: !isBar ? 0.3 : undefined,
            barMaxWidth: 38,
            showSymbol: !isBar && (chart.x_labels?.length ?? 0) <= 24,
            data: s.data ?? [],
            itemStyle: {
              color: isBar ? verticalGradient(color, 0.92, 0.35) : color,
              ...(isBar ? { borderRadius: [5, 5, 0, 0] } : {}),
            },
            lineStyle: isBar
              ? undefined
              : {
                  width: 2.3,
                  color,
                  shadowBlur: 8,
                  shadowColor: hexToRgba(color, 0.35),
                },
            areaStyle: isBar ? undefined : { color: verticalGradient(color, 0.22, 0.01) },
          };
        }),
      },
      true,
    );
  }, [instanceRef, chart, palette]);

  return (
    <div className="mt-3 rounded-xl border border-white/[0.08] bg-[#060911]/80 p-3.5 shadow-inner">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <div className="text-xs font-semibold text-white">{chart.title}</div>
        {chart.subtitle && <div className="text-xs text-sky-300/90">{chart.subtitle}</div>}
      </div>
      <div role="img" aria-label={chart.title}>
        <div ref={containerRef} className="mt-1 h-[220px] w-full" aria-hidden="true" />
      </div>
    </div>
  );
}
