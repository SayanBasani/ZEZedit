# ZEZEdit 2.0 — YT-04.1: Controlled Test Video Selection & YouTube Metadata Quality Refinement

**Date:** 2026-12-02  
**Repository:** `D:\ZezEdit`  
**Mode:** Read-only inspection & metadata refinement. **Zero uploads, zero DB modifications, zero OAuth changes.**

---

## 1. Verified Technical Properties of Both Video Candidates

| Property | Candidate A (`exp_48f5d3b79999`) | Candidate B (`exp_5625183694e3`) |
| :--- | :--- | :--- |
| **File Path** | `D:\ZezEdit\storage\exports\default\What_are_you_talking_about__bro_1x1_b79999.mp4` | `D:\ZezEdit\storage\exports\default\Thanks_for_the_tip_9x16_3694e3.mp4` |
| **Exists & Readable** | Yes | Yes |
| **File Size** | `2,719,292` bytes (~2.59 MiB) | `3,762,361` bytes (~3.59 MiB) |
| **Duration** | `15.133s` | `18.933s` |
| **Resolution / Aspect** | `1080x1080` (`1:1`) | `1080x1920` (`9:16` vertical Shorts) |
| **Frame Rate** | `30 fps` (`30/1`) | `30 fps` (`30/1`) |
| **Video / Audio Codecs** | `h264` / `aac` (`48000 Hz`, MP4) | `h264` / `aac` (`48000 Hz`, MP4) |
| **SHA-256** | `8e7f7428ddce87693bae4cdd6c1b759535b588290dd896a0d9b5a47440459eb0` | `d571aa1d471654e5db8f2611c67f5a9022c208d6b090e62f91b36b93916a43fb` |
| **Privacy / Sensitive Info** | None (public GTA VI game cutscene) | None (public GTA VI game cutscene; contains 1 mild profanity word) |

---

## 2. Recommended Test Candidate & Reasons

**Recommended:** **`exp_5625183694e3` (`Thanks_for_the_tip_9x16_3694e3.mp4`)**
1. **True `9:16` (`1080x1920`) Vertical Shorts Format:** Matches YouTube Shorts native vertical aspect ratio, whereas `exp_48f5d3b79999` is `1:1`.
2. **Accurate Speech Recognition:** Visual & transcript inspection confirms `exp_5625183694e3` has accurate English dialogue (`"Thanks for the tip."`, `"Okay, I think we're good."`, `"I'm Jason. Who's he?"`), whereas `exp_48f5d3b79999` has garbled Whisper transcription (`"extra box"` instead of `"extra bodies"`, `"courtes"`).
3. **Clear Subject Identity:** Visual frame inspection confirms a Grand Theft Auto VI night car cutscene featuring **Jason** (matching the burned-in subtitle `"Okay, I think we're good."` and `"I'm Jason."`).

---

## 3. Transcript Quality Assessment

- **`exp_48f5d3b79999`:** **Unreliable.** Whisper garbled `"If you need any extra bodies"` into `"We need any extra box"` and produced non-words (`"courtes"`). Not suitable for a public-facing description.
- **`exp_5625183694e3`:** **Mostly accurate English.** Dialogue (`"Thanks for the tip."`, `"Thank you very much. I'm gonna get out of here so you can go to bed."`, `"I'm Jason. Who's he?"`) aligns with the visual frames. Contains `"You fucking kidding me?"` at `679.8s`. Rather than pasting raw dialogue verbatim, a concise editorial summary is recommended for the description.
- **Language Tag Bug Identified:** Both clips inherited `language: "hi"` from the 9.75-hour source livestream (`med_f7f5c9703d99`) even though the spoken cutscene dialogue in both clips is **English (`en`)**.

---

## 4. Three Improved Title Alternatives (for `exp_5625183694e3`)

1. **`GTA VI Cutscene: I'm Jason (Night Car Scene)`** (44 chars) — *Relevant:* Identifies the game (`GTA VI`), character (`Jason`), and visual setting (`Night Car Scene`) supported by frame inspection.
2. **`Jason in GTA VI — 'Thanks for the Tip' Cutscene Clip`** (52 chars) — *Relevant:* Uses the actual opening dialogue hook and character name without clickbait.
3. **`Late Night Escape in GTA VI: Jason Cutscene Short`** (49 chars) — *Relevant:* Accurately frames the Short format and cutscene action (`"I'm gonna get out of here"`).

---

## 5. Recommended Description (144 / 5,000 UTF-8 bytes)

```text
Short 9:16 cutscene clip from Grand Theft Auto VI featuring Jason during a late-night car scene.

Edited with ZEZEdit 2.0.

#GTAVI #GTA6 #Shorts
```

---

## 6. Relevant Tags (6 tags, 86 / 500 serialized chars)

- `GTA VI` *(main game)*
- `GTA 6` *(common alternate spelling)*
- `Grand Theft Auto VI` *(full official title)*
- `Jason GTA 6` *(confirmed protagonist in clip)*
- `GTA VI Cutscene` *(content format)*
- `Gaming Shorts` *(YouTube category/format)*

Removed all generic/garbled transcript fragments (`need`, `any`, `extra`, `box`, `Bye`, `But`, `all`, `courtes`).

---

## 7. Language & Category Recommendation

- **Video / Title / Description Language:** **`en` (English)** — Based on actual spoken dialogue and burned-in subtitles in the clip (overriding the source livestream's `hi` metadata tag).
- **YouTube Category:** **`20` (Gaming)** — Matches the verified GTA VI game cutscene content (overriding the generic `22` People & Blogs fallback).

---

## 8. Made-for-Kids Recommendation

- **Recommended:** **`false` (`Not made for kids`)**
- **Uncertainty / User Confirmation Note:** The clip is from *Grand Theft Auto VI* (a mature-rated crime/action game) and contains 1 instance of mild profanity (`"You fucking kidding me?"`), so it is **not** directed at children (`selfDeclaredMadeForKids: false`). Please confirm this declaration before upload.

---

## 9. UTF-8 Byte & Tag-Budget Validation

Validated via `validate_platform_metadata("youtube", ...)` and `compute_youtube_tags_serialized_length`:
- **Titles 1–3:** `44`, `52`, `49` chars (≤ 100 chars) — **`valid=True`**, 0 warnings, 0 errors.
- **Description:** `144` UTF-8 bytes (≤ 5,000 bytes) — **`valid=True`**.
- **Tags:** `6` tags, `86 / 500` serialized chars (accounting for commas & quotes) — **`valid=True`**.

---

## 10. Account Connection Status & 11. Remaining Blockers

- **Account `soc_5b2f9a345686` (`Sayan Basani`, `UCFKQqySE0G7TNu8n63ZlaDA`):** Access token remains **expired** (`2026-11-28T19:12:51.064071+00:00`). User has not yet reconnected via **ZEZEdit → Social Accounts**.
- **Remaining Blockers:**
  1. User must reconnect/validate `soc_5b2f9a345686` in **ZEZEdit → Social Accounts**.
  2. User must review and approve the proposed `private` test upload details above before YT-05 can run.

---

## 12. Exact Test Commands & Results

- `D:\ZezEdit\backend\.venv\Scripts\python.exe inspect_yt04_1.py` (temporary inspection script, removed after run) — **Exit code `0`**: verified `ffprobe`, SHA-256, `EvidenceExtractor` transcripts, extracted 4 frames, and confirmed `soc_5b2f9a345686` expiry.
- `D:\ZezEdit\backend\.venv\Scripts\python.exe -c "... validate_platform_metadata ..."` — **Exit code `0`**: all 3 titles, description (`144` UTF-8 bytes), and tags (`6` tags, `86/500` serialized chars) passed `valid=True` with 0 warnings/errors.
