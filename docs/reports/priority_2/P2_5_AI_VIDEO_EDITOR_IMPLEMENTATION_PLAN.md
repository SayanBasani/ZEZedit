# ZEZEdit 2.0 — Milestone P2.5 Implementation Plan
## Conversational AI Video Editor & Script-to-Timeline Assembly (Module G)

**Target Milestone:** Priority 2, Milestone P2.5  
**Official Title:** Conversational AI Video Editor & Script-to-Timeline Assembly (Module G)  
**Parent Section:** Priority 2 — AI Video Analysis & NLE Workflows  
**Document Date:** November 20, 2026  
**Status:** In Progress / Authoritative Implementation Plan  

---

## 1. Executive Summary & Objective

The objective of **Milestone P2.5** is to implement the authoritative **Conversational AI Video Editor** and **Script-to-Timeline Assembly** engine (Module G) for ZEZEdit 2.0, satisfying all requirements set forth in `docs/MASTER_REQUIREMENTS.md` and resolving architectural requirement `DEF-04`.

Prior to P2.5, timeline manipulation was primarily manual (moving, trimming, splitting clips via toolbar/inspector) or single-action batch append (P2.4). Milestone P2.5 introduces an intelligent, project-aware editing assistant that understands active timeline state, tracks, clips, highlight candidates, and speech transcripts. The assistant generates structured, typed editing plans that are strictly reviewed and approved by the creator prior to deterministic execution through the reversible command layer (`TimelineCommandService`), preserving complete undo/redo fidelity.

---

## 2. Core Architectural Principles & Scope Boundaries

### 2.1 Strict Separation of Planning vs. Execution
- **Planning:** The AI assistant (via local Ollama or deterministic heuristic fallback) analyzes the project context and user prompt to synthesize a strictly structured `AIEditingPlan` (JSON schema validated by Pydantic).
- **Review & Approval Gate:** The generated plan is presented to the creator in the UI with an explanation, list of atomic operations, target timeline revision, and safety warnings (e.g. destructive deletions or duration reductions).
- **Execution:** Operations are executed ONLY upon explicit creator approval (`/ai/plans/{id}/approve`). The executor translates plan operations into reversible commands in `TimelineCommandService` with `executed_by="ai"`. The AI engine **never** directly mutates timeline storage or executes arbitrary shell or filesystem calls.

### 2.2 Dual-Mode Intelligence (Ollama + Deterministic Heuristic Fallback)
- **Local Ollama Integration:** Connects to local Ollama (`http://127.0.0.1:11434/api/chat` or `/api/generate`) with structured JSON grammar (`format: "json"`). Provides comprehensive context: active tracks, clips, playhead timestamp, highlight candidates, and speech dialogue.
- **Deterministic Offline Fallback:** If Ollama is offline, unreachable, uninstalled, or times out, the service falls back instantly to a rule-based semantic parser. The application remains 100% functional in air-gapped or CPU-only environments without failing.

### 2.3 Script-to-Timeline & Highlight Assembly
- Supports assembling multi-clip teasers, montages, and highlight sequences from P2.2 highlight candidates or dialogue cues (e.g., "Assemble a 30-second teaser from top highlights", "Create montage").
- Resolves candidates, sorts by quality score or chronological flow, and generates sequential `InsertClip` operations on the primary video track.

### 2.4 Pacing & Silence Trimming
- Detects silence or conversational pauses exceeding thresholds using speech transcript boundaries (`transcript_segments`) and generates trim or split plans (e.g., "Remove silences longer than 2 seconds", "Shorten padding").

### 2.5 Text Overlays & Title Additions
- Supports natural language captioning and title placement (e.g., "Add text overlay 'Must Watch!' at playhead").

### 2.6 Full Version Lineage & Plan Restoration
- Tracks all generated editing plans with statuses (`proposed`, `approved`, `rejected`, `executed`, `failed`).
- Supports restoring previous plans and rolling back newer commands via undo history.

---

## 3. Implementation Breakdown

### 3.1 Backend Architecture (`backend/app/services/ai_editor_service.py` & `backend/app/api/v1/timeline.py`)
1. **Ollama Client & Prompt Engine:**
   - Add structured LLM invocation via `httpx` or `urllib` to local Ollama with timeout safeguards (5.0s max).
   - System prompt detailing timeline anatomy, available tracks, clips, candidates, transcripts, and exact JSON output schema for `AIEditingPlan`.
   - Fallback parser matching:
     - Montage / Teaser assembly ("assemble", "teaser", "montage", "highlights", "create short")
     - Silence / pacing trimming ("silence", "trim", "shorten", "padding")
     - Split operations ("split", "cut at playhead")
     - Text overlays ("text", "title", "caption", "overlay")
     - Audio adjustments ("mute", "volume", "louder", "quieter")
     - Deletions ("delete", "remove") with safety warnings
     - Dialogue / informational queries ("what", "who", "where", "find", "?")
2. **Deterministic Plan Executor:**
   - Validates operations against current timeline revision.
   - Maps operations to `TimelineCommandService`: `insert_clip`, `move_clip`, `trim_clip`, `split_clip`, `delete_clip`, `update_clip_props`, `add_text_overlay`.
   - Records execution status and timestamps.
3. **API Endpoints:**
   - Verified and reinforced:
     - `GET /api/v1/timelines/{id}/ai/conversation`
     - `POST /api/v1/timelines/{id}/ai/messages`
     - `GET /api/v1/timelines/{id}/ai/plans/{plan_id}`
     - `POST /api/v1/timelines/{id}/ai/plans/{plan_id}/approve`
     - `POST /api/v1/timelines/{id}/ai/plans/{plan_id}/reject`
     - `GET /api/v1/timelines/{id}/ai/plans`
     - `POST /api/v1/timelines/{id}/ai/plans/{plan_id}/restore`

### 3.2 Frontend Architecture (`frontend/src/features/timeline/TimelineEditor.tsx`)
1. **AI Assistant Workspace Drawer:**
   - Tab switcher between "Clip Inspector" and "AI Assistant".
   - Unread indicator / plan status badge.
2. **Interactive Chat & Plan Review Card:**
   - Chat log displaying user messages and AI responses with timestamp and role badges.
   - Proposed Plan Review Card:
     * Distinctive styling (blue/indigo accent card).
     * Explanation and rationale.
     * Operations list with typed badges (`INSERT_CLIP`, `SPLIT_CLIP`, `ADD_TEXT_OVERLAY`, etc.).
     * Prominent Safety Warnings container (amber/red alert).
     * Action buttons: "Approve & Execute" (green button) and "Reject" (neutral button).
     * Status indicator for executed or rejected plans.
3. **Quick Prompt Pills:**
   - 1-click prompt triggers: "Assemble teaser from highlights", "Split clip at playhead", "Add text overlay 'Must Watch!'", "Tighten clip pacing".
4. **Plan Version History Drawer:**
   - Expandable version history drawer listing all plans, target revisions, status pills, and "Restore" action.

---

## 4. Quality Gates & Verification Matrix

| Gate | Target | Verification Tool |
|---|---|---|
| **Backend Unit & Integration Tests** | 100% pass on dedicated P2.5 suite | `backend/tests/test_p2_5_ai_video_editor.py` |
| **Backend Priority Regression** | 100% pass across P1.7–P2.5 (>110 tests) | `pytest backend/tests/test_p1_7_* ... test_p2_5_*` |
| **Frontend Unit & Component Tests** | 100% pass on dedicated P2.5 suite | `frontend/src/test/p2_5_ai_editor.test.tsx` |
| **Full Frontend Vitest Suite** | 100% pass across 37 files (>185 tests) | `npm test -- --run` |
| **TypeScript Type Safety** | 0 errors | `npx tsc --noEmit` |
| **Production Build** | Clean build without warnings/errors | `npm run build` |
| **Database Integrity** | `ok`, 0 foreign key violations | SQLite PRAGMA check |
| **Real Browser CDP Verification** | Interactive AI chat, plan approval, execution, undo/redo | Browser subagent on `http://127.0.0.1:5173` |

---

## 5. Execution Steps

1. **Phase 4.1 — Backend Enhancement:**
   - Enhance `backend/app/services/ai_editor_service.py` with Ollama API integration, schema formatting, candidate teaser assembly, silence removal detection, and robust error handling.
   - Ensure all operations cleanly map to `TimelineCommandService` and update revision state.
2. **Phase 4.2 — Dedicated Backend Tests:**
   - Author `backend/tests/test_p2_5_ai_video_editor.py` covering:
     * Conversation initialization and message flow
     * Information Q&A with transcript context
     * Montage/teaser assembly plan generation
     * Silence/pacing trimming plan generation
     * Split clip and text overlay plan generation
     * Destructive plan generation with warnings
     * User approval and deterministic command execution
     * Undo/redo verification of AI-executed commands
     * Plan rejection and restoration
     * Offline Ollama fallback resilience
3. **Phase 4.3 — Frontend Enhancement:**
   - Enhance `frontend/src/features/timeline/TimelineEditor.tsx` with enhanced AI chat drawer, operation diffs, quick prompt pills, and plan version history.
4. **Phase 4.4 — Dedicated Frontend Tests:**
   - Author `frontend/src/test/p2_5_ai_editor.test.tsx` verifying component rendering, quick pills, plan approval, and history drawer.
5. **Phase 4.5 — Full System Verification & Browser Acceptance:**
   - Execute Pytest, Vitest, TypeScript, and Vite build quality gates.
   - Run CDP browser subagent to execute live user flow on `http://127.0.0.1:5173`.
6. **Phase 4.6 — Acceptance Report & Milestone Closure:**
   - Author `docs/reports/system_acceptance/ZEZEDIT_P2_5_ACCEPTANCE_REPORT.md` and mirror to `docs/reports/priority_2/P2_5_AI_VIDEO_EDITOR_ACCEPTANCE.md`.
   - Update `docs/feature_status.md` and `docs/feature_test_checklist.md`.
