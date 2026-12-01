/**
 * BrollHUDComposite (Full-Bleed Editorial B-Roll): 100% unobstructed live footage + minimal unboxed lower/top accent tag.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createBrollHUDScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'light' });

  const hudTitle = escapeHtml(params.hud_title || shot.asset_query || 'CONTEXT').toUpperCase();
  const hudStat = escapeHtml(params.hud_stat || '').toUpperCase();

  const tag = document.createElement('div');
  tag.style.cssText = `
    position:absolute;
    left:${isShorts ? '6%' : '5%'};
    top:${isShorts ? '9.5%' : '8%'};
    padding-left:16px;
    border-left:4px solid ${accent};
    max-width:${isShorts ? '84%' : '46%'};
    pointer-events:none;
  `;

  tag.innerHTML = `
    <div style="font-size:11px;font-weight:800;letter-spacing:0.24em;color:${accent};text-shadow:0 2px 12px rgba(0,0,0,0.92);margin-bottom:3px;">
      ${hudTitle.slice(0, 28)}
    </div>
    ${hudStat ? `<div style="font-family:${isLight ? "'Inter'" : "'Oswald'"},sans-serif;font-weight:800;font-size:${isShorts ? '32px' : '38px'};line-height:1.06;color:#FFFFFF;text-shadow:0 4px 20px rgba(0,0,0,0.95);">${hudStat}</div>` : ''}
    <div data-bar style="height:2.5px;width:0%;background:linear-gradient(90deg,${accent},transparent);border-radius:99px;margin-top:8px;"></div>
  `;
  hudLayer.appendChild(tag);
  const barEl = tag.querySelector('[data-bar]');

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const enter = helpers.easeOutExpo(Math.min(1, progress / 0.22));
      tag.style.opacity = enter.toFixed(3);
      tag.style.transform = `translateY(${((1 - enter) * 14).toFixed(1)}px)`;
      if (barEl) barEl.style.width = `${Math.round(helpers.clamp01(progress * 1.2) * 100)}%`;
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
