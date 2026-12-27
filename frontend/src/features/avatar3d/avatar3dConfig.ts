/**
 * Isolated Modular 3D Avatar Configuration (ZE-21.1).
 * Deleting `frontend/src/features/avatar3d/` removes the 3D UI without affecting core features.
 */

export const AVATAR_3D_MODULE_ENABLED = true;

export type Avatar3DMood = 'neutral' | 'smile' | 'serious' | 'excited';

export interface Avatar3DPreset {
  preset_id: 'neo_3d' | 'aria_3d' | 'zen_3d';
  name: string;
  role: string;
  gender: 'male' | 'female';
  default_kokoro_voice: string;
  skinHex: number;
  hairHex: number;
  jacketHex: number;
  accentHex: number;
  bgHex: number;
}

export const AVATAR_3D_PRESETS: Avatar3DPreset[] = [
  {
    preset_id: 'neo_3d',
    name: 'Neo 3D',
    role: '3D Studio Host',
    gender: 'male',
    default_kokoro_voice: 'am_michael',
    skinHex: 0xe4c6b0,
    hairHex: 0x222026,
    jacketHex: 0x2a4a84,
    accentHex: 0x6366f1,
    bgHex: 0x161822,
  },
  {
    preset_id: 'aria_3d',
    name: 'Aria 3D',
    role: '3D Creator Host',
    gender: 'female',
    default_kokoro_voice: 'af_heart',
    skinHex: 0xeaceba,
    hairHex: 0x3a1e2a,
    jacketHex: 0x8e3e94,
    accentHex: 0x34d399,
    bgHex: 0x1c1424,
  },
  {
    preset_id: 'zen_3d',
    name: 'Zen 3D',
    role: '3D Stylized Host',
    gender: 'female',
    default_kokoro_voice: 'af_nova',
    skinHex: 0xecd6c4,
    hairHex: 0x4e7aa8,
    jacketHex: 0x4c5872,
    accentHex: 0x22d3ee,
    bgHex: 0x121824,
  },
];
