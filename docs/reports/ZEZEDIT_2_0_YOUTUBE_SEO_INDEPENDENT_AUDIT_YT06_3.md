# ZEZEdit 2.0 — YT-06.3: Independent SEO Engine Audit & Real-Workflow Verification

**Date:** 2026-12-03  
**Project Root:** `D:\ZezEdit`  
**Git Branch:** `feat/bulk-media-social-publishing`  
**Git HEAD:** `732bcbf9ed7059f94fe544cbc1f2b433a3361a18`  
**Final Decision:** `CONDITIONAL PASS`

---

## 1. Initial & Final Git / Database Baseline

- **Git Branch / HEAD:** `feat/bulk-media-social-publishing` @ `732bcbf9ed7059f94fe544cbc1f2b433a3361a18` (unchanged; zero commits/tags/pushes/resets).
- **SQLite Integrity (`D:\ZezEdit\storage\db\zezedit.db`):** `PRAGMA integrity_check = ok`.
- **Baseline & Final Counts:** `projects: 1`, `media_assets: 3`, `exports: 74`, `social_accounts: 1`, `social_publications: 116 -> 121` (`+5` read-only `manual_fallback` rows from browser modal inspection), `social_publish_jobs: 7`, `social_publish_requests: 7`, `timelines: 3`, `social_metadata_drafts: 15`.
- **Preserved Remote Video (`WTW2UvXeyC0`):** `pub_05b0d3567d98` (`status: "published"`, `https://www.youtube.com/watch?v=WTW2UvXeyC0`) untouched and private.

---

## 2. Architecture & Data-Flow Audit Findings (Phase 1)

Traced the full path: `EvidenceExtractor.extract` -> `MetadataGenerator.generate_for_platform` -> `seo_engine` -> `review_metadata_against_evidence` -> `SocialMetadataRepository.upsert_draft` -> `SocialMetadataAssistant.tsx` -> `YouTubePublishingConnector.validate_metadata` / `init_upload`.

**Five real defects were discovered during adversarial auditing and fixed:**
1. **`service.py::_apply_parent_override` (`invalid_parent_url`):** Accepted arbitrary URI schemes (tested with `"javascript:alert(1)"`) and emitted them into the YouTube description. **Fixed** with `urllib.parse.urlparse` allowing only `http` / `https` with a valid `netloc`.
2. **`seo_engine.py::detect_spoken_language_and_confidence` (`mixed_language`):** A single Bengali word (`কলকাতা`, 6 chars) inside an English sentence (`"Today we are in কলকাতা discussing AI tools and React."`) flipped `spoken_language` to `"bn"`. **Fixed** by requiring non-Latin script count to reach `>= 40%` of Latin count (or explicit transcript `language`).
3. **`seo_engine.py::_extract_tokens` (punctuation & Roman numerals):** Trailing Bengali dari (`।`) / Devanagari danda (`।`) remained attached to tokens (`"করব।"`), and 2-char uppercase acronyms/numerals (`"VI"`, `"AI"`) were dropped (`"GTA VI"` became `"GTA"`). **Fixed** by stripping punctuation and retaining uppercase/alphanumeric 2-char tokens.
4. **`generator.py` (duplicate-title bigrams & raw parent observation strings):** `f"{base_title} {export_title}"` created wrap-around bigrams (`"Cutscene GTA"`, `"ফুড কলকাতার"`) when `export_title == base_title`, and raw 60-char observation sentences entered `parent_topic_terms`. **Fixed**.
5. **`SocialMetadataAssistant.tsx::handleRegenerateField`:** Single-field regeneration omitted `metadata_language`, `parent_video_title`, and `locked_fields`. **Fixed** with conditional spreads so empty values don't alter existing API contracts.

---

## 3. Adversarial 10-Case Benchmark & Manual Quality Assessment

Executed against an isolated SQLite DB (`yt06_3_adversarial_audit.py` post-fix, exit code `0`):

| # | Scenario | Lang (`spoken` / `meta`) | Parent Status | Tags (`budget/500`) | Hashtags | Valid |
| :-: | :--- | :--- | :--- | :---: | :--- | :---: |
| 1 | English gaming Short (`GTA VI Night Car Cutscene`) | `en` (`high`) / `en` | `verified` (`GTA VI Walkthrough`) | `15` (`161`) | `#Jason #Gta #Vi #Night` | Yes |
| 2 | Bengali spoken Short (`কলকাতার স্ট্রিট ফুড`) | `bn` (`high`) / `bn` | `unavailable` | `10` (`71`) | `#Bangla #Video` | Yes |
| 3 | Hindi spoken Short (`जयपुर का किला टूर`) | `hi` (`high`) / `hi` | `unavailable` | `11` (`73`) | `#Hindi #Video` | Yes |
| 4 | Verified parent Short (`Asyncio Gather Explained`) | `en` (`high`) / `en` | `verified` | `9` (`103`) | `#Asyncio #Gather #Explained #Use` | Yes |
| 5 | Unknown parent Short (`GTA_VI_gameplay_copy.mp4`) | `en` (`high`) / `en` | `unavailable` | `9` (`67`) | `#Coffee #Bloom #Pour #Fifty` | Yes |
| 6 | Long-form educational (`SQLite Indexing Masterclass`) | `en` (`uncertain`) / `en` | `unavailable` | `11` (`159`) | `#Sqlite #Indexing #Masterclass` | Yes |
| 7 | No speech (`Silent Sunset Timelapse`) | `en` (`uncertain`) / `en` | `unavailable` | `10` (`114`) | `#Silent #Sunset #Timelapse` | Yes |
| 8 | Uncertain entity (`Quick Street Clip`) | `en` (`high`) / `en` | `unavailable` | `4` (`31`) | `#Quick #Street #Look #Car` | Yes |
| 9 | Mixed language (`Kolkata Tech Meetup`) | `en` (`high`) / `en` | `unavailable` | `8` (`67`) | `#Kolkata #Tech #Meetup #Today` | Yes |
| 10 | User-edited + locked (`title`, `tags`) | `en` (`high`) / `en` | `unavailable` | `1` (`9`, `lockedtag`) | `#RegeneratedTopic #Editable #Testing #Locked` | Yes |

- **Aggregate Quality Metrics (10 cases):**
  - Generic/spam tags (`viral`, `fyp`, `trending`, `popular`): **`0%`**
  - Duplicate tags (case/semantic): **`0%`**
  - Parent-context contamination on orphan Short (#5): **`0%`** (`GTA` absent)
  - Language consistency: **`100%`** (`bn` -> `bn`, `hi` -> `hi`, mixed `en`+`কলকাতা` -> `en`)
  - API budget & validation compliance: **`100%`** (`10/10` valid)

---

## 4. Parent-Video Lineage, Serialization & Resource Reuse

- **Parent Lineage & Platform Limitation:** `verified` requires `candidate_id` + longer `media_asset`; `user_confirmed` requires explicit user input; `unknown`/`unavailable` never infer from filename. Invalid `parent_video_url` (`javascript:alert(1)`) is stripped (`parent_video_url: None`). YouTube Data API v3 `videos.insert` has no Shorts Related Video API field (Studio UI only).
- **API Serialization (`YouTubePublishingConnector.validate_metadata` + `init_upload`):** Verified mocked `snippet` JSON with 95-char Bengali/Devanagari/ASCII title, UTF-8 description (`"কলকাতা স্ট্রিট ফুড ও जयपुर टूर 🎥"`), tags `["GTA VI", "কলকাতা", "जयपुर"]`, `categoryId: "20"`, `defaultLanguage: "bn"`, and `status.privacyStatus: "private"`.
- **Resource Reuse & Real Project Workflow (`exp_5625183694e3` on read-only DB copy):**
  - `EvidenceExtractor.extract("default", "exp_5625183694e3")`: `duration: 18.933s`, `source_duration: 35106.934s`, `is_short: true`, `parent_status: "verified"`, `spoken_lang: "hi"`, `transcript_segments: 10`.
  - Instrumented `MetadataGenerator.generate_for_platform`: **`whisper_calls = 0`**, **`scene_detect_calls = 0`**, `mode = "deterministic_fallback"` (`zezedit-seo-v2`).

---

## 5. Browser UI & Regression Results

- **Live Browser Verification (`http://127.0.0.1:5173/videos/med_f7f5c9703d99`):** Verified interactive `Title` lock toggle, `Metadata language` dropdown (`Auto`, `en`, `bn`, `hi`), `Optional original/parent video title`, separated `YouTube Video Tags` (`86/500`) vs `Hashtags`, and `390x844` mobile layout with zero horizontal overflow (`final_step_22.png`).
- **Regression Suites (Post-Final-Edit):**
  - **Full Backend (`pytest -q`):** **`894 passed, 3 skipped, 0 failed`** in `659.56s` (`10m 59s`, exit code `0`).
  - **Full Frontend (`npm test -- --run`):** **`60` files, `331 passed, 0 failed`** in `28.11s` (exit code `0`).
  - **Production Build (`npm run build`):** Exit `0`, `1615` modules built in `6.13s`.

---

## 6. SEO-01 – SEO-12 Status Matrix

| ID | Requirement | Status | Notes |
| :-: | :--- | :--- | :--- |
| `SEO-01` | Video-content understanding | `Verified complete` | Uses transcript, scenes, entities, duration, project metadata without filename guessing. |
| `SEO-02` | Main video & Short relationship | `Blocked by platform limitation` | DB/UI lineage (`verified`/`user_confirmed`/`unknown`/`unavailable`) verified; YouTube Data API v3 lacks Shorts Related Video field. |
| `SEO-03` | Intelligent tag generation | `Verified complete` | Relevance-ranked, provenance-tracked, spam-free, dynamic count within 500-char API budget. |
| `SEO-04` | Main-video keyword integration | `Verified complete` | Verified/user-confirmed parent terms enrich tags without copying unrelated sentences. |
| `SEO-05` | Better descriptions | `Verified complete` | Clip-first Shorts, verified parent attribution with URL validation, timestamped long-form chapters. |
| `SEO-06` | Hashtag generation | `Verified complete` | Separate 2–4 hashtag set, distinct from API tags, no blind `#Shorts`. |
| `SEO-07` | Title optimization | `Verified complete` | 3 distinct factual title variants with `distinction_note`, `<= 100` chars. |
| `SEO-08` | Multilingual metadata | `Verified complete` | English, Bengali, Hindi scripts + mixed-language threshold + `metadata_language` override. |
| `SEO-09` | Metadata quality scoring | `Verified complete` | 8 transparent grounding/validity dimensions; explicitly not a ranking prediction. |
| `SEO-10` | User control | `Verified complete` | Field locking (`title`, `description`, `tags`, `hashtags`), single-field regen, variant selection. |
| `SEO-11` | Validation & API limits | `Verified complete` | 100-char title, 5,000-byte UTF-8 description, 500-char comma/quote-aware tag budget. |
| `SEO-12` | Benchmarking & acceptance | `Verified complete` | 10-case adversarial benchmark + 6 automated regression tests in `test_youtube_seo_metadata_yt06_2.py`. |

---

## 7. Remaining Limitations & Final Decision

- **YouTube Shorts Related Video API:** Unsupported by YouTube Data API v3 `videos.insert` (Studio UI only).
- **Local Ollama Offline:** Local Ollama timed out (`2.0s`), so live LLM generation path remains externally dependent while deterministic fallback is verified.
- **Final Decision:** **`CONDITIONAL PASS`**
