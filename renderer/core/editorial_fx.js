/**
 * Reusable animated vector & editorial chrome helpers (SVG threads, brackets, stamps, highlights).
 */

const SVG_NS = 'http://www.w3.org/2000/svg';

export function createSvgEl(tag, attrs = {}) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    el.setAttribute(k, String(v));
  }
  return el;
}

export function attachAnimatedConnector(svgLayer, x1, y1, x2, y2, accent = '#E53935', dashed = false) {
  const path = createSvgEl('path', {
    d: `M ${x1} ${y1} Q ${(x1 + x2) / 2} ${Math.min(y1, y2) - 42} ${x2} ${y2}`,
    fill: 'none',
    stroke: accent,
    'stroke-width': 2.5,
    'stroke-linecap': 'round',
    opacity: 0.85,
  });
  if (dashed) {
    path.setAttribute('stroke-dasharray', '8 6');
  }
  svgLayer.appendChild(path);
  const len = path.getTotalLength ? path.getTotalLength() : 400;
  if (!dashed) {
    path.setAttribute('stroke-dasharray', `${len}`);
    path.setAttribute('stroke-dashoffset', `${len}`);
  }
  return {
    el: path,
    setProgress(p) {
      if (!dashed) {
        path.setAttribute('stroke-dashoffset', `${Math.max(0, len * (1 - p)).toFixed(1)}`);
      }
      path.setAttribute('opacity', Math.min(0.92, p * 1.4).toFixed(2));
    },
  };
}

export function renderDocumentaryCornerBadge(hudLayer, text, accent, isLight, isShorts) {
  const badge = document.createElement('div');
  badge.style.cssText = `
    position:absolute;
    right:${isShorts ? '6%' : '4%'};
    top:${isShorts ? '10%' : '5%'};
    font-family:'Inter',monospace;
    font-size:11px;
    font-weight:700;
    letter-spacing:0.18em;
    padding:5px 10px;
    border-radius:4px;
    background:${isLight ? 'rgba(24,24,27,0.06)' : 'rgba(255,255,255,0.06)'};
    border:1px solid ${accent}44;
    color:${isLight ? '#3F3F46' : '#CBD5E1'};
    opacity:0.82;
  `;
  badge.textContent = String(text || 'ARCHIVE BRIEF').toUpperCase().slice(0, 28);
  hudLayer.appendChild(badge);
  return badge;
}
