/**
 * TimelineTrack3D (Broadcast Chronology Overlay): Full-bleed cinema footage + frosted milestone gallery & progress bar.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

export async function createTimelineTrackScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const backdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'heavy' });

  const milestones = Array.isArray(params.milestones) && params.milestones.length > 0
    ? params.milestones.slice(0, 4)
    : [
        { tag: 'PHASE 01', title: 'THE TRIGGER', detail: shot.narration_text.slice(0, 72) },
        { tag: 'PHASE 02', title: 'ESCALATION', detail: 'Key structural shifts compound below the surface.' },
        { tag: 'PHASE 03', title: 'TURNING POINT', detail: 'Evidence exposes what really drives the outcome.' },
      ];

  const stage = document.createElement('div');
  stage.style.cssText = `
    position:absolute;
    left:${isShorts ? '6%' : '7%'};
    right:${isShorts ? '6%' : '7%'};
    top:${isShorts ? '14%' : '12%'};
    bottom:${isShorts ? '28%' : '18%'};
    display:flex;flex-direction:column;justify-content:center;
    gap:${isShorts ? '16px' : '22px'};pointer-events:none;
  `;

  const railBar = document.createElement('div');
  railBar.className = 'ae-glass';
  railBar.style.cssText = 'padding:14px 22px;';
  railBar.innerHTML = `
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
      <span style="font-size:11px;font-weight:800;letter-spacing:0.22em;color:${accent};">CHRONOLOGY &bull; KEY MILESTONES</span>
      <span id="tl-counter" style="font-size:13px;font-weight:800;">01 / 0${milestones.length}</span>
    </div>
    <div style="position:relative;height:6px;border-radius:99px;background:rgba(148,163,184,0.24);overflow:hidden;">
      <div id="tl-progress-fill" style="height:100%;width:25%;background:${accent};border-radius:99px;"></div>
    </div>
    <div style="display:flex;justify-content:space-between;margin-top:8px;">
      ${milestones.map((m, idx) => `<span data-tl-chip="${idx}" style="font-size:12px;font-weight:800;letter-spacing:0.12em;opacity:${idx === 0 ? '1' : '0.55'};color:${idx === 0 ? accent : 'inherit'};">${escapeHtml(m.tag || `0${idx + 1}`)}</span>`).join('')}
    </div>
  `;
  stage.appendChild(railBar);

  const cardsGrid = document.createElement('div');
  cardsGrid.style.cssText = isShorts
    ? 'display:flex;flex-direction:column;gap:14px;'
    : `display:grid;grid-template-columns:repeat(${milestones.length}, 1fr);gap:18px;align-items:stretch;`;

  cardsGrid.innerHTML = milestones
    .map((m, idx) => {
      const thumb = m.image_path
        ? `<div style="${isShorts ? 'width:116px;height:116px;flex-shrink:0;' : 'width:100%;height:175px;margin-bottom:14px;'}border-radius:10px;overflow:hidden;border:1px solid rgba(255,255,255,0.14);"><img src="${escapeHtml(m.image_path)}" style="width:100%;height:100%;object-fit:cover;" /></div>`
        : '';
      return `
        <div data-tl-card="${idx}" class="ae-glass" style="
          padding:${isShorts ? '16px' : '18px'};
          border-left:${isShorts ? `4px solid ${accent}` : '1px solid rgba(255,255,255,0.14)'};
          border-top:${isShorts ? '1px solid rgba(255,255,255,0.14)' : `4px solid ${accent}`};
          display:flex;flex-direction:${isShorts ? 'row' : 'column'};
          gap:${isShorts ? '16px' : '0px'};align-items:${isShorts ? 'center' : 'stretch'};
        ">
          ${thumb}
          <div style="flex:1;min-width:0;">
            <div style="font-size:12px;font-weight:800;letter-spacing:0.18em;color:${accent};">${escapeHtml(m.tag || '')}</div>
            <div style="font-weight:800;font-size:${isShorts ? '21px' : '22px'};margin-top:4px;line-height:1.2;">${escapeHtml((m.title || '').slice(0, 32))}</div>
            <div style="font-size:15px;opacity:0.82;margin-top:6px;line-height:1.4;">${escapeHtml((m.detail || '').slice(0, 96))}</div>
          </div>
        </div>
      `;
    })
    .join('');

  stage.appendChild(cardsGrid);
  hudLayer.appendChild(stage);

  const counterEl = railBar.querySelector('#tl-counter');
  const fillEl = railBar.querySelector('#tl-progress-fill');
  const chips = Array.from(railBar.querySelectorAll('[data-tl-chip]'));
  const cards = Array.from(cardsGrid.querySelectorAll('[data-tl-card]'));

  return {
    async seek(progress, localMs, durationMs) {
      await backdrop.seek(progress, localMs, durationMs);
      const count = milestones.length;
      const activeIdx = Math.min(count - 1, Math.floor(progress * count));

      if (counterEl) counterEl.textContent = `0${activeIdx + 1} / 0${count}`;
      if (fillEl) fillEl.style.width = `${Math.max(8, Math.round(progress * 100))}%`;

      chips.forEach((chip, idx) => {
        chip.style.opacity = idx <= activeIdx ? '1' : '0.45';
        chip.style.color = idx <= activeIdx ? accent : 'inherit';
      });
      cards.forEach((card, idx) => {
        const isActive = idx === activeIdx;
        card.style.opacity = isActive ? '1' : (idx < activeIdx ? '0.80' : '0.46');
        card.style.transform = isActive ? 'scale(1.02)' : 'scale(0.98)';
      });
    },
    dispose() {
      backdrop.dispose();
    },
  };
}
