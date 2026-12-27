import React, { useCallback, useEffect, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  CheckCircle2,
  Edit3,
  Facebook,
  HelpCircle,
  Instagram,
  Key,
  Loader2,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  X,
  Youtube,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import { Card } from '../../components/ui/Card';
import { Tooltip } from '../../components/ui/Tooltip';
import {
  disconnectSocialAccount,
  fetchSocialAccounts,
  fetchSocialPlatforms,
  fetchSocialTroubleshooting,
  updateSocialAccount,
  validateSocialAccount,
} from '../../services/apiClient';
import {
  SocialAccountResponse,
  SocialPlatformInfo,
  TroubleshootingItem,
} from '../../types/social';
import { SocialConnectionWizard, WizardPlatform } from './SocialConnectionWizard';
import { PlatformSetupGuideModal } from './PlatformSetupGuideModal';
import { PublishingDashboard } from './PublishingDashboard';
import { BulkSchedulerPanel } from './BulkSchedulerPanel';

export interface SocialAccountsPageProps {
  onNavigateToSettings?: () => void;
  onNavigateToDocs?: () => void;
}

export const SocialAccountsPage: React.FC<SocialAccountsPageProps> = ({
  onNavigateToSettings,
  onNavigateToDocs,
}) => {
  const [platforms, setPlatforms] = useState<SocialPlatformInfo[]>([]);
  const [accounts, setAccounts] = useState<SocialAccountResponse[]>([]);
  const [troubleshooting, setTroubleshooting] = useState<TroubleshootingItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  // Filter / View state
  const [mainTab, setMainTab] = useState<'accounts' | 'history' | 'bulk'>('accounts');
  const [expandedPlatform, setExpandedPlatform] = useState<string | null>(null);
  const [wizardPlatform, setWizardPlatform] = useState<WizardPlatform | null>(null);
  const [wizardSessionId, setWizardSessionId] = useState<string | null>(null);
  const [setupGuidePlatform, setSetupGuidePlatform] = useState<string | null>(null);
  const [showTroubleshooting, setShowTroubleshooting] = useState(false);

  // Label editing state
  const [editingLabelId, setEditingLabelId] = useState<string | null>(null);
  const [editingLabelValue, setEditingLabelValue] = useState('');

  // Disconnect confirmation modal
  const [disconnectTarget, setDisconnectTarget] = useState<SocialAccountResponse | null>(null);
  const [isDisconnecting, setIsDisconnecting] = useState(false);
  const [validatingId, setValidatingId] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [plats, accs, guide] = await Promise.all([
        fetchSocialPlatforms(),
        fetchSocialAccounts(),
        fetchSocialTroubleshooting(),
      ]);
      setPlatforms(plats);
      setAccounts(accs);
      setTroubleshooting(guide);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load Social Accounts.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();

    // Check if returning from OAuth callback (?oauth_session=...&platform=...)
    const params = new URLSearchParams(window.location.search);
    const sid = params.get('oauth_session');
    const plat = params.get('platform') as WizardPlatform | null;
    const errMessage = params.get('error_message');
    if (errMessage) {
      setError(errMessage);
    }
    if (sid && plat && ['youtube', 'instagram', 'facebook'].includes(plat)) {
      setWizardPlatform(plat);
      setWizardSessionId(sid);
      window.history.replaceState(null, '', '/social/accounts');
    }
  }, [loadData]);

  const showNotice = (msg: string) => {
    setToastMsg(msg);
    setTimeout(() => setToastMsg(null), 4000);
  };

  const handleSaveLabel = async (accountId: string) => {
    try {
      await updateSocialAccount(accountId, { user_label: editingLabelValue });
      setEditingLabelId(null);
      showNotice('Account display label updated.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update label.');
    }
  };

  const handleValidate = async (accountId: string) => {
    setValidatingId(accountId);
    setError(null);
    try {
      await validateSocialAccount(accountId);
      showNotice('Account authorization validated.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Validation failed.');
    } finally {
      setValidatingId(null);
    }
  };

  const handleConfirmDisconnect = async () => {
    if (!disconnectTarget) return;
    setIsDisconnecting(true);
    setError(null);
    try {
      await disconnectSocialAccount(disconnectTarget.id);
      setDisconnectTarget(null);
      showNotice('Account disconnected and stored credentials deleted.');
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to disconnect account.');
    } finally {
      setIsDisconnecting(false);
    }
  };

  const renderPlatformLogo = (plat: string, size = 'w-6 h-6') => {
    if (plat === 'youtube') return <Youtube className={`${size} text-red-400`} />;
    if (plat === 'instagram') return <Instagram className={`${size} text-pink-400`} />;
    return <Facebook className={`${size} text-blue-400`} />;
  };

  const statusBadgeVariant = (status?: string) => {
    switch (status) {
      case 'connected':
        return 'success';
      case 'expired':
      case 'requires_reconnection':
      case 'missing_permissions':
      case 'configuration_missing':
      case 'unsupported_account_type':
        return 'warning';
      case 'revoked':
      case 'temporarily_unavailable':
        return 'danger';
      default:
        return 'default';
    }
  };

  const visibleAccounts = expandedPlatform
    ? accounts.filter((a) => a.platform === expandedPlatform)
    : accounts;

  return (
    <div className="max-w-6xl mx-auto p-6 space-y-6">
      {/* Page Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold text-text-primary flex items-center gap-2">
            Social Accounts
            <Tooltip content="Connect YouTube channels, Instagram Professional accounts, and Facebook Pages once with official OAuth." side="bottom">
              <span className="inline-flex items-center justify-center w-4 h-4 rounded-full border border-border text-[10px] font-normal text-text-muted cursor-help">?</span>
            </Tooltip>
          </h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex flex-wrap rounded-lg bg-surface p-0.5 border border-border mr-2">
            <button
              type="button"
              onClick={() => setMainTab('accounts')}
              className={`px-3 py-1 rounded-md text-xs font-semibold transition ${
                mainTab === 'accounts'
                  ? 'bg-indigo-600 text-white shadow'
                  : 'text-text-muted hover:text-text-primary'
              }`}
            >
              Connected Accounts
            </button>
            <button
              type="button"
              onClick={() => setMainTab('history')}
              className={`px-3 py-1 rounded-md text-xs font-semibold transition ${
                mainTab === 'history'
                  ? 'bg-indigo-600 text-white shadow'
                  : 'text-text-muted hover:text-text-primary'
              }`}
            >
              Publishing History
            </button>
            <button
              type="button"
              onClick={() => setMainTab('bulk')}
              className={`px-3 py-1 rounded-md text-xs font-semibold transition ${
                mainTab === 'bulk'
                  ? 'bg-indigo-600 text-white shadow'
                  : 'text-text-muted hover:text-text-primary'
              }`}
            >
              Bulk Scheduler
            </button>
          </div>
          <Button
            variant="outline"
            size="sm"
            onClick={() => {
              window.history.pushState(null, '', '/social/settings');
              window.dispatchEvent(new PopStateEvent('popstate'));
            }}
            className="text-xs"
            leftIcon={<Key className="w-3.5 h-3.5" />}
          >
            Developer Settings
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => setShowTroubleshooting(true)}
            className="text-xs"
            leftIcon={<HelpCircle className="w-3.5 h-3.5" />}
          >
            Troubleshooting Guide
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void loadData()}
            disabled={loading}
            className="text-xs"
            leftIcon={<RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />}
          >
            Refresh
          </Button>
        </div>
      </div>

      {toastMsg && (
        <div className="p-3 rounded-xl bg-emerald-950/60 border border-emerald-800/50 text-emerald-200 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
          <span>{toastMsg}</span>
        </div>
      )}

      {error && (
        <div className="p-3 rounded-xl bg-red-950/60 border border-red-800/50 text-red-200 text-xs flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
            <span>{error}</span>
          </div>
          <button onClick={() => setError(null)} className="text-red-400 hover:text-red-200">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {mainTab === 'history' && (
        <PublishingDashboard
          onOpenManualFallback={(platform) => {
            setSetupGuidePlatform(platform);
          }}
        />
      )}

      {mainTab === 'bulk' && <BulkSchedulerPanel accounts={accounts} />}

      {mainTab === 'accounts' && (
        <>
          {/* Primary Platform Cards */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {platforms.map((plat) => {
          const count = accounts.filter((a) => a.platform === plat.platform).length;
          const activeCount = plat.connected_count ?? accounts.filter((a) => a.platform === plat.platform && a.connection_status === 'connected').length;
          return (
            <Card key={plat.platform} className="p-5 rounded-2xl border-border bg-surface flex flex-col justify-between space-y-4">
              <div className="space-y-3">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex items-center gap-3">
                    <div className="p-2.5 rounded-xl bg-surface border border-border">
                      {renderPlatformLogo(plat.platform)}
                    </div>
                    <div>
                      <h2 className="text-sm font-bold text-text-primary">{plat.name}</h2>
                      <div className="text-[11px] text-text-muted font-mono">
                        {count} account{count === 1 ? '' : 's'} ({activeCount} active)
                      </div>
                    </div>
                  </div>
                  <Badge variant={activeCount > 0 ? 'success' : plat.oauth_configured === false ? 'warning' : 'default'} className="text-[10px]">
                    {activeCount > 0 ? 'Connected' : plat.oauth_configured === false ? 'Setup Needed' : 'Not Connected'}
                  </Badge>
                </div>

                <p className="text-xs text-text-muted">{plat.description}</p>
              </div>

              <div className="pt-2 border-t border-border flex flex-wrap items-center gap-2">
                <Button
                  variant="primary"
                  size="sm"
                  onClick={() => {
                    setWizardSessionId(null);
                    setWizardPlatform(plat.platform as WizardPlatform);
                  }}
                  className="flex-1 text-xs"
                  leftIcon={<Plus className="w-3.5 h-3.5" />}
                >
                  Add Account
                </Button>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() =>
                    setExpandedPlatform((prev) => (prev === plat.platform ? null : plat.platform))
                  }
                  className="text-xs"
                >
                  {expandedPlatform === plat.platform ? 'Show All' : `View (${count})`}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setSetupGuidePlatform(plat.platform)}
                  className="text-xs px-2"
                  title="Persistent Setup Guide"
                >
                  <BookOpen className="w-3.5 h-3.5" />
                </Button>
              </div>
            </Card>
          );
        })}
      </div>

      {/* Connected Accounts List */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-bold text-text-primary">
            {expandedPlatform
              ? `Connected ${expandedPlatform.charAt(0).toUpperCase() + expandedPlatform.slice(1)} Accounts (${visibleAccounts.length})`
              : `All Connected Accounts (${visibleAccounts.length})`}
          </h2>
          {expandedPlatform && (
            <button
              type="button"
              onClick={() => setExpandedPlatform(null)}
              className="text-xs text-indigo-400 hover:underline"
            >
              Show all platforms
            </button>
          )}
        </div>

        {visibleAccounts.length === 0 ? (
          <Card className="p-8 rounded-2xl border-border bg-surface text-center space-y-2">
            <ShieldCheck className="w-8 h-8 text-text-muted mx-auto" />
            <div className="text-xs font-semibold text-text-secondary">No accounts connected yet</div>
            <p className="text-[11px] text-text-muted max-w-md mx-auto">
              Click <strong>Add Account</strong> on any platform card above to launch the guided step-by-step connection wizard.
            </p>
          </Card>
        ) : (
          <div className="space-y-3">
            {visibleAccounts.map((acc) => (
              <Card key={acc.id} className="p-4 rounded-xl border-border bg-surface space-y-3">
                <div className="flex flex-wrap items-start justify-between gap-4">
                  <div className="flex items-start gap-3 min-w-0">
                    <div className="p-2 rounded-lg bg-surface border border-border shrink-0">
                      {renderPlatformLogo(acc.platform, 'w-5 h-5')}
                    </div>

                    <div className="space-y-1 min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        {editingLabelId === acc.id ? (
                          <div className="flex items-center gap-1.5">
                            <input
                              type="text"
                              value={editingLabelValue}
                              onChange={(e) => setEditingLabelValue(e.target.value)}
                              className="px-2 py-1 text-xs rounded bg-canvas border border-indigo-500 text-text-primary"
                            />
                            <Button variant="primary" size="sm" onClick={() => void handleSaveLabel(acc.id)} className="text-[11px]">
                              Save
                            </Button>
                            <Button variant="ghost" size="sm" onClick={() => setEditingLabelId(null)} className="text-[11px]">
                              Cancel
                            </Button>
                          </div>
                        ) : (
                          <>
                            <h3 className="text-sm font-bold text-text-primary truncate">
                              {acc.user_label || acc.account_name}
                            </h3>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingLabelId(acc.id);
                                setEditingLabelValue(acc.user_label || acc.account_name);
                              }}
                              className="text-text-muted hover:text-text-primary"
                              title="Edit display label"
                            >
                              <Edit3 className="w-3 h-3" />
                            </button>
                          </>
                        )}
                        <Badge variant={statusBadgeVariant(acc.connection_status)} className="text-[10px] font-mono">
                          {acc.connection_status || 'connected'}
                        </Badge>
                      </div>

                      <div className="flex flex-wrap items-center gap-3 text-[11px] text-text-muted font-mono">
                        <span>Name: {acc.account_name}</span>
                        <span>•</span>
                        <span>ID: {acc.account_id || acc.id}</span>
                        {acc.account_type && (
                          <>
                            <span>•</span>
                            <span>Type: {acc.account_type}</span>
                          </>
                        )}
                      </div>

                      <div className="flex flex-wrap items-center gap-3 text-[10px] text-text-muted">
                        <span>Authorized: {new Date(acc.authorized_at || acc.created_at).toLocaleString()}</span>
                        {acc.last_validated_at && (
                          <span>• Last checked: {new Date(acc.last_validated_at).toLocaleString()}</span>
                        )}
                        {acc.token_expires_at && (
                          <span>• Expires: {new Date(acc.token_expires_at).toLocaleString()}</span>
                        )}
                      </div>

                      {acc.scopes && acc.scopes.length > 0 && (
                        <div className="flex flex-wrap items-center gap-1 pt-1">
                          {acc.scopes.map((sc) => (
                            <span key={sc} className="px-1.5 py-0.5 rounded bg-surface border border-border text-[10px] font-mono text-text-muted">
                              {sc.replace('https://www.googleapis.com/auth/', '')}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Actions */}
                  <div className="flex items-center gap-2 shrink-0">
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={validatingId === acc.id}
                      onClick={() => void handleValidate(acc.id)}
                      className="text-xs"
                      leftIcon={
                        validatingId === acc.id ? (
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <RefreshCw className="w-3.5 h-3.5" />
                        )
                      }
                    >
                      Validate
                    </Button>
                    {(acc.requires_reconnection || acc.is_expired || acc.connection_status !== 'connected') && (
                      <Button
                        variant="primary"
                        size="sm"
                        onClick={() => {
                          setWizardSessionId(null);
                          setWizardPlatform(acc.platform as WizardPlatform);
                        }}
                        className="text-xs"
                      >
                        Reconnect
                      </Button>
                    )}
                    <Button
                      variant="ghost"
                      size="sm"
                      onClick={() => setDisconnectTarget(acc)}
                      className="text-xs text-red-400 hover:bg-red-950/40"
                      leftIcon={<Trash2 className="w-3.5 h-3.5" />}
                    >
                      Disconnect
                    </Button>
                  </div>
                </div>

                {acc.status_reason && (
                  <div className="p-2.5 rounded-lg bg-amber-950/40 border border-amber-800/40 text-[11px] text-amber-200 flex items-center justify-between gap-2">
                    <span>
                      <strong>Status notice:</strong> {acc.status_reason}{' '}
                      {acc.suggested_action && <span className="text-amber-300">{acc.suggested_action}</span>}
                    </span>
                  </div>
                )}
              </Card>
            ))}
          </div>
        )}
      </div>

      {/* Guided Connection Wizard */}
      {wizardPlatform && (
        <SocialConnectionWizard
          isOpen={!!wizardPlatform}
          platform={wizardPlatform}
          platformInfo={platforms.find((p) => p.platform === wizardPlatform)}
          initialSessionId={wizardSessionId}
          onClose={() => {
            setWizardPlatform(null);
            setWizardSessionId(null);
          }}
          onConnected={() => {
            showNotice(`Connected ${wizardPlatform} account(s) securely.`);
            void loadData();
          }}
          onCredentialsSaved={() => {
            showNotice(`Saved ${wizardPlatform === 'youtube' ? 'YouTube' : 'Meta'} app credentials.`);
            void loadData();
          }}
          onOpenSetupGuide={() => {
            const p = wizardPlatform;
            setWizardPlatform(null);
            setSetupGuidePlatform(p);
          }}
        />
      )}

        </>
      )}

      {/* Disconnect Confirmation Modal */}
      {disconnectTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-md rounded-2xl border border-red-800/50 bg-surface p-6 space-y-4 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="p-2 rounded-full bg-red-950 text-red-400 border border-red-800/40">
                <ShieldAlert className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-text-primary">
                  Disconnect "{disconnectTarget.user_label || disconnectTarget.account_name}"?
                </h3>
                <p className="text-xs text-text-muted mt-1">
                  Review what happens when disconnecting this {disconnectTarget.platform} account:
                </p>
              </div>
            </div>

            <ul className="p-3 rounded-xl bg-canvas border border-border space-y-1.5 text-[11px] text-text-secondary list-disc list-inside">
              <li>ZEZEdit will revoke authorization (where supported) and delete stored credentials.</li>
              <li>This account will no longer be available for future publishing unless reconnected.</li>
              <li>Your existing publication history in ZEZEdit will remain preserved.</li>
              <li>Previously published videos on {disconnectTarget.platform} and your local project/export files will NOT be deleted.</li>
            </ul>

            <div className="flex items-center justify-end gap-2">
              <Button variant="secondary" size="sm" onClick={() => setDisconnectTarget(null)} disabled={isDisconnecting} className="text-xs">
                Cancel
              </Button>
              <Button
                variant="primary"
                size="sm"
                onClick={() => void handleConfirmDisconnect()}
                disabled={isDisconnecting}
                className="text-xs bg-red-600 hover:bg-red-500"
              >
                {isDisconnecting ? 'Disconnecting...' : 'Yes, Disconnect Account'}
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* Platform Setup Guide Modal */}
      {setupGuidePlatform && (
        <PlatformSetupGuideModal
          platformId={setupGuidePlatform}
          onClose={() => setSetupGuidePlatform(null)}
          onOpenDeveloperSettings={() => {
            setSetupGuidePlatform(null);
            if (onNavigateToSettings) {
              onNavigateToSettings();
            } else {
              window.location.href = '/social/settings';
            }
          }}
          onOpenMainDocs={() => {
            setSetupGuidePlatform(null);
            if (onNavigateToDocs) {
              onNavigateToDocs();
            } else {
              window.location.href = '/docs';
            }
          }}
        />
      )}

      {/* Troubleshooting Modal */}
      {showTroubleshooting && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs overflow-y-auto">
          <div className="w-full max-w-2xl rounded-2xl border border-border bg-surface p-6 space-y-4 shadow-2xl max-h-[85vh] flex flex-col">
            <div className="flex items-center justify-between border-b border-border pb-3">
              <h3 className="text-sm font-bold text-text-primary">Social Account Connection Troubleshooting</h3>
              <button onClick={() => setShowTroubleshooting(false)} className="text-text-muted hover:text-text-primary">
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="flex-1 overflow-y-auto space-y-2.5 pr-1">
              {troubleshooting.map((item) => (
                <div key={item.code} className="p-3 rounded-xl bg-canvas border border-border space-y-1 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-text-primary">{item.title}</span>
                    <span className="text-[10px] font-mono text-text-muted">{item.platforms.join(', ')}</span>
                  </div>
                  <p className="text-[11px] text-text-muted">
                    <strong className="text-text-secondary">Cause:</strong> {item.cause}
                  </p>
                  <p className="text-[11px] text-emerald-300">
                    <strong>Fix:</strong> {item.resolution}
                  </p>
                </div>
              ))}
            </div>
            <div className="pt-2 border-t border-border flex justify-end">
              <Button variant="secondary" size="sm" onClick={() => setShowTroubleshooting(false)} className="text-xs">
                Close
              </Button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
