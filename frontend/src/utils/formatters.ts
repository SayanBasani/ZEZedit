/**
 * Shared formatting helpers used across ZezEdit dashboards, timelines, and studio controls.
 */

const BINARY_SIZE_UNITS = ['B', 'KB', 'MB', 'GB', 'TB'] as const;

export function formatBinaryBytes(
  bytes?: number | null,
  decimals = 1,
  trimTrailingZero = false,
): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes) || bytes <= 0) {
    return '0 B';
  }
  const idx = Math.min(
    Math.floor(Math.log(bytes) / Math.log(1024)),
    BINARY_SIZE_UNITS.length - 1,
  );
  if (idx < 0) return '0 B';
  const scaled = (bytes / Math.pow(1024, idx)).toFixed(Math.max(0, decimals));
  const value = trimTrailingZero ? String(parseFloat(scaled)) : scaled;
  return `${value} ${BINARY_SIZE_UNITS[idx]}`;
}

export function formatOptionalBytes(bytes?: number | null, missingLabel = 'Unknown'): string {
  if (bytes === null || bytes === undefined || !Number.isFinite(bytes)) {
    return missingLabel;
  }
  return formatBinaryBytes(bytes, 2);
}

/**
 * Convert snake_case / kebab-case API tokens into readable Title Case labels for the UI.
 */
export function humanizeToken(token?: string | null): string {
  if (!token) return '';
  return token
    .replace(/[_-]+/g, ' ')
    .trim()
    .replace(/\b\w/g, (ch) => ch.toUpperCase());
}

/**
 * Compact human duration summary (e.g. "0s", "24s", "4m", "1h 12m").
 */
export function formatCompactDuration(seconds?: number | null): string {
  if (!seconds || !Number.isFinite(seconds) || seconds <= 0) return '0s';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  if (h > 0) return `${h}h ${m}m`;
  return `${m}m`;
}

/**
 * MM:SS clock string for player and timeline displays.
 */
export function formatClockDuration(seconds?: number | null): string {
  if (!seconds || !Number.isFinite(seconds) || seconds < 0) return '0:00';
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, '0')}`;
}

/**
 * Zero-padded MM:SS clock string (e.g. "00:00", "03:07").
 */
export function formatClockPadded(seconds?: number | null): string {
  if (!seconds || !Number.isFinite(seconds) || seconds < 0) return '00:00';
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
}

/**
 * Re-export aliases so existing call sites stay concise without local wrapper boilerplate.
 */
export const formatBytes = (bytes?: number | null): string => formatBinaryBytes(bytes, 1);
export const formatBytesDetailed = (bytes?: number | null): string => formatBinaryBytes(bytes, 2);
