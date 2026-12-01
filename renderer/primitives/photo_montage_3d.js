/**
 * PhotoMontage3D (DaVinci Flash-Cut Engine): High-retention full-bleed multi-photo cut edit + index pill.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createPhotoMontageScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  // Put gallery photos into cut_photos so createCinemaBackdrop drives full-bleed Ken Burns + cut flashes!
  const montagePhotos = Array.isArray(params.photos) && params.photos.length
    ? params.photos
    : (Array.isArray(params.cut_photos) ? params.cut_photos : []);
  const patchedShot = {
    ...shot,
    params: { ...params, cut_photos: montagePhotos.length ? montagePhotos : params.cut_photos },
  };
  const backdrop = await createCinemaBackdrop(footageLayer, patchedShot, meta, { scrim: 'light', disableVideo: true });

  const total = Math.max(1, backdrop.photoCount || 1);
  const label = escapeHtml(params.montage_label || params.title || shot.asset_query || 'VISUAL ARCHIVE').toUpperCase();

  const hud = document.createElement('div');
  hud.style.cssText = `
    position:absolute;
    top:${isShorts ? '9.5%' : '7%'};
    left:${isShorts ? '6%' : '5%'};
    padding-left:14px;
    border-left:4px solid ${accent};
    display:flex;flex-direction:column;gap:8px;
    pointer-events:none;
  `;
  const dotsHtml = Array.from(
    { length: total },
    (_, idx) => `<span data-dot="${idx}" style="width:${idx === 0 ? '26px' : '8px'};height:6px;border-radius:99px;background:${idx === 0 ? accent : 'rgba(255,255,255,0.40)'};display:inline-block;box-shadow:0 2px 8px rgba(0,0,0,0.6);"></span>`
  ).join('');

  hud.innerHTML = `
    <div>
      <div style="font-size:11px;font-weight:800;letter-spacing:0.22em;color:${accent};text-shadow:0 2px 10px rgba(0,0,0,0.92);">VISUAL SEQUENCE</div>
      <div style="font-family:'Oswald','Inter',sans-serif;font-weight:800;font-size:${isShorts ? '26px' : '28px'};color:#FFFFFF;text-shadow:0 4px 18px rgba(0,0,0,0.95);margin-top:2px;">${label.slice(0, 34)}</div>
    </div>
    <div style="display:flex;gap:6px;align-items:center;">${dotsHtml}</div>
  `;
  hudLayer.appendChild(hud);
  const dotEls = Array.from(hud.querySelectorAll('[data-dot]'));

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const activeIdx = Math.min(total - 1, Math.floor(progress * total));
      dotEls.forEach((d, idx) => {
        d.style.background = idx === activeIdx ? accent : 'rgba(148,163,184,0.45)';
        d.style.width = idx === activeIdx ? '24px' : '8px';
      });
      const enter = helpers.easeOutExpo(Math.min(1, progress / 0.2));
      hud.style.opacity = enter.toFixed(3);
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
