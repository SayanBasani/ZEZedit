# ZEZEdit 2.0 — Release Notes (`v2.0.0-rc.2` Candidate Scope)

**Target Release Tag (Pending Explicit Authorization):** `v2.0.0-rc.2`  
**Development Baseline:** `feat/bulk-media-social-publishing` @ `732bcbf9ed7059f94fe544cbc1f2b433a3361a18`  
**Prior Baseline Tag:** `v2.0.0-rc.1` (`abc2594a2454cd2a1c6f8886c401af00ce4fb619`)

---

## 1. Included Capabilities (Verified Scope)

- **Local-First Core Video Editor & Media Management:** Project workspace, local MP4/MKV/MOV/SRT ingestion, duplicate/corrupt/unsupported handling, media relinking, and bulk project/export management.
- **AI Analysis & Highlight Discovery:** FFmpeg scene detection (`detect_scenes_ffmpeg`), Faster-Whisper English transcription, and optimized multimodal highlight discovery (10-hour synthetic benchmark `< 5.0s`).
- **Timeline Editing, Rendering & Export:** Multi-track timeline editing, keyframe/speed controls, and FFmpeg `9.1` export pipelines supporting CPU software encoding (`libx264`, `libx265`) and Intel Quick Sync Video (`h264_qsv`, `hevc_qsv`) with automatic CPU fallback on hardware errors. *(Hardware acceleration depends on host Intel UHD/Iris Xe drivers and falls back to CPU when unavailable.)*
- **SQLite & Security Safeguards:** SQLite `WAL` mode, forward-only migrations (`0001`–`0040`), `PRAGMA integrity_check = ok`, path-traversal rejection, and **AES-256-GCM** (`enc_v2:`, 96-bit nonce, AAD binding, fail-closed `ZEZEDIT_SOCIAL_ENCRYPTION_KEY`) for OAuth credentials.
- **YouTube Direct Resumable Publishing:** Resumable upload with `Content-Range` `308` recovery, `private`-by-default privacy enforcement, duplicate-upload guard (`DuplicateDetector`), and privacy mismatch reporting (`sync_error` / `synced=false`) without mutating remote videos.
- **Context-Aware YouTube SEO Metadata Engine (`SEO-01`–`SEO-12`):** Transcript-, visual-, and format-aware title, description, ranked tag, and hashtag generation with Shorts vs. long-form awareness, English/Bengali/Hindi language support, user-editable field locking, and deterministic CPU fallback (`zezedit-seo-v2`).

---

## 2. Explicitly Excluded or Not Yet Verified

- **Instagram & Facebook Direct Publishing:** Excluded/blocked externally pending Meta App Review and a public HTTPS origin (manual fallback remains available).
- **Bulk Publishing & Scheduled Release (`BP-01`–`BP-10`):** Planned future phase; not implemented in RC2.
- **YouTube Shorts Studio "Related Video" Association:** Not supported by the currently implemented YouTube Data API v3 `videos.insert` workflow (labeled description link used when a verified source URL exists).
- **Live Ollama LLM Generation:** Not verified when local Ollama is offline or unavailable on the target host; deterministic CPU fallback (`zezedit-seo-v2`) is active in that state.
- **Full 1–2 GB End-to-End Pipeline:** Not verified (250 MB and 500 MB local imports were verified; full 1–2 GB E2E was skipped for host RAM safety).
- **Bengali / Hindi Ground-Truth ASR WER:** Not established (script detection verified; ground-truth non-English WER unmeasured).
- **Crowded Real-World Multi-Person Tracking Benchmark:** Not established (single-subject OpenCV `TrackerMIL` verified; crowded multi-person occlusion not benchmarked).
- **Formal External Penetration Testing:** Not completed.
- **Clean-Machine Installation:** Not completed (verified on the configured `D:\ZezEdit` Windows 11 environment).

---

## 3. Controlled YouTube Test Publication Observation

- During YT-05, one authorized controlled upload (`exp_5625183694e3` -> `WTW2UvXeyC0`, `pub_05b0d3567d98`, `spreq_a09b90daab2e` / `spjob_4a5ec321fb67`) was executed with `privacyStatus = "private"`.
- Subsequent read-only `videos.list` checks (YT-07, YT-07.1, YT-07.2) observed `WTW2UvXeyC0` remotely as `public` (`snippet.publishedAt = "2026-12-02T18:31:04Z"`), while ZEZEdit's local DB record remains `private`. ZEZEdit has no `videos.update` endpoint; the external cause is unknown.

---

## 4. Authoritative Verification Summary

- **Backend (`pytest`):** `894 passed, 3 skipped, 0 failed` (YT-07) + `7 passed, 0 failed` isolated YouTube privacy suite (YT-07.1).
- **Frontend (`vitest`):** `60` test files, `331 passed, 0 failed` (YT-07).
- **Frontend Production Build:** `npm run build` compiled `1615` modules with `0` errors (YT-07).
