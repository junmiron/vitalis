import { useEffect, useMemo, useRef, useState } from 'react';
import { hexToRgba, prefersReducedMotion, shadeHex, type ChartPalette } from '../charts/theme';
import { useI18n } from '../i18n/LanguageProvider';

export interface Point3D {
  x: number;
  y: number;
  z: number;
  label: string;
  xDisplay: string;
  yDisplay: string;
  zDisplay: string;
}

interface Props {
  title: string;
  points: Point3D[];
  xLabel: string;
  yLabel: string;
  zLabel: string;
  palette: ChartPalette;
  connectPath?: boolean;
}

interface ProjectedPoint {
  sx: number;
  sy: number;
  depth: number;
  r: number;
  pt: Point3D;
  t: number;
}

function project3D(
  nx: number,
  ny: number,
  nz: number,
  yaw: number,
  pitch: number,
  w: number,
  h: number,
) {
  const cx = nx - 0.5;
  const cy = ny - 0.5;
  const cz = nz - 0.5;

  const cosY = Math.cos(yaw);
  const sinY = Math.sin(yaw);
  const rx = cx * cosY - cz * sinY;
  const rz1 = cx * sinY + cz * cosY;

  const cosP = Math.cos(pitch);
  const sinP = Math.sin(pitch);
  const ry = cy * cosP - rz1 * sinP;
  const rz = cy * sinP + rz1 * cosP;

  const fov = 2.6;
  const scale = fov / (fov - rz);
  const radius = Math.min(w, h) * 0.42;

  return {
    sx: w * 0.5 + rx * radius * scale,
    sy: h * 0.52 - ry * radius * scale,
    depth: rz,
    scale,
  };
}

function lerpColor(hexA: string, hexB: string, t: number): string {
  const parse = (h: string) => {
    const clean = h.replace('#', '');
    const n = Number.parseInt(clean, 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  };
  const [r1, g1, b1] = parse(hexA);
  const [r2, g2, b2] = parse(hexB);
  const r = Math.round(r1 + (r2 - r1) * t);
  const g = Math.round(g1 + (g2 - g1) * t);
  const b = Math.round(b1 + (b2 - b1) * t);
  return `rgb(${r}, ${g}, ${b})`;
}

export function Canvas3DPlot({
  title,
  points,
  xLabel,
  yLabel,
  zLabel,
  palette,
  connectPath = true,
}: Props) {
  const { t } = useI18n();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [yaw, setYaw] = useState(-0.62);
  const [pitch, setPitch] = useState(0.38);
  const [autoOrbit, setAutoOrbit] = useState(() => !prefersReducedMotion());
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const dragRef = useRef<{ x: number; y: number; yaw: number; pitch: number } | null>(null);
  const projectedRef = useRef<ProjectedPoint[]>([]);

  const bounds = useMemo(() => {
    if (points.length === 0) return null;
    let minX = points[0].x;
    let maxX = points[0].x;
    let minY = points[0].y;
    let maxY = points[0].y;
    let minZ = points[0].z;
    let maxZ = points[0].z;
    for (const p of points) {
      if (p.x < minX) minX = p.x;
      if (p.x > maxX) maxX = p.x;
      if (p.y < minY) minY = p.y;
      if (p.y > maxY) maxY = p.y;
      if (p.z < minZ) minZ = p.z;
      if (p.z > maxZ) maxZ = p.z;
    }
    return {
      minX,
      spanX: Math.max(1e-9, maxX - minX),
      minY,
      spanY: Math.max(1e-9, maxY - minY),
      minZ,
      spanZ: Math.max(1e-9, maxZ - minZ),
    };
  }, [points]);

  useEffect(() => {
    if (!autoOrbit || dragRef.current) return;
    let raf = 0;
    let last = performance.now();
    const tick = (now: number) => {
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      setYaw((prev) => prev + dt * 0.22);
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [autoOrbit]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !bounds) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const dpr = window.devicePixelRatio || 1;
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(300, Math.round(rect.width));
    const h = Math.max(260, Math.round(rect.height));
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }

    ctx.save();
    ctx.scale(dpr, dpr);
    ctx.clearRect(0, 0, w, h);

    // Subtle radial backdrop
    const bg = ctx.createRadialGradient(w * 0.5, h * 0.5, 20, w * 0.5, h * 0.5, w * 0.6);
    bg.addColorStop(0, hexToRgba(palette.primary, 0.08));
    bg.addColorStop(1, 'rgba(6, 9, 17, 0)');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    // 3D bounding cube wireframe + floor grid
    const corners: Array<[number, number, number]> = [
      [0, 0, 0],
      [1, 0, 0],
      [1, 0, 1],
      [0, 0, 1],
      [0, 1, 0],
      [1, 1, 0],
      [1, 1, 1],
      [0, 1, 1],
    ];
    const projCorners = corners.map(([x, y, z]) => project3D(x, y, z, yaw, pitch, w, h));
    const edges: Array<[number, number]> = [
      [0, 1],
      [1, 2],
      [2, 3],
      [3, 0],
      [4, 5],
      [5, 6],
      [6, 7],
      [7, 4],
      [0, 4],
      [1, 5],
      [2, 6],
      [3, 7],
    ];

    // Floor grid lines
    ctx.strokeStyle = 'rgba(148, 163, 184, 0.10)';
    ctx.lineWidth = 1;
    for (let g = 1; g <= 3; g++) {
      const f = g / 4;
      const a1 = project3D(f, 0, 0, yaw, pitch, w, h);
      const a2 = project3D(f, 0, 1, yaw, pitch, w, h);
      ctx.beginPath();
      ctx.moveTo(a1.sx, a1.sy);
      ctx.lineTo(a2.sx, a2.sy);
      ctx.stroke();

      const b1 = project3D(0, 0, f, yaw, pitch, w, h);
      const b2 = project3D(1, 0, f, yaw, pitch, w, h);
      ctx.beginPath();
      ctx.moveTo(b1.sx, b1.sy);
      ctx.lineTo(b2.sx, b2.sy);
      ctx.stroke();
    }

    ctx.strokeStyle = 'rgba(148, 163, 184, 0.22)';
    for (const [i, j] of edges) {
      ctx.beginPath();
      ctx.moveTo(projCorners[i].sx, projCorners[i].sy);
      ctx.lineTo(projCorners[j].sx, projCorners[j].sy);
      ctx.stroke();
    }

    // Highlighted primary axes
    const drawAxis = (endIdx: number, color: string, label: string) => {
      const o = projCorners[0];
      const e = projCorners[endIdx];
      ctx.strokeStyle = hexToRgba(color, 0.7);
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.moveTo(o.sx, o.sy);
      ctx.lineTo(e.sx, e.sy);
      ctx.stroke();
      ctx.fillStyle = color;
      ctx.font = '11px ui-sans-serif, system-ui, sans-serif';
      ctx.fillText(label, e.sx + 6, e.sy + 4);
    };
    drawAxis(1, palette.accent, xLabel);
    drawAxis(4, palette.primary, yLabel);
    drawAxis(3, palette.secondary, zLabel);

    const projected: ProjectedPoint[] = points.map((pt, i) => {
      const nx = (pt.x - bounds.minX) / bounds.spanX;
      const ny = (pt.y - bounds.minY) / bounds.spanY;
      const nz = (pt.z - bounds.minZ) / bounds.spanZ;
      const p = project3D(nx, ny, nz, yaw, pitch, w, h);
      return {
        sx: p.sx,
        sy: p.sy,
        depth: p.depth,
        r: Math.max(3.2, Math.min(7.5, 4.5 * p.scale)),
        pt,
        t: points.length > 1 ? i / (points.length - 1) : 1,
      };
    });
    projectedRef.current = projected;

    if (connectPath && projected.length > 1) {
      for (let i = 1; i < projected.length; i++) {
        const prev = projected[i - 1];
        const curr = projected[i];
        ctx.strokeStyle = hexToRgba(palette.primary, 0.22 + 0.35 * curr.t);
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(prev.sx, prev.sy);
        ctx.lineTo(curr.sx, curr.sy);
        ctx.stroke();
      }
    }

    // Sort back-to-front by depth for true painter's algorithm occlusion
    const sorted = [...projected].map((item, idx) => ({ item, idx })).sort((a, b) => a.item.depth - b.item.depth);

    for (const { item, idx } of sorted) {
      const isHover = idx === hoverIdx;
      const col = lerpColor(palette.primary, palette.secondary, item.t);
      const radius = isHover ? item.r * 1.65 : item.r;

      if (isHover) {
        ctx.beginPath();
        ctx.arc(item.sx, item.sy, radius + 5, 0, Math.PI * 2);
        ctx.fillStyle = hexToRgba(palette.accent, 0.28);
        ctx.fill();
      }

      const grad = ctx.createRadialGradient(
        item.sx - radius * 0.3,
        item.sy - radius * 0.3,
        radius * 0.1,
        item.sx,
        item.sy,
        radius,
      );
      grad.addColorStop(0, shadeHex(palette.primary, 65));
      grad.addColorStop(0.55, col);
      grad.addColorStop(1, 'rgba(11, 17, 32, 0.9)');

      ctx.beginPath();
      ctx.arc(item.sx, item.sy, radius, 0, Math.PI * 2);
      ctx.fillStyle = grad;
      ctx.fill();
      ctx.lineWidth = isHover ? 1.8 : 0.8;
      ctx.strokeStyle = isHover ? '#ffffff' : 'rgba(255,255,255,0.28)';
      ctx.stroke();
    }

    ctx.restore();
  }, [points, bounds, yaw, pitch, hoverIdx, xLabel, yLabel, zLabel, palette, connectPath]);

  const hovered = hoverIdx != null ? projectedRef.current[hoverIdx] : null;

  return (
    <div className="relative space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
        <span>{t('drag3DHint')}</span>
        <div className="flex items-center gap-2">
          <button
            type="button"
            aria-pressed={autoOrbit}
            onClick={() => setAutoOrbit((v) => !v)}
            className={`rounded border px-2 py-0.5 text-xs ${
              autoOrbit
                ? 'border-sky-400/50 bg-sky-500/15 text-sky-200'
                : 'border-white/[0.1] text-slate-300 hover:bg-white/[0.05]'
            }`}
          >
            {t('orbit3D')}
          </button>
          <button
            type="button"
            onClick={() => {
              setYaw(-0.62);
              setPitch(0.38);
            }}
            className="rounded border border-white/[0.1] px-2 py-0.5 text-xs text-slate-300 hover:bg-white/[0.05]"
          >
            {t('reset3DView')}
          </button>
        </div>
      </div>

      <div className="relative overflow-hidden rounded-lg border border-white/[0.07] bg-[#060911]/90">
        <canvas
          ref={canvasRef}
          role="img"
          aria-label={title}
          tabIndex={0}
          onKeyDown={(e) => {
            setAutoOrbit(false);
            if (e.shiftKey && (e.key === 'ArrowLeft' || e.key === 'ArrowRight')) {
              e.preventDefault();
              const count = projectedRef.current.length;
              if (count === 0) return;
              const step = e.key === 'ArrowRight' ? 1 : -1;
              setHoverIdx((current) => (((current ?? 0) + step + count) % count));
              return;
            }
            if (e.key === 'ArrowLeft') { e.preventDefault(); setYaw((v) => v - 0.12); }
            if (e.key === 'ArrowRight') { e.preventDefault(); setYaw((v) => v + 0.12); }
            if (e.key === 'ArrowUp') { e.preventDefault(); setPitch((v) => Math.min(1.2, v + 0.12)); }
            if (e.key === 'ArrowDown') { e.preventDefault(); setPitch((v) => Math.max(-1.2, v - 0.12)); }
          }}
          className="h-[340px] w-full cursor-grab touch-none active:cursor-grabbing"
          onPointerDown={(e) => {
            setAutoOrbit(false);
            (e.currentTarget as HTMLElement).setPointerCapture(e.pointerId);
            dragRef.current = { x: e.clientX, y: e.clientY, yaw, pitch };
          }}
          onPointerMove={(e) => {
            if (dragRef.current) {
              const dx = e.clientX - dragRef.current.x;
              const dy = e.clientY - dragRef.current.y;
              setYaw(dragRef.current.yaw + dx * 0.008);
              setPitch(Math.max(-1.2, Math.min(1.2, dragRef.current.pitch + dy * 0.008)));
              return;
            }
            const rect = e.currentTarget.getBoundingClientRect();
            const mx = e.clientX - rect.left;
            const my = e.clientY - rect.top;
            let best: number | null = null;
            let bestDist = 14 * 14;
            projectedRef.current.forEach((p, idx) => {
              const d2 = (p.sx - mx) * (p.sx - mx) + (p.sy - my) * (p.sy - my);
              if (d2 < bestDist) {
                bestDist = d2;
                best = idx;
              }
            });
            setHoverIdx(best);
          }}
          onPointerUp={() => {
            dragRef.current = null;
          }}
          onPointerLeave={() => {
            dragRef.current = null;
            setHoverIdx(null);
          }}
        />
        {hovered && (
          <div
            role="status"
            className="pointer-events-none absolute left-3 top-3 rounded-lg border border-white/[0.14] bg-[#0b1120]/95 px-3 py-2 text-xs text-slate-200 shadow-lg"
          >
            <div className="font-semibold text-white">{hovered.pt.label}</div>
            <div className="mt-0.5 tabular-nums text-slate-300">
              {xLabel}: {hovered.pt.xDisplay} · {yLabel}: {hovered.pt.yDisplay} · {zLabel}:{' '}
              {hovered.pt.zDisplay}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
