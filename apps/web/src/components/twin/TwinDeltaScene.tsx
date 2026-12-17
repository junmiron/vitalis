import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { api, type TwinDeltaPointOut } from '../../api/client';
import { prefersReducedMotion } from '../../charts/theme';

export type TwinCameraPreset = 'front' | 'threeq' | 'side' | 'back';

const CAM_PRESETS: Record<TwinCameraPreset, { pos: [number, number, number]; target: [number, number, number] }> = {
  front: { pos: [0, 0.95, 3.25], target: [0, 0.88, 0] },
  threeq: { pos: [1.85, 1.05, 2.65], target: [0, 0.88, 0] },
  side: { pos: [3.25, 0.95, 0], target: [0, 0.88, 0] },
  back: { pos: [0, 0.95, -3.25], target: [0, 0.88, 0] },
};

interface TwinDeltaSceneProps {
  baseMeshUrl: string;
  points: TwinDeltaPointOut[];
  cursor: number;
  skinColor: string;
  autoRotate: boolean;
  showHeatmap: boolean;
  cameraPreset: TwinCameraPreset;
  ariaLabel: string;
  fallbackLabel: string;
}

interface DeltaEntry {
  data: Int16Array;
  scale: number;
}

interface DeltaSceneHandle {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  mesh: THREE.Mesh | null;
  basePos: Float32Array | null;
  baseNorm: Float32Array | null;
  day0Pos: Float32Array | null;
  day0Key: string | null;
  colorAttr: THREE.BufferAttribute | null;
  deltas: Map<string, DeltaEntry>;
}

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function TwinDeltaScene({
  baseMeshUrl,
  points,
  cursor,
  skinColor,
  autoRotate,
  showHeatmap,
  cameraPreset,
  ariaLabel,
  fallbackLabel,
}: TwinDeltaSceneProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const handleRef = useRef<DeltaSceneHandle | null>(null);
  const generationRef = useRef(0);
  const propsRef = useRef({ points, cursor, skinColor, autoRotate, showHeatmap });
  const [unavailable, setUnavailable] = useState(false);

  propsRef.current = { points, cursor, skinColor, autoRotate, showHeatmap };

  useEffect(() => {
    const generation = ++generationRef.current;
    setUnavailable(false);
    const host = hostRef.current;
    if (!host) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setUnavailable(true);
      return;
    }
    renderer.setClearColor(0x000000, 0);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 50);
    camera.position.set(...CAM_PRESETS.front.pos);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enablePan = false;
    controls.minDistance = 1.6;
    controls.maxDistance = 5.5;
    controls.target.set(...CAM_PRESETS.front.target);
    controls.update();

    const hemi = new THREE.HemisphereLight(0xdcecff, 0x253044, 0.95);
    const key = new THREE.DirectionalLight(0xffffff, 2.25);
    key.position.set(1.6, 3.0, 2.4);
    const fill = new THREE.DirectionalLight(0x9ecbff, 1.15);
    fill.position.set(-2.2, 1.5, -1.8);
    const grid = new THREE.GridHelper(1.6, 8, 0x26354d, 0x151e30);
    scene.add(hemi, key, fill, grid);

    const handle: DeltaSceneHandle = {
      renderer,
      scene,
      camera,
      controls,
      mesh: null,
      basePos: null,
      baseNorm: null,
      day0Pos: null,
      day0Key: null,
      colorAttr: null,
      deltas: new Map(),
    };
    handleRef.current = handle;

    new GLTFLoader().load(
      baseMeshUrl,
      (gltf) => {
        if (generation !== generationRef.current) return;
        let primary: THREE.Mesh | null = null;
        gltf.scene.traverse((obj) => {
          if (obj instanceof THREE.Mesh && !primary) primary = obj;
        });
        if (!primary) {
          setUnavailable(true);
          return;
        }
        const mesh: THREE.Mesh = primary;
        mesh.geometry.computeVertexNormals();
        const posAttr = mesh.geometry.attributes.position;
        const normAttr = mesh.geometry.attributes.normal;
        handle.mesh = mesh;
        handle.basePos = new Float32Array(posAttr.array);
        handle.baseNorm = new Float32Array(normAttr.array);
        const colors = new Float32Array(posAttr.count * 3).fill(1);
        handle.colorAttr = new THREE.BufferAttribute(colors, 3);
        mesh.geometry.setAttribute('color', handle.colorAttr);
        scene.add(gltf.scene);
        applyDeltaFrame(handle, propsRef.current);
      },
      undefined,
      () => {
        if (generation !== generationRef.current) return;
        setUnavailable(true);
      },
    );

    const resize = () => {
      const width = Math.max(host.clientWidth, 1);
      const height = Math.max(host.clientHeight, 1);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(host);

    renderer.setAnimationLoop(() => {
      if (document.visibilityState === 'hidden') return;
      const active = propsRef.current.autoRotate && !prefersReducedMotion();
      handle.controls.autoRotate = active;
      handle.controls.autoRotateSpeed = 0.7;
      if (active) handle.controls.update();
      renderer.render(handle.scene, handle.camera);
    });

    return () => {
      generationRef.current += 1;
      observer.disconnect();
      renderer.setAnimationLoop(null);
      controls.dispose();
      scene.traverse((object) => {
        if (!(object instanceof THREE.Mesh)) return;
        object.geometry.dispose();
        const materials = Array.isArray(object.material) ? object.material : [object.material];
        for (const material of materials) {
          for (const value of Object.values(material)) {
            if (value instanceof THREE.Texture) value.dispose();
          }
          material.dispose();
        }
      });
      renderer.dispose();
      renderer.domElement.remove();
      handleRef.current = null;
    };
  }, [baseMeshUrl]);

  // Fetch & cache quantized Int16 deltas for active timeline points
  useEffect(() => {
    const handle = handleRef.current;
    if (!handle || points.length === 0) return;
    const ctrl = new AbortController();
    let cancelled = false;

    const missing = points.filter((p) => !handle.deltas.has(p.delta_key));
    if (missing.length === 0) {
      applyDeltaFrame(handle, { points, cursor, skinColor, autoRotate, showHeatmap });
      return () => ctrl.abort();
    }

    Promise.all(
      missing.map(async (pt) => {
        const resp = await fetch(api.twinDeltaUrl(pt.delta_key), { signal: ctrl.signal });
        if (!resp.ok) throw new Error(`delta ${pt.delta_key} failed: ${resp.status}`);
        const buf = await resp.arrayBuffer();
        return { key: pt.delta_key, entry: { data: new Int16Array(buf), scale: pt.delta_scale } };
      }),
    )
      .then((loaded) => {
        if (cancelled) return;
        for (const item of loaded) handle.deltas.set(item.key, item.entry);
        applyDeltaFrame(handle, propsRef.current);
      })
      .catch(() => {
        // Abort errors during rapid switches are ignored
      });

    return () => {
      cancelled = true;
      ctrl.abort();
    };
  }, [points, baseMeshUrl]);

  useEffect(() => {
    const handle = handleRef.current;
    if (handle) applyDeltaFrame(handle, { points, cursor, skinColor, autoRotate, showHeatmap });
  }, [points, cursor, skinColor, autoRotate, showHeatmap]);

  useEffect(() => {
    const handle = handleRef.current;
    if (!handle) return;
    const preset = CAM_PRESETS[cameraPreset];
    handle.camera.position.set(...preset.pos);
    handle.controls.target.set(...preset.target);
    handle.controls.update();
  }, [cameraPreset]);

  return (
    <div
      ref={hostRef}
      role="img"
      aria-label={ariaLabel}
      className="relative h-[min(70vh,620px)] w-full overflow-hidden rounded-xl border border-white/[0.08] bg-[#080c18]"
    >
      {showHeatmap ? (
        <div className="pointer-events-none absolute bottom-3 left-3 z-10 flex items-center gap-2 rounded-md border border-white/10 bg-slate-950/80 px-2.5 py-1 text-[11px] text-slate-300">
          <span>-5 cm</span>
          <span
            className="h-2 w-20 rounded-full"
            style={{ background: 'linear-gradient(90deg, #0ea5e9 0%, #d8c8bc 50%, #f59e0b 100%)' }}
          />
          <span>+5 cm</span>
        </div>
      ) : null}
      {unavailable ? (
        <p className="absolute inset-x-2 top-2 rounded-lg border border-white/10 bg-[#080c18] p-4 text-sm text-slate-300">
          {fallbackLabel}
        </p>
      ) : null}
    </div>
  );
}

function applyDeltaFrame(
  handle: DeltaSceneHandle,
  {
    points,
    cursor,
    skinColor,
    showHeatmap,
  }: Pick<TwinDeltaSceneProps, 'points' | 'cursor' | 'skinColor' | 'autoRotate' | 'showHeatmap'>,
): void {
  const { mesh, basePos, baseNorm, colorAttr, deltas } = handle;
  if (!mesh || !basePos || !baseNorm || !colorAttr || points.length === 0) return;

  const clamped = Math.max(0, Math.min(points.length - 1, cursor));
  const i0 = Math.floor(clamped);
  const i1 = Math.min(points.length - 1, i0 + 1);
  const a = clamped - i0;

  const d0 = deltas.get(points[i0].delta_key);
  const d1 = deltas.get(points[i1].delta_key);
  const dFirst = deltas.get(points[0].delta_key);
  if (!d0 || !d1) return;

  if (dFirst && handle.day0Key !== points[0].delta_key) {
    const firstPos = new Float32Array(basePos.length);
    for (let k = 0; k < basePos.length; k++) {
      firstPos[k] = basePos[k] + dFirst.data[k] * dFirst.scale;
    }
    handle.day0Pos = firstPos;
    handle.day0Key = points[0].delta_key;
  }

  const posAttr = mesh.geometry.attributes.position;
  const arr = posAttr.array as Float32Array;
  const s0 = d0.scale * (1 - a);
  const s1 = d1.scale * a;
  for (let k = 0; k < arr.length; k++) {
    arr[k] = basePos[k] + d0.data[k] * s0 + d1.data[k] * s1;
  }
  posAttr.needsUpdate = true;
  mesh.geometry.computeVertexNormals();

  if (showHeatmap && handle.day0Pos) {
    const cArr = colorAttr.array as Float32Array;
    const day0 = handle.day0Pos;
    const nVerts = posAttr.count;
    for (let v = 0; v < nVerts; v++) {
      const idx = v * 3;
      const dx = arr[idx] - day0[idx];
      const dy = arr[idx + 1] - day0[idx + 1];
      const dz = arr[idx + 2] - day0[idx + 2];
      const signedDisp = dx * baseNorm[idx] + dy * baseNorm[idx + 1] + dz * baseNorm[idx + 2];
      const u = Math.max(-1, Math.min(1, signedDisp / 0.05));
      if (u < 0) {
        const w = -u;
        cArr[idx] = lerp(0.85, 0.06, w);
        cArr[idx + 1] = lerp(0.78, 0.65, w);
        cArr[idx + 2] = lerp(0.74, 0.92, w);
      } else {
        const w = u;
        cArr[idx] = lerp(0.85, 0.96, w);
        cArr[idx + 1] = lerp(0.78, 0.62, w);
        cArr[idx + 2] = lerp(0.74, 0.04, w);
      }
    }
    colorAttr.needsUpdate = true;
  }

  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  for (const mat of mats) {
    if (!(mat instanceof THREE.MeshStandardMaterial)) continue;
    if (mat.vertexColors !== showHeatmap) {
      mat.vertexColors = showHeatmap;
      mat.needsUpdate = true;
    }
    mat.color.set(showHeatmap ? '#ffffff' : skinColor);
  }
}
