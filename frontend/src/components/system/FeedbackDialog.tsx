import React, { useEffect, useRef, useState } from 'react';
import { AlertTriangle, HelpCircle, X } from 'lucide-react';
import { Button } from '../ui/Button';
import { ToastType, useToast } from './ToastNotificationCenter';

export interface ConfirmDialogOptions {
  title?: string;
  message: string;
  confirmLabel?: string;
  cancelLabel?: string;
  destructive?: boolean;
}

export interface PromptDialogOptions {
  title?: string;
  message: string;
  defaultValue?: string;
  placeholder?: string;
  confirmLabel?: string;
  cancelLabel?: string;
}

type ActiveModal =
  | {
      kind: 'confirm';
      options: ConfirmDialogOptions;
      resolve: (confirmed: boolean) => void;
    }
  | {
      kind: 'prompt';
      options: PromptDialogOptions;
      resolve: (value: string | null) => void;
    };

type ToastHandler = (type: ToastType, message: string, title?: string) => void;
type ModalLauncher = (modal: ActiveModal) => void;

let _toastHandler: ToastHandler | null = null;
let _modalLauncher: ModalLauncher | null = null;

/**
 * Non-blocking imperative toast helper replacing window.alert().
 * Safely degrades if called outside FeedbackDialogProvider (e.g., isolated unit tests).
 */
export function notifyToast(message: string, type: ToastType = 'info', title?: string): void {
  if (_toastHandler) {
    _toastHandler(type, message, title);
    return;
  }
  if (type === 'error') {
    console.error(title ? `${title}: ${message}` : message);
  }
}

/**
 * Non-blocking styled confirmation dialog replacing window.confirm().
 */
export function confirmDialog(options: string | ConfirmDialogOptions): Promise<boolean> {
  const opts: ConfirmDialogOptions = typeof options === 'string' ? { message: options } : options;
  if (!_modalLauncher) {
    return Promise.resolve(false);
  }
  return new Promise<boolean>((resolve) => {
    _modalLauncher?.({
      kind: 'confirm',
      options: opts,
      resolve,
    });
  });
}

/**
 * Non-blocking styled text input dialog replacing window.prompt().
 */
export function promptDialog(options: string | PromptDialogOptions, defaultValue = ''): Promise<string | null> {
  const opts: PromptDialogOptions =
    typeof options === 'string' ? { message: options, defaultValue } : options;
  if (!_modalLauncher) {
    return Promise.resolve(null);
  }
  return new Promise<string | null>((resolve) => {
    _modalLauncher?.({
      kind: 'prompt',
      options: opts,
      resolve,
    });
  });
}

/**
 * Hosts non-blocking confirmation/prompt modals and connects imperative notifyToast()
 * to ToastProvider without ever blocking the main JS thread.
 */
export const FeedbackDialogProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const toast = useToast();
  const [active, setActive] = useState<ActiveModal | null>(null);
  const [inputVal, setInputVal] = useState('');
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    _toastHandler = (type, message, title) => {
      toast.addToast({ type, message, title });
    };
    _modalLauncher = (modal) => {
      setInputVal(modal.kind === 'prompt' ? modal.options.defaultValue ?? '' : '');
      setActive((prev) => {
        if (prev) {
          if (prev.kind === 'confirm') prev.resolve(false);
          else prev.resolve(null);
        }
        return modal;
      });
    };
    return () => {
      _toastHandler = null;
      _modalLauncher = null;
    };
  }, [toast]);

  useEffect(() => {
    if (active?.kind === 'prompt') {
      const t = window.setTimeout(() => inputRef.current?.focus(), 20);
      return () => window.clearTimeout(t);
    }
  }, [active]);

  useEffect(() => {
    if (!active) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (active.kind === 'confirm') active.resolve(false);
        else active.resolve(null);
        setActive(null);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [active]);

  const handleCancel = () => {
    if (!active) return;
    if (active.kind === 'confirm') active.resolve(false);
    else active.resolve(null);
    setActive(null);
  };

  const handleAccept = () => {
    if (!active) return;
    if (active.kind === 'confirm') active.resolve(true);
    else active.resolve(inputVal);
    setActive(null);
  };

  return (
    <>
      {children}
      {active && (
        <div
          className="fixed inset-0 z-[120] flex items-center justify-center p-4 bg-black/60 backdrop-blur-xs animate-in fade-in duration-150"
          role="dialog"
          aria-modal="true"
          data-testid="feedback-dialog-modal"
          onClick={handleCancel}
        >
          <div
            className="w-full max-w-md rounded-xl bg-surface border border-border shadow-2xl overflow-hidden text-text-primary"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-start justify-between gap-3 px-4 py-3.5 border-b border-border">
              <div className="flex items-center gap-2">
                {active.kind === 'confirm' && active.options.destructive ? (
                  <AlertTriangle className="w-4 h-4 text-rose-400 shrink-0" />
                ) : (
                  <HelpCircle className="w-4 h-4 text-indigo-400 shrink-0" />
                )}
                <h3 className="text-sm font-semibold">
                  {active.options.title || (active.kind === 'confirm' ? 'Confirm Action' : 'Input Required')}
                </h3>
              </div>
              <button
                type="button"
                onClick={handleCancel}
                aria-label="Close dialog"
                className="p-1 rounded-md text-text-muted hover:text-text-primary hover:bg-surface-hover"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleAccept();
              }}
            >
              <div className="px-4 py-3.5 space-y-3">
                <p className="text-xs leading-relaxed text-text-secondary whitespace-pre-wrap">
                  {active.options.message}
                </p>
                {active.kind === 'prompt' && (
                  <input
                    ref={inputRef}
                    type="text"
                    value={inputVal}
                    onChange={(e) => setInputVal(e.target.value)}
                    placeholder={active.options.placeholder}
                    data-testid="feedback-dialog-input"
                    className="w-full h-9 px-3 rounded-lg bg-canvas border border-border text-xs text-text-primary placeholder:text-text-muted focus:outline-none focus:border-border-focus"
                  />
                )}
              </div>

              <div className="flex items-center justify-end gap-2 px-4 py-3 border-t border-border bg-surface-hover/30">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={handleCancel}
                  data-testid="feedback-dialog-cancel"
                >
                  {active.options.cancelLabel || 'Cancel'}
                </Button>
                <Button
                  type="submit"
                  variant={active.kind === 'confirm' && active.options.destructive ? 'danger' : 'primary'}
                  size="sm"
                  data-testid="feedback-dialog-confirm"
                >
                  {active.options.confirmLabel || (active.kind === 'confirm' ? 'Confirm' : 'OK')}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </>
  );
};
