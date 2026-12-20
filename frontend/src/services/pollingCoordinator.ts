import { useEffect, useState } from 'react';

export function isPageVisible(): boolean {
  if (typeof document === 'undefined' || typeof document.visibilityState === 'undefined') {
    return true;
  }
  return document.visibilityState !== 'hidden';
}

export function usePageVisibility(): boolean {
  const [visible, setVisible] = useState<boolean>(() => isPageVisible());

  useEffect(() => {
    if (typeof document === 'undefined') return;
    const onVisibilityChange = () => {
      setVisible(isPageVisible());
    };
    document.addEventListener('visibilitychange', onVisibilityChange);
    return () => {
      document.removeEventListener('visibilitychange', onVisibilityChange);
    };
  }, []);

  return visible;
}

export function isPermanentHttpError(err: unknown): boolean {
  if (!err || typeof err !== 'object') return false;
  const maybeStatus =
    (err as { status?: number; statusCode?: number }).status ??
    (err as { statusCode?: number }).statusCode;
  if (typeof maybeStatus === 'number') {
    return maybeStatus >= 400 && maybeStatus < 500 && maybeStatus !== 408 && maybeStatus !== 429;
  }
  const msg = err instanceof Error ? err.message : String(err);
  return /\b(400|401|403|404|410|422)\b/.test(msg);
}

export interface PollerOptions<T> {
  intervalMs: number;
  maxBackoffMs?: number;
  pauseWhenHidden?: boolean;
  shouldPoll: () => boolean;
  fetcher: (signal: AbortSignal) => Promise<T>;
  onData: (data: T) => void;
  onError?: (err: unknown, consecutiveFailures: number) => void;
}

interface ChannelState<T> {
  subscribers: Set<(data: T) => void>;
  timer: ReturnType<typeof setTimeout> | null;
  controller: AbortController | null;
  inFlight: boolean;
  seq: number;
  consecutiveFailures: number;
  permanentlyStopped: boolean;
  lastFetchedAt: number;
  options: PollerOptions<T>;
}

/**
 * Shared reference-counted polling coordinator (Phase 22).
 * - Ensures at most one active polling loop per resource key.
 * - Pauses when the browser tab is hidden (`visibilitychange`).
 * - Stops scheduling ticks when `shouldPoll()` returns false.
 * - Uses bounded exponential backoff for transient errors and stops on permanent 4xx.
 * - Cancels in-flight requests via `AbortController` and guards against stale responses.
 */
export class SharedPollingCoordinator {
  private channels = new Map<string, ChannelState<unknown>>();
  private visibilityBound = false;

  private ensureVisibilityListener() {
    if (this.visibilityBound || typeof document === 'undefined') return;
    this.visibilityBound = true;
    document.addEventListener('visibilitychange', () => {
      if (isPageVisible()) {
        for (const key of this.channels.keys()) {
          const ch = this.channels.get(key);
          if (!ch || ch.subscribers.size === 0) continue;
          if (!ch.permanentlyStopped && ch.options.shouldPoll()) {
            this.scheduleNext(key, 0);
          }
        }
      } else {
        for (const ch of this.channels.values()) {
          if (ch.options.pauseWhenHidden !== false && ch.timer !== null) {
            clearTimeout(ch.timer);
            ch.timer = null;
          }
        }
      }
    });
  }

  subscribe<T>(
    key: string,
    options: PollerOptions<T>,
    immediate = false,
  ): () => void {
    this.ensureVisibilityListener();
    let ch = this.channels.get(key) as ChannelState<T> | undefined;
    if (!ch) {
      ch = {
        subscribers: new Set(),
        timer: null,
        controller: null,
        inFlight: false,
        seq: 0,
        consecutiveFailures: 0,
        permanentlyStopped: false,
        lastFetchedAt: 0,
        options,
      };
      this.channels.set(key, ch as ChannelState<unknown>);
    } else {
      ch.options = options;
    }

    ch.subscribers.add(options.onData);

    if (immediate) {
      void this.trigger(key);
    } else if (ch.options.shouldPoll() && (!ch.options.pauseWhenHidden || isPageVisible())) {
      this.scheduleNext(key, ch.options.intervalMs);
    }

    return () => {
      const current = this.channels.get(key) as ChannelState<T> | undefined;
      if (!current) return;
      current.subscribers.delete(options.onData);
      if (current.subscribers.size === 0) {
        if (current.timer !== null) {
          clearTimeout(current.timer);
          current.timer = null;
        }
        if (current.controller) {
          current.controller.abort();
          current.controller = null;
        }
        this.channels.delete(key);
      }
    };
  }

  reconcile(key: string): void {
    const ch = this.channels.get(key);
    if (!ch || ch.subscribers.size === 0) return;
    if (ch.permanentlyStopped) return;
    if (ch.options.pauseWhenHidden !== false && !isPageVisible()) {
      if (ch.timer !== null) {
        clearTimeout(ch.timer);
        ch.timer = null;
      }
      return;
    }
    if (!ch.options.shouldPoll()) {
      if (ch.timer !== null) {
        clearTimeout(ch.timer);
        ch.timer = null;
      }
      return;
    }
    if (ch.timer === null && !ch.inFlight) {
      this.scheduleNext(key, ch.options.intervalMs);
    }
  }

  async trigger(key: string): Promise<void> {
    const ch = this.channels.get(key);
    if (!ch || ch.subscribers.size === 0 || ch.permanentlyStopped) return;
    if (ch.timer !== null) {
      clearTimeout(ch.timer);
      ch.timer = null;
    }
    if (ch.inFlight) return;

    ch.inFlight = true;
    const reqSeq = ++ch.seq;
    const controller = new AbortController();
    ch.controller = controller;

    try {
      const data = await ch.options.fetcher(controller.signal);
      if (reqSeq !== ch.seq || ch.subscribers.size === 0) return;
      ch.consecutiveFailures = 0;
      ch.lastFetchedAt = Date.now();
      for (const cb of Array.from(ch.subscribers)) {
        cb(data);
      }
    } catch (err) {
      if (controller.signal.aborted) return;
      if (isPermanentHttpError(err)) {
        ch.permanentlyStopped = true;
      } else {
        ch.consecutiveFailures += 1;
      }
      ch.options.onError?.(err, ch.consecutiveFailures);
    } finally {
      ch.inFlight = false;
      if (ch.controller === controller) {
        ch.controller = null;
      }
      if (
        ch.subscribers.size > 0 &&
        !ch.permanentlyStopped &&
        ch.options.shouldPoll() &&
        (ch.options.pauseWhenHidden === false || isPageVisible())
      ) {
        const maxBackoff = ch.options.maxBackoffMs ?? 60000;
        const delay =
          ch.consecutiveFailures > 0
            ? Math.min(maxBackoff, ch.options.intervalMs * Math.pow(2, ch.consecutiveFailures))
            : ch.options.intervalMs;
        this.scheduleNext(key, delay);
      }
    }
  }

  private scheduleNext(key: string, delayMs: number): void {
    const ch = this.channels.get(key);
    if (!ch || ch.subscribers.size === 0 || ch.permanentlyStopped) return;
    if (ch.timer !== null) {
      clearTimeout(ch.timer);
    }
    ch.timer = setTimeout(() => {
      const current = this.channels.get(key);
      if (!current) return;
      current.timer = null;
      if (
        current.subscribers.size > 0 &&
        !current.permanentlyStopped &&
        current.options.shouldPoll() &&
        (current.options.pauseWhenHidden === false || isPageVisible())
      ) {
        void this.trigger(key);
      }
    }, Math.max(0, delayMs));
  }

  getActiveChannelCount(): number {
    return this.channels.size;
  }
}

export const sharedPollingCoordinator = new SharedPollingCoordinator();
