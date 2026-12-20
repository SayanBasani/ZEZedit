/**
 * Shared byte-size formatting utilities used across frontend dashboards and panels.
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
