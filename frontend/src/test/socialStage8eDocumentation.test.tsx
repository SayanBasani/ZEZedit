import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import {
  getPlatformGuide,
  listPlatformGuides,
  registerPlatformGuide,
  PlatformGuide,
} from '../features/social/docs/platformGuidesData';
import { PlatformSetupGuideModal } from '../features/social/PlatformSetupGuideModal';
import { SocialAccountsPage } from '../features/social/SocialAccountsPage';
import { DocumentationView } from '../features/docs/DocumentationView';
import * as apiClient from '../services/apiClient';

vi.mock('../services/apiClient', () => ({
  fetchSocialPlatforms: vi.fn(),
  fetchSocialAccounts: vi.fn(),
  fetchSocialTroubleshooting: vi.fn(),
  disconnectSocialAccount: vi.fn(),
  updateSocialAccount: vi.fn(),
  validateSocialAccount: vi.fn(),
  fetchDocCategories: vi.fn(),
  fetchDocArticles: vi.fn(),
  fetchDocArticleDetail: vi.fn(),
}));

describe('Stage 8E: Social Platform Documentation & Guided Onboarding', () => {
  beforeEach(() => {
    vi.clearAllMocks();

    // Mock clipboard API
    Object.assign(navigator, {
      clipboard: {
        writeText: vi.fn().mockImplementation(() => Promise.resolve()),
      },
    });
  });

  describe('1. Platform Guides Data Registry', () => {
    it('provides comprehensive, valid guides for youtube, instagram, and facebook', () => {
      const guides = listPlatformGuides();
      expect(guides.length).toBeGreaterThanOrEqual(3);

      const yt = getPlatformGuide('youtube');
      expect(yt).toBeDefined();
      expect(yt?.id).toBe('youtube');
      expect(yt?.name).toBe('YouTube Shorts');
      expect(yt?.redirectUri).toBe('http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube');
      expect(yt?.requiredScopes.some((s) => s.name === 'https://www.googleapis.com/auth/youtube.upload')).toBe(true);
      expect(yt?.developerSteps.length).toBeGreaterThanOrEqual(5);
      expect(yt?.troubleshooting.length).toBeGreaterThanOrEqual(3);
      expect(yt?.finalChecklist.length).toBeGreaterThanOrEqual(3);

      const ig = getPlatformGuide('instagram');
      expect(ig).toBeDefined();
      expect(ig?.id).toBe('instagram');
      expect(ig?.name).toBe('Instagram Reels');
      expect(ig?.redirectUri).toBe('http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram');
      expect(ig?.requiredScopes.some((s) => s.name === 'instagram_basic')).toBe(true);
      expect(ig?.requiredScopes.some((s) => s.name === 'instagram_content_publish')).toBe(true);

      const fb = getPlatformGuide('facebook');
      expect(fb).toBeDefined();
      expect(fb?.id).toBe('facebook');
      expect(fb?.name).toBe('Facebook Reels');
      expect(fb?.redirectUri).toBe('http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook');
      expect(fb?.requiredScopes.some((s) => s.name === 'pages_show_list')).toBe(true);
      expect(fb?.requiredScopes.some((s) => s.name === 'publish_video')).toBe(true);
    });

    it('supports extensible registration of future social platforms', () => {
      const customGuide: PlatformGuide = {
        id: 'custom_network',
        name: 'Custom Network',
        icon: 'globe',
        tagline: 'Custom video network setup',
        verifiedDate: '2026-11-26',
        overview: 'Custom network overview',
        audienceExplanation: 'Creator instructions',
        architectureRoles: [
          {
            item: 'App ID',
            purpose: 'Identifies app',
            configuredBy: 'Application owner/developer',
            secret: false,
          },
        ],
        prerequisites: [
          {
            id: 'prereq_custom',
            label: 'Custom dev account',
            required: true,
            hint: 'Account hint',
          },
        ],
        developerSteps: [
          {
            id: 'step_dev_1',
            stepNumber: 1,
            title: 'Register Application',
            summary: 'Create app in developer portal',
            instructions: ['Go to developer portal', 'Click Create App'],
          },
        ],
        userSteps: [
          {
            id: 'step_user_1',
            stepNumber: 1,
            title: 'Authorize Account',
            summary: 'Click connect in studio',
            instructions: ['Click Connect', 'Approve permissions'],
          },
        ],
        troubleshooting: [
          {
            errorKey: 'err_custom',
            title: 'Invalid Callback',
            meaning: 'URI mismatch',
            likelyCause: 'URI not configured',
            pageToOpen: 'Settings',
            correctiveAction: 'Verify callback URI in settings',
            howToVerify: 'Check redirect URI',
          },
        ],
        finalChecklist: [
          {
            id: 'check_app',
            label: 'Application created',
            required: true,
            hint: 'Created custom app in portal',
          },
        ],
        redirectUri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/custom',
        requiredScopes: [
          {
            name: 'video.upload',
            purpose: 'Allows uploading videos',
            officialDocUrl: 'https://developer.custom.com',
          },
        ],
        envConfig: [],
      };

      registerPlatformGuide(customGuide);

      const retrieved = getPlatformGuide('custom_network');
      expect(retrieved).toBeDefined();
      expect(retrieved?.id).toBe('custom_network');
      expect(retrieved?.name).toBe('Custom Network');
    });
  });

  describe('2. PlatformSetupGuideModal Component', () => {
    it('renders YouTube setup guide modal with portal link, redirect URI, and steps', () => {
      render(
        <PlatformSetupGuideModal
          platformId="youtube"
          onClose={vi.fn()}
        />
      );

      expect(screen.getByText('YouTube Shorts Setup Manual')).toBeInTheDocument();
      expect(screen.getByText('http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube')).toBeInTheDocument();
      expect(screen.getByText(/Create or Select a Google Cloud Project/i)).toBeInTheDocument();

      // Click step 1 to view instructions and external portal link
      const step1Btn = screen.getByText(/Create or Select a Google Cloud Project/i);
      fireEvent.click(step1Btn);

      expect(screen.getByText(/Open Google Cloud Project Creator/i)).toBeInTheDocument();
    });

    it('copies redirect URI and scopes to clipboard upon button click', async () => {
      render(
        <PlatformSetupGuideModal
          platformId="youtube"
          onClose={vi.fn()}
        />
      );

      const copyButtons = screen.getAllByRole('button', { name: /copy/i });
      expect(copyButtons.length).toBeGreaterThan(0);

      fireEvent.click(copyButtons[0]);

      await waitFor(() => {
        expect(navigator.clipboard.writeText).toHaveBeenCalled();
      });
    });

    it('filters steps and content when search query is entered', () => {
      render(
        <PlatformSetupGuideModal
          platformId="youtube"
          onClose={vi.fn()}
        />
      );

      const searchInput = screen.getByPlaceholderText(/search steps, errors, scopes/i);
      fireEvent.change(searchInput, { target: { value: 'Resumable' } });

      // Search matches Resumable upload in steps or tagline
      expect(screen.getAllByText(/Resumable/i).length).toBeGreaterThan(0);
    });

    it('switches between tabs and updates checklist progress', () => {
      render(
        <PlatformSetupGuideModal
          platformId="youtube"
          onClose={vi.fn()}
        />
      );

      // Switch to Final Verification Checklist
      const checklistTab = screen.getByRole('button', { name: /Final Verification Checklist/i });
      fireEvent.click(checklistTab);

      expect(screen.getAllByText(/Final Verification Checklist/i).length).toBeGreaterThan(0);

      // Click first checklist item container to toggle it
      const checklistItems = screen.getAllByText(/Google Cloud Project created and selected/i);
      expect(checklistItems.length).toBeGreaterThan(0);

      fireEvent.click(checklistItems[0]);

      // Readiness percentage is rendered
      expect(screen.getByText(/Interactive Readiness/i)).toBeInTheDocument();
    });

    it('renders graceful fallback when platform is not found', () => {
      render(
        <PlatformSetupGuideModal
          platformId="non_existent_platform"
          onClose={vi.fn()}
        />
      );

      expect(screen.getByText('Documentation Not Found')).toBeInTheDocument();
      expect(screen.getByText(/No dedicated setup guide is registered for platform "non_existent_platform"/i)).toBeInTheDocument();
    });
  });

  describe('3. SocialAccountsPage Integration', async () => {
    it('opens PlatformSetupGuideModal when user clicks setup guide icon on a platform', async () => {
      vi.mocked(apiClient.fetchSocialPlatforms).mockResolvedValueOnce([
        {
          platform: 'youtube',
          name: 'YouTube',
          description: 'YouTube description',
          icon: 'youtube',
          supported: true,
          direct_api_supported: true,
          manual_fallback_supported: false,
          manual_upload_url: 'https://studio.youtube.com',
          is_connected: false,
          connected_count: 0,
          redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube',
          specs: {
            aspect_ratios: ['9:16'],
            max_duration_seconds: 60,
            max_file_size_mb: 256,
            recommended_codecs: 'h264',
            rate_limits: '10k units',
            requirements: ['Google Cloud Project'],
          },
          missing_config_fields: [],
        },
      ]);
      vi.mocked(apiClient.fetchSocialAccounts).mockResolvedValueOnce([]);
      vi.mocked(apiClient.fetchSocialTroubleshooting).mockResolvedValueOnce([]);

      render(<SocialAccountsPage />);

      await waitFor(() => {
        expect(screen.getByText('YouTube')).toBeInTheDocument();
      });

      // The guide button has title "Persistent Setup Guide"
      const guideBtn = screen.getByTitle('Persistent Setup Guide');
      fireEvent.click(guideBtn);

      await waitFor(() => {
        expect(screen.getByText('YouTube Shorts Setup Manual')).toBeInTheDocument();
      });

      // Close button
      const closeBtn = screen.getByTitle(/Close Guide/i);
      fireEvent.click(closeBtn);

      await waitFor(() => {
        expect(screen.queryByText('YouTube Shorts Setup Manual')).not.toBeInTheDocument();
      });
    });
  });

  describe('4. DocumentationView Integration', async () => {
    it('renders social publishing categories and launches interactive guide modal', async () => {
      vi.mocked(apiClient.fetchDocCategories).mockResolvedValueOnce([
        {
          id: 'social-publishing',
          name: 'Social Media Publishing',
          description: 'Official setup guides',
          article_count: 4,
        },
      ]);
      vi.mocked(apiClient.fetchDocArticles).mockResolvedValueOnce([
        {
          id: 'youtube-shorts-guide',
          title: 'YouTube Shorts: Complete Platform Setup & Channel Connection',
          category: 'social-publishing',
          summary: 'Step-by-step instructions for Google Cloud Console and YouTube Data API v3.',
          tags: ['youtube', 'shorts', 'oauth'],
          reading_time_minutes: 7,
        },
      ]);
      vi.mocked(apiClient.fetchDocArticleDetail).mockImplementation(async (id: string) => {
        if (id === 'youtube-shorts-guide') {
          return {
            id: 'youtube-shorts-guide',
            title: 'YouTube Shorts: Complete Platform Setup & Channel Connection',
            category: 'social-publishing',
            summary: 'Step-by-step instructions for Google Cloud Console and YouTube Data API v3.',
            markdown_content: '# YouTube Shorts Setup\n\nFollow these steps to connect your channel.',
            tags: ['youtube', 'shorts'],
            related_article_ids: [],
            updated_at: '2026-11-26T00:00:00Z',
          };
        }
        return {
          id: 'architecture-overview',
          title: 'Architecture Overview',
          category: 'getting-started',
          summary: 'Architecture overview',
          markdown_content: '# Architecture\n\nOverview',
          tags: ['arch'],
          related_article_ids: [],
          updated_at: '2026-11-26T00:00:00Z',
        };
      });

      render(<DocumentationView />);

      // Find and click the article in the list
      await waitFor(() => {
        expect(screen.getByText('YouTube Shorts: Complete Platform Setup & Channel Connection')).toBeInTheDocument();
      });

      const articleBtn = screen.getByText('YouTube Shorts: Complete Platform Setup & Channel Connection');
      fireEvent.click(articleBtn);

      // Check that the interactive setup assistant banner is displayed
      await waitFor(() => {
        expect(screen.getByText(/Interactive Setup Assistant & Checklist Available/i)).toBeInTheDocument();
        expect(screen.getByRole('button', { name: /Launch YouTube Guide/i })).toBeInTheDocument();
      });

      // Click Launch YouTube Guide
      const launchBtn = screen.getByRole('button', { name: /Launch YouTube Guide/i });
      fireEvent.click(launchBtn);

      await waitFor(() => {
        expect(screen.getByText('YouTube Shorts Setup Manual')).toBeInTheDocument();
      });
    });
  });
});
