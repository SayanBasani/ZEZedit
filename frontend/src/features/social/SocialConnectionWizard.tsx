import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  Check,
  CheckCircle2,
  Copy,
  ExternalLink,
  Facebook,
  HelpCircle,
  Instagram,
  Key,
  Loader2,
  RefreshCw,
  Save,
  X,
  Youtube,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  fetchOAuthSessionStatus,
  finalizeSocialOAuthSession,
  savePlatformCredentials,
  startSocialOAuth,
} from '../../services/apiClient';
import {
  DiscoveredAccountItem,
  OAuthSessionStatusResponse,
  SocialAccountResponse,
  SocialPlatformInfo,
} from '../../types/social';

export type WizardPlatform = 'youtube' | 'instagram' | 'facebook';

interface WizardStepDef {
  title: string;
  whatYouDo: string;
  whyRequired: string;
  actionLabel: string;
  expectedResult: string;
  commonErrors: { error: string; fix: string }[];
  kind: 'intro' | 'authorize' | 'permissions' | 'discover' | 'validate' | 'complete';
}

const YOUTUBE_STEPS: WizardStepDef[] = [
  {
    title: 'Connect your Google account',
    whatYouDo: 'Prepare to sign in with the Google account that owns or manages your YouTube channel.',
    whyRequired: 'YouTube channels are linked to Google accounts. ZEZEdit never asks for your Google password.',
    actionLabel: 'Continue to Authorization',
    expectedResult: 'You will review the official Google permissions before signing in.',
    commonErrors: [
      { error: 'App configuration incomplete', fix: 'Ask your administrator to set ZEZEDIT_SOCIAL_GOOGLE_CLIENT_ID and SECRET once.' },
    ],
    kind: 'intro',
  },
  {
    title: 'Approve YouTube permissions',
    whatYouDo: 'Review the exact permissions ZEZEdit requests: upload videos and read your channel list.',
    whyRequired: 'Google requires your explicit consent before ZEZEdit can list your channels or upload Shorts.',
    actionLabel: 'Continue with Google',
    expectedResult: 'A secure Google sign-in screen opens where you pick your Google account and approve access.',
    commonErrors: [
      { error: 'Redirect URI mismatch', fix: 'Verify the callback URL in Google Cloud Console matches the Setup Guide.' },
      { error: 'Authorization cancelled', fix: 'Click Retry to open the Google consent screen again.' },
    ],
    kind: 'authorize',
  },
  {
    title: 'Confirm Google consent',
    whatYouDo: 'Complete sign-in on Google and return to ZEZEdit.',
    whyRequired: 'Google issues a temporary authorization code that ZEZEdit exchanges securely on the backend.',
    actionLabel: 'Check Authorization Status',
    expectedResult: 'ZEZEdit retrieves your available YouTube channels.',
    commonErrors: [
      { error: 'Wrong Google account selected', fix: 'Click Restart Wizard and select the Google account owning your channel.' },
    ],
    kind: 'permissions',
  },
  {
    title: 'Select your YouTube channel',
    whatYouDo: 'Choose one or more YouTube channels you want to connect and give each a friendly label.',
    whyRequired: 'A single Google account can manage multiple channels (Personal, Brand, Entertainment).',
    actionLabel: 'Validate Selected Channel(s)',
    expectedResult: 'Selected channels are verified for upload eligibility.',
    commonErrors: [
      { error: 'YouTube Data API disabled in Google Cloud', fix: 'Enable "YouTube Data API v3" in Google Cloud Console -> APIs & Services -> Library, then retry.' },
      { error: 'No eligible YouTube channel found', fix: 'Create a YouTube channel on YouTube.com with that Google account, then retry.' },
    ],
    kind: 'discover',
  },
  {
    title: 'Save & verify connection',
    whatYouDo: 'Encrypt and store your channel connection inside ZEZEdit.',
    whyRequired: 'Tokens are encrypted with AES-256-GCM so you do not need to re-authorize for every video.',
    actionLabel: 'Complete Connection',
    expectedResult: 'Your channel appears in Social Accounts as Connected.',
    commonErrors: [
      { error: 'Server encryption key not set', fix: 'Ensure ZEZEDIT_SOCIAL_ENCRYPTION_KEY is configured in your server .env.' },
    ],
    kind: 'validate',
  },
  {
    title: 'YouTube channel connected',
    whatYouDo: 'Review your connected channel details and permission status.',
    whyRequired: 'Confirms your channel is ready for future publishing workflows.',
    actionLabel: 'Done',
    expectedResult: 'Channel is listed with Connected status and timestamp.',
    commonErrors: [],
    kind: 'complete',
  },
];

const INSTAGRAM_STEPS: WizardStepDef[] = [
  {
    title: 'Check Instagram account requirements',
    whatYouDo: 'Confirm your Instagram account is a Business or Creator (Professional) account.',
    whyRequired: 'Meta only allows official API publishing for Professional accounts. Personal accounts are ineligible.',
    actionLabel: 'Continue',
    expectedResult: 'Proceed to Professional account details.',
    commonErrors: [
      { error: 'Personal Instagram account', fix: 'Switch to Business or Creator in Instagram Settings, or use Manual Upload Fallback.' },
    ],
    kind: 'intro',
  },
  {
    title: 'Review Professional account & Page link',
    whatYouDo: 'Understand whether your setup uses Instagram Business Login or Facebook Login for Business.',
    whyRequired: 'Meta requires either Instagram Business Login or a Facebook Page linked to your Instagram Professional account.',
    actionLabel: 'Continue to Permissions',
    expectedResult: 'Review the permissions ZEZEdit will request from Meta.',
    commonErrors: [
      { error: 'App configuration incomplete', fix: 'Configure ZEZEDIT_SOCIAL_INSTAGRAM_APP_ID or ZEZEDIT_SOCIAL_META_APP_ID.' },
    ],
    kind: 'intro',
  },
  {
    title: 'Review Meta / Instagram permissions',
    whatYouDo: 'Review permissions: basic profile access and Reels content publishing.',
    whyRequired: 'ZEZEdit requests only the minimum scopes needed to verify your account and publish Reels.',
    actionLabel: 'Continue with Instagram / Meta',
    expectedResult: 'The official Meta authorization screen opens.',
    commonErrors: [
      { error: 'Meta authorization cancelled', fix: 'Click Retry and approve all requested permissions.' },
    ],
    kind: 'authorize',
  },
  {
    title: 'Authorize in official Meta screen',
    whatYouDo: 'Sign in on Meta/Instagram and approve access.',
    whyRequired: 'ZEZEdit never asks for or stores your Instagram password.',
    actionLabel: 'Check Authorization',
    expectedResult: 'ZEZEdit discovers eligible Business/Creator Instagram accounts.',
    commonErrors: [
      { error: 'OAuth state mismatch', fix: 'Start a fresh connection attempt if the 15-minute session expired.' },
    ],
    kind: 'permissions',
  },
  {
    title: 'Discover Instagram accounts',
    whatYouDo: 'Inspect the discovered Instagram account(s) and their eligibility status.',
    whyRequired: 'Confirms whether the authorized account is Business/Creator or Personal.',
    actionLabel: 'Continue to Eligibility Check',
    expectedResult: 'Eligible accounts can be selected; personal accounts display a clear explanation.',
    commonErrors: [
      { error: 'Unsupported account type', fix: 'Convert account to Business/Creator or use Manual Upload Fallback.' },
    ],
    kind: 'discover',
  },
  {
    title: 'Validate publishing eligibility',
    whatYouDo: 'Verify that required publishing permissions are granted on the selected account.',
    whyRequired: 'Prevents surprises when publishing Reels later.',
    actionLabel: 'Save Connection',
    expectedResult: 'Eligible account is prepared for encrypted storage.',
    commonErrors: [
      { error: 'Missing permissions', fix: 'Reconnect and ensure content publish permission is approved.' },
    ],
    kind: 'validate',
  },
  {
    title: 'Save encrypted connection',
    whatYouDo: 'Store the Instagram connection securely with AES-256-GCM.',
    whyRequired: 'Keeps long-lived tokens encrypted at rest outside the browser.',
    actionLabel: 'Finish Setup',
    expectedResult: 'Account is saved to Social Accounts.',
    commonErrors: [],
    kind: 'validate',
  },
  {
    title: 'Instagram account connected',
    whatYouDo: 'Review your connected Instagram account and actual capabilities.',
    whyRequired: 'Confirms account ID, type, and token expiration status.',
    actionLabel: 'Done',
    expectedResult: 'Account appears in Social Accounts.',
    commonErrors: [],
    kind: 'complete',
  },
];

const FACEBOOK_STEPS: WizardStepDef[] = [
  {
    title: 'Understand Facebook Page requirements',
    whatYouDo: 'Confirm you manage at least one Facebook Page.',
    whyRequired: 'Meta APIs support publishing to Facebook Pages, not personal Facebook profiles.',
    actionLabel: 'Continue',
    expectedResult: 'Proceed to Meta authorization.',
    commonErrors: [
      { error: 'No Facebook Page found', fix: 'Create a Facebook Page or request Admin/Editor access before connecting.' },
    ],
    kind: 'intro',
  },
  {
    title: 'Review Facebook Page permissions',
    whatYouDo: 'Review requested permissions: list Pages, manage posts, and publish videos.',
    whyRequired: 'Meta requires explicit Page task permissions (CREATE_CONTENT / MANAGE) to publish Reels.',
    actionLabel: 'Continue with Facebook',
    expectedResult: 'Opens official Meta authorization screen.',
    commonErrors: [
      { error: 'Missing Page permissions', fix: 'Keep all requested Pages and permissions checked during Meta login.' },
    ],
    kind: 'authorize',
  },
  {
    title: 'Authorize in official Meta screen',
    whatYouDo: 'Sign in with Facebook and approve Page access.',
    whyRequired: 'ZEZEdit never asks for your Facebook password.',
    actionLabel: 'Check Authorization',
    expectedResult: 'ZEZEdit fetches your managed Facebook Pages.',
    commonErrors: [
      { error: 'Meta authorization cancelled', fix: 'Click Retry to restart authorization.' },
    ],
    kind: 'permissions',
  },
  {
    title: 'Retrieve managed Facebook Pages',
    whatYouDo: 'Inspect the list of Facebook Pages returned by Meta Graph API.',
    whyRequired: 'Allows you to connect multiple Pages independently (e.g., Page A and Page B).',
    actionLabel: 'Proceed to Page Selection',
    expectedResult: 'Each Page is shown with its publishing task eligibility.',
    commonErrors: [
      { error: 'Facebook Page missing', fix: 'Ensure you selected the Page during the Meta consent dialog.' },
    ],
    kind: 'discover',
  },
  {
    title: 'Select one or more Pages',
    whatYouDo: 'Check the Facebook Pages you want to connect and optionally set custom labels.',
    whyRequired: 'Each Page receives its own independent encrypted Page Access Token.',
    actionLabel: 'Validate Page Access',
    expectedResult: 'Selected Pages are verified for CREATE_CONTENT permission.',
    commonErrors: [],
    kind: 'discover',
  },
  {
    title: 'Validate Page publishing capability',
    whatYouDo: 'Confirm each selected Page has a valid Page Access Token.',
    whyRequired: 'User tokens cannot publish directly to Pages; Page tokens are required.',
    actionLabel: 'Save Connections',
    expectedResult: 'Pages are encrypted and stored.',
    commonErrors: [],
    kind: 'validate',
  },
  {
    title: 'Save Page connections',
    whatYouDo: 'Persist each selected Facebook Page in Social Accounts.',
    whyRequired: 'Enables independent selection and status tracking per Page.',
    actionLabel: 'Finish Setup',
    expectedResult: 'All selected Pages are marked Connected.',
    commonErrors: [],
    kind: 'validate',
  },
  {
    title: 'Facebook Pages connected',
    whatYouDo: 'Review your connected Facebook Pages and their statuses.',
    whyRequired: 'Confirms ready state in Social Accounts.',
    actionLabel: 'Done',
    expectedResult: 'Pages are visible in Social Accounts.',
    commonErrors: [],
    kind: 'complete',
  },
];

const STEPS_BY_PLATFORM: Record<WizardPlatform, WizardStepDef[]> = {
  youtube: YOUTUBE_STEPS,
  instagram: INSTAGRAM_STEPS,
  facebook: FACEBOOK_STEPS,
};

const WIZARD_STORAGE_KEY = 'zezedit_social_wizard_progress';

interface SavedWizardProgress {
  platform: WizardPlatform;
  stepIndex: number;
  sessionId?: string | null;
}

interface SocialConnectionWizardProps {
  isOpen: boolean;
  platform: WizardPlatform;
  platformInfo?: SocialPlatformInfo;
  initialSessionId?: string | null;
  onClose: () => void;
  onConnected: (accounts: SocialAccountResponse[]) => void;
  onCredentialsSaved?: () => void;
  onOpenSetupGuide: () => void;
}

export const SocialConnectionWizard: React.FC<SocialConnectionWizardProps> = ({
  isOpen,
  platform,
  platformInfo,
  initialSessionId,
  onClose,
  onConnected,
  onCredentialsSaved,
  onOpenSetupGuide,
}) => {
  const steps = STEPS_BY_PLATFORM[platform];
  const [stepIndex, setStepIndex] = useState(0);
  const [sessionId, setSessionId] = useState<string | null>(initialSessionId || null);
  const [sessionStatus, setSessionStatus] = useState<OAuthSessionStatusResponse | null>(null);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [labels, setLabels] = useState<Record<string, string>>({});
  const [connectedAccounts, setConnectedAccounts] = useState<SocialAccountResponse[]>([]);
  const [busy, setBusy] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [showHelp, setShowHelp] = useState(false);
  const [cfgClientId, setCfgClientId] = useState('');
  const [cfgClientSecret, setCfgClientSecret] = useState('');
  const [savingCreds, setSavingCreds] = useState(false);
  const [copiedRedirect, setCopiedRedirect] = useState(false);

  const handleSaveInlineCredentials = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!cfgClientId.trim() || !cfgClientSecret.trim()) {
      setErrorMsg('Please enter both App/Client ID and App/Client Secret.');
      return;
    }
    setSavingCreds(true);
    setErrorMsg(null);
    try {
      const targetPlat = platform === 'youtube' ? 'youtube' : 'meta';
      await savePlatformCredentials(targetPlat, {
        client_id: cfgClientId.trim(),
        client_secret: cfgClientSecret.trim(),
      });
      setCfgClientSecret('');
      onCredentialsSaved?.();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save app credentials.');
    } finally {
      setSavingCreds(false);
    }
  };

  // Restore safe wizard progress (only platform, stepIndex, sessionId — never secrets)
  useEffect(() => {
    if (!isOpen) return;
    setErrorMsg(null);
    if (initialSessionId) {
      setSessionId(initialSessionId);
      const discoverIdx = steps.findIndex((s) => s.kind === 'discover');
      setStepIndex(discoverIdx >= 0 ? discoverIdx : 0);
      return;
    }
    try {
      const raw = window.sessionStorage.getItem(WIZARD_STORAGE_KEY);
      if (raw) {
        const parsed = JSON.parse(raw) as SavedWizardProgress;
        if (parsed.platform === platform) {
          setStepIndex(Math.min(parsed.stepIndex || 0, steps.length - 1));
          if (parsed.sessionId) setSessionId(parsed.sessionId);
          return;
        }
      }
    } catch {
      // ignore storage read errors
    }
    setStepIndex(0);
    setSessionId(null);
  }, [isOpen, platform, initialSessionId, steps]);

  useEffect(() => {
    if (!isOpen) return;
    try {
      const payload: SavedWizardProgress = { platform, stepIndex, sessionId };
      window.sessionStorage.setItem(WIZARD_STORAGE_KEY, JSON.stringify(payload));
    } catch {
      // ignore
    }
  }, [isOpen, platform, stepIndex, sessionId]);

  const loadSession = async (sid: string) => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const status = await fetchOAuthSessionStatus(sid);
      setSessionStatus(status);
      if (status.status === 'cancelled' || status.status === 'failed') {
        setErrorMsg(status.error_message || 'Authorization was not completed.');
      } else if (status.status === 'awaiting_selection') {
        const eligible = status.discovered_accounts.filter((a) => a.eligible);
        setSelectedIds(new Set(eligible.map((a) => a.account_id)));
        const initialLabels: Record<string, string> = {};
        status.discovered_accounts.forEach((a) => {
          initialLabels[a.account_id] = a.account_name;
        });
        setLabels(initialLabels);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to load authorization session.');
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (isOpen && sessionId) {
      void loadSession(sessionId);
    }
  }, [isOpen, sessionId]);

  if (!isOpen) return null;

  const currentStep = steps[stepIndex] || steps[0];

  const clearProgressAndClose = () => {
    try {
      window.sessionStorage.removeItem(WIZARD_STORAGE_KEY);
    } catch {
      // ignore
    }
    onClose();
  };

  const handleStartAuthorization = async () => {
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await startSocialOAuth({ platform });
      setSessionId(res.session_id);
      try {
        window.sessionStorage.setItem(
          WIZARD_STORAGE_KEY,
          JSON.stringify({ platform, stepIndex: stepIndex + 1, sessionId: res.session_id })
        );
      } catch {
        // ignore
      }
      window.location.assign(res.authorization_url);
    } catch (err) {
      setErrorMsg(
        err instanceof Error
          ? err.message
          : 'Could not start official authorization. Check application OAuth configuration.'
      );
    } finally {
      setBusy(false);
    }
  };

  const handleFinalizeSelection = async () => {
    if (!sessionId || selectedIds.size === 0) return;
    setBusy(true);
    setErrorMsg(null);
    try {
      const res = await finalizeSocialOAuthSession(sessionId, {
        selected_account_ids: Array.from(selectedIds),
        labels,
      });
      setConnectedAccounts(res.connected_accounts);
      onConnected(res.connected_accounts);
      setStepIndex(steps.length - 1);
      try {
        window.sessionStorage.removeItem(WIZARD_STORAGE_KEY);
      } catch {
        // ignore
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Failed to save selected accounts.');
    } finally {
      setBusy(false);
    }
  };

  const handlePrimaryAction = async () => {
    setErrorMsg(null);
    if (currentStep.kind === 'authorize') {
      await handleStartAuthorization();
      return;
    }
    if (currentStep.kind === 'permissions') {
      if (sessionId) {
        await loadSession(sessionId);
      }
      setStepIndex((i) => Math.min(i + 1, steps.length - 1));
      return;
    }
    if (currentStep.kind === 'discover' || currentStep.kind === 'validate') {
      const nextStep = steps[stepIndex + 1];
      if (nextStep && nextStep.kind === 'complete') {
        await handleFinalizeSelection();
      } else {
        setStepIndex((i) => Math.min(i + 1, steps.length - 1));
      }
      return;
    }
    if (currentStep.kind === 'complete') {
      clearProgressAndClose();
      return;
    }
    setStepIndex((i) => Math.min(i + 1, steps.length - 1));
  };

  const renderIcon = () => {
    if (platform === 'youtube') return <Youtube className="w-5 h-5 text-red-400" />;
    if (platform === 'instagram') return <Instagram className="w-5 h-5 text-pink-400" />;
    return <Facebook className="w-5 h-5 text-blue-400" />;
  };

  const toggleAccount = (item: DiscoveredAccountItem) => {
    if (!item.eligible) return;
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(item.account_id)) next.delete(item.account_id);
      else next.add(item.account_id);
      return next;
    });
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 p-4 backdrop-blur-xs overflow-y-auto">
      <div className="w-full max-w-2xl rounded-2xl border border-border bg-surface shadow-2xl overflow-hidden flex flex-col max-h-[92vh]">
        {/* Header */}
        <div className="p-4 border-b border-border bg-canvas/70 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-lg bg-surface-hover border border-border">{renderIcon()}</div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-sm font-bold text-text-primary capitalize">Connect {platform}</h2>
                <Badge variant="info" className="text-[10px] font-mono">
                  STEP {stepIndex + 1} OF {steps.length}
                </Badge>
              </div>
              <p className="text-[11px] text-text-muted">
                Guided authorization — ZEZEdit never asks for your {platform} password.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setShowHelp((v) => !v)}
              className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition"
              title="Help & Common Errors"
            >
              <HelpCircle className="w-4 h-4" />
            </button>
            <button
              type="button"
              onClick={clearProgressAndClose}
              className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition"
              title="Cancel wizard"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Step progress bar */}
        <div className="h-1 w-full bg-surface-hover">
          <div
            className="h-full bg-indigo-500 transition-all duration-300"
            style={{ width: `${((stepIndex + 1) / steps.length) * 100}%` }}
          />
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-5 space-y-4">
          {/* Inline App Credentials Setup Form (No .env or code edits required) */}
          {platformInfo && platformInfo.oauth_configured === false && (
            <div className="p-4 rounded-xl bg-amber-950/40 border border-amber-700/50 text-amber-100 text-xs space-y-3">
              <div className="flex items-center justify-between gap-2">
                <div className="font-semibold flex items-center gap-1.5 text-amber-300">
                  <Key className="w-4 h-4 shrink-0" />
                  <span>
                    {platform === 'youtube'
                      ? 'Enter Google OAuth App Credentials'
                      : `Enter Meta App Credentials (${platform === 'instagram' ? 'Instagram & Facebook' : 'Facebook'})`}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={onOpenSetupGuide}
                  className="text-[11px] text-indigo-300 hover:underline font-medium shrink-0"
                >
                  Full Setup Guide →
                </button>
              </div>

              <p className="text-[11px] text-amber-200/80">
                Save your {platform === 'youtube' ? 'Google Client ID & Secret' : 'Meta App ID & App Secret'} below—stored encrypted in your local database without editing <code className="font-mono">.env</code>.
              </p>

              {platform !== 'youtube' && (
                <ol className="list-decimal pl-4 space-y-1 text-[11px] text-text-secondary">
                  <li>
                    Open{' '}
                    <a
                      href="https://developers.facebook.com/apps/"
                      target="_blank"
                      rel="noreferrer"
                      className="text-indigo-300 hover:underline inline-flex items-center gap-0.5"
                    >
                      Meta for Developers <ExternalLink className="w-3 h-3" />
                    </a>{' '}
                    and create an app (select <strong>Business</strong> / <strong>Manage Business Integrations</strong>).
                  </li>
                  <li>
                    In <strong>App Settings → Basic</strong>, copy your <strong>App ID</strong> and <strong>App Secret</strong>.
                  </li>
                  <li>
                    Add <strong>Facebook Login for Business</strong> → <strong>Settings</strong>, and paste this Redirect URI:
                  </li>
                </ol>
              )}

              {platformInfo.redirect_uri && (
                <div className="flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg bg-canvas border border-border font-mono text-[11px] text-text-secondary">
                  <span className="truncate">{platformInfo.redirect_uri}</span>
                  <button
                    type="button"
                    onClick={() => {
                      void navigator.clipboard.writeText(platformInfo.redirect_uri || '');
                      setCopiedRedirect(true);
                      setTimeout(() => setCopiedRedirect(false), 2000);
                    }}
                    className="text-indigo-300 hover:text-indigo-200 inline-flex items-center gap-1 shrink-0"
                  >
                    {copiedRedirect ? <Check className="w-3 h-3" /> : <Copy className="w-3 h-3" />}
                    <span>{copiedRedirect ? 'Copied' : 'Copy'}</span>
                  </button>
                </div>
              )}

              <form onSubmit={handleSaveInlineCredentials} className="space-y-2.5 pt-1">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                  <div>
                    <label className="block text-[11px] text-text-secondary mb-1">
                      {platform === 'youtube' ? 'Google Client ID' : 'Meta App ID'}
                    </label>
                    <input
                      type="text"
                      value={cfgClientId}
                      onChange={(e) => setCfgClientId(e.target.value)}
                      placeholder={platform === 'youtube' ? '123456-abc.apps.googleusercontent.com' : '123456789012345'}
                      className="w-full px-2.5 py-1.5 rounded-lg bg-canvas border border-border text-xs text-text-primary font-mono focus:outline-hidden focus:border-indigo-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] text-text-secondary mb-1">
                      {platform === 'youtube' ? 'Google Client Secret' : 'Meta App Secret'}
                    </label>
                    <input
                      type="password"
                      value={cfgClientSecret}
                      onChange={(e) => setCfgClientSecret(e.target.value)}
                      placeholder="Paste secret here"
                      className="w-full px-2.5 py-1.5 rounded-lg bg-canvas border border-border text-xs text-text-primary font-mono focus:outline-hidden focus:border-indigo-500"
                    />
                  </div>
                </div>
                <div className="flex justify-end">
                  <Button
                    type="submit"
                    size="sm"
                    variant="primary"
                    isLoading={savingCreds}
                    leftIcon={<Save className="w-3.5 h-3.5" />}
                  >
                    Save &amp; Unlock Connect
                  </Button>
                </div>
              </form>
            </div>
          )}

          {/* Step Guidance Card */}
          <div className="space-y-3">
            <h3 className="text-base font-bold text-text-primary">{currentStep.title}</h3>

            <div className="p-3.5 rounded-xl bg-canvas border border-border space-y-2 text-xs">
              <div>
                <span className="font-semibold text-text-secondary">What to do: </span>
                <span className="text-text-secondary">{currentStep.whatYouDo}</span>
              </div>
              <div>
                <span className="font-semibold text-text-secondary">Why it is required: </span>
                <span className="text-text-muted">{currentStep.whyRequired}</span>
              </div>
              <div>
                <span className="font-semibold text-emerald-400">Expected result: </span>
                <span className="text-text-secondary">{currentStep.expectedResult}</span>
              </div>
            </div>
          </div>

          {/* Error Display + Retry */}
          {errorMsg && (
            <div className="p-3.5 rounded-xl bg-red-950/60 border border-red-800/50 text-red-200 text-xs space-y-2">
              <div className="flex items-start gap-2">
                <AlertCircle className="w-4 h-4 text-red-400 shrink-0 mt-0.5" />
                <span>{errorMsg}</span>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void handleStartAuthorization()}
                  className="text-xs border-red-700/50 text-red-200 hover:bg-red-900/40"
                  leftIcon={<RefreshCw className="w-3 h-3" />}
                >
                  Retry Authorization
                </Button>
              </div>
            </div>
          )}

          {/* Discovered Accounts Selection (Discover / Validate steps) */}
          {(currentStep.kind === 'discover' || currentStep.kind === 'validate') && sessionStatus && (
            <div className="space-y-2.5">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-text-secondary">
                  Discovered {platform === 'youtube' ? 'Channels' : platform === 'facebook' ? 'Pages' : 'Accounts'} (
                  {sessionStatus.discovered_accounts.length})
                </span>
                {sessionId && (
                  <button
                    type="button"
                    onClick={() => void loadSession(sessionId)}
                    className="text-[11px] text-indigo-400 hover:underline flex items-center gap-1"
                  >
                    <RefreshCw className="w-3 h-3" />
                    Refresh
                  </button>
                )}
              </div>

              {sessionStatus.discovered_accounts.length === 0 ? (
                <div className="p-4 rounded-xl bg-canvas border border-border text-xs text-text-muted">
                  No eligible accounts were discovered yet. Complete authorization first or retry.
                </div>
              ) : (
                <div className="space-y-2">
                  {sessionStatus.discovered_accounts.map((item) => {
                    const checked = selectedIds.has(item.account_id);
                    return (
                      <div
                        key={item.account_id}
                        className={`p-3 rounded-xl border transition space-y-2 ${
                          !item.eligible
                            ? 'border-amber-800/40 bg-amber-950/20 opacity-85'
                            : checked
                            ? 'border-indigo-500 bg-indigo-950/25'
                            : 'border-border bg-canvas'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-3">
                          <label className="flex items-center gap-2.5 cursor-pointer flex-1 min-w-0">
                            <input
                              type="checkbox"
                              checked={checked}
                              disabled={!item.eligible}
                              onChange={() => toggleAccount(item)}
                              className="rounded bg-surface border-border text-indigo-600"
                            />
                            <div className="min-w-0">
                              <div className="text-xs font-bold text-text-primary truncate">
                                {item.account_name}
                              </div>
                              <div className="text-[10px] font-mono text-text-muted">
                                ID: {item.account_id} • Type: {item.account_type}
                              </div>
                            </div>
                          </label>
                          <Badge variant={item.eligible ? 'success' : 'warning'} className="text-[10px]">
                            {item.eligible ? 'Eligible' : 'Unsupported'}
                          </Badge>
                        </div>

                        {!item.eligible && item.eligibility_reason && (
                          <div className="text-[11px] text-amber-300 bg-amber-950/40 p-2 rounded-lg">
                            {item.eligibility_reason}
                          </div>
                        )}

                        {item.eligible && checked && (
                          <div className="pt-1">
                            <label className="text-[10px] text-text-muted block mb-1">
                              Display Label in ZEZEdit (optional)
                            </label>
                            <input
                              type="text"
                              value={labels[item.account_id] || ''}
                              onChange={(e) =>
                                setLabels((prev) => ({ ...prev, [item.account_id]: e.target.value }))
                              }
                              placeholder={item.account_name}
                              className="w-full px-2.5 py-1.5 text-xs rounded-lg bg-surface border border-border text-text-primary"
                            />
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          )}

          {/* Completion Summary */}
          {currentStep.kind === 'complete' && (
            <div className="p-4 rounded-xl bg-emerald-950/40 border border-emerald-800/50 space-y-2.5 text-xs">
              <div className="flex items-center gap-2 text-emerald-300 font-bold">
                <CheckCircle2 className="w-4 h-4" />
                <span>Connection saved and encrypted with AES-256-GCM</span>
              </div>
              {connectedAccounts.map((acc) => (
                <div key={acc.id} className="p-2.5 rounded-lg bg-canvas/70 border border-emerald-900/40 space-y-1">
                  <div className="font-semibold text-text-primary">
                    {acc.user_label || acc.account_name}
                  </div>
                  <div className="text-[11px] font-mono text-text-muted">
                    ID: {acc.account_id || acc.id} • Status: {acc.connection_status}
                  </div>
                  <div className="text-[10px] text-text-muted">
                    Connected: {new Date(acc.authorized_at || acc.created_at).toLocaleString()}
                  </div>
                </div>
              ))}
            </div>
          )}

          {/* Troubleshooting / Common Errors Accordion */}
          {currentStep.commonErrors.length > 0 && (
            <details
              open={showHelp}
              className="p-3 rounded-xl bg-canvas/70 border border-border text-[11px] group"
            >
              <summary className="font-semibold text-text-muted hover:text-text-secondary cursor-pointer flex items-center justify-between select-none">
                <span className="flex items-center gap-1.5">
                  <HelpCircle className="w-3.5 h-3.5 text-indigo-400" />
                  <span>Troubleshooting Tips & Common Questions</span>
                </span>
                <span className="text-[10px] text-text-muted group-open:rotate-180 transition-transform">▼</span>
              </summary>
              <div className="pt-2 space-y-1.5 border-t border-border/60 mt-2">
                {currentStep.commonErrors.map((ce, idx) => (
                  <div key={idx} className="text-text-muted">
                    <span className="text-text-secondary font-medium">{ce.error}:</span> {ce.fix}
                  </div>
                ))}
              </div>
            </details>
          )}
        </div>

        {/* Footer Controls */}
        <div className="p-4 border-t border-border bg-canvas/70 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Button
              variant="ghost"
              size="sm"
              onClick={clearProgressAndClose}
              className="text-xs text-text-muted"
            >
              Cancel
            </Button>
            {stepIndex > 0 && currentStep.kind !== 'complete' && (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setStepIndex((i) => Math.max(0, i - 1))}
                className="text-xs"
                leftIcon={<ArrowLeft className="w-3.5 h-3.5" />}
              >
                Previous
              </Button>
            )}
          </div>

          <Button
            variant="primary"
            size="sm"
            disabled={
              busy ||
              (currentStep.kind === 'authorize' && platformInfo?.oauth_configured === false) ||
              ((currentStep.kind === 'discover' || currentStep.kind === 'validate') &&
                steps[stepIndex + 1]?.kind === 'complete' &&
                selectedIds.size === 0)
            }
            onClick={() => void handlePrimaryAction()}
            className="text-xs"
            rightIcon={
              busy ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : currentStep.kind === 'authorize' ? (
                <ExternalLink className="w-3.5 h-3.5" />
              ) : (
                <ArrowRight className="w-3.5 h-3.5" />
              )
            }
          >
            {busy ? 'Working...' : currentStep.actionLabel}
          </Button>
        </div>
      </div>
    </div>
  );
};
