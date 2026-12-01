/**
 * MapFlyover3D (Johnny Harris / Vox Flat Editorial Map): 2D high-res Natural Earth atlas + animated Bezier flight path.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

let cachedAtlas = null;

async function loadWorldPolygons() {
  if (cachedAtlas) return cachedAtlas;
  try {
    const resp = await fetch('/assets/textures/countries-110m.json');
    if (!resp.ok) return null;
    const topo = await resp.json();
    const { scale, translate } = topo.transform;
    const decodedArcs = topo.arcs.map((arc) => {
      let x = 0;
      let y = 0;
      return arc.map(([dx, dy]) => {
        x += dx;
        y += dy;
        return [x * scale[0] + translate[0], y * scale[1] + translate[1]];
      });
    });

    const polygons = [];
    const extractRing = (ring) => {
      const coords = [];
      for (const idx of ring) {
        const pts = idx < 0 ? [...decodedArcs[~idx]].reverse() : decodedArcs[idx];
        coords.push(...pts);
      }
      return coords;
    };

    for (const geom of topo.objects.countries.geometries) {
      if (geom.type === 'Polygon') {
        polygons.push(geom.arcs.map(extractRing));
      } else if (geom.type === 'MultiPolygon') {
        for (const poly of geom.arcs) polygons.push(poly.map(extractRing));
      }
    }
    cachedAtlas = polygons;
    return polygons;
  } catch {
    return null;
  }
}

export async function createMapFlyoverScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#D9534F' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const fromCoords = params.from_coords || [37.3541, -121.9552];
  const toCoords = params.to_coords || [25.033, 121.5654];
  const fromLabel = escapeHtml(params.from_label || 'ORIGIN').toUpperCase();
  const toLabel = escapeHtml(params.to_label || 'DESTINATION').toUpperCase();

  const wrap = document.createElement('div');
  wrap.className = 'ae-glass';
  wrap.style.cssText = isShorts
    ? 'position:absolute;left:6%;right:6%;top:15%;bottom:28%;padding:18px;display:flex;flex-direction:column;gap:14px;'
    : 'position:absolute;left:8%;right:8%;top:12%;bottom:16%;padding:22px 26px;display:flex;flex-direction:column;gap:14px;';

  wrap.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;">
      <div>
        <div style="font-size:11px;font-weight:800;letter-spacing:0.22em;color:${accent};">GEOGRAPHIC VECTOR BRIEF</div>
        <div style="font-weight:800;font-size:${isShorts ? '22px' : '28px'};margin-top:2px;">${fromLabel} &rarr; ${toLabel}</div>
      </div>
      <div style="font-family:monospace;font-size:12px;opacity:0.75;">${fromCoords[0].toFixed(1)}, ${fromCoords[1].toFixed(1)}</div>
    </div>
    <div style="position:relative;flex:1;border-radius:10px;overflow:hidden;background:${isLight ? '#E7E0CF' : '#0B1320'};border:1px solid rgba(148,163,184,0.22);">
      <canvas data-map width="1600" height="800" style="width:100%;height:100%;object-fit:cover;display:block;"></canvas>
    </div>
  `;
  hudLayer.appendChild(wrap);

  const mapCanvas = wrap.querySelector('[data-map]');
  const ctx = mapCanvas.getContext('2d');
  const polys = await loadWorldPolygons();

  const drawFrame = (progress) => {
    const W = mapCanvas.width;
    const H = mapCanvas.height;
    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = isLight ? '#EFE8D8' : '#0A1220';
    ctx.fillRect(0, 0, W, H);

    // Subtle cartographic grid lines
    ctx.strokeStyle = isLight ? 'rgba(29,78,216,0.10)' : 'rgba(56,189,248,0.10)';
    ctx.lineWidth = 1;
    for (let x = 0; x <= W; x += 100) {
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke();
    }
    for (let y = 0; y <= H; y += 100) {
      ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke();
    }

    if (polys) {
      ctx.fillStyle = isLight ? '#C9D5E3' : '#1E3250';
      ctx.strokeStyle = isLight ? 'rgba(29,78,216,0.45)' : 'rgba(56,189,248,0.55)';
      ctx.lineWidth = 1.5;
      for (const rings of polys) {
        for (const ring of rings) {
          if (ring.length < 3) continue;
          ctx.beginPath();
          for (let i = 0; i < ring.length; i++) {
            const [lon, lat] = ring[i];
            const px = ((lon + 180) / 360) * W;
            const py = ((90 - lat) / 180) * H;
            if (i === 0) ctx.moveTo(px, py);
            else ctx.lineTo(px, py);
          }
          ctx.closePath();
          ctx.fill();
          ctx.stroke();
        }
      }
    }

    const toXY = ([lat, lon]) => [((lon + 180) / 360) * W, ((90 - lat) / 180) * H];
    const [x1, y1] = toXY(fromCoords);
    const [x2, y2] = toXY(toCoords);
    const mx = (x1 + x2) * 0.5;
    const my = Math.min(y1, y2) - Math.max(90, Math.abs(x2 - x1) * 0.22);

    // Draw progressive bezier trajectory arc
    const tMax = helpers.easeInOutCubic(Math.min(1, progress / 0.72));
    ctx.strokeStyle = accent;
    ctx.lineWidth = 5;
    ctx.lineCap = 'round';
    ctx.beginPath();
    const steps = 48;
    for (let i = 0; i <= Math.floor(steps * tMax); i++) {
      const t = i / steps;
      const bx = (1 - t) * (1 - t) * x1 + 2 * (1 - t) * t * mx + t * t * x2;
      const by = (1 - t) * (1 - t) * y1 + 2 * (1 - t) * t * my + t * t * y2;
      if (i === 0) ctx.moveTo(bx, by);
      else ctx.lineTo(bx, by);
    }
    ctx.stroke();

    // Pins & callout labels
    for (const [px, py, lbl, active] of [[x1, y1, fromLabel, true], [x2, y2, toLabel, tMax > 0.85]]) {
      ctx.fillStyle = active ? accent : 'rgba(148,163,184,0.6)';
      ctx.beginPath(); ctx.arc(px, py, active ? 10 : 7, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = isLight ? '#18181B' : '#FFFFFF';
      ctx.font = '800 18px Inter, sans-serif';
      ctx.fillText(lbl, Math.min(W - 180, px + 16), Math.max(28, py - 8));
    }
  };

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      drawFrame(progress);
      wrap.style.opacity = Math.min(1, progress / 0.16).toFixed(3);
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
