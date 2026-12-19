import { useEffect, useRef, useState } from "react";
import { Filter as FilterIcon, ChevronDown, Search, X } from "lucide-react";
import { type DocumentFilters, defaultDocumentFilters, activeFilterCount } from "@/lib/documentFilters";

const categoryOptions = [
  "All Categories",
  "Admission",
  "Identity",
  "Academic",
  "Health",
  "Other",
];
const userOptions = ["All Users", "Grace Wanjiku", "Peter Kamau"];
const dateRangeOptions = [
  "Any time",
  "Today",
  "Last 7 days",
  "Last 30 days",
  "This term",
  "Custom range",
];
const expiryOptions = ["All", "Valid", "Expiring Soon", "Expired", "No Expiry"];
const fileTypeOptions = ["All Types", "PDF", "Image", "Word Document"];

const fieldLabel = "text-xs font-medium text-ink-soft";
const selectClass =
  "w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink focus:border-action focus:outline-none";
const dateClass =
  "w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink focus:border-action focus:outline-none";

interface Props {
  value: DocumentFilters;
  onApply: (filters: DocumentFilters) => void;
}

export function FilterPopover({ value, onApply }: Props) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value);
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const onClick = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node))
        setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", onClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const set = <K extends keyof DocumentFilters>(
    key: K,
    v: DocumentFilters[K],
  ) => setDraft((d) => ({ ...d, [key]: v }));

  const count = activeFilterCount(value);

  return (
    <div ref={ref} className="relative">
      <button
        onClick={() => {
          // Seed the draft from the latest applied value each time the
          // popover opens (no effect needed — this is the only place `open`
          // transitions from false to true).
          setDraft(value);
          setOpen((v) => !v);
        }}
        className="flex items-center gap-1.5 rounded-lg border border-line bg-surface px-5 py-3 text-sm font-medium text-ink hover:bg-surface-muted"
      >
        <FilterIcon className="size-4" /> Filter
        {count > 0 && (
          <span className="flex size-4 items-center justify-center rounded-full bg-action text-[10px] font-semibold text-white">
            {count}
          </span>
        )}
        <ChevronDown className="size-3.5" />
      </button>

      {open && (
        <div className="absolute right-0 z-30 mt-1.5 w-[320px] overflow-hidden rounded-xl border border-line bg-surface shadow-lg">
          <div className="flex items-center justify-between border-b border-line px-4 py-3">
            <h3 className="text-sm font-semibold text-ink">Filters</h3>
            <button
              onClick={() => setOpen(false)}
              aria-label="Close"
              className="rounded-md p-1 text-ink-soft hover:bg-surface-muted"
            >
              <X className="size-4" />
            </button>
          </div>

          <div className="max-h-[60vh] space-y-4 overflow-y-auto px-4 py-4">
            <div className="space-y-1.5">
              <label className={fieldLabel}>Search</label>
              <div className="relative">
                <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-soft" />
                <input
                  value={draft.search}
                  onChange={(e) => set("search", e.target.value)}
                  placeholder="Search by document name..."
                  className="w-full rounded-lg border border-line bg-surface py-2 pl-9 pr-3 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:ring-0"
                />
              </div>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Category</label>
              <select
                value={draft.category}
                onChange={(e) => set("category", e.target.value)}
                className={selectClass}
              >
                {categoryOptions.map((c) => (
                  <option key={c}>{c}</option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Uploaded By</label>
              <select
                value={draft.uploadedBy}
                onChange={(e) => set("uploadedBy", e.target.value)}
                className={selectClass}
              >
                {userOptions.map((u) => (
                  <option key={u}>{u}</option>
                ))}
              </select>
            </div>

            <div className="space-y-1.5">
              <label className={fieldLabel}>Date Range</label>
              <select
                value={draft.dateRange}
                onChange={(e) => set("dateRange", e.target.value)}
                className={selectClass}
              >
                {dateRangeOptions.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
              {draft.dateRange === "Custom range" && (
                <div className="grid grid-cols-2 gap-2 pt-1">
                  <input
                    type="date"
                    value={draft.fromDate}
                    onChange={(e) => set("fromDate", e.target.value)}
                    className={dateClass}
                  />
                  <input
                    type="date"
                    value={draft.toDate}
                    onChange={(e) => set("toDate", e.target.value)}
                    className={dateClass}
                  />
                </div>
              )}
            </div>

            <div className="border-t border-line pt-3">
              <button
                type="button"
                onClick={() => setAdvancedOpen((v) => !v)}
                className="flex w-full items-center justify-between text-xs font-semibold uppercase tracking-wide text-ink-soft hover:text-ink"
              >
                Advanced filters
                <ChevronDown
                  className={`size-3.5 transition-transform ${advancedOpen ? "rotate-180" : ""}`}
                />
              </button>

              {advancedOpen && (
                <div className="mt-3 space-y-4">
                  <div className="space-y-1.5">
                    <label className={fieldLabel}>Tags</label>
                    <input
                      value={draft.tags}
                      onChange={(e) => set("tags", e.target.value)}
                      placeholder="Select or type tags..."
                      className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink placeholder:text-ink-soft focus:border-action focus:outline-none"
                    />
                  </div>
                  <div className="space-y-1.5">
                    <label className={fieldLabel}>Expiry Status</label>
                    <select
                      value={draft.expiryStatus}
                      onChange={(e) => set("expiryStatus", e.target.value)}
                      className={selectClass}
                    >
                      {expiryOptions.map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                  </div>
                  <div className="space-y-1.5">
                    <label className={fieldLabel}>File Type</label>
                    <select
                      value={draft.fileType}
                      onChange={(e) => set("fileType", e.target.value)}
                      className={selectClass}
                    >
                      {fileTypeOptions.map((t) => (
                        <option key={t}>{t}</option>
                      ))}
                    </select>
                  </div>
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center justify-between border-t border-line px-4 py-2.5">
            <button
              onClick={() => setDraft(defaultDocumentFilters)}
              className="text-sm font-medium text-ink-soft hover:text-ink"
            >
              Clear filters
            </button>
            <button
              onClick={() => {
                onApply(draft);
                setOpen(false);
              }}
              className="rounded-lg bg-action px-4 py-1.5 text-sm font-medium text-white hover:bg-action-hover"
            >
              Apply Filters
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
