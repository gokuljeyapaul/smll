// Bends a car's skin where it was hit.

// Push the skin in around a point (in the mesh's own space). Dents stay until the next street.
export function dent(mesh, at, dir, depth, radius) {
  const g = mesh.geometry, p = g.attributes.position, hit = [];
  for (let i = 0; i < p.count; i++) {
    const x = p.getX(i), y = p.getY(i), z = p.getZ(i), d = Math.hypot(x - at[0], (y - at[1]) * 0.8, z - at[2]); if (d > radius) continue; hit.push(i);
    const k = (1 - (d / radius) ** 2) ** 2 * depth * (0.72 + 0.4 * Math.sin(x * 23 + y * 31) * Math.sin(z * 27)); p.setXYZ(i, x + dir[0] * k, y - k * 0.12, z + dir[2] * k);
  }
  if (!hit.length) return;
  // Fresh shading for the bent part only; the rest keeps the smooth finish it came with.
  const n = g.attributes.normal, old = n.clone(); g.computeVertexNormals(); const bent = new Set(hit);
  for (let i = 0; i < n.count; i++) if (!bent.has(i)) n.setXYZ(i, old.getX(i), old.getY(i), old.getZ(i));
  p.needsUpdate = n.needsUpdate = true; g.computeBoundingSphere();
}
