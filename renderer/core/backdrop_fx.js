/**
 * DaVinci Resolve / After Effects Cinema Backdrop & Multi-Cut Engine.
 * Zero 3D geometric clutter: composites full-bleed <video> B-roll or multi-cut Ken Burns photography
 * with filmic grading, directional readability scrims, subtle grain, and optical cut flashes.
 */

export function escapeHtml(s) {
  return String(s || '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;');
}

function loadImg(url) {
  return new Promise((resolve) => {
    if (!url) return resolve(null);
    const im = new Image();
    im.onload = () => resolve(url);
    im.onerror = () => resolve(null);
    im.src = url;
  });
}

function loadVideo(url) {
  return new Promise((resolve) => {
    if (!url) return resolve(null);
    const v = document.createElement('video');
    v.src = url;
    v.muted = true;
    v.playsInline = true;
    v.preload = 'auto';
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      resolve(ok ? v : null);
    };
    v.onloadeddata = () => finish(v.readyState >= 2 && Number.isFinite(v.duration) && v.duration > 0);
    v.onerror = () => finish(false);
    setTimeout(() => finish(false), 4000);
  });
}

/**
 * Create a full-bleed cinema footage layer (live video or multi-photo dynamic edit) inside #footage-layer.
 */
export async function createCinemaBackdrop(footageLayer, shot, meta, options = {}) {
  footageLayer.innerHTML = '';
  const isLight = meta.mode === 'light';
  const accent = shot.accent_color || (isLight ? '#1D4ED8' : '#F5A623');
  const params = shot.params || {};
  const scrimStrength = options.scrim ?? 'medium'; // 'light' | 'medium' | 'heavy'

  // Collect visual sources: video first, else multi-cut photos
  const videoUrl = options.disableVideo ? null : (params.bg_video || params.video_path || null);
  const candidateImgs = [];
  for (const cand of [
    ...(Array.isArray(params.cut_photos) ? params.cut_photos : []),
    params.bg_image,
    params.image_path,
    params.article_image,
    ...(Array.isArray(params.board_photos) ? params.board_photos : []),
    ...(Array.isArray(params.photos) ? params.photos : []),
  ]) {
    if (cand && !candidateImgs.includes(cand)) {
      candidateImgs.push(cand);
    }
  }

  let videoEl = await loadVideo(videoUrl);
  const validPhotos = videoEl ? [] : (await Promise.all(candidateImgs.slice(0, 4).map(loadImg))).filter(Boolean);

  const mediaWrap = document.createElement('div');
  mediaWrap.style.cssText = 'position:absolute;inset:0;overflow:hidden;background:#090D16;';

  if (videoEl) {
    videoEl.style.cssText = `
      position:absolute;inset:-2.5%;width:105%;height:105%;object-fit:cover;
      filter:${isLight ? 'contrast(1.06) saturate(1.06)' : 'contrast(1.10) saturate(1.08) brightness(0.95)'};
    `;
    mediaWrap.appendChild(videoEl);
  } else if (validPhotos.length > 0) {
    mediaWrap._photoEls = validPhotos.map((src, idx) => {
      const img = document.createElement('img');
      img.src = src;
      img.style.cssText = `
        position:absolute;inset:-3.5%;width:107%;height:107%;object-fit:cover;
        opacity:${idx === 0 ? '1' : '0'};
        filter:${isLight ? 'contrast(1.05) saturate(1.05)' : 'contrast(1.07) saturate(1.08) brightness(1.0)'};
        transform-origin:center center;
      `;
      mediaWrap.appendChild(img);
      return img;
    });
  } else {
    // Rich architectural studio plate when offline/no assets (no ugly wireframes)
    const studio = document.createElement('div');
    studio.style.cssText = `
      position:absolute;inset:0;
      background:${
        isLight
          ? `radial-gradient(circle at 25% 25%, #EFE9DC 0%, #DFD6C3 48%, #C9BFA9 100%)`
          : `radial-gradient(circle at 28% 22%, #1D283E 0%, #0E1422 52%, #070A10 100%)`
      };
    `;
    const beam = document.createElement('div');
    beam.style.cssText = `
      position:absolute;inset:-20%;
      background:linear-gradient(120deg, transparent 35%, ${accent}1F 50%, transparent 65%);
      transform:translateX(-15%);
    `;
    studio.appendChild(beam);
    mediaWrap.appendChild(studio);
    mediaWrap._beam = beam;
  }

  // DaVinci Resolve filmic readability scrim (keeps photography rich while guarding overlay text contrast)
  const scrim = document.createElement('div');
  const alphaMap = {
    light: isLight ? [0.03, 0.16] : [0.04, 0.22],
    medium: isLight ? [0.12, 0.34] : [0.16, 0.44],
    heavy: isLight ? [0.20, 0.46] : [0.26, 0.56],
  }[scrimStrength] || [0.16, 0.44];

  scrim.style.cssText = `
    position:absolute;inset:0;pointer-events:none;
    background:linear-gradient(
      180deg,
      rgba(8,11,18,${alphaMap[0]}) 0%,
      rgba(8,11,18,${((alphaMap[0] + alphaMap[1]) * 0.5).toFixed(2)}) 45%,
      rgba(8,11,18,${alphaMap[1]}) 100%
    );
  `;

  // Atmospheric color-coordinated ambient rim light linking footage to HUD & caption accent palette
  const colorRim = document.createElement('div');
  colorRim.style.cssText = `
    position:absolute;inset:0;pointer-events:none;
    background:radial-gradient(circle at 82% 18%, ${accent}26 0%, transparent 46%),
               radial-gradient(circle at 18% 82%, ${accent}1F 0%, transparent 48%);
  `;

  // Optical flash overlay for razor-clean editorial cut punches
  const flash = document.createElement('div');
  flash.style.cssText = 'position:absolute;inset:0;background:#FFFFFF;opacity:0;pointer-events:none;';

  footageLayer.append(mediaWrap, scrim, colorRim, flash);

  return {
    hasMedia: Boolean(videoEl || validPhotos.length > 0),
    hasVideo: Boolean(videoEl),
    photoCount: validPhotos.length,
    async seek(progress, localMs, _durationMs) {
      if (videoEl && Number.isFinite(videoEl.duration) && videoEl.duration > 0) {
        const target = ((localMs / 1000) % videoEl.duration);
        if (Math.abs(videoEl.currentTime - target) > 0.012) {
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
            setTimeout(done, 120);
          });
        }
        const zoom = 1.01 + progress * 0.055;
        const floatY = Math.sin(progress * Math.PI * 2) * 3.5;
        videoEl.style.transform = `scale(${zoom.toFixed(4)}) translateY(${floatY.toFixed(1)}px)`;
      } else if (mediaWrap._photoEls && mediaWrap._photoEls.length > 0) {
        const imgs = mediaWrap._photoEls;
        const count = imgs.length;
        const slot = progress * count;
        const activeIdx = Math.min(count - 1, Math.floor(slot));
        const localP = slot - activeIdx;
        // 15% smooth dissolve across cut boundaries
        const crossOut = localP > 0.85 && activeIdx < count - 1 ? (localP - 0.85) / 0.15 : 0;

        for (let i = 0; i < count; i++) {
          const img = imgs[i];
          const dir = i % 2 === 0 ? 1 : -1;
          if (i === activeIdx) {
            img.style.opacity = (1 - crossOut).toFixed(3);
            const sc = i % 2 === 0 ? (1.02 + localP * 0.095) : (1.11 - localP * 0.085);
            const tx = dir * (-10 + localP * 20);
            const ty = Math.sin(localP * Math.PI) * -4;
            img.style.transform = `scale(${sc.toFixed(4)}) translate(${tx.toFixed(1)}px, ${ty.toFixed(1)}px)`;
          } else if (i === activeIdx + 1 && crossOut > 0.01) {
            img.style.opacity = crossOut.toFixed(3);
            img.style.transform = `scale(1.01)`;
          } else {
            img.style.opacity = '0';
          }
        }
        // Subtle 110ms optical cut flash on multi-photo transitions
        if (count > 1 && activeIdx > 0 && localP < 0.07) {
          flash.style.opacity = (0.18 * (1 - localP / 0.07)).toFixed(3);
        } else {
          flash.style.opacity = '0';
        }
      } else if (mediaWrap._beam) {
        mediaWrap._beam.style.transform = `translateX(${(-15 + progress * 35).toFixed(1)}%)`;
      }
    },
    dispose() {
      if (videoEl) {
        videoEl.pause();
        videoEl.removeAttribute('src');
        videoEl.load();
      }
      footageLayer.innerHTML = '';
    },
  };
}
