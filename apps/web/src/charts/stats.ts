import type { SeriesPointRow } from '../api/client';

export interface RollingBandResult {
  rollingMean: Array<number | null>;
  lowerBand: Array<number | null>;
  bandSpan: Array<number | null>;
  outliers: Array<{ index: number; date: string; value: number }>;
}

export function computeRollingBand(points: SeriesPointRow[], window = 7): RollingBandResult {
  const n = points.length;
  const rollingMean: Array<number | null> = new Array(n).fill(null);
  const lowerBand: Array<number | null> = new Array(n).fill(null);
  const bandSpan: Array<number | null> = new Array(n).fill(null);
  const outliers: Array<{ index: number; date: string; value: number }> = [];

  for (let i = 0; i < n; i++) {
    const start = Math.max(0, i - window + 1);
    const slice: number[] = [];
    for (let j = start; j <= i; j++) {
      const v = points[j].value;
      if (v != null && Number.isFinite(Number(v))) slice.push(Number(v));
    }
    if (slice.length === 0) continue;
    const mean = slice.reduce((acc, x) => acc + x, 0) / slice.length;
    const variance =
      slice.length > 1
        ? slice.reduce((acc, x) => acc + (x - mean) * (x - mean), 0) / (slice.length - 1)
        : 0;
    const std = Math.sqrt(variance);
    const lo = mean - std;
    const hi = mean + std;

    rollingMean[i] = Number(mean.toFixed(3));
    lowerBand[i] = Number(lo.toFixed(3));
    bandSpan[i] = Number((hi - lo).toFixed(3));

    if (points[i].value == null) continue;
    const current = Number(points[i].value);
    if (slice.length >= 4 && std > 1e-9 && Math.abs(current - mean) > 2 * std) {
      outliers.push({ index: i, date: points[i].date, value: Number(current.toFixed(3)) });
    }
  }

  return { rollingMean, lowerBand, bandSpan, outliers };
}

export interface HistogramResult {
  labels: string[];
  counts: number[];
  edges: Array<[number, number]>;
  median: number | null;
  mean: number | null;
}

export function computeHistogram(rawValues: number[], desiredBins?: number): HistogramResult {
  const vals = rawValues.filter((v) => Number.isFinite(v)).sort((a, b) => a - b);
  if (vals.length === 0) {
    return { labels: [], counts: [], edges: [], median: null, mean: null };
  }

  const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
  const mid = Math.floor(vals.length / 2);
  const median = vals.length % 2 === 0 ? (vals[mid - 1] + vals[mid]) / 2 : vals[mid];

  const min = vals[0];
  const max = vals[vals.length - 1];
  if (Math.abs(max - min) < 1e-9) {
    return {
      labels: [min.toFixed(1)],
      counts: [vals.length],
      edges: [[min, max]],
      median,
      mean,
    };
  }

  const binCount =
    desiredBins ?? Math.max(5, Math.min(14, Math.ceil(Math.log2(vals.length) + 1)));
  const step = (max - min) / binCount;
  const counts = new Array<number>(binCount).fill(0);
  const edges: Array<[number, number]> = [];
  const labels: string[] = [];

  for (let b = 0; b < binCount; b++) {
    const lo = min + b * step;
    const hi = lo + step;
    edges.push([lo, hi]);
    labels.push(`${lo.toFixed(1)}–${hi.toFixed(1)}`);
  }

  for (const v of vals) {
    const idx = Math.min(binCount - 1, Math.max(0, Math.floor((v - min) / step)));
    counts[idx] += 1;
  }

  return { labels, counts, edges, median, mean };
}

export function downsamplePoints(points: SeriesPointRow[], maxBars = 45): SeriesPointRow[] {
  if (points.length <= maxBars) return points;
  const bucketSize = Math.ceil(points.length / maxBars);
  const out: SeriesPointRow[] = [];
  for (let i = 0; i < points.length; i += bucketSize) {
    const chunk = points.slice(i, i + bucketSize);
    const valid = chunk.filter((p) => p.value != null && Number.isFinite(Number(p.value)));
    if (valid.length === 0) continue;
    const avg = valid.reduce((acc, p) => acc + Number(p.value), 0) / valid.length;
    out.push({
      ...valid[Math.floor(valid.length / 2)],
      date: valid[0].date,
      value: Number(avg.toFixed(3)),
    });
  }
  return out;
}

export interface AlignedScatterResult {
  pairs: Array<{ date: string; x: number; y: number; order: number }>;
  olsLine: Array<[number, number]>;
}

export function computeLagAlignedPairs(
  pointsA: SeriesPointRow[],
  pointsB: SeriesPointRow[],
  lagDays = 0,
): AlignedScatterResult {
  const mapA = new Map<string, number>();
  for (const p of pointsA) {
    if (p.value != null && Number.isFinite(Number(p.value))) mapA.set(p.date, Number(p.value));
  }
  const mapB = new Map<string, number>();
  for (const p of pointsB) {
    if (p.value != null && Number.isFinite(Number(p.value))) mapB.set(p.date, Number(p.value));
  }

  const msPerDay = 86_400_000;
  const datesA = Array.from(mapA.keys()).sort();
  const pairs: Array<{ date: string; x: number; y: number; order: number }> = [];

  for (const d of datesA) {
    const targetDate =
      lagDays === 0
        ? d
        : new Date(new Date(`${d}T00:00:00Z`).getTime() + lagDays * msPerDay)
            .toISOString()
            .slice(0, 10);
    const x = mapA.get(d);
    const y = mapB.get(targetDate);
    if (x !== undefined && y !== undefined) {
      pairs.push({ date: d, x, y, order: pairs.length });
    }
  }

  if (pairs.length < 3) {
    return { pairs, olsLine: [] };
  }

  const n = pairs.length;
  const meanX = pairs.reduce((s, p) => s + p.x, 0) / n;
  const meanY = pairs.reduce((s, p) => s + p.y, 0) / n;
  let num = 0;
  let den = 0;
  let minX = pairs[0].x;
  let maxX = pairs[0].x;
  for (const p of pairs) {
    num += (p.x - meanX) * (p.y - meanY);
    den += (p.x - meanX) * (p.x - meanX);
    if (p.x < minX) minX = p.x;
    if (p.x > maxX) maxX = p.x;
  }
  if (den < 1e-12) return { pairs, olsLine: [] };
  const slope = num / den;
  const intercept = meanY - slope * meanX;
  return {
    pairs,
    olsLine: [
      [minX, Number((slope * minX + intercept).toFixed(4))],
      [maxX, Number((slope * maxX + intercept).toFixed(4))],
    ],
  };
}
