/**
 * SceneDiagram3D (AE Concept Motion Engine): Bespoke animated SVG concept graphics over full-bleed footage.
 * Variants: feedback_loop | scale_balance | funnel_drop | causal_chain
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

function deriveStages(params, narration) {
  if (Array.isArray(params.stages) && params.stages.length >= 2) {
    return params.stages.slice(0, 4).map((s) => String(s).slice(0, 26));
  }
  const clean = String(narration || '')
    .replace(/[^a-zA-Z0-9\s%$-]/g, ' ')
    .split(/\s+/)
    .filter((w) => w.length > 3 && !/^(that|this|with|from|your|have|will|into|they|when|what|about|there|their|were|been)$/i.test(w));
  const chunks = [];
  for (let i = 0; i < clean.length && chunks.length < 3; i += 2) {
    chunks.push(clean.slice(i, i + 2).join(' ').toUpperCase());
  }
  while (chunks.length < 3) {
    chunks.push(['TRIGGER', 'COMPOUNDING', 'OUTCOME'][chunks.length]);
  }
  return chunks;
}

export async function createSceneDiagramScene({ footageLayer, hudLayer, shot, meta }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const accentAlt = meta.palette?.accent_cyan || (isLight ? '#0F766E' : '#29B6F6');
  const accentAlert = meta.palette?.accent_red || '#E53935';
  const params = shot.params || {};
  const variant = String(params.variant || 'feedback_loop');
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'light' });

  const photoUrl = params.bg_image || (Array.isArray(params.board_photos) ? params.board_photos[0] : null);
  const stages = deriveStages(params, shot.narration_text);
  const titleText = escapeHtml(params.diagram_title || params.board_tag || stages.join(' -> ')).slice(0, 42);

  const wrap = document.createElement('div');
  wrap.style.cssText = `
    position:absolute;
    left:${isShorts ? '6%' : '7%'};
    right:${isShorts ? '6%' : '7%'};
    top:${isShorts ? '12%' : '8%'};
    bottom:${isShorts ? '28%' : '16%'};
    display:flex;flex-direction:column;justify-content:space-between;pointer-events:none;
  `;

  const header = document.createElement('div');
  header.style.cssText = `align-self:flex-start;padding:8px 16px;border-left:4px solid ${accent};background:${isLight ? 'rgba(255,253,248,0.88)' : 'rgba(8,11,18,0.62)'};backdrop-filter:blur(8px);border-radius:0 8px 8px 0;pointer-events:none;`;
  header.innerHTML = `
    <div style="font-size:11px;font-weight:800;letter-spacing:0.22em;color:${accent};text-shadow:0 2px 10px rgba(0,0,0,0.95);text-transform:uppercase;">CONCEPT MECHANISM</div>
    <div style="font-family:'Oswald','Inter',sans-serif;font-weight:800;font-size:${isShorts ? '28px' : '32px'};color:#FFFFFF;text-shadow:0 4px 18px rgba(0,0,0,0.95);margin-top:2px;">${titleText}</div>
  `;
  wrap.appendChild(header);

  const canvasBox = document.createElement('div');
  canvasBox.style.cssText = 'position:relative;flex:1;margin-top:16px;display:flex;align-items:center;justify-content:center;';

  let updateVariant = () => {};

  if (variant === 'scale_balance') {
    const leftLbl = escapeHtml(params.left_label || stages[0] || 'BELIEF');
    const rightLbl = escapeHtml(params.right_label || stages[1] || 'REALITY');
    canvasBox.innerHTML = `
      <div class="ae-glass" style="width:100%;max-width:${isShorts ? '900px' : '1140px'};padding:${isShorts ? '26px 20px' : '30px 38px'};">
        <svg viewBox="0 0 800 320" style="width:100%;height:auto;overflow:visible;">
          <defs>
            <linearGradient id="beamGrad" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stop-color="${accentAlt}" />
              <stop offset="100%" stop-color="${accentAlert}" />
            </linearGradient>
          </defs>
          <polygon points="400,195 362,280 438,280" fill="${accent}" opacity="0.25" stroke="${accent}" stroke-width="2.5"/>
          <circle cx="400" cy="188" r="12" fill="${accent}" />
          <g id="scale-beam" transform="rotate(-10 400 188)">
            <line x1="145" y1="188" x2="655" y2="188" stroke="url(#beamGrad)" stroke-width="7" stroke-linecap="round" />
            <line x1="165" y1="188" x2="135" y2="250" stroke="${accentAlt}" stroke-width="2" opacity="0.7" />
            <line x1="165" y1="188" x2="195" y2="250" stroke="${accentAlt}" stroke-width="2" opacity="0.7" />
            <rect x="65" y="102" width="200" height="68" rx="12" fill="rgba(15,23,42,0.86)" stroke="${accentAlt}" stroke-width="2.5" />
            <text x="165" y="130" text-anchor="middle" fill="${accentAlt}" font-size="13" font-weight="800" letter-spacing="2">FORCE A</text>
            <text x="165" y="155" text-anchor="middle" fill="#F8FAFC" font-size="18" font-weight="800">${leftLbl.slice(0, 18)}</text>
            <line x1="635" y1="188" x2="605" y2="250" stroke="${accentAlert}" stroke-width="2" opacity="0.7" />
            <line x1="635" y1="188" x2="665" y2="250" stroke="${accentAlert}" stroke-width="2" opacity="0.7" />
            <rect x="535" y="102" width="200" height="68" rx="12" fill="rgba(15,23,42,0.86)" stroke="${accentAlert}" stroke-width="2.5" />
            <text x="635" y="130" text-anchor="middle" fill="${accentAlert}" font-size="13" font-weight="800" letter-spacing="2">COUNTERWEIGHT</text>
            <text x="635" y="155" text-anchor="middle" fill="#F8FAFC" font-size="18" font-weight="800">${rightLbl.slice(0, 18)}</text>
          </g>
        </svg>
      </div>
    `;
    const beam = canvasBox.querySelector('#scale-beam');
    updateVariant = (p) => {
      const deg = -10 + Math.sin(p * Math.PI * 1.15) * 18;
      if (beam) beam.setAttribute('transform', `rotate(${deg.toFixed(2)} 400 188)`);
    };
  } else if (variant === 'funnel_drop') {
    const t1 = escapeHtml(stages[0] || 'INPUT');
    const t2 = escapeHtml(stages[1] || 'FILTER');
    const t3 = escapeHtml(stages[2] || 'CORE IMPACT');
    canvasBox.innerHTML = `
      <div class="ae-glass" style="width:100%;max-width:${isShorts ? '900px' : '1100px'};padding:${isShorts ? '26px 20px' : '30px 40px'};">
        <svg viewBox="0 0 800 350" style="width:100%;height:auto;">
          <polygon id="fn-1" points="110,30 690,30 600,115 200,115" fill="${accent}" fill-opacity="0.22" stroke="${accent}" stroke-width="2.5" />
          <polygon id="fn-2" points="215,132 585,132 505,217 295,217" fill="${accentAlt}" fill-opacity="0.24" stroke="${accentAlt}" stroke-width="2.5" />
          <polygon id="fn-3" points="312,234 488,234 440,320 360,320" fill="${accentAlert}" fill-opacity="0.32" stroke="${accentAlert}" stroke-width="2.8" />
          <text x="400" y="82" text-anchor="middle" fill="currentColor" font-size="22" font-weight="800">${t1}</text>
          <text x="400" y="182" text-anchor="middle" fill="currentColor" font-size="20" font-weight="800">${t2}</text>
          <text x="400" y="284" text-anchor="middle" fill="currentColor" font-size="19" font-weight="900">${t3}</text>
        </svg>
      </div>
    `;
    const layers = ['#fn-1', '#fn-2', '#fn-3'].map((sel) => canvasBox.querySelector(sel));
    updateVariant = (p) => {
      layers.forEach((el, idx) => {
        if (el) el.style.opacity = p >= idx * 0.25 ? '1' : '0.30';
      });
    };
  } else if (variant === 'causal_chain') {
    const s = stages.slice(0, 3);
    canvasBox.style.alignItems = 'flex-end';
    canvasBox.style.justifyContent = isShorts ? 'flex-start' : 'center';
    canvasBox.style.paddingBottom = isShorts ? '7%' : '4%';
    const layoutCss = isShorts
      ? 'display:flex;flex-direction:column;gap:20px;width:fit-content;min-width:360px;max-width:560px;align-items:stretch;'
      : 'width:100%;max-width:1180px;display:grid;grid-template-columns:repeat(3, minmax(0, 1fr));gap:32px;align-items:stretch;';
    canvasBox.innerHTML = `
      <div style="${layoutCss}">
        ${s
          .map(
            (st, idx) => `
          <div data-chain="${idx}" style="border:1px solid ${isLight ? 'rgba(24,24,27,0.14)' : 'rgba(255,255,255,0.16)'};border-left:4px solid ${idx === 2 ? accentAlert : accent};border-radius:0 8px 8px 0;padding:${isShorts ? '12px 20px' : '14px 20px'};background:${isLight ? 'rgba(255,253,248,0.92)' : 'rgba(8,11,18,0.86)'};backdrop-filter:blur(8px);opacity:0.35;">
            <div style="font-size:11px;font-weight:800;letter-spacing:0.2em;color:${idx === 2 ? accentAlert : accent};text-shadow:0 2px 10px rgba(0,0,0,0.9);">STEP 0${idx + 1}${idx < s.length - 1 ? ' →' : ''}</div>
            <div style="font-family:${isLight ? "'Inter'" : "'Oswald'"},sans-serif;font-weight:800;font-size:${isShorts ? '23px' : '24px'};color:${isLight ? '#18181B' : '#FFFFFF'};text-shadow:${isLight ? 'none' : '0 3px 14px rgba(0,0,0,0.95)'};margin-top:4px;line-height:1.15;">${escapeHtml(st)}</div>
          </div>`
          )
          .join('')}
      </div>
    `;
    const cards = Array.from(canvasBox.querySelectorAll('[data-chain]'));
    updateVariant = (p) => {
      cards.forEach((c, idx) => {
        const local = Math.max(0, Math.min(1, (p - idx * 0.14) * 3.8));
        c.style.opacity = (0.35 + local * 0.65).toFixed(2);
        c.style.transform = `translateX(${((1 - local) * -14).toFixed(1)}px)`;
      });
    };
  } else {
    const imgBlock = photoUrl
      ? `<img src="${escapeHtml(photoUrl)}" style="width:100%;height:100%;object-fit:cover;border-radius:999px;" />`
      : `<div style="font-weight:900;font-size:21px;letter-spacing:0.08em;color:${accent};text-align:center;padding:16px;">${escapeHtml(titleText.split(/\s+/).slice(0, 2).join(' ')).toUpperCase()}</div>`;
    canvasBox.innerHTML = `
      <div style="position:relative;width:${isShorts ? '620px' : '640px'};height:${isShorts ? '620px' : '500px'};display:flex;align-items:center;justify-content:center;">
        <svg viewBox="0 0 500 500" style="position:absolute;inset:0;width:100%;height:100%;">
          <circle cx="250" cy="250" r="185" fill="none" stroke="rgba(148,163,184,0.35)" stroke-width="3" stroke-dasharray="6 8" />
          <circle id="loop-arc" cx="250" cy="250" r="185" fill="none" stroke="${accent}" stroke-width="7" stroke-linecap="round" stroke-dasharray="1162" stroke-dashoffset="1162" transform="rotate(-90 250 250)" />
        </svg>
        <div style="width:${isShorts ? '210px' : '220px'};height:${isShorts ? '210px' : '220px'};border-radius:999px;overflow:hidden;border:3px solid ${accent};box-shadow:0 16px 40px rgba(0,0,0,0.65);display:flex;align-items:center;justify-content:center;">
          ${imgBlock}
        </div>
        ${stages
          .slice(0, 3)
          .map((st, idx) => {
            const positions = [
              'top:2%;left:50%;transform:translateX(-50%);',
              'bottom:10%;left:0%;',
              'bottom:10%;right:0%;',
            ];
            return `
            <div data-loop-node="${idx}" style="position:absolute;${positions[idx]};border-left:4px solid ${idx === 2 ? accentAlert : accent};padding:10px 16px;min-width:165px;background:linear-gradient(90deg, ${isLight ? 'rgba(255,253,248,0.88)' : 'rgba(8,11,18,0.72)'}, transparent);backdrop-filter:blur(6px);">
              <div style="font-size:11px;font-weight:800;letter-spacing:0.18em;color:${idx === 2 ? accentAlert : accent};">PHASE 0${idx + 1}</div>
              <div style="font-weight:800;font-size:19px;color:${isLight ? '#18181B' : '#FFFFFF'};margin-top:2px;">${escapeHtml(st)}</div>
            </div>`;
          })
          .join('')}
      </div>
    `;
    const arc = canvasBox.querySelector('#loop-arc');
    const nodes = Array.from(canvasBox.querySelectorAll('[data-loop-node]'));
    updateVariant = (p) => {
      if (arc) arc.style.strokeDashoffset = (1162 * (1 - Math.min(1, p * 1.1))).toFixed(1);
      nodes.forEach((n, idx) => {
        n.style.opacity = p >= idx * 0.25 ? '1' : '0.45';
      });
    };
  }

  wrap.appendChild(canvasBox);
  hudLayer.appendChild(wrap);

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const enter = Math.min(1, progress / 0.22);
      const rack = Math.max(0, (1 - Math.min(1, progress / 0.16)) * 5);
      wrap.style.opacity = enter.toFixed(3);
      wrap.style.filter = `blur(${rack.toFixed(1)}px)`;
      updateVariant(progress);
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
