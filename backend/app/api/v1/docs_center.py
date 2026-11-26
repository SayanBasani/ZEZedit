"""In-app documentation and knowledge center endpoints."""

from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query

from app.schemas.core import (
    DocArticleDetailResponse,
    DocArticleDTO,
    DocCategoryDTO,
)

router = APIRouter(prefix="/docs", tags=["docs"])

DOC_CATEGORIES = [
    DocCategoryDTO(
        id="getting-started",
        name="Getting Started",
        description="Core architecture, CPU-first philosophy, and basic workflows.",
        article_count=4,
    ),
    DocCategoryDTO(
        id="workflow",
        name="Core Editing Workflow",
        description="The continuous pipeline from long video to exported shorts.",
        article_count=3,
    ),
    DocCategoryDTO(
        id="analysis-highlights",
        name="Analysis & Highlight Discovery",
        description="Understanding Whisper transcription, scene cuts, and 9-factor scoring.",
        article_count=3,
    ),
    DocCategoryDTO(
        id="reframing-export",
        name="Smart Reframing & Export",
        description="Aspect ratios (9:16, 1:1), OpenCV subject tracking, and FFmpeg encoding.",
        article_count=2,
    ),
    DocCategoryDTO(
        id="system-operations",
        name="System & Operations",
        description="Working queue, hardware resource monitoring, and AI providers.",
        article_count=4,
    ),
    DocCategoryDTO(
        id="social-publishing",
        name="Social Media Publishing",
        description="Official setup guides, developer credentials, and multi-destination publishing operations.",
        article_count=4,
    ),
]

DOC_ARTICLES = [
    DocArticleDTO(
        id="architecture-overview",
        title="ZezEdit Architecture & CPU-First Execution",
        category="getting-started",
        summary="Why ZezEdit runs locally on Intel Core i3-1220P CPU baseline without requiring cloud GPUs.",
        tags=["architecture", "cpu-first", "sqlite", "offline"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="quickstart-guide",
        title="Quickstart: First Video to Exported Short",
        category="getting-started",
        summary="Step-by-step walkthrough of importing, analyzing, selecting highlights, and exporting.",
        tags=["quickstart", "walkthrough", "tutorial"],
        reading_time_minutes=4,
    ),
    DocArticleDTO(
        id="next-video-workflow",
        title="Next Video Workflow & Project Isolation",
        category="workflow",
        summary="How to switch seamlessly between source videos without losing candidate reviews or timeline edits.",
        tags=["workflow", "next-video", "persistence", "projects"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="timeline-editing-basics",
        title="Multi-Track Timeline & Clip Trimming",
        category="workflow",
        summary="Manipulating video and audio tracks, splitting clips, and precision boundary snapping.",
        tags=["timeline", "trimming", "tracks", "nle"],
        reading_time_minutes=4,
    ),
    DocArticleDTO(
        id="post-import-decisions",
        title="Source Media Ingestion & Validation",
        category="workflow",
        summary="Local import, external referencing vs managed storage, FFprobe metadata extraction, and proxy generation.",
        tags=["import", "media", "ffprobe", "storage"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="multistage-analysis",
        title="Multi-Stage Video Analysis Pipeline",
        category="analysis-highlights",
        summary="Detailed breakdown of the 6 stages: Audio extraction, Whisper ASR, dialogue turns, scene detection, visual sampling, and vision.",
        tags=["analysis", "whisper", "scene-detection", "transcription"],
        reading_time_minutes=5,
    ),
    DocArticleDTO(
        id="highlight-scoring-engine",
        title="Explainable 9-Factor Highlight Scoring",
        category="analysis-highlights",
        summary="How candidate shorts are scored across semantic interest, narrative completeness, audio energy, and visual action.",
        tags=["highlights", "scoring", "candidates", "explainability"],
        reading_time_minutes=4,
    ),
    DocArticleDTO(
        id="transcript-corrections",
        title="Non-Destructive Transcript Corrections",
        category="analysis-highlights",
        summary="Editing speech recognition words without overwriting original Whisper transcripts.",
        tags=["transcript", "corrections", "captions"],
        reading_time_minutes=2,
    ),
    DocArticleDTO(
        id="smart-reframing-engine",
        title="Smart Reframing & Subject Tracking",
        category="reframing-export",
        summary="Converting 16:9 landscape to vertical 9:16 using OpenCV face & subject detection with smoothing.",
        tags=["reframing", "opencv", "9:16", "tracking", "keyframes"],
        reading_time_minutes=4,
    ),
    DocArticleDTO(
        id="rendering-export-pipeline",
        title="FFmpeg Export Pipeline & Presets",
        category="reframing-export",
        summary="Hardware-efficient H.264 rendering, burn-in captions, audio normalization, and container verification.",
        tags=["export", "ffmpeg", "rendering", "presets"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="working-queue-guide",
        title="Working Queue & Job Orchestration",
        category="system-operations",
        summary="Monitoring background jobs, canceling tasks, retrying failures, and crash recovery.",
        tags=["queue", "jobs", "background", "recovery"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="resource-inspector-guide",
        title="CPU & Memory Resource Inspector",
        category="system-operations",
        summary="Using the hover resource indicator to monitor real-time CPU, RAM, and background concurrency.",
        tags=["system", "resources", "psutil", "monitoring"],
        reading_time_minutes=2,
    ),
    DocArticleDTO(
        id="ai-providers-configuration",
        title="Configuring Ollama & Faster-Whisper",
        category="system-operations",
        summary="Setting up local Ollama instances, downloading Qwen models, and testing offline fallbacks.",
        tags=["ollama", "whisper", "ai-providers", "models"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="troubleshooting-guide",
        title="Troubleshooting: FFmpeg, Out of Memory & AI Providers",
        category="system-operations",
        summary="Solutions for missing binaries, high CPU usage, Ollama connectivity issues, and worker recovery.",
        tags=["troubleshooting", "errors", "ffmpeg", "memory", "recovery"],
        reading_time_minutes=4,
    ),
    DocArticleDTO(
        id="keyboard-shortcuts",
        title="Keyboard Shortcuts & Studio Navigation",
        category="getting-started",
        summary="Boost editing productivity with playhead shortcuts, split cuts, zoom, and tab navigation.",
        tags=["shortcuts", "hotkeys", "navigation", "editing"],
        reading_time_minutes=2,
    ),
    DocArticleDTO(
        id="storage-directories",
        title="Storage Layout, File Boundaries & Retention",
        category="getting-started",
        summary="Detailed map of the 12 storage buckets, non-destructive media policy, and cleanup procedures.",
        tags=["storage", "directories", "retention", "cleanup", "boundaries"],
        reading_time_minutes=3,
    ),
    DocArticleDTO(
        id="social-publishing-complete-guide",
        title="Social Media Publishing — Complete Architecture & Operations",
        category="social-publishing",
        summary="Comprehensive guide to ZEZEdit social publishing: local encryption, developer apps, multi-destination workflows, and error handling.",
        tags=["social", "publishing", "oauth", "security", "credentials", "architecture"],
        reading_time_minutes=6,
    ),
    DocArticleDTO(
        id="youtube-shorts-guide",
        title="YouTube Shorts: Complete Platform Setup & Channel Connection",
        category="social-publishing",
        summary="Step-by-step instructions for Google Cloud Console, OAuth consent, YouTube Data API v3, and channel authorization.",
        tags=["youtube", "shorts", "google-cloud", "oauth", "api", "publishing"],
        reading_time_minutes=7,
    ),
    DocArticleDTO(
        id="instagram-reels-guide",
        title="Instagram Reels: Professional Account & API Setup Guide",
        category="social-publishing",
        summary="Step-by-step setup for Meta Developer Apps, Instagram Professional accounts, Page linking, and signed media delivery.",
        tags=["instagram", "reels", "meta", "facebook-login", "graph-api", "publishing"],
        reading_time_minutes=7,
    ),
    DocArticleDTO(
        id="facebook-reels-guide",
        title="Facebook Reels: Page Publishing & Meta Graph API Guide",
        category="social-publishing",
        summary="Complete configuration manual for Facebook Pages, Meta Developer Apps, Reels API permissions, and video publishing.",
        tags=["facebook", "reels", "pages", "meta", "graph-api", "publishing"],
        reading_time_minutes=6,
    ),
]

DOC_CONTENT = {
    "architecture-overview": """# ZezEdit Architecture & CPU-First Execution

ZezEdit is designed as a **local-first AI video editor and short-video generation studio**.

### Core Tenets

1. **CPU-First Execution:** The baseline environment is an **Intel Core i3-1220P CPU** with 16GB RAM. All pipelines—FFmpeg extraction, Faster-Whisper transcription (int8 quantized), PyAV scene detection, OpenCV Haar tracking, and rendering—are optimized to operate purely on CPU cores without requiring expensive cloud GPUs or dedicated CUDA hardware.
2. **Deterministic Offline Fallbacks:** If external LLMs or Ollama services are not installed or offline, ZezEdit gracefully falls back to deterministic heuristic engines for scene scoring, framing, and narrative clustering. Work is never blocked.
3. **Persistent SQLite State:** All project states, media assets, transcript corrections, candidate clips, timelines, and background job states are transactionally recorded in SQLite with Write-Ahead Logging (`WAL`) enabled.
4. **Non-Destructive Workflows:** Original user media files are never overwritten or altered. Derived proxies, thumbnails, waveform caches, and rendered exports are segregated in deterministic storage subdirectories.
""",
    "quickstart-guide": """# Quickstart: From Long Video to Exported Shorts

Follow this 5-step workflow to generate high-performing short clips:

### Step 1: Import Source Video
Navigate to **Media Library** or click **New Project** on the Dashboard. Drag-and-drop your `.mp4`, `.mov`, or `.mkv` source video. Choose **External Reference** (fastest, zero disk duplication) or **Copy to Managed Storage**.

### Step 2: Analyze Video
In the post-import dialog or **Video Workspace**, click **Start Analysis**. The 6-stage pipeline extracts 16kHz audio, transcribes speech with Faster-Whisper, detects visual scene boundaries, and samples key visual frames.

### Step 3: Discover AI Highlights
Open **AI Highlights** in the Video Workspace. Configure target clip duration (e.g. 15s–60s) and target count. Click **Start Discovery**. The engine evaluates speech turns, conversation context, audio energy, and scene boundaries to propose candidates with explainable scores.

### Step 4: Review and Trim
Review proposed clips in the preview player. Approve or reject moments. Use the manual boundary sliders to adjust start/end timestamps to sentence edges.

### Step 5: Reframe & Export
Click **Send to Smart Reframing** to convert 16:9 to vertical 9:16. Adjust subject crop tracking if needed. Then click **Send to Export** to render your finalized short via FFmpeg.
""",
    "next-video-workflow": """# Next Video Workflow & Project Isolation

When editing multiple source videos, ZezEdit ensures seamless switching without state pollution:

### Transitioning to Next Video
In any Video Workspace screen, click the **Next Video** button in the top header. A transition modal will appear showing:
- Recently modified source videos with analysis/shorts status.
- Resumable videos with approved shorts awaiting export.
- Option to import a new source video immediately.

### Automatic State Preservation
Before switching videos, ZezEdit:
1. Commits any uncommitted boundary trims or transcript corrections to SQLite.
2. Preserves all approved/rejected candidate statuses.
3. Keeps active background rendering jobs running in the Working Queue.
4. Restores the exact workspace tab and playback position when you return to a previous video.

### Strict Isolation
Each source video is linked to an independent project namespace. Candidate IDs, timeline tracks, and export revisions will never bleed into another video.
""",
    "timeline-editing-basics": """# Multi-Track Timeline & Clip Trimming

The **Timeline Editor** provides standard NLE editing capabilities for fine-tuning clips:

- **Track V1 (Video):** Primary video track where candidate shorts or source segments are placed.
- **Track A1 / A2 (Audio):** Synchronized dialogue and background audio tracks.
- **Track C1 (Captions):** Subtitle track populated automatically from Whisper speech segments.
- **Trimming:** Drag clip start and end edges with sub-frame precision.
- **Snapping:** Clips automatically snap to playhead positions and adjacent cut points.
- **Zoom & Navigation:** Zoom in/out of the timeline using the slider controls.
""",
    "post-import-decisions": """# Source Media Ingestion & Validation

When importing videos into ZezEdit:

1. **Integrity Validation:** FFprobe automatically probes the container, duration, video codec, audio sample rate, pixel format, and dimensions.
2. **Storage Layout:** Videos can be linked as **External Reference** (stays at current disk path) or copied into the project's `storage/projects/{project_id}/media/` directory.
3. **Proxy Generation:** For high-resolution files (4K/60fps), proxy files are generated at 480p to maintain smooth 60fps scrubbing on CPU.
""",
    "multistage-analysis": """# Multi-Stage Video Analysis Pipeline

ZezEdit runs a 6-stage video understanding pipeline:

1. **Stage 1 — Audio Extraction:** Demuxes audio into high-fidelity 16kHz mono 16-bit PCM WAV. Checks for silent tracks or missing channels.
2. **Stage 2 — Speech Recognition:** Faster-Whisper transcribes speech into text segments and word-level timestamps (`start`, `end`, `probability`).
3. **Stage 3 — Dialogue & Turn Detection:** Detects pauses and punctuation to cluster continuous conversational turns.
4. **Stage 4 — Scene Cut Detection:** PyAV content detector identifies scene transitions and saves JPEG thumbnail frames at each scene midpoint.
5. **Stage 5 — Frame Sampling:** Samples representative frames across every scene for visual inference.
6. **Stage 6 — Visual Understanding:** Queries local Ollama (`qwen3-vl:4b-instruct`) or deterministic heuristic fallbacks for frame description, motion, and luminance.
""",
    "highlight-scoring-engine": """# Explainable 9-Factor Highlight Scoring

ZezEdit avoids black-box "virality" guessing. Instead, it evaluates candidate moments against 9 transparent editorial criteria:

1. **Semantic Interest:** Key subject presence and topic relevance.
2. **Narrative Completeness:** Has a discernible setup, event, and payoff.
3. **Conversation Structure:** Complete sentences without truncated speech mid-thought.
4. **Visual Interest:** Scene changes, motion delta, and visual clarity.
5. **Audio Evidence:** Vocal projection, lack of background noise, speech clarity.
6. **Opening Clarity:** Strong initial hook within the first 3 seconds.
7. **Ending Completeness:** Natural cadence without sudden jarring cuts.
8. **Duration Suitability:** Closeness to optimal short duration (typically 20s–45s).
9. **Context Penalty:** Penalizes moments that require external references to understand.
""",
    "transcript-corrections": """# Non-Destructive Transcript Corrections

Automatic speech recognition sometimes mishears names or jargon:

- **Inline Correction:** Click on any transcript segment in the Analysis Workspace to edit text.
- **Original Preservation:** Original Whisper output is preserved in `transcript_segments`; corrections are stored in `transcript_corrections` with a foreign key reference.
- **Export Synchronization:** Corrected words are automatically embedded when generating `.srt`, `.vtt`, or burning captions into exported shorts.
""",
    "smart-reframing-engine": """# Smart Reframing & Subject Tracking

Transform horizontal 16:9 videos into vertical 9:16 shorts:

- **Target Ratios:** 9:16 (TikTok/Shorts/Reels), 1:1 (Square), 4:5 (Social Feed).
- **Tracking Algorithm:** OpenCV Haar cascade identifies human faces and prominent figures across scene intervals.
- **Trajectory Smoothing:** Trajectory generator applies moving-average smoothing to prevent erratic jerky camera movement.
- **Manual Keyframes:** Creators can override automatic crops with custom anchor points directly on the canvas.
""",
    "rendering-export-pipeline": """# FFmpeg Export Pipeline & Presets

Rendering exports use optimized FFmpeg profiles:

- **Video Codec:** `libx264` with `-preset veryfast` or `medium` for balanced CPU utilization and visual fidelity.
- **Audio Codec:** `aac` at 192kbps stereo 48kHz.
- **Burn-in Subtitles:** Dynamic ASS subtitle filter applied with styling (font, font size, stroke outline, primary color).
- **Verification:** Resulting MP4 files are validated with FFprobe to ensure duration, audio sync, and container integrity before being marked `completed`.
""",
    "working-queue-guide": """# Working Queue & Job Orchestration

All intensive operations run asynchronously via `JobOrchestrator`:

- **Job States:** `queued` → `running` → `completed` | `failed` | `cancelled` | `interrupted`.
- **Cancellation:** Click the **Cancel** button to stop active FFmpeg or analysis processes immediately.
- **Retry:** Failed jobs can be retried with one click.
- **Crash Recovery:** If the computer shuts down unexpectedly, in-flight jobs are recovered cleanly on backend restart without corrupting SQLite databases.
""",
    "resource-inspector-guide": """# CPU & Memory Resource Inspector

Monitor your hardware without switching applications:

- **Indicator:** The header status pill displays real-time CPU% and RAM%.
- **Hover Panel:** Hover over the indicator to reveal total CPU load, process CPU, total RAM, available RAM, and backend memory footprint.
- **Worker Slots:** Displays active and pending background jobs against the configured CPU concurrency limit.
- **Zero Overhead:** Metrics are sampled with bounded intervals, consuming negligible CPU.
""",
    "ai-providers-configuration": """# Configuring Ollama & Faster-Whisper

ZezEdit supports local offline AI providers:

### Ollama Setup
1. Install Ollama from [ollama.com](https://ollama.com).
2. Pull the vision model: `ollama pull qwen3-vl:4b-instruct`.
3. In ZezEdit, go to **AI Providers**, verify the URL (`http://127.0.0.1:11434`), and click **Test Connection**.

### Faster-Whisper
Faster-Whisper runs built-in on CPU using CTranslate2 and `int8` quantization. The `tiny` or `base` models download on first analysis and remain permanently cached in local storage.
""",
    "troubleshooting-guide": """# Troubleshooting: FFmpeg, Memory & AI Providers

Resolve common operational errors and system health warnings:

### 1. FFmpeg or FFprobe Not Detected
- **Symptom:** Yellow or red dependency badge in the top header.
- **Cause:** FFmpeg binaries are not located on system `PATH` or configured paths.
- **Fix:** Install FFmpeg via package manager (`winget install Gyan.FFmpeg`) or place binaries in your storage root. Navigate to **Studio Settings** to verify the path.

### 2. High Memory or CPU Usage
- **Symptom:** Resource Inspector shows >85% RAM utilization or slow scrubbing.
- **Cause:** High-bitrate 4K footage loaded without proxy playback.
- **Fix:** Enable **Proxy Generation** in the Media Library. Proxies render at 480p/720p with lightweight intra-frame codecs, reducing CPU load by 70%.
- **Job Limit:** In `config.json`, decrease `max_concurrent_jobs` from `2` to `1` on machines with limited core counts.

### 3. Ollama Offline or Connection Refused
- **Symptom:** Warning in AI Provider Manager: `Connection refused on http://127.0.0.1:11434`.
- **Cause:** Ollama service is stopped or running on an alternate port.
- **Fix:** Start Ollama from your desktop tray or terminal (`ollama serve`). ZezEdit will automatically fall back to deterministic CPU heuristics in the interim without aborting analysis.

### 4. Background Job Interrupted
- **Symptom:** Job status shows `interrupted` after system reboot.
- **Fix:** Open the **Working Queue**, locate the interrupted job, and click the **Retry** icon. The job resumes from the latest verified checkpoint without re-running completed stages.
""",
    "keyboard-shortcuts": """# Keyboard Shortcuts & Studio Navigation

Speed up your timeline and review workflows:

### Playback & Scrubbing
- `Space`: Play / Pause video playback
- `J`: Scrub backward (1x / 2x / 4x)
- `K`: Pause playback
- `L`: Scrub forward (1x / 2x / 4x)
- `Left Arrow`: Step backward 1 frame
- `Right Arrow`: Step forward 1 frame
- `Home` / `End`: Jump to beginning or end of clip

### Timeline Editing
- `S`: Split active clip at playhead position
- `[`: Set candidate / clip in-point
- `]`: Set candidate / clip out-point
- `Ctrl + Z`: Undo timeline action
- `Ctrl + Shift + Z`: Redo timeline action
- `+` / `-`: Zoom in / out on timeline tracks

### Navigation
- `Esc`: Close floating Resource Inspector or modal dialogs
""",
    "storage-directories": """# Storage Layout, File Boundaries & Retention

ZezEdit organizes all project data within a deterministic, sandboxed storage directory structure:

### Storage Directory Map
- `/db/`: SQLite transactional database (`zezedit.db`, WAL, and SHM indices).
- `/media/`: Imported and managed original video files.
- `/proxies/`: Lightweight H.264 480p/720p scrubbing proxies.
- `/thumbnails/`: Frame thumbnails sampled at scene cuts.
- `/analysis/`: Extracted 16kHz WAV audio, speech JSON segments, and face tracking metadata.
- `/timelines/`: Multi-track sequence EDL definitions and clip history.
- `/shorts/`: Approved candidate configurations and portrait crop keyframes.
- `/exports/`: Final rendered MP4 short videos and burned-in captions.
- `/temp/`: Temporary render segments and FFmpeg pipes (cleaned automatically).
- `/backups/`: Automated hourly SQLite database snapshots.
- `/logs/`: Structured worker process output logs.

### Non-Destructive Ingestion Policy
Importing a video never modifies the source file on disk. When external referencing is selected, ZezEdit stores read-only pointers.
""",
    "social-publishing-complete-guide": """# Social Media Publishing — Complete Architecture & Operations

ZEZEdit 2.0 provides an integrated, secure, multi-destination social publishing subsystem designed to take rendered short-form videos directly from your local editing workspace to major platforms: **YouTube Shorts**, **Instagram Reels**, and **Facebook Reels**.

---

### 1. High-Level Architecture

The social publishing subsystem operates on a local-first security and distribution model:

```
+-----------------------------------------------------------------------------------+
|                                 ZEZEdit Studio                                    |
|                                                                                   |
|  [ Video Editor ] ---> [ Rendered MP4 ] ---> [ Social Publish Modal ]             |
|                                                       |                           |
|  [ Social Accounts ] <--------------------------------+                           |
|         |                                             |                           |
|         v                                             v                           |
|  [ OAuth 2.0 PKCE Flow ]                     [ Background Job Engine ]            |
|  - Encrypted Credentials                     - Resumable Streaming (YouTube)      |
|  - Refresh Token Rotation                    - Signed Delivery Tokens (Meta)      |
|  - SQLite (AES-256-GCM)                      - Rate-Limit Exponential Backoff     |
+-----------------------------------------------------------------------------------+
             |                                             |
             v                                             v
  [ Google / Meta OAuth ]                       [ Social Platform APIs ]
  - YouTube Data API v3                         - YouTube Shorts API
  - Meta Graph API v20.0+                       - Instagram Reels Container API
                                                - Facebook Page Reels API
```

### 2. Security & Credential Isolation

- **Zero Plain-Text Storage:** All client secrets, access tokens, and refresh tokens are encrypted at rest using AES-256-GCM (Fernet) via the master encryption key `ZEZEDIT_SOCIAL_ENCRYPTION_KEY`.
- **Zero Frontend Leakage:** Secret keys and raw refresh tokens are strictly quarantined within the backend service layer and never sent to the browser client or written to standard application logs.
- **Dynamic Configuration:** Developer credentials can be configured either via backend environment variables or through the in-app **Social Configuration Center** (`/social/settings`). Stored database credentials take priority over `.env` fallbacks.
- **Deterministic Token Expiry:** Access tokens are verified prior to every upload. Expired tokens are automatically refreshed in the background using valid refresh tokens.

### 3. End-to-End Publishing Workflow

1. **Clip Export:** Render your short-form video in the Timeline Editor or Shorts Generator (9:16 vertical, H.264/AAC, <= 60s for Shorts, <= 90s for Reels).
2. **Launch Publisher:** Click the **Publish to Social** button in the Export Dialog or Media Library.
3. **Select Destinations:** Choose one or more connected target accounts (e.g. YouTube Channel + Instagram Business Account).
4. **AI Metadata Assistant:** Generate platform-optimized titles, descriptions, hashtags, and privacy settings tailored to each selected platform.
5. **Preflight Policy Review:** Automatic verification checks aspect ratio, duration, container format, and required disclosures (e.g. "Made for Kids").
6. **Execution:** Publishing runs asynchronously in the background. YouTube videos stream directly via Google's Resumable Upload protocol. Meta platforms pull the video via temporary signed delivery tokens.

### 4. Operations, Quotas & Rate Limits

- **Google YouTube Quota:** Standard Google Cloud projects receive 10,000 units/day. Video upload consumes 1,600 units per video (~6 uploads/day on the free default quota). Apply for a free quota extension in Google Cloud Console if higher volume is needed.
- **Meta Graph API Limits:** 200 API calls per user per hour. Instagram enforces a limit of 50 Reels published per 24-hour window per account.
- **Network Timeouts:** Local file streaming to YouTube allows up to 180 seconds for upload completion. Meta container processing polls asynchronously until ready before publishing.
""",
    "youtube-shorts-guide": """# YouTube Shorts: Complete Platform Setup & Channel Connection

Connect your YouTube channel to ZEZEdit 2.0 to upload rendered vertical videos directly to **YouTube Shorts** using Google's official YouTube Data API v3.

---

### Understanding the Roles: Developer vs. Ordinary End User

Before starting, it is crucial to understand that **developer configuration is done only once** by the application owner or server administrator.

- **Application Owner / Developer (Steps 1–11):** Creates the Google Cloud Project, enables APIs, sets up OAuth branding, designates test users, registers redirect URIs, and configures encrypted credentials in ZEZEdit.
- **Ordinary End User / Content Creator (Steps 12–14):** Does NOT need Google Cloud access, developer credentials, or encryption keys. They simply click "Connect Channel" in ZEZEdit, sign in with their Google account, select their channel, and publish.

---

## Part A: Developer One-Time Setup (Steps 1–11)

### Step 1: Create or Select a Google Cloud Project
1. Navigate to the [Google Cloud Project Creator](https://console.cloud.google.com/projectcreate).
2. Sign in with the Google account that manages your developer applications.
3. Enter a Project Name, e.g., `ZEZEdit Video Studio`.
4. Organization: Leave as "No organization" (unless using Google Workspace).
5. Click **Create** and wait ~15 seconds. Ensure the project is actively selected in the top bar.

### Step 2: Enable the YouTube Data API v3
1. Navigate to the [YouTube Data API v3 Library Page](https://console.cloud.google.com/apis/library/youtube.googleapis.com).
2. Verify your project is selected in the top bar.
3. Click the blue **Enable** button.
4. *Common Error:* Failure to enable this API causes connection attempts to fail with `HTTP 403 SERVICE_DISABLED`.

### Step 3: Configure Google Auth Platform Branding
1. Navigate to [Google Auth Platform Branding](https://console.cloud.google.com/auth/branding) (or APIs & Services > OAuth consent screen).
2. Under **App information**, enter:
   - **App name:** `ZEZEdit Video Studio`
   - **User support email:** Your email address
3. Under **Developer contact information**, enter your email address.
4. Click **Save and Continue**.

### Step 4: Configure Audience & Testing Users
1. Navigate to [Google Auth Platform Audience](https://console.cloud.google.com/auth/audience).
2. Under **User Type**, select **External**.
3. Keep the Publishing Status as **Testing** (verification by Google is NOT required for private/testing apps).
4. Under **Test users**, click **+ Add Users**.
5. Enter the exact Gmail or Google Workspace email address that will connect the YouTube channel.
6. Click **Save**.
7. *Critical Requirement:* If this email is missing from Test Users, Google blocks sign-in with `Error 403: access_denied - App is in testing mode`.

### Step 5: Configure Required OAuth Scopes
1. On the Scopes configuration tab (or [Audience / Scopes](https://console.cloud.google.com/auth/audience)), click **Add or Remove Scopes**.
2. Search for and select:
   - `https://www.googleapis.com/auth/youtube.upload` (Upload YouTube videos)
   - `https://www.googleapis.com/auth/youtube.readonly` (View YouTube channel metadata)
3. Click **Update** and then **Save and Continue**.

### Step 6: Create Web OAuth Client
1. Navigate to [Google Cloud OAuth Clients](https://console.cloud.google.com/auth/clients) (or APIs & Services > Credentials).
2. Click **+ Create Client** (or Create Credentials > OAuth client ID).
3. Select **Application type:** `Web application`.
4. Enter **Name:** `ZEZEdit Web Backend`.
5. Leave "Authorized JavaScript origins" blank.

### Step 7: Configure Exact Redirect URI
1. Under **Authorized redirect URIs**, click **+ Add URI**.
2. Enter the exact local ZEZEdit callback URL:
   ```
   http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube
   ```
3. *Strict Matching:* Must use `127.0.0.1`, not `localhost`, without trailing slashes.
4. Click **Create**. Copy the generated **Client ID** and **Client Secret**.

### Step 8: Configure Credentials in ZEZEdit Developer Settings
1. Open ZEZEdit in your browser (`http://127.0.0.1:5173`).
2. Navigate to **Social Accounts** > **Developer Settings** (`/social/settings`).
3. Under the **Google / YouTube Platform** card, click **Configure Credentials** (or Edit).
4. Enter your **Client ID** and **Client Secret**.
5. Ensure the toggle is **Enabled** and click **Save Credentials**. Secrets are encrypted with AES-256-GCM.

### Step 9: Configure Server Encryption Key
1. Verify that `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is set in your backend `.env` file.
2. If missing, generate a 32-byte Fernet key:
   ```bash
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```
3. Restart the backend server. Verify that Developer Settings shows "Encryption: Key Configured" with a green checkmark.
4. *Warning:* Never rotate or delete an encryption key on a production database with connected accounts.

### Step 10: Configure Production URLs (Where Applicable)
1. For local use, `http://127.0.0.1:8000` is already configured.
2. If hosting ZEZEdit on a remote domain or reverse proxy (e.g. `https://studio.example.com`):
   - Open your Web Client in Google Cloud Console.
   - Add: `https://studio.example.com/api/v1/social/oauth/callback/youtube` to Authorized redirect URIs.
   - Save changes in Google Cloud.

### Step 11: Validate Configuration in ZEZEdit
1. In **Social Accounts > Developer Settings** (`/social/settings`), locate the YouTube platform card.
2. Click **Test Configuration** (or Validate).
3. ZEZEdit verifies Client ID formatting, secret presence, callback consistency, and cipher readiness.
4. Confirm the status changes to green **Valid** with 0 missing fields.

---

## Part B: Creator Account Setup & Publishing (Steps 12–14)

### Step 12: Connect a YouTube Account
1. In ZEZEdit, navigate to **Social Accounts** (`/social/accounts`).
2. Click **Connect Channel** on the YouTube card.
3. In the Connection Wizard, click **Connect with Google**.
4. Sign in with the test user Google account added in Step 4.
5. If "Google hasn't verified this app" appears, click **Advanced** > **Go to ZEZEdit Video Studio (unsafe)**.
6. Grant the requested upload and channel read permissions and click **Continue**.

### Step 13: Select a Discovered Channel
1. ZEZEdit queries the YouTube Data API and lists all channels owned by the signed-in Google account.
2. Select your target YouTube channel from the list.
3. Click **Complete Connection**.
4. Verify that the channel appears under Connected Accounts with a green **Connected** badge.

### Step 14: Publish and Verify a Video
1. Open any project and select a completed vertical video export (9:16 aspect ratio, under 60 seconds).
2. Click **Publish to Social**.
3. Select your connected YouTube channel.
4. Review AI-generated titles, description, and hashtags. Acknowledge Content Safety checks.
5. Set Privacy: Choose **Private** for initial verification (or Unlisted / Public).
6. Check the confirmation checkbox and click **Confirm & Publish**.
7. ZEZEdit streams the video via Google Resumable Upload protocol and returns your confirmed YouTube Shorts URL.
8. Click the link to verify playback and title in YouTube Studio!
""",
    "instagram-reels-guide": """# Instagram Reels: Professional Account & API Setup Guide

Publish vertical video reels directly to Instagram using the Meta Graph API v20.0+.

---

### Prerequisites

1. **Instagram Professional Account:** Your account must be converted to a **Business** or **Creator** account in the Instagram mobile app (**Settings > Account type and tools > Switch to professional account**). Personal accounts are not supported by the Meta API.
2. **Linked Facebook Page:** Your Instagram Professional account must be connected to a Facebook Page that you administer (**Instagram Settings > Creator/Business > Connect a Facebook Page**).
3. **Public Video Delivery:** Meta servers pull video files from a public URL. Ensure `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL` is configured in your backend `.env` (e.g. using Cloudflare Tunnel or ngrok).

---

### Step 1: Create a Meta Developer App

1. Go to the [Meta for Developers Portal](https://developers.facebook.com/).
2. Log in with your Facebook account and click **My Apps > Create App**.
3. Select **Other** as the use case and click **Next**.
4. Select **Business** as the app type and click **Next**.
5. Enter an **App Display Name** (e.g. `ZEZEdit Studio`) and your contact email. Click **Create App**.

### Step 2: Add Instagram & Facebook Login Products

1. In your app dashboard, scroll to **Add products to your app**.
2. Locate **Instagram Graph API** and click **Set Up**.
3. Locate **Facebook Login for Business** and click **Set Up**.
4. In the left sidebar, navigate to **Facebook Login > Settings**.
5. Under **Valid OAuth Redirect URIs**, enter exactly:
   ```
   http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram
   ```
6. Click **Save Changes**.

### Step 3: Retrieve App ID and App Secret

1. In the left sidebar, go to **App Settings > Basic**.
2. Copy your **App ID**.
3. Click **Show** next to **App Secret**, enter your Facebook password, and copy the secret.

### Step 4: Save Credentials in ZEZEdit

1. Open ZEZEdit and go to **Social Settings** (`/social/settings`).
2. Under the **Meta Platform** card, click **Configure Credentials**.
3. Enter your **App ID** and **App Secret**.
4. Save the credentials.

### Step 5: Connect Your Instagram Account

1. Go to **Social Accounts** (`/social/accounts`) and click **Connect Instagram**.
2. In the Meta OAuth popup:
   - Log in with the Facebook account administering the linked Facebook Page.
   - Select the Instagram Business or Creator account you wish to connect.
   - Select the linked Facebook Page.
   - Grant permissions: `instagram_basic`, `instagram_content_publish`, `pages_show_list`, `pages_read_engagement`.
3. Confirm the connection in ZEZEdit.

---

### Instagram Reels Publishing Specifications

- **Aspect Ratio:** 9:16 vertical (recommended 1080x1920).
- **Duration:** 3 seconds to 90 seconds.
- **Container / Codec:** MP4 or MOV, H.264 video codec, AAC audio codec.
- **Max File Size:** 1 GB.
- **Caption:** Up to 2,200 characters, up to 30 hashtags.
- **Media Delivery:** ZEZEdit generates a signed, time-limited token (`/api/v1/social/media/delivery/{token}`) that allows Meta's servers to fetch the video over HTTPS.
""",
    "facebook-reels-guide": """# Facebook Reels: Page Publishing & Meta Graph API Guide

Publish short-form video reels directly to your Facebook Pages using the Meta Graph API.

---

### Prerequisites

1. A Facebook Page where you have **Full control** or **Content task access** (Administrator or Editor). Personal user profiles cannot receive API video uploads.
2. A Meta Developer Application configured with Facebook Login for Business.
3. Added your Facebook profile as an App Administrator, Developer, or Tester in Meta App Roles while in Development Mode.

---

### Step 1: Configure Meta Developer App for Facebook

1. In the [Meta for Developers Portal](https://developers.facebook.com/), open your existing app or create a new Business App.
2. In the left sidebar, navigate to **Facebook Login > Settings**.
3. Add the Facebook OAuth callback URI to **Valid OAuth Redirect URIs**:
   ```
   http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook
   ```
4. Save Changes.

### Step 2: Configure Scopes & Permissions

When connecting your Facebook Page, ZEZEdit requests the following standard scopes:
- `pages_show_list`: Allows discovering which Facebook Pages you manage.
- `pages_read_engagement`: Reads page metrics and engagement data.
- `pages_manage_posts`: Grants permission to create and publish Page posts.
- `publish_video`: Authorizes publishing video reels to the Page timeline.

### Step 3: Save Meta Credentials in ZEZEdit

*(If already configured for Instagram, the same Meta App ID and Secret apply to Facebook).*
1. Navigate to **Social Settings** (`/social/settings`).
2. Verify that **Meta App ID** and **App Secret** are configured and valid.

### Step 4: Connect Your Facebook Page

1. Navigate to **Social Accounts** (`/social/accounts`).
2. Click **Connect Facebook Page**.
3. In the Meta OAuth authorization dialog, select the Facebook Page you want to publish reels to.
4. Confirm permissions and click **Done**.
5. Select your target Page in the ZEZEdit connection wizard to complete authorization.

---

### Facebook Reels Publishing Specifications

- **Aspect Ratio:** 9:16 vertical (recommended 1080x1920).
- **Duration:** Up to 90 seconds.
- **Format:** MP4 or MOV, H.264, AAC audio.
- **Title / Description:** Description up to 5,000 characters.
- **Publishing Pipeline (Direct Binary Upload):**
  1. **Phase 1 (`start`):** ZEZEdit initiates a Reels upload session with Meta Graph API (`POST /{page_id}/video_reels`), receiving a `video_id` and an upload session URL on `rupload.facebook.com`.
  2. **Phase 2 (`upload`):** ZEZEdit streams binary chunks directly from your local computer to `rupload.facebook.com`. Unlike Instagram, Facebook Reels does NOT require an external public download URL because data is pushed directly from your machine.
  3. **Phase 3 (`finish`):** ZEZEdit finalizes the Reel with `video_state: PUBLISHED` (or `DRAFT` for private review) and receives the permanent Facebook watch URL.
  3. ZEZEdit monitors container status until encoding completes, then transitions the reel to published status.
""",
}


@router.get("/categories", response_model=List[DocCategoryDTO])
def list_doc_categories() -> List[DocCategoryDTO]:
    """List all documentation categories and article counts."""
    return DOC_CATEGORIES


@router.get("/articles", response_model=List[DocArticleDTO])
def list_doc_articles(
    category: Optional[str] = Query(None),
    query: Optional[str] = Query(None),
) -> List[DocArticleDTO]:
    """List documentation articles with optional category and search filtering."""
    results = DOC_ARTICLES

    if category and isinstance(category, str):
        results = [a for a in results if a.category == category]

    if query and isinstance(query, str):
        q = query.lower().strip()
        results = [
            a for a in results
            if q in a.title.lower() or q in a.summary.lower() or any(q in t.lower() for t in a.tags)
        ]

    return results


@router.get("/articles/{article_id}", response_model=DocArticleDetailResponse)
def get_doc_article(article_id: str) -> DocArticleDetailResponse:
    """Retrieve full markdown content and metadata for a documentation article."""
    article = next((a for a in DOC_ARTICLES if a.id == article_id), None)
    if not article:
        raise HTTPException(status_code=404, detail=f"Article '{article_id}' not found")

    content = DOC_CONTENT.get(article_id, f"# {article.title}\n\n{article.summary}")

    # Find related articles in same category
    related = [a.id for a in DOC_ARTICLES if a.category == article.category and a.id != article.id][:3]

    return DocArticleDetailResponse(
        id=article.id,
        title=article.title,
        category=article.category,
        summary=article.summary,
        markdown_content=content,
        tags=article.tags,
        related_article_ids=related,
        updated_at="2026-11-12T06:30:00Z",
    )
