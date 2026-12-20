"""Voice Studio provider adapters & documented open-source audio model gates."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, List, Optional

from app.core.config import PROJECT_ROOT, Settings
from app.services.hardware_capabilities import HostHardwareSummary
from app.voice_studio.schemas import VoiceProviderCapability, VoiceProviderInfo

ProgressFn = Callable[[float, str], None]
CancelFn = Callable[[], bool]


@dataclass
class VoiceExecutionContext:
    job_id: str
    project_id: str
    source_path: Path
    extracted_wav_path: Path
    voice_stem_path: Path
    background_stem_path: Path
    converted_voice_path: Path
    mixed_audio_path: Path
    temp_dir: Path
    mode: str
    selected_speaker_label: str
    voice_profile_id: Optional[str]
    audio_metadata: Dict[str, object] = field(default_factory=dict)


class VoiceProviderAdapter(ABC):
    provider_id: str
    model_id: str
    model_version: str = "1.0"
    display_name: str
    capability: VoiceProviderCapability
    description: str
    license_name: str
    required_env: str = "voice-studio"
    required_python: str = ">=3.10,<3.13"
    requires_cuda: bool = False
    min_vram_gb: Optional[float] = None
    estimated_weights_gb: Optional[float] = None
    expected_weight_files: List[str] = []
    experimental: bool = False

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def _weights_dir(self) -> Path:
        return self.settings.storage_root / "models" / "voice_studio" / self.provider_id

    def _weights_present(self) -> bool:
        wdir = self._weights_dir()
        if not wdir.exists():
            return False
        return all((wdir / f).exists() for f in self.expected_weight_files)

    def _env_present(self) -> bool:
        win_py = PROJECT_ROOT / "envs" / self.required_env / "Scripts" / "python.exe"
        nix_py = PROJECT_ROOT / "envs" / self.required_env / "bin" / "python"
        return win_py.exists() or nix_py.exists()

    def detect_capability(self, hw: HostHardwareSummary) -> VoiceProviderInfo:
        env_ok = self._env_present()
        weights_ok = self._weights_present()
        vram_req = self.min_vram_gb or 4.0
        hw_ok = (
            bool(hw.nvidia_gpu_available and hw.cuda_available and (hw.gpu_vram_gb is None or hw.gpu_vram_gb >= vram_req))
            if self.requires_cuda
            else True
        )

        if not hw_ok:
            status = "unsupported_hardware"
            reason = (
                f"Requires NVIDIA CUDA GPU with >= {vram_req:.1f} GB VRAM. "
                f"Host has {hw.gpu_name or 'Intel UHD / CPU-only'} (CUDA unavailable)."
            )
        elif not env_ok:
            status = "missing_dependencies"
            reason = (
                f"Isolated Python {self.required_python} environment 'envs/{self.required_env}' is not installed. "
                "Provision via Setup Manager (never in core Python 3.14)."
            )
        elif not weights_ok:
            status = "missing_weights"
            reason = (
                f"Model weights (~{self.estimated_weights_gb} GB, {self.license_name}) are not downloaded. "
                "Explicit user approval required."
            )
        else:
            status = "available_verified"
            reason = "Hardware, isolated environment, and model weights verified."

        return VoiceProviderInfo(
            provider_id=self.provider_id,
            model_id=self.model_id,
            display_name=self.display_name,
            capability=self.capability,
            description=self.description,
            license_name=self.license_name,
            required_env=self.required_env,
            required_python=self.required_python,
            min_vram_gb=self.min_vram_gb,
            estimated_weights_gb=self.estimated_weights_gb,
            expected_weight_files=list(self.expected_weight_files),
            weights_installed=weights_ok,
            env_ready=env_ok,
            hardware_compatible=hw_ok,
            availability_status=status,
            availability_reason=reason,
            experimental=self.experimental,
        )

    @abstractmethod
    def process(
        self, ctx: VoiceExecutionContext, progress_cb: ProgressFn, cancel_check: CancelFn
    ) -> Path:
        """Execute provider step and return output audio path."""

    def cancel(self, job_id: str) -> None:
        return None

    def cleanup(self, temp_dir: Path) -> None:
        return None


class DemucsSeparationAdapter(VoiceProviderAdapter):
    provider_id = "demucs_htdemucs"
    model_id = "facebookresearch/demucs (htdemucs)"
    display_name = "Demucs Stem Separation"
    capability = "separation"
    description = "Separates vocals/speech from music, drums, and background ambience."
    license_name = "MIT"
    requires_cuda = False
    min_vram_gb = 4.0
    estimated_weights_gb = 0.3
    expected_weight_files = ["htdemucs.th"]

    def process(self, ctx: VoiceExecutionContext, progress_cb: ProgressFn, cancel_check: CancelFn) -> Path:
        raise RuntimeError("Demucs isolated environment/weights are not installed.")


class PyannoteDiarizationAdapter(VoiceProviderAdapter):
    provider_id = "pyannote_diarization"
    model_id = "pyannote/speaker-diarization-3.1"
    display_name = "pyannote.audio Diarization & VAD"
    capability = "diarization"
    description = "Detects speech segments and distinguishes speakers (requires HuggingFace token)."
    license_name = "MIT"
    requires_cuda = False
    min_vram_gb = 4.0
    estimated_weights_gb = 0.5
    expected_weight_files = ["diarization_config.yaml"]

    def process(self, ctx: VoiceExecutionContext, progress_cb: ProgressFn, cancel_check: CancelFn) -> Path:
        raise RuntimeError("pyannote.audio isolated environment/weights are not installed.")


class RvcConversionAdapter(VoiceProviderAdapter):
    provider_id = "rvc_v2"
    model_id = "RVC-Project/RVC-v2"
    display_name = "RVC v2 Voice Conversion"
    capability = "voice_conversion"
    description = "Authorized speech-to-speech voice conversion preserving spoken words and timing."
    license_name = "MIT"
    requires_cuda = True
    min_vram_gb = 4.0
    estimated_weights_gb = 1.5
    expected_weight_files = ["hubert_base.pt", "rmvpe.pt"]


    def process(self, ctx: VoiceExecutionContext, progress_cb: ProgressFn, cancel_check: CancelFn) -> Path:
        raise RuntimeError("RVC v2 requires NVIDIA CUDA GPU, isolated environment, and weights.")


class SeedVcConversionAdapter(VoiceProviderAdapter):
    provider_id = "seed_vc"
    model_id = "Plachtaa/seed-vc"
    display_name = "Seed-VC Zero-Shot Voice Conversion"
    capability = "voice_conversion"
    description = "Zero-shot voice conversion (GPL-3.0 copyleft; requires authorized reference profile)."
    license_name = "GPL-3.0"
    requires_cuda = True
    min_vram_gb = 4.0
    estimated_weights_gb = 2.0
    expected_weight_files = ["seed_vc_dit.pth", "bigvgan.pth"]
    experimental = True

    def process(self, ctx: VoiceExecutionContext, progress_cb: ProgressFn, cancel_check: CancelFn) -> Path:
        raise RuntimeError("Seed-VC requires NVIDIA CUDA GPU, isolated environment, and weights.")


def build_default_voice_providers(settings: Settings) -> Dict[str, VoiceProviderAdapter]:
    providers: List[VoiceProviderAdapter] = [
        RvcConversionAdapter(settings),
        SeedVcConversionAdapter(settings),
        DemucsSeparationAdapter(settings),
        PyannoteDiarizationAdapter(settings),
    ]
    return {p.provider_id: p for p in providers}
