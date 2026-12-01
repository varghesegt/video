/**
 * Reusable 3D camera rig presets and drifting dust particles for MagnatesMedia mood.
 */
import * as THREE from 'three';

export function applyCameraPreset(camera, preset, progress, baseZ = 6.0, focus = new THREE.Vector3(0, 0, 0)) {
  const t = Math.max(0, Math.min(1, progress));
  const ease = t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
  const driftX = Math.sin(t * Math.PI * 2.0) * 0.05;
  const driftY = Math.cos(t * Math.PI * 1.5) * 0.035;

  switch (preset) {
    case 'dolly_in':
      camera.position.set(driftX, driftY, baseZ - ease * 1.15);
      break;
    case 'dolly_out':
      camera.position.set(driftX, driftY, baseZ - 1.1 + ease * 1.1);
      break;
    case 'orbit_left': {
      const angle = 0.22 - ease * 0.44;
      camera.position.set(Math.sin(angle) * baseZ, driftY + 0.12, Math.cos(angle) * baseZ);
      break;
    }
    case 'orbit_right': {
      const angle = -0.22 + ease * 0.44;
      camera.position.set(Math.sin(angle) * baseZ, driftY + 0.12, Math.cos(angle) * baseZ);
      break;
    }
    case 'whip_zoom': {
      const fast = Math.min(1, t / 0.28);
      const whip = 1 - Math.pow(1 - fast, 4);
      camera.position.set(driftX * 0.6, driftY * 0.6, baseZ + 2.2 - whip * 2.6 - t * 0.35);
      break;
    }
    case 'handheld_drift':
      camera.position.set(
        Math.sin(t * 7.2) * 0.11,
        Math.cos(t * 5.4) * 0.08,
        baseZ - ease * 0.45
      );
      break;
    case 'static_tilt':
    default:
      camera.position.set(0.18, -0.1, baseZ - ease * 0.3);
      break;
  }
  camera.lookAt(focus);
}

function createBokehSpriteTexture() {
  const c = document.createElement('canvas');
  c.width = 64;
  c.height = 64;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(32, 32, 2, 32, 32, 30);
  g.addColorStop(0, 'rgba(255,255,255,1)');
  g.addColorStop(0.35, 'rgba(255,255,255,0.65)');
  g.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 64, 64);
  const tex = new THREE.CanvasTexture(c);
  return tex;
}

export function createDustField(count = 260, accentHex = '#F5A623', isLight = false) {
  const positions = new Float32Array(count * 3);
  const seeds = new Float32Array(count);
  for (let i = 0; i < count; i++) {
    positions[i * 3] = (Math.random() - 0.5) * 14;
    positions[i * 3 + 1] = (Math.random() - 0.5) * 9;
    positions[i * 3 + 2] = (Math.random() - 0.5) * 8;
    seeds[i] = Math.random() * Math.PI * 2;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
  const spriteTex = createBokehSpriteTexture();
  const mat = new THREE.PointsMaterial({
    color: new THREE.Color(accentHex),
    map: spriteTex,
    size: isLight ? 0.11 : 0.09,
    transparent: true,
    opacity: isLight ? 0.28 : 0.52,
    blending: isLight ? THREE.NormalBlending : THREE.AdditiveBlending,
    depthWrite: false,
  });
  const points = new THREE.Points(geo, mat);
  const basePositions = positions.slice();

  return {
    points,
    update(progress) {
      const pos = geo.attributes.position.array;
      for (let i = 0; i < count; i++) {
        const s = seeds[i];
        pos[i * 3] = basePositions[i * 3] + Math.sin(progress * 4.0 + s) * 0.18;
        pos[i * 3 + 1] = basePositions[i * 3 + 1] + progress * 0.45 + Math.cos(progress * 3.0 + s) * 0.1;
      }
      geo.attributes.position.needsUpdate = true;
    },
    dispose() {
      spriteTex.dispose();
      geo.dispose();
      mat.dispose();
    },
  };
}
