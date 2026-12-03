# ZEZEdit 2.0 — Release Candidate Checklist (v2.0.0-rc.2)

This checklist must be audited and verified before tagging, packaging, or distributing Release Candidate 2 (RC2).

---

## 1. Codebase & Version Control Integrity

- [x] **Development Baseline:** Current branch `feat/bulk-media-social-publishing` at `HEAD` `732bcbf9ed7059f94fe544cbc1f2b433a3361a18` (`chore(repo): untrack .env copy and harden environment ignore rules`) is a descendant of the RC1 baseline (`abc2594a2454cd2a1c6f8886c401af00ce4fb619`).
- [x] **Immutable RC1 Tag:** Tag `v2.0.0-rc.1` remains untouched and points to `abc2594a2454cd2a1c6f8886c401af00ce4fb619`.
- [x] **Secret Exclusion Hygiene:** `.env copy` is no longer tracked; `.gitignore` excludes `.env`, `.env.*`, `storage/`, `*.db*`, `*.log`, `.venv/`, and `node_modules/`. Only `.env.example` is tracked, and secret scans across pending files return 0 matches.
- [ ] **Final Release Commit & Tag Gate:** Stage and commit the reconciled RC2 working tree and create annotated tag `v2.0.0-rc.2` only after explicit user authorization.

---

## 2. Automated Test Verification

- [x] **Backend Full Test Suite (YT-07):** `pytest -q` executed with **894 passed, 3 skipped, 0 failed** (`774.22s`, exit code `0`).
- [x] **Isolated YouTube Privacy Safeguard Suite (YT-07.1):** `test_youtube_privacy_discrepancy_yt07_1.py` + `test_youtube_privacy_remediation_yt03_1.py` executed with **7 passed, 0 failed** (`9.29s`, exit code `0`).
- [x] **Targeted YouTube/SEO/Highlight Suite (YT-07):** **18 passed, 0 failed** (`26.33s`, exit code `0`).
- [x] **Frontend Vitest Suite (YT-07):** `npm test -- --run` executed across **60 test files, 331 passed, 0 failed** (`28.51s`, exit code `0`).
- [x] **Frontend Production Build (YT-07):** `npm run build` (`tsc && vite build`) compiled **1615 modules** in `4.39s` with 0 errors.

---

## 3. Database Schema & Migration Verification

- [x] **Schema Integrity:** `PRAGMA integrity_check` returns `ok`.
- [x] **Foreign Key Integrity:** `PRAGMA foreign_key_check` returns `[]` (0 violations).
- [x] **Migration Continuity:** Forward-only migrations `0001` through `0040` (`0040_publishing_status_synchronization.sql`) are applied.
- [x] **WAL Mode:** SQLite operates in `wal` journal mode cleanly.

---

## 4. Hardware & Fallback Resilience

- [x] **CPU-First Execution:** AI clip discovery, multimodal scoring, reframing, and rendering pipelines run on CPU without requiring CUDA.
- [x] **Hardware Acceleration & Fallback:** Intel Quick Sync Video (`h264_qsv`, `hevc_qsv`) and CPU software encoders (`libx264`, `libx265`) verified with real FFmpeg `9.1`, including automatic CPU fallback.
- [x] **Ollama Daemon Decoupling:** Deterministic fallback (`zezedit-seo-v2`) operates cleanly when local Ollama (`127.0.0.1:11434`) is offline or times out (`status: "timeout"`).
- [x] **Social Master Switch:** When `ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=false`, social endpoints return `404` and core video editing remains isolated.

---

## 5. Security, Privacy & Controlled Test Publication Record

- [x] **OAuth Credential Encryption:** Social OAuth access and refresh tokens are encrypted at rest using **AES-256-GCM** (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`, `enc_v2:` prefix, 96-bit nonce, and `account_id`/`platform` AAD binding). Fails closed when `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is missing or invalid.
- [x] **Zero Secret Leaks:** Token and secret values are masked in logs, API responses, and exceptions.
- [x] **Authorized Controlled Test Publication (YT-05):** One authorized real YouTube test upload was executed during YT-05 for export `exp_5625183694e3` (`WTW2UvXeyC0`, `pub_05b0d3567d98`, `spreq_a09b90daab2e` / `spjob_4a5ec321fb67`) to channel `UCFKQqySE0G7TNu8n63ZlaDA` (`Sayan Basani`) with `privacyStatus = "private"`.
  - **Observed Discrepancy (YT-07 / YT-07.1 / YT-07.2):** Read-only `videos.list` later observed `WTW2UvXeyC0` with remote `privacyStatus = "public"` (`snippet.publishedAt = "2026-12-02T18:31:04Z"`), while ZEZEdit's local database record remains `private`. ZEZEdit has no `videos.update` endpoint or privacy-mutation path; the external cause of the remote change is unknown.

---

## 6. Unverified Gates & External Limitations (Scoped Exclusions)

- [ ] **Instagram & Facebook Direct Publishing:** Blocked externally (pending Meta App Review and a public HTTPS origin); manual fallback is operational.
- [ ] **Bulk Publishing & Scheduled Release (`BP-01`–`BP-10`):** Planned future phase, not implemented.
- [ ] **YouTube Shorts Studio Related Video Association:** Not exposed by YouTube Data API v3 `videos.insert`.
- [ ] **Live Ollama LLM Generation:** Blocked/not verified when local Ollama is offline on target host.
- [ ] **Full 1–2 GB End-to-End Pipeline:** Not verified (250 MB / 500 MB local imports verified; 1–2 GB skipped for host RAM safety).
- [ ] **Additional Unverified Items:** Bengali/Hindi ground-truth ASR WER, crowded real-world multi-person tracking benchmarks, formal external penetration testing, and clean-machine installation testing.

---

## 7. Release Candidate Sign-Off Summary

| Checkpoint | Status | Notes |
| :--- | :---: | :--- |
| **Automated Test Suites & Build** | **PASS** | Backend `894 passed, 3 skipped` + `7` YT-07.1 tests; Frontend `331 passed`; Build `1615` modules |
| **Database & Security Safeguards** | **PASS** | `PRAGMA integrity_check = ok`, AES-256-GCM fail-closed, 0 secret leaks |
| **YouTube Resumable Upload & SEO (`SEO-01`–`SEO-12`)** | **PASS** | Private-by-default enforced; `WTW2UvXeyC0` external public state documented |
| **RC2 Scope Exclusions & Doc Sync** | **DOCUMENTED** | IG/FB, `BP-01`–`BP-10`, 1–2 GB E2E, and clean-install explicitly excluded |
| **Release Commit & Tag (`v2.0.0-rc.2`)** | **PENDING** | Awaiting explicit user authorization |
