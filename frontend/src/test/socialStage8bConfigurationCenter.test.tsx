import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { SocialConfigurationCenter } from '../features/social/SocialConfigurationCenter';
import * as apiClient from '../services/apiClient';
import { ConfigurationCenterStatusResponse, SetupGuideSection } from '../types/social';

vi.mock('../services/apiClient', () => ({
  fetchConfigurationCenterStatus: vi.fn(),
  fetchConfigurationGuides: vi.fn(),
  savePlatformCredentials: vi.fn(),
  togglePlatformConfiguration: vi.fn(),
  testPlatformConfiguration: vi.fn(),
  importCredentialsFromEnv: vi.fn(),
  removePlatformCredentials: vi.fn(),
}));

const mockStatus: ConfigurationCenterStatusResponse = {
  social_publishing_enabled: true,
  encryption_key_status: 'valid',
  encryption_key_present: true,
  encryption_key_valid: true,
  overall_status: 'ready',
  callback_url_match: true,
  has_env_credentials: true,
  env_platforms_available: ['youtube'],
  required_actions: [],
  platforms: [
    {
      platform: 'youtube',
      name: 'Google / YouTube',
      client_id: 'mock-yt-client-id.apps.googleusercontent.com',
      has_secret: true,
      is_enabled: true,
      config_source: 'database',
      validation_status: 'valid',
      dependent_accounts_count: 1,
      redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube',
      required_scopes: ['https://www.googleapis.com/auth/youtube.upload'],
      updated_at: '2026-11-26T03:00:00Z',
    },
    {
      platform: 'meta',
      name: 'Meta (Instagram & Facebook)',
      client_id: null,
      has_secret: false,
      is_enabled: false,
      config_source: 'none',
      validation_status: 'not_validated',
      dependent_accounts_count: 0,
      redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
      required_scopes: ['instagram_basic', 'pages_manage_posts'],
      updated_at: null,
    },
  ],
};

const mockGuides: SetupGuideSection[] = [
  {
    platform: 'youtube',
    title: 'Google Cloud & YouTube Data API v3 Setup Guide',
    portal_name: 'Google Cloud Console',
    portal_url: 'https://console.cloud.google.com/',
    redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube',
    scopes: ['https://www.googleapis.com/auth/youtube.upload'],
    steps: [
      {
        step_number: 1,
        title: 'Create or Select a Google Cloud Project',
        instructions: 'Log in to Google Cloud Console and create a project.',
      },
    ],
    common_errors: [],
  },
  {
    platform: 'meta',
    title: 'Meta for Developers (Instagram & Facebook) Setup Guide',
    portal_name: 'Meta for Developers',
    portal_url: 'https://developers.facebook.com/',
    redirect_uri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
    scopes: ['instagram_basic'],
    steps: [
      {
        step_number: 1,
        title: 'Create a Meta Developer App',
        instructions: 'Log in to Meta for Developers and create an app.',
      },
    ],
    common_errors: [],
  },
];

describe('Stage 8B: SocialConfigurationCenter Component', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(apiClient.fetchConfigurationCenterStatus).mockResolvedValue(mockStatus);
    vi.mocked(apiClient.fetchConfigurationGuides).mockResolvedValue(mockGuides);
  });

  it('renders configuration center with platform cards, health banner, and setup guides', async () => {
    render(<SocialConfigurationCenter />);

    expect(screen.getByText('Social Platform Configuration Center')).toBeInTheDocument();

    await waitFor(() => {
      expect(screen.getByText('System Configuration Health')).toBeInTheDocument();
      expect(screen.getAllByText('Google / YouTube').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Meta (Instagram & Facebook)').length).toBeGreaterThan(0);
      expect(screen.getByText('Developer Setup Instructions')).toBeInTheDocument();
    });

    // Check that secret is indicated as configured but never exposed
    expect(screen.getByText('Configured (Encrypted)')).toBeInTheDocument();
    expect(screen.queryByText('super-secret')).not.toBeInTheDocument();

    // Check client ID is visible
    expect(screen.getByText('mock-yt-client-id.apps.googleusercontent.com')).toBeInTheDocument();
  });

  it('opens edit modal and saves updated credentials', async () => {
    vi.mocked(apiClient.savePlatformCredentials).mockResolvedValue({
      ...mockStatus.platforms[0],
      client_id: 'new-client-id.apps.googleusercontent.com',
    });

    render(<SocialConfigurationCenter />);

    await waitFor(() => {
      expect(screen.getByText('Edit Credentials')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Edit Credentials'));

    expect(screen.getByText('Update Google / YouTube Credentials')).toBeInTheDocument();

    const idInput = screen.getByPlaceholderText('123456789-abc.apps.googleusercontent.com');
    fireEvent.change(idInput, { target: { value: 'new-client-id.apps.googleusercontent.com' } });

    fireEvent.click(screen.getByText('Save Credentials'));

    await waitFor(() => {
      expect(apiClient.savePlatformCredentials).toHaveBeenCalledWith('youtube', {
        client_id: 'new-client-id.apps.googleusercontent.com',
        client_secret: undefined,
      });
    });
  });

  it('handles testing configuration with validation feedback', async () => {
    vi.mocked(apiClient.testPlatformConfiguration).mockResolvedValue({
      platform: 'youtube',
      status: 'valid',
      message: 'Configuration is valid and ready for OAuth connection.',
      checks: { client_id: true, secret: true },
      last_validated_at: '2026-11-26T03:00:00Z',
    });

    render(<SocialConfigurationCenter />);

    await waitFor(() => {
      expect(screen.getByText('Test')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Test'));

    await waitFor(() => {
      expect(apiClient.testPlatformConfiguration).toHaveBeenCalledWith('youtube');
    });
  });

  it('opens import from .env modal and triggers import', async () => {
    vi.mocked(apiClient.importCredentialsFromEnv).mockResolvedValue({
      imported_platforms: ['youtube'],
      conflicts: [],
      skipped_platforms: ['meta'],
      message: 'Successfully imported youtube credentials from .env into encrypted storage.',
    });

    render(<SocialConfigurationCenter />);

    await waitFor(() => {
      expect(screen.getByText('Import from .env')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByText('Import from .env'));

    expect(screen.getByText('Start Import')).toBeInTheDocument();

    fireEvent.click(screen.getByText('Start Import'));

    await waitFor(() => {
      expect(apiClient.importCredentialsFromEnv).toHaveBeenCalledWith({ overwrite: false });
    });
  });
});
