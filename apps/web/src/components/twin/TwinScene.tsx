import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { prefersReducedMotion } from '../../charts/theme';
import type { BodyModelResponse, TwinPointRow } from '../../api/client';
import type { TwinProfile } from './twinProfile';

interface TwinSceneProps {
  modelUrl: string;
  hairUrl?: string;
  point: TwinPointRow;
  reference: BodyModelResponse['reference'];
  profile: TwinProfile;
  ariaLabel: string;
  fallbackLabel: string;
}

interface SceneHandle {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  model: THREE.Group | null;
  hair: THREE.Group | null;
  lights: THREE.Light[];
}

export function TwinScene({ modelUrl, hairUrl, point, reference, profile, ariaLabel, fallbackLabel }: TwinSceneProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const sceneRef = useRef<SceneHandle | null>(null);
  const generationRef = useRef(0);
  const propsRef = useRef({ point, reference, profile });
  const [unavailable, setUnavailable] = useState(false);
  propsRef.current = { point, reference, profile };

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
    host.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, 1, 0.1, 100);
    camera.position.set(0, 1.05, 3.4);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enablePan = false;
    controls.minDistance = 1.8;
    controls.maxDistance = 6;
    controls.target.set(0, 0.9, 0);
    controls.update();

    const hemisphere = new THREE.HemisphereLight(0xdcecff, 0x253044, 1.15);
    const key = new THREE.DirectionalLight(0xffffff, 1.9);
    key.position.set(1.6, 3.0, 2.4);
    const fill = new THREE.DirectionalLight(0x9ecbff, 0.85);
    fill.position.set(-2.2, 1.5, -1.8);
    scene.add(hemisphere, key, fill);

    const handle: SceneHandle = {
      renderer,
      scene,
      camera,
      controls,
      model: null,
      hair: null,
      lights: [hemisphere, key, fill],
    };
    sceneRef.current = handle;

    new GLTFLoader().load(
      modelUrl,
      (gltf) => {
        if (generation !== generationRef.current) return;
        handle.model = gltf.scene;
        scene.add(gltf.scene);
        applyModel(handle, propsRef.current);
      },
      undefined,
      (error: unknown) => {
        if (generation !== generationRef.current) return;
        console.error('Digital Twin model failed to load', error);
        setUnavailable(true);
      },
    );

    if (hairUrl) {
      new GLTFLoader().load(
        hairUrl,
        (gltf) => {
          if (generation !== generationRef.current) return;
          handle.hair = gltf.scene;
          scene.add(gltf.scene);
          applyModel(handle, propsRef.current);
        },
        undefined,
        (error: unknown) => {
          if (generation !== generationRef.current) return;
          console.error('Digital Twin hair failed to load', error);
        },
      );
    }

    const resize = () => {
      const width = Math.max(host.clientWidth, 1);
      const height = Math.max(host.clientHeight, 1);
      renderer.setSize(width, height, false);
      camera.aspect = width / height;
      camera.updateProjectionMatrix();
      renderer.setPixelRatio(
        Math.min(window.devicePixelRatio || 1, propsRef.current.profile.preset === 'studio' ? 2 : 1.5),
      );
    };
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(host);

    renderer.setAnimationLoop(() => {
      if (document.visibilityState === 'hidden') return;
      const active = propsRef.current.profile.autoRotate && !prefersReducedMotion();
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
      sceneRef.current = null;
    };
  }, [modelUrl, hairUrl]);

  useEffect(() => {
    const handle = sceneRef.current;
    if (handle) applyModel(handle, { point, reference, profile });
  }, [point, reference, profile]);

  return (
    <div
      ref={hostRef}
      role="img"
      aria-label={ariaLabel}
      className="relative h-[min(70vh,620px)] w-full overflow-hidden rounded-xl border border-white/[0.08] bg-[#080c18]"
    >
      {unavailable ? (
        <p className="absolute inset-x-2 top-2 rounded-lg border border-white/10 bg-[#080c18] p-4 text-sm text-slate-300">
          {fallbackLabel}
        </p>
      ) : null}
    </div>
  );
}

function applyModel(
  handle: SceneHandle,
  { point, reference, profile }: Pick<TwinSceneProps, 'point' | 'reference' | 'profile'>,
) {
  const model = handle.model;
  if (!model) return;
  const scale = (profile.heightCm ?? point.inputs.height_cm) / reference.height_cm;
  model.scale.setScalar(scale);
  if (handle.hair) handle.hair.scale.setScalar(scale);
  handle.controls.target.set(0, 0.9 * scale, 0);
  handle.controls.update();

  const studio = profile.preset === 'studio';
  handle.lights[0].intensity = studio ? 0.85 : 1.15;
  handle.lights[1].intensity = studio ? 2.3 : 1.9;
  handle.lights[2].intensity = studio ? 1.25 : 0.85;
  handle.renderer.setPixelRatio(
    Math.min(window.devicePixelRatio || 1, studio ? 2 : 1.5),
  );

  const applyToObject = (root: THREE.Group) => {
    root.traverse((object) => {
      if (!(object instanceof THREE.Mesh)) return;
      const influences = object.morphTargetInfluences;
      const dictionary = object.morphTargetDictionary;
      if (influences && dictionary) {
        for (const [name, value] of Object.entries(point.morphs)) {
          const index = dictionary[name];
          if (index !== undefined) influences[index] = value;
        }
      }
      const materials = Array.isArray(object.material) ? object.material : [object.material];
      for (const material of materials) {
        if (!(material instanceof THREE.MeshStandardMaterial)) continue;
        if (material.name === 'skin') material.color.set(profile.skin);
        if (material.name === 'hair') material.color.set(profile.hair);
        if (material.name === 'eyes') material.color.set(profile.eyes);
      }
    });
  };
  applyToObject(model);
  if (handle.hair) applyToObject(handle.hair);
}
