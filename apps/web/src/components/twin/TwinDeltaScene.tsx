import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { api, type TwinDeltaPointOut } from '../../api/client';
import { prefersReducedMotion } from '../../charts/theme';
import {
  applyGarmentBinding,
  applyHairTransform,
  applyHeadTransform,
  bindGarmentToBody,
  computeHeadMetrics,
  disposeObject3D,
  type GarmentBinding,
  type HeadMetrics,
} from './twinAttachments';

export type TwinCameraPreset = 'front' | 'threeq' | 'side' | 'back';

const CAM_PRESETS: Record<TwinCameraPreset, { pos: [number, number, number]; target: [number, number, number] }> = {
  front: { pos: [0, 0.95, 3.25], target: [0, 0.88, 0] },
  threeq: { pos: [1.85, 1.05, 2.65], target: [0, 0.88, 0] },
  side: { pos: [3.25, 0.95, 0], target: [0, 0.88, 0] },
  back: { pos: [0, 0.95, -3.25], target: [0, 0.88, 0] },
};

const HEATMAP_NEUTRAL = new THREE.Color('#b8afa8');
const HEATMAP_LOSS = new THREE.Color('#0284c7');
const HEATMAP_GAIN = new THREE.Color('#f97316');
const HEATMAP_RANGE_M = 0.015;

interface TwinDeltaSceneProps {
  baseMeshUrl: string;
  studioAssetUrl: string;
  hairUrl?: string;
  points: TwinDeltaPointOut[];
  cursor: number;
  skinColor: string;
  hairColor: string;
  eyeColor: string;
  autoRotate: boolean;
  showHeatmap: boolean;
  heatmapBaselineHint?: string;
  cameraPreset: TwinCameraPreset;
  ariaLabel: string;
  fallbackLabel: string;
}

interface GarmentMaterialState {
  opacity: number;
  transparent: boolean;
  depthWrite: boolean;
}

interface GarmentAttachment {
  mesh: THREE.Mesh;
  rawBasePos: Float32Array;
  binding: GarmentBinding | null;
  materialDefaults: Map<THREE.MeshStandardMaterial, GarmentMaterialState>;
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
  baseIndex: Uint32Array | null;
  bodyHead: HeadMetrics | null;
  studioYShift: number | null;
  studioHead: HeadMetrics | null;
  garments: GarmentAttachment[];
  eyesGroup: THREE.Group | null;
  eyesInner: THREE.Group | null;
  hairGroup: THREE.Group | null;
  hairInner: THREE.Group | null;
  day0Pos: Float32Array | null;
  day0Key: string | null;
  colorAttr: THREE.BufferAttribute | null;
  deltas: Map<string, DeltaEntry>;
  inFlightDeltas: Set<string>;
}

type FrameProps = Pick<
  TwinDeltaSceneProps,
  'points' | 'cursor' | 'skinColor' | 'hairColor' | 'eyeColor' | 'autoRotate' | 'showHeatmap'
>;

function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function TwinDeltaScene({
  baseMeshUrl,
  studioAssetUrl,
  hairUrl,
  points,
  cursor,
  skinColor,
  hairColor,
  eyeColor,
  autoRotate,
  showHeatmap,
  heatmapBaselineHint,
  cameraPreset,
  ariaLabel,
  fallbackLabel,
}: TwinDeltaSceneProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const handleRef = useRef<DeltaSceneHandle | null>(null);
  const generationRef = useRef(0);
  const hairGenRef = useRef(0);
  const propsRef = useRef<FrameProps>({
    points,
    cursor,
    skinColor,
    hairColor,
    eyeColor,
    autoRotate,
    showHeatmap,
  });
  const [unavailable, setUnavailable] = useState(false);

  propsRef.current = {
    points,
    cursor,
    skinColor,
    hairColor,
    eyeColor,
    autoRotate,
    showHeatmap,
  };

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
      baseIndex: null,
      bodyHead: null,
      studioYShift: null,
      studioHead: null,
      garments: [],
      eyesGroup: null,
      eyesInner: null,
      hairGroup: null,
      hairInner: null,
      day0Pos: null,
      day0Key: null,
      colorAttr: null,
      deltas: new Map(),
      inFlightDeltas: new Set(),
    };
    handleRef.current = handle;

    const loader = new GLTFLoader();
    loader.load(
      baseMeshUrl,
      (gltf) => {
        if (generation !== generationRef.current) {
          disposeObject3D(gltf.scene);
          return;
        }
        let primary: THREE.Mesh | null = null;
        gltf.scene.traverse((obj) => {
          if (obj instanceof THREE.Mesh && !primary) primary = obj;
        });
        if (!primary) {
          disposeObject3D(gltf.scene);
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
        if (mesh.geometry.index) {
          handle.baseIndex = new Uint32Array(mesh.geometry.index.array);
        } else {
          const seq = new Uint32Array(posAttr.count);
          for (let i = 0; i < posAttr.count; i++) seq[i] = i;
          handle.baseIndex = seq;
        }
        handle.bodyHead = computeHeadMetrics(handle.basePos);
        const colors = new Float32Array(posAttr.count * 3);
        for (let i = 0; i < posAttr.count; i++) {
          colors[i * 3] = HEATMAP_NEUTRAL.r;
          colors[i * 3 + 1] = HEATMAP_NEUTRAL.g;
          colors[i * 3 + 2] = HEATMAP_NEUTRAL.b;
        }
        handle.colorAttr = new THREE.BufferAttribute(colors, 3);
        mesh.geometry.setAttribute('color', handle.colorAttr);
        scene.add(gltf.scene);
        syncAttachments(handle, propsRef.current);
      },
      undefined,
      () => {
        if (generation !== generationRef.current) return;
        setUnavailable(true);
      },
    );

    loader.load(
      studioAssetUrl,
      (gltf) => {
        if (generation !== generationRef.current) {
          disposeObject3D(gltf.scene);
          return;
        }
        const collected: THREE.Mesh[] = [];
        gltf.scene.traverse((obj) => {
          if (obj instanceof THREE.Mesh) collected.push(obj);
        });
        let bodyMesh: THREE.Mesh | null = null;
        const eyeMeshes: THREE.Mesh[] = [];
        const garmentMeshes: THREE.Mesh[] = [];
        for (const m of collected) {
          const mats = Array.isArray(m.material) ? m.material : [m.material];
          const matNames = mats.map((mat) => mat.name);
          if (m.name === 'Human' || m.name === 'body' || matNames.includes('skin')) {
            bodyMesh = m;
          } else if (m.name.startsWith('eye_')) {
            eyeMeshes.push(m);
          } else {
            garmentMeshes.push(m);
          }
        }

        if (bodyMesh) {
          const posArr = bodyMesh.geometry.attributes.position.array;
          let minY = Infinity;
          for (let i = 1; i < posArr.length; i += 3) {
            if (posArr[i] < minY) minY = posArr[i];
          }
          if (!Number.isFinite(minY)) minY = 0;
          const shifted = new Float32Array(posArr.length);
          for (let i = 0; i < posArr.length; i += 3) {
            shifted[i] = posArr[i];
            shifted[i + 1] = posArr[i + 1] - minY;
            shifted[i + 2] = posArr[i + 2];
          }
          handle.studioYShift = minY;
          handle.studioHead = computeHeadMetrics(shifted);
          disposeObject3D(bodyMesh);
        }

        if (eyeMeshes.length > 0) {
          const eyesGroup = new THREE.Group();
          const eyesInner = new THREE.Group();
          for (const em of eyeMeshes) {
            eyesInner.add(em);
          }
          eyesGroup.add(eyesInner);
          scene.add(eyesGroup);
          handle.eyesGroup = eyesGroup;
          handle.eyesInner = eyesInner;
        }

        for (const gm of garmentMeshes) {
          const rawBasePos = new Float32Array(gm.geometry.attributes.position.array);
          gm.geometry.morphAttributes = {};
          gm.morphTargetInfluences = undefined;
          gm.morphTargetDictionary = undefined;
          const mats = Array.isArray(gm.material) ? gm.material : [gm.material];
          const materialDefaults = new Map<THREE.MeshStandardMaterial, GarmentMaterialState>();
          for (const mat of mats) {
            if (mat instanceof THREE.MeshStandardMaterial) {
              materialDefaults.set(mat, {
                opacity: mat.opacity,
                transparent: mat.transparent,
                depthWrite: mat.depthWrite,
              });
            }
          }
          scene.add(gm);
          handle.garments.push({ mesh: gm, rawBasePos, binding: null, materialDefaults });
        }

        syncAttachments(handle, propsRef.current);
      },
      undefined,
      (err: unknown) => {
        console.error('Digital Twin accessories failed to load', err);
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
      disposeObject3D(scene);
      renderer.dispose();
      renderer.domElement.remove();
      handleRef.current = null;
    };
  }, [baseMeshUrl, studioAssetUrl]);

  useEffect(() => {
    const handle = handleRef.current;
    const clearHair = () => {
      if (!handle || !handle.hairGroup) return;
      handle.scene.remove(handle.hairGroup);
      disposeObject3D(handle.hairGroup);
      handle.hairGroup = null;
      handle.hairInner = null;
    };
    clearHair();
    if (!hairUrl || !handle) return;

    const hairGen = ++hairGenRef.current;
    new GLTFLoader().load(
      hairUrl,
      (gltf) => {
        if (hairGen !== hairGenRef.current || handleRef.current !== handle) {
          disposeObject3D(gltf.scene);
          return;
        }
        gltf.scene.traverse((obj) => {
          if (!(obj instanceof THREE.Mesh)) return;
          obj.geometry.morphAttributes = {};
          obj.morphTargetInfluences = undefined;
          obj.morphTargetDictionary = undefined;
        });
        const hairInner = new THREE.Group();
        hairInner.add(gltf.scene);
        const hairGroup = new THREE.Group();
        hairGroup.add(hairInner);
        handle.scene.add(hairGroup);
        handle.hairGroup = hairGroup;
        handle.hairInner = hairInner;
        syncAttachments(handle, propsRef.current);
      },
      undefined,
      (err: unknown) => {
        console.error('Digital Twin hair failed to load', err);
      },
    );

    return () => {
      hairGenRef.current += 1;
      if (handleRef.current === handle && handle.hairGroup) {
        handle.scene.remove(handle.hairGroup);
        disposeObject3D(handle.hairGroup);
        handle.hairGroup = null;
        handle.hairInner = null;
      }
    };
  }, [hairUrl, baseMeshUrl, studioAssetUrl]);

  // Fetch & cache quantized Int16 deltas incrementally with bounded concurrency
  useEffect(() => {
    const handle = handleRef.current;
    if (!handle || points.length === 0) return;
    const ctrl = new AbortController();

    const maxIdx = points.length - 1;
    const clamped = Math.max(0, Math.min(maxIdx, propsRef.current.cursor));
    const i0 = Math.floor(clamped);
    const i1 = Math.min(maxIdx, i0 + 1);
    const urgentIndices = [i0, i1, 0, maxIdx];
    const seen = new Set<string>();
    const prioritized: TwinDeltaPointOut[] = [];
    for (const idx of urgentIndices) {
      const pt = points[idx];
      if (pt && !seen.has(pt.delta_key)) {
        seen.add(pt.delta_key);
        prioritized.push(pt);
      }
    }
    for (const pt of points) {
      if (!seen.has(pt.delta_key)) {
        seen.add(pt.delta_key);
        prioritized.push(pt);
      }
    }

    void fetchDeltaQueue(
      handle,
      prioritized,
      ctrl.signal,
      () => propsRef.current,
      () => handleRef.current === handle,
    );

    return () => {
      ctrl.abort();
    };
  }, [points, baseMeshUrl, studioAssetUrl]);

  useEffect(() => {
    const handle = handleRef.current;
    if (!handle) return;
    const frameProps: FrameProps = {
      points,
      cursor,
      skinColor,
      hairColor,
      eyeColor,
      autoRotate,
      showHeatmap,
    };
    applyDeltaFrame(handle, frameProps);

    if (points.length > 0) {
      const maxIdx = points.length - 1;
      const clamped = Math.max(0, Math.min(maxIdx, cursor));
      const i0 = Math.floor(clamped);
      const i1 = Math.min(maxIdx, i0 + 1);
      const urgent = [points[i0], points[i1], points[0]].filter(
        (pt): pt is TwinDeltaPointOut =>
          Boolean(pt) && !handle.deltas.has(pt.delta_key) && !handle.inFlightDeltas.has(pt.delta_key),
      );
      if (urgent.length > 0) {
        const urgentCtrl = new AbortController();
        void fetchDeltaQueue(
          handle,
          urgent,
          urgentCtrl.signal,
          () => propsRef.current,
          () => handleRef.current === handle,
        );
      }
    }
  }, [points, cursor, skinColor, hairColor, eyeColor, autoRotate, showHeatmap]);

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
        <div className="pointer-events-none absolute left-2 top-2 z-10 flex flex-wrap items-center gap-2 rounded-md border border-white/10 bg-slate-950/80 px-2.5 py-1 text-[11px] text-slate-300">
          <span>-1.5 cm</span>
          <span
            className="h-2 w-20 rounded-full"
            style={{ background: 'linear-gradient(90deg, #0284c7 0%, #b8afa8 50%, #f97316 100%)' }}
          />
          <span>+1.5 cm</span>
          {heatmapBaselineHint && cursor < 0.05 && points.length > 1 ? (
            <span className="border-l border-white/15 pl-2 text-sky-200">{heatmapBaselineHint}</span>
          ) : null}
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

async function fetchDeltaQueue(
  handle: DeltaSceneHandle,
  queue: TwinDeltaPointOut[],
  signal: AbortSignal,
  getProps: () => FrameProps,
  isAlive: () => boolean,
): Promise<void> {
  const unique: TwinDeltaPointOut[] = [];
  const seen = new Set<string>();
  for (const pt of queue) {
    if (seen.has(pt.delta_key)) continue;
    if (handle.deltas.has(pt.delta_key) || handle.inFlightDeltas.has(pt.delta_key)) continue;
    seen.add(pt.delta_key);
    unique.push(pt);
  }
  if (unique.length === 0) return;

  let cursorIdx = 0;
  const workerCount = Math.min(6, unique.length);
  const workers = Array.from({ length: workerCount }, async () => {
    while (!signal.aborted && isAlive()) {
      const idx = cursorIdx++;
      if (idx >= unique.length) break;
      const pt = unique[idx];
      if (handle.deltas.has(pt.delta_key) || handle.inFlightDeltas.has(pt.delta_key)) continue;
      handle.inFlightDeltas.add(pt.delta_key);
      try {
        const resp = await fetch(api.twinDeltaUrl(pt.delta_key), { signal });
        if (!resp.ok) continue;
        const buf = await resp.arrayBuffer();
        if (signal.aborted || !isAlive()) break;
        handle.deltas.set(pt.delta_key, { data: new Int16Array(buf), scale: pt.delta_scale });
        const cur = getProps();
        if (cur.points.length > 0) {
          const maxPt = cur.points.length - 1;
          const clamped = Math.max(0, Math.min(maxPt, cur.cursor));
          const i0 = Math.floor(clamped);
          const i1 = Math.min(maxPt, i0 + 1);
          if (
            pt.delta_key === cur.points[0].delta_key ||
            pt.delta_key === cur.points[i0].delta_key ||
            pt.delta_key === cur.points[i1].delta_key
          ) {
            applyDeltaFrame(handle, cur);
          }
        }
      } catch {
        // Ignore individual fetch/abort failures so remaining deltas still load
      } finally {
        handle.inFlightDeltas.delete(pt.delta_key);
      }
    }
  });

  await Promise.all(workers);
  if (!signal.aborted && isAlive()) {
    applyDeltaFrame(handle, getProps());
  }
}

function syncAttachments(handle: DeltaSceneHandle, props: FrameProps): void {
  if (handle.studioYShift !== null) {
    if (handle.eyesInner) handle.eyesInner.position.y = -handle.studioYShift;
    if (handle.hairInner) handle.hairInner.position.y = -handle.studioYShift;
  }
  if (
    handle.basePos &&
    handle.baseIndex &&
    handle.bodyHead &&
    handle.studioHead &&
    handle.studioYShift !== null
  ) {
    const scaleFactor = handle.bodyHead.height / handle.studioHead.height;
    const crossModel = Math.abs(scaleFactor - 1) > 1e-3;
    for (const garment of handle.garments) {
      if (garment.binding === null) {
        garment.binding = bindGarmentToBody(
          handle.basePos,
          handle.baseIndex,
          garment.rawBasePos,
          handle.studioYShift,
          scaleFactor,
          crossModel ? 0.004 : undefined,
        );
      }
    }
  }
  applyDeltaFrame(handle, props);
}

function applyMaterialColor(root: THREE.Object3D | null, materialName: string, color: string): void {
  if (!root) return;
  root.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    for (const mat of mats) {
      if (mat instanceof THREE.MeshStandardMaterial && mat.name === materialName) {
        mat.color.set(color);
      }
    }
  });
}

function applyDeltaFrame(
  handle: DeltaSceneHandle,
  { points, cursor, skinColor, hairColor, eyeColor, showHeatmap }: FrameProps,
): void {
  applyMaterialColor(handle.eyesGroup, 'eyes', eyeColor);
  applyMaterialColor(handle.hairGroup, 'hair', hairColor);

  const { mesh, basePos, baseNorm, colorAttr, deltas } = handle;
  if (!mesh || !basePos || !baseNorm || !colorAttr) return;

  const mats = Array.isArray(mesh.material) ? mesh.material : [mesh.material];
  for (const mat of mats) {
    if (!(mat instanceof THREE.MeshStandardMaterial)) continue;
    if (mat.vertexColors !== showHeatmap) {
      mat.vertexColors = showHeatmap;
      mat.needsUpdate = true;
    }
    mat.color.set(showHeatmap ? '#ffffff' : skinColor);
  }

  for (const garment of handle.garments) {
    for (const [mat, defaults] of garment.materialDefaults) {
      const nextTransparent = showHeatmap ? true : defaults.transparent;
      const nextOpacity = showHeatmap ? Math.min(defaults.opacity, 0.3) : defaults.opacity;
      const nextDepthWrite = showHeatmap ? false : defaults.depthWrite;
      if (
        mat.transparent !== nextTransparent ||
        mat.opacity !== nextOpacity ||
        mat.depthWrite !== nextDepthWrite
      ) {
        mat.transparent = nextTransparent;
        mat.opacity = nextOpacity;
        mat.depthWrite = nextDepthWrite;
        mat.needsUpdate = true;
      }
    }
  }

  let activeBodyPos: Float32Array = basePos;
  if (points.length > 0) {
    const clamped = Math.max(0, Math.min(points.length - 1, cursor));
    const i0 = Math.floor(clamped);
    const i1 = Math.min(points.length - 1, i0 + 1);
    const a = clamped - i0;

    const d0 = deltas.get(points[i0].delta_key);
    const d1 = deltas.get(points[i1].delta_key);
    const dFirst = deltas.get(points[0].delta_key);

    if (d0 && d1) {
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
      activeBodyPos = arr;

      if (showHeatmap) {
        const cArr = colorAttr.array as Float32Array;
        const nVerts = posAttr.count;
        if (handle.day0Pos) {
          const day0 = handle.day0Pos;
          for (let v = 0; v < nVerts; v++) {
            const idx = v * 3;
            const dx = arr[idx] - day0[idx];
            const dy = arr[idx + 1] - day0[idx + 1];
            const dz = arr[idx + 2] - day0[idx + 2];
            const signedDisp = dx * baseNorm[idx] + dy * baseNorm[idx + 1] + dz * baseNorm[idx + 2];
            const rawU = Math.max(-1, Math.min(1, signedDisp / HEATMAP_RANGE_M));
            const w = Math.pow(Math.abs(rawU), 0.75);
            const target = rawU < 0 ? HEATMAP_LOSS : HEATMAP_GAIN;
            cArr[idx] = lerp(HEATMAP_NEUTRAL.r, target.r, w);
            cArr[idx + 1] = lerp(HEATMAP_NEUTRAL.g, target.g, w);
            cArr[idx + 2] = lerp(HEATMAP_NEUTRAL.b, target.b, w);
          }
        } else {
          for (let v = 0; v < nVerts; v++) {
            const idx = v * 3;
            cArr[idx] = HEATMAP_NEUTRAL.r;
            cArr[idx + 1] = HEATMAP_NEUTRAL.g;
            cArr[idx + 2] = HEATMAP_NEUTRAL.b;
          }
        }
        colorAttr.needsUpdate = true;
      }
    }
  }

  for (const garment of handle.garments) {
    if (garment.binding) {
      applyGarmentBinding(activeBodyPos, garment.binding, garment.mesh.geometry);
    }
  }
  if (handle.bodyHead && handle.studioHead) {
    if (handle.eyesGroup) {
      applyHeadTransform(activeBodyPos, handle.bodyHead, handle.studioHead, handle.eyesGroup);
    }
    if (handle.hairGroup) {
      const crossModel = Math.abs(handle.bodyHead.height / handle.studioHead.height - 1) > 1e-3;
      applyHairTransform(
        activeBodyPos,
        handle.bodyHead,
        handle.studioHead,
        handle.hairGroup,
        crossModel,
      );
    }
  }
}
