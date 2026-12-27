import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  CheckSquare,
  Facebook,
  Instagram,
  Loader2,
  RefreshCw,
  Square,
  Youtube,
} from 'lucide-react';
import { Badge } from '../../components/ui/Badge';
import { Button } from '../../components/ui/Button';
import {
  fetchDestinationSession,
  updateDestinationPreferences,
} from '../../services/apiClient';
import {
  DestinationNotice,
  DestinationPreferenceMode,
  SocialAccountResponse,
} from '../../types/social';

interface DestinationSelectorProps {
  onSelectionChange?: (
    selectedIds: string[],
    selectedAccounts: SocialAccountResponse[],
    preferenceMode: DestinationPreferenceMode
  ) => void;
}

const PLATFORM_ORDER = ['youtube', 'instagram', 'facebook'] as const;

export const DestinationSelector: React.FC<DestinationSelectorProps> = ({
  onSelectionChange,
}) => {
  const [accounts, setAccounts] = useState<SocialAccountResponse[]>([]);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [preferenceMode, setPreferenceMode] = useState<DestinationPreferenceMode>(
    'all_eligible_connected_accounts'
  );
  const [notices, setNotices] = useState<DestinationNotice[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [hasInitialized, setHasInitialized] = useState(false);

  const loadSession = useCallback(
    async (isRefresh = false) => {
      setLoading(true);
      setError(null);
      try {
        const session = await fetchDestinationSession();
        setAccounts(session.accounts);
        setPreferenceMode(session.preference_mode);

        const eligibleById = new Map(
          session.accounts.filter((a) => a.eligible_for_publishing).map((a) => [a.id, a])
        );
        const allById = new Map(session.accounts.map((a) => [a.id, a]));

        if (!isRefresh || !hasInitialized) {
          setSelectedIds(new Set(session.default_selected_account_ids));
          setNotices(session.notices || []);
          setHasInitialized(true);
        } else {
          // Reconcile current selection on refresh without silently replacing accounts
          setSelectedIds((prev) => {
            const next = new Set<string>();
            const refreshNotices: DestinationNotice[] = [...(session.notices || [])];
            prev.forEach((id) => {
              const acc = allById.get(id);
              if (!acc) {
                refreshNotices.push({
                  account_id: id,
                  account_name: id,
                  platform: 'unknown',
                  reason: 'Account was disconnected and removed from selection.',
                });
              } else if (!eligibleById.has(id)) {
                refreshNotices.push({
                  account_id: acc.id,
                  account_name: acc.user_label || acc.account_name,
                  platform: acc.platform,
                  reason:
                    acc.eligibility_reason ||
                    `Account became ${acc.eligibility_status || 'ineligible'} and was removed from selection.`,
                });
              } else {
                next.add(id);
              }
            });
            setNotices(refreshNotices);
            return next;
          });
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load destination accounts.');
      } finally {
        setLoading(false);
      }
    },
    [hasInitialized]
  );

  useEffect(() => {
    void loadSession(false);
  }, []);

  useEffect(() => {
    if (!onSelectionChange) return;
    const selectedList = accounts.filter(
      (a) => selectedIds.has(a.id) && a.eligible_for_publishing
    );
    onSelectionChange(
      selectedList.map((a) => a.id),
      selectedList,
      preferenceMode
    );
  }, [accounts, selectedIds, preferenceMode, onSelectionChange]);

  const eligibleAccounts = useMemo(
    () => accounts.filter((a) => a.eligible_for_publishing),
    [accounts]
  );

  const grouped = useMemo(() => {
    const map: Record<string, SocialAccountResponse[]> = {
      youtube: [],
      instagram: [],
      facebook: [],
    };
    accounts.forEach((acc) => {
      if (!map[acc.platform]) map[acc.platform] = [];
      map[acc.platform].push(acc);
    });
    return map;
  }, [accounts]);

  const toggleAccount = (acc: SocialAccountResponse) => {
    if (!acc.eligible_for_publishing) return;
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(acc.id)) next.delete(acc.id);
      else next.add(acc.id);
      return next;
    });
  };

  const handleSelectAll = () => {
    setSelectedIds(new Set(eligibleAccounts.map((a) => a.id)));
  };

  const handleDeselectAll = () => {
    setSelectedIds(new Set());
  };

  const handlePreferenceChange = async (mode: DestinationPreferenceMode) => {
    setPreferenceMode(mode);
    try {
      await updateDestinationPreferences({
        preference_mode: mode,
        last_selected_account_ids:
          mode === 'remember_last_selected' ? Array.from(selectedIds) : undefined,
      });
      if (mode === 'all_eligible_connected_accounts') {
        handleSelectAll();
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to update preference.');
    }
  };

  const renderPlatformIcon = (platform: string) => {
    if (platform === 'youtube') return <Youtube className="w-4 h-4 text-red-400" />;
    if (platform === 'instagram') return <Instagram className="w-4 h-4 text-pink-400" />;
    return <Facebook className="w-4 h-4 text-blue-400" />;
  };

  const selectedCount = eligibleAccounts.filter((a) => selectedIds.has(a.id)).length;

  return (
    <div className="space-y-4">
      {/* Header & Refresh */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-bold text-text-primary">Publishing Destinations</h3>
          <p className="text-[11px] text-text-muted">
            Choose where this video will be published. Every eligible connected account is selected by default.
          </p>
        </div>
        <Button
          variant="outline"
          size="sm"
          disabled={loading}
          onClick={() => void loadSession(true)}
          className="text-xs"
          leftIcon={
            loading ? <Loader2 className="w-3 h-3 animate-spin" /> : <RefreshCw className="w-3 h-3" />
          }
        >
          Refresh Accounts
        </Button>
      </div>

      {/* Default Preference Selector */}
      <div className="p-3 rounded-xl bg-canvas border border-border space-y-2 text-xs">
        <div className="font-semibold text-text-secondary">Default Selection Preference</div>
        <div className="flex flex-col sm:flex-row sm:items-center gap-3 text-[11px] text-text-secondary">
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="destPreferenceMode"
              checked={preferenceMode === 'all_eligible_connected_accounts'}
              onChange={() => void handlePreferenceChange('all_eligible_connected_accounts')}
              className="text-indigo-600 bg-surface border-border"
            />
            <span>Select all eligible connected accounts automatically (Default)</span>
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input
              type="radio"
              name="destPreferenceMode"
              checked={preferenceMode === 'remember_last_selected'}
              onChange={() => void handlePreferenceChange('remember_last_selected')}
              className="text-indigo-600 bg-surface border-border"
            />
            <span>Remember my last selected accounts</span>
          </label>
        </div>
      </div>

      {error && (
        <div className="p-3 rounded-xl bg-red-950/50 border border-red-800/50 text-red-200 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 text-red-400 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {notices.length > 0 && (
        <div className="p-3 rounded-xl bg-amber-950/40 border border-amber-800/40 text-amber-200 text-[11px] space-y-1">
          <div className="font-semibold text-amber-300">Excluded / Updated Destinations:</div>
          {notices.map((n, i) => (
            <div key={`${n.account_id}-${i}`}>
              • <strong>{n.account_name}</strong> ({n.platform}): {n.reason}
            </div>
          ))}
        </div>
      )}

      {/* Accounts Grouped by Platform */}
      {loading && accounts.length === 0 ? (
        <div className="p-6 text-center text-xs text-text-muted">Loading destination accounts...</div>
      ) : accounts.length === 0 ? (
        <div className="p-5 rounded-xl bg-canvas border border-border text-center text-xs text-text-muted">
          No social accounts connected yet. Open <strong>Social Accounts</strong> to connect YouTube, Instagram, or Facebook.
        </div>
      ) : (
        <div className="space-y-3">
          {PLATFORM_ORDER.map((plat) => {
            const list = grouped[plat] || [];
            if (list.length === 0) return null;
            return (
              <div key={plat} className="p-3 rounded-xl bg-canvas border border-border space-y-2">
                <div className="flex items-center gap-2 text-xs font-bold text-text-primary capitalize border-b border-border pb-1.5">
                  {renderPlatformIcon(plat)}
                  <span>{plat}</span>
                  <span className="text-[10px] font-mono text-text-muted">({list.length})</span>
                </div>

                <div className="space-y-1.5">
                  {list.map((acc) => {
                    const eligible = Boolean(acc.eligible_for_publishing);
                    const checked = eligible && selectedIds.has(acc.id);
                    return (
                      <div
                        key={acc.id}
                        onClick={() => toggleAccount(acc)}
                        className={`p-2.5 rounded-lg border flex flex-wrap items-center justify-between gap-2 transition ${
                          !eligible
                            ? 'border-amber-800/40 bg-amber-950/10 opacity-75 cursor-not-allowed'
                            : checked
                            ? 'border-indigo-500/70 bg-indigo-950/25 cursor-pointer'
                            : 'border-border bg-surface/60 hover:border-border cursor-pointer'
                        }`}
                      >
                        <div className="flex items-center gap-2.5 min-w-0">
                          {checked ? (
                            <CheckSquare className="w-4 h-4 text-indigo-400 shrink-0" />
                          ) : (
                            <Square className="w-4 h-4 text-text-muted shrink-0" />
                          )}
                          <div className="min-w-0">
                            <div className="text-xs font-semibold text-text-primary truncate">
                              {acc.user_label || acc.account_name}
                            </div>
                            <div className="text-[10px] text-text-muted font-mono truncate">
                              {acc.account_name} {acc.account_id ? `• ${acc.account_id}` : ''}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-1.5 shrink-0">
                          <Badge
                            variant={acc.connection_status === 'connected' ? 'success' : 'warning'}
                            className="text-[10px] font-mono"
                          >
                            {acc.connection_status || 'connected'}
                          </Badge>
                          <Badge
                            variant={eligible ? 'info' : 'danger'}
                            className="text-[10px] font-mono"
                          >
                            {acc.eligibility_status || (eligible ? 'eligible' : 'ineligible')}
                          </Badge>
                        </div>

                        {!eligible && acc.eligibility_reason && (
                          <div className="w-full text-[11px] text-amber-300 pl-6">
                            {acc.eligibility_reason}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Selection Controls Footer */}
      {accounts.length > 0 && (
        <div className="p-3 rounded-xl bg-surface border border-border flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="font-mono text-text-secondary">
            <strong className="text-indigo-400">{selectedCount}</strong> selected destination
            {selectedCount === 1 ? '' : 's'}
            {eligibleAccounts.length < accounts.length && (
              <span className="text-text-muted ml-2">
                ({accounts.length - eligibleAccounts.length} ineligible excluded)
              </span>
            )}
          </div>
          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={handleSelectAll}
              disabled={eligibleAccounts.length === 0}
              className="text-xs"
            >
              Select All
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={handleDeselectAll}
              disabled={selectedCount === 0}
              className="text-xs"
            >
              Deselect All
            </Button>
            <Button
              variant="ghost"
              size="sm"
              onClick={handleDeselectAll}
              disabled={selectedCount === 0}
              className="text-xs text-text-muted"
            >
              Clear selection
            </Button>
          </div>
        </div>
      )}
    </div>
  );
};
