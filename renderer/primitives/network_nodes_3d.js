/**
 * NetworkNodes3D (AE Vector Ecosystem Hub): Photo medallions connected by animated SVG bezier arcs over footage.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';
import { attachAnimatedConnector } from '../core/editorial_fx.js';

export async function createNetworkNodesScene({ footageLayer, hudLayer, svgLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#00F0FF');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const centerLabel = escapeHtml(params.center_label || shot.asset_query || 'CORE SYSTEM').toUpperCase();
  const satLabels = Array.isArray(params.nodes) && params.nodes.length >= 3
    ? params.nodes.slice(0, 4)
    : ['PILLAR 01', 'PILLAR 02', 'PILLAR 03', 'PILLAR 04'];
  const nodeImages = Array.isArray(params.node_images) ? params.node_images : [];

  const w = meta.width || 1920;
  const h = meta.height || 1080;
  const cx = w * 0.5;
  const cy = h * (isShorts ? 0.44 : 0.50);

  const hub = document.createElement('div');
  hub.className = 'ae-glass';
  hub.style.cssText = `
    position:absolute;left:50%;top:${isShorts ? '44%' : '50%'};
    transform:translate(-50%,-50%);
    padding:16px 26px;border:2px solid ${accent};
    border-radius:999px;text-align:center;z-index:4;
  `;
  hub.innerHTML = `
    <div style="font-size:10px;font-weight:800;letter-spacing:0.24em;color:${accent};">SYSTEM HUB</div>
    <div style="font-weight:800;font-size:${isShorts ? '20px' : '24px'};">${centerLabel.slice(0, 22)}</div>
  `;
  hudLayer.appendChild(hub);

  const coords = isShorts
    ? [
        [24, 22],
        [76, 22],
        [24, 64],
        [76, 64],
      ]
    : [
        [20, 25],
        [80, 25],
        [20, 75],
        [80, 75],
      ];

  if (svgLayer) svgLayer.setAttribute('viewBox', `0 0 ${w} ${h}`);
  const connectors = [];
  const cards = [];

  for (let i = 0; i < satLabels.length; i++) {
    const [xp, yp] = coords[i % coords.length];
    const card = document.createElement('div');
    card.className = 'ae-glass';
    card.style.cssText = `
      position:absolute;left:${xp}%;top:${yp}%;
      transform:translate(-50%,-50%) scale(0.9);
      padding:14px 18px;display:flex;align-items:center;gap:14px;
      border-left:4px solid ${accent};max-width:${isShorts ? '42%' : '26%'};opacity:0;
    `;
    const thumb = nodeImages[i]
      ? `<img src="${escapeHtml(nodeImages[i])}" style="width:54px;height:54px;border-radius:50%;object-fit:cover;border:2px solid ${accent};flex-shrink:0;" />`
      : `<div style="width:44px;height:44px;border-radius:50%;background:${accent}33;border:2px solid ${accent};display:flex;align-items:center;justify-content:center;font-weight:800;color:${accent};">0${i + 1}</div>`;

    card.innerHTML = `
      ${thumb}
      <div style="font-weight:800;font-size:${isShorts ? '16px' : '19px'};line-height:1.2;">${escapeHtml(satLabels[i]).slice(0, 28)}</div>
    `;
    hudLayer.appendChild(card);
    cards.push({ el: card, delay: 0.10 + i * 0.11 });

    if (svgLayer) {
      connectors.push(attachAnimatedConnector(svgLayer, cx, cy, (xp / 100) * w, (yp / 100) * h, accent, false));
    }
  }

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const eHub = helpers.easeOutBack(Math.min(1, progress / 0.22));
      hub.style.transform = `translate(-50%,-50%) scale(${(0.85 + 0.15 * eHub).toFixed(4)})`;
      hub.style.opacity = Math.min(1, progress / 0.14).toFixed(3);
      cards.forEach((c) => {
        const local = Math.max(0, Math.min(1, (progress - c.delay) / 0.24));
        const e = helpers.easeOutBack(local);
        c.el.style.opacity = Math.min(1, local * 2.2).toFixed(3);
        c.el.style.transform = `translate(-50%,-50%) scale(${(0.88 + 0.12 * e).toFixed(4)})`;
      });
      connectors.forEach((conn) => conn.setProgress(Math.max(0, Math.min(1, (progress - 0.12) / 0.45))));
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
