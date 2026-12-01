/**
 * SpotlightStat3D (AE SVG Radial Gauge + Motion Counter): Broadcast metric centerpiece over cinema footage.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createSpotlightStatScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });
  const ink = (!isLight || backdrop.hasMedia) ? '#FFFFFF' : '#18181B';
  const subInk = (!isLight || backdrop.hasMedia) ? '#E2E8F0' : '#3F3F46';

  const targetPct = Math.max(10, Math.min(100, Number(params.gauge_pct ?? 84)));
  const numStart = Number(params.counter_start ?? 0);
  const numEnd = Number(params.counter_end ?? targetPct);
  const prefix = String(params.prefix ?? '');
  const suffix = String(params.suffix ?? '%');
  const label = escapeHtml(params.stat_label || 'KEY METRIC').toUpperCase();
  const subtitle = escapeHtml(params.subtitle || shot.narration_text.slice(0, 96));

  const R = 170;
  const CIRC = 2 * Math.PI * R;

  const wrap = document.createElement('div');
  wrap.style.cssText = `
    position:absolute;inset:0;display:flex;align-items:center;justify-content:center;
    padding:${isShorts ? '14% 8% 28% 8%' : '8% 10%'};
  `;

  const card = document.createElement('div');
  card.style.cssText = `
    position:relative;width:${isShorts ? '680px' : '740px'};
    padding:${isShorts ? '28px 20px' : '32px 40px'};
    display:flex;flex-direction:column;align-items:center;text-align:center;
    color:${ink};
  `;

  card.innerHTML = `
    <div style="font-size:13px;font-weight:800;letter-spacing:0.26em;color:${accent};text-shadow:0 2px 12px rgba(0,0,0,0.45);margin-bottom:16px;">${label}</div>
    <div style="position:relative;width:${isShorts ? '310px' : '340px'};height:${isShorts ? '310px' : '340px'};display:flex;align-items:center;justify-content:center;${(!isLight || backdrop.hasMedia) ? 'background:radial-gradient(circle, rgba(8,11,18,0.65) 0%, transparent 72%);' : ''}border-radius:50%;">
      <svg viewBox="0 0 400 400" style="position:absolute;inset:0;width:100%;height:100%;filter:drop-shadow(0 0 22px ${accent}55);">
        <circle cx="200" cy="200" r="${R}" fill="none" stroke="rgba(148,163,184,0.22)" stroke-width="18" />
        <circle data-arc cx="200" cy="200" r="${R}" fill="none" stroke="${accent}" stroke-width="18" stroke-linecap="round"
          stroke-dasharray="${CIRC.toFixed(1)}" stroke-dashoffset="${CIRC.toFixed(1)}" transform="rotate(-90 200 200)" />
      </svg>
      <div data-num style="
        font-family:${isLight ? "'Inter'" : "'Oswald'"},sans-serif;font-weight:900;
        font-size:${isShorts ? '84px' : '98px'};line-height:1;${(!isLight || backdrop.hasMedia) ? 'text-shadow:0 8px 34px rgba(0,0,0,0.95);' : ''}
      "></div>
    </div>
    <div style="font-size:${isShorts ? '19px' : '22px'};line-height:1.45;color:${subInk};margin-top:18px;max-width:560px;${(!isLight || backdrop.hasMedia) ? 'text-shadow:0 4px 16px rgba(0,0,0,0.95);' : ''}">${subtitle}</div>
  `;

  wrap.appendChild(card);
  hudLayer.appendChild(wrap);

  const arc = card.querySelector('[data-arc]');
  const numEl = card.querySelector('[data-num]');

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const p = helpers.easeOutExpo(Math.min(1, progress / 0.56));
      const val = numStart + (numEnd - numStart) * p;
      const formatted = Number.isInteger(numEnd) ? Math.round(val).toString() : val.toFixed(1);
      if (numEl) numEl.textContent = `${prefix}${formatted}${suffix}`;
      if (arc) {
        const drawn = CIRC * (1 - (targetPct / 100) * p);
        arc.style.strokeDashoffset = drawn.toFixed(1);
      }
      card.style.opacity = Math.min(1, progress / 0.16).toFixed(3);
      card.style.transform = `scale(${(0.94 + 0.06 * helpers.easeOutBack(Math.min(1, progress / 0.25))).toFixed(4)})`;
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
