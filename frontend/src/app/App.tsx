import React, { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react';
import {
  Activity,
  AlertCircle,
  BookOpen,
  ChevronLeft,
  ChevronRight,
  Film,
  FolderKanban,
  Key,
  LayoutDashboard,
  Menu,
  Moon,
  Music,
  Settings as SettingsIcon,
  Share2,
  Shield,
  Sparkles,
  Sun,
  Wrench,
  X,
} from 'lucide-react';
import { Badge } from '../components/ui/Badge';
import { Button } from '../components/ui/Button';
import { ResourceInspector } from '../components/system/ResourceInspector';
import { useToast } from '../components/system/ToastNotificationCenter';
import { useTheme } from '../context/ThemeContext';
import { DashboardView } from '../features/dashboard/DashboardView';

const ProjectsView = lazy(() =>
  import('../features/projects/ProjectsView').then((m) => ({ default: m.ProjectsView })),
);
const SettingsManager = lazy(() =>
  import('../features/settings/SettingsManager').then((m) => ({ default: m.SettingsManager })),
);
const WorkingQueueView = lazy(() =>
  import('../features/queue/WorkingQueueView').then((m) => ({ default: m.WorkingQueueView })),
);
const DocumentationView = lazy(() =>
  import('../features/docs/DocumentationView').then((m) => ({ default: m.DocumentationView })),
);
const ShortVideoGeneratorLibrary = lazy(() =>
  import('../features/videos/ShortVideoGeneratorLibrary').then((m) => ({
    default: m.ShortVideoGeneratorLibrary,
  })),
);
const VideoEditDashboard = lazy(() =>
  import('../features/videos/VideoEditDashboard').then((m) => ({ default: m.VideoEditDashboard })),
);
const SocialAccountsPage = lazy(() =>
  import('../features/social/SocialAccountsPage').then((m) => ({ default: m.SocialAccountsPage })),
);
const SocialConfigurationCenter = lazy(() =>
  import('../features/social/SocialConfigurationCenter').then((m) => ({
    default: m.SocialConfigurationCenter,
  })),
);
const SetupDiagnosticsView = lazy(() =>
  import('../features/setup/SetupDiagnosticsView').then((m) => ({
    default: m.SetupDiagnosticsView,
  })),
);
const TimelineEditor = lazy(() =>
  import('../features/timeline/TimelineEditor').then((m) => ({ default: m.TimelineEditor })),
);
const CreativeStudioView = lazy(() =>
  import('../features/creativeStudio/CreativeStudioView').then((m) => ({
    default: m.CreativeStudioView,
  })),
);
const MusicLibraryView = lazy(() =>
  import('../features/music/MusicLibraryView').then((m) => ({
    default: m.MusicLibraryView,
  })),
);
import {
  fetchHealth,
  fetchJobs,
  fetchProjectMedia,
  fetchProjects,
} from '../services/apiClient';
import { sharedPollingCoordinator, usePageVisibility } from '../services/pollingCoordinator';
import { HealthResponse } from '../types/health';
import { JobItem, MediaAssetItem, ProjectItem } from '../types/projects';

export type NavSection =
  | 'dashboard'
  | 'videos'
  | 'video-dashboard'
  | 'projects'
  | 'timeline'
  | 'music'
  | 'creative-studio'
  | 'queue'
  | 'ai-providers'
  | 'docs'
  | 'social-accounts'
  | 'social-settings'
  | 'settings'
  | 'diagnostics'
  | 'setup';

export const App: React.FC = () => {
  const { theme, setTheme } = useTheme();
  const toast = useToast();
  const [activeTab, setActiveTab] = useState<NavSection>('dashboard');
  const [sidebarCollapsed, setSidebarCollapsed] = useState<boolean>(() => {
    if (typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
      return window.matchMedia('(max-width: 1199px)').matches;
    }
    return false;
  });
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  // Auto-collapse navigation rail below 1200px while still allowing manual toggling
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.matchMedia !== 'function') return;
    const mq = window.matchMedia('(max-width: 1199px)');
    const handleBreakpointChange = (e: MediaQueryListEvent) => {
      setSidebarCollapsed(e.matches);
    };
    if (typeof mq.addEventListener === 'function') {
      mq.addEventListener('change', handleBreakpointChange);
      return () => mq.removeEventListener('change', handleBreakpointChange);
    }
    mq.addListener(handleBreakpointChange);
    return () => mq.removeListener(handleBreakpointChange);
  }, []);

  const navigateTo = (tab: NavSection, path?: string) => {
    setActiveTab(tab);
    setMobileMenuOpen(false);
    const routeMap: Partial<Record<NavSection, string>> = {
      dashboard: '/',
      projects: '/projects',
      videos: '/videos',
      'creative-studio': '/creative-studio',
      music: '/music',
      timeline: '/timeline',
      queue: '/processes',
      'ai-providers': '/ai-providers',
      'social-accounts': '/social/accounts',
      'social-settings': '/social/settings',
      settings: '/settings',
      docs: '/docs',
      setup: '/setup',
      diagnostics: '/diagnostics',
    };
    const nextPath = path ?? routeMap[tab];
    if (nextPath && typeof window !== 'undefined' && window.location.pathname !== nextPath) {
      window.history.pushState(null, '', nextPath);
    }
  };

  // Global Centralized State (avoiding repeated duplicate polling)
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>(() => {
    try {
      return window.localStorage.getItem('zezedit.selectedProjectId') || 'all';
    } catch {
      return 'all';
    }
  });
  const [projectMedia, setProjectMedia] = useState<MediaAssetItem[]>([]);
  const [selectedMediaAsset, setSelectedMediaAsset] = useState<MediaAssetItem | null>(null);
  const [studioAssetId, setStudioAssetId] = useState<string | null>(() => {
    try {
      return window.localStorage.getItem('zezedit.studioAssetId');
    } catch {
      return null;
    }
  });

  useEffect(() => {
    try {
      window.localStorage.setItem('zezedit.selectedProjectId', selectedProjectId);
    } catch {
      // ignore
    }
  }, [selectedProjectId]);

  useEffect(() => {
    try {
      if (studioAssetId) window.localStorage.setItem('zezedit.studioAssetId', studioAssetId);
    } catch {
      // ignore
    }
  }, [studioAssetId]);

  const [jobs, setJobs] = useState<JobItem[]>([]);
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [globalError, setGlobalError] = useState<string | null>(null);
  const prevJobsRef = React.useRef<Map<string, string>>(new Map());

  const checkJobTransitions = useCallback(
    (newJobs: JobItem[]) => {
      const prevMap = prevJobsRef.current;
      if (prevMap.size > 0) {
        for (const job of newJobs) {
          const prevStatus = prevMap.get(job.id);
          if (prevStatus === 'running' || prevStatus === 'queued') {
            const friendlyType = (job.job_type || 'Background job').replace(/_/g, ' ');
            if (job.status === 'completed') {
              toast.success(`${friendlyType} finished successfully.`, {
                title: 'Operation Completed',
                action: {
                  label: 'View Queue',
                  onClick: () => setActiveTab('queue'),
                },
              });
            } else if (job.status === 'failed') {
              toast.error(`${friendlyType} failed: ${job.error_message || 'Unknown error'}`, {
                title: 'Operation Failed',
                action: {
                  label: 'Inspect Queue',
                  onClick: () => setActiveTab('queue'),
                },
              });
            }
          }
        }
      }
      const nextMap = new Map<string, string>();
      for (const job of newJobs) {
        nextMap.set(job.id, job.status);
      }
      prevJobsRef.current = nextMap;
    },
    [toast]
  );

  const loadProjectMedia = useCallback(async (pid: string) => {
    if (!pid) return;
    try {
      const mediaRes = await fetchProjectMedia(pid);
      setProjectMedia(mediaRes.items);
    } catch {
      // ignore
    }
  }, []);

  useEffect(() => {
    const handlePopState = () => {
      const path = window.location.pathname;
      if (path.startsWith('/videos/')) {
        const aid = path.slice('/videos/'.length).split('/')[0];
        if (aid) {
          setStudioAssetId(aid);
          setActiveTab('video-dashboard');
          return;
        }
      }
      if (path.startsWith('/studio/')) {
        const aid = path.slice('/studio/'.length).split('/')[0];
        if (aid) {
          setStudioAssetId(aid);
          setActiveTab('video-dashboard');
          return;
        }
      }
      if (path === '/videos' || path === '/media' || path === '/exports') setActiveTab('videos');
      else if (path === '/creative-studio') setActiveTab('creative-studio');
      else if (path === '/projects') setActiveTab('projects');
      else if (path === '/music') setActiveTab('music');
      else if (path === '/timeline') setActiveTab('timeline');
      else if (path === '/processes' || path === '/queue') setActiveTab('queue');
      else if (path === '/ai-providers') setActiveTab('ai-providers');
      else if (path === '/social/accounts' || path === '/social-accounts') setActiveTab('social-accounts');
      else if (path === '/social/settings' || path === '/social-settings') setActiveTab('social-settings');
      else if (path === '/setup') setActiveTab('setup');
      else if (path === '/diagnostics') setActiveTab('diagnostics');
      else if (path === '/docs') setActiveTab('docs');
      else if (path === '/settings') setActiveTab('settings');
      else if (path === '/' || path === '/dashboard') setActiveTab('dashboard');
    };

    window.addEventListener('popstate', handlePopState);
    handlePopState();
    return () => window.removeEventListener('popstate', handlePopState);
  }, []);

  const loadGlobalData = useCallback(async () => {
    setLoading(true);
    setGlobalError(null);
    try {
      const [projRes, jobsRes, healthRes] = await Promise.all([
        fetchProjects(true),
        fetchJobs(),
        fetchHealth(),
      ]);
      setProjects(projRes.items);
      setJobs(jobsRes.items);
      checkJobTransitions(jobsRes.items);
      setHealth(healthRes);

      setSelectedProjectId((currentPid) => {
        if (currentPid === 'all') return 'all';
        if (currentPid && projRes.items.some((p) => p.id === currentPid)) {
          return currentPid;
        }
        return 'all';
      });
    } catch (err) {
      setGlobalError(err instanceof Error ? err.message : 'Backend unreachable');
    } finally {
      setLoading(false);
    }
  }, [checkJobTransitions]);

  useEffect(() => {
    if (selectedProjectId) {
      void loadProjectMedia(selectedProjectId);
    }
  }, [selectedProjectId, loadProjectMedia]);

  // ZE-14.7: Sync sidebar project & media counts immediately after Clear All Data or project mutations
  useEffect(() => {
    const handleWorkspaceMutated = () => {
      void loadGlobalData();
      void loadProjectMedia(selectedProjectId || 'all');
    };
    window.addEventListener('zezedit:workspace-mutated', handleWorkspaceMutated);
    return () => window.removeEventListener('zezedit:workspace-mutated', handleWorkspaceMutated);
  }, [loadGlobalData, loadProjectMedia, selectedProjectId]);

  const isPageVisible = usePageVisibility();
  const hasLiveJobRef = useRef(false);

  const hasLiveExecutingJob = useCallback((items: JobItem[]) => {
    return items.some(
      (j) =>
        j.status === 'running' ||
        (j.status === 'queued' && j.job_type !== 'social_publish'),
    );
  }, []);

  useEffect(() => {
    hasLiveJobRef.current = hasLiveExecutingJob(jobs);
    sharedPollingCoordinator.reconcile('global-jobs');
  }, [jobs, hasLiveExecutingJob]);

  useEffect(() => {
    void loadGlobalData();
    const unsubJobs = sharedPollingCoordinator.subscribe(
      'global-jobs',
      {
        intervalMs: 3000,
        maxBackoffMs: 60000,
        pauseWhenHidden: true,
        shouldPoll: () => hasLiveJobRef.current,
        fetcher: () => fetchJobs(),
        onData: (r) => {
          setJobs(r.items);
          checkJobTransitions(r.items);
        },
      },
      false,
    );
    return () => {
      unsubJobs();
    };
  }, [loadGlobalData, checkJobTransitions]);

  useEffect(() => {
    if (!isPageVisible) return;
    // Slow 5-minute health refresh via sharedPollingCoordinator (pauses while tab is hidden)
    const unsubHealth = sharedPollingCoordinator.subscribe(
      'global-health',
      {
        intervalMs: 300000,
        maxBackoffMs: 600000,
        pauseWhenHidden: true,
        shouldPoll: () => true,
        fetcher: () => fetchHealth(),
        onData: (h) => setHealth(h),
      },
      false,
    );
    return () => unsubHealth();
  }, [isPageVisible]);

  const activeJobsCount = jobs.filter((j) => j.status === 'running').length;

  const activeAssetTitle = (() => {
    const aid = studioAssetId || selectedMediaAsset?.id;
    if (!aid) return null;
    const matched =
      (selectedMediaAsset && selectedMediaAsset.id === aid ? selectedMediaAsset : null) ||
      projectMedia.find((m) => m.id === aid) ||
      null;
    if (!matched) return null;
    return (matched.metadata?.title as string) || matched.original_filename;
  })();

  const breadcrumbParent =
    activeTab === 'video-dashboard'
      ? 'Short Video Generator'
      : activeTab === 'creative-studio'
      ? 'Short Video Generator'
      : activeTab === 'diagnostics' || activeTab === 'ai-providers'
      ? 'Settings'
      : activeTab === 'queue' || activeTab === 'social-accounts' || activeTab === 'social-settings'
      ? 'Operations'
      : activeTab === 'docs' || activeTab === 'setup'
      ? 'System'
      : 'Workspace';

  const pageTitle =
    activeTab === 'dashboard'
      ? 'Dashboard'
      : activeTab === 'videos'
      ? 'Short Video Generator'
      : activeTab === 'video-dashboard'
      ? 'Video Edit Dashboard'
      : activeTab === 'projects'
      ? 'Projects Manager'
      : activeTab === 'creative-studio'
      ? 'Creative Studio'
      : activeTab === 'timeline'
      ? 'Timeline Editor'
      : activeTab === 'music'
      ? 'Music Library'
      : activeTab === 'queue'
      ? 'Central Process Manager'
      : activeTab === 'ai-providers'
      ? 'AI Provider Manager'
      : activeTab === 'docs'
      ? 'Studio Documentation'
      : activeTab === 'social-accounts'
      ? 'Social Accounts Center'
      : activeTab === 'social-settings'
      ? 'Social Platform Configuration Center'
      : activeTab === 'settings'
      ? 'Studio Settings'
      : 'Setup & Diagnostics';

  return (
    <div className="h-screen max-h-screen w-screen overflow-hidden flex bg-canvas text-text-primary">
      {/* Mobile Backdrop Overlay */}
      {mobileMenuOpen && (
        <div
          onClick={() => setMobileMenuOpen(false)}
          className="fixed inset-0 z-40 bg-black/60 md:hidden"
          aria-hidden="true"
        />
      )}

      {/* Sidebar (Desktop Collapsible Rail + Auto-collapse <1200px + Mobile Slide-over) */}
      <aside
        className={`${
          mobileMenuOpen ? 'fixed inset-y-0 left-0 z-50 flex shadow-2xl' : 'hidden md:flex'
        } ${
          sidebarCollapsed ? 'w-16' : 'w-64'
        } h-full shrink-0 flex-col bg-surface border-r border-border transition-[width,transform] duration-200 select-none`}
      >
        {/* Sidebar Brand Header */}
        <div className="h-14 px-3.5 border-b border-border flex items-center justify-between shrink-0">
          <div
            onClick={() => navigateTo('dashboard')}
            className="flex items-center gap-2.5 cursor-pointer truncate"
          >
            <div className="p-1.5 rounded-md bg-surface-hover border border-border text-text-primary shrink-0">
              <Film className="w-4 h-4" />
            </div>
            {!sidebarCollapsed && (
              <div className="truncate">
                <span className="font-semibold text-sm text-text-primary tracking-tight">
                  ZezEdit 2.0
                </span>
                <span className="block text-[10px] text-text-muted font-mono truncate">
                  Studio NLE
                </span>
              </div>
            )}
          </div>

          {/* Mobile close button */}
          <button
            onClick={() => setMobileMenuOpen(false)}
            className="md:hidden p-1 text-text-muted hover:text-text-primary"
            aria-label="Close menu"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Navigation Items: 34px rows with 2px gaps */}
        <nav className="flex-1 min-h-0 overflow-y-auto p-2 space-y-0.5">
          {/* 1. Dashboard */}
          <SidebarNavButton
            active={activeTab === 'dashboard'}
            collapsed={sidebarCollapsed}
            icon={<LayoutDashboard className="w-4 h-4" />}
            label="Dashboard"
            onClick={() => navigateTo('dashboard')}
          />

          {/* 2. Projects Manager */}
          <SidebarNavButton
            active={activeTab === 'projects'}
            collapsed={sidebarCollapsed}
            icon={<FolderKanban className="w-4 h-4" />}
            label="Projects"
            badge={projects.length ? String(projects.length) : undefined}
            onClick={() => navigateTo('projects')}
          />

          {/* 3. Short Video Generator (Central Video Library) */}
          <SidebarNavButton
            active={activeTab === 'videos' || activeTab === 'video-dashboard'}
            collapsed={sidebarCollapsed}
            icon={<Sparkles className="w-4 h-4" />}
            label="Short Video Generator"
            badge={projectMedia.length ? String(projectMedia.length) : undefined}
            onClick={() => navigateTo('videos')}
          />

          <SidebarNavButton
            active={activeTab === 'timeline'}
            collapsed={sidebarCollapsed}
            icon={<Film className="w-4 h-4" />}
            label="Timeline Editor"
            onClick={() => navigateTo('timeline')}
          />

          <SidebarNavButton
            active={activeTab === 'music'}
            collapsed={sidebarCollapsed}
            icon={<Music className="w-4 h-4" />}
            label="Music Library"
            onClick={() => navigateTo('music')}
          />

          {/* 3. Operations & Queue */}
          <div className="pt-2.5 pb-0.5">
            {!sidebarCollapsed && (
              <span className="px-2 text-[11px] font-medium text-text-muted">
                Operations
              </span>
            )}
          </div>

          <SidebarNavButton
            active={activeTab === 'queue'}
            collapsed={sidebarCollapsed}
            icon={<Activity className="w-4 h-4" />}
            label="Processes"
            badge={activeJobsCount > 0 ? String(activeJobsCount) : undefined}
            onClick={() => navigateTo('queue')}
          />

          {Boolean(health?.social_publishing_enabled) && (
            <>
              <SidebarNavButton
                active={activeTab === 'social-accounts'}
                collapsed={sidebarCollapsed}
                icon={<Share2 className="w-4 h-4" />}
                label="Social Accounts"
                onClick={() => navigateTo('social-accounts')}
              />
              <SidebarNavButton
                active={activeTab === 'social-settings'}
                collapsed={sidebarCollapsed}
                icon={<Key className="w-4 h-4" />}
                label="Social Config"
                onClick={() => navigateTo('social-settings')}
              />
            </>
          )}
          {/* 5. System & Settings */}
          <div className="pt-2.5 pb-0.5">
            {!sidebarCollapsed && (
              <span className="px-2 text-[11px] font-medium text-text-muted">
                System
              </span>
            )}
          </div>

          <SidebarNavButton
            active={activeTab === 'settings'}
            collapsed={sidebarCollapsed}
            icon={<SettingsIcon className="w-4 h-4" />}
            label="Settings"
            onClick={() => navigateTo('settings')}
          />

          <SidebarNavButton
            active={activeTab === 'docs'}
            collapsed={sidebarCollapsed}
            icon={<BookOpen className="w-4 h-4" />}
            label="Documentation"
            onClick={() => navigateTo('docs')}
          />

          <SidebarNavButton
            active={activeTab === 'setup'}
            collapsed={sidebarCollapsed}
            icon={<Wrench className="w-4 h-4" />}
            label="Setup & Diagnostics"
            onClick={() => navigateTo('setup')}
          />
        </nav>

        {/* Sidebar Footer with Collapse Toggle */}
        <div className="p-2 border-t border-border flex items-center justify-between shrink-0">
          {!sidebarCollapsed && (
            <span className="text-[10px] font-mono text-text-muted pl-2">CPU-First</span>
          )}
          <button
            onClick={() => setSidebarCollapsed(!sidebarCollapsed)}
            className="hidden md:flex p-1.5 rounded-md text-text-muted hover:text-text-primary hover:bg-surface-hover ml-auto"
            aria-label={sidebarCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {sidebarCollapsed ? (
              <ChevronRight className="w-4 h-4" />
            ) : (
              <ChevronLeft className="w-4 h-4" />
            )}
          </button>
        </div>
      </aside>

      {/* Main Viewport Container */}
      <div className="flex-1 min-w-0 min-h-0 flex flex-col overflow-hidden">
        {/* Top Header (Compact, solid surface, contextual breadcrumbs) */}
        <header className="h-14 shrink-0 border-b border-border bg-surface px-3 sm:px-4 flex items-center justify-between gap-2 sm:gap-4">
          <div className="flex items-center gap-2 sm:gap-3 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="md:hidden p-1.5 rounded-lg text-text-muted hover:text-text-primary hover:bg-surface-hover transition-colors shrink-0"
              aria-label="Open mobile navigation"
            >
              <Menu className="w-4 h-4" />
            </button>
            <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 min-w-0">
              <span className="hidden lg:inline text-xs text-text-muted shrink-0">
                {breadcrumbParent}
              </span>
              <span className="hidden lg:inline text-xs text-text-muted/60 shrink-0">/</span>
              <h2 className="text-sm font-medium text-text-primary truncate">
                {pageTitle}
              </h2>
              {activeTab === 'video-dashboard' && activeAssetTitle && (
                <>
                  <span className="hidden xl:inline text-xs text-text-muted/60 shrink-0">/</span>
                  <span
                    className="hidden xl:inline text-xs text-text-secondary font-mono truncate max-w-[240px]"
                    title={activeAssetTitle}
                  >
                    {activeAssetTitle}
                  </span>
                </>
              )}
            </nav>
          </div>

          <div className="flex items-center gap-1.5 sm:gap-2.5 shrink-0">
            {/* Live CPU & RAM Resource Inspector Hover Window */}
            <ResourceInspector />

            {/* Backend Health Badge */}
            <Badge
              variant={health?.status === 'ready' ? 'success' : 'warning'}
              icon={<Shield className="w-3 h-3 shrink-0" />}
              className="max-w-[92px] sm:max-w-none truncate"
            >
              <span className="truncate">
                {health?.status === 'ready' ? 'Ready' : health?.status || 'Connecting'}
              </span>
            </Badge>

            {/* Theme Toggle Button */}
            <button
              onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}
              className="p-1.5 rounded-lg text-text-secondary hover:text-text-primary hover:bg-surface-hover transition-colors shrink-0"
              title={`Switch to ${theme === 'dark' ? 'Light' : 'Dark'} Theme`}
              aria-label="Toggle theme"
            >
              {theme === 'dark' ? (
                <Sun className="w-4 h-4 text-amber-500 dark:text-amber-400" />
              ) : (
                <Moon className="w-4 h-4 text-indigo-600 dark:text-indigo-400" />
              )}
            </button>
          </div>
        </header>

        {/* Global Error Banner */}
        {globalError && (
          <div className="px-4 py-2.5 bg-red-500/10 border-b border-red-500/30 text-red-400 text-xs flex items-center justify-between shrink-0">
            <div className="flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>Backend Connection Error: {globalError}</span>
            </div>
            <Button size="sm" variant="ghost" onClick={() => void loadGlobalData()}>
              Retry
            </Button>
          </div>
        )}

        {/* Scrollable View Body */}
        <main className="flex-1 min-h-0 min-w-0 overflow-y-auto overscroll-contain">
          <Suspense
            fallback={
              <div className="p-6 text-xs text-text-muted">Loading workspace view...</div>
            }
          >
          {activeTab === 'dashboard' && (
            <DashboardView
              projects={projects}
              jobs={jobs}
              loading={loading}
              media={projectMedia}
              onNavigate={(tab) => {
                if (tab === 'media') {
                  navigateTo('videos');
                } else {
                  navigateTo(tab);
                }
              }}
              onCreateProject={() => setActiveTab('projects')}
              onOpenProject={(pid) => {
                setSelectedProjectId(pid);
                setActiveTab('videos');
              }}
              onOpenVideo={(asset) => {
                setSelectedMediaAsset(asset);
                setStudioAssetId(asset.id);
                setActiveTab('video-dashboard');
                window.history.pushState(null, '', `/videos/${asset.id}`);
              }}
            />
          )}

          {activeTab === 'projects' && <ProjectsView />}

          {activeTab === 'videos' && (
            <ShortVideoGeneratorLibrary
              onOpenDashboard={(asset) => {
                setSelectedMediaAsset(asset);
                setStudioAssetId(asset.id);
                setActiveTab('video-dashboard');
                window.history.pushState(null, '', `/videos/${asset.id}`);
              }}
              onOpenMultiVideoStudio={(assetIds) => {
                if (assetIds[0]) {
                  setStudioAssetId(assetIds[0]);
                  const matched = projectMedia.find((m) => m.id === assetIds[0]);
                  if (matched?.project_id) setSelectedProjectId(matched.project_id);
                }
                navigateTo('creative-studio');
              }}
            />
          )}

          {activeTab === 'video-dashboard' && (
            (studioAssetId || selectedMediaAsset?.id || projectMedia[0]?.id) ? (
              <VideoEditDashboard
                assetId={studioAssetId || selectedMediaAsset?.id || projectMedia[0]?.id || ''}
                projectId={
                  selectedMediaAsset?.project_id ||
                  (selectedProjectId !== 'all' ? selectedProjectId : undefined)
                }
                socialPublishingEnabled={Boolean(health?.social_publishing_enabled)}
                onOpenCreativeStudio={(aid, pid) => {
                  if (pid) setSelectedProjectId(pid);
                  setStudioAssetId(aid);
                  setActiveTab('creative-studio');
                  window.history.pushState(null, '', '/creative-studio');
                }}
                onBack={() => {
                  setActiveTab('videos');
                  window.history.pushState(null, '', '/videos');
                }}
              />
            ) : (
              <ShortVideoGeneratorLibrary
                onOpenDashboard={(asset) => {
                  setSelectedMediaAsset(asset);
                  setStudioAssetId(asset.id);
                  setActiveTab('video-dashboard');
                  window.history.pushState(null, '', `/videos/${asset.id}`);
                }}
                onOpenMultiVideoStudio={(assetIds) => {
                  if (assetIds[0]) {
                    setStudioAssetId(assetIds[0]);
                    const matched = projectMedia.find((m) => m.id === assetIds[0]);
                    if (matched?.project_id) setSelectedProjectId(matched.project_id);
                  }
                  navigateTo('creative-studio');
                }}
              />
            )
          )}

          {activeTab === 'creative-studio' && (
            <CreativeStudioView
              projects={projects}
              selectedProjectId={selectedProjectId}
              initialAssetId={studioAssetId || selectedMediaAsset?.id || projectMedia[0]?.id || null}
              onSelectProject={(pid) => setSelectedProjectId(pid || 'all')}
              onOpenTimeline={(pid) => {
                if (pid) setSelectedProjectId(pid);
                setActiveTab('timeline');
                window.history.pushState(null, '', '/timeline');
              }}
              onOpenProcessQueue={() => {
                setActiveTab('queue');
                window.history.pushState(null, '', '/processes');
              }}
            />
          )}

          {activeTab === 'music' && (
            <MusicLibraryView
              projects={projects}
              selectedProjectId={selectedProjectId}
            />
          )}

          {activeTab === 'timeline' && (
            <div className="h-[calc(100vh-56px)] min-h-0 overflow-hidden p-2">
              {(() => {
                const resolvedTlProject =
                  projects.find((p) => p.id === selectedProjectId) || projects[0] || null;
                if (!resolvedTlProject) {
                  return loading ? (
                    <div className="p-6 text-xs text-text-muted">Loading project timeline...</div>
                  ) : (
                    <div className="p-8 text-center text-xs text-text-muted space-y-3">
                      <p>No active project available for the Timeline Editor yet.</p>
                      <Button size="sm" variant="primary" onClick={() => setActiveTab('projects')}>
                        Go to Projects
                      </Button>
                    </div>
                  );
                }
                return <TimelineEditor currentProject={resolvedTlProject} />;
              })()}
            </div>
          )}

          {activeTab === 'queue' && (
            <WorkingQueueView
              projects={projects}
              onOpenProject={() => setActiveTab('videos')}
              onOpenVideo={(aid) => {
                setStudioAssetId(aid);
                setActiveTab('video-dashboard');
                window.history.pushState(null, '', `/videos/${aid}`);
              }}
            />
          )}

          {activeTab === 'social-accounts' && (
            <SocialAccountsPage
              onNavigateToSettings={() => {
                setActiveTab('social-settings');
                window.history.pushState(null, '', '/social/settings');
              }}
              onNavigateToDocs={() => {
                setActiveTab('docs');
                window.history.pushState(null, '', '/docs');
              }}
            />
          )}

          {activeTab === 'social-settings' && (
            <SocialConfigurationCenter
              socialPublishingEnabled={Boolean(health?.social_publishing_enabled)}
              onNavigateToAccounts={() => {
                setActiveTab('social-accounts');
                window.history.pushState(null, '', '/social/accounts');
              }}
            />
          )}

          {activeTab === 'docs' && <DocumentationView />}

          {(activeTab === 'settings' || activeTab === 'diagnostics' || activeTab === 'ai-providers') && (
            <SettingsManager
              initialTab={
                activeTab === 'diagnostics'
                  ? 'diagnostics'
                  : activeTab === 'ai-providers'
                  ? 'providers'
                  : 'general'
              }
            />
          )}

          {activeTab === 'setup' && <SetupDiagnosticsView />}
          </Suspense>
        </main>
      </div>
    </div>
  );
};

// Sub-component for individual sidebar items
interface SidebarNavButtonProps {
  active: boolean;
  collapsed: boolean;
  icon: React.ReactNode;
  label: string;
  badge?: string;
  disabled?: boolean;
  title?: string;
  onClick?: () => void;
}

const SidebarNavButton: React.FC<SidebarNavButtonProps> = ({
  active,
  collapsed,
  icon,
  label,
  badge,
  disabled = false,
  title,
  onClick,
}) => {
  return (
    <button
      onClick={disabled ? undefined : onClick}
      disabled={disabled}
      title={title || label}
      className={`w-full h-[34px] flex items-center gap-2 px-2.5 rounded-lg text-xs font-medium transition-colors duration-150 select-none ${
        disabled
          ? 'opacity-40 cursor-not-allowed text-text-muted'
          : active
          ? 'bg-surface-active text-text-primary border border-border'
          : 'text-text-secondary hover:text-text-primary hover:bg-surface-hover border border-transparent'
      } ${collapsed ? 'justify-center px-0' : ''}`}
    >
      <span className={`shrink-0 ${active ? 'text-indigo-600 dark:text-indigo-400' : 'text-text-muted'}`}>
        {icon}
      </span>
      {!collapsed && <span className="truncate flex-1 text-left">{label}</span>}
      {!collapsed && badge && (
        <span className="text-[10px] font-mono tabular-nums px-1.5 py-0.5 rounded bg-surface-hover border border-border text-text-muted shrink-0">
          {badge}
        </span>
      )}
    </button>
  );
};

export default App;
