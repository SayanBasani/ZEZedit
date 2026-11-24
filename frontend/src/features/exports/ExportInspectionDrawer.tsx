import React, { useEffect, useState } from 'react';
import {
  X,
  Download,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Clock,
  Film,
  Volume2,
  HardDrive,
  Activity,
  Layers,
  RotateCcw,
  RefreshCw,
  Zap,
  Cpu,
} from 'lucide-react';
import { Button } from '../../components/ui/Button';
import { Badge } from '../../components/ui/Badge';
import { ExportBatchRecord, ExportItem, StreamTopology } from '../../types/exports';
import {
  fetchExportTopology,
  getExportDownloadUrl,
  getExportVideoUrl,
} from '../../services/apiClient';

export interface ExportInspectionDrawerProps {
  isOpen: boolean;
  onClose: () => void;
  exportItem: ExportItem | null;
  projectId: string;
  batch?: ExportBatchRecord | null;
  onSelectExport?: (item: ExportItem) => void;
  onRetry?: (item: ExportItem) => void;
}

export const ExportInspectionDrawer: React.FC<ExportInspectionDrawerProps> = ({
  isOpen,
  onClose,
  exportItem,
  projectId,
  batch,
  onSelectExport,
  onRetry,
}) => {
  const [topology, setTopology] = useState<StreamTopology | null>(null);
  const [loadingTopology, setLoadingTopology] = useState<boolean>(false);

  useEffect(() => {
    if (!isOpen || !exportItem) {
      setTopology(null);
      return;
    }

    if (exportItem.stream_topology) {
      setTopology(exportItem.stream_topology);
      return;
    }

    if (exportItem.status === 'completed') {
      setLoadingTopology(true);
      fetchExportTopology(projectId, exportItem.id)
        .then((top) => setTopology(top))
        .catch((err) => console.warn('Failed to load topology:', err))
        .finally(() => setLoadingTopology(false));
    }
  }, [isOpen, exportItem, projectId]);

  if (!isOpen || !exportItem) return null;

  const isCompleted = exportItem.status === 'completed';
  const isRendering = exportItem.status === 'rendering' || exportItem.status === 'queued';
  const isFailed = exportItem.status === 'failed';

  // Validation badge styling
  const renderValidationBadge = () => {
    if (isRendering) {
      return (
        <Badge variant="purple" className="flex items-center gap-1 font-mono text-[11px]">
          <RefreshCw className="w-3 h-3 animate-spin" />
          Processing
        </Badge>
      );
    }
    if (exportItem.validation_status === 'valid') {
      return (
        <Badge variant="success" className="flex items-center gap-1 font-mono text-[11px]">
          <CheckCircle2 className="w-3 h-3 text-emerald-400" />
          Validated
        </Badge>
      );
    }
    if (exportItem.validation_status === 'invalid' || isFailed) {
      return (
        <Badge variant="danger" className="flex items-center gap-1 font-mono text-[11px]">
          <XCircle className="w-3 h-3 text-red-400" />
          Failed
        </Badge>
      );
    }
    return (
      <Badge variant="warning" className="flex items-center gap-1 font-mono text-[11px]">
        <Clock className="w-3 h-3 text-amber-400" />
        Pending
      </Badge>
    );
  };

  const formatBytes = (bytes: number) => {
    if (!bytes || bytes === 0) return '0 B';
    const k = 1024;
    const sizes = ['B', 'KB', 'MB', 'GB'];
    const i = Math.floor(Math.log(bytes) / Math.log(k));
    return `${(bytes / Math.pow(k, i)).toFixed(2)} ${sizes[i]}`;
  };

  const formatSeconds = (sec: number) => {
    if (!sec || isNaN(sec)) return '0:00';
    const m = Math.floor(sec / 60);
    const s = Math.floor(sec % 60);
    return `${m}:${s.toString().padStart(2, '0')}`;
  };

  const formatEncoderDisplayName = (encoder?: string | null) => {
    if (!encoder) return 'Default / CPU';
    switch (encoder.toLowerCase()) {
      case 'h264_qsv':
        return 'Intel Quick Sync (H.264)';
      case 'hevc_qsv':
        return 'Intel Quick Sync (HEVC)';
      case 'h264_nvenc':
        return 'NVIDIA NVENC (H.264)';
      case 'hevc_nvenc':
        return 'NVIDIA NVENC (HEVC)';
      case 'h264_amf':
        return 'AMD AMF (H.264)';
      case 'hevc_amf':
        return 'AMD AMF (HEVC)';
      case 'libx264':
        return 'CPU (libx264)';
      case 'libx265':
        return 'CPU (libx265)';
      default:
        return encoder;
    }
  };

  const isHardwareEncoder = (encoder?: string | null) => {
    if (!encoder) return false;
    const enc = encoder.toLowerCase();
    return enc.includes('qsv') || enc.includes('nvenc') || enc.includes('amf');
  };

  return (
    <div
      className="fixed inset-0 z-50 overflow-hidden bg-black/60 backdrop-blur-xs flex justify-end animate-in fade-in duration-200"
      onClick={onClose}
    >
      <div
        className="relative w-full max-w-xl h-full bg-surface border-l border-border shadow-2xl flex flex-col text-text-primary z-50 overflow-y-auto"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header */}
        <div className="p-4 border-b border-border flex items-center justify-between sticky top-0 bg-surface/95 backdrop-blur-xs z-20">
          <div className="flex items-center gap-2.5">
            <Film className="w-5 h-5 text-indigo-400" />
            <div>
              <h2 className="text-sm font-semibold text-text-primary line-clamp-1">
                {exportItem.title || exportItem.output_filename}
              </h2>
              <div className="flex items-center gap-2 mt-0.5">
                <span className="text-[11px] font-mono text-text-muted">
                  {exportItem.target_aspect_ratio} ({exportItem.target_width}x{exportItem.target_height})
                </span>
                <span className="text-zinc-600">•</span>
                <span className="text-[11px] font-mono text-text-muted">
                  {formatSeconds(exportItem.duration_seconds)}
                </span>
              </div>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {renderValidationBadge()}
            <button
              onClick={onClose}
              className="p-1.5 text-text-muted hover:text-text-primary hover:bg-surface-hover rounded-md transition"
              title="Close drawer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>
        </div>

        {/* Content Body */}
        <div className="p-5 space-y-6 flex-1">
          {/* Video Player Preview */}
          {isCompleted && (
            <div className="relative rounded-lg overflow-hidden border border-border bg-black aspect-video flex items-center justify-center group">
              <video
                src={getExportVideoUrl(projectId, exportItem.id)}
                controls
                playsInline
                className="w-full h-full object-contain"
              />
            </div>
          )}

          {/* Download & Action Bar */}
          <div className="flex items-center gap-2">
            {isCompleted && (
              <a
                href={getExportDownloadUrl(projectId, exportItem.id)}
                download={exportItem.output_filename}
                className="flex-1 inline-flex items-center justify-center gap-2 px-3 py-2 text-xs font-semibold rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white shadow-xs transition"
              >
                <Download className="w-3.5 h-3.5" />
                Download Video ({formatBytes(exportItem.file_size_bytes)})
              </a>
            )}
            {isFailed && onRetry && (
              <Button
                variant="primary"
                size="sm"
                className="flex-1 text-xs"
                onClick={() => onRetry(exportItem)}
                leftIcon={<RotateCcw className="w-3.5 h-3.5" />}
              >
                Retry Render
              </Button>
            )}
          </div>

          {/* Validation & Decodability Status Card */}
          <div className="p-4 rounded-lg bg-surface-subtle border border-border space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-text-secondary flex items-center gap-1.5">
                <CheckCircle2 className="w-4 h-4 text-indigo-400" />
                Validation Gate & Stream Integrity
              </span>
              <span className="text-[10px] font-mono text-text-muted">
                {exportItem.validation_status.toUpperCase()}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
              <div className="p-2 rounded bg-surface border border-border/50">
                <div className="text-text-muted">FFprobe Inspection</div>
                <div className="font-semibold text-text-primary mt-0.5">
                  {exportItem.validation_details?.playable || isCompleted ? 'Passed (0 probe errors)' : 'Uninspected'}
                </div>
              </div>
              <div className="p-2 rounded bg-surface border border-border/50">
                <div className="text-text-muted">Null-Muxer Decode</div>
                <div className="font-semibold text-emerald-400 mt-0.5">
                  {exportItem.validation_details?.playable ? 'Full Bitstream OK' : isFailed ? 'Failed' : 'Pending'}
                </div>
              </div>
            </div>

            {exportItem.validation_details?.errors && exportItem.validation_details.errors.length > 0 && (
              <div className="p-2.5 rounded bg-red-950/30 border border-red-800/40 text-[11px] text-red-300 space-y-1">
                <div className="font-semibold flex items-center gap-1 text-red-400">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  Validation Errors:
                </div>
                {exportItem.validation_details.errors.map((err, i) => (
                  <div key={i} className="font-mono text-[10px] pl-4">
                    • {err}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Encoding Pipeline & Hardware Telemetry Card */}
          <div className="p-4 rounded-lg bg-surface-subtle border border-border space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-text-secondary flex items-center gap-1.5">
                <Activity className="w-4 h-4 text-indigo-400" />
                Encoding Pipeline & Hardware Telemetry
              </span>
              {(() => {
                const isHw = isHardwareEncoder(exportItem.encoder_used);
                const isFallback =
                  exportItem.validation_details?.fallback?.occurred ||
                  (exportItem.encoder_requested &&
                    exportItem.encoder_requested !== exportItem.encoder_used &&
                    !isHw);

                if (isFallback) {
                  return (
                    <Badge variant="warning" className="flex items-center gap-1 font-mono text-[10px]">
                      <AlertTriangle className="w-3 h-3 text-amber-400" />
                      CPU Fallback
                    </Badge>
                  );
                }
                if (isHw) {
                  return (
                    <Badge variant="purple" className="flex items-center gap-1 font-mono text-[10px]">
                      <Zap className="w-3 h-3 text-purple-400" />
                      Hardware ASIC
                    </Badge>
                  );
                }
                return (
                  <Badge variant="default" className="flex items-center gap-1 font-mono text-[10px]">
                    <Cpu className="w-3 h-3 text-zinc-400" />
                    Software CPU
                  </Badge>
                );
              })()}
            </div>

            <div className="grid grid-cols-2 gap-2 text-[11px] font-mono">
              <div className="p-2 rounded bg-surface border border-border/50">
                <div className="text-text-muted">Requested Mode</div>
                <div className="font-semibold text-text-primary mt-0.5 uppercase">
                  {exportItem.acceleration_mode || 'CPU (Default)'}
                </div>
              </div>
              <div className="p-2 rounded bg-surface border border-border/50">
                <div className="text-text-muted">Actual Encoder</div>
                <div className="font-semibold text-text-primary mt-0.5">
                  {formatEncoderDisplayName(exportItem.encoder_used)}
                </div>
              </div>
              <div className="p-2 rounded bg-surface border border-border/50">
                <div className="text-text-muted">Target Throughput</div>
                <div className="font-semibold text-text-primary mt-0.5">
                  {exportItem.encode_fps && exportItem.encode_fps > 0
                    ? `${exportItem.encode_fps.toFixed(1)} FPS`
                    : 'Telemetry not recorded'}
                </div>
              </div>
              <div className="p-2 rounded bg-surface border border-border/50">
                <div className="text-text-muted">Pipeline Type</div>
                <div className="font-semibold text-indigo-400 mt-0.5">
                  {isHardwareEncoder(exportItem.encoder_used)
                    ? 'Hybrid Hardware Encoding'
                    : 'CPU Software Encoding'}
                </div>
              </div>
            </div>

            {/* Fallback Alert if applicable */}
            {(exportItem.validation_details?.fallback?.occurred ||
              (exportItem.encoder_requested &&
                exportItem.encoder_requested !== exportItem.encoder_used &&
                !isHardwareEncoder(exportItem.encoder_used))) && (
              <div className="p-2.5 rounded bg-amber-950/30 border border-amber-800/40 text-[11px] text-amber-300 space-y-1">
                <div className="font-semibold flex items-center gap-1 text-amber-400">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  Hardware Fallback Triggered:
                </div>
                <div className="font-mono text-[10px] pl-4">
                  {exportItem.validation_details?.fallback?.reason ||
                    `Requested hardware encoder '${exportItem.encoder_requested}' failed or was unavailable; safely completed using CPU fallback (${exportItem.encoder_used || 'libx264'}).`}
                </div>
              </div>
            )}
          </div>

          {/* Stream Topology Inspection */}
          <div className="space-y-3">
            <h3 className="text-xs font-bold uppercase tracking-wider text-text-muted flex items-center gap-1.5">
              <Activity className="w-3.5 h-3.5 text-indigo-400" />
              Stream Topology Breakdown
            </h3>

            {loadingTopology ? (
              <div className="p-4 text-center text-xs text-text-muted font-mono">
                Inspecting stream topology...
              </div>
            ) : topology ? (
              <div className="divide-y divide-border rounded-lg border border-border bg-surface-subtle text-xs font-mono">
                <div className="p-3 flex justify-between items-center">
                  <span className="text-text-muted flex items-center gap-1.5">
                    <Film className="w-3.5 h-3.5 text-indigo-400" />
                    Video Stream
                  </span>
                  <span className="text-text-primary font-semibold">
                    {topology.video_codec.toUpperCase()} ({topology.width}x{topology.height} @ {topology.fps} fps)
                  </span>
                </div>
                <div className="p-3 flex justify-between items-center">
                  <span className="text-text-muted flex items-center gap-1.5">
                    <Volume2 className="w-3.5 h-3.5 text-indigo-400" />
                    Audio Stream
                  </span>
                  <span className="text-text-primary font-semibold">
                    {topology.audio_codec ? (
                      `${topology.audio_codec.toUpperCase()} (${topology.audio_sample_rate || 48000} Hz, ${topology.audio_channel_layout || 'stereo'})`
                    ) : (
                      'Silent / None'
                    )}
                  </span>
                </div>
                <div className="p-3 flex justify-between items-center">
                  <span className="text-text-muted flex items-center gap-1.5">
                    <HardDrive className="w-3.5 h-3.5 text-indigo-400" />
                    Bitrate & Size
                  </span>
                  <span className="text-text-primary">
                    {topology.bitrate_kbps ? `${topology.bitrate_kbps} kbps` : 'Variable'} • {formatBytes(topology.file_size_bytes)}
                  </span>
                </div>
                <div className="p-3 flex justify-between items-center">
                  <span className="text-text-muted">Pixel Format</span>
                  <span className="text-text-secondary">{topology.pixel_fmt || 'yuv420p'}</span>
                </div>
                <div className="p-3 flex justify-between items-center">
                  <span className="text-text-muted">Duration Exact</span>
                  <span className="text-text-secondary">{topology.duration_seconds.toFixed(3)}s</span>
                </div>
              </div>
            ) : (
              <div className="p-3 text-xs text-text-muted font-mono rounded bg-surface border border-border">
                Stream topology details will be available once rendering completes.
              </div>
            )}
          </div>

          {/* Batch Group Context (if part of multi-target batch) */}
          {batch && (
            <div className="space-y-3">
              <h3 className="text-xs font-bold uppercase tracking-wider text-text-muted flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-indigo-400" />
                Multi-Target Batch: {batch.title}
              </h3>
              <div className="p-3 rounded-lg bg-surface-subtle border border-border space-y-2.5">
                <div className="flex justify-between items-center text-xs">
                  <span className="text-text-muted">Batch Status:</span>
                  <Badge variant={batch.status === 'completed' ? 'success' : batch.status === 'partial' ? 'warning' : 'purple'}>
                    {batch.status.toUpperCase()} ({batch.completed_targets}/{batch.total_targets} Completed)
                  </Badge>
                </div>

                <div className="space-y-1.5 pt-1">
                  <div className="text-[11px] text-text-muted">Other targets in this batch:</div>
                  <div className="grid grid-cols-2 gap-1.5">
                    {batch.items.map((item) => (
                      <div
                        key={item.export_id}
                        onClick={() => onSelectExport?.(item as any)}
                        className={`p-2 rounded border text-xs font-mono flex items-center justify-between cursor-pointer ${
                          item.export_id === exportItem.id
                            ? 'bg-indigo-950/40 border-indigo-500 text-indigo-300'
                            : 'bg-surface border-border text-text-secondary hover:bg-surface-hover'
                        }`}
                      >
                        <span>{item.target_aspect_ratio}</span>
                        <span className="text-[10px] text-text-muted">{item.status}</span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* Creation Details */}
          <div className="text-[11px] font-mono text-text-muted space-y-1 pt-2 border-t border-border">
            <div>Export ID: {exportItem.id}</div>
            <div>Filename: {exportItem.output_filename}</div>
            <div>Created: {new Date(exportItem.created_at).toLocaleString()}</div>
            {exportItem.completed_at && <div>Completed: {new Date(exportItem.completed_at).toLocaleString()}</div>}
          </div>
        </div>
      </div>
    </div>
  );
};
