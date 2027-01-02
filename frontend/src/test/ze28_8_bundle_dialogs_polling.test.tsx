import { describe, expect, it, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import React from 'react';
import { ToastProvider } from '../components/system/ToastNotificationCenter';
import {
  FeedbackDialogProvider,
  confirmDialog,
  notifyToast,
  promptDialog,
} from '../components/system/FeedbackDialog';
import { useDebouncedValue } from '../hooks/useDebouncedValue';
import {
  DEFAULT_UPLOAD_TIMEOUT_MS,
  computeUploadTimeoutMs,
  fetchProjectExports,
} from '../services/apiClient';

describe('ZE-28.8: Upload Timeouts, Export Limits, Debounce & Non-Blocking Dialogs', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('computes bounded upload timeouts scaling with file size', () => {
    expect(computeUploadTimeoutMs(0)).toBe(DEFAULT_UPLOAD_TIMEOUT_MS);
    expect(computeUploadTimeoutMs(1024)).toBe(120_000);
    // ~64 MB at 128 KB/s floor -> ~512s
    const mid = computeUploadTimeoutMs(64 * 1024 * 1024);
    expect(mid).toBeGreaterThanOrEqual(500_000);
    expect(mid).toBeLessThanOrEqual(1_800_000);
    // Huge file clamped to 30m ceiling
    expect(computeUploadTimeoutMs(5 * 1024 * 1024 * 1024)).toBe(1_800_000);
    // Explicit override honored
    expect(computeUploadTimeoutMs(1024, 45_000)).toBe(45_000);
  });

  it('defaults fetchProjectExports limit to 200 when omitted and preserves explicit limit', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async () =>
      new Response(JSON.stringify({ items: [], count: 0 }), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      })
    );

    await fetchProjectExports('proj_1');
    expect(String(fetchSpy.mock.calls[0][0])).toContain('limit=200');

    await fetchProjectExports('proj_1', { limit: 25 });
    expect(String(fetchSpy.mock.calls[1][0])).toContain('limit=25');
  });

  it('debounces values with useDebouncedValue', () => {
    vi.useFakeTimers();
    const Demo: React.FC<{ val: string }> = ({ val }) => {
      const debounced = useDebouncedValue(val, 200);
      return <span data-testid="debounced">{debounced}</span>;
    };

    const { rerender } = render(<Demo val="a" />);
    expect(screen.getByTestId('debounced').textContent).toBe('a');

    rerender(<Demo val="ab" />);
    expect(screen.getByTestId('debounced').textContent).toBe('a');

    act(() => {
      vi.advanceTimersByTime(199);
    });
    expect(screen.getByTestId('debounced').textContent).toBe('a');

    act(() => {
      vi.advanceTimersByTime(2);
    });
    expect(screen.getByTestId('debounced').textContent).toBe('ab');
  });

  it('renders non-blocking toast, confirm, and prompt dialogs via FeedbackDialogProvider', async () => {
    render(
      <ToastProvider>
        <FeedbackDialogProvider>
          <div>App Root</div>
        </FeedbackDialogProvider>
      </ToastProvider>
    );

    act(() => {
      notifyToast('Upload finished cleanly', 'success', 'Done');
    });
    expect(await screen.findByText('Upload finished cleanly')).toBeInTheDocument();

    let confirmResult: boolean | null = null;
    act(() => {
      void confirmDialog({
        title: 'Delete Video',
        message: 'Remove rendered file?',
        confirmLabel: 'Remove',
        destructive: true,
      }).then((res) => {
        confirmResult = res;
      });
    });
    expect(await screen.findByText('Remove rendered file?')).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('feedback-dialog-confirm'));
    await waitFor(() => expect(confirmResult).toBe(true));

    let promptResult: string | null | undefined;
    act(() => {
      void promptDialog({
        title: 'Track Name',
        message: 'Enter new track name',
        defaultValue: 'SFX',
      }).then((res) => {
        promptResult = res;
      });
    });
    const input = await screen.findByTestId('feedback-dialog-input');
    fireEvent.change(input, { target: { value: 'Music Bed' } });
    fireEvent.click(screen.getByTestId('feedback-dialog-confirm'));
    await waitFor(() => expect(promptResult).toBe('Music Bed'));
  });
});
