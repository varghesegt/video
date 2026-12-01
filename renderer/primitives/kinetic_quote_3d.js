/**
 * KineticQuote3D (AE Typography Slam): Full-bleed dark-graded footage + giant editorial typography with marker pills.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createKineticQuoteScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const variant = params.variant || 'center_pill';
  const phrase = String(params.phrase || shot.narration_text || 'THE REAL SHIFT');
  const highlights = new Set((params.highlight_words || []).map((w) => w.toLowerCase().replace(/[^a-z0-9$%]/g, '')));
  const words = phrase.split(/\s+/).filter(Boolean);

  if (variant === 'backdrop_giant' && words.length > 0) {
    const bgWord = document.createElement('div');
    bgWord.textContent = (words[0] || '').toUpperCase();
    bgWord.style.cssText = `
      position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
      font-family:'Oswald','Impact',sans-serif;font-weight:900;
      font-size:${isShorts ? '210px' : '300px'};letter-spacing:0.06em;
      color:rgba(255,255,255,0.06);pointer-events:none;user-select:none;
    `;
    hudLayer.appendChild(bgWord);
  }

  const wrap = document.createElement('div');
  wrap.style.cssText = `
    position:absolute;inset:0;display:flex;flex-direction:column;
    align-items:${variant === 'diagonal_kinetic' && !isShorts ? 'flex-start' : 'center'};
    justify-content:center;
    text-align:${variant === 'diagonal_kinetic' && !isShorts ? 'left' : 'center'};
    padding:${isShorts ? '16% 10% 28% 8%' : '8% 12%'};
  `;

  const box = document.createElement('div');
  box.style.cssText = `
    display:flex;flex-wrap:wrap;
    justify-content:${variant === 'diagonal_kinetic' && !isShorts ? 'flex-start' : 'center'};
    align-items:center;gap:${isShorts ? '14px 16px' : '16px 20px'};
    max-width:${isShorts ? '860px' : '1280px'};
  `;

  const wordEls = words.map((w) => {
    const clean = w.toLowerCase().replace(/[^a-z0-9$%]/g, '');
    const isHot = highlights.has(clean);
    const el = document.createElement('span');
    el.textContent = isLight ? w : w.toUpperCase();
    el.style.cssText = `
      font-family:${isLight ? "'Inter',sans-serif" : "'Oswald','Impact',sans-serif"};font-weight:800;
      font-size:${isShorts ? '54px' : '72px'};line-height:1.14;
      display:inline-block;
      ${
        isHot
          ? `color:${isLight ? '#FFFFFF' : '#080A0F'};background:${accent};padding:4px 18px;border-radius:10px;box-shadow:0 12px 34px ${accent}66;`
          : `color:#F8FAFC;text-shadow:0 8px 30px rgba(0,0,0,0.85);`
      }
    `;
    box.appendChild(el);
    return el;
  });

  wrap.appendChild(box);
  hudLayer.appendChild(wrap);

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const count = wordEls.length;
      for (let i = 0; i < count; i++) {
        const start = (i / Math.max(1, count)) * 0.55;
        const local = Math.max(0, Math.min(1, (progress - start) / 0.2));
        const s = 0.78 + 0.22 * helpers.easeOutBack(local);
        wordEls[i].style.opacity = Math.min(1, local * 2.2).toFixed(3);
        wordEls[i].style.transform = `scale(${s.toFixed(4)}) translateY(${((1 - local) * 18).toFixed(1)}px)`;
      }
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
