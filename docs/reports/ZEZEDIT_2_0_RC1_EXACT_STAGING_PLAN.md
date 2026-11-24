# ZEZEdit 2.0 — Release Candidate 1 (RC1) Exact Staging Plan

**Document Date:** 2026-11-22  
**Target Git Tag:** `v2.0.0-rc.1`  
**Repository Root:** `D:\ZezEdit`  
**Execution Mode:** **DRY RUN ONLY — NO COMMANDS EXECUTED IN THIS TURN**  
**Audit Reference:** [`docs/reports/ZEZEDIT_2_0_INDEPENDENT_RC1_AUDIT.md`](file:///D:/ZezEdit/docs/reports/ZEZEDIT_2_0_INDEPENDENT_RC1_AUDIT.md)

---

## 1. Executive Staging Strategy

To preserve repository safety and prevent accidental inclusion of transient scratch files, staging must execute via **explicit, categorized path lists** rather than broad wildcard commands like `git add .` or `git add -A`.

### Principles:
1. **Zero Wildcard Staging:** Every staged path is explicitly audited.
2. **Explicit Scratch Exclusion:** `backend/temp/` and transient `.ass` files are omitted.
3. **Categorized Verification:** Git status and diff stat are verified after staging each category.
4. **Non-Mutating Pre-Flight:** No staging command is run until explicit user authorization is provided.

---

## 2. Categorized Staging Commands (Dry Run / Proposed)

When authorization is granted, staging should proceed in the following 8 atomic groups:

### Group 1: Backend Core, DB Connection & Exception Handling (7 files)
```powershell
git add backend/app/core/config.py `
        backend/app/core/errors.py `
        backend/app/core/logging.py `
        backend/app/core/storage.py `
        backend/app/db/connection.py `
        backend/app/integrations/ollama.py `
        backend/app/schemas/core.py `
        backend/app/schemas/health.py
```

### Group 2: Backend API Routers (9 files)
```powershell
git add backend/app/api/v1/__init__.py `
        backend/app/api/v1/ai_providers.py `
        backend/app/api/v1/characters.py `
        backend/app/api/v1/exports.py `
        backend/app/api/v1/health.py `
        backend/app/api/v1/maintenance.py `
        backend/app/api/v1/media.py `
        backend/app/api/v1/settings.py `
        backend/app/api/v1/timeline.py
```

### Group 3: Backend Models & Services (20 files)
```powershell
git add backend/app/models/character.py `
        backend/app/models/export.py `
        backend/app/models/timeline.py `
        backend/app/services/ai_editor_service.py `
        backend/app/services/analysis_pipeline.py `
        backend/app/services/audio_waveform_service.py `
        backend/app/services/backup_service.py `
        backend/app/services/caption_engine.py `
        backend/app/services/caption_service.py `
        backend/app/services/character_service.py `
        backend/app/services/export_service.py `
        backend/app/services/hardware_acceleration.py `
        backend/app/services/highlight_discovery.py `
        backend/app/services/media_pipeline.py `
        backend/app/services/model_pull_service.py `
        backend/app/services/output_validator.py `
        backend/app/services/settings_service.py `
        backend/app/services/storage.py `
        backend/app/services/subject_tracker.py `
        backend/app/services/timeline_command_service.py `
        backend/app/services/timeline_renderer.py `
        backend/app/services/timeline_service.py `
        backend/app/services/word_timing_service.py
```

### Group 4: Numbered Schema Migrations 0024 through 0032 (9 files)
```powershell
git add backend/migrations/0024_timeline_editor_enhancements.sql `
        backend/migrations/0025_character_studio_p2_6.sql `
        backend/migrations/0026_export_batching_and_multi_target_p2_7.sql `
        backend/migrations/0027_settings_and_model_inventory_p2_8.sql `
        backend/migrations/0028_timeline_audio_mixing_and_ripple_p3_1.sql `
        backend/migrations/0029_dynamic_karaoke_and_captions_p3_2.sql `
        backend/migrations/0030_transitions_and_video_effects_p3_3.sql `
        backend/migrations/0031_speed_ramping_and_motion_keyframes_p3_4.sql `
        backend/migrations/0032_hardware_acceleration_and_encoder_telemetry_p4_1.sql
```

### Group 5: Frontend UI Features, Components & Types (16 files)
```powershell
git add frontend/src/app/App.tsx `
        frontend/src/features/characters/CharacterStudio.tsx `
        frontend/src/features/dashboard/FoundationOverview.tsx `
        frontend/src/features/exports/ExportInspectionDrawer.tsx `
        frontend/src/features/exports/ExportStudio.tsx `
        frontend/src/features/exports/MultiTargetExportModal.tsx `
        frontend/src/features/providers/AIProviderManager.tsx `
        frontend/src/features/settings/SettingsManager.tsx `
        frontend/src/features/timeline/TimelineEditor.tsx `
        frontend/src/features/videos/VideoEditDashboard.tsx `
        frontend/src/services/apiClient.ts `
        frontend/src/types/character.ts `
        frontend/src/types/exports.ts `
        frontend/src/types/health.ts `
        frontend/src/types/system.ts `
        frontend/src/types/timeline.ts
```

### Group 6: Automated Test Suites & Test Harness (34 files)
```powershell
git add backend/tests/conftest.py `
        backend/tests/test_milestone8_export.py `
        backend/tests/test_milestone24_export_pipeline_coverage.py `
        backend/tests/test_session15_endurance_and_recovery.py `
        backend/tests/test_p2_4_interactive_timeline.py `
        backend/tests/test_p2_5_ai_video_editor.py `
        backend/tests/test_p2_6_character_studio.py `
        backend/tests/test_p2_7_export_pipeline.py `
        backend/tests/test_p2_8_settings_and_diagnostics.py `
        backend/tests/test_p3_1_audio_mixing.py `
        backend/tests/test_p3_2_caption_engine.py `
        backend/tests/test_p3_2_caption_service.py `
        backend/tests/test_p3_2_word_timing.py `
        backend/tests/test_p3_3_transitions_and_effects.py `
        backend/tests/test_p3_4_motion_and_speed.py `
        backend/tests/test_p4_1_hardware_acceleration.py `
        backend/tests/test_p4_1_headless_opencv_logging.py `
        backend/tests/test_p4_1_hybrid_renderer.py `
        backend/tests/test_p4_1_ollama_offline_visibility.py `
        backend/tests/test_p4_1_settings_and_diagnostics.py `
        backend/tests/test_p4_1_storage_scan_debounce.py `
        backend/tests/test_p4_1_subtitle_font_clamping.py `
        backend/tests/test_p4_1_test_database_isolation.py `
        backend/tests/test_p4_1_upload_disconnect_noise.py `
        frontend/src/test/p2_4_timeline.test.tsx `
        frontend/src/test/p2_5_ai_editor.test.tsx `
        frontend/src/test/p2_6_character_studio.test.tsx `
        frontend/src/test/p2_7_export_management.test.tsx `
        frontend/src/test/p2_8_settings_and_diagnostics.test.tsx `
        frontend/src/test/p3_1_audio_mixing.test.tsx `
        frontend/src/test/p3_2_captions.test.tsx `
        frontend/src/test/p3_3_transitions_and_effects.test.tsx `
        frontend/src/test/p3_4_motion_and_speed.test.tsx `
        frontend/src/test/p4_1_settings_and_inspection.test.tsx
```

### Group 7: Operational Tools & Benchmark Scripts (7 files)
```powershell
git add backend/scripts/audit_production_db_readonly.py `
        backend/scripts/verify_db_integrity.py `
        backend/scripts/run_p2_5_demos.py `
        backend/scripts/run_p2_7_real_acceptance.py `
        backend/tests/run_real_p3_1_render.py `
        backend/tests/run_real_p3_2_render.py `
        backend/tests/run_real_p3_3_render.py `
        backend/tests/run_real_p3_4_render.py `
        backend/tests/run_real_p4_1_hybrid_renders.py `
        backend/tests/setup_p3_3_browser_demo.py `
        backend/tests/setup_p3_4_browser_demo.py
```

### Group 8: Specifications, Release Documentation & Reports (All docs)
```powershell
git add docs/MASTER_REQUIREMENTS.md `
        docs/feature_status.md `
        docs/feature_test_checklist.md `
        docs/releases/ `
        docs/reports/
```

---

## 3. Explicit Path Exclusions

The following paths must **NEVER** be staged:
```text
backend/temp/
backend/temp/overlay.ass
```
*Reason:* `backend/temp/overlay.ass` is a transient intermediate render output generated during testing.

---

## 4. Post-Staging Verification Commands

Immediately after staging the 8 approved groups, execute these non-destructive inspection commands:
```powershell
# 1. Verify exact staged file count and changed lines
git diff --cached --stat

# 2. Verify that untracked list contains ONLY backend/temp/
git status --short
```
Expected `git status --short` result:
- Staged (`A` or `M`): 145 paths
- Untracked (`??`): `backend/temp/` only

---

## 5. Release Commit & Tag Execution Plan

Once post-staging verification passes, the following release commit and annotated tag will be created:

### Commit Command:
```powershell
git commit -m "feat(rc1): ZEZEdit 2.0 release candidate 1 baseline

- Implement Priorities P2.4–P2.8 (timeline, conversational AI, character studio, export batching, diagnostics)
- Implement Priorities P3.1–P3.4 (audio mixing, ASS karaoke captions, transitions, speed ramping & motion)
- Implement Priority P4.1 (Intel QuickSync hardware acceleration, hybrid renderer, GPU inspection)
- Apply Stabilization Passes 1 & 2 (DB isolation, Ollama offline visibility, OpenCV log suppression, client disconnect HTTP 499, subtitle clamping, storage scan RLock)
- Reconcile and verify all 102 master requirements (100.0% completion)
- Freeze baseline for Release Candidate 1 (v2.0.0-rc.1)"
```

### Annotated Tag Command:
```powershell
git tag -a v2.0.0-rc.1 -m "ZEZEdit 2.0 Release Candidate 1 (RC1)

- 102/102 master requirements verified complete
- Full backend suite (294+ tests) and frontend suite (229/229 tests) passing
- Clean Vite production build with 0 TypeScript compiler errors
- Production SQLite database and source video bit-for-bit invariant
- Ready for desktop packaging and distribution"
```

---

## 6. Safety Affirmation

- **No Remote Push:** No `git push` command is included. Pushes remain prohibited without explicit user instruction.
- **Working Tree Preserved:** No files have been reset, checked out, or discarded.
