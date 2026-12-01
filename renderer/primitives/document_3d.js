/**
 * DocumentHighlight3D (MagnatesMedia Archival Highlighter): Aged press/dossier card over cinema footage + marker sweep.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createDocument3DScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;
  const isDarkDossier = params.variant === 'dark_dossier';

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const pub = escapeHtml(params.publication || 'THE FINANCIAL CHRONICLE').toUpperCase();
  const dateStr = escapeHtml(params.date_str || 'ARCHIVE FILING').toUpperCase();
  const headline = escapeHtml(params.headline || 'PRIMARY EVIDENCE RECORD');
  const quote = escapeHtml(
    params.quote ||
      shot.narration_text ||
      'Internal records confirm key structural changes occurred before public filings revealed them.'
  );

  const paper = document.createElement('div');
  paper.style.cssText = isShorts
    ? `position:absolute;left:6%;right:6%;top:15%;padding:26px 26px 30px 26px;border-radius:10px;
       background:${isDarkDossier ? '#0E1422' : '#F7F3E8'};
       color:${isDarkDossier ? '#F8FAFC' : '#15171C'};
       border:1px solid ${isDarkDossier ? 'rgba(255,255,255,0.16)' : 'rgba(21,23,28,0.18)'};
       box-shadow:0 34px 80px rgba(0,0,0,0.68);font-family:'Georgia',serif;`
    : `position:absolute;left:12%;right:12%;top:15%;padding:38px 46px 42px 46px;border-radius:10px;
       background:${isDarkDossier ? '#0E1422' : '#F7F3E8'};
       color:${isDarkDossier ? '#F8FAFC' : '#15171C'};
       border:1px solid ${isDarkDossier ? 'rgba(255,255,255,0.16)' : 'rgba(21,23,28,0.18)'};
       box-shadow:0 40px 96px rgba(0,0,0,0.72);font-family:'Georgia',serif;`;

  paper.innerHTML = `
    <div style="border-top:5px solid ${accent};padding-top:14px;display:flex;justify-content:space-between;align-items:center;
      font-family:'Inter',sans-serif;font-size:12px;font-weight:800;letter-spacing:0.2em;opacity:0.8;margin-bottom:14px;">
      <span>${pub}</span><span>${dateStr}</span>
    </div>
    <div style="font-weight:800;font-size:${isShorts ? '28px' : '38px'};line-height:1.14;margin-bottom:18px;
      border-bottom:1px solid ${isDarkDossier ? 'rgba(255,255,255,0.16)' : 'rgba(21,23,28,0.22)'};padding-bottom:16px;">
      ${headline}
    </div>
    <div style="font-size:${isShorts ? '22px' : '26px'};line-height:1.58;">
      <span data-mark style="
        background:linear-gradient(90deg, ${accent}6B 0%, ${accent}6B 100%);
        background-repeat:no-repeat;background-size:0% 92%;background-position:0 85%;padding:2px 6px;border-radius:4px;
      ">${quote}</span>
    </div>
  `;
  hudLayer.appendChild(paper);
  const markEl = paper.querySelector('[data-mark]');

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const enter = helpers.easeOutExpo(Math.min(1, progress / 0.24));
      paper.style.opacity = enter.toFixed(3);
      paper.style.transform = `translateY(${((1 - enter) * 26).toFixed(1)}px) scale(${(0.95 + 0.05 * enter).toFixed(4)})`;
      if (markEl) {
        const sweep = helpers.easeInOutCubic(Math.max(0, Math.min(1, (progress - 0.14) / 0.48)));
        markEl.style.backgroundSize = `${(sweep * 100).toFixed(1)}% 92%`;
      }
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
