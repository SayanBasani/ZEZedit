import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import { SharedPollingCoordinator } from '../services/pollingCoordinator';
import { ResourceInspector } from '../components/system/ResourceInspector';
import * as apiClient from '../services/apiClient';

describe('Phase 22: Polling Coordinator, Visibility & Active-Job Gating', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => 'visible',
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
  });

  it('shares one polling subscription across multiple subscribers and stops after unmount', async () => {
    const coord = new SharedPollingCoordinator();
    const fetcher = vi.fn().mockResolvedValue({ ok: true });
    const sub1 = vi.fn();
    const sub2 = vi.fn();

    const unsub1 = coord.subscribe('shared-jobs', {
      intervalMs: 2000,
      shouldPoll: () => true,
      fetcher,
      onData: sub1,
    });
    const unsub2 = coord.subscribe('shared-jobs', {
      intervalMs: 2000,
      shouldPoll: () => true,
      fetcher,
      onData: sub2,
    });

    expect(coord.getActiveChannelCount()).toBe(1);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(sub1).toHaveBeenCalledTimes(1);
    expect(sub2).toHaveBeenCalledTimes(1);

    unsub1();
    expect(coord.getActiveChannelCount()).toBe(1);
    unsub2();
    expect(coord.getActiveChannelCount()).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(6000);
    });
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it('pauses when tab is hidden and resumes when tab becomes visible', async () => {
    let visState: 'visible' | 'hidden' = 'visible';
    Object.defineProperty(document, 'visibilityState', {
      configurable: true,
      get: () => visState,
    });

    const coord = new SharedPollingCoordinator();
    const fetcher = vi.fn().mockResolvedValue({ count: 1 });
    const onData = vi.fn();

    const unsub = coord.subscribe('vis-test', {
      intervalMs: 2000,
      pauseWhenHidden: true,
      shouldPoll: () => true,
      fetcher,
      onData,
    });

    await act(async () => {
      await vi.advanceTimersByTimeAsync(2100);
    });
    expect(fetcher).toHaveBeenCalledTimes(1);

    // Hide tab
    visState = 'hidden';
    document.dispatchEvent(new Event('visibilitychange'));

    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetcher).toHaveBeenCalledTimes(1);

    // Show tab again -> triggers refresh
    visState = 'visible';
    document.dispatchEvent(new Event('visibilitychange'));
    await act(async () => {
      await vi.advanceTimersByTimeAsync(50);
    });
    expect(fetcher).toHaveBeenCalledTimes(2);
    unsub();
  });

  it('stops polling when active jobs become false and uses bounded backoff / permanent 4xx stop', async () => {
    const coord = new SharedPollingCoordinator();
    let active = true;
    const fetcher = vi
      .fn()
      .mockRejectedValueOnce(new Error('503 Service Unavailable'))
      .mockResolvedValueOnce({ done: true });
    const onData = vi.fn();

    const unsub = coord.subscribe('backoff-test', {
      intervalMs: 1000,
      maxBackoffMs: 4000,
      shouldPoll: () => active,
      fetcher,
      onData,
    });

    // First tick at 1000ms -> transient 503 failure -> backs off to 2000ms
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1050);
    });
    expect(fetcher).toHaveBeenCalledTimes(1);

    // At +1000ms (total 2050ms) should NOT have fired yet due to 2000ms backoff
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000);
    });
    expect(fetcher).toHaveBeenCalledTimes(1);

    // At +1100ms (past 2000ms backoff) fires and succeeds
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
    });
    expect(fetcher).toHaveBeenCalledTimes(2);
    expect(onData).toHaveBeenCalledWith({ done: true });

    // Mark completed -> no active jobs -> stops polling
    active = false;
    coord.reconcile('backoff-test');
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000);
    });
    expect(fetcher).toHaveBeenCalledTimes(2);
    unsub();

    // Permanent 4xx stops retries forever
    const permFetcher = vi.fn().mockRejectedValue(Object.assign(new Error('Not Found'), { status: 404 }));
    const unsubPerm = coord.subscribe('perm-404', {
      intervalMs: 500,
      shouldPoll: () => true,
      fetcher: permFetcher,
      onData: vi.fn(),
    });
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000);
    });
    expect(permFetcher).toHaveBeenCalledTimes(1);
    unsubPerm();
  });

  it('ResourceInspector fetches once on mount and does not poll while popover is closed', async () => {
    const spy = vi.spyOn(apiClient, 'fetchSystemResources').mockResolvedValue({
      cpu_percent: 12.5,
      process_cpu_percent: 1.2,
      cpu_count_logical: 12,
      cpu_count_physical: 10,
      memory_total_mb: 20480,
      memory_available_mb: 12000,
      memory_used_mb: 8480,
      memory_percent: 42.0,
      process_memory_rss_mb: 295.0,
      process_memory_vms_mb: 512.0,
      active_workers: 0,
      pending_jobs: 0,
      max_concurrent_jobs: 2,
      execution_mode: 'cpu_only',
      timestamp: new Date().toISOString(),
    });

    const { unmount } = render(<ResourceInspector />);
    await act(async () => {
      await vi.advanceTimersByTimeAsync(100);
    });
    expect(spy).toHaveBeenCalledTimes(1);
    expect(screen.getByText('13%')).toBeInTheDocument();

    // Advance 30s while popover is closed -> zero additional polling calls
    await act(async () => {
      await vi.advanceTimersByTimeAsync(30000);
    });
    expect(spy).toHaveBeenCalledTimes(1);
    unmount();
  });
});
