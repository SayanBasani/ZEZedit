import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ProjectsView } from '../features/projects/ProjectsView';
import { VideoEditDashboard } from '../features/videos/VideoEditDashboard';
import * as apiClient from '../services/apiClient';
import {
  BulkDeleteProjectsResponse,
  ProjectDeletionPreviewResponse,
  ProjectItem,
  MediaAssetItem,
} from '../types/projects';
import {
  BulkDeleteExportsResponse,
  BulkExportDownloadInfoResponse,
  ExportDeletionPreviewResponse,
  ExportItem,
} from '../types/exports';

vi.mock('../services/apiClient', async () => {
  const actual = await vi.importActual<typeof import('../services/apiClient')>('../services/apiClient');
  return {
    ...actual,
    fetchProjects: vi.fn(),
    createProject: vi.fn(),
    deleteProject: vi.fn(),
    bulkDeleteProjects: vi.fn(),
    previewBulkDeleteProjects: vi.fn(),
    archiveProject: vi.fn(),
    restoreProject: vi.fn(),
    fetchMediaAsset: vi.fn(),
    fetchAnalysisRuns: vi.fn(),
    fetchProjectExports: vi.fn(),
    deleteExport: vi.fn(),
    bulkDeleteExports: vi.fn(),
    previewBulkDeleteExports: vi.fn(),
    getBulkDownloadInfo: vi.fn(),
    getCrossProjectBulkDownloadInfo: vi.fn(),
    downloadExportsZip: vi.fn(),
    downloadCrossProjectExportsZip: vi.fn(),
  };
});

const mockProjects: ProjectItem[] = [
  {
    id: 'proj_alpha',
    name: 'Alpha Podcast',
    description: 'Alpha episode shorts',
    status: 'active',
    storage_subdir: 'proj_alpha',
    project_config: {},
    last_opened_at: '2026-11-26T10:00:00Z',
    archived_at: null,
    created_at: '2026-11-26T09:00:00Z',
    updated_at: '2026-11-26T10:00:00Z',
  },
  {
    id: 'proj_beta',
    name: 'Beta Gaming',
    description: 'Gameplay highlights',
    status: 'active',
    storage_subdir: 'proj_beta',
    project_config: {},
    last_opened_at: '2026-11-26T11:00:00Z',
    archived_at: null,
    created_at: '2026-11-26T09:30:00Z',
    updated_at: '2026-11-26T11:00:00Z',
  },
  {
    id: 'proj_gamma',
    name: 'Gamma Tech Review',
    description: 'Tech clips',
    status: 'active',
    storage_subdir: 'proj_gamma',
    project_config: {},
    last_opened_at: '2026-11-26T12:00:00Z',
    archived_at: null,
    created_at: '2026-11-26T09:45:00Z',
    updated_at: '2026-11-26T12:00:00Z',
  },
];

const mockProjectPreview: ProjectDeletionPreviewResponse = {
  total_selected: 2,
  selected_projects: [
    { id: 'proj_alpha', name: 'Alpha Podcast', status: 'active', created_at: '2026-11-26T09:00:00Z' },
    { id: 'proj_beta', name: 'Beta Gaming', status: 'active', created_at: '2026-11-26T09:30:00Z' },
  ],
  exclusive_exports_count: 5,
  exclusive_media_count: 3,
  shared_media_count: 2,
  shared_media_titles: ['shared_interview.mp4', 'intro_bg.mp4'],
  active_jobs_count: 0,
  can_safely_delete: true,
  warnings: ['3 source media files unique to these projects will be permanently deleted.'],
};

const mockBulkDeleteProjectsResult: BulkDeleteProjectsResponse = {
  total_deleted: 2,
  deleted_project_ids: ['proj_alpha', 'proj_beta'],
  failed_project_ids: [],
  failures: [],
  preserved_shared_resources_count: 2,
  preserved_shared_files: ['media/shared_interview.mp4', 'media/intro_bg.mp4'],
  files_removed_count: 8,
  cleanup_pending_count: 0,
};

const mockAsset: MediaAssetItem = {
  id: 'med_parent_1',
  project_id: 'proj_alpha',
  original_filename: 'interview_raw.mp4',
  storage_path: 'media/interview_raw.mp4',
  is_external: false,
  media_type: 'video',
  file_size_bytes: 104857600,
  duration_seconds: 300.0,
  width: 1920,
  height: 1080,
  fps: 30.0,
  video_codec: 'h264',
  audio_codec: 'aac',
  mime_type: 'video/mp4',
  availability_status: 'present',
  proxy_reference_path: null,
  thumbnail_reference_path: null,
  proxy_status: 'ready',
  metadata_status: 'ready',
  created_at: '2026-11-26T09:00:00Z',
  updated_at: '2026-11-26T09:00:00Z',
  metadata: {},
};

const mockExports: ExportItem[] = [
  {
    id: 'exp_101',
    project_id: 'proj_alpha',
    media_asset_id: 'med_parent_1',
    title: 'Top Highlight 1',
    target_aspect_ratio: '9:16',
    duration_seconds: 30.0,
    file_size_bytes: 15000000,
    status: 'completed',
    created_at: '2026-11-26T10:00:00Z',
    output_filename: 'highlight_1.mp4',
    output_path: 'exports/proj_alpha/highlight_1.mp4',
    error_message: null,
  },
  {
    id: 'exp_102',
    project_id: 'proj_alpha',
    media_asset_id: 'med_parent_1',
    title: 'Top Highlight 2',
    target_aspect_ratio: '9:16',
    duration_seconds: 45.0,
    file_size_bytes: 22000000,
    status: 'completed',
    created_at: '2026-11-26T10:15:00Z',
    output_filename: 'highlight_2.mp4',
    output_path: 'exports/proj_alpha/highlight_2.mp4',
    error_message: null,
  },
] as any;

const mockExportPreview: ExportDeletionPreviewResponse = {
  selected_exports: [
    {
      id: 'exp_101',
      project_id: 'proj_alpha',
      title: 'Top Highlight 1',
      status: 'completed',
      output_filename: 'highlight_1.mp4',
      file_size_bytes: 15000000,
      duration_seconds: 30.0,
    },
    {
      id: 'exp_102',
      project_id: 'proj_alpha',
      title: 'Top Highlight 2',
      status: 'completed',
      output_filename: 'highlight_2.mp4',
      file_size_bytes: 22000000,
      duration_seconds: 45.0,
    },
  ],
  total_selected: 2,
  eligible_count: 2,
  active_skipped: [],
  published_count: 1,
  published_notes: ['1 export has active or past social publication records.'],
  total_bytes_to_reclaim: 37000000,
  can_safely_delete: true,
  warnings: [],
};

const mockBulkDeleteExportsResult: BulkDeleteExportsResponse = {
  total_deleted: 2,
  deleted_export_ids: ['exp_101', 'exp_102'],
  skipped_active_export_ids: [],
  failed_export_ids: [],
  failures: [],
  files_removed_count: 2,
  total_skipped: 0,
};

const mockDownloadInfo: BulkExportDownloadInfoResponse = {
  total_requested: 2,
  ready_count: 2,
  unavailable_count: 0,
  ready_items: [
    { id: 'exp_101', title: 'Top Highlight 1', filename: 'highlight_1.mp4', size_bytes: 15000000 },
    { id: 'exp_102', title: 'Top Highlight 2', filename: 'highlight_2.mp4', size_bytes: 22000000 },
  ],
  unavailable_items: [],
  total_bytes: 37000000,
  can_download: true,
  warnings: [],
};

describe('Stage 8 Part C Phase 3: Bulk Management Suite', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchProjects).mockResolvedValue({ items: mockProjects, total: mockProjects.length } as any);
    vi.mocked(apiClient.previewBulkDeleteProjects).mockResolvedValue(mockProjectPreview);
    vi.mocked(apiClient.bulkDeleteProjects).mockResolvedValue(mockBulkDeleteProjectsResult);
    vi.mocked(apiClient.fetchMediaAsset).mockResolvedValue(mockAsset);
    vi.mocked(apiClient.fetchAnalysisRuns).mockResolvedValue([]);
    vi.mocked(apiClient.fetchProjectExports).mockResolvedValue({ items: mockExports, count: mockExports.length } as any);
    vi.mocked(apiClient.previewBulkDeleteExports).mockResolvedValue(mockExportPreview);
    vi.mocked(apiClient.bulkDeleteExports).mockResolvedValue(mockBulkDeleteExportsResult);
    vi.mocked(apiClient.getBulkDownloadInfo).mockResolvedValue(mockDownloadInfo);
    vi.mocked(apiClient.getCrossProjectBulkDownloadInfo).mockResolvedValue(mockDownloadInfo);
    vi.mocked(apiClient.downloadExportsZip).mockResolvedValue(undefined);
    vi.mocked(apiClient.downloadCrossProjectExportsZip).mockResolvedValue(undefined);
  });

  afterEach(() => {
    cleanup();
  });

  describe('Part A: Project Multi-Selection & Safe Bulk Deletion (ProjectsView)', () => {
    it('renders project list and supports multi-selection with select all / deselect all', async () => {
      render(<ProjectsView />);

      await waitFor(() => {
        expect(screen.getByText('Alpha Podcast')).toBeInTheDocument();
        expect(screen.getByText('Beta Gaming')).toBeInTheDocument();
        expect(screen.getByText('Gamma Tech Review')).toBeInTheDocument();
      });

      // Individual selection
      const selectBtns = screen.getAllByTitle(/Select project/i);
      fireEvent.click(selectBtns[0]);

      await waitFor(() => {
        expect(screen.getByText(/1 of 3 selected/i)).toBeInTheDocument();
      });

      // Click Select All Projects button
      const selectAllBtn = screen.getByRole('button', { name: /Select All Projects/i });
      fireEvent.click(selectAllBtn);

      await waitFor(() => {
        expect(screen.getByText(/3 of 3 selected/i)).toBeInTheDocument();
      });

      // Click Deselect button
      const deselectBtn = screen.getByRole('button', { name: /Deselect All/i });
      fireEvent.click(deselectBtn);

      await waitFor(() => {
        expect(screen.getByText(/0 selected/i)).toBeInTheDocument();
      });
    });

    it('opens pre-deletion preview dialog displaying impact metrics and preserved shared resources', async () => {
      render(<ProjectsView />);

      await waitFor(() => {
        expect(screen.getByText('Alpha Podcast')).toBeInTheDocument();
      });

      const selectBtns = screen.getAllByTitle(/Select project/i);
      fireEvent.click(selectBtns[0]);
      fireEvent.click(selectBtns[1]);

      await waitFor(() => {
        expect(screen.getByText(/2 of 3 selected/i)).toBeInTheDocument();
      });

      const deleteBtn = screen.getByRole('button', { name: /Delete Selected \(2\)/i });
      fireEvent.click(deleteBtn);

      await waitFor(() => {
        expect(apiClient.previewBulkDeleteProjects).toHaveBeenCalledWith(expect.arrayContaining(['proj_alpha', 'proj_beta']));
        expect(screen.getByText(/Permanently Delete 2 Projects\?/i)).toBeInTheDocument();
        // Check impact metrics
        expect(screen.getByText('5')).toBeInTheDocument(); // exclusive_exports_count
        expect(screen.getByText('3')).toBeInTheDocument(); // exclusive_media_count
        expect(screen.getByText('2')).toBeInTheDocument(); // shared_media_count
        expect(screen.getByText(/Shared Media/i)).toBeInTheDocument();
      });
    });

    it('executes safe bulk project deletion upon user confirmation and updates UI', async () => {
      render(<ProjectsView />);

      await waitFor(() => {
        expect(screen.getByText('Alpha Podcast')).toBeInTheDocument();
      });

      const selectBtns = screen.getAllByTitle(/Select project/i);
      fireEvent.click(selectBtns[0]);
      fireEvent.click(selectBtns[1]);

      await waitFor(() => {
        expect(screen.getByText(/2 of 3 selected/i)).toBeInTheDocument();
      });

      const deleteBtn = screen.getByRole('button', { name: /Delete Selected \(2\)/i });
      fireEvent.click(deleteBtn);

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /Yes, Permanently Delete 2 Projects/i })).toBeInTheDocument();
      });

      const confirmBtn = screen.getByRole('button', { name: /Yes, Permanently Delete 2 Projects/i });
      fireEvent.click(confirmBtn);

      await waitFor(() => {
        expect(apiClient.bulkDeleteProjects).toHaveBeenCalledWith(expect.arrayContaining(['proj_alpha', 'proj_beta']));
        expect(screen.getByText(/Successfully deleted 2 project/i)).toBeInTheDocument();
      });
    });
  });

  describe('Part B: Generated Videos / Exports Multi-Selection & Bulk Deletion (VideoEditDashboard)', () => {
    it('supports selecting generated video exports and displaying selection actions', async () => {
      render(<VideoEditDashboard assetId="med_parent_1" projectId="proj_alpha" onBack={vi.fn()} />);

      // Switch to rendered_videos tab
      await waitFor(() => {
        const renderedTabBtn = screen.getByRole('button', { name: /Generated Videos/i });
        fireEvent.click(renderedTabBtn);
      });

      await waitFor(() => {
        expect(screen.getByText('Top Highlight 1')).toBeInTheDocument();
        expect(screen.getByText('Top Highlight 2')).toBeInTheDocument();
      });

      // Select first export card checkbox button
      const exportSelectBtns = screen.getAllByTitle(/Select video/i);
      fireEvent.click(exportSelectBtns[0]);

      await waitFor(() => {
        expect(screen.getByText(/1 of 2 selected/i)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Download Selected \(ZIP 1\)/i })).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Delete Selected \(1\)/i })).toBeInTheDocument();
      });
    });

    it('previews export deletion and clarifies that remote social publications are preserved', async () => {
      render(<VideoEditDashboard assetId="med_parent_1" projectId="proj_alpha" onBack={vi.fn()} />);

      await waitFor(() => {
        const renderedTabBtn = screen.getByRole('button', { name: /Generated Videos/i });
        fireEvent.click(renderedTabBtn);
      });

      await waitFor(() => {
        expect(screen.getByText('Top Highlight 1')).toBeInTheDocument();
      });

      const exportSelectBtns = screen.getAllByTitle(/Select video/i);
      fireEvent.click(exportSelectBtns[0]);
      fireEvent.click(exportSelectBtns[1]);

      await waitFor(() => {
        expect(screen.getByText(/2 of 2 selected/i)).toBeInTheDocument();
      });

      const deleteSelectedBtn = screen.getByRole('button', { name: /Delete Selected \(2\)/i });
      fireEvent.click(deleteSelectedBtn);

      await waitFor(() => {
        expect(apiClient.previewBulkDeleteExports).toHaveBeenCalledWith('proj_alpha', expect.arrayContaining(['exp_101', 'exp_102']));
        expect(screen.getByText(/Delete 2 Rendered Videos\?/i)).toBeInTheDocument();
        // Notice about preserving social publications
        expect(screen.getByText(/Remote Social Publications Unaffected/i)).toBeInTheDocument();
      });

      // Confirm delete
      const confirmDeleteBtn = screen.getByRole('button', { name: /Yes, Delete 2 Videos/i });
      fireEvent.click(confirmDeleteBtn);

      await waitFor(() => {
        expect(apiClient.bulkDeleteExports).toHaveBeenCalledWith('proj_alpha', expect.arrayContaining(['exp_101', 'exp_102']));
      });
    });

    it('supports bulk download ZIP creation with pre-flight check', async () => {
      render(<VideoEditDashboard assetId="med_parent_1" projectId="proj_alpha" onBack={vi.fn()} />);

      await waitFor(() => {
        const renderedTabBtn = screen.getByRole('button', { name: /Generated Videos/i });
        fireEvent.click(renderedTabBtn);
      });

      await waitFor(() => {
        expect(screen.getByText('Top Highlight 1')).toBeInTheDocument();
      });

      const exportSelectBtns = screen.getAllByTitle(/Select video/i);
      fireEvent.click(exportSelectBtns[0]);
      fireEvent.click(exportSelectBtns[1]);

      const downloadZipBtn = screen.getByRole('button', { name: /Download Selected \(ZIP 2\)/i });
      fireEvent.click(downloadZipBtn);

      await waitFor(() => {
        expect(apiClient.getBulkDownloadInfo).toHaveBeenCalledWith('proj_alpha', expect.arrayContaining(['exp_101', 'exp_102']));
        expect(apiClient.downloadExportsZip).toHaveBeenCalledWith('proj_alpha', expect.arrayContaining(['exp_101', 'exp_102']));
      });
    });

    it('supports cross-project bulk download ZIP creation when in global/all project scope', async () => {
      render(<VideoEditDashboard assetId="med_parent_1" projectId="all" onBack={vi.fn()} />);

      await waitFor(() => {
        const renderedTabBtn = screen.getByRole('button', { name: /Generated Videos/i });
        fireEvent.click(renderedTabBtn);
      });

      await waitFor(() => {
        expect(screen.getByText('Top Highlight 1')).toBeInTheDocument();
      });

      const exportSelectBtns = screen.getAllByTitle(/Select video/i);
      fireEvent.click(exportSelectBtns[0]);
      fireEvent.click(exportSelectBtns[1]);

      const downloadZipBtn = screen.getByRole('button', { name: /Download Selected \(ZIP 2\)/i });
      fireEvent.click(downloadZipBtn);

      await waitFor(() => {
        expect(apiClient.getCrossProjectBulkDownloadInfo).toHaveBeenCalledWith(expect.arrayContaining(['exp_101', 'exp_102']));
        expect(apiClient.downloadCrossProjectExportsZip).toHaveBeenCalledWith(expect.arrayContaining(['exp_101', 'exp_102']));
      });
    });
  });
});
