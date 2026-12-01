/**
 * Deterministic virtual-clock After Effects / DaVinci Resolve broadcast compositor for CineForge.
 * Zero 3D geometry clutter: every shot runs over full-bleed <video> or multi-cut cinema photography.
 */
import { renderCaptionsHUD } from './captions_hud.js';
import { createChapterCardScene } from '../primitives/chapter_card.js';
import { createDepthParallaxScene } from '../primitives/depth_parallax.js';
import { createDocument3DScene } from '../primitives/document_3d.js';
import { createChart3DScene } from '../primitives/chart_3d.js';
import { createMapFlyoverScene } from '../primitives/map_flyover_3d.js';
import { createBrollHUDScene } from '../primitives/broll_hud.js';
import { createKineticQuoteScene } from '../primitives/kinetic_quote_3d.js';
import { createSplitComparisonScene } from '../primitives/split_comparison_3d.js';
import { createTimelineTrackScene } from '../primitives/timeline_track_3d.js';
import { createNetworkNodesScene } from '../primitives/network_nodes_3d.js';
import { createSpotlightStatScene } from '../primitives/spotlight_stat_3d.js';
import { createPhotoMontageScene } from '../primitives/photo_montage_3d.js';
import { createInfographicBoardScene } from '../primitives/infographic_board_3d.js';
import { createNewspaperBriefScene } from '../primitives/newspaper_brief_3d.js';
import { createSceneDiagramScene } from '../primitives/scene_diagram_3d.js';
import { createARollCutoutHookScene } from '../primitives/aroll_cutout_hook.js';
import { createARollPunchHUDScene } from '../primitives/aroll_punch_hud.js';

export const clamp01 = (v) => Math.max(0, Math.min(1, v));

export const easeOutExpo = (x) => (x >= 1 ? 1 : 1 - Math.pow(2, -10 * clamp01(x)));

export const easeOutBack = (x) => {
  const t = clamp01(x);
  const c1 = 1.70158;
  const c3 = c1 + 1;
  return 1 + c3 * Math.pow(t - 1, 3) + c1 * Math.pow(t - 1, 2);
};

export const easeInOutCubic = (x) => {
  const t = clamp01(x);
  return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
};

const PRIMITIVES = {
  ChapterCard3D: createChapterCardScene,
  DepthParallax3D: createDepthParallaxScene,
  DocumentHighlight3D: createDocument3DScene,
  ChartOrbit3D: createChart3DScene,
  MapFlyover3D: createMapFlyoverScene,
  BrollHUDComposite: createBrollHUDScene,
  KineticQuote3D: createKineticQuoteScene,
  SplitComparison3D: createSplitComparisonScene,
  TimelineTrack3D: createTimelineTrackScene,
  NetworkNodes3D: createNetworkNodesScene,
  SpotlightStat3D: createSpotlightStatScene,
  PhotoMontage3D: createPhotoMontageScene,
  InfographicBoard3D: createInfographicBoardScene,
  NewspaperBrief3D: createNewspaperBriefScene,
  SceneDiagram3D: createSceneDiagramScene,
  ARollCutoutHook: createARollCutoutHookScene,
  ARollPunchHUD: createARollPunchHUDScene,
};

let activeState = null;

window.__INIT_SCENE = async (shot, meta) => {
  const footageLayer = document.getElementById('footage-layer');
  const hudLayer = document.getElementById('hud-layer');
  const svgLayer = document.getElementById('svg-fx-layer');
  const captionLayer = document.getElementById('caption-layer');

  if (activeState?.dispose) {
    activeState.dispose();
  }

  if (footageLayer) footageLayer.innerHTML = '';
  hudLayer.innerHTML = '';
  if (svgLayer) svgLayer.innerHTML = '';
  captionLayer.innerHTML = '';

  const isLight = meta.mode === 'light';
  let dynStyle = document.getElementById('theme-dynamic-style');
  if (!dynStyle) {
    dynStyle = document.createElement('style');
    dynStyle.id = 'theme-dynamic-style';
    document.head.appendChild(dynStyle);
  }
  dynStyle.textContent = isLight
    ? `.ae-glass {
        background: linear-gradient(155deg, rgba(255, 253, 248, 0.94), rgba(245, 240, 228, 0.90)) !important;
        border: 1px solid rgba(24, 24, 27, 0.14) !important;
        box-shadow: 0 24px 60px rgba(15, 23, 42, 0.26), inset 0 1px 0 rgba(255, 255, 255, 0.92) !important;
        color: #18181B !important;
      }`
    : `.ae-glass {
        background: linear-gradient(155deg, rgba(16, 22, 36, 0.88), rgba(8, 11, 18, 0.92)) !important;
        border: 1px solid rgba(255, 255, 255, 0.16) !important;
        box-shadow: 0 28px 72px rgba(0, 0, 0, 0.64), inset 0 1px 0 rgba(255, 255, 255, 0.14) !important;
        color: #F8FAFC !important;
      }`;

  const factory = PRIMITIVES[shot.primitive];
  if (!factory) {
    throw new Error(`Unknown motion graphic scene: ${shot.primitive}`);
  }

  const controller = await factory({
    footageLayer,
    hudLayer,
    svgLayer,
    shot,
    meta,
    helpers: { clamp01, easeOutExpo, easeOutBack, easeInOutCubic },
  });

  activeState = {
    shot,
    meta,
    controller,
    captionLayer,
    dispose: () => {
      controller.dispose?.();
    },
  };

  await window.__SEEK(0);
  return true;
};

function applyCinematicTransition(stageEl, leakEl, shot, localMs, durationMs) {
  const trIn = shot.transition_in || 'cut';
  const trOut = shot.params?.transition_out || 'none';
  const xfadeHandled = Boolean(shot.params?.xfade_handled);
  const accent = shot.accent_color || '#F5A623';
  const remMs = Math.max(0, durationMs - localMs);

  let opacity = 1;
  let transform = 'none';
  let filter = 'none';
  let clipPath = 'none';
  let leakOp = 0;
  let leakBg = 'none';

  // Skip CSS black-void fade/clip masks when FFmpeg xfade blends directly across moving A+B handles
  if (!xfadeHandled && trOut !== 'none' && trOut !== 'cut' && trOut !== 'j_cut' && remMs < 140) {
    const op = clamp01(1 - remMs / 140);
    const e = op * op;
    if (trOut === 'whip_pan') {
      transform = `translateX(${(-e * 68).toFixed(1)}px) scale(${(1 + e * 0.05).toFixed(4)})`;
      filter = `blur(${(e * 5.0).toFixed(1)}px)`;
      leakOp = 0.42 * e;
      leakBg = `linear-gradient(90deg, rgba(0,0,0,0) 20%, ${accent}99 88%, rgba(255,255,255,0.45) 100%)`;
    } else if (trOut === 'zoom_burst') {
      transform = `scale(${(1 + e * 0.16).toFixed(4)})`;
      filter = `blur(${(e * 3.5).toFixed(1)}px) brightness(${(1 + e * 0.22).toFixed(3)})`;
      leakOp = 0.32 * e;
      leakBg = `radial-gradient(circle at center, rgba(255,255,255,0.35) 0%, ${accent}66 55%, rgba(0,0,0,0) 85%)`;
    } else if (trOut === 'slide_up') {
      transform = `translateY(${(-e * 4.5).toFixed(2)}%) scale(${(1 - e * 0.02).toFixed(4)})`;
    } else if (trOut === 'cross_dissolve') {
      opacity = Math.max(0.25, 1 - 0.75 * e);
    }
  }

  // Incoming After Effects velocity snap + optical light leak
  const enterMs = trIn === 'cross_dissolve' ? 320 : (trIn === 'iris_wipe' ? 280 : 220);
  if (trIn !== 'cut' && trIn !== 'j_cut' && localMs < enterMs) {
    const tp = clamp01(localMs / enterMs);
    const e = easeOutExpo(tp);
    const inv = 1 - e;

    if (trIn === 'cross_dissolve') {
      if (!xfadeHandled) opacity = Math.min(opacity, e);
      const sweepX = (tp * 125 - 15).toFixed(1);
      leakOp = Math.max(leakOp, 0.38 * Math.sin(tp * Math.PI));
      leakBg = `radial-gradient(ellipse at ${sweepX}% 36%, ${accent}AA 0%, rgba(234,88,12,0.30) 30%, rgba(0,0,0,0) 70%)`;
    } else if (trIn === 'whip_pan') {
      if (!xfadeHandled) opacity = Math.min(opacity, Math.min(1, tp * 3.2));
      transform = `translateX(${(inv * 56).toFixed(1)}px) scale(${(1 + inv * 0.045).toFixed(4)})`;
      filter = `blur(${(inv * 5.0).toFixed(1)}px)`;
      leakOp = Math.max(leakOp, 0.45 * Math.sin(tp * Math.PI));
      const sx = (110 - tp * 120).toFixed(1);
      leakBg = `radial-gradient(ellipse at ${sx}% 44%, ${accent}CC 0%, rgba(255,255,255,0.28) 26%, rgba(0,0,0,0) 66%)`;
    } else if (trIn === 'zoom_burst') {
      if (!xfadeHandled) opacity = Math.min(opacity, Math.min(1, tp * 3.5));
      transform = `scale(${(1 + inv * 0.20).toFixed(4)})`;
      filter = `blur(${(inv * 3.5).toFixed(1)}px) brightness(${(1 + inv * 0.24).toFixed(3)})`;
      leakOp = Math.max(leakOp, 0.42 * Math.sin(tp * Math.PI));
      leakBg = `radial-gradient(circle at center, rgba(255,255,255,0.38) 0%, ${accent}77 45%, rgba(0,0,0,0) 78%)`;
    } else if (trIn === 'flash_cut') {
      transform = `scale(${(1 + inv * 0.04).toFixed(4)})`;
      leakOp = Math.max(leakOp, 0.80 * Math.pow(1 - tp, 1.8));
      leakBg = `radial-gradient(circle at 50% 42%, rgba(255,255,255,0.92) 0%, ${accent}80 55%, rgba(0,0,0,0) 100%)`;
    } else if (trIn === 'slide_up') {
      if (!xfadeHandled) {
        opacity = Math.min(opacity, Math.min(1, tp * 2.8));
        transform = `translateY(${(inv * 9.5).toFixed(2)}%) scale(${(0.985 + 0.015 * e).toFixed(4)})`;
      }
      leakOp = Math.max(leakOp, 0.30 * Math.sin(tp * Math.PI));
      leakBg = `linear-gradient(0deg, ${accent}66 0%, rgba(0,0,0,0) 42%)`;
    } else if (trIn === 'iris_wipe') {
      if (!xfadeHandled) {
        const rPct = (20 + e * 135).toFixed(1);
        clipPath = `circle(${rPct}% at 50% 45%)`;
      }
      const rPct = (20 + e * 135).toFixed(1);
      leakOp = Math.max(leakOp, 0.40 * Math.sin(tp * Math.PI));
      leakBg = `radial-gradient(circle at 50% 45%, transparent ${Math.max(5, Number(rPct) - 8)}%, ${accent}AA ${rPct}%, transparent ${Number(rPct) + 12}%)`;
    } else if (trIn === 'glitch_split') {
      const decay = Math.exp(-tp * 4.5);
      const jx = (Math.sin(localMs * 0.11) * 14 * decay).toFixed(1);
      const sk = (Math.cos(localMs * 0.09) * 2.0 * decay).toFixed(2);
      transform = `translateX(${jx}px) skewX(${sk}deg) scale(${(1 + decay * 0.03).toFixed(4)})`;
      filter = `saturate(${(1 + decay * 0.50).toFixed(2)}) contrast(${(1 + decay * 0.16).toFixed(2)})`;
      leakOp = Math.max(leakOp, 0.56 * decay);
      leakBg = `linear-gradient(90deg, rgba(239,68,68,0.44) 0%, transparent 28%, transparent 72%, rgba(56,189,248,0.44) 100%)`;
    }
  }

  if (leakEl) {
    leakEl.style.opacity = leakOp.toFixed(3);
    leakEl.style.background = leakBg;
  }
  if (stageEl) {
    stageEl.style.opacity = opacity.toFixed(3);
    stageEl.style.transform = transform;
    stageEl.style.filter = filter;
    stageEl.style.clipPath = clipPath;
  }
}

window.__SEEK = async (localMs) => {
  if (!activeState) return;
  const { shot, meta, controller, captionLayer } = activeState;
  const durationMs = Math.max(1, shot.end_ms - shot.start_ms);
  const progress = clamp01(localMs / durationMs);
  const globalMs = shot.start_ms + localMs;

  if (controller.seek) {
    await controller.seek(progress, localMs, durationMs);
  }
  renderCaptionsHUD(captionLayer, shot, meta, globalMs);

  applyCinematicTransition(
    document.getElementById('stage'),
    document.getElementById('light-leak-layer'),
    shot,
    localMs,
    durationMs
  );
};
