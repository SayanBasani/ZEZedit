import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { AnalysisLogsPanel } from '../features/videos/AnalysisLogsPanel';
import type { AnalysisRunItem } from '../types/analysis';

const mockRun: AnalysisRunItem = {
  id: 'run_ze29_1',
  media_asset_id: 'med_123',
  project_id: 'proj_1',
  status: 'completed',
  profile: 'balanced',
  progress_pct: 100,
  current_stage: 'completed',
  created_at: '2026-12-28T10:00:00Z',
  updated_at: '2026-12-28T10:01:00Z',
  stage_details: {
    stage: 'completed',
    elapsed_seconds: 12.45,
    stage_timings_sec: {
      extracting_metadata: 0.42,
      transcribing_speech: 4.18,
      detecting_scenes: 3.1,
    },
    warnings: ['Container eng tag ignored; using audio probe.'],
    anime_action_telemetry: {
      flash_count: 14,
      burst_count: 22,
      audio_impact_count: 48,
    },
  },
};

describe('AnalysisLogsPanel (ZE-29.1)', () => {
  it('renders collapsed by default and expands into a fixed-height scrollable drawer', () => {
    render(<AnalysisLogsPanel latestRun={mockRun} />);

    const toggle = screen.getByTestId('analysis-logs-toggle');
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('analysis-logs-scroll-body')).toBeNull();

    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');

    const scrollBody = screen.getByTestId('analysis-logs-scroll-body');
    expect(scrollBody.className).toContain('max-h-64');
    expect(scrollBody.className).toContain('overflow-y-auto');
    expect(scrollBody.textContent).toContain('transcribing speech');
    expect(scrollBody.textContent).toContain('4.18s');
    expect(scrollBody.textContent).toContain('flashes: 14, bursts: 22, 50ms impacts: 48');
    expect(scrollBody.textContent).toContain('Container eng tag ignored');

    // Filter to issues only
    fireEvent.click(screen.getByRole('button', { name: 'issues' }));
    expect(scrollBody.textContent).toContain('Container eng tag ignored');
    expect(scrollBody.textContent).not.toContain('transcribing speech');

    // Filter to timings only
    fireEvent.click(screen.getByRole('button', { name: 'timings' }));
    expect(scrollBody.textContent).toContain('extracting metadata');
    expect(scrollBody.textContent).not.toContain('Container eng tag ignored');

    // Collapse back
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('analysis-logs-scroll-body')).toBeNull();
  });
});
