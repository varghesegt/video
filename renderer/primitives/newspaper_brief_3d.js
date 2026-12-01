/**
 * NewspaperBrief3D (Editorial Broadsheet Overlay): Press clipping with embedded photo over cinema footage.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createNewspaperBriefScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const pub = escapeHtml(params.publication || 'INVESTIGATIVE DISPATCH').toUpperCase();
  const dateStr = escapeHtml(params.date_str || 'ARCHIVE RECORD').toUpperCase();
  const headline = escapeHtml(params.headline || shot.asset_query || 'PRIMARY REPORT').toUpperCase();
  const quote = escapeHtml(params.quote || shot.narration_text || '');
  const imgSrc = String(params.article_image || params.bg_image || '');

  const paper = document.createElement('div');
  paper.style.cssText = isShorts
    ? `position:absolute;left:6%;right:6%;top:12%;padding:22px 24px 26px 24px;
       background:${isLight ? '#FFFDF8' : '#F2EFE9'};color:#15171C;border-radius:10px;
       box-shadow:0 32px 84px rgba(0,0,0,0.68);font-family:'Georgia',serif;`
    : `position:absolute;left:10%;right:10%;top:11%;padding:34px 44px 38px 44px;
       background:${isLight ? '#FFFDF8' : '#F2EFE9'};color:#15171C;border-radius:10px;
       box-shadow:0 36px 94px rgba(0,0,0,0.72);font-family:'Georgia',serif;`;

  const imgHtml = imgSrc
    ? `<div style="border:1px solid rgba(21,23,28,0.2);padding:4px;background:#fff;border-radius:4px;">
         <img src="${escapeHtml(imgSrc)}" style="width:100%;height:${isShorts ? '210px' : '300px'};object-fit:cover;display:block;filter:contrast(1.06);" />
         <div style="font-family:'Inter',sans-serif;font-size:11px;font-weight:700;letter-spacing:0.12em;color:#52525B;margin-top:6px;text-transform:uppercase;">FIG. 01 &mdash; ${escapeHtml(shot.asset_query || dateStr)}</div>
       </div>`
    : '';

  const colsCss = imgSrc && !isShorts
    ? 'display:grid;grid-template-columns:0.95fr 1.05fr;gap:28px;align-items:start;'
    : 'display:flex;flex-direction:column;gap:18px;';

  paper.innerHTML = `
    <div style="display:flex;justify-content:space-between;border-bottom:3px solid #15171C;padding-bottom:8px;margin-bottom:14px;font-family:'Inter',sans-serif;font-size:12px;font-weight:800;letter-spacing:0.2em;">
      <span>${pub}</span><span>${dateStr}</span>
    </div>
    <div style="font-weight:900;font-size:${isShorts ? '27px' : '38px'};line-height:1.1;letter-spacing:-0.01em;margin-bottom:16px;border-bottom:1px solid rgba(21,23,28,0.25);padding-bottom:14px;">
      ${headline}
    </div>
    <div style="${colsCss}">
      ${imgHtml}
      <div style="font-size:${isShorts ? '21px' : '25px'};line-height:1.52;color:#1F2937;">
        <span data-mark style="
          background:linear-gradient(90deg, ${accent}66 0%, ${accent}66 100%);
          background-repeat:no-repeat;background-size:0% 90%;background-position:0 85%;padding:2px 5px;border-radius:3px;
        ">${quote}</span>
      </div>
    </div>
  `;
  hudLayer.appendChild(paper);
  const markEl = paper.querySelector('[data-mark]');

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const enter = helpers.easeOutExpo(Math.min(1, progress / 0.22));
      paper.style.opacity = enter.toFixed(3);
      paper.style.transform = `translateY(${((1 - enter) * 24).toFixed(1)}px) scale(${(0.95 + 0.05 * enter).toFixed(4)})`;
      if (markEl) {
        const sweep = helpers.easeInOutCubic(Math.max(0, Math.min(1, (progress - 0.14) / 0.45)));
        markEl.style.backgroundSize = `${(sweep * 100).toFixed(1)}% 90%`;
      }
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
