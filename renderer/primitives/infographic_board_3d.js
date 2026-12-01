/**
 * InfographicBoard3D (AE Documentary Evidence Boards): Layered over full-bleed cinema footage.
 * Variants: evidence_corkboard | process_pipeline | redacted_dossier | terminal_signal
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';
import { attachAnimatedConnector, renderDocumentaryCornerBadge } from '../core/editorial_fx.js';

function deriveSteps(text) {
  const parts = String(text || '')
    .split(/(?:,|—|;|\band\b|\bthen\b|\bbut\b|\byet\b)/i)
    .map((p) => p.trim())
    .filter((p) => p.length > 6);
  const steps = parts.slice(0, 3);
  while (steps.length < 3) {
    steps.push(['INITIAL TRIGGER', 'STRUCTURAL SHIFT', 'FINAL IMPACT'][steps.length]);
  }
  return steps.map((s) => s.slice(0, 48));
}

export async function createInfographicBoardScene({ footageLayer, hudLayer, svgLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const accent2 = isLight ? '#D9534F' : '#29B6F6';
  const params = shot.params || {};
  const variant = String(params.variant || 'evidence_corkboard');
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const photos = (
    Array.isArray(params.board_photos) && params.board_photos.length
      ? params.board_photos
      : Array.isArray(params.photos) && params.photos.length
      ? params.photos
      : params.bg_image
      ? [params.bg_image]
      : []
  ).slice(0, 3);

  const headerTag = String(params.board_tag || shot.asset_query || 'CASE ANALYSIS').toUpperCase().slice(0, 34);
  renderDocumentaryCornerBadge(hudLayer, headerTag, accent, isLight, isShorts);

  const w = meta.width || 1920;
  const h = meta.height || 1080;
  const connectors = [];
  const animatedEls = [];
  let sparkCanvas = null;
  let sparkCtx = null;

  const board = document.createElement('div');
  board.style.cssText = 'position:absolute;inset:0;pointer-events:none;';
  hudLayer.appendChild(board);

  if (variant === 'evidence_corkboard') {
    const cardsPos = isShorts
      ? [
          { x: '8%', y: '14%', rot: -2.0, w: '45%' },
          { x: '47%', y: '33%', rot: 1.8, w: '45%' },
          { x: '16%', y: '52%', rot: -1.3, w: '47%' },
        ]
      : [
          { x: '7%', y: '18%', rot: -2.2, w: '26%' },
          { x: '37%', y: '14%', rot: 1.4, w: '26%' },
          { x: '67%', y: '21%', rot: -1.6, w: '26%' },
        ];
    const pts = [];
    const labels = [
      String(params.highlight_phrase || 'PRIMARY RECORD').toUpperCase().slice(0, 26),
      String(shot.asset_query || 'CONTEXT').toUpperCase().slice(0, 26),
      String((params.numbers_cited && params.numbers_cited[0]) ? `KEY FIGURE: ${params.numbers_cited[0]}` : 'VERIFIED EVIDENCE').toUpperCase().slice(0, 26),
    ];

    for (let i = 0; i < Math.max(2, Math.min(3, photos.length || 2)); i++) {
      const cfg = cardsPos[i];
      const imgSrc = photos[i % Math.max(1, photos.length)] || '';
      const card = document.createElement('div');
      card.className = 'ae-glass';
      card.style.cssText = `
        position:absolute; left:${cfg.x}; top:${cfg.y}; width:${cfg.w};
        padding:12px; border-radius:10px;
        transform:rotate(${cfg.rot}deg) scale(0.92); opacity:0;
      `;
      const imgBlock = imgSrc
        ? `<img src="${escapeHtml(imgSrc)}" style="width:100%;aspect-ratio:16/10;object-fit:cover;border-radius:6px;display:block;" />`
        : `<div style="width:100%;aspect-ratio:16/10;border-radius:6px;background:linear-gradient(135deg,${accent}33,transparent);"></div>`;
      card.innerHTML = `
        <div style="width:14px;height:14px;border-radius:50%;background:${accent2};box-shadow:0 0 12px ${accent2};margin:0 auto 8px auto;"></div>
        ${imgBlock}
        <div style="margin-top:10px;font-size:${isShorts ? '12px' : '14px'};font-weight:800;letter-spacing:0.12em;">${escapeHtml(labels[i])}</div>
      `;
      board.appendChild(card);
      animatedEls.push({ el: card, delay: i * 0.14, rot: cfg.rot });

      const px = ((parseFloat(cfg.x) + parseFloat(cfg.w) * 0.5) / 100) * w;
      const py = ((parseFloat(cfg.y) + 2) / 100) * h;
      pts.push([px, py]);
    }

    if (svgLayer && pts.length >= 2) {
      svgLayer.setAttribute('viewBox', `0 0 ${w} ${h}`);
      for (let i = 0; i < pts.length - 1; i++) {
        connectors.push(attachAnimatedConnector(svgLayer, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1], accent2, true));
      }
    }
  } else if (variant === 'process_pipeline') {
    const steps = Array.isArray(params.steps) && params.steps.length >= 2 ? params.steps.slice(0, 3) : deriveSteps(shot.narration_text);
    const wrap = document.createElement('div');
    wrap.style.cssText = isShorts
      ? 'position:absolute;left:7%;right:7%;top:16%;display:flex;flex-direction:column;gap:16px;'
      : 'position:absolute;left:6%;right:6%;top:24%;display:grid;grid-template-columns:repeat(3,1fr);gap:24px;';
    board.appendChild(wrap);

    steps.forEach((stepTxt, i) => {
      const box = document.createElement('div');
      box.className = 'ae-glass';
      box.style.cssText = `padding:${isShorts ? '18px 20px' : '24px 26px'};border-top:4px solid ${i === 1 ? accent2 : accent};opacity:0;`;
      const thumbHtml = photos[i % Math.max(1, photos.length)]
        ? `<img src="${escapeHtml(photos[i % photos.length])}" style="width:100%;height:${isShorts ? '96px' : '148px'};object-fit:cover;border-radius:8px;margin-bottom:12px;" />`
        : '';
      box.innerHTML = `
        <div style="font-size:12px;font-weight:800;letter-spacing:0.22em;color:${i === 1 ? accent2 : accent};margin-bottom:8px;">STEP 0${i + 1}</div>
        ${thumbHtml}
        <div style="font-size:${isShorts ? '19px' : '22px'};font-weight:700;line-height:1.35;">${escapeHtml(stepTxt)}</div>
      `;
      wrap.appendChild(box);
      animatedEls.push({ el: box, delay: i * 0.16, rot: 0 });
    });

    if (!isShorts && svgLayer) {
      svgLayer.setAttribute('viewBox', `0 0 ${w} ${h}`);
      connectors.push(attachAnimatedConnector(svgLayer, w * 0.34, h * 0.44, w * 0.37, h * 0.44, accent, false));
      connectors.push(attachAnimatedConnector(svgLayer, w * 0.64, h * 0.44, w * 0.67, h * 0.44, accent2, false));
    }
  } else if (variant === 'redacted_dossier') {
    const card = document.createElement('div');
    card.className = 'ae-glass';
    card.style.cssText = isShorts
      ? 'position:absolute;left:7%;right:7%;top:15%;padding:22px;border-left:5px solid #D9534F;'
      : 'position:absolute;left:10%;right:10%;top:15%;padding:32px 38px;display:grid;grid-template-columns:1.2fr 0.8fr;gap:32px;border-left:6px solid #D9534F;';
    const keyNums = Array.isArray(params.numbers_cited) && params.numbers_cited.length ? params.numbers_cited.join(' · ') : headerTag;
    const imgSrc = photos[0] || '';
    card.innerHTML = `
      <div>
        <div style="font-size:12px;font-weight:800;letter-spacing:0.24em;color:#D9534F;margin-bottom:10px;">DECLASSIFIED RECORD // VERIFIED</div>
        <div style="font-weight:800;font-size:${isShorts ? '24px' : '30px'};line-height:1.25;margin-bottom:16px;">${escapeHtml(shot.narration_text || '')}</div>
        <div style="position:relative;display:inline-block;padding:10px 16px;border-radius:6px;background:${accent}22;border:1px solid ${accent};font-weight:800;font-size:${isShorts ? '20px' : '24px'};color:${accent};">
          ${escapeHtml(keyNums)}
          <span data-redactor style="position:absolute;inset:0;background:${isLight ? '#18181B' : '#000000'};border-radius:4px;transform-origin:right center;"></span>
        </div>
      </div>
      ${imgSrc ? `<div style="border-radius:10px;overflow:hidden;border:1px solid rgba(255,255,255,0.14);"><img src="${escapeHtml(imgSrc)}" style="width:100%;height:${isShorts ? '220px' : '320px'};object-fit:cover;display:block;" /></div>` : ''}
    `;
    board.appendChild(card);
    animatedEls.push({ el: card, delay: 0, rot: 0, redactor: card.querySelector('[data-redactor]') });
  } else {
    const card = document.createElement('div');
    card.className = 'ae-glass';
    card.style.cssText = isShorts
      ? 'position:absolute;left:7%;right:7%;top:15%;padding:20px;'
      : 'position:absolute;left:9%;right:9%;top:15%;padding:28px 32px;display:grid;grid-template-columns:1.15fr 0.85fr;gap:28px;';
    const imgSrc = photos[0] || '';
    card.innerHTML = `
      <div>
        <div style="display:flex;justify-content:space-between;font-family:monospace;font-size:12px;color:${accent};margin-bottom:10px;">
          <span>SIGNAL MONITOR // ${escapeHtml(headerTag)}</span><span>LIVE TELEMETRY</span>
        </div>
        <canvas data-spark width="560" height="190" style="width:100%;height:${isShorts ? '130px' : '190px'};border-radius:8px;background:rgba(0,0,0,0.28);margin-bottom:14px;"></canvas>
        <div style="font-family:monospace;font-size:${isShorts ? '15px' : '17px'};line-height:1.45;">
          &gt; ${escapeHtml(shot.narration_text.slice(0, 120))}
        </div>
      </div>
      ${imgSrc ? `<img src="${escapeHtml(imgSrc)}" style="width:100%;height:${isShorts ? '210px' : '310px'};object-fit:cover;border-radius:10px;border:1px solid ${accent}44;" />` : ''}
    `;
    board.appendChild(card);
    sparkCanvas = card.querySelector('[data-spark]');
    sparkCtx = sparkCanvas ? sparkCanvas.getContext('2d') : null;
    animatedEls.push({ el: card, delay: 0, rot: 0 });
  }

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      for (const item of animatedEls) {
        const local = Math.max(0, Math.min(1, (progress - item.delay) / 0.24));
        const e = helpers.easeOutBack(local);
        item.el.style.opacity = Math.min(1, local * 2.2).toFixed(3);
        item.el.style.transform = `rotate(${item.rot}deg) scale(${(0.9 + 0.1 * e).toFixed(4)})`;
        if (item.redactor) {
          const unmask = helpers.easeOutExpo(Math.max(0, Math.min(1, (progress - 0.22) / 0.32)));
          item.redactor.style.transform = `scaleX(${(1 - unmask).toFixed(3)})`;
        }
      }
      for (const conn of connectors) {
        conn.setProgress(Math.max(0, Math.min(1, (progress - 0.15) / 0.45)));
      }
      if (sparkCtx && sparkCanvas) {
        const cw = sparkCanvas.width;
        const ch = sparkCanvas.height;
        sparkCtx.clearRect(0, 0, cw, ch);
        sparkCtx.strokeStyle = accent;
        sparkCtx.lineWidth = 3;
        sparkCtx.beginPath();
        const ptsCount = 36;
        const drawn = Math.max(2, Math.floor(ptsCount * Math.min(1, progress / 0.72)));
        for (let i = 0; i < drawn; i++) {
          const x = (i / (ptsCount - 1)) * (cw - 24) + 12;
          const wave = Math.sin(i * 0.55 + progress * 6) * 28 + Math.cos(i * 0.22) * 20;
          const y = ch * 0.52 - wave - (i / ptsCount) * 26;
          if (i === 0) sparkCtx.moveTo(x, y);
          else sparkCtx.lineTo(x, y);
        }
        sparkCtx.stroke();
      }
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
