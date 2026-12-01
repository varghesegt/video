/**
 * ARollCutoutHook: After Effects "Text Behind Creator" hook with chrome display type, SVG energy arcs & synced rembg cutout.
 */
import { createCinemaBackdrop, escapeHtml } from '../core/backdrop_fx.js';

function loadAudioSyncedVideo(url) {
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

function preloadMatteFrames(urls) {
  if (!Array.isArray(urls) || urls.length === 0) return Promise.resolve([]);
  return Promise.all(
    urls.map(
      (src) =>
        new Promise((resolve) => {
          const im = new Image();
          im.onload = () => resolve(im);
          im.onerror = () => resolve(null);
          im.src = src;
        })
    )
  ).then((arr) => arr.filter(Boolean));
}

export async function createARollCutoutHookScene({ footageLayer, hudLayer, svgLayer, shot, meta, helpers }) {
  const accent = shot.accent_color || '#F5A623';
  const accent2 = meta.palette?.accent_red || '#E53935';
  const params = shot.params || {};
  const isShorts = meta.format === 'shorts' || meta.height > meta.width;

  const videoEl = await loadAudioSyncedVideo(params.aroll_video);
  const matteImgs = await preloadMatteFrames(params.matte_frames);

  let fallbackBackdrop = null;
  const stageBg = document.createElement('div');
  stageBg.style.cssText = 'position:absolute;inset:0;overflow:hidden;background:#06080D;';
  footageLayer.innerHTML = '';

  if (videoEl) {
    videoEl.style.cssText = `
      position:absolute;inset:-2%;width:104%;height:104%;object-fit:cover;
      filter:${matteImgs.length ? 'blur(5px) brightness(0.44) contrast(1.16) saturate(0.82)' : 'contrast(1.10) saturate(1.08)'};
      transform-origin:50% 42%;
    `;
    stageBg.appendChild(videoEl);

    if (matteImgs.length) {
      const aura = document.createElement('div');
      aura.style.cssText = `
        position:absolute;inset:0;pointer-events:none;
        background:radial-gradient(circle at 50% 28%, ${accent}58 0%, rgba(16,22,36,0.42) 48%, rgba(5,7,11,0.92) 100%);
      `;
      stageBg.appendChild(aura);
    }
    footageLayer.appendChild(stageBg);
  } else {
    fallbackBackdrop = await createCinemaBackdrop(footageLayer, shot, meta, { scrim: 'medium' });
  }

  // Animated After Effects accent frame brackets behind speaker
  let accentLineL = null;
  let accentLineR = null;
  if (svgLayer) {
    const W = meta.width || 1080;
    const H = meta.height || 1920;
    svgLayer.setAttribute('viewBox', `0 0 ${W} ${H}`);
    svgLayer.innerHTML = `
      <line id="hk-l" x1="${W * 0.12}" y1="${H * 0.15}" x2="${W * 0.12}" y2="${H * 0.15}" stroke="${accent}" stroke-width="3" stroke-linecap="round" opacity="0.7" />
      <line id="hk-r" x1="${W * 0.88}" y1="${H * 0.15}" x2="${W * 0.88}" y2="${H * 0.15}" stroke="${accent}" stroke-width="3" stroke-linecap="round" opacity="0.7" />
    `;
    accentLineL = svgLayer.querySelector('#hk-l');
    accentLineR = svgLayer.querySelector('#hk-r');
  }

  // Layer 2 (Behind Foreground Cutout): Chrome Display Headline + Kinetic Badge
  const behindLayer = document.createElement('div');
  behindLayer.style.cssText = `
    position:absolute;inset:0;z-index:2;pointer-events:none;
    display:flex;flex-direction:column;align-items:center;justify-content:flex-start;
    padding-top:${isShorts ? '8.5%' : '7%'};text-align:center;
  `;

  const kicker = escapeHtml(params.hook_kicker || 'BUSINESS BREAKDOWN').toUpperCase();
  const bigHeadline = escapeHtml(params.behind_text || shot.asset_query || 'THE REAL SECRET').toUpperCase();

  behindLayer.innerHTML = `
    <div data-kicker style="
      display:inline-flex;align-items:center;gap:8px;
      padding:6px 16px;border-radius:999px;
      background:rgba(10,14,22,0.88);border:1px solid ${accent}99;
      color:${accent};font-size:13px;font-weight:800;letter-spacing:0.24em;
      margin-bottom:8px;box-shadow:0 10px 28px rgba(0,0,0,0.65);
    ">
      <span style="width:7px;height:7px;border-radius:50%;background:${accent};"></span>
      ${kicker}
    </div>
    <div data-headline style="
      font-family:'Oswald','Impact',sans-serif;font-weight:900;
      font-size:${isShorts ? '154px' : '168px'};line-height:0.88;
      letter-spacing:0.015em;text-transform:uppercase;
      background:linear-gradient(180deg, #FFFFFF 0%, #E2E8F0 62%, ${accent} 100%);
      -webkit-background-clip:text;-webkit-text-fill-color:transparent;
      filter:drop-shadow(0 18px 42px rgba(0,0,0,0.92));
      max-width:94%;word-break:break-word;
    ">${bigHeadline}</div>
    <div data-rule style="height:4px;width:0px;border-radius:99px;background:linear-gradient(90deg, transparent, ${accent}, transparent);margin-top:8px;"></div>
    <div data-subpill style="
      margin-top:10px;padding:7px 22px;border-radius:8px;
      background:linear-gradient(135deg, ${accent2}, #B91C1C);color:#FFFFFF;
      font-family:'Oswald',sans-serif;font-weight:800;font-size:${isShorts ? '31px' : '33px'};
      letter-spacing:0.12em;box-shadow:0 12px 34px ${accent2}77, inset 0 1px 0 rgba(255,255,255,0.28);
    ">${escapeHtml(params.badge_sub || 'PROFIT FORMULA').toUpperCase()}</div>
  `;
  hudLayer.appendChild(behindLayer);

  // Layer 3 (Foreground): Synchronously rasterized temporal-smoothed rembg cutout canvas (0ms swap lag)
  let fgCanvas = null;
  let fgCtx = null;
  let fgLastIdx = -1;
  if (matteImgs.length > 0) {
    fgCanvas = document.createElement('canvas');
    fgCanvas.width = matteImgs[0].naturalWidth || 720;
    fgCanvas.height = matteImgs[0].naturalHeight || 1280;
    fgCtx = fgCanvas.getContext('2d');
    if (fgCtx) fgCtx.drawImage(matteImgs[0], 0, 0, fgCanvas.width, fgCanvas.height);
    fgCanvas.style.cssText = `
      position:absolute;inset:0;width:100%;height:100%;object-fit:cover;
      z-index:3;pointer-events:none;transform-origin:50% 42%;
      filter:contrast(1.08) saturate(1.06) drop-shadow(0 -12px 34px ${accent}55) drop-shadow(0 8px 30px rgba(0,0,0,0.75));
    `;
    hudLayer.appendChild(fgCanvas);
  }

  const kickerEl = behindLayer.querySelector('[data-kicker]');
  const headEl = behindLayer.querySelector('[data-headline]');
  const ruleEl = behindLayer.querySelector('[data-rule]');
  const subEl = behindLayer.querySelector('[data-subpill]');

  return {
    async seek(progress, localMs, durationMs) {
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
      }

      const zoom = 1.01 + progress * 0.085;
      const driftY = Math.sin(progress * Math.PI * 1.5) * 3;
      if (videoEl) videoEl.style.transform = `scale(${zoom.toFixed(4)}) translateY(${driftY.toFixed(1)}px)`;
      if (fgCanvas && matteImgs.length > 0) {
        const matteFps = Number(params.matte_fps || meta.fps || 60);
        const idx = Math.min(matteImgs.length - 1, Math.max(0, Math.round((localMs / 1000) * matteFps)));
        if (fgCtx && fgLastIdx !== idx && matteImgs[idx]) {
          fgLastIdx = idx;
          fgCtx.clearRect(0, 0, fgCanvas.width, fgCanvas.height);
          fgCtx.drawImage(matteImgs[idx], 0, 0, fgCanvas.width, fgCanvas.height);
        }
        fgCanvas.style.transform = `scale(${zoom.toFixed(4)}) translateY(${driftY.toFixed(1)}px)`;
      }

      const H = meta.height || 1920;
      const lineLen = helpers.easeOutExpo(Math.min(1, progress / 0.35)) * (H * 0.14);
      if (accentLineL) accentLineL.setAttribute('y2', (H * 0.15 + lineLen).toFixed(1));
      if (accentLineR) accentLineR.setAttribute('y2', (H * 0.15 + lineLen).toFixed(1));

      const eIn = helpers.easeOutBack(Math.min(1, progress / 0.22));
      const rackBlur = Math.max(0, (1 - Math.min(1, progress / 0.16)) * 6);
      if (headEl) {
        headEl.style.opacity = Math.min(1, progress / 0.10).toFixed(3);
        headEl.style.transform = `scale(${(0.84 + 0.16 * eIn).toFixed(4)}) translateY(${((1 - eIn) * 20).toFixed(1)}px)`;
        headEl.style.filter = `blur(${rackBlur.toFixed(1)}px) drop-shadow(0 18px 42px rgba(0,0,0,0.92))`;
      }
      if (ruleEl) ruleEl.style.width = `${Math.round(300 * helpers.easeOutExpo(Math.min(1, progress / 0.28)))}px`;
      if (kickerEl) kickerEl.style.opacity = Math.min(1, progress / 0.12).toFixed(3);
      if (subEl) {
        const eSub = helpers.easeOutBack(Math.max(0, Math.min(1, (progress - 0.12) / 0.22)));
        subEl.style.opacity = Math.min(1, Math.max(0, (progress - 0.12) / 0.10)).toFixed(3);
        subEl.style.transform = `scale(${(0.85 + 0.15 * eSub).toFixed(4)})`;
      }
    },
    dispose() {
      if (fallbackBackdrop) fallbackBackdrop.dispose();
      if (videoEl) {
        videoEl.pause();
        videoEl.removeAttribute('src');
        videoEl.load();
      }
    },
  };
}
