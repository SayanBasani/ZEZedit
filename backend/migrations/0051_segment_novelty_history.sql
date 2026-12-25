-- Task 5.2: Persist segment-level intervals in media_generated_clips_history for anti-clone novelty
ALTER TABLE media_generated_clips_history ADD COLUMN segments_json TEXT;
