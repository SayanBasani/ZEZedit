import React, { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { AVATAR_3D_PRESETS, Avatar3DMood } from './avatar3dConfig';

export interface Avatar3DPreviewStageProps {
  presetId: string;
  mood?: Avatar3DMood;
  silentObserver?: boolean;
  isSpeaking?: boolean;
  width?: number;
  height?: number;
  className?: string;
}

function canCreateWebGL(): boolean {
  try {
    const canvas = document.createElement('canvas');
    return Boolean(
      window.WebGLRenderingContext &&
        (canvas.getContext('webgl2') || canvas.getContext('webgl'))
    );
  } catch {
    return false;
  }
}

export const Avatar3DPreviewStage: React.FC<Avatar3DPreviewStageProps> = ({
  presetId,
  mood = 'neutral',
  silentObserver = false,
  isSpeaking = true,
  width = 220,
  height = 220,
  className = '',
}) => {
  const mountRef = useRef<HTMLDivElement | null>(null);
  const [webglReady, setWebglReady] = useState<boolean>(() => canCreateWebGL());
  const preset = AVATAR_3D_PRESETS.find((p) => p.preset_id === presetId) || AVATAR_3D_PRESETS[0];

  useEffect(() => {
    const container = mountRef.current;
    if (!container || !webglReady) return;

    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: false });
    } catch {
      setWebglReady(false);
      return;
    }

    renderer.setSize(width, height);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setClearColor(preset.bgHex, 1);
    container.innerHTML = '';
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(34, width / Math.max(1, height), 0.1, 100);
    camera.position.set(0, 0.35, 3.6);

    // Three-point studio lighting
    scene.add(new THREE.AmbientLight(0xdbe4ff, 0.65));
    const keyLight = new THREE.DirectionalLight(0xfff1dc, 1.35);
    keyLight.position.set(2.5, 3.2, 3.0);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(preset.accentHex, 0.9);
    rimLight.position.set(-2.8, 1.6, -1.8);
    scene.add(rimLight);

    const root = new THREE.Group();
    scene.add(root);

    const skinMat = new THREE.MeshStandardMaterial({ color: preset.skinHex, roughness: 0.58, metalness: 0.04 });
    const hairMat = new THREE.MeshStandardMaterial({ color: preset.hairHex, roughness: 0.62, metalness: 0.08 });
    const jacketMat = new THREE.MeshStandardMaterial({ color: preset.jacketHex, roughness: 0.72, metalness: 0.05 });
    const shirtMat = new THREE.MeshStandardMaterial({ color: 0xebeef4, roughness: 0.65 });
    const accentMat = new THREE.MeshStandardMaterial({ color: preset.accentHex, emissive: preset.accentHex, emissiveIntensity: 0.25, roughness: 0.35 });

    // Glowing halo ring backdrop
    const halo = new THREE.Mesh(new THREE.TorusGeometry(0.95, 0.025, 16, 64), accentMat);
    halo.position.set(0, 0.42, -0.55);
    root.add(halo);

    // Smooth rounded shoulders + torso + collar
    const torso = new THREE.Mesh(new THREE.CylinderGeometry(0.46, 0.58, 1.05, 24), jacketMat);
    torso.position.set(0, -0.45, 0);
    root.add(torso);

    const shoulders = new THREE.Mesh(new THREE.SphereGeometry(0.48, 24, 16), jacketMat);
    shoulders.position.set(0, -0.02, 0);
    shoulders.scale.set(1.06, 0.34, 0.62);
    root.add(shoulders);

    const collar = new THREE.Mesh(new THREE.ConeGeometry(0.18, 0.34, 16), shirtMat);
    collar.rotation.x = Math.PI;
    collar.position.set(0, 0.02, 0.24);
    root.add(collar);

    // Articulated left & right arms + hands
    const buildArm = (side: -1 | 1) => {
      const shoulder = new THREE.Group();
      shoulder.position.set(side * 0.52, -0.04, 0.05);
      const upper = new THREE.Mesh(new THREE.CapsuleGeometry(0.11, 0.36, 8, 12), jacketMat);
      upper.position.set(0, -0.24, 0.05);
      shoulder.add(upper);

      const elbow = new THREE.Group();
      elbow.position.set(0, -0.44, 0.08);
      const fore = new THREE.Mesh(new THREE.CapsuleGeometry(0.095, 0.30, 8, 12), jacketMat);
      fore.position.set(0, -0.18, 0.14);
      fore.rotation.x = -0.65;
      elbow.add(fore);

      const hand = new THREE.Mesh(new THREE.SphereGeometry(0.105, 14, 14), skinMat);
      hand.position.set(0, -0.32, 0.30);
      elbow.add(hand);

      shoulder.add(elbow);
      root.add(shoulder);
      return { shoulder, elbow };
    };
    const leftArm = buildArm(-1);
    const rightArm = buildArm(1);

    // Neck & Head pivot
    const neck = new THREE.Mesh(new THREE.CylinderGeometry(0.13, 0.16, 0.28, 16), skinMat);
    neck.position.set(0, 0.15, 0);
    root.add(neck);

    const headGroup = new THREE.Group();
    headGroup.position.set(0, 0.48, 0);
    root.add(headGroup);

    const head = new THREE.Mesh(new THREE.SphereGeometry(0.42, 32, 32), skinMat);
    head.scale.set(0.92, 1.08, 0.94);
    headGroup.add(head);

    // Hair cap positioned above the forehead/eyebrows + back volume for female presets
    const hairCrown = new THREE.Mesh(
      new THREE.SphereGeometry(0.435, 28, 20, 0, Math.PI * 2, 0, Math.PI * 0.42),
      hairMat
    );
    hairCrown.position.set(0, 0.11, -0.05);
    hairCrown.rotation.x = -0.28;
    hairCrown.scale.set(0.95, 1.05, 0.99);
    headGroup.add(hairCrown);
    if (preset.gender === 'female') {
      const hairBack = new THREE.Mesh(new THREE.CapsuleGeometry(0.35, 0.34, 12, 18), hairMat);
      hairBack.position.set(0, -0.08, -0.20);
      headGroup.add(hairBack);
    }

    // Eyes with blinking lids
    const whiteMat = new THREE.MeshBasicMaterial({ color: 0xf4f6fb });
    const pupilMat = new THREE.MeshBasicMaterial({ color: preset.gender === 'female' ? 0x3b6e52 : 0x2c4b75 });
    const makeEye = (side: -1 | 1) => {
      const g = new THREE.Group();
      g.position.set(side * 0.145, 0.08, 0.355);
      const ball = new THREE.Mesh(new THREE.SphereGeometry(0.052, 16, 16), whiteMat);
      const iris = new THREE.Mesh(new THREE.SphereGeometry(0.030, 12, 12), pupilMat);
      iris.position.set(0, 0, 0.032);
      g.add(ball, iris);
      headGroup.add(g);
      return g;
    };
    const leftEye = makeEye(-1);
    const rightEye = makeEye(1);

    // Eyebrows
    const makeBrow = (side: -1 | 1) => {
      const b = new THREE.Mesh(new THREE.BoxGeometry(0.11, 0.022, 0.025), hairMat);
      b.position.set(side * 0.145, 0.175, 0.37);
      headGroup.add(b);
      return b;
    };
    const leftBrow = makeBrow(-1);
    const rightBrow = makeBrow(1);

    // Nose
    const nose = new THREE.Mesh(new THREE.ConeGeometry(0.042, 0.12, 12), skinMat);
    nose.position.set(0, -0.01, 0.39);
    nose.rotation.x = Math.PI * 0.42;
    headGroup.add(nose);

    // Viseme mouth mesh
    const mouthMat = new THREE.MeshStandardMaterial({ color: preset.gender === 'female' ? 0xb55a6e : 0x8a4c52, roughness: 0.45 });
    const mouth = new THREE.Mesh(new THREE.SphereGeometry(0.095, 16, 12), mouthMat);
    mouth.position.set(0, -0.155, 0.355);
    mouth.scale.set(1.15, 0.25, 0.45);
    headGroup.add(mouth);

    let raf = 0;
    const start = performance.now();

    const animate = (now: number) => {
      raf = requestAnimationFrame(animate);
      const t = (now - start) * 0.001;

      // Idle breathing & natural head tilt
      root.position.y = Math.sin(t * 1.8) * 0.035;
      headGroup.rotation.y = Math.sin(t * 0.95) * 0.10;
      headGroup.rotation.x = Math.sin(t * 1.45) * 0.045 + (mood === 'excited' ? -0.04 : 0);
      headGroup.rotation.z = Math.sin(t * 0.7) * 0.035;

      // Natural periodic blinking
      const phase = (t + 0.6) % 3.5;
      const eyeScaleY = phase < 0.15 ? Math.max(0.12, Math.abs(phase - 0.075) / 0.075) : 1.0;
      leftEye.scale.y = eyeScaleY;
      rightEye.scale.y = eyeScaleY;

      // Eyebrow mood expression
      const browBase = mood === 'excited' ? 0.205 : mood === 'serious' ? 0.158 : mood === 'smile' ? 0.188 : 0.175;
      const browTilt = mood === 'serious' ? 0.16 : mood === 'smile' ? -0.06 : 0;
      leftBrow.position.y = browBase + Math.sin(t * 2.5) * 0.008;
      rightBrow.position.y = browBase + Math.sin(t * 2.5) * 0.008;
      leftBrow.rotation.z = -browTilt;
      rightBrow.rotation.z = browTilt;

      // Lip-sync vs Silent Observer mode
      if (silentObserver || !isSpeaking) {
        mouth.scale.set(mood === 'smile' || mood === 'excited' ? 1.32 : 1.05, 0.20, 0.45);
        mouth.position.y = -0.155 + (mood === 'smile' || mood === 'excited' ? 0.015 : 0);
      } else {
        const speakAmp = 0.24 + Math.abs(Math.sin(t * 9.0) * Math.cos(t * 3.7)) * 0.68;
        mouth.scale.set(0.95 + Math.sin(t * 6.0) * 0.22, speakAmp, 0.45);
        mouth.position.y = -0.16;
      }

      // Expressive hand gestures (subtle reaction in silent_observer mode)
      const gScale = silentObserver ? 0.35 : mood === 'excited' ? 1.0 : mood === 'serious' ? 0.38 : 0.68;
      leftArm.shoulder.rotation.x = -0.18 - Math.max(0, Math.sin(t * 2.1)) * 0.45 * gScale;
      leftArm.shoulder.rotation.z = -0.10 - Math.max(0, Math.sin(t * 1.4)) * 0.12 * gScale;
      rightArm.shoulder.rotation.x = -0.22 - Math.max(0, Math.cos(t * 1.9)) * 0.52 * gScale;
      rightArm.shoulder.rotation.z = 0.10 + Math.max(0, Math.cos(t * 1.3)) * 0.14 * gScale;
      leftArm.elbow.rotation.z = Math.sin(t * 2.8) * 0.18 * gScale;
      rightArm.elbow.rotation.z = -Math.sin(t * 2.4) * 0.22 * gScale;

      halo.rotation.z = t * 0.15;
      renderer.render(scene, camera);
    };

    raf = requestAnimationFrame(animate);

    return () => {
      cancelAnimationFrame(raf);
      renderer.dispose();
      container.innerHTML = '';
    };
  }, [preset, mood, silentObserver, isSpeaking, width, height, webglReady]);

  if (!webglReady) {
    return (
      <div
        data-testid="avatar-3d-fallback"
        className={`rounded-xl border border-border bg-canvas flex flex-col items-center justify-center text-center p-3 text-[11px] text-text-secondary ${className}`}
        style={{ width, height }}
      >
        <span className="font-semibold text-text-primary">{preset.name}</span>
        <span className="text-[10px] text-text-muted mt-1">
          3D Preview unavailable (WebGL off); server CPU 3D MP4 render still ready.
        </span>
      </div>
    );
  }

  return (
    <div
      ref={mountRef}
      data-testid="avatar-3d-preview-stage"
      aria-label={`Live 3D avatar preview for ${preset.name}`}
      className={`rounded-xl overflow-hidden border border-indigo-500/40 shadow-lg shrink-0 ${className}`}
      style={{ width, height }}
    />
  );
};
