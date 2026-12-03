import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  Archive,
  CheckCircle2,
  CheckSquare,
  FolderPlus,
  Info,
  RefreshCw,
  ShieldCheck,
  Square,
  Trash2,
  X,
} from 'lucide-react';
import {
  archiveProject,
  bulkDeleteProjects,
  createProject,
  deleteProject,
  fetchProjects,
  previewBulkDeleteProjects,
  restoreProject,
} from '../../services/apiClient';
import {
  ProjectDeletionPreviewResponse,
  ProjectItem,
} from '../../types/projects';

export const ProjectsView: React.FC = () => {
  const [projects, setProjects] = useState<ProjectItem[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [showArchived, setShowArchived] = useState(false);

  // Multi-selection state
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [isBulkDeleting, setIsBulkDeleting] = useState(false);
  const [isConfirmModalOpen, setIsConfirmModalOpen] = useState(false);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [deletePreview, setDeletePreview] = useState<ProjectDeletionPreviewResponse | null>(null);

  const loadProjects = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchProjects(showArchived);
      const items = res?.items || (Array.isArray(res) ? (res as any) : []);
      setProjects(items);
      // Clean up selections that no longer exist
      setSelectedIds((prev) => {
        const next = new Set<string>();
        for (const item of items) {
          if (prev.has(item.id)) next.add(item.id);
        }
        return next;
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to fetch projects');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void loadProjects();
  }, [showArchived]);

  const toggleSelectProject = (projectId: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(projectId)) {
        next.delete(projectId);
      } else {
        next.add(projectId);
      }
      return next;
    });
  };

  const handleSelectAll = () => {
    if (selectedIds.size === projects.length) {
      setSelectedIds(new Set());
    } else {
      setSelectedIds(new Set(projects.map((p) => p.id)));
    }
  };

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setIsSubmitting(true);
    try {
      await createProject({ name: newName.trim(), description: newDesc.trim() || undefined });
      setNewName('');
      setNewDesc('');
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to create project');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleArchiveToggle = async (project: ProjectItem) => {
    try {
      if (project.status === 'active') {
        await archiveProject(project.id);
      } else {
        await restoreProject(project.id);
      }
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Action failed');
    }
  };

  const handleDelete = async (projectId: string) => {
    if (!window.confirm('Delete this project permanently? This cannot be undone.')) return;
    try {
      await deleteProject(projectId);
      setSelectedIds((prev) => {
        const next = new Set(prev);
        next.delete(projectId);
        return next;
      });
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Delete failed');
    }
  };

  const openBulkDeleteModal = async () => {
    if (selectedIds.size === 0) return;
    setIsConfirmModalOpen(true);
    setPreviewLoading(true);
    setError(null);
    try {
      const preview = await previewBulkDeleteProjects(Array.from(selectedIds));
      setDeletePreview(preview);
    } catch (err) {
      console.error('Failed to load deletion preview:', err);
      setDeletePreview(null);
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleExecuteBulkDelete = async () => {
    if (selectedIds.size === 0) return;
    setIsBulkDeleting(true);
    setError(null);
    try {
      const res = await bulkDeleteProjects(Array.from(selectedIds));
      if (res.failed_project_ids.length > 0) {
        setError(
          `Deleted ${res.total_deleted} project(s). Could not delete: ${res.failed_project_ids.join(', ')}`
        );
      } else {
        setSuccessMessage(
          `Successfully deleted ${res.total_deleted} project(s). ${res.files_removed_count} exclusive file(s) removed, ${res.preserved_shared_resources_count} shared media file(s) safely preserved.`
        );
        setTimeout(() => setSuccessMessage(null), 6000);
      }
      setSelectedIds(new Set());
      setIsConfirmModalOpen(false);
      setDeletePreview(null);
      await loadProjects();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Bulk deletion failed');
    } finally {
      setIsBulkDeleting(false);
    }
  };

  const allSelected = projects.length > 0 && selectedIds.size === projects.length;
  const isIndeterminate = selectedIds.size > 0 && selectedIds.size < projects.length;

  return (
    <div className="max-w-6xl mx-auto p-6 space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 border-b border-border pb-4">
        <div>
          <h1 className="text-xl font-semibold text-white">Project Management</h1>
          <p className="text-xs text-slate-400 mt-1">
            Persistent SQLite-backed projects with multi-select bulk operations and safe cascade deletion.
          </p>
        </div>
        <div className="flex items-center gap-3">
          <label className="text-xs text-slate-300 flex items-center gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={showArchived}
              onChange={(e) => setShowArchived(e.target.checked)}
              className="rounded bg-slate-800 border-border text-indigo-600 focus:ring-0"
            />
            Show Archived
          </label>
          <button
            onClick={() => void loadProjects()}
            disabled={loading}
            className="p-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white border border-border"
            title="Refresh projects"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3 bg-red-950/60 border border-red-800/50 rounded-xl text-red-200 text-xs flex items-center justify-between gap-2">
          <span>{error}</span>
          <button onClick={() => setError(null)} className="text-red-400 hover:text-red-200">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {successMessage && (
        <div className="p-3 bg-emerald-950/60 border border-emerald-800/50 rounded-xl text-emerald-200 text-xs flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            <span>{successMessage}</span>
          </div>
          <button onClick={() => setSuccessMessage(null)} className="text-emerald-400 hover:text-emerald-200">
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {/* Multi-Selection Bulk Action Bar */}
      {projects.length > 0 && (
        <div className="p-3 bg-surface border border-border rounded-xl flex flex-wrap items-center justify-between gap-3 shadow-xs">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleSelectAll}
              className="flex items-center gap-2 text-xs font-medium text-slate-200 hover:text-white transition px-2 py-1 rounded bg-slate-800/60 hover:bg-slate-800 border border-border"
            >
              {allSelected ? (
                <CheckSquare className="w-4 h-4 text-indigo-400" />
              ) : isIndeterminate ? (
                <div className="w-4 h-4 rounded border border-indigo-400 bg-indigo-500/20 flex items-center justify-center">
                  <div className="w-2 h-0.5 bg-indigo-400" />
                </div>
              ) : (
                <Square className="w-4 h-4 text-slate-500" />
              )}
              <span>{allSelected ? 'Deselect All' : 'Select All Projects'}</span>
            </button>

            <span className="text-xs text-slate-400 font-mono">
              {selectedIds.size > 0 ? (
                <span className="text-indigo-400 font-semibold">
                  {selectedIds.size} of {projects.length} selected
                </span>
              ) : (
                <span>0 selected</span>
              )}
            </span>
          </div>

          {selectedIds.size > 0 && (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setSelectedIds(new Set())}
                className="px-3 py-1.5 text-xs text-slate-400 hover:text-slate-200 rounded-lg hover:bg-slate-800 transition"
              >
                Clear Selection
              </button>
              <button
                type="button"
                onClick={openBulkDeleteModal}
                className="px-3 py-1.5 text-xs font-semibold rounded-lg bg-red-600 hover:bg-red-500 text-white shadow-xs transition flex items-center gap-1.5"
              >
                <Trash2 className="w-3.5 h-3.5" />
                <span>Delete Selected ({selectedIds.size})</span>
              </button>
            </div>
          )}
        </div>
      )}

      {/* Create Project Card */}
      <form onSubmit={handleCreate} className="p-4 bg-surface border border-border rounded-xl space-y-3">
        <span className="text-xs font-semibold text-slate-200 flex items-center gap-2">
          <FolderPlus className="w-4 h-4 text-indigo-400" />
          Create New Project
        </span>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <input
            type="text"
            placeholder="Project title (e.g. Vacation Highlights)"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            className="px-3 py-2 text-xs bg-slate-900 border border-border rounded-lg text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500"
            required
          />
          <input
            type="text"
            placeholder="Description (optional)"
            value={newDesc}
            onChange={(e) => setNewDesc(e.target.value)}
            className="px-3 py-2 text-xs bg-slate-900 border border-border rounded-lg text-white placeholder-slate-500 focus:outline-none focus:border-indigo-500 sm:col-span-1"
          />
          <button
            type="submit"
            disabled={isSubmitting || !newName.trim()}
            className="px-4 py-2 text-xs font-medium rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white disabled:opacity-50 transition"
          >
            {isSubmitting ? 'Creating...' : 'Create Project'}
          </button>
        </div>
      </form>

      {/* Projects List */}
      <div className="space-y-3">
        {loading && projects.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-500">Loading projects...</div>
        ) : projects.length === 0 ? (
          <div className="py-12 text-center text-xs text-slate-500">
            No projects found. Create your first project above.
          </div>
        ) : (
          projects.map((proj) => {
            const isSelected = selectedIds.has(proj.id);
            return (
              <div
                key={proj.id}
                className={`p-4 bg-surface border rounded-xl flex items-center justify-between gap-4 transition ${
                  isSelected
                    ? 'border-indigo-500/80 bg-indigo-950/20'
                    : 'border-border hover:border-slate-700'
                }`}
              >
                <div className="flex items-center gap-3 min-w-0">
                  {/* Selection Checkbox */}
                  <button
                    type="button"
                    onClick={() => toggleSelectProject(proj.id)}
                    className="p-1 rounded text-slate-400 hover:text-indigo-400 transition"
                    title={isSelected ? 'Deselect project' : 'Select project'}
                  >
                    {isSelected ? (
                      <CheckSquare className="w-4 h-4 text-indigo-400" />
                    ) : (
                      <Square className="w-4 h-4 text-slate-600 hover:text-slate-400" />
                    )}
                  </button>

                  <div className="space-y-1 min-w-0">
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-semibold text-white truncate">{proj.name}</h3>
                      <span
                        className={`px-2 py-0.2 rounded-full text-[10px] font-mono ${
                          proj.status === 'active'
                            ? 'bg-emerald-950/80 text-emerald-300 border border-emerald-800/40'
                            : 'bg-slate-800 text-slate-400 border border-slate-700'
                        }`}
                      >
                        {proj.status}
                      </span>
                    </div>
                    {proj.description && (
                      <p className="text-xs text-slate-400 truncate">{proj.description}</p>
                    )}
                    <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-500 font-mono">
                      <span>ID: {proj.id}</span>
                      <span>•</span>
                      <span>Created: {new Date(proj.created_at).toLocaleDateString()}</span>
                      <span>•</span>
                      <span>Folder: storage/media/{proj.storage_subdir}</span>
                    </div>
                  </div>
                </div>

                <div className="flex items-center gap-2 shrink-0">
                  <button
                    onClick={() => handleArchiveToggle(proj)}
                    className="px-2.5 py-1 text-xs rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 border border-border transition flex items-center gap-1.5"
                    title={proj.status === 'active' ? 'Archive' : 'Restore'}
                  >
                    <Archive className="w-3.5 h-3.5" />
                    <span className="hidden sm:inline">
                      {proj.status === 'active' ? 'Archive' : 'Restore'}
                    </span>
                  </button>
                  <button
                    onClick={() => handleDelete(proj.id)}
                    className="p-1.5 text-slate-400 hover:text-red-400 rounded-lg hover:bg-slate-800 transition"
                    title="Delete project"
                  >
                    <Trash2 className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            );
          })
        )}
      </div>

      {/* Bulk Delete Safe Confirmation Modal */}
      {isConfirmModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-xs">
          <div className="w-full max-w-xl rounded-2xl border border-red-800/50 bg-slate-900 p-6 space-y-4 shadow-2xl">
            <div className="flex items-start gap-3">
              <div className="p-2.5 rounded-full bg-red-950 text-red-400 border border-red-800/40 shrink-0">
                <AlertTriangle className="w-6 h-6" />
              </div>
              <div>
                <h3 className="text-base font-bold text-white">
                  Permanently Delete {selectedIds.size} Project{selectedIds.size > 1 ? 's' : ''}?
                </h3>
                <p className="text-xs text-slate-400 mt-1">
                  This action cannot be undone. Review the resource deletion and preservation audit below.
                </p>
              </div>
            </div>

            {previewLoading ? (
              <div className="p-6 text-center text-xs text-slate-400 flex items-center justify-center gap-2">
                <RefreshCw className="w-4 h-4 animate-spin text-indigo-400" />
                <span>Auditing shared vs exclusive resources across projects...</span>
              </div>
            ) : deletePreview ? (
              <div className="space-y-3">
                {/* Selected Projects List */}
                <div className="p-3 rounded-xl bg-slate-950 border border-slate-800 space-y-1.5 text-xs">
                  <span className="text-[11px] font-semibold text-slate-400 uppercase tracking-wider">
                    Selected Projects ({deletePreview.total_selected}):
                  </span>
                  <div className="flex flex-wrap gap-1.5">
                    {(deletePreview.selected_projects || []).map((p) => (
                      <span
                        key={p.id}
                        className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-200 text-xs font-medium"
                      >
                        {p.name}
                      </span>
                    ))}
                  </div>
                </div>

                {/* Resource Impact Grid */}
                <div className="grid grid-cols-3 gap-2 text-center text-xs">
                  <div className="p-2.5 rounded-xl bg-slate-950 border border-slate-800">
                    <span className="text-[10px] text-slate-400 block">Exclusive Exports</span>
                    <span className="text-base font-bold text-red-400">
                      {deletePreview.exclusive_exports_count}
                    </span>
                    <span className="text-[10px] text-slate-500 block">Will be deleted</span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-slate-950 border border-slate-800">
                    <span className="text-[10px] text-slate-400 block">Exclusive Media</span>
                    <span className="text-base font-bold text-red-400">
                      {deletePreview.exclusive_media_count}
                    </span>
                    <span className="text-[10px] text-slate-500 block">Files removed</span>
                  </div>
                  <div className="p-2.5 rounded-xl bg-slate-950 border border-slate-800">
                    <span className="text-[10px] text-slate-400 block">Shared Media</span>
                    <span className="text-base font-bold text-emerald-400">
                      {deletePreview.shared_media_count}
                    </span>
                    <span className="text-[10px] text-emerald-500 block">Safely preserved</span>
                  </div>
                </div>

                {/* Warnings / Safety Badges */}
                {deletePreview.warnings.length > 0 && (
                  <div className="p-3 rounded-xl bg-amber-950/30 border border-amber-800/40 space-y-1 text-xs text-amber-200">
                    <div className="flex items-center gap-1.5 font-semibold text-[11px]">
                      <Info className="w-3.5 h-3.5 text-amber-400 shrink-0" />
                      <span>Deletion Safety Notices:</span>
                    </div>
                    <ul className="list-disc list-inside space-y-0.5 text-[11px] text-amber-300/90 pl-1">
                      {deletePreview.warnings.map((w, i) => (
                        <li key={i}>{w}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {/* Preservation Guarantee */}
                <div className="p-3 rounded-xl bg-emerald-950/20 border border-emerald-800/40 flex items-start gap-2 text-[11px] text-emerald-300">
                  <ShieldCheck className="w-4 h-4 text-emerald-400 shrink-0 mt-0.5" />
                  <span>
                    <strong>Reference Counting Active:</strong> Any video files or media assets referenced by other projects will NOT be unlinked. Foreign key integrity and remaining reference counts will be atomically updated.
                  </span>
                </div>
              </div>
            ) : (
              <div className="p-3.5 rounded-xl bg-slate-950 border border-slate-800 space-y-2 text-xs text-slate-300">
                <div className="font-semibold text-slate-200">Will be permanently deleted:</div>
                <ul className="list-disc list-inside space-y-1 text-slate-400 text-[11px]">
                  <li>All project metadata and activity event logs</li>
                  <li>Exclusive timeline edits, audio tracks, keyframes, and transitions</li>
                  <li>Rendered export videos belonging exclusively to these projects</li>
                </ul>
              </div>
            )}

            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                onClick={() => {
                  setIsConfirmModalOpen(false);
                  setDeletePreview(null);
                }}
                disabled={isBulkDeleting}
                className="px-4 py-2 text-xs rounded-lg border border-border bg-slate-800 hover:bg-slate-700 text-slate-300 transition"
              >
                Cancel
              </button>
              <button
                type="button"
                onClick={handleExecuteBulkDelete}
                disabled={isBulkDeleting || previewLoading}
                className="px-4 py-2 text-xs font-semibold rounded-lg bg-red-600 hover:bg-red-500 text-white transition flex items-center gap-2 shadow-xs disabled:opacity-50"
              >
                {isBulkDeleting ? (
                  <>
                    <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    <span>Deleting Projects...</span>
                  </>
                ) : (
                  <>
                    <Trash2 className="w-3.5 h-3.5" />
                    <span>Yes, Permanently Delete {selectedIds.size} Project{selectedIds.size > 1 ? 's' : ''}</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
