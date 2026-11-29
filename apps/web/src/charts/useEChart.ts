import { useEffect, useRef, type RefObject } from 'react';
import { echarts, type ChartInstance } from './echarts';

interface Options {
  syncGroupId?: string;
  onDataZoom?: (start: number, end: number) => void;
}

export function useEChart(
  containerRef: RefObject<HTMLDivElement | null>,
  active = true,
  options?: Options,
): RefObject<ChartInstance | null> {
  const chartRef = useRef<ChartInstance | null>(null);
  const onZoomRef = useRef(options?.onDataZoom);
  onZoomRef.current = options?.onDataZoom;

  const syncGroupId = options?.syncGroupId;

  useEffect(() => {
    const el = containerRef.current;
    if (!active || !el) return;

    const chart = echarts.init(el, undefined, { renderer: 'canvas' });
    chartRef.current = chart;
    if (syncGroupId) {
      chart.group = syncGroupId;
      echarts.connect(syncGroupId);
    }

    const handleZoom = (evt: unknown) => {
      const payload = evt as {
        start?: number;
        end?: number;
        batch?: Array<{ start?: number; end?: number }>;
      };
      const first = payload.batch?.[0] ?? payload;
      if (typeof first.start === 'number' && typeof first.end === 'number') {
        onZoomRef.current?.(first.start, first.end);
      }
    };
    chart.on('datazoom', handleZoom);

    let raf = 0;
    const ro =
      typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver(() => {
            cancelAnimationFrame(raf);
            raf = requestAnimationFrame(() => chart.resize());
          })
        : null;
    ro?.observe(el);

    const onWinResize = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => chart.resize());
    };
    window.addEventListener('resize', onWinResize);

    return () => {
      cancelAnimationFrame(raf);
      window.removeEventListener('resize', onWinResize);
      ro?.disconnect();
      chart.off('datazoom', handleZoom);
      chart.dispose();
      chartRef.current = null;
    };
  }, [containerRef, active, syncGroupId]);

  return chartRef;
}
