# ZEZEdit 2.0 — Hardware-Adaptive Execution Architecture

**Phase:** 13 (Architecture Rebaseline)  
**Baseline:** `feat/bulk-media-social-publishing` @ `918311a8359ab6388fdf6b3bda3528055468aaa4`

---

## 1. Purpose

ZEZEdit must run reliably on **any** supported Windows/desktop hardware without shipping separate builds:
- Low-resource CPU-only laptops (e.g., Intel Core i3-1220P, 12 logical cores, 19.7 GB RAM, Intel UHD, no CUDA).
- Mid-range laptops with integrated graphics (Intel Iris Xe / AMD Radeon iGPU, DirectML/OpenVINO capable).
- Higher-performance laptops with discrete GPUs (NVIDIA RTX 3060/4060 6–8 GB VRAM).
- Desktop workstations (16–24+ GB VRAM, 32–64 GB RAM, 16+ CPU cores).
- Future execution backends (ONNX Runtime, OpenVINO, Vulkan/DirectML, Remote GPU).

---

## 2. Unified Capability Detection Layer

A single `HardwareCapabilityService` (consolidating `hardware_acceleration.py`, `setup_service.py`, and `stylizer/hardware.py`) collects a structured `CapabilitySnapshot`:

| Domain | Detected Attributes | Verification Method |
| :--- | :--- | :--- |
| **OS & Arch** | OS name, build, 64-bit x86_64/arm64 | `platform` / CIM `Win32_OperatingSystem` |
| **CPU** | Model, physical/logical cores, AVX2/AVX-512 support | `psutil`, `platform`, CPUID/sysinfo |
| **Memory** | Total RAM, currently available RAM, swap headroom | `psutil.virtual_memory()` |
| **GPU** | Vendor (Intel/AMD/NVIDIA), model, dedicated VRAM, driver version | CIM `Win32_VideoController` + `nvidia-smi` (never classify Intel UHD as CUDA) |
| **Inference Providers** | Verified usability of `cpu`, `onnxruntime` (CPU/DirectML/CUDA), `openvino`, `pytorch_cuda`, `remote_gpu` | Isolated probe inside target `envs/*` (must pass 1-tensor/1-frame smoke test, not just import) |
| **Media Binaries** | `ffmpeg` & `ffprobe` paths, versions, verified encoders (`libx264`, `h264_qsv`, `h264_nvenc`, `h264_amf`) | `probe_media_binary` + 1-frame synthetic probe |
| **Runtimes** | Python versions (`backend/.venv` + `envs/*`), Node.js/npm versions | Subprocess `--version` checks |
| **Storage** | Free disk space on `storage_root`, model cache size, temp cache usage | `shutil.disk_usage`, bucket scan |
| **External Services** | Ollama reachability & loaded models; configured social OAuth credentials | `httpx` health probe + settings check |

---

## 3. Adaptive Resource Profiles

Users select (or auto-detect) one of four execution profiles. Changing profiles adjusts concurrency, resolution caps, and engine selection **without** changing features or UI structure:

| Profile | Target Hardware | Max Concurrent Heavy Jobs | Stylizer / Video Defaults | Memory Guardrail |
| :--- | :--- | :---: | :--- | :--- |
| **Lite** | CPU-only laptops, `<16 GB` RAM or no dGPU | `1` (strictly sequential) | Max 480p–720p preview/export, CPU/QSV FFmpeg, lightweight OpenCV/ONNX CPU engines, chunk size `16–24` frames | Pause/reject if free RAM `< 2.5 GB` |
| **Balanced** | Mid-range laptops with iGPU (Iris Xe/QSV) or 6 GB dGPU, `16–24 GB` RAM | `1` AI + `1` FFmpeg | Up to 720p–1080p, QSV/NVENC encoding, OpenVINO/ONNX/1.3B quantized engines | Pause/reject if free RAM `< 3.0 GB` |
| **Performance** | Desktops / workstations with `>=12 GB` VRAM, `>=32 GB` RAM | `2` (or user-capped) | Full 1080p+, NVENC/QSV, GPU DiT (`Wan2.1-VACE-1.3B`/`14B`), larger frame batches | Reserve `15%` VRAM & `4 GB` system RAM |
| **Custom** | Power users | User-defined (`1–4`) | User-defined resolution cap, thread count, provider priority, temp cache limit | Enforces hard OOM safety floor |

---

## 4. Capability-Based Execution Decision

Every compute-intensive feature resolves its execution plan via:

`Requested Feature → Required Capabilities → Available Capabilities → Compatible Engine → Resource Limits → Execution`

### Decision Rules:
1. **Verify Before Selecting:** A GPU detected in Windows Device Manager is **not** marked usable until its runtime provider (`h264_nvenc`, `CUDA`, `OpenVINO`, `DirectML`) passes a lightweight probe.
2. **Genuine Fallback with Disclosure:**
   - Example: User requests *Watercolor* style on a CPU-only laptop (`Lite`). `pytorch_cuda` is unavailable → router selects verified `cpu_artistic_filter` (OpenCV stylization) or `onnxruntime_cpu` → UI clearly displays `"Running on CPU (Lite profile) — GPU AI engine unavailable"`.
   - Example: User requests *Wan2.1-VACE-1.3B* photorealistic AI V2V on a CPU-only laptop without Remote GPU configured → no valid CPU fallback exists for full DiT diffusion → router returns `blocked` with hardware requirement (`CUDA >= 12 GB VRAM`) and offers **Configure Remote GPU** or **Switch to CPU-compatible filter style**.
3. **Zero Silent Degradation:** Never claim GPU acceleration when falling back to CPU, and never substitute a basic color tint while claiming it is generative AI.

---

## 5. Execution Backend Compatibility Matrix

| Backend Adapter | Hardware Target | Current Status in Repo | Target Role (Phases 14–17) |
| :--- | :--- | :--- | :--- |
| `ffmpeg_cpu` (`libx264`/`libx265`) | Any CPU | **Implemented & Verified** | Universal audio/video decode, EBU R128, mux, export |
| `ffmpeg_qsv` (`h264_qsv`/`hevc_qsv`) | Intel iGPU (QSV) | **Implemented & Verified** | Fast hardware video encode on Intel laptops |
| `ffmpeg_nvenc` / `ffmpeg_amf` | NVIDIA / AMD dGPU | **Cataloged & Probed** | Fast hardware video encode on dGPU desktops |
| `cpu_opencv` | Any CPU | **Partial (`cv2 5.0.0` installed)** | MVP lightweight artistic filters (`Pencil sketch`, `Watercolor`, `Cartoon`, `Vintage`, `B&W ink`, `Pop art`) |
| `onnxruntime` (CPU / DirectML / CUDA) | CPU, Intel/AMD iGPU, NVIDIA | **Installed (`1.31.1` in `backend/.venv`), Probed in P15** | Fast quantized anime/style-transfer ONNX models in isolated/core env |
| `openvino` | Intel CPU / Intel iGPU | **Planned (P14/P17)** | Accelerated inference on Intel Core + UHD/Iris laptops |
| `pytorch_cuda` (`envs/stylizer-wan`, `envs/voice-studio`) | NVIDIA CUDA (`>=8–12 GB` VRAM) | **Scaffolded (P7/P8), Blocked on CPU host** | `Wan2.1-VACE-1.3B`, `Fun-1.3B-Control`, `Demucs`, `pyannote`, `Seed-VC`/`RVC` |
| `remote_gpu` | Any client + user-owned/consented server | **Scaffolded (P7)** | Explicit opt-in TLS offload for heavy 14B/V2V jobs |
| `cpu_opencv_filter` | Any CPU host (`cv2` + `ffmpeg`) | **Verified (P17)** | 10 deterministic OpenCV artistic filters with hardware-adaptive resolution cap (`<= 720p`) and streaming FFmpeg pipe |
| `h264_qsv` (media encode) | Intel Core i3-1220P + Intel UHD | **Verified (P18)** | Real 1s 320x240 FFmpeg encode smoke test passed (`rc=0`); media encoding only (not AI inference) |
