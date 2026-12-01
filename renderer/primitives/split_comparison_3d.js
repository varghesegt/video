/**
 * SplitComparison3D (DaVinci Split-Screen Wipe): Dual real photography split panels + glowing animated divider.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createSplitComparisonScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const params = shot.params || {};
  const leftAccent = params.left_color || '#E53935';
  const rightAccent = params.right_color || shot.accent_color || (isLight ? '#1D4ED8' : '#29B6F6');
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const splitWrap = document.createElement('div');
  splitWrap.style.cssText = 'position:absolute;inset:0;display:grid;' + (isShorts ? 'grid-template-rows:1fr 1fr;' : 'grid-template-columns:1fr 1fr;');

  const mkPanel = (label, stat, detail, col, imgUrl, side) => {
    const p = document.createElement('div');
    p.style.cssText = `
      position:relative;overflow:hidden;
      display:flex;flex-direction:column;justify-content:center;
      padding:${isShorts ? (side === 'left' ? '15% 8% 4% 8%' : '4% 8% 28% 8%') : '10% 7%'};
    `;
    const bgPhoto = imgUrl
      ? `<div style="position:absolute;inset:0;background-image:url('${escapeHtml(imgUrl)}');background-size:cover;background-position:center;filter:brightness(0.42) contrast(1.10);"></div>`
      : '';
    p.innerHTML = `
      ${bgPhoto}
      <div style="position:relative;z-index:2;padding-left:18px;border-left:5px solid ${col};">
        <div style="font-size:12px;font-weight:800;letter-spacing:0.24em;color:${col};text-shadow:0 2px 12px rgba(0,0,0,0.95);margin-bottom:6px;">${escapeHtml(label).toUpperCase()}</div>
        <div style="font-family:${isLight ? "'Inter'" : "'Oswald'"},sans-serif;font-weight:900;font-size:${isShorts ? '44px' : '56px'};line-height:1.02;color:#FFFFFF;text-shadow:0 8px 30px rgba(0,0,0,0.95);">${escapeHtml(stat)}</div>
        <div style="font-size:${isShorts ? '18px' : '20px'};color:#E2E8F0;margin-top:10px;line-height:1.42;max-width:560px;text-shadow:0 4px 16px rgba(0,0,0,0.95);">${escapeHtml(detail)}</div>
      </div>
    `;
    return p;
  };

  const pLeft = mkPanel(
    params.left_label || 'SURFACE BELIEF',
    params.left_stat || 'BEFORE',
    params.left_detail || 'Conventional view misses hidden driver.',
    leftAccent,
    params.left_image || params.bg_image,
    'left'
  );
  const pRight = mkPanel(
    params.right_label || 'REAL MECHANISM',
    params.right_stat || 'REALITY',
    params.right_detail || shot.narration_text.slice(0, 88),
    rightAccent,
    params.right_image || params.bg_image,
    'right'
  );
  splitWrap.append(pLeft, pRight);
  hudLayer.appendChild(splitWrap);

  const divider = document.createElement('div');
  divider.style.cssText = isShorts
    ? `position:absolute;left:0;right:0;top:50%;height:4px;background:linear-gradient(90deg,${leftAccent},${rightAccent});box-shadow:0 0 24px ${rightAccent};z-index:3;`
    : `position:absolute;top:0;bottom:0;left:50%;width:4px;background:linear-gradient(180deg,${leftAccent},${rightAccent});box-shadow:0 0 24px ${rightAccent};z-index:3;`;
  hudLayer.appendChild(divider);

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const e1 = helpers.easeOutExpo(Math.min(1, progress / 0.25));
      const e2 = helpers.easeOutExpo(Math.max(0, Math.min(1, (progress - 0.12) / 0.28)));
      pLeft.style.opacity = e1.toFixed(3);
      pLeft.style.transform = `translateY(${((1 - e1) * 20).toFixed(1)}px)`;
      pRight.style.opacity = e2.toFixed(3);
      pRight.style.transform = `translateY(${((1 - e2) * 20).toFixed(1)}px)`;
      divider.style.transform = isShorts ? `scaleX(${e1.toFixed(3)})` : `scaleY(${e1.toFixed(3)})`;
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
