/**
 * Cinematic Post-Processing pipeline for CineForge (subtle bloom + tone output with alpha safety).
 */
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';

export function createPostComposer(renderer, scene, camera, { width, height, isLight, hasTransparentBg }) {
  // Keep light editorial themes or alpha photo-backdrop scenes razor sharp on direct pass
  // and enable subtle high-threshold bloom on full dark WebGL stages (charts, networks, monoliths).
  if (isLight || hasTransparentBg) {
    return {
      render() {
        renderer.render(scene, camera);
      },
      dispose() {},
    };
  }

  try {
    const rt = new THREE.WebGLRenderTarget(width, height, {
      type: THREE.HalfFloatType,
      format: THREE.RGBAFormat,
      samples: 4,
    });
    const composer = new EffectComposer(renderer, rt);
    const renderPass = new RenderPass(scene, camera);
    const bloomPass = new UnrealBloomPass(new THREE.Vector2(width, height), 0.24, 0.45, 0.86);
    const outputPass = new OutputPass();

    composer.addPass(renderPass);
    composer.addPass(bloomPass);
    composer.addPass(outputPass);

    return {
      render() {
        composer.render();
      },
      dispose() {
        bloomPass.dispose();
        outputPass.dispose();
        composer.dispose();
        rt.dispose();
      },
    };
  } catch {
    return {
      render() {
        renderer.render(scene, camera);
      },
      dispose() {},
    };
  }
}
