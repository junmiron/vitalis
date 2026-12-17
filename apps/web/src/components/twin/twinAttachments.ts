import * as THREE from 'three';

export interface HeadMetrics {
  headIndices: Uint32Array;
  centroid: [number, number, number];
  radius: number;
  minY: number;
  height: number;
  craniumIndices: Uint32Array;
  craniumMin: [number, number, number];
  craniumMax: [number, number, number];
}

export interface GarmentBinding {
  triIndices: Uint32Array;
  bary: Float32Array;
  normalOffsets: Float32Array;
  sqrtArea0: Float32Array;
}

function computeSubsetBounds(
  positions: ArrayLike<number>,
  indices: ArrayLike<number>,
): { min: [number, number, number]; max: [number, number, number] } {
  if (indices.length === 0) {
    return { min: [0, 0, 0], max: [1e-4, 1e-4, 1e-4] };
  }
  let minX = Infinity;
  let minY = Infinity;
  let minZ = Infinity;
  let maxX = -Infinity;
  let maxY = -Infinity;
  let maxZ = -Infinity;
  for (let k = 0; k < indices.length; k++) {
    const off = indices[k] * 3;
    const x = positions[off];
    const y = positions[off + 1];
    const z = positions[off + 2];
    if (x < minX) minX = x;
    if (y < minY) minY = y;
    if (z < minZ) minZ = z;
    if (x > maxX) maxX = x;
    if (y > maxY) maxY = y;
    if (z > maxZ) maxZ = z;
  }
  return { min: [minX, minY, minZ], max: [maxX, maxY, maxZ] };
}

/** Collect top-12% head and top-9% cranium vertices with centroid, RMS radius, and bounds. */
export function computeHeadMetrics(positions: ArrayLike<number>): HeadMetrics {
  const nVerts = Math.floor(positions.length / 3);
  if (nVerts === 0) {
    return {
      headIndices: new Uint32Array(0),
      centroid: [0, 0, 0],
      radius: 1e-4,
      minY: 0,
      height: 1e-4,
      craniumIndices: new Uint32Array(0),
      craniumMin: [0, 0, 0],
      craniumMax: [1e-4, 1e-4, 1e-4],
    };
  }

  let minY = Infinity;
  let maxY = -Infinity;
  for (let i = 0; i < nVerts; i++) {
    const y = positions[i * 3 + 1];
    if (y < minY) minY = y;
    if (y > maxY) maxY = y;
  }
  const height = Math.max(maxY - minY, 1e-4);
  const headThreshold = minY + height * 0.88;
  const craniumThreshold = minY + height * 0.91;

  const indices: number[] = [];
  const craniumList: number[] = [];
  let sumX = 0;
  let sumY = 0;
  let sumZ = 0;
  for (let i = 0; i < nVerts; i++) {
    const idx = i * 3;
    const y = positions[idx + 1];
    if (y > headThreshold) {
      indices.push(i);
      sumX += positions[idx];
      sumY += y;
      sumZ += positions[idx + 2];
    }
    if (y > craniumThreshold) {
      craniumList.push(i);
    }
  }

  const count = Math.max(indices.length, 1);
  const cx = sumX / count;
  const cy = sumY / count;
  const cz = sumZ / count;

  let sumSqDist = 0;
  for (const vi of indices) {
    const idx = vi * 3;
    const dx = positions[idx] - cx;
    const dy = positions[idx + 1] - cy;
    const dz = positions[idx + 2] - cz;
    sumSqDist += dx * dx + dy * dy + dz * dz;
  }
  const radius = Math.max(Math.sqrt(sumSqDist / count), 1e-4);
  const craniumIndices = new Uint32Array(craniumList);
  const craniumBounds = computeSubsetBounds(positions, craniumIndices);

  return {
    headIndices: new Uint32Array(indices),
    centroid: [cx, cy, cz],
    radius,
    minY,
    height,
    craniumIndices,
    craniumMin: craniumBounds.min,
    craniumMax: craniumBounds.max,
  };
}

/** Track deformed head centroid and scale and align an overlay group (eyes or hair). */
export function applyHeadTransform(
  deformedBodyPos: ArrayLike<number>,
  bodyHead: HeadMetrics,
  studioHead: HeadMetrics,
  group: THREE.Group,
): void {
  const headIdx = bodyHead.headIndices;
  const count = headIdx.length;
  if (count === 0) return;

  let sumX = 0;
  let sumY = 0;
  let sumZ = 0;
  for (let k = 0; k < count; k++) {
    const idx = headIdx[k] * 3;
    sumX += deformedBodyPos[idx];
    sumY += deformedBodyPos[idx + 1];
    sumZ += deformedBodyPos[idx + 2];
  }
  const cx1 = sumX / count;
  const cy1 = sumY / count;
  const cz1 = sumZ / count;

  let sumSq = 0;
  for (let k = 0; k < count; k++) {
    const idx = headIdx[k] * 3;
    const dx = deformedBodyPos[idx] - cx1;
    const dy = deformedBodyPos[idx + 1] - cy1;
    const dz = deformedBodyPos[idx + 2] - cz1;
    sumSq += dx * dx + dy * dy + dz * dz;
  }
  const r1 = Math.max(Math.sqrt(sumSq / count), 1e-4);
  const s = r1 / studioHead.radius;

  group.scale.setScalar(s);
  group.position.set(
    cx1 - s * studioHead.centroid[0],
    cy1 - s * studioHead.centroid[1],
    cz1 - s * studioHead.centroid[2],
  );
}

/** Align hair overlay anisotropically using top-9% cranium bounds and crown-top anchor. */
export function applyHairTransform(
  deformedBodyPos: ArrayLike<number>,
  bodyHead: HeadMetrics,
  studioHead: HeadMetrics,
  group: THREE.Group,
  crossModel: boolean,
): void {
  if (bodyHead.craniumIndices.length === 0 || studioHead.craniumIndices.length === 0) return;

  const { min: aMin, max: aMax } = computeSubsetBounds(deformedBodyPos, bodyHead.craniumIndices);
  const sMin = studioHead.craniumMin;
  const sMax = studioHead.craniumMax;

  const sSizeX = Math.max(sMax[0] - sMin[0], 1e-4);
  const sSizeY = Math.max(sMax[1] - sMin[1], 1e-4);
  const sSizeZ = Math.max(sMax[2] - sMin[2], 1e-4);

  const aSizeX = Math.max(aMax[0] - aMin[0], 1e-4);
  const aSizeY = Math.max(aMax[1] - aMin[1], 1e-4);
  const aSizeZ = Math.max(aMax[2] - aMin[2], 1e-4);

  const inflateX = crossModel ? 1.06 : 1;
  const inflateY = crossModel ? 1.06 : 1;
  const inflateZ = crossModel ? 1.07 : 1;
  const crownLift = crossModel ? 0.008 : 0;

  const sx = (aSizeX / sSizeX) * inflateX;
  const sy = (aSizeY / sSizeY) * inflateY;
  const sz = (aSizeZ / sSizeZ) * inflateZ;

  const sAnchorX = (sMin[0] + sMax[0]) / 2;
  const sAnchorY = sMax[1];
  const sAnchorZ = (sMin[2] + sMax[2]) / 2;

  const aAnchorX = (aMin[0] + aMax[0]) / 2;
  const aAnchorY = aMax[1] + crownLift;
  const aAnchorZ = (aMin[2] + aMax[2]) / 2;

  group.scale.set(sx, sy, sz);
  group.position.set(
    aAnchorX - sx * sAnchorX,
    aAnchorY - sy * sAnchorY,
    aAnchorZ - sz * sAnchorZ,
  );
}

/** Bind garment rest vertices onto nearest body surface triangles with area-scaled offsets. */
export function bindGarmentToBody(
  bodyPos: ArrayLike<number>,
  bodyIndex: ArrayLike<number>,
  garmentPos: ArrayLike<number>,
  yShift: number,
  scaleFactor: number,
  minNormalOffset?: number,
): GarmentBinding {
  const mVerts = Math.floor(garmentPos.length / 3);
  const triIndices = new Uint32Array(mVerts * 3);
  const bary = new Float32Array(mVerts * 3);
  const normalOffsets = new Float32Array(mVerts);
  const sqrtArea0 = new Float32Array(mVerts);

  if (mVerts === 0 || bodyIndex.length < 3) {
    return { triIndices, bary, normalOffsets, sqrtArea0 };
  }

  let gMinY = Infinity;
  let gMaxY = -Infinity;
  const gxArr = new Float64Array(mVerts);
  const gyArr = new Float64Array(mVerts);
  const gzArr = new Float64Array(mVerts);
  for (let i = 0; i < mVerts; i++) {
    const gx = garmentPos[i * 3] * scaleFactor;
    const gy = (garmentPos[i * 3 + 1] - yShift) * scaleFactor;
    const gz = garmentPos[i * 3 + 2] * scaleFactor;
    gxArr[i] = gx;
    gyArr[i] = gy;
    gzArr[i] = gz;
    if (gy < gMinY) gMinY = gy;
    if (gy > gMaxY) gMaxY = gy;
  }

  const nTris = Math.floor(bodyIndex.length / 3);
  const cellSize = 0.04;
  const invCell = 1 / cellSize;
  const grid = new Map<string, number[]>();
  const filteredTris: number[] = [];
  const triCx = new Float64Array(nTris);
  const triCy = new Float64Array(nTris);
  const triCz = new Float64Array(nTris);

  for (let t = 0; t < nTris; t++) {
    const ia = bodyIndex[t * 3] * 3;
    const ib = bodyIndex[t * 3 + 1] * 3;
    const ic = bodyIndex[t * 3 + 2] * 3;
    const cx = (bodyPos[ia] + bodyPos[ib] + bodyPos[ic]) / 3;
    const cy = (bodyPos[ia + 1] + bodyPos[ib + 1] + bodyPos[ic + 1]) / 3;
    const cz = (bodyPos[ia + 2] + bodyPos[ib + 2] + bodyPos[ic + 2]) / 3;
    triCx[t] = cx;
    triCy[t] = cy;
    triCz[t] = cz;

    if (cy < gMinY - 0.12 || cy > gMaxY + 0.12) continue;
    filteredTris.push(t);
    const ix = Math.floor(cx * invCell);
    const iy = Math.floor(cy * invCell);
    const iz = Math.floor(cz * invCell);
    const key = `${ix},${iy},${iz}`;
    let bucket = grid.get(key);
    if (!bucket) {
      bucket = [];
      grid.set(key, bucket);
    }
    bucket.push(t);
  }

  const findNearestTri = (gx: number, gy: number, gz: number): number => {
    const ix = Math.floor(gx * invCell);
    const iy = Math.floor(gy * invCell);
    const iz = Math.floor(gz * invCell);

    for (const r of [1, 2]) {
      let bestTri = -1;
      let bestDistSq = Infinity;
      for (let dx = -r; dx <= r; dx++) {
        for (let dy = -r; dy <= r; dy++) {
          for (let dz = -r; dz <= r; dz++) {
            const bucket = grid.get(`${ix + dx},${iy + dy},${iz + dz}`);
            if (!bucket) continue;
            for (const t of bucket) {
              const ddx = gx - triCx[t];
              const ddy = gy - triCy[t];
              const ddz = gz - triCz[t];
              const d2 = ddx * ddx + ddy * ddy + ddz * ddz;
              if (d2 < bestDistSq) {
                bestDistSq = d2;
                bestTri = t;
              }
            }
          }
        }
      }
      if (bestTri !== -1) return bestTri;
    }

    let bestTri = 0;
    let bestDistSq = Infinity;
    const pool = filteredTris.length > 0 ? filteredTris : null;
    if (pool) {
      for (const t of pool) {
        const ddx = gx - triCx[t];
        const ddy = gy - triCy[t];
        const ddz = gz - triCz[t];
        const d2 = ddx * ddx + ddy * ddy + ddz * ddz;
        if (d2 < bestDistSq) {
          bestDistSq = d2;
          bestTri = t;
        }
      }
      return bestTri;
    }
    for (let t = 0; t < nTris; t++) {
      const ddx = gx - triCx[t];
      const ddy = gy - triCy[t];
      const ddz = gz - triCz[t];
      const d2 = ddx * ddx + ddy * ddy + ddz * ddz;
      if (d2 < bestDistSq) {
        bestDistSq = d2;
        bestTri = t;
      }
    }
    return bestTri;
  };

  for (let i = 0; i < mVerts; i++) {
    const gx = gxArr[i];
    const gy = gyArr[i];
    const gz = gzArr[i];
    const t = findNearestTri(gx, gy, gz);

    const ia = bodyIndex[t * 3];
    const ib = bodyIndex[t * 3 + 1];
    const ic = bodyIndex[t * 3 + 2];
    const o = i * 3;
    triIndices[o] = ia;
    triIndices[o + 1] = ib;
    triIndices[o + 2] = ic;

    const aOff = ia * 3;
    const bOff = ib * 3;
    const cOff = ic * 3;
    const ax = bodyPos[aOff];
    const ay = bodyPos[aOff + 1];
    const az = bodyPos[aOff + 2];

    const v0x = bodyPos[bOff] - ax;
    const v0y = bodyPos[bOff + 1] - ay;
    const v0z = bodyPos[bOff + 2] - az;
    const v1x = bodyPos[cOff] - ax;
    const v1y = bodyPos[cOff + 1] - ay;
    const v1z = bodyPos[cOff + 2] - az;
    const v2x = gx - ax;
    const v2y = gy - ay;
    const v2z = gz - az;

    const d00 = v0x * v0x + v0y * v0y + v0z * v0z;
    const d01 = v0x * v1x + v0y * v1y + v0z * v1z;
    const d11 = v1x * v1x + v1y * v1y + v1z * v1z;
    const d20 = v2x * v0x + v2y * v0y + v2z * v0z;
    const d21 = v2x * v1x + v2y * v1y + v2z * v1z;

    const rawDenom = d00 * d11 - d01 * d01;
    const denom = Math.abs(rawDenom) > 1e-12 ? rawDenom : 1e-12;
    let vw = (d11 * d20 - d01 * d21) / denom;
    let ww = (d00 * d21 - d01 * d20) / denom;
    let uw = 1 - vw - ww;

    uw = Math.max(-0.5, Math.min(1.5, uw));
    vw = Math.max(-0.5, Math.min(1.5, vw));
    ww = Math.max(-0.5, Math.min(1.5, ww));
    const sumW = uw + vw + ww;
    const normW = Math.abs(sumW) > 1e-9 ? sumW : 1;
    uw /= normW;
    vw /= normW;
    ww /= normW;

    bary[o] = uw;
    bary[o + 1] = vw;
    bary[o + 2] = ww;

    const projX = uw * ax + vw * bodyPos[bOff] + ww * bodyPos[cOff];
    const projY = uw * ay + vw * bodyPos[bOff + 1] + ww * bodyPos[cOff + 1];
    const projZ = uw * az + vw * bodyPos[bOff + 2] + ww * bodyPos[cOff + 2];

    const crX = v0y * v1z - v0z * v1y;
    const crY = v0z * v1x - v0x * v1z;
    const crZ = v0x * v1y - v0y * v1x;
    const area0 = Math.sqrt(crX * crX + crY * crY + crZ * crZ);
    const safeArea = area0 > 1e-12 ? area0 : 1;
    const n0x = crX / safeArea;
    const n0y = crY / safeArea;
    const n0z = crZ / safeArea;

    let nOff = (gx - projX) * n0x + (gy - projY) * n0y + (gz - projZ) * n0z;
    if (minNormalOffset !== undefined && nOff < minNormalOffset) {
      nOff = minNormalOffset;
    }
    normalOffsets[i] = nOff;
    sqrtArea0[i] = Math.sqrt(Math.max(area0, 1e-12));
  }

  return { triIndices, bary, normalOffsets, sqrtArea0 };
}

/** Deform bound garment vertices along the active body vertex buffer. */
export function applyGarmentBinding(
  deformedBodyPos: ArrayLike<number>,
  binding: GarmentBinding,
  targetGeom: THREE.BufferGeometry,
): void {
  const posAttr = targetGeom.attributes.position as THREE.BufferAttribute | undefined;
  if (!posAttr) return;
  const out = posAttr.array as Float32Array;
  const { triIndices, bary, normalOffsets, sqrtArea0 } = binding;
  const mVerts = normalOffsets.length;

  for (let i = 0; i < mVerts; i++) {
    const o = i * 3;
    const aOff = triIndices[o] * 3;
    const bOff = triIndices[o + 1] * 3;
    const cOff = triIndices[o + 2] * 3;

    const ax = deformedBodyPos[aOff];
    const ay = deformedBodyPos[aOff + 1];
    const az = deformedBodyPos[aOff + 2];
    const bx = deformedBodyPos[bOff];
    const by = deformedBodyPos[bOff + 1];
    const bz = deformedBodyPos[bOff + 2];
    const cx = deformedBodyPos[cOff];
    const cy = deformedBodyPos[cOff + 1];
    const cz = deformedBodyPos[cOff + 2];

    const u = bary[o];
    const v = bary[o + 1];
    const w = bary[o + 2];

    const baseX = u * ax + v * bx + w * cx;
    const baseY = u * ay + v * by + w * cy;
    const baseZ = u * az + v * bz + w * cz;

    const e0x = bx - ax;
    const e0y = by - ay;
    const e0z = bz - az;
    const e1x = cx - ax;
    const e1y = cy - ay;
    const e1z = cz - az;

    const crX = e0y * e1z - e0z * e1y;
    const crY = e0z * e1x - e0x * e1z;
    const crZ = e0x * e1y - e0y * e1x;
    const area = Math.sqrt(crX * crX + crY * crY + crZ * crZ);
    const safeArea = area > 1e-12 ? area : 1;
    const scale = Math.sqrt(Math.max(area, 1e-12)) / sqrtArea0[i];
    const disp = (normalOffsets[i] * scale) / safeArea;

    out[o] = baseX + crX * disp;
    out[o + 1] = baseY + crY * disp;
    out[o + 2] = baseZ + crZ * disp;
  }
  posAttr.needsUpdate = true;
  targetGeom.computeVertexNormals();
}

/** Dispose geometries, materials, and textures in an Object3D subtree. */
export function disposeObject3D(root: THREE.Object3D): void {
  root.traverse((object) => {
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
}
