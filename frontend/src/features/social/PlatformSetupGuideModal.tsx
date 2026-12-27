import React, { useMemo, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  BookOpen,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  ExternalLink,
  Globe,
  HelpCircle,
  Info,
  Key,
  Lock,
  Search,
  Shield,
  Sparkles,
  X,
  Youtube,
  Instagram,
  Facebook,
} from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import {
  getPlatformGuide,
  PlatformGuide,
} from './docs/platformGuidesData';

interface PlatformSetupGuideModalProps {
  platformId: string;
  onClose: () => void;
  onOpenDeveloperSettings?: () => void;
  onOpenMainDocs?: () => void;
}

export const PlatformSetupGuideModal: React.FC<PlatformSetupGuideModalProps> = ({
  platformId,
  onClose,
  onOpenDeveloperSettings,
  onOpenMainDocs,
}) => {
  const guide = useMemo<PlatformGuide | null>(() => getPlatformGuide(platformId), [platformId]);

  const [activeSection, setActiveSection] = useState<string>('overview');
  const [searchQuery, setSearchQuery] = useState('');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [checkedItems, setCheckedItems] = useState<Record<string, boolean>>({});
  const [expandedErrorKey, setExpandedErrorKey] = useState<string | null>(null);

  // Copy handler with feedback
  const handleCopy = (text: string, key: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const toggleCheck = (id: string) => {
    setCheckedItems((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  if (!guide) {
    return (
      <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80 backdrop-blur-sm p-4">
        <div className="max-w-md w-full rounded-2xl bg-surface border border-border p-6 space-y-4 text-center">
          <AlertCircle className="w-10 h-10 text-amber-400 mx-auto" />
          <h3 className="text-base font-bold text-text-primary">Documentation Not Found</h3>
          <p className="text-xs text-text-muted">
            No dedicated setup guide is registered for platform "{platformId}".
          </p>
          <Button variant="secondary" onClick={onClose} className="w-full text-xs">
            Close
          </Button>
        </div>
      </div>
    );
  }

  const renderPlatformLogo = () => {
    switch (guide.icon) {
      case 'youtube':
        return <Youtube className="w-5 h-5 text-red-400" />;
      case 'instagram':
        return <Instagram className="w-5 h-5 text-pink-400" />;
      case 'facebook':
        return <Facebook className="w-5 h-5 text-blue-400" />;
      default:
        return <Globe className="w-5 h-5 text-text-muted" />;
    }
  };

  // Filtered troubleshooting
  const filteredTroubleshooting = guide.troubleshooting.filter((t) => {
    if (!searchQuery.trim()) return true;
    const q = searchQuery.toLowerCase();
    return (
      t.title.toLowerCase().includes(q) ||
      t.meaning.toLowerCase().includes(q) ||
      t.likelyCause.toLowerCase().includes(q) ||
      t.correctiveAction.toLowerCase().includes(q)
    );
  });

  const allChecklistItems = [...guide.prerequisites, ...guide.finalChecklist];
  const completedChecklistCount = allChecklistItems.filter((i) => checkedItems[i.id]).length;
  const progressPct = Math.round((completedChecklistCount / Math.max(1, allChecklistItems.length)) * 100);

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-canvas text-slate-100 overflow-hidden font-sans">
      {/* Top Header Bar */}
      <div className="h-14 border-b border-border bg-surface/90 px-4 sm:px-6 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-3">
          <div className="p-2 rounded-xl bg-surface-hover border border-border">
            {renderPlatformLogo()}
          </div>
          <div>
            <div className="flex items-center gap-2">
              <h1 className="text-sm sm:text-base font-bold text-text-primary">{guide.name} Setup Manual</h1>
              <Badge variant="default" className="text-[10px] font-mono">
                Verified: {guide.verifiedDate}
              </Badge>
            </div>
            <p className="text-[11px] text-text-muted hidden sm:block">{guide.tagline}</p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {onOpenDeveloperSettings && (
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenDeveloperSettings}
              className="text-xs hidden md:flex items-center gap-1.5"
              leftIcon={<Key className="w-3.5 h-3.5 text-indigo-400" />}
            >
              Developer Settings
            </Button>
          )}

          {onOpenMainDocs && (
            <Button
              variant="outline"
              size="sm"
              onClick={onOpenMainDocs}
              className="text-xs hidden md:flex items-center gap-1.5"
              leftIcon={<BookOpen className="w-3.5 h-3.5 text-indigo-400" />}
            >
              Main Docs
            </Button>
          )}

          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition"
            title="Close Guide (Esc)"
          >
            <X className="w-5 h-5" />
          </button>
        </div>
      </div>

      {/* Main Split Layout */}
      <div className="flex-1 flex overflow-hidden">
        {/* Left Column: Navigation & Table of Contents */}
        <div className="w-72 sm:w-80 border-r border-border bg-surface/50 flex flex-col shrink-0 overflow-hidden">
          {/* Search Box */}
          <div className="p-3 border-b border-border">
            <div className="relative">
              <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-text-muted" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search steps, errors, scopes..."
                className="w-full pl-8 pr-3 py-1.5 text-xs rounded-lg bg-canvas border border-border text-text-primary placeholder-text-muted focus:outline-none focus:border-indigo-500"
              />
            </div>
          </div>

          {/* Setup Progress */}
          <div className="px-4 py-2.5 border-b border-border bg-canvas/40">
            <div className="flex items-center justify-between text-[11px] mb-1.5">
              <span className="text-text-muted font-medium">Interactive Readiness</span>
              <span className="font-mono text-indigo-400 font-bold">{progressPct}%</span>
            </div>
            <div className="w-full h-1.5 rounded-full bg-surface-hover overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-indigo-500 to-emerald-400 transition-all duration-300"
                style={{ width: `${progressPct}%` }}
              />
            </div>
          </div>

          {/* Table of Contents List */}
          <div className="flex-1 overflow-y-auto p-2 space-y-1 text-xs">
            <button
              onClick={() => setActiveSection('overview')}
              className={`w-full text-left px-3 py-2 rounded-lg font-medium transition flex items-center justify-between ${
                activeSection === 'overview'
                  ? 'bg-indigo-600/20 text-indigo-300 font-semibold'
                  : 'text-text-muted hover:text-text-primary hover:bg-canvas-subtle/60'
              }`}
            >
              <span>1. Overview & Architecture</span>
              <ChevronRight className="w-3.5 h-3.5 opacity-60" />
            </button>

            <button
              onClick={() => setActiveSection('prerequisites')}
              className={`w-full text-left px-3 py-2 rounded-lg font-medium transition flex items-center justify-between ${
                activeSection === 'prerequisites'
                  ? 'bg-indigo-600/20 text-indigo-300 font-semibold'
                  : 'text-text-muted hover:text-text-primary hover:bg-canvas-subtle/60'
              }`}
            >
              <span>2. Prerequisites Checklist</span>
              <Badge variant="default" className="text-[10px]">
                {guide.prerequisites.length}
              </Badge>
            </button>

            <div className="pt-2 pb-1 px-3 text-[10px] uppercase font-bold tracking-wider text-text-muted">
              Developer One-Time Setup
            </div>

            {guide.developerSteps.map((s) => (
              <button
                key={s.id}
                onClick={() => setActiveSection(s.id)}
                className={`w-full text-left px-3 py-2 rounded-lg transition flex items-center gap-2 ${
                  activeSection === s.id
                    ? 'bg-indigo-600/20 text-indigo-300 font-semibold'
                    : 'text-text-muted hover:text-text-primary hover:bg-canvas-subtle/60'
                }`}
              >
                <span className="w-4 h-4 rounded-full bg-surface-hover text-[10px] flex items-center justify-center shrink-0 font-mono text-text-secondary">
                  {s.stepNumber}
                </span>
                <span className="truncate">{s.title}</span>
              </button>
            ))}

            <div className="pt-2 pb-1 px-3 text-[10px] uppercase font-bold tracking-wider text-text-muted">
              Creator Account & Publishing
            </div>

            {guide.userSteps.map((s) => (
              <button
                key={s.id}
                onClick={() => setActiveSection(s.id)}
                className={`w-full text-left px-3 py-2 rounded-lg transition flex items-center gap-2 ${
                  activeSection === s.id
                    ? 'bg-indigo-600/20 text-indigo-300 font-semibold'
                    : 'text-text-muted hover:text-text-primary hover:bg-canvas-subtle/60'
                }`}
              >
                <span className="w-4 h-4 rounded-full bg-surface-hover text-[10px] flex items-center justify-center shrink-0 font-mono text-text-secondary">
                  {s.stepNumber}
                </span>
                <span className="truncate">{s.title}</span>
              </button>
            ))}

            <div className="pt-2 pb-1 px-3 text-[10px] uppercase font-bold tracking-wider text-text-muted">
              Resolution & Verification
            </div>

            <button
              onClick={() => setActiveSection('troubleshooting')}
              className={`w-full text-left px-3 py-2 rounded-lg font-medium transition flex items-center justify-between ${
                activeSection === 'troubleshooting'
                  ? 'bg-indigo-600/20 text-indigo-300 font-semibold'
                  : 'text-text-muted hover:text-text-primary hover:bg-canvas-subtle/60'
              }`}
            >
              <span>Troubleshooting Matrix</span>
              <Badge variant="warning" className="text-[10px]">
                {guide.troubleshooting.length}
              </Badge>
            </button>

            <button
              onClick={() => setActiveSection('final-checklist')}
              className={`w-full text-left px-3 py-2 rounded-lg font-medium transition flex items-center justify-between ${
                activeSection === 'final-checklist'
                  ? 'bg-indigo-600/20 text-indigo-300 font-semibold'
                  : 'text-text-muted hover:text-text-primary hover:bg-canvas-subtle/60'
              }`}
            >
              <span>Final Verification Checklist</span>
              <Badge variant="success" className="text-[10px]">
                Ready
              </Badge>
            </button>
          </div>
        </div>

        {/* Right Column: Dynamic Content Reader */}
        <div className="flex-1 overflow-y-auto p-4 sm:p-8 space-y-8 bg-canvas">
          {/* Quick Copy Action Banner */}
          <div className="p-4 rounded-2xl bg-indigo-950/40 border border-indigo-800/50 flex flex-col md:flex-row md:items-center justify-between gap-3 text-xs">
            <div className="space-y-0.5">
              <span className="font-bold text-indigo-200 flex items-center gap-1.5">
                <Sparkles className="w-4 h-4 text-indigo-400" />
                Authorized Redirect URI for {guide.name}
              </span>
              <code className="font-mono text-[11px] text-indigo-300 break-all select-all block">
                {guide.redirectUri}
              </code>
            </div>
            <Button
              variant="outline"
              size="sm"
              onClick={() => handleCopy(guide.redirectUri, 'main_redirect')}
              className="text-xs shrink-0 bg-indigo-900/50 hover:bg-indigo-800 text-indigo-200 border-indigo-700"
              leftIcon={
                copiedKey === 'main_redirect' ? (
                  <Check className="w-3.5 h-3.5 text-emerald-400" />
                ) : (
                  <Copy className="w-3.5 h-3.5" />
                )
              }
            >
              {copiedKey === 'main_redirect' ? 'Copied to Clipboard!' : 'Copy Redirect URI'}
            </Button>
          </div>

          {/* Section: Overview & Architecture Roles */}
          {(activeSection === 'overview' || activeSection === 'all') && (
            <div className="space-y-6">
              <div className="border-b border-border pb-4">
                <h2 className="text-lg font-bold text-text-primary flex items-center gap-2">
                  <BookOpen className="w-5 h-5 text-indigo-400" />
                  1. Understand What Is Required
                </h2>
                <p className="text-xs text-text-muted mt-1 leading-relaxed">{guide.overview}</p>
              </div>

              {/* Audience Explanation Callout */}
              <div className="p-4 rounded-xl bg-surface border border-border text-xs space-y-1.5 text-text-secondary">
                <span className="font-semibold text-text-primary flex items-center gap-1.5">
                  <Info className="w-4 h-4 text-indigo-400" />
                  Who Needs to Do What?
                </span>
                <p className="text-text-muted leading-relaxed">{guide.audienceExplanation}</p>
              </div>

              {/* Architecture Terminology Table */}
              <div className="overflow-x-auto rounded-xl border border-border">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-surface border-b border-border text-text-muted font-semibold">
                      <th className="py-2.5 px-3">Item / Component</th>
                      <th className="py-2.5 px-3">Purpose in ZEZEdit</th>
                      <th className="py-2.5 px-3">Who Configures It?</th>
                      <th className="py-2.5 px-3 text-right">Sensitivity</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-border/60">
                    {guide.architectureRoles.map((role) => (
                      <tr key={role.item} className="hover:bg-surface/40">
                        <td className="py-2 px-3 font-semibold text-text-primary whitespace-nowrap">
                          {role.item}
                        </td>
                        <td className="py-2 px-3 text-text-secondary leading-relaxed">{role.purpose}</td>
                        <td className="py-2 px-3 text-text-muted whitespace-nowrap">
                          <span className="px-2 py-0.5 rounded bg-surface border border-border font-mono text-[10px]">
                            {role.configuredBy}
                          </span>
                        </td>
                        <td className="py-2 px-3 text-right whitespace-nowrap">
                          {role.secret ? (
                            <span className="inline-flex items-center gap-1 text-[10px] text-amber-400 font-mono">
                              <Lock className="w-3 h-3" /> Secret
                            </span>
                          ) : (
                            <span className="text-[10px] text-text-muted font-mono">Public / Config</span>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Section: Prerequisites */}
          {(activeSection === 'prerequisites' || activeSection === 'all') && (
            <div className="space-y-4">
              <div className="border-b border-border pb-3">
                <h2 className="text-base font-bold text-text-primary flex items-center gap-2">
                  <CheckCircle2 className="w-5 h-5 text-indigo-400" />
                  2. Prerequisites Checklist
                </h2>
                <p className="text-xs text-text-muted mt-0.5">
                  Check each item before beginning setup to ensure a seamless experience.
                </p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                {guide.prerequisites.map((pre) => (
                  <div
                    key={pre.id}
                    onClick={() => toggleCheck(pre.id)}
                    className={`p-3.5 rounded-xl border transition cursor-pointer select-none space-y-1 ${
                      checkedItems[pre.id]
                        ? 'bg-emerald-950/20 border-emerald-800/40 text-emerald-200'
                        : 'bg-surface border-border hover:border-border text-text-secondary'
                    }`}
                  >
                    <div className="flex items-center gap-2 font-semibold text-xs">
                      <div
                        className={`w-4 h-4 rounded border flex items-center justify-center shrink-0 ${
                          checkedItems[pre.id]
                            ? 'bg-emerald-600 border-emerald-500 text-white'
                            : 'border-border bg-canvas'
                        }`}
                      >
                        {checkedItems[pre.id] && <Check className="w-3 h-3" />}
                      </div>
                      <span className={checkedItems[pre.id] ? 'line-through text-text-muted' : 'text-text-primary'}>
                        {pre.label}
                      </span>
                    </div>
                    <p className="text-[11px] text-text-muted pl-6 leading-relaxed">{pre.hint}</p>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Section: Developer Setup Steps */}
          {guide.developerSteps.map((step) => {
            if (activeSection !== 'all' && activeSection !== step.id) return null;
            return (
              <div key={step.id} className="space-y-4 pt-2">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border pb-3">
                  <div className="flex items-center gap-2.5">
                    <div className="w-7 h-7 rounded-xl bg-indigo-600/20 text-indigo-400 font-bold font-mono text-sm flex items-center justify-center shrink-0 border border-indigo-500/30">
                      {step.stepNumber}
                    </div>
                    <div>
                      <h3 className="text-base font-bold text-text-primary">{step.title}</h3>
                      <p className="text-xs text-text-muted">{step.summary}</p>
                    </div>
                  </div>

                  {step.targetPortalUrl && (
                    <a
                      href={step.targetPortalUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center gap-1.5 transition shadow-xs"
                    >
                      Open {step.targetPortalName || 'Console'} <ExternalLink className="w-3.5 h-3.5" />
                    </a>
                  )}
                </div>

                {/* Instructions List */}
                <div className="p-4 rounded-xl bg-surface border border-border space-y-2.5 text-xs">
                  {step.instructions.map((inst, idx) => (
                    <div key={idx} className="flex items-start gap-2.5 text-text-secondary leading-relaxed">
                      <span className="w-5 h-5 rounded-full bg-surface-hover text-[10px] font-mono text-text-muted flex items-center justify-center shrink-0 mt-0.5">
                        {idx + 1}
                      </span>
                      <p className="flex-1">{inst}</p>
                    </div>
                  ))}
                </div>

                {/* Copyable values */}
                {step.copyableValues && step.copyableValues.length > 0 && (
                  <div className="space-y-2">
                    {step.copyableValues.map((cv, idx) => (
                      <div
                        key={idx}
                        className="p-3 rounded-xl bg-canvas border border-border flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs"
                      >
                        <div className="space-y-0.5">
                          <span className="font-semibold text-text-muted text-[11px] block">{cv.label}</span>
                          <code className="font-mono text-xs text-indigo-300 break-all select-all">
                            {cv.value}
                          </code>
                          {cv.hint && <p className="text-[10px] text-text-muted">{cv.hint}</p>}
                        </div>
                        <Button
                          variant="secondary"
                          size="sm"
                          onClick={() => handleCopy(cv.value, `${step.id}_${idx}`)}
                          className="text-xs shrink-0 self-start sm:self-auto"
                          leftIcon={
                            copiedKey === `${step.id}_${idx}` ? (
                              <Check className="w-3.5 h-3.5 text-emerald-400" />
                            ) : (
                              <Copy className="w-3.5 h-3.5" />
                            )
                          }
                        >
                          {copiedKey === `${step.id}_${idx}` ? 'Copied' : 'Copy'}
                        </Button>
                      </div>
                    ))}
                  </div>
                )}

                {/* Visual Callout */}
                {step.visualCallout && (
                  <div
                    className={`p-3.5 rounded-xl border text-xs flex items-start gap-3 ${
                      step.visualCallout.type === 'security'
                        ? 'bg-purple-950/30 border-purple-800/40 text-purple-200'
                        : step.visualCallout.type === 'warning'
                        ? 'bg-amber-950/30 border-amber-800/40 text-amber-200'
                        : step.visualCallout.type === 'tip'
                        ? 'bg-emerald-950/30 border-emerald-800/40 text-emerald-200'
                        : 'bg-indigo-950/30 border-indigo-800/40 text-indigo-200'
                    }`}
                  >
                    {step.visualCallout.type === 'security' ? (
                      <Shield className="w-4 h-4 text-purple-400 shrink-0 mt-0.5" />
                    ) : step.visualCallout.type === 'warning' ? (
                      <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0 mt-0.5" />
                    ) : (
                      <Info className="w-4 h-4 text-indigo-400 shrink-0 mt-0.5" />
                    )}
                    <div className="space-y-0.5">
                      <span className="font-bold block">{step.visualCallout.title}</span>
                      <p className="leading-relaxed opacity-90">{step.visualCallout.text}</p>
                    </div>
                  </div>
                )}
              </div>
            );
          })}

          {/* Section: End User Steps */}
          {guide.userSteps.map((step) => {
            if (activeSection !== 'all' && activeSection !== step.id) return null;
            return (
              <div key={step.id} className="space-y-4 pt-2">
                <div className="flex items-center gap-2.5 border-b border-border pb-3">
                  <div className="w-7 h-7 rounded-xl bg-emerald-600/20 text-emerald-400 font-bold font-mono text-sm flex items-center justify-center shrink-0 border border-emerald-500/30">
                    {step.stepNumber}
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-text-primary">{step.title}</h3>
                    <p className="text-xs text-text-muted">{step.summary}</p>
                  </div>
                </div>

                <div className="p-4 rounded-xl bg-surface border border-border space-y-2.5 text-xs">
                  {step.instructions.map((inst, idx) => (
                    <div key={idx} className="flex items-start gap-2.5 text-text-secondary leading-relaxed">
                      <span className="w-5 h-5 rounded-full bg-surface-hover text-[10px] font-mono text-text-muted flex items-center justify-center shrink-0 mt-0.5">
                        {idx + 1}
                      </span>
                      <p className="flex-1">{inst}</p>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}

          {/* Section: Troubleshooting Matrix */}
          {(activeSection === 'troubleshooting' || activeSection === 'all') && (
            <div className="space-y-4">
              <div className="border-b border-border pb-3">
                <h2 className="text-base font-bold text-text-primary flex items-center gap-2">
                  <HelpCircle className="w-5 h-5 text-amber-400" />
                  Troubleshooting & Common Errors
                </h2>
                <p className="text-xs text-text-muted mt-0.5">
                  Clear explanations and exact solutions for known OAuth, quota, and API issues.
                </p>
              </div>

              <div className="space-y-3">
                {filteredTroubleshooting.map((item) => {
                  const isExpanded = expandedErrorKey === item.errorKey;
                  return (
                    <div
                      key={item.errorKey}
                      className="rounded-xl border border-border bg-surface/80 overflow-hidden text-xs"
                    >
                      <button
                        onClick={() =>
                          setExpandedErrorKey((prev) => (prev === item.errorKey ? null : item.errorKey))
                        }
                        className="w-full p-4 text-left flex items-center justify-between gap-3 hover:bg-canvas-subtle/40 transition"
                      >
                        <div className="flex items-center gap-2.5">
                          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
                          <span className="font-bold text-text-primary">{item.title}</span>
                        </div>
                        <ChevronDown
                          className={`w-4 h-4 text-text-muted transition-transform ${
                            isExpanded ? 'rotate-180' : ''
                          }`}
                        />
                      </button>

                      {isExpanded && (
                        <div className="p-4 pt-0 border-t border-border/60 bg-canvas/40 space-y-3 text-text-secondary">
                          <div>
                            <span className="font-semibold text-text-muted text-[11px] block">What it means:</span>
                            <p className="leading-relaxed">{item.meaning}</p>
                          </div>
                          <div>
                            <span className="font-semibold text-text-muted text-[11px] block">Likely cause:</span>
                            <p className="leading-relaxed">{item.likelyCause}</p>
                          </div>
                          <div>
                            <span className="font-semibold text-text-muted text-[11px] block">Corrective Action:</span>
                            <p className="leading-relaxed text-indigo-300">{item.correctiveAction}</p>
                          </div>
                          <div className="flex items-center justify-between pt-2 border-t border-border text-[11px]">
                            <span className="text-text-muted">Page to open: {item.pageToOpen}</span>
                            {item.pageUrl && (
                              <a
                                href={item.pageUrl}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="text-indigo-400 hover:underline flex items-center gap-1 font-semibold"
                              >
                                Open Page <ExternalLink className="w-3 h-3" />
                              </a>
                            )}
                          </div>
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* Section: Final Verification Checklist */}
          {(activeSection === 'final-checklist' || activeSection === 'all') && (
            <div className="space-y-4">
              <div className="border-b border-border pb-3">
                <h2 className="text-base font-bold text-text-primary flex items-center gap-2">
                  <CheckCircle2 className="w-5 h-5 text-emerald-400" />
                  Final Verification Checklist
                </h2>
                <p className="text-xs text-text-muted mt-0.5">
                  Confirm every requirement before proceeding to live video publishing.
                </p>
              </div>

              <div className="p-3 rounded-xl bg-surface border border-border text-[11px] text-text-muted leading-relaxed flex items-start gap-2">
                <Info className="w-4 h-4 text-indigo-400 shrink-0 mt-0.5" />
                <span>
                  <strong>Personal Verification Tracker:</strong> This checklist tracks your manual confirmation of external settings. Checking an item records your progress locally in this browser session; it does not automatically modify settings in external cloud portals or databases.
                </span>
              </div>

              <div className="space-y-2">
                {guide.finalChecklist.map((item) => (
                  <div
                    key={item.id}
                    onClick={() => toggleCheck(item.id)}
                    className={`p-3.5 rounded-xl border transition cursor-pointer select-none flex items-start gap-3 ${
                      checkedItems[item.id]
                        ? 'bg-emerald-950/20 border-emerald-800/40 text-emerald-200'
                        : 'bg-surface border-border hover:border-border text-text-secondary'
                    }`}
                  >
                    <div
                      className={`w-4 h-4 rounded border flex items-center justify-center shrink-0 mt-0.5 ${
                        checkedItems[item.id]
                          ? 'bg-emerald-600 border-emerald-500 text-white'
                          : 'border-border bg-canvas'
                      }`}
                    >
                      {checkedItems[item.id] && <Check className="w-3 h-3" />}
                    </div>
                    <div className="space-y-0.5">
                      <span className={`font-semibold text-xs ${checkedItems[item.id] ? 'line-through text-text-muted' : 'text-text-primary'}`}>
                        {item.label}
                      </span>
                      <p className="text-[11px] text-text-muted leading-relaxed">{item.hint}</p>
                    </div>
                  </div>
                ))}
              </div>

              <div className="pt-4 flex items-center justify-between border-t border-border">
                <Button variant="secondary" size="sm" onClick={onClose} className="text-xs">
                  Done Reviewing Guide
                </Button>
                {onOpenDeveloperSettings && (
                  <Button
                    variant="primary"
                    size="sm"
                    onClick={onOpenDeveloperSettings}
                    className="text-xs"
                    rightIcon={<ArrowRight className="w-3.5 h-3.5" />}
                  >
                    Go to Developer Settings
                  </Button>
                )}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
