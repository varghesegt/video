/**
 * ARollPunchHUD: Clean unboxed talking-head jump cuts, full-bleed 50/50 split B-roll, & hairline callouts.
 * Variants: full_punch | split_50_50 | minimal_tag
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

function loadVideo(url) {
  return new Promise((resolve) => {
    if (!url) return resolve(null);
    const v = document.createElement('video');
    v.src = url;
    v.muted = true;
    v.playsInline = true;
    v.preload = 'auto';
    let done = false;
    const fin = (ok) => {
      if (done) return;
      done = true;
      resolve(ok ? v : null);
    };
    const checkReady = () => {
      if (v.readyState >= 2 && Number.isFinite(v.duration) && v.duration > 0) fin(true);
    };
    v.onloadeddata = checkReady;
    v.oncanplay = checkReady;
    v.onerror = () => fin(false);
    v.load();
    setTimeout(() => fin(false), 10000);
  });
}

export async function createARollPunchHUDScene({ footageLayer, hudLayer, shot, meta, helpers }) {
  const accent = shot.accent_color || '#F5A623';
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;
  const variant = String(params.layout_variant || 'minimal_tag');

  const videoEl = await loadVideo(params.aroll_video);
  let fallbackBackdrop = null;
  let splitBrollBackdrop = null;
  footageLayer.innerHTML = '';

  const zStart = Number(params.zoom_start ?? 1.12);
  const zEnd = Number(params.zoom_end ?? 1.22);
  const focusY = Number(params.face_y_pct ?? 42);

  if (variant === 'split_50_50') {
    // True 50/50 Split Screen: Top half live B-roll video/photo, bottom half eye-line framed creator A-roll
    const splitTop = document.createElement('div');
    splitTop.style.cssText = isShorts
      ? 'position:absolute;left:0;right:0;top:0;height:50%;overflow:hidden;background:#080B12;'
      : 'position:absolute;left:0;top:0;bottom:0;width:50%;overflow:hidden;background:#080B12;';
    footageLayer.appendChild(splitTop);
    splitBrollBackdrop = await createCinemaBackdrop(splitTop, shot, meta, { scrim: 'light' });

    const splitBottom = document.createElement('div');
    splitBottom.style.cssText = isShorts
      ? 'position:absolute;left:0;right:0;bottom:0;height:50%;overflow:hidden;background:#06080D;'
      : 'position:absolute;right:0;top:0;bottom:0;width:50%;overflow:hidden;background:#06080D;';
    if (videoEl) {
      const splitFocusY = Math.min(72, Math.max(54, focusY + 20));
      videoEl.style.cssText = `
        position:absolute;inset:0;width:100%;height:100%;object-fit:cover;
        object-position:50% ${splitFocusY}%;
        filter:contrast(1.10) saturate(1.08);
        transform-origin:50% ${splitFocusY}%;
      `;
      splitBottom.appendChild(videoEl);
    }
    const botScrim = document.createElement('div');
    botScrim.style.cssText = 'position:absolute;inset:0;pointer-events:none;background:linear-gradient(180deg, rgba(6,8,14,0.22) 0%, transparent 35%, rgba(6,8,14,0.68) 100%);';
    splitBottom.appendChild(botScrim);
    footageLayer.appendChild(splitBottom);

    // Crisp glowing hairline seam separating B-roll and speaker halves
    const seam = document.createElement('div');
    seam.style.cssText = isShorts
      ? `position:absolute;left:0;right:0;top:50%;height:3px;z-index:3;background:linear-gradient(90deg, ${accent}, #FFFFFF, ${accent});box-shadow:0 0 18px ${accent};`
      : `position:absolute;top:0;bottom:0;left:50%;width:3px;z-index:3;background:linear-gradient(180deg, ${accent}, #FFFFFF, ${accent});box-shadow:0 0 18px ${accent};`;
    hudLayer.appendChild(seam);
  } else if (videoEl) {
    const wrap = document.createElement('div');
    wrap.style.cssText = 'position:absolute;inset:0;overflow:hidden;background:#06080D;';
    videoEl.style.cssText = `
      position:absolute;inset:0;width:100%;height:100%;object-fit:cover;
      filter:contrast(1.10) saturate(1.08) brightness(0.98);
      transform-origin:50% ${focusY}%;
    `;
    const scrim = document.createElement('div');
    scrim.style.cssText = `
      position:absolute;inset:0;pointer-events:none;
      background:
        radial-gradient(circle at 14% 16%, ${accent}1F 0%, transparent 40%),
        linear-gradient(180deg, rgba(6,8,14,0.34) 0%, rgba(6,8,14,0) 24%, rgba(6,8,14,0) 68%, rgba(6,8,14,0.68) 100%);
    `;
    wrap.append(videoEl, scrim);
    footageLayer.appendChild(wrap);
  } else {
    fallbackBackdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'light' });
  }

  // Unboxed minimal typographic accent label ONLY on minimal_tag or split_50_50 (never .ae-glass cards; zero overlays on full_punch!)
  let tagEl = null;
  let barEl = null;
  if (variant !== 'full_punch') {
    const badgeTitle = escapeHtml(params.hud_kicker || 'KEY INSIGHT').toUpperCase();
    const badgeMain = escapeHtml(params.hud_headline || shot.asset_query || '').toUpperCase();
    if (badgeMain) {
      tagEl = document.createElement('div');
      const topPos = variant === 'split_50_50' ? (isShorts ? '42.5%' : '8%') : (isShorts ? '8%' : '7%');
      tagEl.style.cssText = `
        position:absolute;left:${isShorts ? '6%' : '5%'};top:${topPos};
        padding:${variant === 'split_50_50' ? '6px 14px' : '8px 14px'};border-left:4px solid ${accent};pointer-events:none;
        background:rgba(8,11,18,0.56);backdrop-filter:blur(8px);border-radius:0 6px 6px 0;
        max-width:${isShorts ? '82%' : '44%'};
      `;
      tagEl.innerHTML = `
        <div style="font-size:11px;font-weight:800;letter-spacing:0.24em;color:${accent};text-shadow:0 2px 10px rgba(0,0,0,0.95);margin-bottom:2px;">${badgeTitle}</div>
        <div style="font-family:'Oswald','Inter',sans-serif;font-weight:800;font-size:${isShorts ? '28px' : '32px'};line-height:1.06;letter-spacing:0.02em;color:#FFFFFF;text-shadow:0 4px 18px rgba(0,0,0,0.95);">${badgeMain}</div>
        <div data-bar style="height:2.5px;width:0%;background:linear-gradient(90deg, ${accent}, transparent);border-radius:99px;margin-top:6px;"></div>
      `;
      hudLayer.appendChild(tagEl);
      barEl = tagEl.querySelector('[data-bar]');
    }
  }

  return {
    async seek(progress, localMs, durationMs) {
      if (splitBrollBackdrop) {
        await splitBrollBackdrop.seek(progress, localMs, durationMs);
      }
      if (fallbackBackdrop) {
        await fallbackBackdrop.seek(progress, localMs, durationMs);
      }
      if (videoEl && Number.isFinite(videoEl.duration) && videoEl.duration > 0) {
        const target = Math.min(videoEl.duration - 0.008, Math.max(0, localMs / 1000));
        if (Math.abs(videoEl.currentTime - target) > 0.004) {
          await new Promise((res) => {
            let resolved = false;
            const done = () => {
              if (!resolved) {
                resolved = true;
                videoEl.removeEventListener('seeked', done);
                res();
              }
            };
            videoEl.addEventListener('seeked', done, { once: true });
            videoEl.currentTime = target;
            setTimeout(done, 350);
          });
        }
        const ease = helpers.easeOutExpo(Math.min(1, progress / 0.25));
        const effStart = variant === 'split_50_50' ? 1.00 : zStart;
        const effEnd = variant === 'split_50_50' ? 1.06 : zEnd;
        const sc = effStart + (effEnd - effStart) * (0.45 * ease + 0.55 * progress);
        const driftY = Math.sin(progress * Math.PI * 1.4) * 2;
        videoEl.style.transform = `scale(${sc.toFixed(4)}) translateY(${driftY.toFixed(1)}px)`;
      }
      if (tagEl) {
        const enter = helpers.easeOutExpo(Math.min(1, progress / 0.20));
        tagEl.style.opacity = enter.toFixed(3);
        tagEl.style.transform = `translateX(${((1 - enter) * -18).toFixed(1)}px)`;
        if (barEl) barEl.style.width = `${Math.round(helpers.clamp01(progress * 1.15) * 100)}%`;
      }
    },
    dispose() {
      if (splitBrollBackdrop) splitBrollBackdrop.dispose();
      if (fallbackBackdrop) fallbackBackdrop.dispose();
      if (videoEl) {
        videoEl.pause();
        videoEl.removeAttribute('src');
        videoEl.load();
      }
    },
  };
}
