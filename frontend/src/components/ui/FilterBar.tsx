import React, { useEffect, useRef, useState } from 'react';
import { Check, ChevronDown, LayoutGrid, List, Search, SlidersHorizontal, X } from 'lucide-react';

export interface FilterOption {
  value: string;
  label: string;
}

export interface FilterGroup {
  id: string;
  label: string;
  value: string;
  defaultValue?: string;
  options: FilterOption[];
  onChange: (value: string) => void;
}

export interface SortConfig {
  value: string;
  options: FilterOption[];
  onChange: (value: string) => void;
}

export interface ViewModeConfig {
  value: 'grid' | 'list';
  onChange: (mode: 'grid' | 'list') => void;
}

export interface FilterBarProps {
  searchValue: string;
  onSearchChange: (value: string) => void;
  searchPlaceholder?: string;
  filterGroups: FilterGroup[];
  sort?: SortConfig;
  viewMode?: ViewModeConfig;
  rightSlot?: React.ReactNode;
  resultCount?: React.ReactNode;
  onResetAll?: () => void;
  className?: string;
  'data-testid'?: string;
}

/**
 * Calm, single-row Linear / Frame.io style search + filter toolbar.
 * Replaces multi-row native <select> walls and competing pill groups with:
 *   [Search]   [Filters (N)]   [Sort]   [Grid/List]
 * Active filters render cleanly underneath as removable hairline chips.
 */
export const FilterBar: React.FC<FilterBarProps> = ({
  searchValue,
  onSearchChange,
  searchPlaceholder = 'Search',
  filterGroups,
  sort,
  viewMode,
  rightSlot,
  resultCount,
  onResetAll,
  className = '',
  'data-testid': dataTestId,
}) => {
  const [popoverOpen, setPopoverOpen] = useState(false);
  const popoverRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!popoverOpen) return;
    const handleOutside = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setPopoverOpen(false);
      }
    };
    const handleEsc = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setPopoverOpen(false);
    };
    document.addEventListener('mousedown', handleOutside);
    document.addEventListener('keydown', handleEsc);
    return () => {
      document.removeEventListener('mousedown', handleOutside);
      document.removeEventListener('keydown', handleEsc);
    };
  }, [popoverOpen]);

  const activeGroups = filterGroups.filter((g) => g.value !== (g.defaultValue ?? 'all'));
  const hasSearch = searchValue.trim().length > 0;
  const activeCount = activeGroups.length;

  const handleClearAll = () => {
    if (onResetAll) {
      onResetAll();
    } else {
      onSearchChange('');
      filterGroups.forEach((g) => g.onChange(g.defaultValue ?? 'all'));
    }
  };

  return (
    <div data-testid={dataTestId} className={`space-y-2 ${className}`}>
      {/* Single 36px slim toolbar row */}
      <div className="flex flex-wrap items-center gap-2">
        {/* Search Input */}
        <div className="relative flex-1 min-w-[200px] max-w-sm">
          <Search className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-text-muted pointer-events-none" />
          <input
            type="text"
            value={searchValue}
            onChange={(e) => onSearchChange(e.target.value)}
            placeholder={searchPlaceholder}
            className="w-full h-9 pl-8 pr-7 text-xs rounded-lg bg-surface border border-border text-text-primary placeholder:text-text-muted focus:outline-none focus:border-border-focus transition-colors"
          />
          {hasSearch && (
            <button
              type="button"
              onClick={() => onSearchChange('')}
              aria-label="Clear search"
              className="absolute right-2 top-1/2 -translate-y-1/2 text-text-muted hover:text-text-primary transition-colors"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>

        {/* Filters Popover Trigger */}
        {filterGroups.length > 0 && (
          <div ref={popoverRef} className="relative">
            <button
              type="button"
              onClick={() => setPopoverOpen((prev) => !prev)}
              aria-expanded={popoverOpen}
              aria-label="Toggle filters"
              className={`h-9 px-3 rounded-lg border text-xs font-medium inline-flex items-center gap-1.5 transition-colors ${
                popoverOpen || activeCount > 0
                  ? 'bg-surface-active border-border-focus text-text-primary'
                  : 'bg-surface border-border text-text-secondary hover:text-text-primary hover:bg-surface-hover'
              }`}
            >
              <SlidersHorizontal className="w-3.5 h-3.5 text-text-muted" />
              <span>Filters</span>
              {activeCount > 0 && (
                <span className="ml-0.5 min-w-[18px] h-[18px] px-1 rounded-md bg-indigo-500/20 text-indigo-700 dark:text-indigo-200 text-[10px] font-mono tabular-nums inline-flex items-center justify-center">
                  {activeCount}
                </span>
              )}
              <ChevronDown
                className={`w-3.5 h-3.5 text-text-muted transition-transform duration-150 ${
                  popoverOpen ? 'rotate-180' : ''
                }`}
              />
            </button>

            {popoverOpen && (
              <div
                role="dialog"
                aria-label="Filter options"
                className="absolute left-0 top-full mt-1.5 z-40 w-[300px] sm:w-[340px] rounded-xl border border-border bg-surface shadow-xl p-3.5 space-y-3.5"
              >
                <div className="flex items-center justify-between pb-2 border-b border-border">
                  <span className="text-xs font-medium text-text-primary">Filter by</span>
                  {activeCount > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        filterGroups.forEach((g) => g.onChange(g.defaultValue ?? 'all'));
                      }}
                      className="text-[11px] text-text-muted hover:text-text-primary transition-colors"
                    >
                      Reset filters
                    </button>
                  )}
                </div>

                <div className="space-y-3 max-h-[340px] overflow-y-auto pr-0.5">
                  {filterGroups.map((group) => {
                    const useChips = group.options.length <= 5;
                    return (
                      <div key={group.id} className="space-y-1.5">
                        <span className="block text-[11px] font-medium text-text-secondary">
                          {group.label}
                        </span>
                        {useChips ? (
                          <div className="flex flex-wrap gap-1.5">
                            {group.options.map((opt) => {
                              const selected = group.value === opt.value;
                              return (
                                <button
                                  key={opt.value}
                                  type="button"
                                  onClick={() => group.onChange(opt.value)}
                                  className={`h-7 px-2.5 rounded-md text-[11px] font-medium inline-flex items-center gap-1 border transition-colors ${
                                    selected
                                      ? 'bg-surface-active border-border-focus text-text-primary'
                                      : 'bg-canvas border-border text-text-muted hover:text-text-primary hover:bg-surface-hover'
                                  }`}
                                >
                                  {selected && <Check className="w-3 h-3 shrink-0" />}
                                  <span>{opt.label}</span>
                                </button>
                              );
                            })}
                          </div>
                        ) : (
                          <select
                            aria-label={group.label}
                            value={group.value}
                            onChange={(e) => group.onChange(e.target.value)}
                            className="w-full h-8 px-2.5 rounded-lg bg-canvas border border-border text-xs text-text-primary focus:outline-none focus:border-border-focus"
                          >
                            {group.options.map((opt) => (
                              <option key={opt.value} value={opt.value}>
                                {opt.label}
                              </option>
                            ))}
                          </select>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
        )}

        {/* Sort Selector */}
        {sort && (
          <div className="inline-flex items-center gap-1.5 h-9 px-2.5 rounded-lg bg-surface border border-border text-xs">
            <span className="text-text-muted select-none">Sort</span>
            <select
              aria-label="Sort results"
              value={sort.value}
              onChange={(e) => sort.onChange(e.target.value)}
              className="bg-transparent text-text-primary text-xs font-medium focus:outline-none cursor-pointer pr-1"
            >
              {sort.options.map((opt) => (
                <option key={opt.value} value={opt.value} className="bg-surface text-text-primary">
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        )}

        {/* Right side meta + actions + view switch */}
        <div className="flex items-center gap-2 ml-auto shrink-0">
          {resultCount && (
            <span className="text-[11px] font-mono tabular-nums text-text-muted hidden sm:inline">
              {resultCount}
            </span>
          )}
          {rightSlot}
          {viewMode && (
            <div className="inline-flex items-center p-0.5 rounded-lg bg-surface border border-border">
              <button
                type="button"
                onClick={() => viewMode.onChange('grid')}
                title="Grid View"
                aria-label="Grid View"
                className={`h-8 w-8 rounded-md inline-flex items-center justify-center transition-colors ${
                  viewMode.value === 'grid'
                    ? 'bg-surface-active text-text-primary'
                    : 'text-text-muted hover:text-text-primary'
                }`}
              >
                <LayoutGrid className="w-3.5 h-3.5" />
              </button>
              <button
                type="button"
                onClick={() => viewMode.onChange('list')}
                title="List View"
                aria-label="List View"
                className={`h-8 w-8 rounded-md inline-flex items-center justify-center transition-colors ${
                  viewMode.value === 'list'
                    ? 'bg-surface-active text-text-primary'
                    : 'text-text-muted hover:text-text-primary'
                }`}
              >
                <List className="w-3.5 h-3.5" />
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Removable active filter chips (shown ONLY when filtered) */}
      {(activeGroups.length > 0 || hasSearch) && (
        <div className="flex flex-wrap items-center gap-1.5">
          {hasSearch && (
            <span className="inline-flex items-center gap-1 h-6 pl-2 pr-1 rounded-md bg-surface border border-border text-[11px] text-text-secondary">
              <span className="text-text-muted">Query:</span>
              <span className="text-text-primary max-w-[140px] truncate">{searchValue}</span>
              <button
                type="button"
                onClick={() => onSearchChange('')}
                aria-label="Remove search filter"
                className="p-0.5 rounded hover:bg-surface-hover text-text-muted hover:text-text-primary"
              >
                <X className="w-3 h-3" />
              </button>
            </span>
          )}
          {activeGroups.map((group) => {
            const optLabel =
              group.options.find((o) => o.value === group.value)?.label || group.value;
            return (
              <span
                key={group.id}
                className="inline-flex items-center gap-1 h-6 pl-2 pr-1 rounded-md bg-surface border border-border text-[11px] text-text-secondary"
              >
                <span className="text-text-muted">{group.label}:</span>
                <span className="text-text-primary">{optLabel}</span>
                <button
                  type="button"
                  onClick={() => group.onChange(group.defaultValue ?? 'all')}
                  aria-label={`Remove ${group.label} filter`}
                  className="p-0.5 rounded hover:bg-surface-hover text-text-muted hover:text-text-primary"
                >
                  <X className="w-3 h-3" />
                </button>
              </span>
            );
          })}
          <button
            type="button"
            onClick={handleClearAll}
            className="h-6 px-2 text-[11px] text-text-muted hover:text-text-primary transition-colors"
          >
            Clear all
          </button>
        </div>
      )}
    </div>
  );
};
