/**
 * Reusable Social Platform Setup Documentation Architecture & Guide Registry.
 *
 * Provides beginner-friendly, step-by-step configuration manuals for:
 * 1. YouTube Shorts (Google Cloud & YouTube Data API v3)
 * 2. Instagram Reels (Meta Graph API & Professional Accounts)
 * 3. Facebook Reels (Meta Graph API & Facebook Pages)
 *
 * Supports dynamic registration for future social providers.
 */

export interface ArchitectureRole {
  item: string;
  purpose: string;
  configuredBy: 'Application owner/developer' | 'Server administrator' | 'End user' | 'ZEZEdit backend (automated)';
  secret: boolean;
}

export interface PlatformGuideStep {
  id: string;
  stepNumber: number;
  title: string;
  summary: string;
  instructions: string[];
  targetPortalName?: string;
  targetPortalUrl?: string;
  copyableValues?: { label: string; value: string; hint?: string }[];
  visualCallout?: {
    type: 'info' | 'warning' | 'tip' | 'security';
    title: string;
    text: string;
  };
}

export interface TroubleshootingItem {
  errorKey: string;
  title: string;
  meaning: string;
  likelyCause: string;
  pageToOpen: string;
  pageUrl?: string;
  correctiveAction: string;
  howToVerify: string;
}

export interface ChecklistItem {
  id: string;
  label: string;
  required: boolean;
  hint: string;
}

export interface PlatformGuide {
  id: string;
  name: string;
  icon: 'youtube' | 'instagram' | 'facebook' | 'globe';
  tagline: string;
  verifiedDate: string;
  overview: string;
  audienceExplanation: string;
  architectureRoles: ArchitectureRole[];
  prerequisites: ChecklistItem[];
  developerSteps: PlatformGuideStep[];
  userSteps: PlatformGuideStep[];
  troubleshooting: TroubleshootingItem[];
  finalChecklist: ChecklistItem[];
  redirectUri: string;
  requiredScopes: { name: string; purpose: string; officialDocUrl: string }[];
  envConfig: { key: string; purpose: string; isSecret: boolean; example: string }[];
}

// -----------------------------------------------------------------------------
// YouTube Shorts Guide
// -----------------------------------------------------------------------------

export const YOUTUBE_SHORTS_GUIDE: PlatformGuide = {
  id: 'youtube',
  name: 'YouTube Shorts',
  icon: 'youtube',
  tagline: 'Official Google OAuth 2.0 & YouTube Data API v3 Resumable Upload Guide',
  verifiedDate: '2026-11-26',
  overview:
    'This guide walks you through connecting your personal or brand YouTube channel to ZEZEdit for direct Shorts publishing. You will configure a Google Cloud project once as the developer, enable the official YouTube Data API v3, and then connect your channel securely with OAuth 2.0. No Google account passwords are ever shared with ZEZEdit.',
  audienceExplanation:
    'An ordinary content creator does NOT need to configure Google Cloud or enter developer credentials. Once the application owner configures the Client ID and Secret in ZEZEdit, any authorized YouTube creator simply clicks "Connect Channel" and signs in with Google.',
  architectureRoles: [
    {
      item: 'Google Cloud Project',
      purpose: 'Holds the application API credentials, quota, and OAuth consent screen configuration.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'YouTube Data API v3',
      purpose: 'Enables official YouTube channel query and video upload endpoints.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'OAuth Consent Configuration',
      purpose: 'Explains what permissions ZEZEdit requests (upload and read-only) to users signing in.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'OAuth Web Client ID',
      purpose: 'Public identifier that identifies ZEZEdit to Google authentication servers.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'OAuth Client Secret',
      purpose: 'Confidential server key that allows ZEZEdit backend to securely exchange OAuth codes for tokens.',
      configuredBy: 'Application owner/developer',
      secret: true,
    },
    {
      item: 'Redirect URI',
      purpose: 'Exact callback URL where Google safely returns the user with the authorization code.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Test Users',
      purpose: 'List of Google accounts permitted to log in while your Google Cloud project is in Testing Mode.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Master Encryption Key',
      purpose: 'Server-side 256-bit AES-GCM key protecting stored OAuth tokens in SQLite at rest.',
      configuredBy: 'Server administrator',
      secret: true,
    },
    {
      item: 'YouTube Channel Authorization',
      purpose: 'Grants access to a particular user channel for uploading Shorts videos.',
      configuredBy: 'End user',
      secret: false,
    },
    {
      item: 'Video Privacy Status',
      purpose: 'Controls who can watch the uploaded Short (Private, Unlisted, or Public).',
      configuredBy: 'End user',
      secret: false,
    },
  ],
  prerequisites: [
    {
      id: 'pre-google-account',
      label: 'Active Google Account',
      required: true,
      hint: 'A standard personal or Google Workspace account with YouTube channel access.',
    },
    {
      id: 'pre-gcp-access',
      label: 'Google Cloud Console Access',
      required: true,
      hint: 'Ability to create free projects at console.cloud.google.com (free tier, no billing required).',
    },
    {
      id: 'pre-yt-channel',
      label: 'Created YouTube Channel',
      required: true,
      hint: 'A YouTube channel created under your Google Account (channel handle and ID ready).',
    },
    {
      id: 'pre-enc-key',
      label: 'Server Master Encryption Key',
      required: true,
      hint: 'ZEZEDIT_SOCIAL_ENCRYPTION_KEY set on the backend server before connecting accounts.',
    },
  ],
  redirectUri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube',
  requiredScopes: [
    {
      name: 'https://www.googleapis.com/auth/youtube.upload',
      purpose: 'Allows ZEZEdit to upload Shorts videos directly to your authorized YouTube channel.',
      officialDocUrl: 'https://developers.google.com/youtube/data/guides/authentication#uploading_a_video',
    },
    {
      name: 'https://www.googleapis.com/auth/youtube.readonly',
      purpose: 'Allows ZEZEdit to list your owned channels and check transcoding/processing status.',
      officialDocUrl: 'https://developers.google.com/youtube/v3/docs/channels/list',
    },
  ],
  envConfig: [
    {
      key: 'ZEZEDIT_SOCIAL_ENCRYPTION_KEY',
      purpose: '32-byte base64 AES-256-GCM encryption key protecting tokens at rest.',
      isSecret: true,
      example: 'MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=',
    },
    {
      key: 'ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID',
      purpose: 'Optional fallback Google OAuth Client ID if not configured in the Database UI.',
      isSecret: false,
      example: '1234567890-abcdef.apps.googleusercontent.com',
    },
    {
      key: 'ZEZEDIT_SOCIAL_GOOGLE_CLIENT_SECRET',
      purpose: 'Optional fallback Google OAuth Client Secret if not configured in the Database UI.',
      isSecret: true,
      example: 'GOCSPX-abc123xyz456',
    },
  ],
  developerSteps: [
    {
      id: 'step-gcp-project',
      stepNumber: 1,
      title: 'Create or Select a Google Cloud Project',
      summary: 'Every Google developer application must live in an isolated Google Cloud project.',
      targetPortalName: 'Google Cloud Project Creator',
      targetPortalUrl: 'https://console.cloud.google.com/projectcreate',
      instructions: [
        'Open Google Cloud Console project creation page in your browser.',
        'Sign in to the Google account that manages your developer applications.',
        'Enter a recognizable Project Name, such as "ZEZEdit Local Publisher" or "My Studio Videos".',
        'Leave Organization as "No organization" (unless you are a Google Workspace administrator).',
        'Click "Create" and wait approximately 15 seconds for the project initialization to finish.',
        'Verify that your new project is actively selected in the top navigation bar project dropdown before proceeding. All subsequent steps must use this same project.',
      ],
      visualCallout: {
        type: 'info',
        title: 'Project Isolation',
        text: 'All APIs, credentials, and test users configured in subsequent steps must belong to this identical project.',
      },
    },
    {
      id: 'step-enable-api',
      stepNumber: 2,
      title: 'Enable YouTube Data API v3',
      summary: 'OAuth credentials cannot access YouTube until the YouTube Data API is explicitly activated.',
      targetPortalName: 'Google Cloud API Library — YouTube Data API v3',
      targetPortalUrl: 'https://console.cloud.google.com/apis/library/youtube.googleapis.com',
      instructions: [
        'Navigate directly to the YouTube Data API v3 product page in Google Cloud API Library.',
        'Confirm that the correct project is selected in the top bar.',
        'Click the blue "Enable" button.',
        'Wait 5–10 seconds until the API status changes to "Enabled" and the management dashboard loads.',
        'Navigate to "APIs & Services" > "Enabled APIs & services" and verify that "YouTube Data API v3" appears in the active list.',
      ],
      visualCallout: {
        type: 'warning',
        title: 'Common Trap: Service Disabled',
        text: 'Creating credentials without enabling the YouTube API causes Google to fail account connection with HTTP 403 SERVICE_DISABLED.',
      },
    },
    {
      id: 'step-branding',
      stepNumber: 3,
      title: 'Configure Google Auth Platform Branding',
      summary: 'Set your application name and developer contact email on the consent screen.',
      targetPortalName: 'Google Cloud Auth Branding',
      targetPortalUrl: 'https://console.cloud.google.com/auth/branding',
      instructions: [
        'Open the Google Auth Platform Branding page (or navigate to APIs & Services > OAuth consent screen).',
        'Under "App information", enter App Name: "ZEZEdit Video Studio".',
        'Under "User support email", select your own email address from the dropdown.',
        'Upload an optional app logo if desired (not required for personal or testing apps).',
        'Scroll down to "Developer contact information" and enter your email address.',
        'Click "Save and Continue".',
      ],
      visualCallout: {
        type: 'tip',
        title: 'Branding Visibility',
        text: 'This branding information is what users see when Google prompts them to authorize channel access.',
      },
    },
    {
      id: 'step-audience-test-users',
      stepNumber: 4,
      title: 'Configure Audience & Testing Users',
      summary: 'Designate the app as External and authorize creator accounts while in Testing mode.',
      targetPortalName: 'Google Cloud Audience / Test Users',
      targetPortalUrl: 'https://console.cloud.google.com/auth/audience',
      instructions: [
        'Open the Audience page in Google Cloud Console.',
        'Under "User Type", select "External" (allows personal and creator Google accounts).',
        'Keep the Publishing Status as "Testing". Do NOT click "Publish App" — self-hosted publishing works completely in Testing mode.',
        'Scroll down to the "Test users" section and click "+ Add Users".',
        'Enter the exact Gmail or Google Workspace email address you will use to connect your YouTube channel.',
        'Click "Save". Verify that your email address is listed in the Test users table.',
      ],
      visualCallout: {
        type: 'warning',
        title: 'Critical Requirement: Add Test Users',
        text: 'If your signing-in Google account is not listed under Test Users while the app is in Testing mode, Google blocks login with "Error 403: access_denied - App is in testing mode".',
      },
    },
    {
      id: 'step-scopes',
      stepNumber: 5,
      title: 'Configure Required OAuth Scopes',
      summary: 'Specify the exact permissions ZEZEdit requests from your YouTube account.',
      targetPortalName: 'Google Cloud Scopes Setup',
      targetPortalUrl: 'https://console.cloud.google.com/auth/audience',
      instructions: [
        'On the Scopes tab of the Google Auth Platform configuration, click "Add or Remove Scopes".',
        'Filter or search for "YouTube Data API v3".',
        'Select the following two scopes:',
        '  • https://www.googleapis.com/auth/youtube.upload (Manage your YouTube videos)',
        '  • https://www.googleapis.com/auth/youtube.readonly (View your YouTube account)',
        'Click "Update", verify that both scopes appear in the summary table, and click "Save and Continue".',
      ],
      copyableValues: [
        {
          label: 'YouTube Upload Scope',
          value: 'https://www.googleapis.com/auth/youtube.upload',
          hint: 'Required for video uploads and shorts creation',
        },
        {
          label: 'YouTube Read-Only Scope',
          value: 'https://www.googleapis.com/auth/youtube.readonly',
          hint: 'Required for channel discovery and upload processing status',
        },
      ],
    },
    {
      id: 'step-oauth-client',
      stepNumber: 6,
      title: 'Create Web OAuth Client',
      summary: 'Generate your official Client ID and Secret in Google Cloud Console.',
      targetPortalName: 'Google Cloud OAuth Clients',
      targetPortalUrl: 'https://console.cloud.google.com/auth/clients',
      instructions: [
        'Open the Clients page (or APIs & Services > Credentials).',
        'Click "+ Create Client" (or Create Credentials > OAuth client ID) at the top.',
        'Select Application type: "Web application".',
        'Enter a recognizable Name, e.g., "ZEZEdit Web Backend".',
        'Leave "Authorized JavaScript origins" blank (the backend handles token exchange directly).',
        'Proceed to the next step to enter the Authorized redirect URI before clicking Create.',
      ],
      visualCallout: {
        type: 'info',
        title: 'Web Application Type',
        text: 'Always choose "Web application" (not Desktop or Mobile). ZEZEdit uses a standard server-side authorization code exchange.',
      },
    },
    {
      id: 'step-redirect-uri',
      stepNumber: 7,
      title: 'Configure Exact Redirect URI',
      summary: 'Register the exact local ZEZEdit callback route in Google Cloud.',
      targetPortalName: 'Google Cloud OAuth Clients',
      targetPortalUrl: 'https://console.cloud.google.com/auth/clients',
      instructions: [
        'Under "Authorized redirect URIs" on your Web Client creation page, click "+ Add URI".',
        'Paste the exact local ZEZEdit callback URL shown below.',
        'Click "Create". A modal will display your new Client ID and Client Secret.',
        'Copy both values. Keep this window open or save them securely.',
      ],
      copyableValues: [
        {
          label: 'Local Authorized Redirect URI',
          value: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube',
          hint: 'Must match character-for-character including port and scheme',
        },
      ],
      visualCallout: {
        type: 'warning',
        title: 'Strict Redirect URI Matching',
        text: 'Do not use "localhost" if your browser uses "127.0.0.1", and do not add a trailing slash. Google requires an exact byte-for-byte match, otherwise you receive redirect_uri_mismatch.',
      },
    },
    {
      id: 'step-configure-zezedit',
      stepNumber: 8,
      title: 'Configure Credentials in ZEZEdit Developer Settings',
      summary: 'Save developer credentials into ZEZEdit encrypted database storage.',
      instructions: [
        'In ZEZEdit, open the left sidebar and click "Social Accounts".',
        'Click the "Developer Settings" button in the header (or navigate to /social/settings).',
        'Locate the "Google / YouTube" platform card.',
        'Click "Edit Credentials" (or "Configure").',
        'Paste your Google Client ID into the Client ID field.',
        'Paste your Google Client Secret into the Client Secret field.',
        'Ensure the "Platform Enabled" toggle is ON.',
        'Click "Save Credentials". ZEZEdit encrypts the secret at rest with AES-256-GCM.',
        'Verify that the card displays "Status: Ready / Database (Active)".',
      ],
      visualCallout: {
        type: 'security',
        title: 'Secret Masking & Blank Secret Preservation',
        text: 'Client secrets are never displayed in plaintext after saving. When updating settings in the future, leaving the secret field blank safely preserves the existing encrypted secret.',
      },
    },
    {
      id: 'step-master-key',
      stepNumber: 9,
      title: 'Configure Server Encryption Key',
      summary: 'Ensure ZEZEDIT_SOCIAL_ENCRYPTION_KEY is configured on the backend server.',
      instructions: [
        'The master encryption key protects developer secrets and user access/refresh tokens in SQLite.',
        'It is NOT a Google password or API key; it is an internal 256-bit AES-GCM server key.',
        'In your ZEZEdit backend directory, open `.env` and verify that `ZEZEDIT_SOCIAL_ENCRYPTION_KEY` is present and non-empty.',
        'If missing, generate a new key using the command: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())".',
        'Restart the backend server if you modified `.env`.',
        'In ZEZEdit Developer Settings, confirm that "Encryption: Key Configured" displays a green checkmark.',
      ],
      copyableValues: [
        {
          label: 'Environment Variable Name',
          value: 'ZEZEDIT_SOCIAL_ENCRYPTION_KEY',
          hint: 'Configured in backend .env; never committed to version control',
        },
      ],
      visualCallout: {
        type: 'security',
        title: 'Never Rotate Without Migration',
        text: 'Never delete or replace a working encryption key on a production server. Changing the key prevents ZEZEdit from decrypting previously stored OAuth tokens, requiring all users to reconnect.',
      },
    },
    {
      id: 'step-production-urls',
      stepNumber: 10,
      title: 'Configure Production URLs (Where Applicable)',
      summary: 'Register custom domains or reverse proxy endpoints if hosting outside localhost.',
      instructions: [
        'If you run ZEZEdit locally on your desktop at http://127.0.0.1:8000, no extra production URL is needed.',
        'If you host ZEZEdit on a remote server, LAN workstation, or custom domain (e.g. https://studio.example.com):',
        '1. Open Google Cloud Console > APIs & Services > Credentials > Edit your Web Client.',
        '2. Under Authorized redirect URIs, click "+ Add URI" and add your production callback: https://studio.example.com/api/v1/social/oauth/callback/youtube.',
        '3. Save changes in Google Cloud Console.',
      ],
      copyableValues: [
        {
          label: 'Example Production Redirect URI',
          value: 'https://your-domain.com/api/v1/social/oauth/callback/youtube',
          hint: 'Replace your-domain.com with your actual host or reverse proxy domain',
        },
      ],
    },
    {
      id: 'step-validate-config',
      stepNumber: 11,
      title: 'Validate Configuration in ZEZEdit',
      summary: 'Run automated preflight diagnostics to verify configuration readiness.',
      instructions: [
        'Navigate to ZEZEdit "Social Accounts" > "Developer Settings" (/social/settings).',
        'Locate the "Google / YouTube" platform card.',
        'Click "Test Configuration" (or "Validate").',
        'ZEZEdit performs an automated diagnostic checking: Client ID formatting, encrypted secret presence, redirect URI consistency, and cryptographic cipher readiness.',
        'Ensure the validation status displays a green "Valid" badge with 0 missing fields.',
      ],
      visualCallout: {
        type: 'tip',
        title: 'Zero Risk Diagnostic',
        text: 'Validating configuration tests local readiness without contacting Google or consuming YouTube API quota.',
      },
    },
  ],
  userSteps: [
    {
      id: 'step-connect-channel',
      stepNumber: 12,
      title: 'Connect a YouTube Account',
      summary: 'Authorize ZEZEdit via Google sign-in using your test account.',
      instructions: [
        'Navigate to "Social Accounts" in the ZEZEdit sidebar.',
        'On the "YouTube Shorts" card, click the blue "Connect Channel" / "Add Account" button.',
        'In the Connection Wizard, review the requested scopes and click "Connect with Google".',
        'Google\'s sign-in screen will open in a browser popup or new tab.',
        'Choose the Google account you added as a test user in Step 4.',
        'If Google displays "Google hasn\'t verified this app", click "Advanced" and then click "Go to ZEZEdit Video Studio (unsafe)" — this is expected for self-hosted developer apps in Testing mode.',
        'Check the permission boxes for "Manage your YouTube videos" and "View your YouTube account".',
        'Click "Continue" / "Allow". Google redirects back to ZEZEdit.',
      ],
    },
    {
      id: 'step-select-channel',
      stepNumber: 13,
      title: 'Select a Discovered Channel',
      summary: 'Choose which YouTube channel to link from your Google account.',
      instructions: [
        'After Google authorization completes, ZEZEdit queries the YouTube Data API to discover all channels associated with your account.',
        'Discovered channels appear in Step 4 of the Connection Wizard with their channel name, handle, and channel ID.',
        'Select your desired YouTube channel (e.g. "Sayan Basani").',
        'Click "Complete Connection".',
        'Confirm that your channel now displays under "Connected Accounts" with a green "Connected" badge and channel handle.',
      ],
    },
    {
      id: 'step-publish-video',
      stepNumber: 14,
      title: 'Publish and Verify a Video',
      summary: 'Publish a rendered short video with complete privacy control and verify on YouTube.',
      instructions: [
        'In ZEZEdit, open any project and locate a completed vertical video export (9:16 aspect ratio, under 60 seconds).',
        'Click "Publish to Social" to open the Social Publish Modal.',
        'In the Destination Selector, select your connected YouTube channel.',
        'The Content Safety & Metadata Assistant will generate an optimized title, description, and hashtags.',
        'Review the Content Safety flags (e.g. copyright notices or sensitive words) and acknowledge them.',
        'Select your desired Privacy Status: "Private" (recommended for first test), "Unlisted", or "Public".',
        'Check the confirmation checkbox: "I confirm sending this video and platform metadata to the selected external social platforms".',
        'Click "Confirm & Publish to 1 Selected Account".',
        'ZEZEdit initiates an official Google Resumable Upload session, streams the video bytes in chunks, and tracks transcode status.',
        'Once processing completes, your permanent YouTube Shorts URL is displayed with a direct link!',
        'Click the link to verify playback and title on YouTube Studio or YouTube.com.',
      ],
    },
  ],
  troubleshooting: [
    {
      errorKey: '403_access_denied',
      title: '403: access_denied / App is in testing mode',
      meaning: 'Google blocked the sign-in attempt because your app is in Testing mode and this account is not listed.',
      likelyCause: 'The Google account you signed into during the OAuth prompt was not added to the Test users list.',
      pageToOpen: 'Google Cloud Console > Auth Platform > Audience',
      pageUrl: 'https://console.cloud.google.com/auth/audience',
      correctiveAction: 'Click "+ Add Users" under Test users and enter the exact Gmail address you are signing in with. Click Save, wait 60 seconds, and retry in ZEZEdit.',
      howToVerify: 'Verify your email appears in the Test Users table on Google Cloud Console.',
    },
    {
      errorKey: 'redirect_uri_mismatch',
      title: 'redirect_uri_mismatch',
      meaning: 'The callback URL sent by ZEZEdit does not match any authorized redirect URI registered in Google Cloud.',
      likelyCause: 'Port mismatch, scheme mismatch (http vs https), or host mismatch (localhost vs 127.0.0.1).',
      pageToOpen: 'Google Cloud Console > Auth Platform > Clients',
      pageUrl: 'https://console.cloud.google.com/auth/clients',
      correctiveAction: 'Edit your Web Client and ensure Authorized redirect URIs includes exactly: http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube (with no trailing slash).',
      howToVerify: 'Inspect the redirect_uri query parameter in the failing Google login URL; it must match your registered URI character-for-character.',
    },
    {
      errorKey: 'api_service_disabled',
      title: 'YouTube Data API v3 has not been used / is disabled',
      meaning: 'The YouTube API is not enabled in your Google Cloud project.',
      likelyCause: 'Project was created without enabling the YouTube Data API v3 product in the API Library.',
      pageToOpen: 'Google Cloud API Library',
      pageUrl: 'https://console.cloud.google.com/apis/library/youtube.googleapis.com',
      correctiveAction: 'Open the YouTube Data API v3 page and click "Enable". Wait for activation to finish.',
      howToVerify: 'API Library displays "API Enabled" with a green checkmark.',
    },
    {
      errorKey: 'invalid_client',
      title: 'invalid_client / Unauthorized client',
      meaning: 'Google rejected the Client ID or Client Secret.',
      likelyCause: 'Typo in Client ID/Secret, leading/trailing whitespace, or credentials from a different project.',
      pageToOpen: 'ZEZEdit Developer Settings (/social/settings)',
      correctiveAction: 'Copy the Client ID and Secret directly from Google Cloud Console Clients page and re-paste them into ZEZEdit Developer Settings. Click Save.',
      howToVerify: 'Click "Test Configuration" in ZEZEdit; preflight status will show Client ID format is valid.',
    },
    {
      errorKey: 'insufficient_scope',
      title: 'insufficient_scope / Upload permission missing',
      meaning: 'The user authorized the app, but did not grant the youtube.upload permission.',
      likelyCause: 'The user unchecked the upload permission on Google consent screen, or the scope was missing in GCP.',
      pageToOpen: 'ZEZEdit Social Accounts > Reconnect',
      correctiveAction: 'Disconnect the channel in ZEZEdit, restart the connection wizard, and ensure all checkboxes on Google\'s consent screen are checked.',
      howToVerify: 'In Social Accounts, verify that Account Scopes displays youtube.upload and youtube.readonly.',
    },
    {
      errorKey: 'quota_exceeded',
      title: '403: quotaExceeded / Upload limit reached',
      meaning: 'Your Google Cloud project has reached its daily YouTube Data API quota.',
      likelyCause: 'Default free tier quota is 10,000 units/day. Video uploads consume approximately 1,600 units each (~6 uploads/day).',
      pageToOpen: 'Google Cloud Console > APIs & Services > Enabled APIs > YouTube Data API > Quotas',
      pageUrl: 'https://console.cloud.google.com/apis/api/youtube.googleapis.com/quotas',
      correctiveAction: 'Wait until midnight Pacific Time (PT) for quota reset, or use the one-click "Manual Upload Fallback" in ZEZEdit to upload via YouTube Studio directly.',
      howToVerify: 'Check the Quota usage chart in Google Cloud Console.',
    },
    {
      errorKey: 'resumable_upload_timeout',
      title: 'Upload Timed Out / Network Interrupted',
      meaning: 'The network connection stalled while streaming video chunks to Google.',
      likelyCause: 'Slow upload speed or transient ISP disconnection.',
      pageToOpen: 'Publishing Dashboard in ZEZEdit',
      correctiveAction: 'Click "Retry Job" in the Publishing Dashboard. ZEZEdit automatically resumes the upload from the last confirmed byte offset without re-uploading the entire file.',
      howToVerify: 'Check upload progress percentage in Publishing Dashboard.',
    },
  ],
  finalChecklist: [
    {
      id: 'chk-gcp-active',
      label: 'Google Cloud Project created and selected',
      required: true,
      hint: 'Identical project used for all steps',
    },
    {
      id: 'chk-api-enabled',
      label: 'YouTube Data API v3 enabled in API Library',
      required: true,
      hint: 'Displays "Enabled" in GCP Console',
    },
    {
      id: 'chk-scopes-added',
      label: 'OAuth scopes (youtube.upload, youtube.readonly) configured',
      required: true,
      hint: 'Visible under Scopes in Consent Screen',
    },
    {
      id: 'chk-redirect-match',
      label: 'Redirect URI exactly matches backend callback URL',
      required: true,
      hint: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/youtube',
    },
    {
      id: 'chk-test-user-saved',
      label: 'Target Google email added to Test Users',
      required: true,
      hint: 'Prevents 403 access_denied in Testing mode',
    },
    {
      id: 'chk-creds-saved',
      label: 'Client ID and Secret saved in ZEZEdit Developer Settings',
      required: true,
      hint: 'Status shows Database (Active) and Ready',
    },
    {
      id: 'chk-enc-verified',
      label: 'ZEZEDIT_SOCIAL_ENCRYPTION_KEY verified in backend .env',
      required: true,
      hint: 'Protects tokens with AES-256-GCM encryption',
    },
    {
      id: 'chk-channel-connected',
      label: 'YouTube channel connected with green "Connected" badge',
      required: true,
      hint: 'Ready for one-click Shorts publishing',
    },
  ],
};

// -----------------------------------------------------------------------------
// Instagram Reels Guide
// -----------------------------------------------------------------------------

export const INSTAGRAM_REELS_GUIDE: PlatformGuide = {
  id: 'instagram',
  name: 'Instagram Reels',
  icon: 'instagram',
  tagline: 'Meta Graph API & Instagram Professional Account Setup Guide',
  verifiedDate: '2026-11-26',
  overview:
    'This guide walks you through connecting your Instagram Professional (Creator or Business) account to ZEZEdit for direct Reels publishing. Meta requires an Instagram Professional account linked to a Facebook Page, a Meta for Developers app, and a publicly reachable HTTPS callback domain.',
  audienceExplanation:
    'Ordinary creators only need to ensure their Instagram account is converted to a Professional (Creator or Business) profile and linked to a Facebook Page. Once developer credentials are saved in ZEZEdit, you simply click "Connect Account" and authorize through Meta.',
  architectureRoles: [
    {
      item: 'Meta Developer App',
      purpose: 'Hosts the Meta API configuration, App ID, App Secret, and authorized products.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Instagram Graph API Product',
      purpose: 'Enables official Instagram container creation and Reels publishing endpoints.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Facebook Login for Business',
      purpose: 'Handles user authentication and OAuth code exchange through Meta dialog.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Instagram Professional Profile',
      purpose: 'Meta requirement: Personal accounts cannot publish via API. Must be Creator or Business.',
      configuredBy: 'End user',
      secret: false,
    },
    {
      item: 'Linked Facebook Page',
      purpose: 'Meta graph architecture requirement: The Instagram Professional account must be linked to a Page.',
      configuredBy: 'End user',
      secret: false,
    },
    {
      item: 'Public HTTPS Media Delivery URL',
      purpose: 'Meta servers asynchronously fetch your video via HTTPS; localhost video URLs are rejected.',
      configuredBy: 'Server administrator',
      secret: false,
    },
  ],
  prerequisites: [
    {
      id: 'pre-meta-account',
      label: 'Meta for Developers Account',
      required: true,
      hint: 'Verified developer account at developers.facebook.com.',
    },
    {
      id: 'pre-ig-pro',
      label: 'Instagram Professional (Creator or Business) Account',
      required: true,
      hint: 'Converted in Instagram mobile app Settings > Account type and tools.',
    },
    {
      id: 'pre-fb-page',
      label: 'Linked Facebook Page',
      required: true,
      hint: 'Facebook Page where you are an Admin, linked to your Instagram account.',
    },
    {
      id: 'pre-public-url',
      label: 'Public HTTPS URL (ZEZEDIT_SOCIAL_PUBLIC_BASE_URL)',
      required: true,
      hint: 'A valid domain or tunnel (e.g. Cloudflare Tunnel or ngrok) so Meta can ingest the video.',
    },
  ],
  redirectUri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram',
  requiredScopes: [
    {
      name: 'instagram_basic',
      purpose: 'Read basic profile information and linked Instagram Business account ID.',
      officialDocUrl: 'https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/reference/user',
    },
    {
      name: 'instagram_content_publish',
      purpose: 'Create Reels media containers and publish videos directly to the Instagram grid and Reels tab.',
      officialDocUrl: 'https://developers.facebook.com/docs/instagram-platform/instagram-graph-api/content-publishing',
    },
    {
      name: 'pages_show_list',
      purpose: 'Discover Facebook Pages linked to your Instagram professional account.',
      officialDocUrl: 'https://developers.facebook.com/docs/permissions/reference/pages_show_list',
    },
    {
      name: 'pages_read_engagement',
      purpose: 'Verify admin roles and permissions for linked Facebook Pages.',
      officialDocUrl: 'https://developers.facebook.com/docs/permissions/reference/pages_read_engagement',
    },
  ],
  envConfig: [
    {
      key: 'ZEZEDIT_SOCIAL_META_APP_ID',
      purpose: 'Meta Developer App ID.',
      isSecret: false,
      example: '123456789012345',
    },
    {
      key: 'ZEZEDIT_SOCIAL_META_APP_SECRET',
      purpose: 'Meta Developer App Secret.',
      isSecret: true,
      example: 'a1b2c3d4e5f60718293a4b5c6d7e8f90',
    },
    {
      key: 'ZEZEDIT_SOCIAL_PUBLIC_BASE_URL',
      purpose: 'Publicly reachable HTTPS base URL used by Meta to download exported videos.',
      isSecret: false,
      example: 'https://zezedit.yourdomain.com',
    },
  ],
  developerSteps: [
    {
      id: 'step-meta-app',
      stepNumber: 1,
      title: 'Create a Meta Developer App',
      summary: 'Register an application in Meta for Developers portal.',
      targetPortalName: 'Meta Developer App Dashboard',
      targetPortalUrl: 'https://developers.facebook.com/apps/',
      instructions: [
        'Navigate to Meta for Developers and log in with your Facebook account.',
        'Click "Create App" (or "My Apps" > "Create App").',
        'Select "Other" or "Business" as the use case.',
        'Select "Business" as the App Type and click Next.',
        'Enter an App Name, e.g., "ZEZEdit Publisher", and your contact email.',
        'Click "Create App" and complete the security verification.',
      ],
    },
    {
      id: 'step-meta-products',
      stepNumber: 2,
      title: 'Add Facebook Login for Business & Instagram Graph API',
      summary: 'Activate the two required API products in your Meta App dashboard.',
      targetPortalName: 'Meta App Products',
      targetPortalUrl: 'https://developers.facebook.com/apps/',
      instructions: [
        'In your App Dashboard left menu, click "Add Product".',
        'Find "Facebook Login for Business" and click "Set Up".',
        'Return to "Add Product", find "Instagram Graph API", and click "Set Up".',
        'Both products will now appear in your left sidebar under Products.',
      ],
    },
    {
      id: 'step-meta-redirect',
      stepNumber: 3,
      title: 'Configure Valid OAuth Redirect URIs',
      summary: 'Register the ZEZEdit Instagram callback URL in Meta App settings.',
      instructions: [
        'In your Meta App dashboard, expand "Facebook Login for Business" > "Settings".',
        'Scroll to "Valid OAuth Redirect URIs".',
        'Enter the exact Instagram callback URL shown below.',
        'Also add your Facebook callback URL (for unified Meta authorization).',
        'Click "Save Changes" at the bottom of the page.',
      ],
      copyableValues: [
        {
          label: 'Instagram Callback URL',
          value: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/instagram',
          hint: 'Authorized OAuth redirect endpoint',
        },
        {
          label: 'Facebook Callback URL',
          value: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
          hint: 'Unified Meta authentication endpoint',
        },
      ],
    },
    {
      id: 'step-meta-creds',
      stepNumber: 4,
      title: 'Save App ID and Secret in ZEZEdit',
      summary: 'Enter your Meta App credentials in ZEZEdit Developer Settings.',
      instructions: [
        'In Meta App dashboard, go to "App settings" > "Basic".',
        'Copy the "App ID".',
        'Click "Show" next to "App Secret" (enter your Facebook password if prompted) and copy the secret.',
        'In ZEZEdit, navigate to "Social Accounts" > "Developer Settings".',
        'On the "Meta (Instagram & Facebook)" card, click "Edit Credentials".',
        'Paste your App ID and App Secret, verify the toggle is Enabled, and click "Save Credentials".',
      ],
      visualCallout: {
        type: 'security',
        title: 'Unified Meta Credentials',
        text: 'The same Meta App ID and Secret power both Instagram Reels and Facebook Page Reels publishing.',
      },
    },
    {
      id: 'step-meta-roles',
      stepNumber: 5,
      title: 'Add App Testers / Development Mode',
      summary: 'While your Meta App is in Development mode, only authorized roles can connect.',
      instructions: [
        'In Meta App dashboard, click "App roles" > "Roles".',
        'Under "Testers" or "Developers", click "Add Testers".',
        'Enter the Facebook username or ID of the person whose Instagram/Facebook account will be connected.',
        'The user must accept the pending tester invite at developers.facebook.com/requests.',
        'Once accepted, that user can connect accounts without requiring full Meta App Review.',
      ],
      visualCallout: {
        type: 'info',
        title: 'App Review vs Development Mode',
        text: 'For personal and in-house studio publishing, keep the app in Development Mode and add your account as an App Administrator or Tester. Meta App Review is only required if you distribute ZEZEdit as a public SaaS to third-party strangers.',
      },
    },
    {
      id: 'step-media-url',
      stepNumber: 6,
      title: 'Configure Public HTTPS Media Delivery URL',
      summary: 'Meta Graph API fetches video files asynchronously via public HTTPS download links.',
      instructions: [
        'Unlike YouTube (which accepts direct HTTP chunk streaming from your local machine), Instagram downloads the video file from your server.',
        'If ZEZEdit is running on localhost, Meta cannot reach http://127.0.0.1:8000.',
        'Use a secure tunnel (such as Cloudflare Tunnel or ngrok) or host ZEZEdit on a server with a public domain.',
        'Set `ZEZEDIT_SOCIAL_PUBLIC_BASE_URL=https://your-public-domain.com` in your backend `.env`.',
        'ZEZEdit serves signed, expiring, one-time delivery tokens at `/api/v1/social/media-delivery/{token}`.',
      ],
      copyableValues: [
        {
          label: 'Environment Variable',
          value: 'ZEZEDIT_SOCIAL_PUBLIC_BASE_URL',
          hint: 'Example: https://studio.mycompany.com or https://tunnel.example.org',
        },
      ],
      visualCallout: {
        type: 'warning',
        title: 'Media Delivery Requirement',
        text: 'If ZEZEDIT_SOCIAL_PUBLIC_BASE_URL is localhost or http://, Instagram Reels container creation will fail with "Invalid media URL or format".',
      },
    },
  ],
  userSteps: [
    {
      id: 'step-ig-account-convert',
      stepNumber: 7,
      title: 'Convert Instagram to Professional Account',
      summary: 'Convert your Instagram profile to Business or Creator in the mobile app.',
      instructions: [
        'Open the Instagram app on your phone and go to your Profile.',
        'Tap the menu icon (three lines) in the top right > Settings and privacy.',
        'Scroll to "For professionals" and tap "Account type and tools".',
        'Tap "Switch to professional account" and choose "Creator" or "Business".',
        'Select a category that describes your content and tap Done.',
        'Link the account to an existing Facebook Page where you are an Admin (or allow Instagram to create a new Page).',
      ],
    },
    {
      id: 'step-ig-connect',
      stepNumber: 8,
      title: 'Connect Instagram in ZEZEdit',
      summary: 'Authorize ZEZEdit via Meta Login.',
      instructions: [
        'In ZEZEdit, open "Social Accounts".',
        'On the "Instagram Reels" card, click "Add Account".',
        'In the wizard, click "Connect with Instagram / Meta".',
        'Sign in to your Facebook account.',
        'Select the linked Facebook Page and Instagram Professional Account.',
        'Grant all requested permissions (instagram_basic, instagram_content_publish, pages_show_list).',
        'Click Done. You will be redirected back to ZEZEdit.',
        'Confirm that your Instagram handle appears with a green "Connected" badge.',
      ],
    },
    {
      id: 'step-ig-publish',
      stepNumber: 9,
      title: 'Publish an Instagram Reel',
      summary: 'Publish a vertical 9:16 video directly to your Instagram Reels feed.',
      instructions: [
        'In ZEZEdit, open a rendered vertical video (1080x1920, 9:16, under 90 seconds).',
        'Click "Publish to Social" and select your Instagram account.',
        'Enter your caption and hashtags (up to 30 hashtags).',
        'Confirm the review check and click "Confirm & Publish".',
        'ZEZEdit creates an Instagram Reels media container, provides Meta with the scoped delivery token, and polls the container status until it transitions from IN_PROGRESS to FINISHED.',
        'Your Reel is published to your Instagram profile!',
      ],
    },
  ],
  troubleshooting: [
    {
      errorKey: 'personal_account_unsupported',
      title: 'Personal Instagram accounts not supported',
      meaning: 'The connected Instagram account is a Personal profile.',
      likelyCause: 'Meta Graph API strictly requires Professional (Business or Creator) accounts.',
      pageToOpen: 'Instagram Mobile App > Settings > Account Type and Tools',
      correctiveAction: 'Switch your profile to a Creator or Business account in the mobile app, link it to a Facebook Page, and reconnect in ZEZEdit.',
      howToVerify: 'Verify your Instagram profile displays the Professional Dashboard in the mobile app.',
    },
    {
      errorKey: 'not_page_admin',
      title: 'User does not have required permissions on linked Page',
      meaning: 'You are not an Admin of the Facebook Page linked to the Instagram account.',
      likelyCause: 'Logged into a Facebook profile with Task Access or Guest access rather than Full Admin control.',
      pageToOpen: 'Facebook Page Settings > Page Access',
      pageUrl: 'https://www.facebook.com/settings?tab=profile_access',
      correctiveAction: 'Ensure your Facebook user account has "Facebook access with full control" on the linked Page.',
      howToVerify: 'Check Page Roles in Facebook Page settings.',
    },
    {
      errorKey: 'media_url_unreachable',
      title: 'Invalid media URL or video container error',
      meaning: 'Meta servers were unable to download the MP4 from your server.',
      likelyCause: 'ZEZEDIT_SOCIAL_PUBLIC_BASE_URL is pointing to 127.0.0.1 or an expired tunnel.',
      pageToOpen: 'ZEZEdit Backend .env configuration',
      correctiveAction: 'Verify that ZEZEDIT_SOCIAL_PUBLIC_BASE_URL is an active, public HTTPS domain reachable from external networks.',
      howToVerify: 'Open the media delivery link from an external network (e.g. mobile phone cellular data) to ensure it downloads.',
    },
  ],
  finalChecklist: [
    {
      id: 'chk-meta-app',
      label: 'Meta Developer App created with Business type',
      required: true,
      hint: 'App ID & Secret generated',
    },
    {
      id: 'chk-meta-products',
      label: 'Facebook Login for Business & Instagram Graph API added',
      required: true,
      hint: 'Visible in App Dashboard left menu',
    },
    {
      id: 'chk-ig-pro',
      label: 'Instagram converted to Professional (Creator/Business)',
      required: true,
      hint: 'Linked to an active Facebook Page',
    },
    {
      id: 'chk-meta-roles',
      label: 'Your Facebook profile added as App Administrator or Tester',
      required: true,
      hint: 'Bypasses App Review during testing',
    },
    {
      id: 'chk-public-url',
      label: 'ZEZEDIT_SOCIAL_PUBLIC_BASE_URL configured with HTTPS',
      required: true,
      hint: 'Enables Meta to fetch the video file',
    },
    {
      id: 'chk-ig-connected',
      label: 'Instagram account connected in ZEZEdit',
      required: true,
      hint: 'Displays green Connected badge',
    },
  ],
};

// -----------------------------------------------------------------------------
// Facebook Reels Guide
// -----------------------------------------------------------------------------

export const FACEBOOK_REELS_GUIDE: PlatformGuide = {
  id: 'facebook',
  name: 'Facebook Reels',
  icon: 'facebook',
  tagline: 'Meta Graph API & Facebook Page Video Publishing Guide',
  verifiedDate: '2026-11-26',
  overview:
    'This guide explains how to connect your Facebook Pages to ZEZEdit for direct Facebook Reels and video publishing using the official Meta Graph API. Video publishing requires a managed Facebook Page where your account has publishing permissions.',
  audienceExplanation:
    'End users only need to own or manage a Facebook Page with Content Publishing access. Once developer credentials are saved in ZEZEdit, creators simply log in with Facebook, pick which Pages to connect, and publish directly from ZEZEdit.',
  architectureRoles: [
    {
      item: 'Meta Developer App',
      purpose: 'Hosts the OAuth configuration shared between Facebook and Instagram.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Facebook Login for Business',
      purpose: 'Handles Page token discovery and user consent dialog.',
      configuredBy: 'Application owner/developer',
      secret: false,
    },
    {
      item: 'Facebook Page',
      purpose: 'Destination container for publishing Reels videos. (Personal user timelines cannot be published to via API).',
      configuredBy: 'End user',
      secret: false,
    },
    {
      item: 'Page Access Token',
      purpose: 'Scoped token derived from the user token allowing ZEZEdit to publish to that specific Page.',
      configuredBy: 'ZEZEdit backend (automated)',
      secret: true,
    },
  ],
  prerequisites: [
    {
      id: 'pre-fb-dev',
      label: 'Meta for Developers Account',
      required: true,
      hint: 'Active developer account at developers.facebook.com.',
    },
    {
      id: 'pre-fb-page-admin',
      label: 'Facebook Page with Admin/Content Access',
      required: true,
      hint: 'A Facebook Page where your account has Task or Full access to create content.',
    },
  ],
  redirectUri: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
  requiredScopes: [
    {
      name: 'pages_show_list',
      purpose: 'Lists all Facebook Pages where the user has management or posting roles.',
      officialDocUrl: 'https://developers.facebook.com/docs/permissions/reference/pages_show_list',
    },
    {
      name: 'pages_read_engagement',
      purpose: 'Reads engagement metadata and validates Page status.',
      officialDocUrl: 'https://developers.facebook.com/docs/permissions/reference/pages_read_engagement',
    },
    {
      name: 'pages_manage_posts',
      purpose: 'Creates, edits, and deletes posts and video updates on the managed Page.',
      officialDocUrl: 'https://developers.facebook.com/docs/permissions/reference/pages_manage_posts',
    },
    {
      name: 'publish_video',
      purpose: 'Allows uploading video files and publishing Reels directly to the Page video library.',
      officialDocUrl: 'https://developers.facebook.com/docs/permissions/reference/publish_video',
    },
  ],
  envConfig: [
    {
      key: 'ZEZEDIT_SOCIAL_META_APP_ID',
      purpose: 'Shared Meta Developer App ID.',
      isSecret: false,
      example: '123456789012345',
    },
    {
      key: 'ZEZEDIT_SOCIAL_META_APP_SECRET',
      purpose: 'Shared Meta Developer App Secret.',
      isSecret: true,
      example: 'a1b2c3d4e5f60718293a4b5c6d7e8f90',
    },
  ],
  developerSteps: [
    {
      id: 'step-fb-app',
      stepNumber: 1,
      title: 'Configure Meta Developer App',
      summary: 'Use the same Meta Developer App created for Instagram or create a new Business App.',
      targetPortalName: 'Meta Developer Dashboard',
      targetPortalUrl: 'https://developers.facebook.com/apps/',
      instructions: [
        'Open Meta for Developers and select your existing App (or create a new Business type app).',
        'Add the "Facebook Login for Business" product if not already present.',
        'Under "Facebook Login for Business" > "Settings", add the Facebook redirect URI:',
        '  • http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
        'Click "Save Changes".',
      ],
      copyableValues: [
        {
          label: 'Facebook Redirect URI',
          value: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
          hint: 'Callback URL for Facebook authentication',
        },
      ],
    },
    {
      id: 'step-fb-roles',
      stepNumber: 2,
      title: 'Add Facebook Page Admins to App Roles',
      summary: 'Authorize testing accounts while the Meta App is in Development mode.',
      instructions: [
        'In your Meta App dashboard, navigate to "App roles" > "Roles".',
        'Ensure the Facebook account that owns or manages your Page is listed under "Administrators", "Developers", or "Testers".',
        'This allows immediate, unblocked OAuth connections without waiting for Meta App Review.',
      ],
    },
  ],
  userSteps: [
    {
      id: 'step-fb-connect',
      stepNumber: 3,
      title: 'Connect Your Facebook Page in ZEZEdit',
      summary: 'Select and authorize your managed Pages.',
      instructions: [
        'In ZEZEdit, navigate to "Social Accounts".',
        'On the "Facebook Reels" card, click "Add Account".',
        'Click "Connect with Facebook".',
        'In the Meta consent dialog, select the Facebook Pages you want to manage.',
        'Review and grant permissions for managing posts and publishing videos.',
        'Click Done. ZEZEdit discovers your authorized Pages.',
        'Select the Pages you want to link to ZEZEdit and click "Complete Connection".',
        'Your Page now appears under Connected Accounts with a green "Connected" badge.',
      ],
    },
    {
      id: 'step-fb-publish',
      stepNumber: 4,
      title: 'Publish a Facebook Reel',
      summary: 'Publish video shorts directly to your Facebook Page audience.',
      instructions: [
        'Select any completed vertical video export (9:16, under 60s) in ZEZEdit.',
        'Click "Publish to Social" and select your connected Facebook Page.',
        'Enter your title and description.',
        'Confirm the review checklist and click "Confirm & Publish".',
        'ZEZEdit executes the 3-phase Facebook Reels upload protocol: initializes the reel session (Phase 1), streams binary video chunks directly to rupload.facebook.com (Phase 2), and finishes publication (Phase 3).',
        'Note: Unlike Instagram, Facebook Page Reels streams bytes directly from your computer without requiring a public HTTPS media delivery URL.',
        'A confirmed Facebook watch URL is returned upon completion.',
      ],
    },
  ],
  troubleshooting: [
    {
      errorKey: 'no_pages_found',
      title: 'No eligible Facebook Pages found',
      meaning: 'ZEZEdit did not find any Pages linked to your account.',
      likelyCause: 'You do not own any Facebook Pages, or you deselected your Pages during the OAuth permission prompt.',
      pageToOpen: 'Facebook Page Creation',
      pageUrl: 'https://www.facebook.com/pages/create',
      correctiveAction: 'Create a Facebook Page for your channel or brand, ensure you have admin access, and reconnect in ZEZEdit.',
      howToVerify: 'Check that your Page appears at facebook.com/pages.',
    },
    {
      errorKey: 'personal_profile_reels',
      title: 'Cannot publish to personal Facebook Profile',
      meaning: 'Meta does not allow automated third-party API publishing to personal user profiles.',
      likelyCause: 'Attempting to select a personal timeline rather than a Facebook Page.',
      pageToOpen: 'ZEZEdit Social Accounts',
      correctiveAction: 'Connect a Facebook Page instead. If you only want to share to a personal profile, use the "Download MP4" button in ZEZEdit and upload via the Facebook mobile app.',
      howToVerify: 'Verify that the account listed in ZEZEdit has type "page".',
    },
  ],
  finalChecklist: [
    {
      id: 'chk-fb-app',
      label: 'Meta App configured with Facebook redirect URI',
      required: true,
      hint: 'http://127.0.0.1:8000/api/v1/social/oauth/callback/facebook',
    },
    {
      id: 'chk-fb-page',
      label: 'Facebook Page exists with Admin/Content permissions',
      required: true,
      hint: 'Owned or managed Page ready',
    },
    {
      id: 'chk-fb-connected',
      label: 'Page connected in ZEZEdit with green Connected badge',
      required: true,
      hint: 'Page Access Token stored securely',
    },
  ],
};

// -----------------------------------------------------------------------------
// Guide Registry (Extensible for future platforms)
// -----------------------------------------------------------------------------

const GUIDE_REGISTRY: Record<string, PlatformGuide> = {
  youtube: YOUTUBE_SHORTS_GUIDE,
  instagram: INSTAGRAM_REELS_GUIDE,
  facebook: FACEBOOK_REELS_GUIDE,
};

/**
 * Register a new platform guide dynamically (e.g. for TikTok, X, LinkedIn).
 */
export function registerPlatformGuide(guide: PlatformGuide): void {
  GUIDE_REGISTRY[guide.id] = guide;
}

/**
 * Retrieve a registered platform guide by ID.
 * Returns null if the platform is not registered.
 */
export function getPlatformGuide(platformId: string): PlatformGuide | null {
  return GUIDE_REGISTRY[platformId] || null;
}

/**
 * List all registered platform guides.
 */
export function listPlatformGuides(): PlatformGuide[] {
  return Object.values(GUIDE_REGISTRY);
}
