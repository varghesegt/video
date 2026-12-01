/**
 * ChapterCard3D (AE Broadcast Engine): Full-bleed footage + cinema letterbox reveal + editorial chapter title.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createChapterCardScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const chNum = String(params.chapter_num || '01').padStart(2, '0');
  const title = escapeHtml(params.title || shot.narration_text.slice(0, 48) || 'CHAPTER');
  const subtitle = escapeHtml(params.subtitle || '').toUpperCase();

  // Cinema widescreen matte bars
  const topBar = document.createElement('div');
  const botBar = document.createElement('div');
  const barStyle = 'position:absolute;left:0;right:0;background:#05070B;z-index:2;pointer-events:none;';
  topBar.style.cssText = `${barStyle}top:0;height:${isShorts ? '5%' : '8%'};`;
  botBar.style.cssText = `${barStyle}bottom:0;height:${isShorts ? '5%' : '8%'};`;
  hudLayer.append(topBar, botBar);

  const root = document.createElement('div');
  root.style.cssText = `
    position:absolute;inset:0;display:flex;flex-direction:column;
    align-items:${isShorts ? 'center' : 'flex-start'};
    justify-content:center;
    text-align:${isShorts ? 'center' : 'left'};
    padding:${isShorts ? '16% 8% 26% 8%' : '10% 10%'};
  `;

  root.innerHTML = `
    <div data-badge style="
      display:inline-flex;align-items:center;gap:10px;
      padding:8px 18px;border-radius:999px;
      background:${accent}26;border:1.5px solid ${accent};
      color:#FFFFFF;font-size:13px;font-weight:800;letter-spacing:0.26em;
      margin-bottom:20px;box-shadow:0 8px 28px rgba(0,0,0,0.45);
    ">
      <span style="width:8px;height:8px;border-radius:50%;background:${accent};"></span>
      CHAPTER ${escapeHtml(chNum)}
    </div>
    <h1 data-title style="
      font-family:${isLight ? "'Inter'" : "'Oswald'"},sans-serif;font-weight:800;
      font-size:${isShorts ? '56px' : '74px'};line-height:1.06;
      letter-spacing:${isLight ? '-0.02em' : '0.02em'};
      color:#F8FAFC;max-width:${isShorts ? '900px' : '1180px'};
      text-shadow:0 12px 40px rgba(0,0,0,0.75);
    ">${title}</h1>
    <div data-rule style="height:4px;width:0px;margin-top:22px;border-radius:4px;background:${accent};box-shadow:0 0 22px ${accent};"></div>
    <div data-sub style="
      font-family:'Inter',sans-serif;font-weight:600;
      font-size:${isShorts ? '21px' : '24px'};color:#E2E8F0;
      margin-top:16px;letter-spacing:0.14em;max-width:820px;
      text-shadow:0 4px 18px rgba(0,0,0,0.75);
    ">${subtitle}</div>
  `;
  hudLayer.appendChild(root);

  const badge = root.querySelector('[data-badge]');
  const h1 = root.querySelector('[data-title]');
  const rule = root.querySelector('[data-rule]');
  const sub = root.querySelector('[data-sub]');

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const enter = helpers.easeOutExpo(Math.min(1, progress / 0.34));
      const letterPx = (1 - Math.min(1, progress / 0.25)) * (isShorts ? 3 : 4);
      topBar.style.height = `${(isShorts ? 4.5 : 7) + letterPx}%`;
      botBar.style.height = `${(isShorts ? 4.5 : 7) + letterPx}%`;
      if (badge) badge.style.opacity = Math.min(1, progress / 0.16).toFixed(3);
      if (h1) {
        h1.style.opacity = enter.toFixed(3);
        h1.style.transform = `translateY(${((1 - enter) * 28).toFixed(1)}px)`;
      }
      if (rule) rule.style.width = `${Math.round((isShorts ? 260 : 380) * enter)}px`;
      if (sub) sub.style.opacity = helpers.clamp01((progress - 0.18) / 0.25).toFixed(3);
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
