/**
 * Z-4 Cinematic Karaoke Captions: Word-synced spring pops, edge-less cinema glow & high-contrast typography.
 */

const ICONS = {
  dollar: `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M12 2v20M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6"/></svg>`,
  alert: `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>`,
  trend_down: `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><polyline points="23 18 13.5 8.5 8.5 13.5 1 6"/><polyline points="17 18 23 18 23 12"/></svg>`,
  trend_up: `<svg width="30" height="30" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6"><polyline points="23 6 13.5 15.5 8.5 10.5 1 18"/><polyline points="17 6 23 6 23 12"/></svg>`,
};

const WEALTH_RE = /^(profit|profits|money|revenue|margin|margins|cash|rich|billion|million|crore|growth|soar|surge|value|scale|turnover)$/;
const CRISIS_RE = /^(not|never|dont|lost|loss|losses|cheap|cheaper|crash|drop|collapse|fell|mistake|problem|trap|fail|failed|risk|danger|dead|bankrupt|wrong|miss)$/;
const SYSTEM_RE = /^(volume|flywheel|system|engine|footfall|quantum|speed|ai|always|every|secret|model|data|chips|strategy)$/;

function resolveSemanticColor(word, active, shotAccent, isLight) {
  const alnum = word.toLowerCase().replace(/[^a-z0-9]/g, '');
  const map = active.word_colors || {};
  if (alnum && map[alnum]) return map[alnum];
  if (/[\$]/.test(word) || WEALTH_RE.test(alnum)) return isLight ? '#059669' : '#10B981';
  if (/%|\d/.test(word)) return isLight ? '#D97706' : '#F5A623';
  if (CRISIS_RE.test(alnum)) return isLight ? '#DC2626' : '#EF4444';
  if (SYSTEM_RE.test(alnum)) return isLight ? '#0284C7' : '#38BDF8';
  return shotAccent;
}

export function renderCaptionsHUD(container, shot, meta, globalMs) {
  container.innerHTML = '';
  const captions = shot.captions || [];
  const active = captions.find((c) => globalMs >= c.start_ms && globalMs <= c.end_ms);
  if (!active) return;

  const isShorts = meta.format === 'shorts' || meta.height > meta.width;
  const isLight = meta.mode === 'light';
  const styleMode = active.style || 'pill_pop';
  const elapsed = Math.max(0, globalMs - active.start_ms);
  const popProgress = Math.min(1, elapsed / 90);
  const enterEase = 1 - Math.pow(1 - popProgress, 3);
  const enterScale = 0.94 + 0.06 * enterEase;
  const enterBlur = 0;
  const opacity = 1.0;

  const shotAccent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const highlights = new Set((active.highlight_words || []).map((w) => w.toLowerCase().replace(/[^a-z0-9$%]/g, '')));
  const words = active.text.split(/\s+/).filter(Boolean);
  const spans = Array.isArray(active.word_spans) && active.word_spans.length === words.length ? active.word_spans : null;
  const burstDur = Math.max(1, active.end_ms - active.start_ms);

  const isSplit50 = shot.primitive === 'ARollPunchHUD' && shot.params?.layout_variant === 'split_50_50';

  // Subtle edge-less cinema gradient scrim beneath captions tinted softly by shot accent
  const mist = document.createElement('div');
  mist.style.cssText = `
    position:absolute;left:0;right:0;bottom:0;height:${isShorts ? (isSplit50 ? '24%' : '35%') : '20%'};
    background:linear-gradient(180deg, rgba(0,0,0,0) 0%, rgba(4,6,12,0.56) 56%, rgba(4,6,12,0.82) 100%);
    pointer-events:none;
  `;
  container.appendChild(mist);

  const wrap = document.createElement('div');
  wrap.style.cssText = `
    position:absolute;
    left:${isShorts ? '5%' : '8%'};
    right:${isShorts ? '11%' : '8%'};
    bottom:${isShorts ? (isSplit50 ? '11.5%' : '18%') : '5.5%'};
    display:flex;justify-content:center;align-items:center;
    transform:scale(${enterScale.toFixed(4)}) translateY(${styleMode === 'kinetic_lift' ? ((1 - enterEase) * 14).toFixed(1) : '0'}px);
    filter:${enterBlur > 0.1 ? `blur(${enterBlur.toFixed(1)}px)` : 'none'};
    opacity:${opacity.toFixed(3)};
    pointer-events:none;
  `;

  const row = document.createElement('div');
  row.style.cssText = `
    display:inline-flex;flex-wrap:wrap;justify-content:center;align-items:center;
    gap:${isShorts ? '12px 24px' : '8px 16px'};
    padding:${isShorts ? '8px 18px' : '8px 20px'};
    -webkit-font-smoothing:antialiased;text-rendering:geometricPrecision;
    ${isLight ? 'background:rgba(10,14,22,0.88);backdrop-filter:blur(14px);border-radius:14px;border:1px solid rgba(255,255,255,0.22);box-shadow:0 16px 40px rgba(0,0,0,0.48);' : ''}
  `;

  if (active.icon_name && ICONS[active.icon_name]) {
    const iconColor = active.icon_name === 'trend_down' || active.icon_name === 'alert'
      ? '#EF4444'
      : (active.icon_name === 'dollar' || active.icon_name === 'trend_up' ? '#10B981' : shotAccent);
    const iconSpan = document.createElement('span');
    iconSpan.innerHTML = ICONS[active.icon_name];
    iconSpan.style.cssText = `
      color:${iconColor};display:inline-flex;margin-right:4px;
      transform:scale(${(0.8 + 0.25 * enterEase).toFixed(3)});
      filter:drop-shadow(0 0 12px ${iconColor}99);
    `;
    row.appendChild(iconSpan);
  }

  for (let i = 0; i < words.length; i++) {
    const word = words[i];
    const clean = word.toLowerCase().replace(/[^a-z0-9$%]/g, '');
    const isHot = highlights.has(clean);
    const wordColor = resolveSemanticColor(word, active, shotAccent, false);

    const wStart = spans ? spans[i].start_ms : active.start_ms + (i / Math.max(1, words.length)) * burstDur;
    const wEnd = spans ? spans[i].end_ms : active.start_ms + ((i + 1) / Math.max(1, words.length)) * burstDur;
    const wDur = Math.max(90, wEnd - wStart);
    const isActive = globalMs >= wStart && globalMs <= Math.max(wStart + 80, wEnd);
    const isSpoken = globalMs >= wStart;
    const wordAge = Math.max(0, globalMs - wStart);
    const wordPct = Math.max(0, Math.min(1, wordAge / wDur));

    const pop = isActive ? 1.0 + 0.14 * Math.sin(Math.min(1, wordAge / 135) * Math.PI * 0.65) : 1.0;
    const shakeX = (styleMode === 'crisis_shake' && isActive && (isHot || wordColor === '#EF4444'))
      ? Math.sin(wordAge * 0.085) * Math.exp(-wordAge * 0.012) * 4.5
      : 0;
    const liftY = isActive ? (styleMode === 'kinetic_lift' ? -5 : -3) : 0;

    const span = document.createElement('span');
    span.style.position = 'relative';
    span.style.display = 'inline-block';
    span.style.fontFamily = isShorts ? "'Oswald', 'Impact', sans-serif" : "'Inter', 'Segoe UI', sans-serif";
    span.style.fontWeight = (isShorts || isHot || isActive) ? '900' : '700';
    span.style.fontSize = isShorts ? (isActive || isHot ? '64px' : '52px') : (isActive || isHot ? '38px' : '33px');
    span.style.letterSpacing = isShorts ? '0.035em' : '0.01em';
    span.style.lineHeight = '1.08';
    span.style.margin = isActive ? (isShorts ? '0 5px' : '0 3px') : '0 1px';
    span.style.transform = `translate(${shakeX.toFixed(1)}px, ${liftY}px) scale(${pop.toFixed(4)})`;

    const txtNode = document.createElement('span');
    txtNode.textContent = isShorts ? word.toUpperCase() : word;
    txtNode.style.position = 'relative';
    txtNode.style.zIndex = '2';

    if ((styleMode === 'pill_pop' || styleMode === 'crisis_shake') && isActive && isHot) {
      span.style.background = `linear-gradient(135deg, ${wordColor}, ${wordColor}CC 65%, rgba(255,255,255,0.22))`;
      span.style.padding = '3px 16px';
      span.style.borderRadius = '10px';
      span.style.border = '1px solid rgba(255,255,255,0.36)';
      span.style.boxShadow = `0 0 34px ${wordColor}AA, 0 12px 28px rgba(0,0,0,0.72), inset 0 1px 0 rgba(255,255,255,0.44)`;
      txtNode.style.color = '#FFFFFF';
      txtNode.style.textShadow = '0 2px 10px rgba(0,0,0,0.52)';
      span.appendChild(txtNode);
    } else if (styleMode === 'marker_sweep' && (isHot || isActive) && isSpoken) {
      const wipeW = isActive ? Math.max(18, Math.round(wordPct * 100)) : 100;
      const bar = document.createElement('span');
      bar.style.cssText = `
        position:absolute;left:-6px;right:-6px;bottom:2px;height:38%;z-index:1;
        background:linear-gradient(90deg, ${wordColor}DD, ${wordColor}99);
        border-radius:6px;transform:skewX(-8deg) scaleX(${(wipeW / 100).toFixed(3)});
        transform-origin:left center;box-shadow:0 0 18px ${wordColor}88;
      `;
      span.appendChild(bar);
      txtNode.style.color = '#FFFFFF';
      txtNode.style.webkitTextStroke = `${isShorts ? '1.6px' : '1.0px'} rgba(4,6,12,0.92)`;
      txtNode.style.paintOrder = 'stroke fill';
      txtNode.style.textShadow = `0 4px 16px rgba(0,0,0,0.94)`;
      span.appendChild(txtNode);
    } else if (styleMode === 'kinetic_lift' && isActive) {
      txtNode.style.color = wordColor;
      txtNode.style.webkitTextStroke = `${isShorts ? '1.8px' : '1.1px'} rgba(4,6,12,0.88)`;
      txtNode.style.paintOrder = 'stroke fill';
      txtNode.style.textShadow = `0 0 26px ${wordColor}99, 0 5px 18px rgba(0,0,0,0.95)`;
      const uLine = document.createElement('span');
      const uPct = Math.max(25, Math.round(wordPct * 100));
      uLine.style.cssText = `
        position:absolute;left:0;bottom:-4px;height:4px;width:${uPct}%;z-index:2;
        border-radius:99px;background:linear-gradient(90deg, ${wordColor}, #FFFFFF);
        box-shadow:0 0 14px ${wordColor};
      `;
      span.appendChild(txtNode);
      span.appendChild(uLine);
    } else if (isActive) {
      txtNode.style.color = wordColor;
      txtNode.style.webkitTextStroke = `${isShorts ? '1.8px' : '1.1px'} rgba(4,6,12,0.88)`;
      txtNode.style.paintOrder = 'stroke fill';
      txtNode.style.textShadow = `0 0 24px ${wordColor}88, 0 5px 18px rgba(0,0,0,0.95), 0 1px 4px rgba(0,0,0,0.96)`;
      span.appendChild(txtNode);
    } else if (isHot) {
      txtNode.style.color = wordColor;
      txtNode.style.webkitTextStroke = `${isShorts ? '1.6px' : '1.0px'} rgba(4,6,12,0.86)`;
      txtNode.style.paintOrder = 'stroke fill';
      txtNode.style.textShadow = `0 0 16px ${wordColor}55, 0 5px 18px rgba(0,0,0,0.94), 0 1px 4px rgba(0,0,0,0.95)`;
      span.appendChild(txtNode);
    } else {
      txtNode.style.color = isSpoken ? '#FFFFFF' : 'rgba(241, 245, 249, 0.80)';
      txtNode.style.webkitTextStroke = `${isShorts ? '1.5px' : '1.0px'} rgba(4,6,12,0.86)`;
      txtNode.style.paintOrder = 'stroke fill';
      txtNode.style.textShadow = '0 5px 18px rgba(0,0,0,0.94), 0 1px 4px rgba(0,0,0,0.95)';
      span.appendChild(txtNode);
    }
    row.appendChild(span);
  }

  wrap.appendChild(row);
  container.appendChild(wrap);
}
