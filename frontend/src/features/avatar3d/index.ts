/**
 * Barrel export for the isolated Modular 3D Avatar Engine (ZE-21.1).
 * Can be cleanly removed by deleting `frontend/src/features/avatar3d/`.
 */
export {
  AVATAR_3D_MODULE_ENABLED,
  AVATAR_3D_PRESETS,
  type Avatar3DMood,
  type Avatar3DPreset,
} from './avatar3dConfig';
export { Avatar3DPreviewStage, type Avatar3DPreviewStageProps } from './Avatar3DPreviewStage';
export { Avatar3DPickerCard, type Avatar3DPickerCardProps } from './Avatar3DPickerCard';
