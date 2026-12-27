import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  HelpCircle,
  Key,
  Lock,
  Power,
  RefreshCw,
  RotateCw,
  Shield,
  Trash2,
  X,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Tooltip } from '../../components/ui/Tooltip';
import { useToast } from '../../components/system/ToastNotificationCenter';
import {
  fetchConfigurationCenterStatus,
  fetchConfigurationGuides,
  importCredentialsFromEnv,
  removePlatformCredentials,
  savePlatformCredentials,
  testPlatformConfiguration,
  togglePlatformConfiguration,
} from '../../services/apiClient';
import {
  ConfigurationCenterStatusResponse,
  PlatformConfigSummary,
  SetupGuideSection,
} from '../../types/social';

interface SocialConfigurationCenterProps {
  socialPublishingEnabled?: boolean;
  onNavigateToAccounts?: () => void;
}

export const SocialConfigurationCenter: React.FC<SocialConfigurationCenterProps> = ({
  socialPublishingEnabled = true,
  onNavigateToAccounts,
}) => {
  const toast = useToast();
  const [loading, setLoading] = useState<boolean>(true);
  const [status, setStatus] = useState<ConfigurationCenterStatusResponse | null>(null);
  const [guides, setGuides] = useState<SetupGuideSection[]>([]);
  const [selectedGuidePlatform, setSelectedGuidePlatform] = useState<string>('youtube');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Edit / Add Modal State
  const [editingPlatform, setEditingPlatform] = useState<PlatformConfigSummary | null>(null);
  const [clientIdInput, setClientIdInput] = useState<string>('');
  const [clientSecretInput, setClientSecretInput] = useState<string>('');
  const [savingCredentials, setSavingCredentials] = useState<boolean>(false);

  // Delete Modal State
  const [deletingPlatform, setDeletingPlatform] = useState<PlatformConfigSummary | null>(null);
  const [deletingForce, setDeletingForce] = useState<boolean>(false);
  const [deletingLoading, setDeletingLoading] = useState<boolean>(false);

  // Testing & Toggle Loaders
  const [testingPlatform, setTestingPlatform] = useState<string | null>(null);
  const [togglingPlatform, setTogglingPlatform] = useState<string | null>(null);

  // Import from .env Modal State
  const [importModalOpen, setImportModalOpen] = useState<boolean>(false);
  const [importOverwrite, setImportOverwrite] = useState<boolean>(false);
  const [importing, setImporting] = useState<boolean>(false);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const [statusRes, guidesRes] = await Promise.all([
        fetchConfigurationCenterStatus(),
        fetchConfigurationGuides().catch(() => []),
      ]);
      setStatus(statusRes);
      setGuides(guidesRes);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to load configuration status.');
    } finally {
      setLoading(false);
    }
  }, [toast]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const handleCopy = (text: string, label: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(label);
    toast.success(`Copied ${label} to clipboard.`);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const handleToggle = async (platform: string, currentEnabled: boolean) => {
    setTogglingPlatform(platform);
    try {
      await togglePlatformConfiguration(platform, { is_enabled: !currentEnabled });
      toast.success(`${platform.toUpperCase()} integration ${!currentEnabled ? 'enabled' : 'disabled'}.`);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to toggle platform.');
    } finally {
      setTogglingPlatform(null);
    }
  };

  const handleTest = async (platform: string) => {
    setTestingPlatform(platform);
    try {
      const result = await testPlatformConfiguration(platform);
      if (result.status === 'valid') {
        toast.success(result.message, { title: `${platform.toUpperCase()} Configuration Valid` });
      } else {
        toast.error(result.message, { title: `${platform.toUpperCase()} Configuration Invalid` });
      }
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Validation request failed.');
    } finally {
      setTestingPlatform(null);
    }
  };

  const openEditModal = (platform: PlatformConfigSummary) => {
    setEditingPlatform(platform);
    setClientIdInput(platform.client_id || '');
    setClientSecretInput('');
  };

  const handleSaveCredentials = async () => {
    if (!editingPlatform) return;
    if (!clientIdInput.trim()) {
      toast.error('Client ID or App ID cannot be empty.');
      return;
    }
    setSavingCredentials(true);
    try {
      await savePlatformCredentials(editingPlatform.platform, {
        client_id: clientIdInput.trim(),
        client_secret: clientSecretInput.trim() ? clientSecretInput.trim() : undefined,
      });
      toast.success(`${editingPlatform.name} credentials saved securely.`);
      setEditingPlatform(null);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to save credentials.');
    } finally {
      setSavingCredentials(false);
    }
  };

  const handleDeleteCredentials = async () => {
    if (!deletingPlatform) return;
    setDeletingLoading(true);
    try {
      const res = await removePlatformCredentials(deletingPlatform.platform, deletingForce);
      toast.success(`Removed ${deletingPlatform.name} credentials. ${res.warning_message}`);
      setDeletingPlatform(null);
      setDeletingForce(false);
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to remove credentials.');
    } finally {
      setDeletingLoading(false);
    }
  };

  const handleImportEnv = async () => {
    setImporting(true);
    try {
      const res = await importCredentialsFromEnv({ overwrite: importOverwrite });
      if (res.conflicts.length > 0 && !importOverwrite) {
        toast.warning(res.message, { title: 'Configuration Conflict Detected' });
      } else {
        toast.success(res.message);
        setImportModalOpen(false);
      }
      await loadData();
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to import from .env.');
    } finally {
      setImporting(false);
    }
  };

  const renderSourceBadge = (source: string) => {
    switch (source) {
      case 'database':
        return <Badge variant="success">Database (Web Managed)</Badge>;
      case 'imported_env':
        return <Badge variant="info">Imported from .env</Badge>;
      case 'environment':
        return <Badge variant="warning">Environment (.env)</Badge>;
      default:
        return <Badge variant="default">Not Configured</Badge>;
    }
  };

  const renderValidationBadge = (status: string, error?: string | null) => {
    switch (status) {
      case 'valid':
        return (
          <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
            <CheckCircle2 className="w-3.5 h-3.5" /> Validated
          </span>
        );
      case 'invalid':
        return (
          <span
            className="inline-flex items-center gap-1 text-xs text-rose-400 cursor-help"
            title={error || 'Validation failed'}
          >
            <AlertCircle className="w-3.5 h-3.5" /> Invalid Configuration
          </span>
        );
      default:
        return (
          <span className="inline-flex items-center gap-1 text-xs text-text-muted">
            <HelpCircle className="w-3.5 h-3.5" /> Not Validated
          </span>
        );
    }
  };

  return (
    <div className="max-w-6xl mx-auto px-4 py-6 space-y-8">
      {/* Top Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-border">
        <div>
          <div className="flex items-center gap-3">
            {onNavigateToAccounts && (
              <Button
                variant="ghost"
                size="sm"
                onClick={onNavigateToAccounts}
                className="gap-1.5 text-text-muted hover:text-text-primary pl-0"
              >
                <ArrowLeft className="w-4 h-4" /> Back to Accounts
              </Button>
            )}
            <h1 className="text-xl font-bold text-text-primary tracking-tight flex items-center gap-2">
              Social Platform Configuration Center
              <Tooltip content="Manage Google Cloud & Meta OAuth credentials for official social API integrations without editing .env." side="bottom">
                <span className="inline-flex items-center justify-center w-4 h-4 rounded-full border border-border text-[10px] font-normal text-text-muted cursor-help">?</span>
              </Tooltip>
            </h1>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <Button
            variant="outline"
            size="sm"
            onClick={() => setImportModalOpen(true)}
            className="gap-2 text-xs"
            disabled={loading}
          >
            <Download className="w-3.5 h-3.5" /> Import from .env
            {status?.has_env_credentials && (
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" title="Credentials found in .env" />
            )}
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => void loadData()}
            className="gap-1.5 text-xs"
            disabled={loading}
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} /> Refresh
          </Button>
        </div>
      </div>

      {/* Feature Flag Disabled Notice */}
      {!socialPublishingEnabled && (
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-start gap-3 text-amber-300">
          <AlertTriangle className="w-5 h-5 shrink-0 mt-0.5" />
          <div className="text-sm">
            <span className="font-semibold block">Social Publishing Subsystem is Currently Disabled</span>
            <p className="text-xs text-amber-200/80 mt-0.5">
              To enable social publishing and connect social accounts, set <code className="font-mono bg-black/30 px-1 py-0.5 rounded">ZEZEDIT_SOCIAL_PUBLISHING_ENABLED=true</code> in your local <code className="font-mono">.env</code>. You can still manage developer credentials and view setup guides here.
            </p>
          </div>
        </div>
      )}

      {/* SECTION B — Configuration Health Status Banner */}
      <div className="rounded-xl border border-border bg-surface p-5 space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-text-primary flex items-center gap-2">
            <Shield className="w-4 h-4 text-indigo-400" /> System Configuration Health
          </h2>
          <Badge
            variant={
              status?.overall_status === 'ready'
                ? 'success'
                : status?.overall_status === 'partially_configured'
                ? 'info'
                : status?.overall_status === 'blocked'
                ? 'danger'
                : 'warning'
            }
          >
            {status?.overall_status === 'ready'
              ? 'Ready for Publishing'
              : status?.overall_status === 'partially_configured'
              ? 'Partially Configured'
              : status?.overall_status === 'blocked'
              ? 'Configuration Blocked'
              : 'Missing Credentials'}
          </Badge>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-4 text-xs">
          {/* 1. Master Encryption Key */}
          <div className="p-3 rounded-lg bg-canvas border border-border/60 space-y-1">
            <span className="text-text-muted flex items-center gap-1.5">
              <Lock className="w-3.5 h-3.5 text-indigo-400" /> Master Key Status
            </span>
            <div className="font-medium text-text-primary flex items-center gap-1.5 pt-0.5">
              {status?.encryption_key_status === 'valid' ? (
                <span className="text-emerald-400 flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5" /> 256-Bit Key Configured
                </span>
              ) : status?.encryption_key_status === 'invalid' ? (
                <span className="text-rose-400 flex items-center gap-1">
                  <AlertCircle className="w-3.5 h-3.5" /> Invalid Key Length
                </span>
              ) : (
                <span className="text-amber-400 flex items-center gap-1">
                  <AlertCircle className="w-3.5 h-3.5" /> Missing in .env
                </span>
              )}
            </div>
          </div>

          {/* 2. Feature Flag */}
          <div className="p-3 rounded-lg bg-canvas border border-border/60 space-y-1">
            <span className="text-text-muted flex items-center gap-1.5">
              <Power className="w-3.5 h-3.5 text-indigo-400" /> Subsystem Flag
            </span>
            <div className="font-medium text-text-primary flex items-center gap-1.5 pt-0.5">
              {status?.social_publishing_enabled ? (
                <span className="text-emerald-400 flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5" /> Enabled (Active)
                </span>
              ) : (
                <span className="text-text-muted flex items-center gap-1">Disabled in .env</span>
              )}
            </div>
          </div>

          {/* 3. Google Status */}
          <div className="p-3 rounded-lg bg-canvas border border-border/60 space-y-1">
            <span className="text-text-muted">Google / YouTube</span>
            <div className="font-medium text-text-primary pt-0.5">
              {(() => {
                const yt = status?.platforms.find((p) => p.platform === 'youtube');
                if (!yt || !yt.has_secret) {
                  return <span className="text-amber-400">Missing Credentials</span>;
                }
                return yt.is_enabled ? (
                  <span className="text-emerald-400">Active ({yt.config_source})</span>
                ) : (
                  <span className="text-text-muted">Disabled</span>
                );
              })()}
            </div>
          </div>

          {/* 4. Meta Status */}
          <div className="p-3 rounded-lg bg-canvas border border-border/60 space-y-1">
            <span className="text-text-muted">Meta (IG & FB)</span>
            <div className="font-medium text-text-primary pt-0.5">
              {(() => {
                const meta = status?.platforms.find((p) => p.platform === 'meta');
                if (!meta || !meta.has_secret) {
                  return <span className="text-amber-400">Missing Credentials</span>;
                }
                return meta.is_enabled ? (
                  <span className="text-emerald-400">Active ({meta.config_source})</span>
                ) : (
                  <span className="text-text-muted">Disabled</span>
                );
              })()}
            </div>
          </div>
        </div>

        {/* Required Actions Notice */}
        {status?.required_actions && status.required_actions.length > 0 && (
          <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/20 text-xs text-amber-300 space-y-1">
            <span className="font-semibold block">Required Actions:</span>
            <ul className="list-disc list-inside space-y-0.5 text-amber-200/90 pl-1">
              {status.required_actions.map((act, i) => (
                <li key={i}>{act}</li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {/* SECTION A — Platform Configuration Cards */}
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-text-primary">Platform Developer Integrations</h2>
          <span className="text-xs text-text-muted">Encrypted at rest with AES-256-GCM. Secrets are never exposed.</span>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {status?.platforms.map((platform) => (
            <div
              key={platform.platform}
              className={`rounded-xl border transition-all p-5 flex flex-col justify-between bg-surface ${
                platform.has_secret && platform.is_enabled ? 'border-border' : 'border-border/60 opacity-90'
              }`}
            >
              <div className="space-y-4">
                {/* Platform Card Header */}
                <div className="flex items-start justify-between gap-3">
                  <div>
                    <h3 className="font-semibold text-text-primary text-base flex items-center gap-2">
                      {platform.name}
                    </h3>
                    <p className="text-xs text-text-muted mt-0.5">
                      {platform.platform === 'youtube'
                        ? 'Google OAuth 2.0 Web Application client for YouTube Shorts upload.'
                        : 'Meta Graph API Business App for Instagram Reels & Facebook Pages.'}
                    </p>
                  </div>
                  {renderSourceBadge(platform.config_source)}
                </div>

                {/* Details Breakdown */}
                <div className="space-y-2.5 p-3 rounded-lg bg-canvas border border-border/60 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-text-muted">
                      {platform.platform === 'youtube' ? 'Client ID' : 'App ID'}:
                    </span>
                    <span className="font-mono text-text-primary font-medium truncate max-w-[240px]">
                      {platform.client_id || <span className="text-text-muted italic">Not configured</span>}
                    </span>
                  </div>

                  <div className="flex items-center justify-between">
                    <span className="text-text-muted">
                      {platform.platform === 'youtube' ? 'Client Secret' : 'App Secret'}:
                    </span>
                    <span className="flex items-center gap-1.5 font-medium">
                      {platform.has_secret ? (
                        <span className="text-emerald-400 flex items-center gap-1">
                          <Lock className="w-3 h-3" /> Configured (Encrypted)
                        </span>
                      ) : (
                        <span className="text-amber-400 italic">Missing</span>
                      )}
                    </span>
                  </div>

                  <div className="flex items-center justify-between">
                    <span className="text-text-muted">Validation Status:</span>
                    {renderValidationBadge(platform.validation_status, platform.validation_error)}
                  </div>

                  <div className="flex items-center justify-between">
                    <span className="text-text-muted">Connected Accounts:</span>
                    <span className="text-text-secondary">
                      {platform.dependent_accounts_count} account(s) using credentials
                    </span>
                  </div>

                  <div className="flex items-center justify-between">
                    <span className="text-text-muted">Integration Status:</span>
                    <span className={platform.is_enabled ? 'text-emerald-400 font-medium' : 'text-text-muted'}>
                      {platform.is_enabled ? 'Enabled' : 'Disabled'}
                    </span>
                  </div>
                </div>

                {/* Redirect URI copy row */}
                <div className="text-xs space-y-1">
                  <div className="flex items-center justify-between text-text-muted">
                    <span>OAuth Redirect URI:</span>
                    <button
                      onClick={() => handleCopy(platform.redirect_uri, `${platform.platform} URI`)}
                      className="text-indigo-400 hover:text-indigo-300 flex items-center gap-1 transition"
                    >
                      {copiedKey === `${platform.platform} URI` ? (
                        <>
                          <Check className="w-3 h-3" /> Copied
                        </>
                      ) : (
                        <>
                          <Copy className="w-3 h-3" /> Copy URI
                        </>
                      )}
                    </button>
                  </div>
                  <div className="p-2 rounded bg-canvas border border-border/40 font-mono text-[11px] text-text-secondary truncate select-all">
                    {platform.redirect_uri}
                  </div>
                </div>
              </div>

              {/* Action Buttons */}
              <div className="pt-5 mt-4 border-t border-border flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={() => openEditModal(platform)}
                    className="text-xs"
                  >
                    {platform.has_secret ? 'Edit Credentials' : 'Add Credentials'}
                  </Button>

                  {platform.has_secret && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => void handleTest(platform.platform)}
                      disabled={testingPlatform === platform.platform}
                      className="text-xs gap-1"
                    >
                      <RotateCw className={`w-3 h-3 ${testingPlatform === platform.platform ? 'animate-spin' : ''}`} />
                      Test
                    </Button>
                  )}
                </div>

                <div className="flex items-center gap-1.5">
                  {platform.has_secret && (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => void handleToggle(platform.platform, platform.is_enabled)}
                      disabled={togglingPlatform === platform.platform}
                      className="text-xs text-text-muted hover:text-text-primary"
                      title={platform.is_enabled ? 'Disable Integration' : 'Enable Integration'}
                    >
                      {platform.is_enabled ? 'Disable' : 'Enable'}
                    </Button>
                  )}

                  {platform.config_source === 'database' || platform.config_source === 'imported_env' ? (
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setDeletingPlatform(platform)}
                      className="text-xs text-rose-400 hover:text-rose-300 hover:bg-rose-500/10 p-1.5"
                      title="Remove Credentials"
                    >
                      <Trash2 className="w-4 h-4" />
                    </Button>
                  ) : null}
                </div>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* SECTION C — Setup Instructions Accordion */}
      <div className="rounded-xl border border-border bg-surface p-6 space-y-5">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold text-text-primary flex items-center gap-2">
              <Key className="w-4 h-4 text-indigo-400" /> Developer Setup Instructions
            </h2>
            <p className="text-xs text-text-muted mt-0.5">
              Permanent step-by-step guides for creating and configuring developer portals.
            </p>
          </div>

          <div className="flex items-center gap-2 bg-canvas p-1 rounded-lg border border-border">
            <button
              onClick={() => setSelectedGuidePlatform('youtube')}
              className={`px-3 py-1 text-xs rounded-md font-medium transition ${
                selectedGuidePlatform === 'youtube'
                  ? 'bg-surface text-text-primary shadow-xs'
                  : 'text-text-muted hover:text-text-primary'
              }`}
            >
              Google / YouTube Guide
            </button>
            <button
              onClick={() => setSelectedGuidePlatform('meta')}
              className={`px-3 py-1 text-xs rounded-md font-medium transition ${
                selectedGuidePlatform === 'meta'
                  ? 'bg-surface text-text-primary shadow-xs'
                  : 'text-text-muted hover:text-text-primary'
              }`}
            >
              Meta (IG & FB) Guide
            </button>
          </div>
        </div>

        {/* Selected Guide Details */}
        {(() => {
          const guide = guides.find((g) => g.platform === selectedGuidePlatform);
          if (!guide) return <div className="text-xs text-text-muted">Loading instructions...</div>;

          return (
            <div className="space-y-6 pt-2">
              <div className="flex items-center justify-between p-3.5 rounded-lg bg-canvas border border-border/60">
                <div>
                  <h3 className="font-semibold text-sm text-text-primary">{guide.title}</h3>
                  <span className="text-xs text-text-muted">Official Portal: {guide.portal_name}</span>
                </div>
                <a
                  href={guide.portal_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-xs text-indigo-400 hover:text-indigo-300 font-medium"
                >
                  Open {guide.portal_name} <ExternalLink className="w-3.5 h-3.5" />
                </a>
              </div>

              {/* Numbered Steps */}
              <div className="space-y-3">
                {guide.steps.map((step) => (
                  <div
                    key={step.step_number}
                    className="p-4 rounded-lg bg-canvas border border-border/40 flex items-start gap-3.5"
                  >
                    <div className="w-6 h-6 rounded-full bg-indigo-500/20 text-indigo-400 text-xs font-bold flex items-center justify-center shrink-0 mt-0.5">
                      {step.step_number}
                    </div>
                    <div className="space-y-1.5 flex-1 min-w-0">
                      <div className="flex items-center justify-between">
                        <span className="font-medium text-xs text-text-primary">{step.title}</span>
                        {step.target_field && (
                          <span className="text-[10px] text-text-muted font-mono bg-surface px-1.5 py-0.5 rounded">
                            Field: {step.target_field}
                          </span>
                        )}
                      </div>
                      <p className="text-xs text-text-muted leading-relaxed">{step.instructions}</p>
                      {step.copyable_value && (
                        <div className="flex items-center gap-2 pt-1">
                          <code className="text-[11px] font-mono text-text-secondary bg-surface px-2 py-1 rounded border border-border/40 truncate flex-1 select-all">
                            {step.copyable_value}
                          </code>
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => handleCopy(step.copyable_value!, `Step ${step.step_number} value`)}
                            className="text-xs shrink-0 gap-1"
                          >
                            <Copy className="w-3 h-3" /> Copy
                          </Button>
                        </div>
                      )}
                    </div>
                  </div>
                ))}
              </div>

              {/* Scopes & Permissions */}
              <div className="p-4 rounded-lg bg-canvas border border-border/40 space-y-2">
                <span className="text-xs font-semibold text-text-primary block">Required Platform Scopes:</span>
                <div className="flex flex-wrap gap-1.5">
                  {guide.scopes.map((sc) => (
                    <code
                      key={sc}
                      onClick={() => handleCopy(sc, sc)}
                      className="text-[11px] font-mono text-indigo-300 bg-indigo-950/40 border border-indigo-800/40 px-2 py-0.5 rounded cursor-pointer hover:bg-indigo-900/40 transition"
                      title="Click to copy scope"
                    >
                      {sc}
                    </code>
                  ))}
                </div>
              </div>

              {/* Common Errors & Solutions */}
              {guide.common_errors.length > 0 && (
                <div className="space-y-2">
                  <span className="text-xs font-semibold text-text-primary block">Common Configuration Issues:</span>
                  <div className="space-y-2">
                    {guide.common_errors.map((err, idx) => (
                      <div
                        key={idx}
                        className="p-3 rounded-lg bg-canvas border border-border/40 text-xs space-y-1"
                      >
                        <span className="font-semibold text-amber-300 block">{err.error}</span>
                        <p className="text-text-muted text-[11px]">{err.solution}</p>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </div>
          );
        })()}
      </div>

      {/* Edit / Add Credentials Modal */}
      {editingPlatform && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
          <div className="bg-surface border border-border rounded-xl shadow-2xl max-w-md w-full p-6 space-y-5 animate-in fade-in zoom-in-95 duration-150">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-text-primary">
                {editingPlatform.has_secret ? 'Update' : 'Add'} {editingPlatform.name} Credentials
              </h3>
              <button
                onClick={() => setEditingPlatform(null)}
                className="text-text-muted hover:text-text-primary p-1"
                aria-label="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="space-y-4 text-xs">
              <div className="space-y-1.5">
                <label className="font-medium text-text-secondary block">
                  {editingPlatform.platform === 'youtube' ? 'Google OAuth Client ID' : 'Meta App ID'}
                </label>
                <input
                  type="text"
                  value={clientIdInput}
                  onChange={(e) => setClientIdInput(e.target.value)}
                  placeholder={
                    editingPlatform.platform === 'youtube'
                      ? '123456789-abc.apps.googleusercontent.com'
                      : '123456789012345'
                  }
                  className="w-full px-3 py-2 rounded-lg bg-canvas border border-border text-text-primary font-mono focus:outline-hidden focus:border-indigo-500"
                />
              </div>

              <div className="space-y-1.5">
                <label className="font-medium text-text-secondary block">
                  {editingPlatform.platform === 'youtube' ? 'Google OAuth Client Secret' : 'Meta App Secret'}
                </label>
                <input
                  type="password"
                  value={clientSecretInput}
                  onChange={(e) => setClientSecretInput(e.target.value)}
                  placeholder={
                    editingPlatform.has_secret
                      ? '•••••••••••• (Leave blank to keep existing secret)'
                      : 'Paste client secret here'
                  }
                  className="w-full px-3 py-2 rounded-lg bg-canvas border border-border text-text-primary font-mono focus:outline-hidden focus:border-indigo-500"
                />
                {editingPlatform.has_secret && (
                  <span className="text-[11px] text-text-muted block">
                    An encrypted secret is already saved. Leaving this field blank preserves your current secret.
                  </span>
                )}
              </div>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setEditingPlatform(null)}
                disabled={savingCredentials}
              >
                Cancel
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => void handleSaveCredentials()}
                disabled={savingCredentials}
                className="gap-1.5"
              >
                {savingCredentials && <RotateCw className="w-3 h-3 animate-spin" />} Save Credentials
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Delete Confirmation Modal */}
      {deletingPlatform && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
          <div className="bg-surface border border-rose-500/30 rounded-xl shadow-2xl max-w-md w-full p-6 space-y-5 animate-in fade-in zoom-in-95 duration-150">
            <div className="flex items-center gap-3 text-rose-400">
              <div className="p-2 rounded-lg bg-rose-500/10 border border-rose-500/20">
                <Trash2 className="w-5 h-5" />
              </div>
              <h3 className="text-base font-bold text-text-primary">
                Remove {deletingPlatform.name} Credentials
              </h3>
            </div>

            <div className="text-xs text-text-muted space-y-3">
              <p>
                Are you sure you want to remove stored developer application credentials for{' '}
                <strong className="text-text-primary">{deletingPlatform.name}</strong>?
              </p>

              {deletingPlatform.dependent_accounts_count > 0 && (
                <div className="p-3 rounded-lg bg-amber-500/10 border border-amber-500/30 text-amber-300 space-y-1">
                  <span className="font-semibold block flex items-center gap-1">
                    <AlertTriangle className="w-3.5 h-3.5" /> Dependent Accounts Warning
                  </span>
                  <p className="text-[11px] text-amber-200/90 leading-relaxed">
                    <strong>{deletingPlatform.dependent_accounts_count} connected account(s)</strong> depend on these credentials. Removing them will prevent automatic token refreshes and reconnects.
                  </p>
                  <label className="flex items-center gap-2 pt-2 text-xs text-text-primary cursor-pointer select-none">
                    <input
                      type="checkbox"
                      checked={deletingForce}
                      onChange={(e) => setDeletingForce(e.target.checked)}
                      className="rounded border-border"
                    />
                    I understand. Remove credentials anyway.
                  </label>
                </div>
              )}

              <p className="text-[11px] text-text-secondary">
                Your connected accounts, video projects, drafts, and publication audit logs will remain safe in the database.
              </p>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setDeletingPlatform(null);
                  setDeletingForce(false);
                }}
                disabled={deletingLoading}
              >
                Cancel
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => void handleDeleteCredentials()}
                disabled={deletingLoading || (deletingPlatform.dependent_accounts_count > 0 && !deletingForce)}
                className="gap-1.5"
              >
                {deletingLoading && <RotateCw className="w-3 h-3 animate-spin" />} Confirm Removal
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Import from .env Modal */}
      {importModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 backdrop-blur-xs p-4">
          <div className="bg-surface border border-border rounded-xl shadow-2xl max-w-md w-full p-6 space-y-5 animate-in fade-in zoom-in-95 duration-150">
            <div className="flex items-center justify-between">
              <h3 className="text-base font-bold text-text-primary flex items-center gap-2">
                <Download className="w-4 h-4 text-indigo-400" /> Import Credentials from .env
              </h3>
              <button
                onClick={() => setImportModalOpen(false)}
                className="text-text-muted hover:text-text-primary p-1"
                aria-label="Close"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="text-xs text-text-muted space-y-3">
              <p>
                ZEZEdit will read the recognized social configuration variables from your local <code className="font-mono bg-canvas px-1 py-0.5 rounded text-text-primary">.env</code> file, encrypt the secrets with your master encryption key, and store them securely in the database.
              </p>

              <div className="p-3 rounded-lg bg-canvas border border-border/60 space-y-1.5">
                <span className="font-semibold text-text-primary block">Available in .env:</span>
                <ul className="space-y-1 text-text-secondary pl-1">
                  {status?.env_platforms_available && status.env_platforms_available.length > 0 ? (
                    status.env_platforms_available.map((p) => (
                      <li key={p} className="flex items-center gap-1.5 text-emerald-400">
                        <CheckCircle2 className="w-3 h-3" /> {p === 'youtube' ? 'Google / YouTube' : 'Meta'} credentials detected
                      </li>
                    ))
                  ) : (
                    <li className="text-text-muted italic">No social credentials currently set in .env</li>
                  )}
                </ul>
              </div>

              <label className="flex items-center gap-2 text-xs text-text-primary cursor-pointer select-none pt-1">
                <input
                  type="checkbox"
                  checked={importOverwrite}
                  onChange={(e) => setImportOverwrite(e.target.checked)}
                  className="rounded border-border"
                />
                Overwrite existing database credentials if conflict exists
              </label>
            </div>

            <div className="flex items-center justify-end gap-2 pt-2 border-t border-border">
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setImportModalOpen(false)}
                disabled={importing}
              >
                Cancel
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => void handleImportEnv()}
                disabled={importing || !status?.has_env_credentials}
                className="gap-1.5"
              >
                {importing && <RotateCw className="w-3 h-3 animate-spin" />} Start Import
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
