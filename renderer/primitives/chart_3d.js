/**
 * ChartOrbit3D (AE Broadcast Motion Chart): Animated SVG spline/area/bars chart + ticking hero figure over cinema footage.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createChart3DScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const variant = params.variant || 'bars_and_curve';
  const series = Array.isArray(params.series) && params.series.length >= 2 ? params.series : [18, 34, 52, 71, 84, 95];
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const minVal = Math.min(...series);
  const maxVal = Math.max(...series, minVal + 1);
  const svgW = 860;
  const svgH = 380;
  const padX = 54;
  const padY = 44;
  const plotW = svgW - padX * 2;
  const plotH = svgH - padY * 2;

  const pts = series.map((v, i) => ({
    x: padX + (i / (series.length - 1)) * plotW,
    y: padY + plotH - ((v - minVal) / (maxVal - minVal)) * plotH,
    v,
  }));

  const pathD = pts.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  const areaD = `${pathD} L ${pts[pts.length - 1].x.toFixed(1)} ${svgH - padY} L ${pts[0].x.toFixed(1)} ${svgH - padY} Z`;

  const barsSvg = variant !== 'area_glow'
    ? pts
        .map((p, i) => {
          const bw = (plotW / pts.length) * 0.44;
          const bh = Math.max(12, svgH - padY - p.y);
          return `<rect data-bar="${i}" data-h="${bh.toFixed(1)}" data-y="${p.y.toFixed(1)}" x="${(p.x - bw / 2).toFixed(1)}" y="${(svgH - padY).toFixed(1)}" width="${bw.toFixed(1)}" height="0" rx="6" fill="${accent}" opacity="0.34" />`;
        })
        .join('')
    : '';

  const numStart = Number(params.counter_start ?? series[0]);
  const numEnd = Number(params.counter_end ?? series[series.length - 1]);
  const prefix = escapeHtml(params.unit_prefix ?? '');
  const suffix = escapeHtml(params.unit_suffix ?? '%');
  const title = escapeHtml(params.title || 'DATA TRAJECTORY').toUpperCase();

  const card = document.createElement('div');
  const ink = (!isLight || backdrop.hasMedia) ? '#FFFFFF' : '#18181B';
  card.style.cssText = isShorts
    ? `position:absolute;left:6%;right:6%;top:15%;padding:18px 16px;color:${ink};`
    : `position:absolute;left:8%;right:8%;top:13%;padding:24px 28px;color:${ink};`;

  card.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:20px;gap:16px;flex-wrap:wrap;padding-left:16px;border-left:4px solid ${accent};">
      <div>
        <div style="font-size:12px;font-weight:800;letter-spacing:0.22em;color:${accent};margin-bottom:4px;">DATA TRAJECTORY</div>
        <div style="font-weight:800;font-size:${isShorts ? '26px' : '32px'};${(!isLight || backdrop.hasMedia) ? 'text-shadow:0 4px 18px rgba(0,0,0,0.95);' : ''}">${title}</div>
      </div>
      <div data-counter style="
        font-family:${isLight ? "'Inter'" : "'Oswald'"},sans-serif;font-weight:900;
        font-size:${isShorts ? '48px' : '60px'};line-height:1;color:${accent};${(!isLight || backdrop.hasMedia) ? 'text-shadow:0 4px 22px rgba(0,0,0,0.9);' : ''}
      ">${prefix}${numStart}${suffix}</div>
    </div>
    <svg viewBox="0 0 ${svgW} ${svgH}" style="width:100%;height:auto;overflow:visible;">
      <defs>
        <linearGradient id="aeChartArea" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stop-color="${accent}" stop-opacity="0.38" />
          <stop offset="100%" stop-color="${accent}" stop-opacity="0.02" />
        </linearGradient>
      </defs>
      ${[0, 0.33, 0.66, 1]
        .map((f) => {
          const gy = (padY + plotH * f).toFixed(1);
          return `<line x1="${padX}" y1="${gy}" x2="${svgW - padX}" y2="${gy}" stroke="rgba(148,163,184,0.20)" stroke-dasharray="5 6" />`;
        })
        .join('')}
      <path d="${areaD}" fill="url(#aeChartArea)" />
      ${barsSvg}
      <path data-line d="${pathD}" fill="none" stroke="${accent}" stroke-width="5" stroke-linecap="round" stroke-linejoin="round" />
      ${pts
        .map(
          (p, i) => `<circle data-pt="${i}" cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="7" fill="#FFFFFF" stroke="${accent}" stroke-width="3.5" opacity="0" />`
        )
        .join('')}
    </svg>
  `;
  hudLayer.appendChild(card);

  const lineEl = card.querySelector('[data-line]');
  const totalLen = lineEl && lineEl.getTotalLength ? lineEl.getTotalLength() : 900;
  if (lineEl) {
    lineEl.setAttribute('stroke-dasharray', `${totalLen}`);
    lineEl.setAttribute('stroke-dashoffset', `${totalLen}`);
  }
  const barEls = Array.from(card.querySelectorAll('[data-bar]'));
  const ptEls = Array.from(card.querySelectorAll('[data-pt]'));
  const counterEl = card.querySelector('[data-counter]');

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const drawP = helpers.easeInOutCubic(Math.min(1, progress / 0.68));
      if (lineEl) {
        lineEl.setAttribute('stroke-dashoffset', `${(totalLen * (1 - drawP)).toFixed(1)}`);
      }
      barEls.forEach((b, idx) => {
        const local = Math.max(0, Math.min(1, (drawP - idx * 0.08) * 2.2));
        const targetH = parseFloat(b.getAttribute('data-h') || '0');
        const targetY = parseFloat(b.getAttribute('data-y') || '0');
        const curH = targetH * helpers.easeOutBack(local);
        b.setAttribute('height', Math.max(0, curH).toFixed(1));
        b.setAttribute('y', (targetY + (targetH - curH)).toFixed(1));
      });
      ptEls.forEach((pt, idx) => {
        const threshold = idx / Math.max(1, ptEls.length - 1);
        pt.setAttribute('opacity', drawP >= threshold ? '1' : '0');
      });
      if (counterEl) {
        const val = numStart + (numEnd - numStart) * drawP;
        const formatted = Number.isInteger(numEnd) ? Math.round(val).toString() : val.toFixed(1);
        counterEl.textContent = `${prefix}${formatted}${suffix}`;
      }
      card.style.opacity = Math.min(1, progress / 0.16).toFixed(3);
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
