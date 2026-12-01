/**
 * DepthParallax3D (AE 2.5D Layer Engine): Crisp full-bleed Ken Burns + parallax cutout composite & editorial badge.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createDepthParallaxScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'light', disableVideo: Boolean(params.subject_cutout) });

  let cutoutImg = null;
  if (params.subject_cutout) {
    cutoutImg = document.createElement('img');
    cutoutImg.src = params.subject_cutout;
    cutoutImg.style.cssText = `
      position:absolute;left:50%;bottom:${isShorts ? '18%' : '4%'};
      max-height:${isShorts ? '68vh' : '86vh'};width:auto;
      transform:translateX(-50%);object-fit:contain;
      filter:drop-shadow(0 28px 60px rgba(0,0,0,0.65));
      pointer-events:none;
    `;
    hudLayer.appendChild(cutoutImg);
  }

  const badgeText = params.label_badge || params.year_label || shot.asset_query;
  const badgeEl = document.createElement('div');
  if (badgeText) {
    badgeEl.className = 'ae-glass';
    badgeEl.style.cssText = `
      position:absolute;
      top:${isShorts ? '12%' : '6%'};
      left:${isShorts ? '6%' : '5%'};
      padding:12px 22px;
      border-left:4px solid ${accent};
      display:flex;flex-direction:column;gap:3px;
      max-width:${isShorts ? '84%' : '54%'};
    `;
    badgeEl.innerHTML = `
      <span style="font-family:'Inter',sans-serif;font-weight:800;font-size:12px;letter-spacing:0.22em;color:${accent};">
        ${isLight ? 'KEY CONCEPT' : 'ARCHIVAL EXHIBIT'}
      </span>
      <span style="font-family:'Inter',sans-serif;font-weight:800;font-size:${isShorts ? '22px' : '24px'};">
        ${escapeHtml(String(badgeText).toUpperCase().slice(0, 42))}
      </span>
    `;
    hudLayer.appendChild(badgeEl);
  }

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      if (cutoutImg) {
        const sc = 1.0 + progress * 0.11;
        const tx = Math.sin(progress * Math.PI) * 14;
        cutoutImg.style.transform = `translateX(calc(-50% + ${tx.toFixed(1)}px)) scale(${sc.toFixed(4)})`;
      }
      if (badgeEl.parentElement) {
        const p = helpers.easeOutExpo(Math.min(1, progress / 0.25));
        badgeEl.style.opacity = p.toFixed(3);
        badgeEl.style.transform = `translateX(${((1 - p) * -28).toFixed(1)}px)`;
      }
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
